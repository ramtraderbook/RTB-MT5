"""Strategy Tester runner (Phase 2) — public API.

Every terminal spawn under this package funnels through ONE guarded
choke point: `guard.approve()` mints an `ApprovedTarget` for a
`research`-mode terminal only (fail closed — see
`rtb-mt5/phase2-tester-safety-constraint`), and `process.launch()` is
the single module in the whole codebase permitted to import
`subprocess` (standing structural gate,
`backend/tests/test_tester_structural_guard.py`). `compile_ea()`,
`run_backtest()`, and `run_research_pipeline()` are all thin
orchestrations built on top of that one choke point — none of them
introduce an alternate spawn path.

## Public surface (PR6, task 6.1)

- **Guard**: `approve`, `ApprovedTarget`, `DEFAULT_RESEARCH_PREFIX` —
  the fail-closed authorization step every launch must pass first.
- **Process control**: `launch`, `ProcessRunner`, `ProcessResult` — the
  guarded spawn choke point and its dependency-injection seam. Exported
  here (decision finalized in PR6; PR1-PR5 kept this internal-only)
  because advanced callers/tests may need to compose a custom
  compile/backtest step directly against an `ApprovedTarget` without
  going through `compile_ea()`/`run_backtest()`. `launch()` still
  enforces every guard/prefix check itself regardless of caller —
  re-exporting it grants no additional authorization.
- **EA compilation**: `compile_ea` — MetaEditor `/compile` orchestration
  with log + `.ex5`-artifact verification (never trusts exit code
  alone).
- **Backtesting**: `run_backtest` — single strategy-tester run with
  tester-section-only `.ini`/`.set` generation and report-artifact
  verification.
- **Report parsing**: `parse_report`, `BacktestReport`,
  `BacktestMetrics`, `TesterDeal` — pure, side-effect-free HTML (the
  real MT5 Strategy Tester report format, confirmed against a captured
  real-terminal report — see `rtb.tester.report`'s own docstring)
  report parsing; never launches anything.
- **Operator metric table**: `rtb.tester.performance.
  summarize_backtest_report` — adapts a parsed `BacktestReport` into
  `rtb.analytics.performance.PerformanceSummary`, applying the
  extraction rules in one place instead of at each call site. Pure;
  launches nothing. Deliberately NOT re-exported here: it imports
  `rtb.analytics`, whose package `__init__` eagerly pulls `pandas`,
  `numpy` and `rtb.storage.repositories`, and importing this facade for
  `run_backtest()` must not drag that stack in. Import the submodule
  directly. It raises `rtb.analytics.errors.AnalyticsError`, which is
  OUTSIDE the `TesterError` hierarchy described below — another reason
  it is not part of this surface.
- **End-to-end orchestration**: `run_research_pipeline` — composes
  approve -> compile -> backtest -> parse into one guarded call (see
  `rtb.tester.pipeline` for the full fail-closed composition contract).
- **Errors**: exactly the nine names in this module's own `__all__` —
  `TesterError`, `GuardRefusal`, `ProcessLaunchError`, `CompileError`,
  `BacktestError`, `ReportParseError`, `TickDataError`,
  `TickDataUnavailableError`, `TickDataTooLargeError`.

  That set is NOT "the full hierarchy" (an earlier version of this list
  claimed it was) and it is NOT "base types only" either (a correction
  that claimed that was also wrong — `TickDataUnavailableError` and
  `TickDataTooLargeError` are narrowing leaves of `TickDataError`, and
  they are right there in the list). Do not try to summarise the set by
  a rule; `rtb.tester.errors.__all__` is the whole hierarchy and this
  `__all__` is what the facade happens to re-export. Diff the two if you
  need the delta.

  What IS a rule, and the only one worth relying on: every one of the 17
  names in `rtb.tester.errors.__all__` descends from `TesterError`, which
  is itself in the list above — so catching a listed type always works,
  whether or not the caller knows a narrower one exists. Note that this
  guarantee leans on `TesterError` being re-exported; for `ConfigError`
  that is the ONLY listed ancestor, so do not read it as "every leaf has
  a specific mid-level base here". Import a narrower type from
  `rtb.tester.errors` when you specifically want it — the same way
  `rtb.tester.backtest` and `rtb.tester.compile` do internally. Adding
  names here is a deliberate choice, not a gap to be closed on sight.

`config_gen` (the `.ini`/`.set` writers) stays an internal building
block consumed by `backtest.py` — it is not re-exported here; callers
compose backtests through `run_backtest()`/`run_research_pipeline()`,
not by hand-writing tester configs.

## Tick-dataset pinning (SDD change `campaign-tick-data-pinning`)

`snapshot_tick_dataset`/`canonical_tick_dataset_json`/
`tick_dataset_sha256` — the pure, PROCESS-FREE snapshot primitive
`rtb.orchestrator.driver.run_candidate_pipeline()`'s required
`tick_pin_terminal_dir` authority uses to content-address a terminal's
price-cache files for a symbol, and
`rtb.storage.campaigns.CampaignTickDatasetRepository.put_once()` pins
write-once. Re-exported here (eager, like everything else in this
module) even though it never spawns a process itself — it lives under
`rtb.tester` because it is part of the same Strategy Tester domain.
"""

from __future__ import annotations

from rtb.tester.backtest import run_backtest
from rtb.tester.compile import compile_ea
from rtb.tester.errors import (
    BacktestError,
    CompileError,
    GuardRefusal,
    ProcessLaunchError,
    ReportParseError,
    TesterError,
    TickDataError,
    TickDataTooLargeError,
    TickDataUnavailableError,
)
from rtb.tester.guard import DEFAULT_RESEARCH_PREFIX, ApprovedTarget, approve
from rtb.tester.pipeline import run_research_pipeline
from rtb.tester.process import (
    ConversionQuoteProbeError,
    ProcessResult,
    ProcessRunner,
    launch,
    read_owned_conversion_quotes,
    read_owned_m1_bars,
    read_owned_m1_identity,
    read_owned_tick_stream,
)
from rtb.tester.profile import InconclusiveExecutionProfileError, TesterExecutionProfile
from rtb.tester.report import BacktestMetrics, BacktestReport, TesterDeal, parse_report
from rtb.tester.tickdata import (
    TICK_DATASET_SNAPSHOT_VERSION,
    TickDatasetEntry,
    TickDatasetSnapshot,
    canonical_tick_dataset_json,
    snapshot_tick_dataset,
    tick_dataset_sha256,
)

__all__ = [
    "ApprovedTarget",
    "BacktestError",
    "BacktestMetrics",
    "BacktestReport",
    "CompileError",
    "ConversionQuoteProbeError",
    "DEFAULT_RESEARCH_PREFIX",
    "GuardRefusal",
    "InconclusiveExecutionProfileError",
    "ProcessLaunchError",
    "ProcessResult",
    "ProcessRunner",
    "ReportParseError",
    "TICK_DATASET_SNAPSHOT_VERSION",
    "TesterDeal",
    "TesterError",
    "TesterExecutionProfile",
    "TickDataError",
    "TickDataTooLargeError",
    "TickDataUnavailableError",
    "TickDatasetEntry",
    "TickDatasetSnapshot",
    "approve",
    "canonical_tick_dataset_json",
    "compile_ea",
    "launch",
    "parse_report",
    "read_owned_m1_bars",
    "read_owned_m1_identity",
    "read_owned_conversion_quotes",
    "read_owned_tick_stream",
    "run_backtest",
    "run_research_pipeline",
    "snapshot_tick_dataset",
    "tick_dataset_sha256",
]
