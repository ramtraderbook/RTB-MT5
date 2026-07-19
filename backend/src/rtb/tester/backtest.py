"""Single strategy-tester backtest run (PR4, Phase 2).

`run_backtest()` is the ONLY public entry point this module adds. Like
`compile.py` (PR3), it never spawns a process directly — this module
imports no `subprocess`/`os.system`/`os.startfile`/..., and contains
no research-terminal or MetaEditor executable-name literal (standing
structural no-unguarded-spawn gate,
`backend/tests/test_tester_structural_guard.py`). Every actual spawn
goes through `rtb.tester.process.launch()`, completely unmodified by
this PR — the exact same choke-point pattern PR3 established for
compilation.

## Flow

`run_backtest()` requires a pre-minted `guard.ApprovedTarget` (spec
`backtest-single-run`, requirement "Backtest passes through the
guard") — obtain one via `guard.approve(registry, terminal_id)` first.
A caller with only an `audit_readonly` (or any other non-research)
terminal id can never construct a valid `approved` in the first place,
so it never reaches this function at all, and the research terminal's
executable is never launched.

Given `approved`, this function:

1. Creates an isolated per-job working directory (`cwd`, or a fresh
   `jobs_root/<uuid4>` if `cwd` is omitted — same pattern as
   `process.launch()` itself and `compile.py`).
2. Builds a `config_gen.BacktestConfig` and writes a tester-section-only
   `.ini` (`config_gen.write_tester_ini()`) plus, if EA `inputs` were
   given, a `.set` file (`config_gen.write_ea_set_file()`) into that
   job directory.
3. Calls `process.launch(approved, args=["/config:<ini>"], ...)`.
   Unlike PR3's MetaEditor, the research terminal's exit code in
   tester mode IS a meaningful success/failure signal (donor
   convention) — this call uses `launch()`'s default
   `check_exit_code=True`, so a non-zero exit already raises
   `ProcessLaunchError` inside `launch()` itself.
4. Catches `ProcessLaunchError` (raised by `launch()` on a timeout or,
   per step 3, a non-zero exit) and re-raises it as `BacktestError` —
   this module's own typed failure — so callers of `run_backtest()`
   never have to know about `process.py`'s internal error type (spec
   requirement: timeout/non-zero exit "surfaced" as a clear backtest
   error, not swallowed).
5. Independently verifies the expected report file actually exists on
   disk before returning its path — never trusts the exit code alone
   for that (design's "Success detection" decision, same discipline as
   PR3's `.ex5` check): a `0` exit code with no report is STILL a
   failure, raised as `BacktestError` (spec `backtest-single-run`,
   requirement "Successful run verifies report produced").

## Report path

Per design's Key Contracts ("Report format": `Report=<job>\\report.xml`
-> SpreadsheetML parsed via `xml.etree`), the report is always written
to `<job_dir>/report.xml` — a fixed filename this module controls, not
a caller-supplied name. Report PARSING itself (SpreadsheetML ->
`BacktestMetrics`/`TesterDeal`) is out of scope for this PR — that is
PR5's `report.py`.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import date
from pathlib import Path

from rtb.tester import process
from rtb.tester.config_gen import BacktestConfig, write_ea_set_file, write_tester_ini
from rtb.tester.errors import BacktestError, ProcessLaunchError
from rtb.tester.guard import DEFAULT_RESEARCH_PREFIX, ApprovedTarget

__all__ = ["run_backtest"]

_INI_FILENAME = "tester.ini"
_SET_FILENAME = "tester.set"
_REPORT_FILENAME = "report.xml"


def run_backtest(
    approved: ApprovedTarget,
    ex5_path: str | Path,
    *,
    symbol: str,
    period: str,
    from_date: date,
    to_date: date,
    inputs: Mapping[str, object] | None = None,
    deposit: float = 10000.0,
    currency: str = "USD",
    leverage: int = 100,
    model: int = 1,
    symbol_suffix: str = "",
    runner: process.ProcessRunner | None = None,
    research_prefix: str = DEFAULT_RESEARCH_PREFIX,
    jobs_root: str | Path = process.DEFAULT_JOBS_ROOT,
    cwd: str | Path | None = None,
    timeout: float = 300,
) -> Path:
    """Run ONE backtest for `ex5_path` on `symbol`/`period` between
    `from_date` and `to_date`, routed through the guard + the single
    process-control choke point (`process.launch()`).

    `approved` MUST be a `guard.ApprovedTarget` for the RESEARCH
    terminal the backtest runs on — a raw string/path (or any other
    type) is rejected with `TypeError` before anything is touched, the
    same defense-in-depth pattern as `process.launch()` and
    `compile.compile_ea()`.

    Returns the path to the produced report (`<job_dir>/report.xml`)
    on success. Raises `BacktestError` when: the run times out; the
    run exits non-zero; or the run completes but no report file was
    produced — never a silent/partial success. Raises `GuardRefusal`
    if `approved` was never actually authorized for research mode
    (delegated to `guard.approve()`/`ApprovedTarget.__init__`, both
    unmodified by this PR) before `run_backtest()` is ever reached.
    """
    if not isinstance(approved, ApprovedTarget):
        raise TypeError(
            "run_backtest() requires a guard.ApprovedTarget, got "
            f"{type(approved).__name__!r}; obtain one via guard.approve() "
            "first."
        )

    job_dir = Path(cwd) if cwd is not None else Path(jobs_root) / str(uuid.uuid4())
    job_dir.mkdir(parents=True, exist_ok=True)

    report_path = job_dir / _REPORT_FILENAME
    ini_path = job_dir / _INI_FILENAME
    set_path = job_dir / _SET_FILENAME

    config = BacktestConfig(
        expert=str(ex5_path),
        symbol=symbol,
        symbol_suffix=symbol_suffix,
        period=period,
        from_date=from_date,
        to_date=to_date,
        report=str(report_path),
        deposit=deposit,
        currency=currency,
        leverage=leverage,
        model=model,
    )
    write_tester_ini(config, ini_path)
    write_ea_set_file(inputs or {}, set_path)

    try:
        # Unlike PR3's MetaEditor (whose exit code is a compiled-file
        # COUNT), the research terminal's exit code in tester mode IS
        # a meaningful success/failure signal (donor convention) — the
        # default `check_exit_code=True` is correct here, so a
        # non-zero exit already raises `ProcessLaunchError` below.
        process.launch(
            approved,
            runner=runner,
            args=[f"/config:{ini_path}"],
            cwd=job_dir,
            timeout=timeout,
            research_prefix=research_prefix,
            jobs_root=jobs_root,
        )
    except ProcessLaunchError as exc:
        raise BacktestError(
            f"backtest run for {ex5_path!r} on {symbol!r} failed: {exc}"
        ) from exc

    if not report_path.exists():
        raise BacktestError(
            f"backtest run for {ex5_path!r} on {symbol!r} completed but "
            f"produced no report at {report_path!r}; the exit code alone is "
            "never trusted — this is reported as a failure, not a silent "
            "success."
        )

    return report_path
