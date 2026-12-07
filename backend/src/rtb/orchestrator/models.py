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
  (`attempts=1` on its first attempt; after earlier retryable failures,
  it reports true cumulative attempts while its terminal retry
  disposition remains `NONRETRYABLE`).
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
from typing import TYPE_CHECKING

from rtb.campaign.errors import OptimizationEvidenceError
from rtb.campaign.professional_gates import OOSPromotionPolicy
from rtb.fidelity import (
    ExecutionFidelityPolicy,
    default_execution_fidelity,
    require_fidelity_shortlist_size,
)
from rtb.optimization.config import OptimizationConfig
from rtb.optimization.errors import (
    NoSelectablePointError,
    OptimizationGridError,
    OptimizationPointExecutionError,
)
from rtb.orchestrator.errors import OrchestratorError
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
from rtb.tester.compile import compile_ea
from rtb.tester.errors import BacktestError, CompileLaunchError, ReportParseError
from rtb.tester.report import BacktestMetrics, BacktestReport, parse_report
from rtb.walkforward.config import WalkForwardConfig
from rtb.walkforward.errors import (
    FoldExecutionError,
    FoldWindowError,
    InsufficientFoldTradesError,
)
from rtb.walkforward.professional import ProfessionalWalkForwardConfig

if TYPE_CHECKING:
    from rtb.campaign.limits import CampaignUsage
    from rtb.flow.deps import GenerationDeps, GenerationLimits
    from rtb.flow.models import StrategyDesign
    from rtb.flow.verification import VerificationDeps
    from rtb.storage.campaigns import Campaign, Candidate
    from rtb.tester.guard import ApprovedTarget

DEFAULT_M1_TESTER_TIMEOUT_SECONDS = 300.0
"""The ordinary Model1 tester run's own default bound, in seconds.

Mirrors `rtb.tester.backtest.run_backtest()`'s `timeout` default and
`rtb.flow.run_limits.DEFAULT_TESTER_TIMEOUT_SECONDS`. Declared locally,
NEVER imported from `rtb.flow`: `rtb.orchestrator` stays flow-free, and
the two constants are pinned equal by a test instead of by an import.
"""

MAX_M1_TESTER_TIMEOUT_SECONDS = 3600.0
"""The inclusive upper bound for one ordinary Model1 tester dispatch.

Mirrors `rtb.flow.run_limits.MAX_TESTER_TIMEOUT_SECONDS` (a compatibility
test pins the equality). This is an OPERATIONAL bound on one tester
process, not execution authority: it can never extend a frozen job or
mission deadline, and it does not touch explicit Model4 work.
"""

__all__ = [
    "AutonomousDeps",
    "AutonomousOutcome",
    "AutonomousOutcomeKind",
    "AutonomousRequest",
    "CandidateDriveInput",
    "NONRETRYABLE_INCONCLUSIVE",
    "RETRYABLE",
    "CandidateArtifacts",
    "CompileFn",
    "DEFAULT_M1_TESTER_TIMEOUT_SECONDS",
    "LogCandidateRunFn",
    "MAX_M1_TESTER_TIMEOUT_SECONDS",
    "OutcomeKind",
    "OperatorDecisionRequiredError",
    "ParseReportFn",
    "PipelineConfigs",
    "PipelineOutcome",
    "RetryPolicy",
    "TerminalRetryDisposition",
    "RunBacktestFn",
    "SmokeConfig",
    "TesterDeps",
    "TrackingConfig",
    "TrueWalkForwardInconclusiveError",
    "WinnerRevalidationTechnicalInconclusiveError",
    "default_oos_criterion",
]


class AutonomousOutcomeKind(StrEnum):
    """Terminal classifications for one autonomous design invocation."""

    APPROVED = "APPROVED"
    REJECTED_BY_GATE = "REJECTED_BY_GATE"
    POSITIVE_INCONCLUSIVE = "POSITIVE_INCONCLUSIVE"
    REJECTED_BY_OPERATOR = "REJECTED_BY_OPERATOR"
    OPERATOR_DECISION_REQUIRED = "OPERATOR_DECISION_REQUIRED"
    INCONCLUSIVE = "INCONCLUSIVE"
    GENERATION_FAILED = "GENERATION_FAILED"
    CONFLICT = "CONFLICT"


@dataclass(frozen=True, slots=True)
class CandidateDriveInput:
    """Prepared, provider-neutral inputs for the shared candidate drive service.

    The candidate and its immutable design identifiers are supplied only after
    authoritative minting.  Everything else remains caller-owned, including
    tester functions, terminal approval, clocks, and reporting/tracking seams.
    """

    approved: ApprovedTarget
    campaign: Campaign
    candidate: Candidate | None
    design_id: str
    strategy_id: str
    workspace_root: Path
    symbol: str
    period: str
    configs: PipelineConfigs
    deps: TesterDeps
    now_fn: Callable[[], str]
    tick_pin_terminal_dir: Path
    retry_policy: RetryPolicy
    oos_spend_confirmed: bool
    tracking: TrackingConfig | None = None
    strategy_version: int = 1
    magic_number: int | None = None
    identity_max_attempts: int = 3


@dataclass(frozen=True, slots=True)
class AutonomousRequest:
    """One design and all explicit inputs needed to generate, mint, and drive it."""

    design: StrategyDesign
    design_id: str
    campaign_id: int
    campaign_public_id: str
    candidate_id: str
    generation_limits: GenerationLimits
    workspace_root: Path
    kernel_root: Path
    usage_fn: Callable[..., CampaignUsage]
    drive_input: CandidateDriveInput
    generation: int | None = None
    complexity_score: float | None = None


@dataclass(frozen=True, slots=True)
class AutonomousDeps:
    """Injected generation/verification effects plus handoff ownership."""

    generation: GenerationDeps
    verification: VerificationDeps
    now_fn: Callable[[], str]
    claim_owner: str


@dataclass(frozen=True, slots=True)
class AutonomousOutcome:
    """Durable result of one autonomous design invocation."""

    kind: AutonomousOutcomeKind
    design_id: str
    candidate_id: str | None
    generation_attempts: int
    final_state: str
    pipeline: PipelineOutcome | None = None


class OutcomeKind(StrEnum):
    """Terminal outcomes for one pipeline invocation."""

    APPROVED = "APPROVED"
    REJECTED_BY_GATE = "REJECTED_BY_GATE"
    POSITIVE_INCONCLUSIVE = "POSITIVE_INCONCLUSIVE"
    """Final OOS made money and met every promotion condition but significance:
    not approved, not rejected; the OOS look is spent."""
    REJECTED_BY_OPERATOR = "REJECTED_BY_OPERATOR"
    OPERATOR_DECISION_REQUIRED = "OPERATOR_DECISION_REQUIRED"
    INCONCLUSIVE = "INCONCLUSIVE"


class TerminalRetryDisposition(StrEnum):
    """Terminal retry classification for a typed inconclusive pipeline stop."""

    RETRYABLE = "RETRYABLE"
    NONRETRYABLE = "NONRETRYABLE"


class OperatorDecisionRequiredError(Exception):
    """An evidence or consent checkpoint requires an operator decision."""

    def __init__(
        self, incident_id: int | None = None, *, reason: str | None = None,
        retry_hint: str | None = None,
    ) -> None:
        self.incident_id = incident_id
        self.retry_hint = retry_hint
        super().__init__(
            reason or f"operator decision required for market-divergence incident {incident_id}"
        )


class WinnerRevalidationTechnicalInconclusiveError(Exception):
    """A committed technical revalidation miss; retry only on a new drive."""


@dataclass(frozen=True, slots=True)
class PipelineOutcome:
    """The result of one `run_candidate_pipeline()` call.

    `oos_backtest_id` carries the candidate's persisted `oos_results.
    backtest_id` once that row exists -- populated by the driver the
    moment it does, regardless of whether the row was written during
    THIS call (a fresh `OPTIMIZED -> OUT_OF_SAMPLE_PASSED` step) or was
    already persisted before this call started (a RESUMED run entering
    at `OUT_OF_SAMPLE_PASSED` .. `MONTE_CARLO_PASSED`, or any terminal
    outcome reached from one of those entry points) (Judgment Day
    FIX-1 -- previously only the fresh-run `OPTIMIZED`-dispatch path
    set this field, leaving it incorrectly `None` on a resumed entry).
    It is non-null whenever the orchestrator's own OPTIMIZED step wrote
    that row -- `_step_optimized()` always threads a real
    `ingest_report()` id into `record_oos_result(backtest_id=...)`, never
    `None`. It is `None` either when no OOS row exists yet for this
    candidate at all, or -- an edge case this driver never itself
    produces -- when an `oos_results` row was seeded by SOME OTHER
    caller with a NULL `backtest_id` (`record_oos_result()`'s own
    `backtest_id` parameter accepts `None`); a resumed run then reports
    that same persisted `None` faithfully rather than fabricating an
    id."""

    kind: OutcomeKind
    final_state: str
    oos_backtest_id: int | None = None
    stopped_at: str | None = None
    failure: str | None = None
    attempts: int = 1
    divergence_incident_id: int | None = None
    retry_hint: str | None = None
    terminal_retry_disposition: TerminalRetryDisposition | None = None


class TrueWalkForwardInconclusiveError(Exception):
    """Persisted true-WFO evidence cannot be re-run for the same candidate.

    The row is write-once, so retrying or re-driving this candidate can never
    obtain different evidence.  This typed outcome belongs to the central
    non-retryable taxonomy rather than a driver-local catch.
    """


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Bounded auto-retry for a `RETRYABLE` execution error (design
    decision "Retry classification"). `max_attempts` counts the TOTAL
    number of attempts for one step, including the first -- the
    default of 2 means "try once, retry once more on a RETRYABLE
    failure, then stop".

    Fail-closed at construction (Judgment Day FIX-7, mirroring
    `WalkForwardConfig`/`SensitivityConfig`/`MonteCarloConfig`'s own
    `__post_init__` discipline): `max_attempts < 1` would silently mean
    "never even try the step once", which is nonsensical -- rejected
    immediately, before this policy can ever reach
    `run_candidate_pipeline()`.

    Also rejects a non-`int`/bool `max_attempts` outright (Judgment Day
    Phase-9 consolidated audit, item 2a): a bare `< 1` check alone lets
    `float('nan')` silently construct here (`nan < 1` is `False`), and
    every downstream `attempts >= retry_policy.max_attempts` comparison
    in `_run_with_retry()` is then ALSO always `False` against a NaN --
    fail-OPEN into unbounded retries instead of the intended bounded
    policy. An `int` can never be NaN, so requiring a genuine `int`
    (never `bool`, which is an `int` subclass but not a real count) is
    the correct fail-closed guard here, not merely a wider numeric
    range."""

    max_attempts: int = 2

    def __post_init__(self) -> None:
        if (
            isinstance(self.max_attempts, bool)
            or not isinstance(self.max_attempts, int)
            or self.max_attempts < 1
        ):
            raise OrchestratorError(
                f"RetryPolicy.max_attempts must be an int >= 1, got {self.max_attempts!r}"
            )


def default_oos_criterion(metrics: BacktestMetrics) -> bool:
    """The default OOS pass decision (design decision "OOS pass
    decision"): a net-positive out-of-sample result. Injectable --
    `PipelineConfigs.oos_criterion` -- mirroring the gates' own
    criterion-injection pattern; `record_oos_result(passed=...)` is
    always caller-decided, never computed by that function itself."""
    return metrics.total_net_profit > 0


@dataclass(frozen=True, slots=True)
class CandidateArtifacts:
    """The externally-supplied candidate this driver drives through the
    gate chain -- generation is out of this driver's scope (a later
    change's generation orchestrator).

    `mq5_path` (change `phase-9-compile-smoke-front`) is the
    caller-minted, already-generated `.mq5` source path this driver
    compiles via `TesterDeps.compile_ea_fn` at a `GENERATED` entry --
    like `approved: ApprovedTarget`, the driver never invents it, only
    forwards it. `None` at a `GENERATED` entry is a caller binding
    error (`InputBindingError`, fail-closed); at every OTHER entry
    state, the ordinary path does not need `mq5_path`. A declared tester LIMIT
    design instead verifies the selected baked source and EX5 at every entry."""

    ex5_path: Path
    symbol: str
    period: str
    code_sha256: str
    jobs_cwd: Path | None = None
    backtest_kwargs: Mapping[str, object] = field(default_factory=dict)
    mq5_path: Path | None = None
    design_id: str | None = None
    """The design this candidate was minted from.

    Carried purely so a generated report can name it. `compose_candidate_
    artifacts()` already RECEIVES it -- it is the folder component of
    every path built here -- and used to drop it on the floor, which left
    `rtb.orchestrator.driver._report_identity()` with only the
    candidate's `lineage_strategy_id` to put in a field named for the
    design. Those are two different strings for a minted candidate, so
    the report named the wrong one.

    Optional because the driver's own tests construct this directly and a
    required field would force them to invent a value; `RunIdentity`
    renders an absent id as an explicit dash rather than a guess."""

    verified_limit_ex5_sha256: str | None = None


@dataclass(frozen=True, slots=True)
class SmokeConfig:
    """Config for the `COMPILED -> SMOKE_TEST_PASSED` mechanical sanity
    backtest (change `phase-9-compile-smoke-front`): a SHORT run over a
    prefix of the campaign's in-sample training window, clamped to
    `rtb.orchestrator.driver._in_sample_upper_bound(campaign)` -- STRICTLY
    BEFORE `oos_start_utc`'s own calendar day, NEVER merely `train_end_utc`
    (Judgment Day Phase-9 consolidated audit, item 1/R4a; corrected --
    the prior "clamped to train_end" wording here re-documented the exact
    1-day OOS-bleed that fix closed: for the standard adjacent-window
    campaign shape, `train_end_utc`'s calendar day equals `oos_start_utc`'s
    own, so a clamp merely at `train_end` would still dispatch a
    day-INCLUSIVE `to_date` that reaches into OOS territory). When
    `window_days` is >= the CLAMPED in-sample span, the clamp makes
    `to_date == _in_sample_upper_bound(campaign)`, i.e. the full clamped
    in-sample window -- still never OOS -- just enough to catch a
    candidate that compiles but produces zero/degenerate trades before
    the real, full-window backtest at the next step.

    `window_days` is REQUIRED (no default) -- there is no silent
    "smoke window" strategy default; every campaign driving a candidate
    through `COMPILED` must declare its own window. `min_smoke_trades`
    is a mechanical sanity constant (default `1`, i.e. "produced at
    least one trade"), injectable but never strategy-encoding.

    Fail-closed at construction (mirrors `RetryPolicy.__post_init__`):
    a non-`int`/non-finite/non-positive `window_days`, or `min_smoke_
    trades < 1`, would silently mean a degenerate or nonsensical
    window/threshold, rejected immediately, before this config can ever
    reach `run_candidate_pipeline()`. A `min_smoke_trades` of `0` is
    specifically forbidden: the smoke pass condition is `trades >=
    min_smoke_trades`, so a `0` threshold is always satisfied and would
    make the dud-rejection path unreachable, silently voiding the
    sanity check."""

    window_days: int
    min_smoke_trades: int = 1

    def __post_init__(self) -> None:
        if (
            isinstance(self.window_days, bool)
            or not isinstance(self.window_days, int)
            or self.window_days <= 0
        ):
            # Judgment Day Phase-9 consolidated audit ROUND 2, item R2b:
            # a bare `<= 0` check alone lets `float('nan')` silently
            # construct here (`nan <= 0` is `False`) -- `timedelta(days=
            # nan)` in `_step_compiled()` then crashes with an uncaught
            # `TypeError` far downstream instead of failing closed at
            # this config's own origin; a `bool`/non-`int` float also
            # passes silently otherwise.
            raise OrchestratorError(
                f"SmokeConfig.window_days must be an int >= 1, got {self.window_days!r}"
            )
        if (
            not isinstance(self.min_smoke_trades, int)
            or isinstance(self.min_smoke_trades, bool)
            or self.min_smoke_trades < 1
        ):
            # Fail closed at construction on a non-int / nan / bool too, not
            # only `< 1` (JD R2 G7 follow-up): `float('nan') < 1` is `False`,
            # so a bare `< 1` check would let a NaN threshold construct here and
            # only surface far downstream as a `record_smoke_result()` TypeError
            # after generation/compile work is already spent. A real `int >= 1`
            # is required at the config's own origin.
            raise OrchestratorError(
                f"SmokeConfig.min_smoke_trades must be an int >= 1, got {self.min_smoke_trades!r}"
            )


def _require_m1_tester_timeout_seconds(value: object) -> float:
    """Fail-closed bound for `PipelineConfigs.m1_tester_timeout_seconds`.

    The positive bounded comparison is what excludes `NaN` and both
    infinities (`0 < nan <= 3600` is `False`), mirroring
    `rtb.flow.run_limits.TesterRunLimits`'s own inner comparison. A
    `bool` is rejected explicitly because it is an `int` subclass, and
    `None`/`str`/every other type is rejected before any conversion so
    the refusal names the value it actually received.

    The range is judged on the RAW value, before any conversion: converting
    first raised `OverflowError` for a huge Python/JSON integer and escaped
    this closed refusal. `int`/`float` comparison is exact in Python, so the
    bound is lossless either way, and `0 < value <= 3600` still excludes
    `NaN`, both infinities, zero/negative values and huge magnitudes of
    either sign -- all of them as the same `OrchestratorError`.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise OrchestratorError(
            "PipelineConfigs.m1_tester_timeout_seconds must be an int or float in "
            f"(0, {MAX_M1_TESTER_TIMEOUT_SECONDS}], got {value!r}"
        )
    if not (0 < value <= MAX_M1_TESTER_TIMEOUT_SECONDS):
        raise OrchestratorError(
            "PipelineConfigs.m1_tester_timeout_seconds must be an int or float in "
            f"(0, {MAX_M1_TESTER_TIMEOUT_SECONDS}], got {value!r}"
        )
    return float(value)


def _require_stop_after_in_sample(value: object) -> bool:
    """Fail-closed exact-`bool` check for `PipelineConfigs.stop_after_in_sample`.

    `bool` is required EXACTLY, never merely truthiness: `0`/`1` are
    rejected because an `int` that happens to equal a boolean is a
    different intent, and `None`/`str`/`dict`/`list`/`float` are rejected
    with the value the caller actually passed. This mirrors
    `rtb.pipeline_config.validate_stop_after_in_sample()`; the duplicate
    exists for the same reason `_require_m1_tester_timeout_seconds()`
    does -- a programmatic caller cannot bypass a closed loader's own
    validation at this dataclass's construction boundary.
    """
    if not isinstance(value, bool):
        raise OrchestratorError(
            f"PipelineConfigs.stop_after_in_sample must be a bool, got {value!r}"
        )
    return value


@dataclass(frozen=True, slots=True)
class PipelineConfigs:
    """The in-sample optimization engine's config, the three
    robustness-engine configs, the smoke-test config, plus the
    injectable OOS pass criterion, all threaded verbatim into the real
    runners/gates this driver calls.

    `optimization` is REQUIRED (change `phase-9b-candidate-optimization`)
    -- placed BEFORE the defaulted `oos_criterion` field, matching every
    other required config here -- there is no silent "optimization
    disabled" fallback; every campaign driving a candidate through
    `BACKTESTED` must declare its own `OptimizationConfig`.

    `smoke` is likewise REQUIRED (change `phase-9-compile-smoke-front`)
    -- no silent "smoke window" default; every campaign driving a
    candidate through `COMPILED` must declare its own `SmokeConfig`."""

    walk_forward: WalkForwardConfig
    sensitivity: SensitivityConfig
    monte_carlo: MonteCarloConfig
    optimization: OptimizationConfig
    smoke: SmokeConfig
    true_walk_forward: ProfessionalWalkForwardConfig | None = None
    oos_criterion: Callable[[BacktestMetrics], bool] = default_oos_criterion
    oos_promotion_policy: OOSPromotionPolicy | None = None
    execution_fidelity: ExecutionFidelityPolicy | None = field(
        default_factory=default_execution_fidelity
    )
    m1_tester_timeout_seconds: float = DEFAULT_M1_TESTER_TIMEOUT_SECONDS
    stop_after_in_sample: bool = False
    """Stop this drive at persisted `BACKTESTED`, before optimization.

    `False` -- the default -- preserves the existing full pipeline exactly.
    `True` is an OPERATOR CHECKPOINT, never an economic verdict and never
    resource exhaustion: `run_candidate_pipeline()` refuses at the
    `BACKTESTED` branch before `_step_backtested()` -- so before any grid
    dispatch, reservation or downstream step -- and returns
    `OPERATOR_DECISION_REQUIRED` with
    `retry_hint='confirm-in-sample-checkpoint'`, leaving the persisted
    in-sample evidence untouched. Only an exact `bool` is accepted, and
    requesting it for a candidate already PAST the checkpoint is refused
    before any dispatch rather than silently ignored.
    """
    """Bounded wall-clock limit for ONE ordinary Model1 tester dispatch.

    Strategy-independent operational configuration, never execution
    authority: `None`/`bool`/non-numeric, a non-finite value, a
    non-positive value, or anything above `MAX_M1_TESTER_TIMEOUT_SECONDS`
    is refused at construction, so a programmatic caller cannot bypass a
    closed loader's own validation. An `int` is accepted and normalized
    to `float`.

    The driver applies it at the existing per-invocation
    `TesterDeps.run_backtest_fn` seam, for THIS invocation only, and
    ONLY to ordinary Model1 dispatches (no explicit `model`, or
    `model == 1`); it is never persisted into `_model_kwargs` or the
    walk-forward provenance dictionaries, and it never rewrites the
    caller's own `TesterDeps`. The exact default value preserves the
    legacy call shape, so an omitted setting passes through unchanged.
    """

    def __post_init__(self) -> None:
        require_fidelity_shortlist_size(
            self.optimization.promotion_shortlist_k, self.execution_fidelity
        )
        object.__setattr__(
            self,
            "m1_tester_timeout_seconds",
            _require_m1_tester_timeout_seconds(self.m1_tester_timeout_seconds),
        )
        object.__setattr__(
            self,
            "stop_after_in_sample",
            _require_stop_after_in_sample(self.stop_after_in_sample),
        )


RunBacktestFn = Callable[..., Path]
ParseReportFn = Callable[[Path], BacktestReport]
CompileFn = Callable[..., Path]


@dataclass(frozen=True, slots=True)
class TesterDeps:
    """The existing fake-tester dependency-injection seam (mirrors
    `rtb.walkforward.runner.run_walk_forward`/`rtb.sensitivity.runner.
    run_sensitivity`'s own `run_backtest_fn`/`parse_report_fn`
    parameters), forwarded to every step that runs a backtest.

    `compile_ea_fn` (change `phase-9-compile-smoke-front`) is the same
    seam pattern for the `GENERATED -> COMPILED` step -- defaults to the
    real `rtb.tester.compile.compile_ea`, injectable for fakes exactly
    like `run_backtest_fn`/`parse_report_fn`.

    `report_sink` (change `backtest-reporting`) is the same seam again,
    for OPERATOR REPORTING rather than for execution. `None` -- the
    default -- means no report is generated and every step behaves
    exactly as it did before this field existed; supplying an
    `rtb.reporting.ReportSink` makes the steps that run a complete
    backtest, and the step that runs the optimization grid, emit the
    operator's metric block and a self-contained HTML page.

    Typed loosely as `object | None` on purpose. `rtb.reporting` imports
    `rtb.analytics`, which eagerly loads `pandas` and `numpy` -- so a
    real annotation here would drag that whole stack into every `import
    rtb.orchestrator`, including runs with reporting switched off. The
    driver calls the sink through duck typing for the same reason (see
    `rtb.orchestrator.driver._emit_backtest_report`).
    """

    run_backtest_fn: RunBacktestFn = run_backtest
    parse_report_fn: ParseReportFn = parse_report
    compile_ea_fn: CompileFn = compile_ea
    report_sink: object | None = None
    causal_producer_fn: Callable[..., object] | None = None
    revalidation_producer_fn: Callable[..., object] | None = None
    true_walk_forward_fn: Callable[..., object] | None = None
    final_oos_fn: Callable[..., BacktestReport] | None = None
    optimization_fn: Callable[..., object] | None = None
    # Optional mission-bound pre-dispatch authority.  It is injected only
    # after the composition root has authenticated the mission/job binding;
    # legacy/direct drives keep this None and retain their existing behavior.
    reserve_execution_fn: Callable[[str, str], None] | None = None
    # Optional exact-close FX conversion capture (T2 / FX4b). Called once, right
    # before Monte Carlo, only for a declared stress on an unequal-currency
    # profile whose evaluated input has no bound conversion evidence yet. None
    # keeps the prior behavior: the missing proof stays a resumable refusal.
    cost_conversion_capture_fn: Callable[..., object] | None = None
    m1_profile_account: Mapping[str, object] | None = None
    m1_default_account: Mapping[str, object] | None = None


LogCandidateRunFn = Callable[..., str]
"""The `rtb.tracking.logger.log_candidate_run()` seam (feat:
orchestrator-tracking-wiring) -- keyword-only, returns the MLflow
`run_id`. Loosely typed as `Callable[..., str]`, matching this module's
own `RunBacktestFn`/`ParseReportFn`/`CompileFn` seam-typing convention."""


def _default_log_candidate_run_fn() -> LogCandidateRunFn:
    """Resolve the real `rtb.tracking.logger.log_candidate_run` LAZILY,
    only when a `TrackingConfig` is actually constructed without an
    explicit `log_candidate_run_fn` (feat: orchestrator-tracking-wiring,
    decision D2). `rtb.tracking.logger` imports `mlflow` at module load,
    so importing `rtb.orchestrator` -- or driving a candidate with
    tracking OFF -- must never pull `mlflow` in. A `default_factory`
    runs only at `TrackingConfig(...)` instantiation, i.e. only on the
    opt-in path, so the OFF path stays `mlflow`-free and byte-identical
    to today's behaviour."""
    from rtb.tracking.logger import log_candidate_run

    return log_candidate_run


@dataclass(frozen=True, slots=True)
class TrackingConfig:
    """Opt-in seam wiring `rtb.orchestrator` to `rtb.tracking` (feat:
    orchestrator-tracking-wiring). Threading a `TrackingConfig` into
    `run_candidate_pipeline(tracking=...)` turns on best-effort MLflow
    logging of the terminal `APPROVED_FOR_DEMO` evidence chain; leaving
    it `None` (the default) keeps the driver's behaviour exactly as it
    is today -- no MLflow, no new runtime work on that path (decision
    D2).

    `tracking_root` is the MLflow store root handed verbatim to
    `log_candidate_run(tracking_root=...)` (tests MUST pass a
    `tmp_path`-derived root; cwd guard, spec `experiment-tracking`).

    `log_candidate_run_fn` is the injectable logger function, defaulting
    to the real `rtb.tracking.logger.log_candidate_run` (resolved lazily,
    see `_default_log_candidate_run_fn`). A test injects a FAKE here to
    assert the driver called tracking with exactly the right records,
    with ZERO `mlflow` dependency. `rtb.tracking` stays a PURE OBSERVER:
    this seam only READS already-persisted evidence and hands it to the
    logger AFTER approval -- it can never flip, block, or undo a research
    outcome (decision D1, enforced by the driver's fail-open guard)."""

    tracking_root: str | Path
    log_candidate_run_fn: LogCandidateRunFn = field(default_factory=_default_log_candidate_run_fn)


RETRYABLE: tuple[type[Exception], ...] = (
    FoldExecutionError,
    GridPointExecutionError,
    OptimizationPointExecutionError,
    BacktestError,
    ReportParseError,
    CompileLaunchError,
)
"""Nondeterministic EXECUTION errors -- retried up to
`RetryPolicy.max_attempts` times before becoming `INCONCLUSIVE`."""

NONRETRYABLE_INCONCLUSIVE: tuple[type[Exception], ...] = (
    TrueWalkForwardInconclusiveError,
    WinnerRevalidationTechnicalInconclusiveError,
    InsufficientFoldTradesError,
    InsufficientPointTradesError,
    FoldWindowError,
    GridSpecError,
    OptimizationGridError,
    NoSelectablePointError,
    OptimizationEvidenceError,
    EmptyInputError,
    DegradedInputError,
    InsufficientTradesError,
    RobustnessError,
)
"""Deterministic degenerate-data errors -- immediate `INCONCLUSIVE`
(never retried on its own; `attempts` reflects however many total
attempts the step had already made, see `_run_with_retry()`): retrying
identical deterministic inputs could never produce a different
outcome.

`NoSelectablePointError` is listed WITHOUT its
`AllPointsUnprofitableError` subclass, and the omission is load-bearing
rather than an oversight. A Python `except` clause matches subclasses,
so the subclass is ALREADY classified here through its base -- naming it
again would change nothing (the same "silent no-op" trap the
`ProcessRanError` paragraph below describes). What actually keeps the
subclass off the `INCONCLUSIVE` path is that `driver._step_backtested()`
catches it directly and persists a `CANDIDATE_REJECTED`, so it never
reaches `_run_with_retry()`'s classification at all. The inherited
match therefore only fires if that error ever escapes some OTHER step,
where `INCONCLUSIVE` (no terminal state written) is the conservative
answer -- exactly what a fail-closed backstop should do. Do NOT "fix"
this by adding the subtype here; do not remove the base either, which
still classifies the genuinely inconclusive causes (degenerate
`max_drawdown`, insufficient trades, a non-finite score).

A candidate-caused backtest failure does NOT belong here, and the
question has been asked, so here is the answer together with the trap in
it. `rtb.tester.errors.ProcessRanError` (a non-zero tester exit, or a
timeout) can be the candidate's own fault, which invites adding it to
this tuple so a deterministically broken EA stops burning a retry.

**Adding it here would be a silent no-op.** `_run_with_retry()`
classifies on the type of the exception it actually catches, and
`ProcessRanError` never reaches it: `rtb.tester.backtest.run_backtest()`
catches it and re-raises the BASE `BacktestError`, so the driver only
ever sees that. A name in this tuple that no raised exception can match
changes nothing while looking like it changed something.

The real levers, if this is ever revisited, are a RAN-ANYWAY
`BacktestError` subtype that `run_backtest()` actually raises, or walking
`__cause__` at the classification site. Neither exists today -- note that
`BacktestLaunchError` is already a `BacktestError` subtype `run_backtest()
raises, but it carries the opposite signal (never-started), so it is not
the lever.

And it should NOT be revisited without new evidence: `ProcessRanError` is
the AMBIGUOUS bucket, not a candidate verdict, and the cost of being
wrong is asymmetric. See its own docstring for that argument.

`RobustnessError` (the whole `rtb.robustness` package's base error) is
deliberately included here, in addition to its own leaf subclasses
(`EmptyInputError`/`DegradedInputError`/`InsufficientTradesError`) --
a deliberate, reviewed choice: every error this package's own
`__post_init__`/engine validation currently raises IS one of those
leaves, but a FUTURE `rtb.robustness` subclass this driver has not been
updated to enumerate explicitly should still fail closed into
`INCONCLUSIVE` (a degenerate-data condition from that package, by
construction) rather than silently falling through to "propagates
unchanged" and being mistaken for an unclassified invariant violation.

`OptimizationEvidenceError` (Judgment Day FIX-1, defense-in-depth) is
`rtb.campaign.optimization_gate.evaluate_optimization_gate()`'s own
evidence-binding guard refusal -- raised BEFORE any mutation, purely
from a mismatch between the caller-supplied `OptimizationResult` and
the candidate's own persisted `params_json`/window bounds. With
`run_optimization()`'s `base_params` now threaded verbatim (never
float-reconstructed), this guard should never fire on an honest
`_step_backtested()` dispatch again -- but a GENUINE mismatch (data
corruption, a tampered result) is a deterministic, non-retryable
degenerate-evidence condition, not an unclassified invariant violation:
classified here so it fails CLOSED into a clean `INCONCLUSIVE` outcome
(candidate left at its prior state, no mutation) instead of crashing
`run_candidate_pipeline()` uncaught. Every OTHER `CampaignError` guard
refusal (`IllegalTransitionError`, `CampaignClosedError`,
`AggregateMismatchError`, ...) deliberately remains unclassified,
propagating unchanged per this module's own docstring -- this is the
ONE narrow, reviewed exception, scoped to the evidence guard this
change's own root-cause fix targets."""
