"""Result/config models for `rtb.orchestrator` (Phase 9a driver).

`PipelineOutcome`/`RetryPolicy`/`CandidateArtifacts`/`PipelineConfigs`/
`TesterDeps` are the driver's public value types -- all frozen,
slotted, mirroring `rtb.campaign`/`rtb.walkforward`/`rtb.sensitivity`'s
own determinism discipline (design decision "Clock": `now_fn` is
always caller-supplied, matching the campaign convention that
`now_utc` is never read from a wall clock inside this codebase's
orchestration layer).

`RETRYABLE`/`NONRETRYABLE_INCONCLUSIVE` are the 3-way error
classification `rtb.orchestrator.driver.run_candidate_pipeline()`
applies to every step (design decision "Retry classification"):

- `RETRYABLE` -- a nondeterministic EXECUTION error (a fold/grid-point
  tester run failed, or its report could not be parsed) that a retry
  of the identical step MAY resolve. Retried up to
  `RetryPolicy.max_attempts` times; exhausted -> `INCONCLUSIVE`.
- `NONRETRYABLE_INCONCLUSIVE` -- a DETERMINISTIC degenerate-data
  condition (too few trades, an empty/degraded/misconfigured input) --
  a retry over the SAME deterministic inputs could never produce a
  different outcome, so this is immediate `INCONCLUSIVE`
  (`attempts=1`, no retry attempted).
- Everything else (a `CampaignError` guard refusal, `TypeError`,
  `ValueError`, `sqlite3.IntegrityError`, ...) is NEITHER of the above
  -- it propagates out of `run_candidate_pipeline()` unchanged. Masking
  a guard/invariant violation as `INCONCLUSIVE` would hide it instead
  of surfacing it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.errors import (
    DegradedInputError,
    EmptyInputError,
    InsufficientTradesError,
    RobustnessError,
)
from rtb.sensitivity.config import SensitivityConfig
from rtb.sensitivity.errors import (
    GridPointExecutionError,
    GridSpecError,
    InsufficientPointTradesError,
)
from rtb.tester.backtest import run_backtest
from rtb.tester.errors import BacktestError, ReportParseError
from rtb.tester.report import BacktestMetrics, BacktestReport, parse_report
from rtb.walkforward.config import WalkForwardConfig
from rtb.walkforward.errors import (
    FoldExecutionError,
    FoldWindowError,
    InsufficientFoldTradesError,
)

__all__ = [
    "NONRETRYABLE_INCONCLUSIVE",
    "RETRYABLE",
    "CandidateArtifacts",
    "OutcomeKind",
    "ParseReportFn",
    "PipelineConfigs",
    "PipelineOutcome",
    "RetryPolicy",
    "RunBacktestFn",
    "TesterDeps",
    "default_oos_criterion",
]


class OutcomeKind(StrEnum):
    """The three terminal outcomes `run_candidate_pipeline()` returns."""

    APPROVED = "APPROVED"
    REJECTED_BY_GATE = "REJECTED_BY_GATE"
    INCONCLUSIVE = "INCONCLUSIVE"


@dataclass(frozen=True, slots=True)
class PipelineOutcome:
    """The result of one `run_candidate_pipeline()` call."""

    kind: OutcomeKind
    final_state: str
    oos_backtest_id: int | None = None
    stopped_at: str | None = None
    failure: str | None = None
    attempts: int = 1


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Bounded auto-retry for a `RETRYABLE` execution error (design
    decision "Retry classification"). `max_attempts` counts the TOTAL
    number of attempts for one step, including the first -- the
    default of 2 means "try once, retry once more on a RETRYABLE
    failure, then stop"."""

    max_attempts: int = 2


def default_oos_criterion(metrics: BacktestMetrics) -> bool:
    """The default OOS pass decision (design decision "OOS pass
    decision"): a net-positive out-of-sample result. Injectable --
    `PipelineConfigs.oos_criterion` -- mirroring the gates' own
    criterion-injection pattern; `record_oos_result(passed=...)` is
    always caller-decided, never computed by that function itself."""
    return metrics.total_net_profit > 0


@dataclass(frozen=True, slots=True)
class CandidateArtifacts:
    """The externally-supplied, already-compiled candidate this driver
    drives through the gate chain -- generation/compilation is out of
    this driver's scope (a later change's generation orchestrator)."""

    ex5_path: Path
    symbol: str
    period: str
    code_sha256: str
    jobs_cwd: Path | None = None
    backtest_kwargs: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PipelineConfigs:
    """The three robustness-engine configs plus the injectable OOS
    pass criterion, all threaded verbatim into the real runners/gates
    this driver calls."""

    walk_forward: WalkForwardConfig
    sensitivity: SensitivityConfig
    monte_carlo: MonteCarloConfig
    oos_criterion: Callable[[BacktestMetrics], bool] = default_oos_criterion


RunBacktestFn = Callable[..., Path]
ParseReportFn = Callable[[Path], BacktestReport]


@dataclass(frozen=True, slots=True)
class TesterDeps:
    """The existing fake-tester dependency-injection seam (mirrors
    `rtb.walkforward.runner.run_walk_forward`/`rtb.sensitivity.runner.
    run_sensitivity`'s own `run_backtest_fn`/`parse_report_fn`
    parameters), forwarded to every step that runs a backtest."""

    run_backtest_fn: RunBacktestFn = run_backtest
    parse_report_fn: ParseReportFn = parse_report


RETRYABLE: tuple[type[Exception], ...] = (
    FoldExecutionError,
    GridPointExecutionError,
    BacktestError,
    ReportParseError,
)
"""Nondeterministic EXECUTION errors -- retried up to
`RetryPolicy.max_attempts` times before becoming `INCONCLUSIVE`."""

NONRETRYABLE_INCONCLUSIVE: tuple[type[Exception], ...] = (
    InsufficientFoldTradesError,
    InsufficientPointTradesError,
    FoldWindowError,
    GridSpecError,
    EmptyInputError,
    DegradedInputError,
    InsufficientTradesError,
    RobustnessError,
)
"""Deterministic degenerate-data errors -- immediate `INCONCLUSIVE`
(`attempts=1`), never retried: retrying identical deterministic inputs
could never produce a different outcome."""
