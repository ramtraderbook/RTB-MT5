"""Real compile/smoke/diagnostic adapter factories (change
`rtb-flow-generation-front`, Slice 2 (`make_real_compile_fn`/
`make_real_smoke_fn`) + Slice 3 (`make_real_diagnostic_fn`), design §
"Compile / smoke boundary reuse" / design-slice3.md § "Real adapter
seam"; hardened by change `rtb-flow-slice2-loop-adapters-hardening`,
design.md § D1 -- see that decision's own docstring below for the
staging fix this module's smoke/diagnostic adapters needed).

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
relative-include-resolution question.

## D1 -- the real adapter boundary (design.md, hardening change)

`rtb.tester.backtest._relativize_expert()` (`backtest.py:166-186`,
invoked at `:250` BEFORE any copy) fails closed with `BacktestError`
unless the `.ex5` handed to `run_backtest()` resolves under
`<terminal_dir>/MQL5/Experts` -- MT5 prepends `Experts\\` to `Expert=`
itself, so an absolute or differently-rooted value is never found
(confirmed real-terminal incident). `make_real_compile_fn()` keeps
returning the WORKSPACE `.ex5` (the loop's own artifact contract;
`rtb.flow.verification` depends on that exact path), so
`make_real_smoke_fn`/`make_real_diagnostic_fn` each stage their OWN
temporary copy of that `.ex5` under `<terminal_dir>/MQL5/Experts/
<_STAGING_SUBDIR>/<candidate_id>/<name>.ex5` for the duration of ONE run
via `_stage_ex5_for_backtest()` below, reusing the SAME
`_STAGING_SUBDIR`/`_safe_rmtree` ownership discipline
`make_real_compile_fn()` already established -- never a second cleanup
idiom. Keyed on `candidate_id`, not `strategy_id` (see
`_stage_ex5_for_backtest()`'s own docstring, #6 -- round 3, cross-agent
Judgment Day, parent-verification follow-up)."""

from __future__ import annotations

import codecs
import hashlib
import logging
import math
import os
import shutil
from dataclasses import replace
from datetime import date
from pathlib import Path

from rtb.flow.deps import (
    AuthoringInputMap,
    CompileProjectFn,
    SmokeReport,
    VerificationDiagnosticBacktestFn,
    VerificationSmokeBacktestFn,
)
from rtb.flow.errors import GenerationConfigError
from rtb.flow.workspace_paths import reject_reserved_windows_device_name
from rtb.tester.backtest import _reject_pending_namespace, run_backtest
from rtb.tester.compile import compile_ea
from rtb.tester.guard import ApprovedTarget, assert_write_destination_approved
from rtb.tester.pending_registry import PendingRegistryAuthority
from rtb.tester.report import parse_report

__all__ = [
    "diagnostic_log_text_for_this_run",
    "make_real_compile_fn",
    "make_real_diagnostic_fn",
    "make_real_smoke_fn",
]

# The DEDICATED subdirectory this adapter owns under `staging_root`
# (task 11 remediation): staging must NEVER happen directly at
# `staging_root / candidate_id` -- on a case-insensitive filesystem
# (Windows), a `candidate_id` that happens to collide with a real
# terminal-tree folder name (`mql5`, `config`, ...) would otherwise let
# `_safe_rmtree()` below delete part of the actual terminal
# installation instead of a throwaway staging copy. Nesting every
# staged project under this fixed, adapter-owned prefix means no
# `candidate_id` value can ever resolve onto a real terminal directory.
#
# `_stage_ex5_for_backtest()` (D1, below) reuses this SAME name for its
# OWN staging root, nested instead under `<terminal_dir>/MQL5/Experts/`
# -- the location `_relativize_expert()` actually requires -- rather
# than inventing a second staging-subdirectory convention.
_STAGING_SUBDIR = "rtb-generation"


def _safe_rmtree(path: Path, *, owned_root: Path) -> None:
    """Fail-closed guard (task 11 remediation): refuses to `shutil.
    rmtree()` ANY directory that does not resolve under `owned_root` --
    this adapter's own dedicated `rtb-generation` staging root -- rather
    than silently skipping the removal. A reserved/ownership check, not
    merely a naming convention: even if a future edit to this module
    computed a staged path incorrectly, this is the last line of
    defense before an out-of-tree `rmtree()` could ever run.

    W2 (design.md ledger, hardening change): a stray FILE (not a
    directory) sitting at `path` used to be silently left in place --
    only `resolved_path.is_dir()` was ever checked, so a caller
    depending on `path` being GONE afterward (`make_real_compile_fn`'s
    own "clear this slot before `copytree()`" use, immediately below)
    would go on to call `shutil.copytree()` against a destination that
    still existed as a file, raising a raw `FileExistsError` outside
    this module's documented taxonomy. A FILE at `path` is now removed
    too, subject to the SAME containment guard above."""
    resolved_path = Path(os.path.realpath(str(path)))
    if not resolved_path.is_relative_to(owned_root):
        raise GenerationConfigError(
            f"refusing to rmtree {path} -- it does not resolve under this adapter's own "
            f"dedicated staging root {owned_root}; a candidate_id must never be able to "
            "delete anything outside its own rtb-generation/<candidate_id> directory."
        )
    if resolved_path.is_dir():
        shutil.rmtree(resolved_path)
    elif resolved_path.is_file():
        resolved_path.unlink()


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

    # Change `tester-write-containment`. The check above verifies
    # `staging_root` resolves under the terminal's OWN realpath -- but
    # under a root junction BOTH sides resolve into the redirected
    # tree, so it passes and `copytree` below writes a whole candidate
    # project into a demo or live terminal. A blind judge caught this,
    # and caught a comment elsewhere claiming this function already
    # performed the prefix check. It did not.
    assert_write_destination_approved(resolved_staging_root, approved)

    dedicated_staging_root = resolved_staging_root / _STAGING_SUBDIR

    def _compile(mq5_path: Path) -> Path:
        mq5_path = Path(mq5_path)
        project_dir = mq5_path.parent.parent  # <candidate>/Experts/<id>.mq5 -> <candidate>/
        # M1b (design.md ledger, hardening change): an EMPTY (or `.`/`..`)
        # `project_dir.name` collapses `staged_project_dir` onto
        # `dedicated_staging_root` ITSELF -- `dedicated_staging_root / ""`
        # is `dedicated_staging_root`. The containment check just below
        # then passes VACUOUSLY (a path is always `is_relative_to` itself),
        # and `_safe_rmtree(staged_project_dir, owned_root=
        # dedicated_staging_root)` would go on to `rmtree()` the OWNED
        # ROOT ITSELF -- wiping every OTHER candidate's staged copy
        # concurrently in progress under the same `dedicated_staging_root`.
        # Rejected explicitly, before any of that math runs.
        if not project_dir.name or project_dir.name in {".", ".."}:
            raise GenerationConfigError(
                f"mq5_path {mq5_path} yields an empty or non-safe candidate directory name "
                f"(project_dir={project_dir}); refusing to stage -- such a name would collapse "
                "onto this adapter's own dedicated staging root itself."
            )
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

        try:
            # M1a (design.md ledger, hardening change): `shutil.
            # copytree()` used to run OUTSIDE this `try`/`finally` --
            # copytree() can fail PARTWAY through a large project
            # directory (disk full, a permission error on one file among
            # many), and that partial, incomplete copy used to be left
            # behind under `staged_project_dir` with NO cleanup at all,
            # since the exception propagated before the `finally` below
            # was ever entered. Moved inside so the SAME cleanup that
            # already covers `compile_ea()`'s own failure also covers a
            # partial `copytree()`.
            shutil.copytree(project_dir, staged_project_dir)
            staged_mq5_path = staged_project_dir / "Experts" / mq5_path.name
            staged_ex5_path = compile_ea(approved, staged_mq5_path)

            final_ex5_path = mq5_path.with_suffix(".ex5")
            shutil.copyfile(staged_ex5_path, final_ex5_path)
            return final_ex5_path
        finally:
            # Task 12 remediation, widened by M1a above: the staged copy
            # is removed on EVERY exit -- success, a `copytree()` failure,
            # or a `compile_ea()` failure -- nothing generated ever leaks
            # into the real research-terminal tree.
            _safe_rmtree(staged_project_dir, owned_root=dedicated_staging_root)

    return _compile


def _stage_ex5_for_backtest(ex5_path: Path, approved: ApprovedTarget) -> tuple[Path, Path]:
    """D1 (design.md ledger, hardening change) -- see this module's own
    docstring for the full rationale. Materializes a TEMPORARY copy of
    `ex5_path` under `<terminal_dir>/MQL5/Experts/<_STAGING_SUBDIR>/
    <candidate_id>/<ex5_path.name>` so `rtb.tester.backtest.
    run_backtest()`'s own `_relativize_expert()` can resolve it -- the
    WORKSPACE `.ex5` `make_real_compile_fn()` returns never resolves
    there on its own.

    #6 (round 3, cross-agent Judgment Day, parent-verification
    follow-up -- staging key collision): keys the staging directory on
    `candidate_id` (`project_dir.name`, derived the SAME way
    `make_real_compile_fn()` derives its own `project_dir` twelve lines
    above: `ex5_path.parent.parent`, i.e. `<candidate>/Experts/<strategy_
    id>.ex5` -> `<candidate>/`), NOT `ex5_path.stem` (= `strategy_id`),
    which the ORIGINAL D1 fix used. Two DIFFERENT candidates sharing the
    same `strategy_id` (a routine case -- the same design re-attempted
    across `candidate_id`s) would otherwise collide on ONE staging
    directory and stomp each other's `.ex5`, so one candidate's SMOKE/
    SEMANTIC evidence could silently come from ANOTHER candidate's
    binary. The SAME M1b empty/`.`/`..` rejection `make_real_compile_fn`
    already applies to `project_dir.name` is applied here too.

    #7 (round 3): `reject_reserved_windows_device_name()` (D6) was never
    wired into this path -- a `candidate_id` shaped like a Windows
    reserved device name (`con`, `nul`, ...) reached `mkdir()` and
    crashed untyped instead of raising this module's own
    `GenerationConfigError`. Guarded on `project_dir.name` -- the SAME
    segment `#6` above now keys staging on.

    Returns `(staged_ex5_path, staged_candidate_dir)`; the caller MUST
    remove `staged_candidate_dir` (via `_safe_rmtree`, the SAME ownership
    discipline `make_real_compile_fn()` already established) in a
    `finally` block once the backtest run completes -- this function
    itself only cleans up a staging attempt that FAILS inside this
    function (see the `try`/`except` below, #5); a SUCCESSFUL stage
    hands `staged_candidate_dir` to the caller for the normal
    end-of-run cleanup, mirroring `make_real_compile_fn()`'s own
    stage-then-caller-cleans-up shape."""
    ex5_path = Path(ex5_path)
    project_dir = ex5_path.parent.parent  # <candidate>/Experts/<strategy_id>.ex5 -> <candidate>/
    if not project_dir.name or project_dir.name in {".", ".."}:
        # Mirrors M1b's guard in `make_real_compile_fn()`: an empty/
        # non-safe candidate directory name would collapse
        # `staged_candidate_dir` onto `experts_staging_root` itself.
        raise GenerationConfigError(
            f"ex5_path {ex5_path} yields an empty or non-safe candidate directory name "
            f"(project_dir={project_dir}); refusing to stage."
        )
    reject_reserved_windows_device_name(project_dir.name, error_type=GenerationConfigError)

    terminal_dir = Path(os.path.realpath(str(Path(approved.path).parent)))

    experts_staging_root = Path(
        os.path.realpath(str(terminal_dir / "MQL5" / "Experts" / _STAGING_SUBDIR))
    )
    staged_candidate_dir = experts_staging_root / project_dir.name

    resolved_staged_candidate_dir = Path(os.path.realpath(str(staged_candidate_dir)))
    if not resolved_staged_candidate_dir.is_relative_to(experts_staging_root):
        raise GenerationConfigError(
            f"candidate directory name {project_dir.name!r} would stage outside this "
            f"adapter's own dedicated root {experts_staging_root}; refusing to stage."
        )

    # Change `tester-write-containment`: the resolved DESTINATION,
    # checked against the PREFIX. The containment check above compares
    # `staged_candidate_dir` against `experts_staging_root` -- both
    # computed from the same terminal directory, so a junction moves
    # them together and that comparison passes vacuously. It bounds the
    # candidate NAME, not the tree.
    assert_write_destination_approved(staged_candidate_dir, approved)

    if staged_candidate_dir.exists():
        _safe_rmtree(staged_candidate_dir, owned_root=experts_staging_root)

    # #5 (round 3 -- M1a reintroduced): this function used to run its own
    # `mkdir()`/`copyfile()` with NO `try`/`finally` of its own, relying
    # entirely on the CALLER's own `try`/`finally` (`make_real_smoke_fn`/
    # `make_real_diagnostic_fn`, below) to clean up `staged_candidate_dir`
    # -- but BOTH callers only enter their `try:` block AFTER this
    # function already RETURNS, so a failure INSIDE this function itself
    # (a missing source `ex5_path`, a permission error mid-copy, ...) left
    # the just-`mkdir()`'d `staged_candidate_dir` behind with nothing to
    # ever clean it up -- the SAME defect M1a already fixed on the
    # compile side (`make_real_compile_fn`, above), reintroduced here.
    # Fixed the SAME way: this function now owns its OWN cleanup on any
    # failure of its own staging attempt; a SUCCESSFUL return still hands
    # `staged_candidate_dir` to the caller's own `finally` for the NORMAL
    # end-of-run cleanup (this function itself never removes a
    # successfully-staged copy).
    try:
        staged_candidate_dir.mkdir(parents=True, exist_ok=True)
        staged_ex5_path = staged_candidate_dir / ex5_path.name
        shutil.copyfile(ex5_path, staged_ex5_path)
    except BaseException:
        _safe_rmtree(staged_candidate_dir, owned_root=experts_staging_root)
        raise
    return staged_ex5_path, staged_candidate_dir


def _validated_authoring_deposit(deposit: float) -> float:
    """Return a finite positive authoring capital before any tester call."""
    if isinstance(deposit, bool) or not isinstance(deposit, (int, float)):
        raise GenerationConfigError(
            f"authoring deposit must be a finite positive number, got {deposit!r}"
        )
    resolved = float(deposit)
    if not math.isfinite(resolved) or resolved <= 0:
        raise GenerationConfigError(
            f"authoring deposit must be a finite positive number, got {deposit!r}"
        )
    return resolved


def make_real_smoke_fn(
    approved: ApprovedTarget,
    *,
    symbol: str,
    period: str,
    from_date: date,
    to_date: date,
    min_trades: int,
    pending_registry_authority: PendingRegistryAuthority | None = None,
    deposit: float = 10_000.0,
    report_sink: object | None = None,
    report_identity: object | None = None,
) -> VerificationSmokeBacktestFn:
    """Returns a `SmokeBacktestFn` wrapping `rtb.tester.backtest.
    run_backtest` + `rtb.tester.report.parse_report`.

    `from_date`/`to_date`/`min_trades` are all REQUIRED keyword-only
    arguments -- no silent smoke window (`SmokeConfig` discipline,
    design § "Compile / smoke boundary reuse"). Raises
    `GenerationConfigError` fail-closed if `min_trades` is not a real
    `int` >= 1 (a `0` threshold would make the produced-zero-trades
    dud-rejection path unreachable, silently voiding the sanity
    check).

    D1 (design.md ledger, hardening change): the `.ex5` `run_backtest()`
    is called with is a TEMPORARY staged copy under `<terminal_dir>/
    MQL5/Experts/...` (`_stage_ex5_for_backtest()`), always removed in
    `finally` -- see this module's own docstring for why the WORKSPACE
    `.ex5` alone could never reach `run_backtest()` successfully."""
    if isinstance(min_trades, bool) or not isinstance(min_trades, int) or min_trades < 1:
        raise GenerationConfigError(
            f"make_real_smoke_fn() requires min_trades as a real int >= 1, got {min_trades!r}"
        )
    resolved_deposit = _validated_authoring_deposit(deposit)

    def _smoke(ex5_path: Path, inputs: AuthoringInputMap) -> SmokeReport:
        _reject_pending_namespace(inputs)
        custody = {}
        if pending_registry_authority is not None:
            pending_registry_authority.recheck()
            custody["pending_registry_authority"] = pending_registry_authority
        staged_ex5_path, staged_candidate_dir = _stage_ex5_for_backtest(ex5_path, approved)
        experts_staging_root = staged_candidate_dir.parent
        try:
            report_path = run_backtest(
                approved,
                staged_ex5_path,
                symbol=symbol,
                period=period,
                from_date=from_date,
                to_date=to_date,
                inputs=inputs,
                deposit=resolved_deposit,
                **custody,
            )
        finally:
            _safe_rmtree(staged_candidate_dir, owned_root=experts_staging_root)
        report = parse_report(report_path)
        _emit_operator_report(report, report_sink, report_identity, stage="smoke")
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


def _snapshot_log(log_path: Path) -> tuple[int, int, str] | None:
    """#8 (round 3, cross-agent Judgment Day, parent-verification
    follow-up -- W1's freshness predicate was unsound): returns
    `(size, mtime_ns, content_sha256)` for `log_path`, or `None` if it
    does not currently exist as a regular file. `st_mtime_ns` is used
    (not the float-seconds `st_mtime` the original W1 fix compared)
    because a rewrite that lands within the SAME timer-resolution tick as
    the pre-run snapshot can leave `st_mtime`/`st_mtime_ns` UNCHANGED on
    some filesystems/hosts -- confirmed on this host: a freshly-written
    file's mtime compared strictly-greater-than its own pre-write
    snapshot can be `False`. Size is snapshotted alongside it for exactly
    that reason: a log that GREW is evidence of a rewrite even when mtime
    granularity cannot prove one.

    `content_sha256` is the THIRD field, and it answers a question size
    and mtime together cannot: a file that grew was either APPENDED to
    (the prefix survives, and only the tail is this run's) or REWRITTEN
    longer (the prefix is gone, and all of it is this run's). Both look
    identical to `current_size > previous_size`. Digesting the pre-run
    content lets `diagnostic_log_text_for_this_run()` DISTINGUISH them by
    checking whether the post-run prefix still hashes to this value,
    rather than assuming whichever case happens to be more common. Note
    the digest covers the whole pre-run file, so the comparison is
    against `raw[:previous_size]` -- the region the pre-run file
    occupied."""
    if not log_path.is_file():
        return None
    try:
        # Size comes from the bytes actually hashed, never from a
        # separate `stat()`: the two can disagree if the file changes
        # between the calls, and the whole point of the digest is that it
        # covers EXACTLY the first `size` bytes it is later compared
        # against.
        raw = log_path.read_bytes()
        mtime_ns = log_path.stat().st_mtime_ns
    except OSError:
        return None
    return (len(raw), mtime_ns, hashlib.sha256(raw).hexdigest())


def _decode_diagnostic_log_bytes(raw: bytes, *, codec: str | None = None) -> str:
    """Best-effort decode, mirroring `rtb.tester.report`'s own
    BOM-first-then-UTF-8-fallback decode discipline (design-slice3.md §
    "Real adapter seam" -- plausibly UTF-16LE like `report.htm`, per
    that same "Open Questions" entry, NOT confirmed).

    `codec`, when supplied, SKIPS the BOM sniff and decodes with that
    codec directly. That is what makes it safe to decode a byte range
    taken from the MIDDLE of a file: a range starting past the BOM
    carries no BOM of its own, so sniffing it would mis-detect UTF-16
    content as UTF-8 (and, for a range whose bytes happen to decode
    cleanly as UTF-8, mis-decode it SILENTLY rather than raising)."""
    if codec is not None:
        return raw.decode(codec)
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


def _diagnostic_log_codec(raw: bytes) -> str:
    """The codec `_decode_diagnostic_log_bytes()` resolves for the WHOLE
    file `raw`, so a byte RANGE of that same file can be decoded with it
    instead of being re-sniffed on its own.

    The BOM-less fallback is decided against the FULL file too, not just
    the range. That matters: a BOM-less UTF-16LE log decodes ASCII as
    `X\\x00`, and a NUL byte is perfectly valid UTF-8 -- so a tail taken
    in isolation can `decode("utf-8")` SUCCESSFULLY and yield a string
    full of NULs, silently, with no exception to fall back from. Deciding
    on the whole file makes the range inherit the answer the file's own
    bytes support."""
    if raw.startswith(codecs.BOM_UTF16_LE):
        return "utf-16-le"
    if raw.startswith(codecs.BOM_UTF16_BE):
        return "utf-16-be"
    if raw.startswith(codecs.BOM_UTF8):
        return "utf-8-sig"
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        return "utf-16-le"
    return "utf-8"


def _read_diagnostic_log_text(log_path: Path) -> str:
    """Whole-file read -- kept as the behaviour for every case where the
    entire file IS this run's own output (see
    `diagnostic_log_text_for_this_run()`)."""
    return _decode_diagnostic_log_bytes(log_path.read_bytes())


def diagnostic_log_text_for_this_run(
    log_path: Path, previous_snapshot: tuple[int, int, str] | None
) -> str | None:
    """The diagnostic-log text THIS run produced at `log_path`, given the
    `(size, mtime_ns, content_sha256)` snapshot `_snapshot_log()` took
    BEFORE the run -- or `None` when the file cannot be correlated to
    this run at all (the caller then moves on to the next candidate
    name).

    ## The defect this closes: FRESHNESS is not ATTRIBUTION

    The pre-run snapshot correlation (#8) proves the file was touched by
    this run. It does NOT prove every record IN it came from this run,
    and the previous implementation conflated the two: on the "grew"
    branch it returned the WHOLE file. MT5 names its tester log by DATE
    (`YYYYMMDD.log`) and APPENDS to it, so the second and every later
    diagnostic run on the same calendar day inherited every earlier
    run's records as if they were its own evidence.

    Measured against a real `research_01` terminal (2026-07-29), same
    30-day EURUSD M15 window, two identical consecutive runs:
    `records_observed` went `13056` -> `15168`, a growth of exactly
    `2112` -- and `2112` is precisely the window's own bar count (22
    trading days x 96 M15 bars). One run's real evidence is 2112
    records; the other 13056 were carried in from earlier runs that day.

    Why it matters, in both directions: the carried-in records were
    emitted by whatever EA ran earlier -- typically a DIFFERENT design.
    So another design's bars could VERIFY this one (evidence it never
    earned), another design's contradicting bar could REFUTE it (a false
    refutation, the direction `_verdict_for_matches()` deliberately
    fails closed on), and another run's structural violations
    (anti-lookahead, risk sizing, own-position telemetry) were
    attributed here. It also silently inflates the `records_observed`
    an operator reads.

    Note the accumulation is INVISIBLE in `example_match_counts`, which
    is why it survived: matches are counted by DISTINCT `bar_time`, and
    every run covers the same window, so the same bars simply repeat --
    the count held steady at `1007` across both runs above while
    `records_observed` grew. Only the record total moved.

    ## The rule

    Growth alone does NOT mean "appended": a file rewritten LONGER also
    grows, and then the prefix is this run's output rather than an
    earlier run's. Size and mtime cannot tell those apart, so the
    pre-run snapshot carries a content digest and the two cases are
    DISTINGUISHED rather than assumed:

    CONTENT decides. `size` and `mtime_ns` are not consulted at all --
    the digest strictly dominates both, and gating on them dropped real
    evidence in the cases they are blind to (an equal-length rewrite
    moves neither):

    - no pre-run file -> the whole file is this run's output;
    - content digest IDENTICAL to the pre-run file -> `None` (see the
      undecidability residual below);
    - content changed AND the first `previous_size` bytes still hash to
      the pre-run digest -> APPEND: only the bytes past `previous_size`
      are this run's, the surviving prefix belongs to earlier runs;
    - content changed and the prefix did NOT survive -> REWRITE: the
      prior content is genuinely gone, so the whole file is this run's.

    The digest is what makes every "the old content is gone" branch a
    CHECKED claim rather than an asserted one. Freshness signals alone
    (size, mtime) cannot support it, and saying it without checking is
    how the original defect read as correct.

    ## Residuals, disclosed rather than claimed closed

    - A run that writes content BYTE-IDENTICAL to what the file already
      held is indistinguishable from a run that wrote nothing. The
      filesystem cannot separate them, so this returns `None` and the
      caller raises -- refusing evidence that may have been genuine. That
      is the deliberate direction (the alternative is trusting bytes this
      run may not have produced, i.e. the defect above), and the failure
      is LOUD, never a silently wrong verdict. It is also not reachable
      through MT5's measured behaviour, which appends: a run that emits
      anything changes the content.
    - Slicing at `previous_size` lands on a character boundary as long as
      the pre-run file was COMPLETE when snapshotted. Nothing verifies
      that: if a prior writer were still flushing, `previous_size` could
      fall mid-code-unit in a UTF-16 log, and a misaligned even-length
      tail decodes silently (no exception) into text where no `RTB|`
      marker survives -- this run's real records would then read as
      NOT_OBSERVED. The adapter runs backtests sequentially behind a
      launch guard that refuses a foreign running terminal, so this is
      not reachable by the shipped call path; it is not structurally
      excluded either.
    - Two diagnostic runs appending to the SAME dated log concurrently
      would interleave, and a third party's append landing after
      `previous_size` is inside this run's tail with nothing to separate
      it. The same sequential-execution guard is the only thing
      preventing it.
    - `_diagnostic_log_codec`'s BOM-less fallback can classify a
      pure-ASCII BOM-less UTF-16LE log as UTF-8 (NUL bytes are valid
      UTF-8). That heuristic is inherited unchanged from the pre-existing
      whole-file read, not introduced here, and the real terminal's log
      is not in that shape (a live run parses 2112 records)."""
    current_snapshot = _snapshot_log(log_path)
    if current_snapshot is None:
        return None
    if previous_snapshot is None:
        # #8: did not exist before the run -- unambiguously new.
        return _read_diagnostic_log_text(log_path)

    # CONTENT decides, not the metadata. `size`/`mtime_ns` are kept in
    # the snapshot as diagnostics, but neither is consulted here: the
    # digest strictly dominates both. Size cannot see an equal-length
    # rewrite; mtime cannot see a rewrite that lands in the SAME
    # timer-resolution tick, which `_snapshot_log()`'s own docstring
    # records as CONFIRMED on this host. Gating on either therefore
    # DISCARDED a run's genuine evidence in exactly the cases they are
    # blind to -- an equal-size same-tick rewrite moved neither signal
    # and was dropped as "not this run's". The digest sees all of them.
    previous_size, _previous_mtime_ns, previous_digest = previous_snapshot
    _current_size, _current_mtime_ns, current_digest = current_snapshot

    if current_digest == previous_digest:
        # Byte-identical to the pre-run file. Whether this run wrote
        # nothing, or wrote content indistinguishable from what was
        # already there, is UNDECIDABLE from the filesystem -- the bytes
        # are the same either way, and no amount of metadata resolves it
        # (see the residual disclosed below; do NOT restate this as
        # "demonstrably an earlier run's", which the equal-content
        # rewrite makes false).
        #
        # Refusing is the fail-closed direction, and the direction is the
        # whole point: the permissive answer hands the parser bytes this
        # run may not have produced, which is the silent verdict
        # corruption this function exists to prevent. Refusing instead
        # surfaces a LOUD `GenerationConfigError` at the caller.
        return None

    # The content changed, so this run did write here. The only remaining
    # question is HOW MUCH of the file is its own.
    raw = log_path.read_bytes()
    # Re-derive from the bytes actually read rather than trusting the
    # snapshot: the file can change between the two, and a shrink would
    # make `previous_size` an out-of-range offset that silently yields an
    # EMPTY tail -- evidence loss reported as success.
    prefix_survived = (
        len(raw) > previous_size
        and hashlib.sha256(raw[:previous_size]).hexdigest() == previous_digest
    )
    if prefix_survived:
        # APPEND: the pre-run content is still sitting in front, so only
        # what follows it is this run's.
        return _decode_diagnostic_log_bytes(raw[previous_size:], codec=_diagnostic_log_codec(raw))
    # REWRITE: the pre-run content is not the prefix any more, so it is
    # genuinely gone and all of the file is this run's own output.
    return _decode_diagnostic_log_bytes(raw)


def make_real_diagnostic_fn(
    approved: ApprovedTarget,
    *,
    symbol: str,
    period: str,
    from_date: date,
    to_date: date,
    pending_registry_authority: PendingRegistryAuthority | None = None,
    deposit: float = 10_000.0,
    report_sink: object | None = None,
    report_identity: object | None = None,
) -> VerificationDiagnosticBacktestFn:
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
    test is actually exercised against a real terminal.

    D1 (design.md ledger, hardening change): same staged-`.ex5` fix as
    `make_real_smoke_fn` -- see this module's own docstring.

    W1 (design.md ledger, hardening change; predicate corrected round 3,
    cross-agent Judgment Day, parent-verification follow-up, #8): the
    candidate log file used to be chosen by DATE ALONE, with no
    correlation to THIS run -- a stale log already on disk from an
    EARLIER run (same symbol/period/day) could be returned as if it were
    this run's own evidence, with no signal that it was not. The
    ORIGINAL round-2 fix snapshotted each candidate's `st_mtime` before
    the run and required a STRICTLY NEWER mtime afterward -- unsound on
    a host where a same-tick rewrite leaves `st_mtime`/`st_mtime_ns`
    UNCHANGED (confirmed: `current_mtime > previous_mtime` was `False`
    for a genuinely fresh rewrite), which would DISCARD this run's own
    evidence as if it were stale.

    SUPERSEDED -- the paragraph below records how this predicate USED to
    work; `diagnostic_log_text_for_this_run()` is now the single
    authority and its own docstring states the current rule. The short
    version: neither size nor mtime is consulted any more (both are blind
    to an equal-length rewrite), the pre-run snapshot carries a content
    DIGEST, and the question answered is no longer "was this file touched
    by this run" but "which BYTES in it did this run produce". Superseded
    text follows.

    Each candidate's `(size, mtime_ns)` is
    snapshotted before the run (`_snapshot_log()`); a log is trusted
    as this run's own output if it is NEW (did not exist before), or its
    size GREW, or its `mtime_ns` advanced -- if none of those hold, this
    fails closed with a message naming the correlation failure, rather
    than either silently accepting a stale log OR silently discarding a
    fresh one."""

    resolved_deposit = _validated_authoring_deposit(deposit)

    def _diagnostic(ex5_path: Path, inputs: AuthoringInputMap) -> str:
        _reject_pending_namespace(inputs)
        custody = {}
        if pending_registry_authority is not None:
            pending_registry_authority.recheck()
            custody["pending_registry_authority"] = pending_registry_authority
        staged_ex5_path, staged_candidate_dir = _stage_ex5_for_backtest(ex5_path, approved)
        experts_staging_root = staged_candidate_dir.parent
        terminal_dir = Path(approved.path).parent
        log_dir = terminal_dir.joinpath(*_DIAGNOSTIC_LOG_SUBDIR)
        candidate_names = sorted(
            (
                current_date.strftime(_DIAGNOSTIC_LOG_DATE_FORMAT) + ".log"
                for current_date in (from_date, to_date, date.today())
            ),
            reverse=True,
        )
        # #8: snapshot BEFORE the run -- see this function's own
        # docstring, and `_snapshot_log()`'s own docstring, for the full
        # rationale.
        pre_run_snapshots: dict[str, tuple[int, int, str] | None] = {
            candidate_name: _snapshot_log(log_dir / candidate_name)
            for candidate_name in candidate_names
        }

        try:
            report_path = run_backtest(
                approved,
                staged_ex5_path,
                symbol=symbol,
                period=period,
                from_date=from_date,
                to_date=to_date,
                inputs={**inputs, "InpDiagnosticMode": True},
                deposit=resolved_deposit,
                **custody,
            )
        finally:
            _safe_rmtree(staged_candidate_dir, owned_root=experts_staging_root)

        for candidate_name in candidate_names:
            # Correlation AND attribution both live in the helper -- see
            # its docstring for why returning the whole file on the
            # "grew" branch was a defect, not a simplification.
            text = diagnostic_log_text_for_this_run(
                log_dir / candidate_name, pre_run_snapshots[candidate_name]
            )
            if text is not None:
                # The report is parsed ONLY when a sink was supplied.
                # This adapter's contract is to return log TEXT, and
                # parsing a report it does not otherwise need would add a
                # failure mode to the diagnostic path for every caller
                # that generates no report.
                _emit_operator_report(
                    None,
                    report_sink,
                    report_identity,
                    stage="diagnostic",
                    report_path=report_path,
                    journal_text=text,
                    design_root=Path(ex5_path).parent.parent,
                )
                return text
        raise GenerationConfigError(
            f"no diagnostic-mode tester log found under {log_dir} for any of "
            f"{candidate_names!r} whose evidence could be ATTRIBUTED to THIS run (#8: "
            "pre-run (size, mtime_ns, content_sha256) snapshot -- none was newly created, "
            "grown with a surviving prefix, or rewritten to different content; an mtime "
            "that moved without the content changing is a metadata-only touch and is not "
            "this run's output) -- the real diagnostic-log source location is an unverified "
            "Open Question (design-slice3.md); this adapter's guess did not resolve against "
            "this real terminal, or only a stale pre-existing log was found."
        )

    return _diagnostic


def _emit_operator_report(
    report: object | None,
    sink: object | None,
    identity: object | None,
    *,
    stage: str,
    report_path: Path | None = None,
    journal_text: str | None = None,
    design_root: Path | None = None,
) -> None:
    """Emit the operator report for one adapter run, when a sink was
    supplied.

    NO-OP WITHOUT A SINK, so with `report_sink` left at its `None`
    default both adapters behave exactly as they did before this
    existed -- same return values, same failure taxonomy, same staging
    and cleanup.

    DUCK-TYPED AND LOCALLY IMPORTED. `rtb.reporting` reaches
    `rtb.analytics`, which eagerly loads `pandas` and `numpy`; this
    module is imported by the MCP server's tool surface, where that cost
    would be paid on every startup regardless of whether any report is
    ever generated.

    THE DIAGNOSTIC PATH PASSES ITS JOURNAL. `journal_text` is the log
    this run actually produced (already attributed to this run by
    `diagnostic_log_text_for_this_run()`). It carries BOTH halves of the
    detector that found the defect this reporting work was commissioned
    around, but they are extracted differently and only one of them is
    free:

    - the REJECTED-ORDER appendix is harvested from the journal's plain
      `failed market ...[reason]` lines and needs nothing else;
    - the DECISION CROSS-CHECK needs the `SIGNAL_EVAL` records, and
      parsing those requires the kernel version the log was written by
      (`parse_diagnostic_log(..., expected_kernel_version=)` refuses a
      mismatch rather than guessing).

    THAT VERSION IS A PROPERTY OF THE DESIGN, NOT OF THE SERVER, which
    is why an earlier attempt to pass it in from the composition root
    was the wrong shape and left the cross-check permanently
    unavailable: there is no design bound at bootstrap, so the root has
    nothing to pass. It is read here instead, at call time, from the
    workspace's own `Include/RTB/StrategyContext.mqh` -- the same file
    and the same reader `rtb.flow.verification` uses, so the two cannot
    disagree about what version a run was built against.

    No integrity claim is made on it. Proving the workspace kernel is
    the audited one is `_verify_kernel_integrity()`'s job and this
    adapter does not run it; a tampered or stale copy makes the parse
    REFUSE, and the report then declares the cross-check unavailable.
    The version can cost the cross-check; it cannot buy a wrong
    verdict.

    A PARSE FAILURE DOWNGRADES, NEVER RAISES. A log this parser cannot
    read still yields a valid rejected-order appendix, so the
    cross-check alone is dropped and the rest of the report survives.

    A REPORTING FAILURE NEVER FAILS THE RUN: the smoke verdict and the
    diagnostic text are already computed when this is called, and losing
    either to a rendering error would be strictly worse than losing the
    report.
    """
    if sink is None:
        return
    try:
        from rtb.reporting import RunIdentity

        parsed = report
        if parsed is None:
            if report_path is None:
                return
            parsed = parse_report(report_path)
        # THE ADAPTER NAMES THE STAGE, because the adapter is the only
        # thing that knows which one ran. This used to be dropped on the
        # floor -- `stage` reached the log message below and nothing
        # else -- while the MCP launcher stamped every identity it built
        # with a flat `"mcp"`. So a smoke run and a semantic verification
        # produced reports named `mcp-<stamp>.html` and were
        # indistinguishable in the index, on the one column that exists
        # to tell them apart. `"mcp"` was never a stage either: it named
        # the SURFACE that launched the process, a property of the server
        # rather than of the measurement, which is the same category
        # error `make_real_diagnostic_fn` documents for the kernel
        # version.
        #
        # AUTHORITATIVE, not a fallback for an absent value. The launcher
        # no longer declares a stage at all, so there is nothing to
        # override in practice; stating it this way keeps the field with
        # exactly one writer, at the point of the fact.
        resolved = replace(
            identity if identity is not None else RunIdentity(), stage=stage
        )
        sink.emit_backtest(
            parsed,
            resolved,
            journal_text=journal_text,
            signal_evals=_signal_evals_for_report(journal_text, design_root),
        )
    except Exception:
        logging.getLogger(__name__).exception(
            "operator report generation failed for the %s adapter", stage
        )


def _signal_evals_for_report(journal_text: str | None, design_root: Path | None):
    """The `SIGNAL_EVAL` records in `journal_text`, or `None`.

    `None` means the cross-check could not run and the report says so;
    an empty tuple would mean "the log was read and contained no
    decision", which is a different and much stronger claim. The
    distinction is honoured all the way to the page.

    The kernel version is read from `design_root`'s own workspace copy,
    the same file `rtb.flow.verification` reads -- see
    `make_real_diagnostic_fn`'s docstring for why it belongs here rather
    than on a server flag, and for why reading it makes no integrity
    claim.

    Returns `None` rather than raising on ANY failure: an unreadable
    workspace, a version mismatch, a malformed log. The report's other
    sections are unaffected by a log this parser cannot read, and losing
    a whole report over one unreadable section would be the worse trade.
    """
    if not journal_text or design_root is None:
        return None
    try:
        from rtb.flow.diagnostics import extract_signal_evals, parse_diagnostic_log
        from rtb.flow.verification import read_workspace_kernel_version

        kernel_version = read_workspace_kernel_version(design_root)
        return extract_signal_evals(
            parse_diagnostic_log(journal_text, expected_kernel_version=kernel_version)
        )
    except Exception:
        logging.getLogger(__name__).warning(
            "the decision cross-check could not read %s's kernel version or parse its "
            "diagnostic log; the report will declare that section unavailable",
            design_root,
            exc_info=True,
        )
        return None
