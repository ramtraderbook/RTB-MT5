"""Real compile/smoke/diagnostic adapter factories (change
`rtb-flow-generation-front`, Slice 2 (`make_real_compile_fn`/
`make_real_smoke_fn`) + Slice 3 (`make_real_diagnostic_fn`), design §
"Compile / smoke boundary reuse" / design-slice3.md § "Real adapter
seam").

No factory in this module is invoked by any default test in this
change: default pytest injects plain fakes into `rtb.flow.deps.
GenerationDeps`; only the single `@pytest.mark.real_terminal` test in
`test_flow_generation_live.py` constructs any of these, and it stays
SKIPPED by default on an ordinary `pytest` invocation -- NOT because no
research terminal exists (one genuinely is provisioned, see that test
module's own docstring), but because the `real_terminal` marker is
deselected by default (`addopts = "-m 'not mt5live and not
real_terminal'"`) AND this test additionally requires the explicit
`RTB_FLOW_E2E_OPT_IN=1` runtime opt-in even under `-m real_terminal`,
mirroring `test_tester_e2e.py`'s own marker + runtime-gate discipline.

Every adapter reuses `rtb.tester.compile.compile_ea`/`rtb.tester.
backtest.run_backtest`/`rtb.tester.report.parse_report` COMPLETELY
UNCHANGED -- this module adds no new spawn path, no new
research-terminal or MetaEditor executable-name literal (the standing
structural no-unguarded-spawn gate,
`backend/tests/test_tester_structural_guard.py`, keeps every actual
process spawn confined to `rtb.tester.process.launch()`).

`make_real_diagnostic_fn()` (Slice 3) is DOCUMENTED CONTRACT ONLY,
same "gated, unexecuted" discipline as `make_real_compile_fn`/
`make_real_smoke_fn`: the exact diagnostic-mode log file location and
encoding are NOT pinned by design-slice3.md (see that document's own
"Open Questions") -- this factory's best-effort read logic (below) is
confirmed only once the gated live test is ever actually exercised
against a real terminal, mirroring Slice 2's own deferred
relative-include-resolution question."""

from __future__ import annotations

import codecs
import os
import shutil
from datetime import date
from pathlib import Path

from rtb.flow.deps import CompileProjectFn, DiagnosticBacktestFn, SmokeBacktestFn, SmokeReport
from rtb.flow.errors import GenerationConfigError
from rtb.tester.backtest import run_backtest
from rtb.tester.compile import compile_ea
from rtb.tester.guard import ApprovedTarget
from rtb.tester.report import parse_report

__all__ = ["make_real_compile_fn", "make_real_diagnostic_fn", "make_real_smoke_fn"]

# The DEDICATED subdirectory this adapter owns under `staging_root`
# (task 11 remediation): staging must NEVER happen directly at
# `staging_root / candidate_id` -- on a case-insensitive filesystem
# (Windows), a `candidate_id` that happens to collide with a real
# terminal-tree folder name (`mql5`, `config`, ...) would otherwise let
# `_safe_rmtree()` below delete part of the actual terminal
# installation instead of a throwaway staging copy. Nesting every
# staged project under this fixed, adapter-owned prefix means no
# `candidate_id` value can ever resolve onto a real terminal directory.
_STAGING_SUBDIR = "rtb-generation"


def _safe_rmtree(path: Path, *, owned_root: Path) -> None:
    """Fail-closed guard (task 11 remediation): refuses to `shutil.
    rmtree()` ANY directory that does not resolve under `owned_root` --
    this adapter's own dedicated `rtb-generation` staging root -- rather
    than silently skipping the removal. A reserved/ownership check, not
    merely a naming convention: even if a future edit to this module
    computed a staged path incorrectly, this is the last line of
    defense before an out-of-tree `rmtree()` could ever run."""
    resolved_path = Path(os.path.realpath(str(path)))
    if not resolved_path.is_relative_to(owned_root):
        raise GenerationConfigError(
            f"refusing to rmtree {path} -- it does not resolve under this adapter's own "
            f"dedicated staging root {owned_root}; a candidate_id must never be able to "
            "delete anything outside its own rtb-generation/<candidate_id> directory."
        )
    if resolved_path.is_dir():
        shutil.rmtree(resolved_path)


def make_real_compile_fn(approved: ApprovedTarget, staging_root: str | Path) -> CompileProjectFn:
    """Returns a `CompileProjectFn` that stages a scaffolded candidate's
    WHOLE project directory under `staging_root / "rtb-generation" /
    <candidate_id>` (task 11 remediation -- NEVER `staging_root`
    directly; `staging_root` itself must resolve under `approved`'s own
    research-terminal directory tree), compiles it via `rtb.tester.
    compile.compile_ea` UNCHANGED, copies the produced `.ex5` back next
    to the original `.mq5` in the workspace, then ALWAYS removes the
    staged copy (task 12 remediation -- `try`/`finally`, success OR
    failure) so nothing from a generated candidate ever lingers inside
    the real research-terminal tree.

    Raises `GenerationConfigError` fail-closed, BEFORE anything is
    staged, if `staging_root` does not resolve under `approved.path`'s
    own parent directory (threat matrix § "File staging into terminal
    tree") -- `compile_ea()` itself ALSO independently re-refuses an
    out-of-tree source with its own `GuardRefusal`, defense in depth."""
    research_root = Path(os.path.realpath(str(Path(approved.path).parent)))
    resolved_staging_root = Path(os.path.realpath(str(staging_root)))
    if not resolved_staging_root.is_relative_to(research_root):
        raise GenerationConfigError(
            f"staging_root {staging_root!r} (realpath {resolved_staging_root!r}) does not "
            f"resolve under approved terminal {approved.terminal_id!r}'s own directory tree "
            f"{research_root!r}; refusing to stage -- an out-of-tree staging root is never "
            "trusted just because `approved` itself is a valid research target."
        )

    dedicated_staging_root = resolved_staging_root / _STAGING_SUBDIR

    def _compile(mq5_path: Path) -> Path:
        mq5_path = Path(mq5_path)
        project_dir = mq5_path.parent.parent  # <candidate>/Experts/<id>.mq5 -> <candidate>/
        staged_project_dir = dedicated_staging_root / project_dir.name

        resolved_staged_project_dir = Path(os.path.realpath(str(staged_project_dir)))
        if not resolved_staged_project_dir.is_relative_to(dedicated_staging_root):
            raise GenerationConfigError(
                f"candidate directory name {project_dir.name!r} would stage outside this "
                f"adapter's own dedicated root {dedicated_staging_root}; refusing to stage."
            )

        if staged_project_dir.exists():
            _safe_rmtree(staged_project_dir, owned_root=dedicated_staging_root)
        dedicated_staging_root.mkdir(parents=True, exist_ok=True)
        shutil.copytree(project_dir, staged_project_dir)

        try:
            staged_mq5_path = staged_project_dir / "Experts" / mq5_path.name
            staged_ex5_path = compile_ea(approved, staged_mq5_path)

            final_ex5_path = mq5_path.with_suffix(".ex5")
            shutil.copyfile(staged_ex5_path, final_ex5_path)
            return final_ex5_path
        finally:
            # Task 12 remediation: the staged copy is removed on BOTH
            # the success path (return above) and any exception raised
            # by `compile_ea()` -- nothing generated ever leaks into the
            # real research-terminal tree.
            _safe_rmtree(staged_project_dir, owned_root=dedicated_staging_root)

    return _compile


def make_real_smoke_fn(
    approved: ApprovedTarget,
    *,
    symbol: str,
    period: str,
    from_date: date,
    to_date: date,
    min_trades: int,
) -> SmokeBacktestFn:
    """Returns a `SmokeBacktestFn` wrapping `rtb.tester.backtest.
    run_backtest` + `rtb.tester.report.parse_report`.

    `from_date`/`to_date`/`min_trades` are all REQUIRED keyword-only
    arguments -- no silent smoke window (`SmokeConfig` discipline,
    design § "Compile / smoke boundary reuse"). Raises
    `GenerationConfigError` fail-closed if `min_trades` is not a real
    `int` >= 1 (a `0` threshold would make the produced-zero-trades
    dud-rejection path unreachable, silently voiding the sanity
    check)."""
    if isinstance(min_trades, bool) or not isinstance(min_trades, int) or min_trades < 1:
        raise GenerationConfigError(
            f"make_real_smoke_fn() requires min_trades as a real int >= 1, got {min_trades!r}"
        )

    def _smoke(ex5_path: Path) -> SmokeReport:
        report_path = run_backtest(
            approved,
            ex5_path,
            symbol=symbol,
            period=period,
            from_date=from_date,
            to_date=to_date,
        )
        report = parse_report(report_path)
        trades = report.metrics.total_trades
        passed = trades >= min_trades
        messages = (
            ()
            if passed
            else (
                f"smoke backtest produced {trades} trade(s), below the required minimum "
                f"{min_trades}",
            )
        )
        return SmokeReport(passed=passed, trades=trades, messages=messages)

    return _smoke


# MT5 likely writes tester `Print()`/`PrintFormat()` output under
# `<terminal_dir>/Tester/logs/<yyyymmdd>.log` (or a per-agent
# subfolder) for a portable install (design-slice3.md § "Open
# Questions") -- NOT confirmed against a real terminal in this slice.
_DIAGNOSTIC_LOG_SUBDIR = ("Tester", "logs")
_DIAGNOSTIC_LOG_DATE_FORMAT = "%Y%m%d"


def _read_diagnostic_log_text(log_path: Path) -> str:
    """Best-effort text read, mirroring `rtb.tester.report`'s own
    BOM-first-then-UTF-8-fallback decode discipline (design-slice3.md §
    "Real adapter seam" -- plausibly UTF-16LE like `report.htm`, per
    that same "Open Questions" entry, NOT confirmed)."""
    raw = log_path.read_bytes()
    if raw.startswith(codecs.BOM_UTF16_LE):
        return raw.decode("utf-16-le")
    if raw.startswith(codecs.BOM_UTF16_BE):
        return raw.decode("utf-16-be")
    if raw.startswith(codecs.BOM_UTF8):
        return raw.decode("utf-8-sig")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("utf-16-le")


def make_real_diagnostic_fn(
    approved: ApprovedTarget,
    *,
    symbol: str,
    period: str,
    from_date: date,
    to_date: date,
) -> DiagnosticBacktestFn:
    """Returns a `DiagnosticBacktestFn` (change `rtb-flow-generation-
    front`, Slice 3, design-slice3.md § "Real adapter seam") that runs a
    backtest with `InpDiagnosticMode` forced `True` via `rtb.tester.
    backtest.run_backtest(..., inputs=...)` UNCHANGED, then locates and
    reads back whatever text MT5 wrote for that run's `Print()`/
    `PrintFormat()` output.

    GATED, UNEXECUTED by any default test -- constructed solely by the
    one `@pytest.mark.real_terminal` test, same discipline as
    `make_real_compile_fn`/`make_real_smoke_fn`. The exact diagnostic
    log file location/encoding are NOT pinned by design (see this
    module's own docstring, "Open Questions") -- `_DIAGNOSTIC_LOG_
    SUBDIR`'s guessed location is confirmed only once the gated live
    test is actually exercised against a real terminal."""

    def _diagnostic(ex5_path: Path) -> str:
        run_backtest(
            approved,
            ex5_path,
            symbol=symbol,
            period=period,
            from_date=from_date,
            to_date=to_date,
            inputs={"InpDiagnosticMode": True},
        )
        terminal_dir = Path(approved.path).parent
        log_dir = terminal_dir.joinpath(*_DIAGNOSTIC_LOG_SUBDIR)
        candidate_names = sorted(
            (
                current_date.strftime(_DIAGNOSTIC_LOG_DATE_FORMAT) + ".log"
                for current_date in (from_date, to_date, date.today())
            ),
            reverse=True,
        )
        for candidate_name in candidate_names:
            candidate_path = log_dir / candidate_name
            if candidate_path.is_file():
                return _read_diagnostic_log_text(candidate_path)
        raise GenerationConfigError(
            f"no diagnostic-mode tester log found under {log_dir} for any of "
            f"{candidate_names!r} -- the real diagnostic-log source location is an "
            "unverified Open Question (design-slice3.md); this adapter's guess did not "
            "resolve against this real terminal."
        )

    return _diagnostic
