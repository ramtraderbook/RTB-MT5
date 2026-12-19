"""Single-candidate research-factory driver (Phase 9a).

`run_candidate_pipeline()` is a synchronous, state-dispatched driver
loop: it re-reads the candidate's persisted `state` fresh from `conn`
on every iteration, executes exactly the step that state demands
through the SAME sanctioned writer/gate every other caller in this
codebase uses (never a private or bypass path), and loops until the
candidate reaches a terminal state or an execution error is classified
`INCONCLUSIVE`. Persisted state IS the resume marker: re-invoking this
function on a partially-advanced candidate re-reads that state and
continues from there -- a write-once step already completed (e.g. an
`oos_results` row) is never re-executed, because its state is already
past that step.

## Safety

This module reaches the tester ONLY via `rtb.tester.backtest.
run_backtest` (through the injectable `TesterDeps.run_backtest_fn`),
`rtb.tester.compile.compile_ea` (through the injectable `TesterDeps.
compile_ea_fn`, change `phase-9-compile-smoke-front`),
`rtb.walkforward.runner.run_walk_forward`, and
`rtb.sensitivity.runner.run_sensitivity` -- each of which, in turn,
only ever spawns a process through `rtb.tester.process.launch()`. This
module never imports `subprocess`, never constructs a trade-mutation
surface (no `order_send`, `order_check`, `order_calc_*`, `Buy`, or
`Sell` call anywhere), and never targets a foreign/`audit_readonly`
terminal -- the caller-minted `approved: ApprovedTarget` (obtained from
`rtb.tester.guard.approve()` by the CALLER) is only ever FORWARDED to
the tester/compile/walk-forward/sensitivity entry points above; this
module never mints one itself and never calls `guard.approve()`.

## Failure model

- A gate's own FAIL (criterion False) is not an exception -- the gate
  atomically persists `CANDIDATE_REJECTED`/`CAMPAIGN_REJECTED`; this
  driver observes the new state on its next fresh re-read and returns
  `REJECTED_BY_GATE`. It never retries or overrides a gate's own
  rejection. Some steps persist that same rejection themselves for
  outcomes their gate/writer cannot see: `_step_generated()` on a
  genuine `CompileError`; `_step_backtested()` on
  `AllPointsUnprofitableError` (every measured optimization grid point
  failed to make money (`net_profit <= 0`, loss or exact breakeven) --
  a verdict on the candidate, deliberately NOT the
  `INCONCLUSIVE` its `NoSelectablePointError` base class still carries
  for the causes that really are "not enough evidence": a degenerate
  drawdown, too few trades, a non-finite score); and `_step_optimized()`
  when a pre-OOS robustness or decisive-revalidation gate rejects. Do
  not maintain a count here: derive the rejection paths from the
  `rtb.campaign.pipeline` `record_*_rejection` imports and the calls in
  `_step_optimized()`.
- A `RETRYABLE` execution error (`FoldExecutionError`,
  `GridPointExecutionError`, `BacktestError`, `ReportParseError`) is
  retried, re-running the SAME whole step, up to
  `retry_policy.max_attempts` times; exhausted retries return
  `INCONCLUSIVE` with the candidate left at its PRIOR persisted state
  (every raise site here is pre-gate: no DB write ever happened for
  this attempt).
- A `NONRETRYABLE_INCONCLUSIVE` degenerate-data error (deterministic;
  retrying could never change the outcome) returns `INCONCLUSIVE`
  immediately -- itself never retried -- with `attempts` set to the
  TRUE total number of attempts made for this step, including any
  earlier `RETRYABLE` attempts that preceded it (`attempts=1` only when
  it is the very first attempt; a prior transient `RETRYABLE` failure
  on the same step raises that count, Judgment Day FIX-5).
- Anything else (a `CampaignError` guard refusal, `TypeError`,
  `ValueError`, `sqlite3.IntegrityError`, ...) propagates UNCHANGED --
  never swallowed into `INCONCLUSIVE`, which would mask an invariant
  violation.

## Fresh campaign/usage per step (Judgment Day FIX-6)

This driver holds ONE `campaign`/`usage` snapshot for its entire
(potentially hours-long) call -- but every step that checks campaign
state or enforces campaign limits re-reads `campaign` FRESH from `conn`
(`CampaignRepository.get()`) and recomputes `usage.elapsed_runtime_seconds`
as the caller's own entry baseline PLUS real elapsed time (via the
injected `now_fn`, never a wall clock) since this call's own start,
immediately before dispatching that step -- mirroring the same
fresh-re-read discipline this driver already applies to
`candidate.state`. A campaign rejected out-of-band mid-pipeline, or a
runtime ceiling crossed mid-pipeline, is therefore detected/enforced at
the NEXT step, never masked by the entry-time snapshot.
"""

from __future__ import annotations

import dataclasses
import functools
import hashlib
import json
import logging
import math
import os
import sqlite3
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from rtb.analytics.errors import AnalyticsError
from rtb.analytics.pairing import pair_deals
from rtb.campaign.approval_gate import freeze_approved_package
from rtb.campaign.errors import (
    CampaignClosedError,
    CampaignError,
    OOSWriteOnceViolationError,
    OptimizationEvidenceError,
)
from rtb.campaign.limits import CampaignUsage, enforce_campaign_limits
from rtb.campaign.machine import transition
from rtb.campaign.montecarlo_gate import evaluate_monte_carlo_gate
from rtb.campaign.optimization_gate import evaluate_optimization_gate
from rtb.campaign.pipeline import (
    record_backtest_result,
    record_compile_result,
    record_optimization_rejection,
    record_revalidation_rejection,
    record_selected_revalidation_expectancy_rejection,
    record_sensitivity_rejection,
    record_smoke_result,
    record_true_walk_forward_rejection,
    reject_exhausted_revalidation_retries,
)
from rtb.campaign.professional_approval import (
    _metrics_json,
    require_funnel_approval_authority,
)
from rtb.campaign.professional_approval import (
    require_profiled_final_oos_binding as _require_profiled_final_oos_binding,
)
from rtb.campaign.professional_gates import (
    EvidenceVerdict,
    OOSPromotionFailureCode,
    OOSPromotionPolicy,
    OOSPromotionResult,
    OOSSignificanceEvidence,
    evaluate_oos_promotion,
    oos_decision_metrics_json,
)
from rtb.campaign.robustness_config_store import canonical_config_json, canonical_monte_carlo_json
from rtb.campaign.sensitivity_gate import (
    _validate_sensitivity_aggregates,
    _validate_sensitivity_evidence,
    evaluate_sensitivity_gate,
    persist_sensitivity_aggregate,
    sensitivity_criterion_from_config,
)
from rtb.campaign.service import record_oos_result
from rtb.campaign.staged_optimization_gate import (
    evaluate_funnel_selection_gate,
    evaluate_staged_optimization_gate,
    reconstruct_funnel_selection,
    reconstruct_staged_optimization,
)
from rtb.campaign.states import (
    CANDIDATE_TERMINAL_STATES,
    CANDIDATE_TRANSITIONS,
    CampaignState,
    CandidateState,
)
from rtb.campaign.walk_forward_gate import (
    _validate_fold_confinement,
    _validate_walk_forward_aggregates,
    _validate_walk_forward_config_binding,
    evaluate_walk_forward_gate,
    walk_forward_criterion_from_config,
)
from rtb.campaign_scope import required_evaluation_windows
from rtb.causality import CausalityPreconditionError
from rtb.causality.precondition import require_oos_causality_precondition
from rtb.causality.storage import CausalityEvidenceRepository
from rtb.fidelity import RevalidationOutcome
from rtb.optimization.errors import AllPointsUnprofitableError
from rtb.optimization.grid import generate_optimization_grid
from rtb.optimization.models import FunnelSelectionResult, StagedOptimizationResult
from rtb.optimization.profile_config import AutomaticProfileConfig
from rtb.optimization.profile_plan import frozen_profile_plan
from rtb.optimization.runner import run_optimization
from rtb.orchestrator.bootstrap import compose_campaign_usage
from rtb.orchestrator.errors import (
    HandoffConflictError,
    InputBindingError,
    UnsupportedEntryStateError,
)
from rtb.orchestrator.handoff import claim_handoff
from rtb.orchestrator.models import (
    DEFAULT_M1_TESTER_TIMEOUT_SECONDS,
    NONRETRYABLE_INCONCLUSIVE,
    RETRYABLE,
    CandidateArtifacts,
    OperatorDecisionRequiredError,
    OutcomeKind,
    PipelineConfigs,
    PipelineOutcome,
    RetryPolicy,
    TerminalRetryDisposition,
    TesterDeps,
    TrackingConfig,
    TrueWalkForwardInconclusiveError,
    WinnerRevalidationTechnicalInconclusiveError,
)
from rtb.orchestrator.preflight import (
    _dispatch_parameters,
    _resolve_effective_params,
    auto_profile_baseline_parameters,
    verify_robustness_config_usable,
)
from rtb.orchestrator.producers import _report_from_payload
from rtb.orchestrator.staged_optimization import resolve_staged_attempt
from rtb.policy_admission import RiskPolicyAdmissionError, require_drivable_campaign
from rtb.reporting.significance import NORMAL_APPROXIMATION_MINIMUM_COUNT, assess_net_results
from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.engine import pnl_series_sha256, run_monte_carlo_with_visualization
from rtb.robustness.errors import DegradedInputError
from rtb.robustness.input import (
    cost_inputs_for_evaluation,
    derive_seed,
    extract_pnl_series,
    opening_balance_for,
)
from rtb.robustness.models import (
    MonteCarloResult,
    MonteCarloVisualizationV1,
    RepresentativePathV1,
    VisualizationProvenanceV1,
)
from rtb.sensitivity.errors import GridSpecError
from rtb.sensitivity.grid import generate_perturbation_grid
from rtb.sensitivity.models import (
    GridPoint,
    GridPointResult,
    SensitivityResult,
    build_sensitivity_result,
    canonical_point_inputs_json,
    sensitivity_stage,
)
from rtb.sensitivity.runner import run_sensitivity
from rtb.serialization import monte_carlo_provenance_json
from rtb.storage.attempt_memory import AttemptMemoryRepository
from rtb.storage.campaigns import (
    Campaign,
    CampaignRepository,
    CampaignRobustnessConfigRepository,
    CampaignTickDatasetRepository,
    CampaignTrueWalkForwardConfigRepository,
    Candidate,
    CandidateBacktestRepository,
    CandidateCausalAuthorityRepository,
    CandidateRepository,
    ExecutionProfileRepository,
    MonteCarloResultRepository,
    MonteCarloVisualizationArtifactRepository,
    OOSResultRepository,
    SensitivityResultRepository,
    TransitionLogRepository,
    WalkForwardResultRepository,
)
from rtb.storage.db import transaction
from rtb.storage.divergence_decisions import DivergenceDecisionRepository
from rtb.storage.evidence import (
    FinalOosRepository,
    ProfessionalApprovalEvidenceRepository,
    ProfessionalAttemptRepository,
    StagedOptimizationRepository,
)
from rtb.storage.funnel import ExecutionFidelityRepository, FunnelCalibrationRepository
from rtb.storage.generation_attempts import GenerationAttemptRepository
from rtb.storage.ingest import (
    CandidateStageBinding,
    IngestResult,
    StrategyBinding,
    ingest_report,
    run_hash,
)
from rtb.storage.oos_promotion import (
    OOSPromotionPolicyRepository,
    effective_oos_promotion_policy,
)
from rtb.storage.repositories import BacktestRepository, DealRepository, Strategy
from rtb.storage.screening import ScreeningRepository
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.strategy_library.materialization import (
    StrategyMagicBinding,
    StrategyMagicBindingRefusedError,
    StrategyMagicBindingUnknownDesignError,
    StrategyReuseMagicAuthority,
)
from rtb.tester.errors import CompileError, CompileLaunchError
from rtb.tester.guard import ApprovedTarget
from rtb.tester.professional_profile import require_professional_profile
from rtb.tester.receipt import TesterExecutionReceipt
from rtb.tester.report import BacktestMetrics, BacktestReport
from rtb.tester.tickdata import (
    canonical_tick_dataset_json,
    snapshot_tick_dataset,
    tick_dataset_sha256,
)
from rtb.walkforward.errors import FoldExecutionError
from rtb.walkforward.folds import generate_fold_windows, parse_utc_date
from rtb.walkforward.models import FoldResult, FoldWindow, build_walk_forward_result
from rtb.walkforward.professional import (
    TrueWalkForwardEvidenceRepository,
    TrueWalkForwardResult,
    require_authenticated_true_walk_forward_result,
    true_walk_forward_verdict,
)
from rtb.walkforward.runner import run_walk_forward

__all__ = ["run_candidate_pipeline", "verify_robustness_config_usable"]


_DEFAULT_RETRY_POLICY = RetryPolicy()
_DEFAULT_TESTER_DEPS = TesterDeps()
_RETRYABLE_DIAGNOSTIC_PREFIX = "Prior retryable failure: "
_TESTER_BUDGET_KINDS = frozenset({"MODEL1", "MODEL4_REVALIDATION", "FINAL_OOS"})
_DRIVER_ATTEMPT: ContextVar[int | None] = ContextVar("driver_attempt", default=None)


_ENTRY_STATES: frozenset[CandidateState] = frozenset(
    {
        CandidateState.GENERATED,
        CandidateState.COMPILED,
        CandidateState.SMOKE_TEST_PASSED,
        CandidateState.BACKTESTED,
        CandidateState.OPTIMIZED,
        CandidateState.OUT_OF_SAMPLE_PASSED,
        CandidateState.WALK_FORWARD_PASSED,
        CandidateState.SENSITIVITY_PASSED,
        CandidateState.MONTE_CARLO_PASSED,
    }
)
"""The only candidate states `run_candidate_pipeline()` accepts as an
entry point (design decision "Entry contract"). `GENERATED`/`COMPILED`
were added by change `phase-9-compile-smoke-front` -- a caller-supplied
`.mq5` (`CandidateArtifacts.mq5_path`) is the evidence this driver can
now input-bind for the compile + smoke-test front. `IDEA` still carries
no evidence to input-bind (generation truthing is out of scope, a
future generation orchestrator's job); `APPROVED_FOR_DEMO`/
`CANDIDATE_REJECTED` are already terminal."""

_IN_SAMPLE_CHECKPOINT_STATE = CandidateState.BACKTESTED
"""The persisted state the optional `stop_after_in_sample` checkpoint stops at."""


def _states_past_in_sample_checkpoint() -> frozenset[CandidateState]:
    """Every NON-TERMINAL state reachable FROM the in-sample checkpoint.

    DERIVED from `CANDIDATE_TRANSITIONS`, never hand-listed: a state added to
    the graph later cannot then be silently exempt from the refusal below.
    """
    reachable: set[CandidateState] = set()
    pending = [_IN_SAMPLE_CHECKPOINT_STATE]
    while pending:
        for destination in CANDIDATE_TRANSITIONS[pending.pop()]:
            if destination not in reachable and destination not in CANDIDATE_TERMINAL_STATES:
                reachable.add(destination)
                pending.append(destination)
    return frozenset(reachable)


_PAST_IN_SAMPLE_CHECKPOINT_STATES = _states_past_in_sample_checkpoint()
"""`OPTIMIZED` .. `MONTE_CARLO_PASSED`, i.e. what the checkpoint precedes."""


def _model_kwargs(
    artifacts: CandidateArtifacts, configs: PipelineConfigs, *, robustness: bool = False
) -> dict[str, object]:
    kwargs = dict(artifacts.backtest_kwargs)
    policy = configs.execution_fidelity
    if policy is not None:
        kwargs["model"] = policy.robustness_model if robustness else policy.exploration_model
    return kwargs


def _attempt_scoped_reserver(
    reserve_execution_fn: Callable[[str, str], None],
) -> Callable[[str, str], None]:
    """Bind tester reservations to the current retry attempt, when one exists."""
    def reserve(kind: str, subject: str) -> None:
        attempt = _DRIVER_ATTEMPT.get()
        if attempt is not None and kind in _TESTER_BUDGET_KINDS:
            subject = f"{subject};driver-attempt={attempt}"
        reserve_execution_fn(kind, subject)

    return reserve


def _reserve_execution(
    deps: TesterDeps, *, kind: str, candidate: Candidate, stage: str, subject: str
) -> None:
    """Reserve immediately before a real tester dispatch, never after it."""
    if deps.reserve_execution_fn is None:
        return
    digest = hashlib.sha256(subject.encode("utf-8")).hexdigest()
    logical_subject = (
        f"candidate={candidate.candidate_id};stage={stage};{subject};sha256={digest}"
    )
    _attempt_scoped_reserver(deps.reserve_execution_fn)(kind, logical_subject)


def _retry_reservation(
    deps: TesterDeps, candidate: Candidate, state: str
) -> Callable[[int], None] | None:
    """Return the mission-only reservation made before a repeated driver step."""
    if deps.reserve_execution_fn is None:
        return None

    def reserve(attempt: int) -> None:
        _reserve_execution(
            deps,
            kind="TRANSIENT_RETRY",
            candidate=candidate,
            stage=state,
            subject=f"driver-retry-attempt={attempt}",
        )

    return reserve


def _bind_m1_profile_account(deps: TesterDeps, profile: object) -> TesterDeps:
    from types import MappingProxyType

    account = MappingProxyType({
        "deposit": float(profile.deposit), "currency": profile.currency,
        "leverage": profile.leverage,
    })
    run_backtest_fn = deps.run_backtest_fn

    class ProfileBacktest:
        __slots__ = ()

        @property
        def __wrapped__(self):
            return run_backtest_fn

        def __getattr__(self, name):
            return getattr(run_backtest_fn, name)

        def __call__(self, *args, **kwargs):
            for key, expected in account.items():
                if key in kwargs and kwargs[key] != expected:
                    raise InputBindingError(
                        f"requested {key} conflicts with the campaign execution profile"
                    )
            kwargs.update(account)
            return run_backtest_fn(*args, **kwargs)

    return dataclasses.replace(
        deps, run_backtest_fn=ProfileBacktest(), m1_profile_account=account,
        m1_default_account=None,
    )


def _walk_forward_account(
    deps: TesterDeps, artifacts: CandidateArtifacts, configs: PipelineConfigs,
) -> dict[str, object] | None:
    if deps.m1_profile_account is not None:
        return dict(deps.m1_profile_account)
    if deps.m1_default_account is None:
        return None
    account = dict(deps.m1_default_account)
    kwargs = _model_kwargs(artifacts, configs, robustness=True)
    account.update({key: kwargs[key] for key in account if key in kwargs})
    return account


def _walk_forward_provenance(
    *, approved: ApprovedTarget, campaign: Campaign, candidate: Candidate,
    params: Mapping[str, object], artifacts: CandidateArtifacts, configs: PipelineConfigs,
    windows: tuple[FoldWindow, ...],
    m1_profile_account: Mapping[str, object] | None = None,
) -> tuple[str, str]:
    """Canonical pre-dispatch identity for a walk-forward evaluation."""
    try:
        ex5_sha256 = hashlib.sha256(artifacts.ex5_path.read_bytes()).hexdigest()
    except OSError as exc:
        raise InputBindingError(
            f"walk-forward artifact is unreadable: {artifacts.ex5_path}"
        ) from exc
    payload = {
        "approved_terminal": {
            "id": approved.terminal_id, "mode": approved.mode.value,
            "path": approved.path, "research_prefix": approved.research_prefix,
        },
        "artifact": {
            "code_sha256": artifacts.code_sha256,
            "ex5_path": str(artifacts.ex5_path),
            "ex5_sha256": ex5_sha256,
        },
        "campaign": {"id": campaign.id, "campaign_id": campaign.campaign_id},
        "candidate": {
            "id": candidate.id, "candidate_id": candidate.candidate_id,
            "lineage_strategy_id": candidate.lineage_strategy_id,
        },
        "inputs": {"params": dict(params), "symbol": artifacts.symbol, "period": artifacts.period},
        "robustness_backtest_kwargs": _model_kwargs(artifacts, configs, robustness=True),
        "walk_forward_config": json.loads(canonical_config_json(configs.walk_forward)),
        "windows": [window.to_dict() for window in windows],
    }
    if m1_profile_account is not None:
        payload["robustness_backtest_kwargs"].update(m1_profile_account)
        payload["m1_profile_account"] = dict(m1_profile_account)
    canonical = json.dumps(payload, allow_nan=False, sort_keys=True, separators=(",", ":"))
    return canonical, hashlib.sha256(canonical.encode()).hexdigest()


_LOG = logging.getLogger(__name__)
"""feat: orchestrator-tracking-wiring -- the stdlib logger the fail-open
tracking guard (decision D1) emits its WARNING through when best-effort
MLflow logging of an APPROVED_FOR_DEMO candidate fails or is skipped. A
tracking failure is an observability gap, never a pipeline failure."""


class _TrackingAnomaly(Exception):
    """Internal signal only -- never escapes `_step_monte_carlo_passed()`
    (feat: orchestrator-tracking-wiring). Raised by
    `_emit_candidate_tracking()` when a persisted evidence record that
    MUST exist for an `APPROVED_FOR_DEMO` candidate is missing. A
    candidate cannot reach `APPROVED_FOR_DEMO` without every one of these
    rows, so this is a real anomaly -- but tracking is a pure observer
    (decision D1), so the terminal step's guard swallows it as a WARNING
    and returns the normal approval outcome rather than crashing the
    pipeline."""


class _InconclusiveStop(Exception):
    """Internal control-flow signal only -- never escapes
    `run_candidate_pipeline()`. Raised by `_run_with_retry()` once a
    step's error classification resolves to `INCONCLUSIVE` (an
    exhausted `RETRYABLE` error or an immediate
    `NONRETRYABLE_INCONCLUSIVE` one), carrying the `repr()` of the
    terminal exception and the attempt count."""

    def __init__(
        self,
        *,
        failure: str,
        attempts: int,
        terminal_retry_disposition: TerminalRetryDisposition | None = None,
    ) -> None:
        super().__init__(failure)
        self.failure = failure
        self.attempts = attempts
        self.terminal_retry_disposition = terminal_retry_disposition


def _parse_date(text: str) -> date:
    """UTC-aware campaign-boundary parser (Judgment Day Phase-9 audit
    round 2, item CF7): delegates to `rtb.walkforward.folds.
    parse_utc_date()` -- the SAME parser `optimization_gate`/
    `sensitivity_gate`'s own evidence guards already use for the
    identical `train_start_utc`/`oos_start_utc` confinement bounds --
    instead of the previous `date.fromisoformat(text[:10])`, which
    truncated to the first 10 characters and silently ignored any
    timezone offset entirely. A non-UTC offset (e.g. `+05:00`) could
    previously shift this driver's own day-clamp (`_in_sample_upper_
    bound()`, the smoke/OOS windows, ...) by the offset amount relative
    to what every gate's own confinement check assumes -- this driver's
    day-clamp is now TZ-consistent with the gates it dispatches into.
    Raises `rtb.walkforward.errors.FoldWindowError` (already classified
    `NONRETRYABLE_INCONCLUSIVE` in this module's own `orchestrator.
    models` tuple) on an unparseable or non-UTC-offset timestamp -- a
    malformed campaign date is a deterministic, non-retryable
    degenerate-config condition, never a candidate defect."""
    return parse_utc_date(text)


def _in_sample_upper_bound(campaign: Campaign) -> date:
    """The last calendar day an in-sample dispatch may ever reach,
    honoring this codebase's HALF-OPEN `[train_start_utc, oos_start_utc)`
    convention (see `walk_forward_gate`/`sensitivity_gate`/
    `optimization_gate`'s own confinement bounds) -- the EARLIER of
    `campaign.train_end_utc`'s own calendar day and the calendar day
    STRICTLY BEFORE `campaign.oos_start_utc`'s own calendar day
    (Judgment Day Phase-9 consolidated audit, item 1). FOUR call sites
    use this SAME helper: `_step_smoke_test_passed()` (the real,
    full-window in-sample backtest), `_step_backtested()` (the
    optimization grid dispatch), `_step_compiled()` (the smoke-test
    clamped prefix), and `_step_walk_forward_passed()` (the sensitivity
    grid dispatch, item 10 -- the identical sibling shape).

    `_parse_date()` truncates every campaign boundary to a calendar
    `date` -- for the standard adjacent-window campaign shape
    (`train_end_utc`'s calendar day == `oos_start_utc`'s calendar day),
    passing `to_date=train_end`/`evaluation_to_utc=train_end.isoformat()`
    straight through used to (a) let the optimization backtest's
    day-INCLUSIVE `to_date` bleed one day into OOS territory, AND (b)
    get that same evaluation window rejected by `optimization_gate`'s
    own `eval_to >= oos_start` guard with `OptimizationEvidenceError`,
    permanently wedging the candidate at `BACKTESTED` (`Optimization
    EvidenceError` classifies `NONRETRYABLE_INCONCLUSIVE`, so every
    retry hit the exact same deterministic rejection). Clamping to a
    real gap before `oos_start` -- never merely `train_end` -- closes
    both at once.

    Fail-closed floor at `train_start` (Judgment Day Phase-9
    consolidated audit ROUND 2, item R1 -- a regression this helper's
    own first pass introduced, confirmed by four independent reviewers):
    `min(train_end, oos_start - 1 day)` alone can return a date STRICTLY
    BEFORE `train_start` whenever `oos_start`'s calendar day is <=
    `train_start`'s (e.g. the degenerate single-day
    `train_start == train_end == oos_start` shape, never validated at
    campaign-creation time) -- an INVERTED window (`from_date >
    to_date`) would then be dispatched straight to `deps.run_backtest_fn`
    BEFORE any gate's own inversion guard ever sees it (a real terminal
    dispatch wasted, and `_step_compiled()`'s smoke step could persist a
    bogus `CANDIDATE_REJECTED` from a nonsensical window instead of
    failing closed on the caller's own malformed campaign). Raises
    `InputBindingError` immediately instead -- a campaign whose in-sample
    window collapses below its own start is a caller/config error that
    must propagate unchanged, never be silently dispatched (mirrors
    every other caller-binding refusal in this module)."""
    train_start = _parse_date(campaign.train_start_utc)
    train_end = _parse_date(campaign.train_end_utc)
    oos_start = _parse_date(campaign.oos_start_utc)
    is_upper = min(train_end, oos_start - timedelta(days=1))
    if is_upper < train_start:
        raise InputBindingError(
            f"campaign {campaign.campaign_id!r}'s in-sample upper bound "
            f"({is_upper.isoformat()!r}, derived from train_end_utc "
            f"{campaign.train_end_utc!r} and oos_start_utc "
            f"{campaign.oos_start_utc!r}) is before its own train_start_utc "
            f"({campaign.train_start_utc!r}) -- refusing to dispatch an "
            "inverted in-sample window"
        )
    return is_upper


def _parse_datetime(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _elapsed_seconds(start_utc: str, now_utc: str) -> float:
    """Seconds elapsed between two `now_fn()`-produced ISO-8601 UTC
    strings -- never a wall-clock read, always derived from the two
    supplied, caller/`now_fn`-sourced timestamps (Judgment Day FIX-6)."""
    return (_parse_datetime(now_utc) - _parse_datetime(start_utc)).total_seconds()


def _first_retryable_diagnostic(error: BaseException) -> str:
    """Render a stable, non-chaining diagnostic for an earlier retry."""
    return f"{_RETRYABLE_DIAGNOSTIC_PREFIX}{type(error).__name__}: {error!r}"


def _run_with_retry(
    step_fn: Callable[[], object],
    retry_policy: RetryPolicy,
    *,
    before_retry: Callable[[int], None] | None = None,
) -> object:
    from rtb.operator_jobs.claim_context import retry_claim_scope

    with retry_claim_scope():
        return _run_with_retry_inner(step_fn, retry_policy, before_retry=before_retry)


def _run_with_retry_inner(
    step_fn: Callable[[], object],
    retry_policy: RetryPolicy,
    *,
    before_retry: Callable[[int], None] | None = None,
) -> object:
    """Execute `step_fn()`, applying the 3-way retry classification
    (design decision "Retry classification"). Retries the SAME whole
    `step_fn` call up to `retry_policy.max_attempts` times for a
    `RETRYABLE` error; raises `_InconclusiveStop` immediately for a
    `NONRETRYABLE_INCONCLUSIVE` error (never retried on its own) --
    `attempts` on that path carries the TRUE total number of attempts
    made for this step, including any earlier `RETRYABLE` attempts that
    preceded it (Judgment Day FIX-5: previously hardcoded to `1`, which
    under-reported a mixed RETRYABLE-then-NONRETRYABLE sequence); lets
    anything else propagate unchanged."""
    attempts = 0
    first_retryable_error: Exception | None = None
    last_retryable_failure: str | None = None
    while True:
        attempts += 1
        attempt_token = _DRIVER_ATTEMPT.set(attempts)
        try:
            try:
                if attempts > 1 and before_retry is not None:
                    before_retry(attempts)
                return step_fn()
            except NONRETRYABLE_INCONCLUSIVE as exc:
                failure = repr(exc)
                if last_retryable_failure is not None:
                    failure = f"{failure} (after prior transient failure: {last_retryable_failure})"
                stop = _InconclusiveStop(
                        failure=failure,
                        attempts=attempts,
                        terminal_retry_disposition=TerminalRetryDisposition.NONRETRYABLE,
                    )
                if first_retryable_error is not None:
                    stop.add_note(_first_retryable_diagnostic(first_retryable_error))
                raise stop from exc
            except RETRYABLE as exc:
                if first_retryable_error is None:
                    first_retryable_error = exc
                last_retryable_failure = repr(exc)
                if attempts >= retry_policy.max_attempts:
                    raise _InconclusiveStop(
                        failure=last_retryable_failure,
                        attempts=attempts,
                        terminal_retry_disposition=TerminalRetryDisposition.RETRYABLE,
                    ) from exc
            except Exception as exc:
                if first_retryable_error is not None:
                    exc.add_note(_first_retryable_diagnostic(first_retryable_error))
                raise
        finally:
            _DRIVER_ATTEMPT.reset(attempt_token)


def _step_generated(
    conn: sqlite3.Connection,
    *,
    approved: ApprovedTarget,
    campaign: Campaign,
    candidate: Candidate,
    artifacts: CandidateArtifacts,
    usage: CampaignUsage,
    now_fn: Callable[[], str],
    deps: TesterDeps,
) -> None:
    """Drive `GENERATED -> COMPILED` (change
    `phase-9-compile-smoke-front`): compile `artifacts.mq5_path` via
    `deps.compile_ea_fn` (the real `rtb.tester.compile.compile_ea` by
    default), then record the outcome through
    `record_compile_result()` -- the sole sanctioned writer for this
    edge.

    `artifacts.mq5_path` is caller-minted (like `approved`) -- this
    driver never invents it. `None` at this entry state is a caller
    binding error: `InputBindingError` propagates immediately (mirrors
    `_step_sensitivity_passed()`'s own binding check at driver.py, never
    silently substituting or fabricating a source path). A supplied
    `mq5_path` whose suffix isn't `.mq5`, or whose `.ex5` sibling does
    not match `artifacts.ex5_path`, is the same class of caller error --
    fails closed the same way, before `compile_ea_fn` is ever called.

    `CompileLaunchError` (a transient MetaEditor launch/timeout hiccup)
    is re-raised UNCAUGHT here so it reaches `_run_with_retry()` and is
    classified `RETRYABLE`. The base `CompileError` (a genuine,
    log-reported compile failure -- a terminal candidate defect) is
    caught HERE, persisted as `CANDIDATE_REJECTED` via
    `record_compile_result(failure=...)`, and this function returns
    normally -- the loop's own fresh re-read then reports
    `REJECTED_BY_GATE`, mirroring every other gate's own FAIL handling
    in this module."""
    _refuse_if_campaign_closed(conn, campaign=campaign, dispatch="a real MetaEditor compilation")
    if artifacts.mq5_path is None:
        raise InputBindingError(
            f"candidate {candidate.candidate_id!r} is at GENERATED but "
            "artifacts.mq5_path is None -- refusing to compile without a "
            "caller-supplied .mq5 source path"
        )
    if artifacts.mq5_path.suffix.lower() != ".mq5":
        raise InputBindingError(
            f"candidate {candidate.candidate_id!r}'s artifacts.mq5_path "
            f"{artifacts.mq5_path!r} does not have a '.mq5' suffix -- a "
            "sibling-consistency check alone is not a real allowlist "
            "(e.g. mq5_path == ex5_path would satisfy it), refusing to "
            "compile a source path that isn't genuinely a .mq5 file"
        )
    if artifacts.mq5_path.with_suffix(".ex5") != artifacts.ex5_path:
        raise InputBindingError(
            f"candidate {candidate.candidate_id!r}'s artifacts.mq5_path "
            f"{artifacts.mq5_path!r} does not bind to artifacts.ex5_path "
            f"{artifacts.ex5_path!r} -- the .mq5's own .ex5 sibling must "
            "equal the declared ex5_path, refusing to compile a mismatched "
            "pair"
        )

    # A profile-bound MCP candidate already crossed the real generation
    # compiler boundary before minting. Recompiling it would overwrite the
    # selected EX5 whose digest anchors every professional receipt. Revalidate
    # the staged source/binary bytes and consume that completed compilation.
    # Legacy campaigns retain the historical compiler dispatch below.
    profile = ExecutionProfileRepository(conn).project_for_campaign(campaign.id)
    if profile.profile_id is not None:
        try:
            generation_repo = GenerationAttemptRepository(conn)
            selected = generation_repo.selected(candidate.candidate_id)
            seed = selected.seed
            expected_code_sha256 = generation_repo.code_sha256(selected.attempt_id)
            if seed is None or expected_code_sha256 != artifacts.code_sha256:
                raise ValueError("selected generation authority does not bind candidate code")
            if artifacts.mq5_path.read_bytes() != seed.source_text.encode("utf-8"):
                raise ValueError("selected generation source bytes drifted")
            if hashlib.sha256(artifacts.ex5_path.read_bytes()).hexdigest() != expected_code_sha256:
                raise ValueError("selected generation EX5 bytes drifted")
        except (OSError, ValueError) as exc:
            raise InputBindingError(
                f"candidate {candidate.candidate_id!r}'s profile-bound selected generation "
                f"authority is not reusable: {exc}"
            ) from exc
        record_compile_result(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=usage,
            now_utc=now_fn(),
            ex5_path=artifacts.ex5_path,
            reason=f"compile:selected-generation:{selected.attempt_id}",
        )
        return

    # Research-tree confinement (Judgment Day Phase-9 consolidated audit,
    # item 6 -> ROUND 2 item R5, now implemented): `artifacts.mq5_path`/
    # `ex5_path` are suffix- and sibling-checked above, but an
    # OUT-OF-TREE `mq5_path` reaching `deps.compile_ea_fn` has a real
    # destructive consequence, not merely a confinement gap -- the real
    # `compile_ea()`'s pre-launch cleanup unconditionally unlinks
    # `mq5_path.with_suffix(".ex5")` (`ex5_path.unlink(missing_ok=True)`)
    # BEFORE ever spawning MetaEditor, so an out-of-tree `mq5_path`
    # would delete an ARBITRARY sibling `.ex5` file outside the research
    # tree entirely. The boundary checked here is `approved.path`'s own
    # TERMINAL directory, deliberately, not the token's
    # `approved.research_prefix` (which does exist -- `guard.py`'s
    # `ApprovedTarget.research_prefix` property): the prefix matches
    # EVERY numbered research folder, so a `Research-02` artifact would
    # satisfy it while being handed to `Research-01`'s MetaEditor. The
    # per-terminal tree is the stricter of the two and the right one for
    # a destructive unlink -- both paths must resolve
    # (`os.path.realpath`, which DOES resolve symlinks/junctions -- it is
    # not the lexical `normpath` `rtb.tester.guard` is careful to use, and
    # an earlier version of this comment called it lexical, which was
    # wrong; the P1 note below depends on it resolving. What is true is
    # that it never requires the file to exist, so a not-yet-produced
    # `.ex5` is checkable, mirroring `compile.py`'s own
    # `_derive_metaeditor_target()` pattern)
    # under `approved.path`'s OWN terminal directory tree, checked via
    # `Path.is_relative_to` -- never merely a substring-prefix check,
    # which a `..` segment could walk out of (mirrors `rtb.tester.guard`'s
    # own lexically-canonicalized-first discipline).
    #
    # ROUND 3, item P1 (MUST, confirmed by two independent reviewers): the
    # research-root side of this comparison must be `os.path.realpath`'d
    # TOO, symmetrically with the artifact side -- comparing a
    # realpath'd artifact against a NON-resolved `Path(approved.path)
    # .parent` wrongly REJECTS a genuinely in-tree artifact whenever the
    # terminal directory is itself reached through a junction/symlink (a
    # real MT5 deployment pattern: redirecting the terminal directory to
    # another drive) -- the artifact resolves to the link TARGET while
    # the un-resolved root stays at the link's own path, so
    # `is_relative_to` false-negatives even for a perfectly legitimate
    # artifact. Both sides are now resolved through the SAME
    # `os.path.realpath` call, never one resolved and the other raw.
    research_root = Path(os.path.realpath(str(Path(approved.path).parent)))
    for artifact_name, artifact_path in (
        ("mq5_path", artifacts.mq5_path),
        ("ex5_path", artifacts.ex5_path),
    ):
        real_path = Path(os.path.realpath(str(artifact_path)))
        if not real_path.is_relative_to(research_root):
            raise InputBindingError(
                f"candidate {candidate.candidate_id!r}'s artifacts.{artifact_name} "
                f"{artifact_path!r} (realpath {real_path!r}) does not resolve under "
                f"approved terminal {approved.terminal_id!r}'s own directory tree "
                f"{research_root!r} -- refusing to compile a source/artifact path "
                "outside the research tree `approved` is confined to (compile_ea()'s "
                "own pre-launch cleanup would otherwise delete an out-of-tree "
                "artifact)"
            )

    cwd = artifacts.jobs_cwd / "compile" if artifacts.jobs_cwd is not None else None

    try:
        produced = deps.compile_ea_fn(approved, artifacts.mq5_path, cwd=cwd)
    except CompileLaunchError:
        raise
    except CompileError as exc:
        record_compile_result(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=usage,
            now_utc=now_fn(),
            failure=repr(exc),
        )
        return

    record_compile_result(
        conn,
        campaign=campaign,
        candidate=candidate,
        usage=usage,
        now_utc=now_fn(),
        ex5_path=produced,
    )


def _step_compiled(
    conn: sqlite3.Connection,
    *,
    approved: ApprovedTarget,
    campaign: Campaign,
    candidate: Candidate,
    params: dict[str, object],
    artifacts: CandidateArtifacts,
    configs: PipelineConfigs,
    usage: CampaignUsage,
    now_fn: Callable[[], str],
    deps: TesterDeps,
) -> None:
    """Drive `COMPILED -> SMOKE_TEST_PASSED` (change
    `phase-9-compile-smoke-front`): a SHORT mechanical sanity backtest
    over a CLAMPED PREFIX of the campaign's in-sample training window
    -- `to_date` is `train_start + configs.smoke.window_days`, capped at
    `_in_sample_upper_bound(campaign)` (Judgment Day Phase-9
    consolidated audit, items 1/7 -- the same half-open-convention
    ceiling `_step_backtested()` uses, strictly BEFORE `oos_start`, not
    merely `train_end`) -- pure date arithmetic (no `now_fn`), so this
    window is ALWAYS a prefix of the in-sample window, NEVER
    out-of-sample. When `window_days` is >= the clamped in-sample span,
    the clamp makes `to_date == _in_sample_upper_bound(campaign)`, i.e.
    the FULL clamped in-sample window (`SmokeConfig`'s own documented
    behavior, models.py) -- this is a legitimate, intended outcome for a
    short campaign, not a bug.

    Deliberately does NOT call `ingest_report()` -- see
    `record_smoke_result()`'s own docstring. Result recorded via
    `record_smoke_result()`, the sole sanctioned writer for this edge:
    pass (trades >= `configs.smoke.min_smoke_trades`) ->
    `SMOKE_TEST_PASSED`; dud (too few trades) -> `CANDIDATE_REJECTED`.
    Execution hiccups (`BacktestError`/`ReportParseError`) are already
    `RETRYABLE` (unchanged classification) -> bounded retry ->
    `INCONCLUSIVE`, no new classification needed here."""
    _refuse_if_campaign_closed(conn, campaign=campaign, dispatch="a real smoke-test backtest")
    train_start = _parse_date(campaign.train_start_utc)
    to_date = min(
        train_start + timedelta(days=configs.smoke.window_days),
        _in_sample_upper_bound(campaign),
    )
    cwd = artifacts.jobs_cwd / "smoke" if artifacts.jobs_cwd is not None else None

    _reserve_execution(
        deps, kind="MODEL1", candidate=candidate, stage="smoke",
        subject=f"config={configs.smoke!r};from={train_start};to={to_date}",
    )
    report_path = deps.run_backtest_fn(
        approved,
        artifacts.ex5_path,
        symbol=artifacts.symbol,
        period=artifacts.period,
        from_date=train_start,
        to_date=to_date,
        inputs=params,
        cwd=cwd,
        **_model_kwargs(artifacts, configs),
    )
    report = deps.parse_report_fn(report_path)
    _emit_backtest_report(
        deps,
        report,
        conn=conn,
        campaign=campaign,
        candidate=candidate,
        artifacts=artifacts,
        stage="smoke",
        window_from=train_start,
        window_to=to_date,
    )
    record_smoke_result(
        conn,
        campaign=campaign,
        candidate=candidate,
        usage=usage,
        report=report,
        min_smoke_trades=configs.smoke.min_smoke_trades,
        now_utc=now_fn(),
    )


def _aware_utc(value: str) -> datetime:
    """Interpret one `now_fn()` timestamp as the aware UTC instant it is.

    This is OUR record-keeping clock (the driver's own `now_fn` seam), never a
    tester report time: `rtb.reporting.models.RunIdentity` and the report's own
    `Period:` label carry the naive broker-server times, and the snapshot keeps
    those as separate, explicitly naive facts. A naive value here is attached to
    UTC because the seam is documented as the wall clock, not because a run time
    was upgraded.
    """
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _retained_report_bytes(report_path: object) -> bytes:
    """The exact native bytes THIS dispatch produced.

    Read from the path the tester returned, never from a fixture chosen by name.
    A failure propagates: the retained extension is not optional evidence, so the
    drive stops while the run's persisted state is still honest rather than
    committing a run whose retained raw report is silently absent.
    """
    return Path(str(report_path)).read_bytes()


def _initial_is_snapshot_write(
    *,
    report_path: object,
    report: BacktestReport,
    campaign: Campaign,
    candidate: Candidate,
    artifacts: CandidateArtifacts,
    binding: StrategyBinding,
    stage_binding: CandidateStageBinding,
    window_from: date,
    window_to: date,
    created_at: datetime,
) -> object:
    """Build the additive extension bundle for the initial full-window IS run.

    Imported LOCALLY for the same reason `_report_identity()` does: the build side
    reaches `rtb.reporting`, which eagerly loads `pandas`/`numpy`. Only a stage
    that actually runs a backtest and retains its bytes pays that cost.

    The context records ONLY facts this dispatch evidences: the campaign's own
    DECLARED window and its clock, and the EA timeframe requested for the run.
    The execution model, parameters, code/profile/dataset identity, receipt and
    sizing basis are left explicitly unavailable — reading them back from the
    current candidate parameters, the currently pinned profile, or the run's
    role label is exactly the inference this extension must not make.
    """
    from rtb.backtest_snapshot_contract import (
        Availability,
        EvidenceFact,
        RunContext,
        RunRole,
        SnapshotIdentity,
    )
    from rtb.storage.backtest_snapshot_service import build_snapshot_write

    def evidenced(value: str, reason: str, source_ref: str) -> EvidenceFact:
        return EvidenceFact(value=value, status=Availability.AVAILABLE, reason=reason,
                            source_ref=source_ref)

    campaign_ref = f"campaign:{campaign.campaign_id}#declared_train_window"
    context = RunContext(
        timeframe=evidenced(artifacts.period, "dispatch_requested_ea_timeframe",
                            "orchestrator:in-sample-dispatch-period"),
        configured_start=evidenced(campaign.train_start_utc, "declared_campaign_window_start",
                                   campaign_ref),
        configured_end=evidenced(campaign.train_end_utc, "declared_campaign_window_end",
                                 campaign_ref),
        configured_clock=evidenced("declared_campaign_window_utc",
                                   "campaign_window_is_a_declared_utc_contract", campaign_ref),
        model=EvidenceFact(reason="execution_model_is_not_evidenced_by_this_run"),
        parameters_json=EvidenceFact(
            reason="current_candidate_parameters_are_not_this_run_evidence"
        ),
        code_identity=EvidenceFact(
            reason="minted_artifact_digest_is_not_the_tested_binary_digest"
        ),
        profile_identity=EvidenceFact(reason="current_profile_is_not_this_run_evidence"),
        dataset_identity=EvidenceFact(reason="dataset_identity_is_not_evidenced_by_this_run"),
        receipt_reference=EvidenceFact(reason="no_authenticated_receipt_for_this_run"),
        authentication=EvidenceFact(reason="no_authenticated_receipt_for_this_run"),
        risk_sizing=EvidenceFact(reason="risk_sizing_is_not_evidenced_by_this_run"),
    )
    identity = SnapshotIdentity(
        candidate_id=candidate.candidate_id,
        run_identity=run_hash(report, binding, stage_binding),
        stage="in-sample",
        role=RunRole.INITIAL_IS,
    )
    return build_snapshot_write(
        _retained_report_bytes(report_path),
        report,
        identity=identity,
        run_identity=_report_identity(
            campaign=campaign, candidate=candidate, artifacts=artifacts, stage="in-sample",
            window_from=window_from, window_to=window_to,
        ),
        created_at=created_at,
        evidence_locator=str(report_path),
        context=context,
    )


def _professional_run_context(*, receipt: TesterExecutionReceipt) -> object:
    """The execution context ONE decisive professional run actually evidences.

    Every fact here comes from the authenticated receipt the attempt already
    carries: the reservation's requested window, parameters, code and profile
    identity, and the post-run evidence's OBSERVED model, period, effective
    parameters, dataset digest and actual window. Nothing is read back from the
    current candidate parameters, the currently pinned profile, the design's
    declared risk basis or the run's role label, and the reservation's UTC window is
    named as such rather than used to re-label the report's own naive broker times.

    `risk_sizing` is left explicitly unavailable: the receipt attests the
    configuration the tester ran under, not the sizing rule a design declared.
    """
    from rtb.backtest_snapshot_contract import Availability, EvidenceFact, RunContext

    reservation = receipt.reservation_identity
    observed = receipt.post_run_evidence
    if reservation is None or observed is None:
        raise DegradedInputError(
            "a decisive professional run cannot evidence its context without its "
            "reservation and post-run evidence"
        )
    receipt_ref = f"receipt:{receipt.canonical_sha256()}"

    def evidenced(value: object, reason: str, field: str) -> EvidenceFact:
        return EvidenceFact(
            value=value, status=Availability.AVAILABLE, reason=reason,
            source_ref=f"{receipt_ref}#{field}",
        )

    return RunContext(
        model=evidenced(int(observed.model), "observed_post_run_execution_model",
                        "post_run_evidence.model"),
        timeframe=evidenced(observed.actual_period, "observed_post_run_ea_timeframe",
                            "post_run_evidence.actual_period"),
        configured_start=evidenced(
            reservation.requested_window_from_utc, "reservation_requested_window_start",
            "reservation_identity.requested_window_from_utc"),
        configured_end=evidenced(
            reservation.requested_window_to_utc, "reservation_requested_window_end",
            "reservation_identity.requested_window_to_utc"),
        configured_clock=evidenced(
            "reservation_requested_utc_window",
            "the reservation window is an explicit UTC execution contract",
            "reservation_identity.requested_window_from_utc"),
        parameters_json=evidenced(
            observed.effective_parameters_json, "observed_effective_parameters",
            "post_run_evidence.effective_parameters_json"),
        code_identity=evidenced(reservation.code_sha256, "reservation_code_identity",
                                "reservation_identity.code_sha256"),
        profile_identity=evidenced(
            reservation.requested_profile_sha256, "reservation_requested_profile_identity",
            "reservation_identity.requested_profile_sha256"),
        dataset_identity=evidenced(observed.dataset_sha256, "observed_dataset_identity",
                                   "post_run_evidence.dataset_sha256"),
        receipt_reference=evidenced(
            receipt.canonical_sha256(), "authenticated_execution_receipt", "canonical_sha256"),
        authentication=evidenced(
            "authenticated_professional_receipt",
            "receipt is bound to this candidate, campaign and attempt", "canonical_sha256"),
        risk_sizing=EvidenceFact(
            reason="risk_sizing_is_not_evidenced_by_the_execution_receipt"),
    )


def _retained_extension_bytes(
    conn: sqlite3.Connection,
    *,
    candidate_id: str,
    role: object,
    stage: str,
    attempt_id: str,
    report: BacktestReport,
    binding: StrategyBinding,
    stage_binding: CandidateStageBinding,
) -> object | None:
    """The raw bytes this database ALREADY retains for one exact association.

    The association is the whole identity: this candidate, this run, this stage,
    this attempt, this role and this build's schema/calculation versions. A row
    written by an older contract is deliberately not reused -- reading it back as
    though it were this build's evidence would describe the run with a payload
    this build cannot validate -- and an unrelated role, candidate or attempt on
    the same canonical run is never substituted for the one asked about.
    """
    from rtb.backtest_snapshot_contract import (
        CALCULATION_VERSION,
        RICH_CALCULATION_VERSION,
        SCHEMA_VERSION,
    )
    from rtb.storage.backtest_snapshot_service import RetainedReportBytes
    from rtb.storage.backtest_snapshots import SnapshotEvidenceError, snapshot_identity_rows

    stored = BacktestRepository(conn).get_by_run_hash(run_hash(report, binding, stage_binding))
    if stored is None:
        return None
    for record in snapshot_identity_rows(conn, stored.id):
        if (
            record.candidate_id != candidate_id
            or record.role != role.value
            or record.stage != stage
            or record.attempt_identity != attempt_id
            or record.schema_version != SCHEMA_VERSION
            or record.calculation_version != CALCULATION_VERSION
            or record.rich_calculation_version != RICH_CALCULATION_VERSION
        ):
            continue
        if hashlib.sha256(record.raw_report).hexdigest() != record.report_sha256:
            raise SnapshotEvidenceError(
                "the retained extension's raw report does not match its recorded digest"
            )
        return RetainedReportBytes(raw=record.raw_report, locator=record.evidence_locator)
    return None


def _professional_report_bytes(
    conn: sqlite3.Connection,
    *,
    capture: object | None,
    attempt_id: str,
    role: object,
    stage: str,
    candidate_id: str,
    report: BacktestReport,
    binding: StrategyBinding,
    stage_binding: CandidateStageBinding,
    expected_sha256: str | None,
    jobs_cwd: object,
) -> object | None:
    """Resolve the exact raw native bytes of ONE authenticated professional attempt.

    Three sources, in authority order, and the order is the point:

    1. the in-memory capture of THIS drive, published by the boundary that produced
       the bytes -- the only source that can prove freshness, and the only one that
       still works after the report file is deleted;
    2. the extension the database already retains for this exact association -- what
       a committed replay reuses, without touching the filesystem at all;
    3. the program-owned report file this attempt's own execution wrote.

    `None` means the run genuinely has no bytes this build can trust -- a historical
    attempt with no extension and no surviving file -- and the caller keeps its
    existing extension-free behaviour. Bytes that EXIST but are not the
    authenticated attempt's own report REFUSE inside the reader, so a corrupted
    file is never read as an absent one.
    """
    from rtb.orchestrator.producers import professional_attempt_report_path
    from rtb.storage.backtest_snapshot_service import read_native_report_bytes

    if capture is not None:
        captured = capture.take(attempt_id)
        if captured is not None:
            return captured
    retained = _retained_extension_bytes(
        conn, candidate_id=candidate_id, role=role, stage=stage, attempt_id=attempt_id,
        report=report, binding=binding, stage_binding=stage_binding,
    )
    if retained is not None:
        return retained
    return read_native_report_bytes(
        professional_attempt_report_path(jobs_cwd, attempt_id),
        report=report, expected_sha256=expected_sha256, attempt_id=attempt_id,
    )


def _professional_snapshot_write(
    conn: sqlite3.Connection,
    *,
    capture: object | None,
    role: object,
    stage: str,
    attempt_id: str,
    report: BacktestReport,
    binding: StrategyBinding,
    stage_binding: CandidateStageBinding,
    receipt: TesterExecutionReceipt,
    campaign: Campaign,
    candidate: Candidate,
    artifacts: CandidateArtifacts,
    recorded_at_utc: str,
) -> object | None:
    """Build the retained extension of ONE decisive professional run, or `None`.

    `None` is the run's own honest state: no fresh capture, no retained extension
    and no surviving program-owned report, which is what a historical attempt whose
    evidence predates this contract looks like. Absence is therefore resolved
    BEFORE the reservation/post-run context is read, so a legacy attempt that kept
    no bytes stays extension-free rather than being refused for metadata it never
    had; once bytes DO exist that context is mandatory. It is never a licence to
    synthesize metrics -- the caller then ingests exactly what it did before this
    integration.

    The measured window passed to the report identity is the OBSERVED window the
    receipt attests, while the configured window in the context is the reservation's
    REQUESTED one: declared and measured are two different facts and the extension
    keeps them apart.
    """
    from rtb.backtest_snapshot_contract import SnapshotIdentity
    from rtb.storage.backtest_snapshot_service import build_snapshot_write

    # ABSENCE IS DECIDED BEFORE THE NEW CONTEXT IS READ, and the order is the
    # contract rather than an early exit. A committed attempt whose receipt predates
    # the reservation/post-run fields has no observed window to head a report
    # identity with -- and when nothing survives to retain there is no extension to
    # head in the first place, so that run keeps the extension-free behaviour
    # described above instead of failing a measurement it already took. Bytes that DO
    # exist still require the full context: a decisive run that cannot evidence its
    # own post-run observation refuses below rather than heading a retained report
    # with an invented window.
    located = _professional_report_bytes(
        conn, capture=capture, attempt_id=attempt_id, role=role, stage=stage,
        candidate_id=candidate.candidate_id, report=report, binding=binding,
        stage_binding=stage_binding, expected_sha256=receipt.report_sha256,
        jobs_cwd=getattr(artifacts, "jobs_cwd", None),
    )
    if located is None:
        return None
    observed = receipt.post_run_evidence
    if observed is None:
        raise DegradedInputError(
            "a decisive professional run cannot retain an extension without its "
            "post-run evidence"
        )
    identity = SnapshotIdentity(
        candidate_id=candidate.candidate_id,
        run_identity=run_hash(report, binding, stage_binding),
        stage=stage,
        role=role,
        attempt_identity=attempt_id,
    )
    return build_snapshot_write(
        located.raw,
        report,
        identity=identity,
        run_identity=_report_identity(
            campaign=campaign, candidate=candidate, artifacts=artifacts, stage=stage,
            window_from=date.fromisoformat(observed.actual_window_from_utc[:10]),
            window_to=date.fromisoformat(observed.actual_window_to_utc[:10]),
        ),
        created_at=_aware_utc(recorded_at_utc),
        evidence_locator=located.locator,
        context=_professional_run_context(receipt=receipt),
    )


def _retained_initial_is_report(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    binding: StrategyBinding,
    params: Mapping[str, object],
) -> tuple[BacktestReport, IngestResult] | None:
    """Authenticate a committed initial-IS report before any tester dispatch.

    An absent candidate-stage association means this is the first drive. Once the
    association exists, every retained identity and the persisted raw bytes must
    authenticate; incomplete or foreign evidence raises rather than falling back to
    a fresh external execution.
    """
    from rtb.backtest_snapshot_contract import Availability, BacktestSnapshot, RunRole
    from rtb.native_report import parse_report_bytes
    from rtb.storage.backtest_snapshots import (
        SnapshotAssociation,
        SnapshotEvidenceError,
        snapshot_identity_rows,
        snapshot_projection,
    )

    evidence = CandidateBacktestRepository(conn).get_evidence(candidate.id, "in-sample")
    if evidence is None:
        return None
    backtest = BacktestRepository(conn).get(evidence.backtest_id)
    if (
        backtest.strategy_id != binding.strategy_id
        or backtest.strategy_version != binding.version
        or backtest.magic_number != binding.magic_number
        or backtest.symbol != binding.symbol
        or backtest.timeframe != binding.timeframe
    ):
        raise SnapshotEvidenceError("retained initial in-sample evidence has a foreign binding")
    records = snapshot_identity_rows(conn, backtest.id)
    matching = [
        record for record in records
        if record.candidate_id == candidate.candidate_id
        and record.stage == "in-sample"
        and record.role == RunRole.INITIAL_IS.value
        and record.attempt_identity is None
    ]
    if len(matching) != 1:
        raise SnapshotEvidenceError(
            "retained initial in-sample evidence is absent or ambiguous"
        )
    record = matching[0]
    if record.run_identity != backtest.run_hash:
        raise SnapshotEvidenceError("retained initial in-sample run identity does not match")
    if hashlib.sha256(record.raw_report).hexdigest() != record.report_sha256:
        raise SnapshotEvidenceError("retained initial in-sample raw bytes are tampered")
    row = conn.execute(
        "SELECT snapshot_json FROM backtest_snapshots WHERE id=?", (record.id,)
    ).fetchone()
    try:
        snapshot = BacktestSnapshot.model_validate_json(row[0] if row else "")
        report = parse_report_bytes(record.raw_report)
    except (TypeError, ValueError) as exc:
        raise SnapshotEvidenceError(
            "retained initial in-sample evidence is malformed"
        ) from exc
    projection = snapshot_projection(
        conn,
        backtest.id,
        association=SnapshotAssociation(
            role=RunRole.INITIAL_IS,
            stage="in-sample",
            attempt_identity=None,
            candidate_id=candidate.candidate_id,
            run_identity=backtest.run_hash,
        ),
    )
    if not projection["available"]:
        raise SnapshotEvidenceError(
            "retained initial in-sample snapshot integrity is unavailable"
        )
    context_facts = (
        ("timeframe", snapshot.context.timeframe, binding.timeframe),
        ("window start", snapshot.context.configured_start, campaign.train_start_utc),
        ("window end", snapshot.context.configured_end, campaign.train_end_utc),
    )
    for label, fact, expected in context_facts:
        if fact.status is not Availability.AVAILABLE or fact.value != expected:
            raise SnapshotEvidenceError(
                f"retained initial in-sample {label} does not match"
            )
    if snapshot.identity.candidate_id != candidate.candidate_id:
        raise SnapshotEvidenceError("retained initial in-sample snapshot names a foreign candidate")
    if snapshot.identity.run_identity != backtest.run_hash:
        raise SnapshotEvidenceError("retained initial in-sample snapshot identity is foreign")
    expected_params = json.dumps(params, sort_keys=True, separators=(",", ":"))
    if evidence.inputs_json != expected_params:
        raise SnapshotEvidenceError("retained initial in-sample parameters do not match")
    expected_from = campaign.train_start_utc
    expected_to = _in_sample_upper_bound(campaign).isoformat()
    if (
        evidence.evaluation_from_utc != expected_from
        or evidence.evaluation_to_utc != expected_to
    ):
        raise SnapshotEvidenceError("retained initial in-sample window does not match")
    expected_run_hash = run_hash(
        report, binding,
        CandidateStageBinding(
            candidate.id, "in-sample", record.recorded_at_utc,
            inputs_json=expected_params,
            evaluation_from_utc=expected_from,
            evaluation_to_utc=expected_to,
        ),
    )
    if expected_run_hash != backtest.run_hash:
        raise SnapshotEvidenceError("retained initial in-sample report digest does not match")
    return report, IngestResult(
        backtest_id=backtest.id, created=False, run_hash=backtest.run_hash,
    )


def _step_smoke_test_passed(
    conn: sqlite3.Connection,
    *,
    approved: ApprovedTarget,
    campaign: Campaign,
    candidate: Candidate,
    binding: StrategyBinding,
    params: dict[str, object],
    artifacts: CandidateArtifacts,
    configs: PipelineConfigs,
    usage: CampaignUsage,
    now_fn: Callable[[], str],
    deps: TesterDeps,
) -> None:
    """Drive `SMOKE_TEST_PASSED -> BACKTESTED`: the real, FULL in-sample
    backtest -- `to_date` is `_in_sample_upper_bound(campaign)` (Judgment
    Day Phase-9 consolidated audit, item 10 -- the same half-open-
    convention ceiling `_step_backtested()`/`_step_compiled()` use,
    strictly BEFORE `oos_start`, not merely `train_end`), so this
    dispatch's own real backtested trades can never include OOS-window
    data for the standard adjacent-window campaign shape (`train_end_utc`'s
    calendar day == `oos_start_utc`'s own calendar day)."""
    _refuse_if_campaign_closed(conn, campaign=campaign, dispatch="a real in-sample backtest")
    retained = _retained_initial_is_report(
        conn, campaign=campaign, candidate=candidate, binding=binding, params=params,
    )
    if retained is not None:
        report, ingested = retained
        record_backtest_result(
            conn, campaign=campaign, candidate=candidate, usage=usage,
            report=report, now_utc=now_fn(), reason="backtest:reused-retained-initial-is",
        )
        _emit_backtest_report(
            deps, report, conn=conn, campaign=campaign, candidate=candidate,
            artifacts=artifacts, stage="in-sample",
            window_from=_parse_date(campaign.train_start_utc),
            window_to=_in_sample_upper_bound(campaign),
            role_snapshot=(
                _committed_initial_is_role_snapshot(conn, candidate=candidate, ingested=ingested)
                if deps.report_sink is not None else None
            ),
        )
        return
    cwd = artifacts.jobs_cwd / "insample" if artifacts.jobs_cwd is not None else None
    _reserve_execution(
        deps, kind="MODEL1", candidate=candidate, stage="in-sample",
        subject=f"config={configs.optimization!r};from={campaign.train_start_utc};to={campaign.oos_start_utc}",
    )
    report_path = deps.run_backtest_fn(
        approved,
        artifacts.ex5_path,
        symbol=artifacts.symbol,
        period=artifacts.period,
        from_date=_parse_date(campaign.train_start_utc),
        to_date=_in_sample_upper_bound(campaign),
        inputs=params,
        cwd=cwd,
        **_model_kwargs(artifacts, configs),
    )
    report = deps.parse_report_fn(report_path)
    recorded_at_utc = now_fn()
    candidate_stage = CandidateStageBinding(
        candidate_id=candidate.id,
        stage="in-sample",
        recorded_at_utc=recorded_at_utc,
        inputs_json=json.dumps(params, sort_keys=True, separators=(",", ":")),
        evaluation_from_utc=campaign.train_start_utc,
        evaluation_to_utc=_in_sample_upper_bound(campaign).isoformat(),
    )
    # THE RETAINED EXTENSION IS BUILT FROM THE BYTES THIS DISPATCH PRODUCED, and it
    # is built BEFORE anything is written: a mismatch or a malformed addition
    # refuses here, leaving no `backtests` row, no report page and no partial
    # snapshot behind. It is independent of `deps.report_sink` by construction --
    # the sink below may be absent, or may raise, and the evidence is unaffected.
    snapshot = _initial_is_snapshot_write(
        report_path=report_path,
        report=report,
        campaign=campaign,
        candidate=candidate,
        artifacts=artifacts,
        binding=binding,
        stage_binding=candidate_stage,
        window_from=_parse_date(campaign.train_start_utc),
        window_to=_in_sample_upper_bound(campaign),
        created_at=_aware_utc(recorded_at_utc),
    )
    # THE RETAINED EXTENSION IS COMMITTED BY THE SAME CALL AS THE RUN, and the
    # report is rendered from what that call COMMITTED -- never from an
    # assumed id, a first/latest PASS, or the selected/final roles. The report
    # used to be emitted BEFORE this call, which meant a rendered page could
    # describe a run whose ingestion had not been attempted yet: a refusal or a
    # rolled-back ingest then left an operator page behind for a run that was
    # never persisted. Only the ORDER moves; nothing measured changes, and the
    # same held parsed report from this one fresh dispatch is what the sink
    # still receives (no test-case substitution, no HTML read, no rerun).
    ingested = ingest_report(
        conn,
        report,
        binding,
        ingested_at_utc=recorded_at_utc,
        candidate_stage=candidate_stage,
        snapshot=snapshot,
    )
    # THE IN-SAMPLE BACKTEST, RECORDED AGAINST THE CANDIDATE. `backtests`
    # carries no candidate and no stage, so without this row nothing can
    # say which of a strategy's backtests was THIS candidate's in-sample
    # run -- and the approved-for-demo summary could draw the
    # out-of-sample half of its equity curve and not the other.
    # Migration 025's table is write-once; a resumed drive that re-enters
    # this step would collide, so an existing row is left alone.
    record_backtest_result(
        conn, campaign=campaign, candidate=candidate, usage=usage, report=report, now_utc=now_fn()
    )
    _emit_backtest_report(
        deps,
        report,
        conn=conn,
        campaign=campaign,
        candidate=candidate,
        artifacts=artifacts,
        stage="in-sample",
        window_from=_parse_date(campaign.train_start_utc),
        window_to=_in_sample_upper_bound(campaign),
        # THE READ IS SKIPPED WITHOUT A SINK. `deps.report_sink is None` keeps the
        # seam's original promise: nothing is imported, queried or computed for a
        # caller that has nowhere to send a page. With a sink the entry is read
        # from the committed rows and REFUSED unless it is this exact run's own
        # `initial_is` role entry -- see `_committed_initial_is_role_snapshot()`.
        role_snapshot=(
            _committed_initial_is_role_snapshot(
                conn, candidate=candidate, ingested=ingested
            )
            if deps.report_sink is not None
            else None
        ),
    )


def _report_identity(
    *,
    campaign: Campaign,
    candidate: Candidate,
    artifacts: CandidateArtifacts,
    stage: str,
    window_from: date | None = None,
    window_to: date | None = None,
) -> object:
    """The identity block a generated report is headed with.

    `window_from`/`window_to` are the dates THIS stage's backtest
    actually ran over, and they are kept separate from the campaign's
    declared in-sample span for a reason that cost a real defect: only
    the in-sample stage runs over the train window. Smoke runs a clamped
    prefix of it and out-of-sample runs the OOS span, so measuring
    exposure or drawing the by-year axis against `train_start_utc` for
    those two divides by a window they never covered.

    Imported LOCALLY, and that is not laziness: `rtb.reporting` reaches
    `rtb.analytics`, which eagerly loads `pandas` and `numpy`. A
    module-level import here would make every `import rtb.orchestrator`
    pay that cost, including the overwhelming majority of runs that
    generate no report at all. The import happens only once a sink has
    actually been supplied.
    """
    from rtb.reporting import RunIdentity

    return RunIdentity(
        # THE ONE PLACE THIS IS TRUE. `run_candidate_pipeline()` walks the
        # campaign state machine, so everything it emits sits behind a
        # gate; every other emitter in this codebase is hand-driven and
        # takes the default. The index reads it to tell 65 exploratory
        # backtests from the one measurement that counted.
        driven=True,
        symbol=artifacts.symbol,
        period=artifacts.period,
        campaign_id=campaign.campaign_id,
        candidate_id=candidate.candidate_id,
        # The REAL design id, carried on the artifacts. An earlier round of
        # this fix substituted `candidate.lineage_strategy_id` and called it
        # "the closest identity available" -- which was only true because
        # `compose_candidate_artifacts()` was dropping the design id it
        # already receives. Those are two different strings for a minted
        # candidate, so the report would have named the wrong one, and
        # `RunIdentity`'s own docstring is explicit that an invented
        # identity on a report an operator judges a strategy by is worse
        # than a visibly missing one. Absent, it renders as a dash.
        design_id=artifacts.design_id,
        code_sha256=artifacts.code_sha256,
        stage=stage,
        window_from=window_from.isoformat() if window_from is not None else None,
        window_to=window_to.isoformat() if window_to is not None else None,
        in_sample_from=campaign.train_start_utc,
        in_sample_to=campaign.train_end_utc,
        out_of_sample_from=campaign.oos_start_utc,
        out_of_sample_to=campaign.oos_end_utc,
    )


def _search_trial_count(conn: sqlite3.Connection, artifacts: CandidateArtifacts) -> int | None:
    """How many designs sharing this candidate's structural fingerprint
    are registered -- the size of the search this run's result is a
    maximum over, for `rtb.analytics.sharpe`'s deflation.

    NO `+ 1` HERE, and the asymmetry with registration is deliberate
    rather than an oversight. `rtb.flow.authoring` reads the memory
    BEFORE drafting its own row, so `FamilyMemory.deflation_trial_count`
    adds the run being assessed back. By report time that row exists and
    its breadth is already inside `configuration_count`; adding one
    would charge the same design twice, and the error would be
    invisible -- a slightly harsher bar that nobody could tell from a
    correct one. That is why this reads `configuration_count` and not
    the `+ 1` sibling.

    `None` on any failure, and every failure is swallowed. This feeds a
    REPORT, and `_emit_backtest_report()` below may not fail a run whose
    measurement is already taken and, at the out-of-sample stage,
    already persisted. A missing count degrades the block to "search
    context unknown", which it is built to say."""
    design_id = artifacts.design_id
    if design_id is None:
        return None
    try:
        design = StrategyDesignRepository(conn).get(design_id)
        if design is None or design.fingerprint is None:
            return None
        # CONFIGURATIONS, not designs. A design's optimization pass
        # sweeps a whole cross-product grid and keeps the best cell, so
        # charging the design as one trial understates the search by the
        # grid size -- and the ceiling on that grid is 2000.
        return AttemptMemoryRepository(conn).family_memory(design.fingerprint).configuration_count
    except Exception:
        _LOG.exception("could not read the search trial count for design %s", design_id)
        return None


@dataclasses.dataclass(frozen=True, slots=True)
class _OOSPromotionPreflight:
    search_cost: int
    in_sample_expectancy: float


def _parse_trade_exit(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise DegradedInputError("OOS promotion deal exit time is malformed") from exc
    return parsed


def _log_oos_sample_advisory(
    conn: sqlite3.Connection, *, campaign: Campaign, candidate: Candidate
) -> None:
    """Advisory only (S3): expected vs needed final-OOS trades, before Model4/OOS.

    Computed from the persisted in-sample run with the same net pairing the OOS
    gate uses. It never stops, asks, dispatches or changes a verdict; any
    failure to compute it is logged and ignored.
    """
    from rtb.storage.oos_sample_evidence import oos_sample_advisory_for_candidate

    try:
        advisory = oos_sample_advisory_for_candidate(conn, candidate.id)
    except Exception:
        _LOG.warning("pre-OOS sample advisory unavailable", exc_info=True)
        return
    if advisory is None:
        return
    _LOG.info(
        "pre-OOS sample advisory for %s: %s (expected OOS trades %s, trades needed %s); %s",
        candidate.candidate_id, advisory.status,
        None if advisory.expected_oos_trades is None else round(advisory.expected_oos_trades, 1),
        advisory.trades_needed, advisory.caveat,
    )


def _paired_trade_nets(
    conn: sqlite3.Connection, *, backtest_id: int
) -> tuple[tuple[float, datetime], ...]:
    try:
        pairing = pair_deals(DealRepository(conn).list_for_backtest(backtest_id))
    except (AnalyticsError, ArithmeticError, TypeError, ValueError) as exc:
        raise DegradedInputError("OOS promotion deals are not retrievable") from exc
    if not pairing.pairing_ok or not pairing.trades:
        raise DegradedInputError("OOS promotion requires complete paired deals")
    evidence = tuple(
        (
            float(trade.profit + trade.commission + trade.swap),
            _parse_trade_exit(trade.exit_time),
        )
        for trade in pairing.trades
    )
    if not all(math.isfinite(net) for net, _ in evidence):
        raise DegradedInputError("OOS promotion trade net is non-finite")
    return evidence


def _selected_revalidation_backtest_id(
    conn: sqlite3.Connection, *, candidate: Candidate, binding: StrategyBinding,
    selected_parameters_json: str, now_fn: Callable[[], str],
    require_report: bool = True, campaign: Campaign | None = None,
    artifacts: CandidateArtifacts | None = None, capture: object | None = None,
    on_committed: Callable[
        [BacktestReport, IngestResult, str, CandidateStageBinding], None
    ] | None = None,
) -> tuple[int, str] | None:
    """Ingest the accepted Model4 winner; optionally observe its first commit.

    The observer receives the already-held report, never a presentation reparse.
    Candidate-stage freshness is decided under the same write lock as ingestion:
    a new candidate can legitimately reuse a pre-existing canonical backtest.
    A caller-owned outer transaction cannot emit here before its eventual commit.
    """
    from rtb.backtest_snapshot_contract import RunRole

    calibration = FunnelCalibrationRepository(conn).outcome(candidate.id)
    if (
        calibration is None
        or calibration.verdict != "PASS"
        or calibration.selected_shortlist_position not in (1, 2)
        or calibration.selected_parameters_json != selected_parameters_json
    ):
        raise DegradedInputError("accepted decisive revalidation evidence is unavailable")
    decisive = FunnelCalibrationRepository(conn).get_attempt(
        candidate.id, calibration.selected_shortlist_position
    )
    if decisive is None or decisive.parameters_json != selected_parameters_json:
        raise DegradedInputError("accepted decisive revalidation attempt is unavailable")
    try:
        attempt = ProfessionalAttemptRepository(conn).require_passing_attempt(
            attempt_id=decisive.professional_attempt_id,
            candidate_id=candidate.id,
            stage="winner-revalidation",
        )
        if attempt is None:
            raise DegradedInputError(
                "accepted decisive revalidation attempt is unavailable"
            )
        receipt = TesterExecutionReceipt.from_json(attempt.receipt_json or "")
        outcome = json.loads(attempt.outcome_json or "")
        # Pre-full-report resumptions retain their prior policy-none behavior.
        # New producers always include a report; malformed present reports still fail closed.
        if isinstance(outcome, dict) and "report" not in outcome and not require_report:
            return None
        report = _report_from_payload(outcome["report"])
        reservation = receipt.reservation_identity
        observed = receipt.post_run_evidence
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise DegradedInputError("accepted decisive revalidation report is unverifiable") from exc
    if reservation is None or observed is None:
        raise DegradedInputError(
            "accepted decisive revalidation report does not match its authority"
        )
    if (
        attempt.shortlist_position != calibration.selected_shortlist_position
        or receipt.canonical_sha256() != decisive.receipt_sha256
        or reservation.requested_parameters_json != selected_parameters_json
        or observed.effective_parameters_json != selected_parameters_json
        or receipt.report_sha256 != outcome.get("report_sha256")
        or outcome.get("status") != "completed"
        or outcome.get("accepted") is not True
        or outcome.get("causal_verdict") != "PASS"
        or report.metrics.total_net_profit != outcome.get("net_profit")
        or report.metrics.total_trades != outcome.get("total_trades")
    ):
        raise DegradedInputError(
            "accepted decisive revalidation report does not match its authority"
        )
    context = json.dumps(
        {
            "attempt_id": attempt.attempt_id,
            "parameters_json": selected_parameters_json,
            "receipt_sha256": receipt.canonical_sha256(),
            "report_sha256": receipt.report_sha256,
            "requested_window_from_utc": reservation.requested_window_from_utc,
            "requested_window_to_utc": reservation.requested_window_to_utc,
            "observed_window_from_utc": observed.actual_window_from_utc,
            "observed_window_to_utc": observed.actual_window_to_utc,
        },
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    recorded_at_utc = now_fn()
    candidate_stage = CandidateStageBinding(
        candidate_id=candidate.id,
        stage="winner-revalidation",
        recorded_at_utc=recorded_at_utc,
        inputs_json=context,
        evaluation_from_utc=observed.actual_window_from_utc,
        evaluation_to_utc=observed.actual_window_to_utc,
    )
    # THE SELECTED ROLE'S OWN EXTENSION, built from the exact authenticated attempt
    # before anything is written. It is deliberately optional: a caller that
    # supplies neither the campaign identity nor the artifacts (an in-process or
    # legacy call) retains exactly the behaviour it had before this integration --
    # the report is ingested without an extension, not with an invented one.
    with transaction(conn):
        first_association = (
            on_committed is not None
            and CandidateBacktestRepository(conn).get(
                candidate.id, "winner-revalidation"
            ) is None
        )
        snapshot = (
            _professional_snapshot_write(
                conn,
                capture=capture,
                role=RunRole.SELECTED_IS,
                stage="winner-revalidation",
                attempt_id=attempt.attempt_id,
                report=report,
                binding=binding,
                stage_binding=candidate_stage,
                receipt=receipt,
                campaign=campaign,
                candidate=candidate,
                artifacts=artifacts,
                recorded_at_utc=recorded_at_utc,
            )
            if campaign is not None and artifacts is not None
            else None
        )
        ingested = ingest_report(
            conn,
            report,
            binding,
            ingested_at_utc=recorded_at_utc,
            candidate_stage=candidate_stage,
            snapshot=snapshot,
        )
    if first_association and on_committed is not None and not conn.in_transaction:
        try:
            on_committed(report, ingested, attempt.attempt_id, candidate_stage)
        except Exception:
            _LOG.exception("selected in-sample postcommit report observer failed")
    return ingested.backtest_id, attempt.attempt_id


def _strict_search_trial_count(
    conn: sqlite3.Connection,
    *,
    candidate: Candidate,
    artifacts: CandidateArtifacts,
) -> int:
    design_id = artifacts.design_id
    if design_id is None:
        raise DegradedInputError("OOS promotion requires a design id")
    design = StrategyDesignRepository(conn).get(design_id)
    if (
        design is None
        or design.fingerprint is None
        or design.candidate_id != candidate.id
        or design.status != "GENERATED"
    ):
        raise DegradedInputError("OOS promotion requires fingerprinted design provenance")
    count = AttemptMemoryRepository(conn).family_memory(design.fingerprint).configuration_count
    if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
        raise DegradedInputError("OOS promotion trial count must be a positive integer")
    return count


def _preflight_oos_promotion(
    conn: sqlite3.Connection,
    *,
    revalidation_backtest_id: int,
    search_cost: int,
) -> _OOSPromotionPreflight:
    try:
        BacktestRepository(conn).get(revalidation_backtest_id)
    except KeyError as exc:
        raise DegradedInputError(
            "OOS promotion selected revalidation backtest is not retrievable"
        ) from exc
    evidence = _paired_trade_nets(conn, backtest_id=revalidation_backtest_id)
    expectancy = sum(net for net, _ in evidence) / len(evidence)
    if not math.isfinite(expectancy):
        raise DegradedInputError("OOS promotion selected revalidation expectancy is non-finite")
    return _OOSPromotionPreflight(search_cost, expectancy)


def _oos_promotion_metrics(
    conn: sqlite3.Connection,
    *,
    backtest_id: int,
    metrics: BacktestMetrics,
    preflight: _OOSPromotionPreflight,
) -> dict[str, object]:
    try:
        evidence = tuple(
            sorted(_paired_trade_nets(conn, backtest_id=backtest_id), key=lambda item: item[1])
        )
    except TypeError as exc:
        raise DegradedInputError("OOS promotion deal exit times mix time zones") from exc
    nets = tuple(net for net, _ in evidence)
    exits = tuple(exit_time for _, exit_time in evidence)
    try:
        traded_span = exits[-1] - exits[0]
    except TypeError as exc:
        raise DegradedInputError("OOS promotion deal exit times mix time zones") from exc
    span_seconds = traded_span.total_seconds()
    if not math.isfinite(span_seconds) or span_seconds <= 0:
        raise DegradedInputError("OOS promotion traded window is degenerate")
    slices = [0.0, 0.0, 0.0, 0.0]
    for net, exit_time in evidence:
        elapsed = (exit_time - exits[0]).total_seconds()
        index = min(int(elapsed * 4 / span_seconds), 3)
        slices[index] += net
    positive = tuple(net for net in nets if net > 0)
    if not positive:
        raise DegradedInputError("OOS promotion positive-profit denominator is empty")
    total_net = float(metrics.total_net_profit)
    trade_count = len(nets)
    oos_expectancy = sum(nets) / trade_count
    max_drawdown_pct = metrics.max_drawdown_percent
    if max_drawdown_pct is None:
        raise DegradedInputError("OOS promotion drawdown is unavailable")
    derived = {
        "trades": trade_count,
        "net_results": nets,
        "net_profit": total_net,
        "stressed_net_expectancy": (total_net - 0.30 * trade_count) / trade_count,
        "max_drawdown_pct": float(max_drawdown_pct),
        "max_profit_concentration": max(positive) / sum(positive),
        "profitable_subperiod_fraction": sum(value > 0 for value in slices) / 4,
        "is_degradation": (preflight.in_sample_expectancy - oos_expectancy)
        / preflight.in_sample_expectancy,
    }
    if not all(
        math.isfinite(float(value))
        for key, value in derived.items()
        if key != "net_results" and not isinstance(value, bool)
    ):
        raise DegradedInputError("OOS promotion derived metric is non-finite")
    return derived


def _oos_significance_evidence(
    net_results: tuple[float, ...], *, policy: OOSPromotionPolicy
) -> OOSSignificanceEvidence:
    """Adapt reporting-owned significance into immutable campaign evidence."""
    if policy.minimum_normal_approximation_count != NORMAL_APPROXIMATION_MINIMUM_COUNT:
        raise ValueError("OOS policy adequacy threshold differs from reporting authority")
    report = assess_net_results(net_results)
    return OOSSignificanceEvidence(
        trade_count=report.trade_count,
        win_count=report.win_count,
        payoff_ratio=report.payoff_ratio,
        observed_net_hit_rate_percent=report.observed_win_rate_percent,
        breakeven_net_hit_rate_percent=report.breakeven_win_rate_percent,
        confidence_95_low_percent=report.confidence_low_percent,
        confidence_95_high_percent=report.confidence_high_percent,
        normal_approximation_adequate=report.normal_approximation_adequate,
        verdict=report.verdict.value if report.verdict is not None else None,
    )


def _oos_promotion_passes(
    metrics: dict[str, object],
    *,
    policy: OOSPromotionPolicy,
    search_cost: int,
) -> bool:
    try:
        net_results = tuple(float(value) for value in metrics["net_results"])  # type: ignore[arg-type]
    except (KeyError, TypeError, ValueError):
        net_results = ()
    result = evaluate_oos_promotion(
        metrics,
        policy=policy,
        search_cost=search_cost,
        significance=_oos_significance_evidence(net_results, policy=policy),
    )
    if result.verdict is EvidenceVerdict.INCONCLUSIVE:
        raise DegradedInputError("OOS promotion preflight failed to make evidence decisive")
    return result.verdict is EvidenceVerdict.PASS


def _professional_oos_result(
    conn: sqlite3.Connection,
    *,
    backtest_id: int,
    metrics: BacktestMetrics,
    policy: OOSPromotionPolicy,
    preflight: _OOSPromotionPreflight,
) -> OOSPromotionResult:
    # Validate the reporting-owned threshold before entering the fail-closed
    # fallback. A malformed policy must propagate once, never fail again while
    # constructing its fallback evidence.
    unmeasurable_significance = _oos_significance_evidence((), policy=policy)
    if not math.isfinite(metrics.total_net_profit):
        return OOSPromotionResult(
            EvidenceVerdict.FAIL,
            (OOSPromotionFailureCode.POST_DISPATCH_ANALYTICS_DEFECT,),
            unmeasurable_significance,
        )
    if metrics.total_net_profit <= 0:
        try:
            nets = tuple(net for net, _ in _paired_trade_nets(conn, backtest_id=backtest_id))
            significance = _oos_significance_evidence(nets, policy=policy)
        except (AnalyticsError, DegradedInputError, ArithmeticError, TypeError, ValueError) as exc:
            _LOG.warning("OOS promotion net evidence degraded after dispatch: %s", exc)
            return OOSPromotionResult(
                EvidenceVerdict.FAIL,
                (
                    OOSPromotionFailureCode.NET_PROFIT,
                    OOSPromotionFailureCode.POST_DISPATCH_ANALYTICS_DEFECT,
                ),
                unmeasurable_significance,
            )
        return OOSPromotionResult(
            EvidenceVerdict.FAIL,
            (OOSPromotionFailureCode.NET_PROFIT,),
            significance,
        )
    try:
        derived = _oos_promotion_metrics(
            conn, backtest_id=backtest_id, metrics=metrics, preflight=preflight,
        )
        net_results = tuple(float(value) for value in derived["net_results"])
        return evaluate_oos_promotion(
            derived,
            policy=policy,
            search_cost=preflight.search_cost,
            significance=_oos_significance_evidence(net_results, policy=policy),
        )
    except (AnalyticsError, DegradedInputError, ArithmeticError, TypeError, ValueError) as exc:
        _LOG.warning("OOS promotion evidence degraded after dispatch: %s", exc)
        return OOSPromotionResult(
            EvidenceVerdict.FAIL,
            (OOSPromotionFailureCode.POST_DISPATCH_ANALYTICS_DEFECT,),
            unmeasurable_significance,
        )


def _emit_backtest_report(
    deps: TesterDeps,
    report: object,
    *,
    conn: sqlite3.Connection,
    campaign: Campaign,
    candidate: Candidate,
    artifacts: CandidateArtifacts,
    stage: str,
    window_from: date | None = None,
    window_to: date | None = None,
    role_snapshot: dict[str, object] | None = None,
) -> None:
    """Emit the operator report for one completed backtest, if a sink was
    supplied.

    NO-OP WITHOUT A SINK, which is the whole point of the seam: with
    `deps.report_sink` left at its `None` default this function returns
    before importing or computing anything, and the step behaves exactly
    as it did before reporting existed.

    `role_snapshot` is ONE committed retained-extension role entry for this
    exact execution, or `None`, and it is DATA: this module neither queries
    nor rebuilds it, and it is forwarded to the sink ONLY when a caller
    supplied one, so every other stage and every pre-existing fake keeps the
    exact call shape it always had. `None` leaves the page exactly as every
    pre-existing caller got it, with the extension's absence stated rather
    than filled in.

    THE CALL SHAPE IS CHOSEN BEFORE THE CALL, from the sink's own signature.
    `role_snapshot` arrived later than `emit_backtest()` did, so a sink written
    before it accepts exactly `(report, identity, *, trial_count=None)`; handing
    that sink the keyword raises `TypeError` BEFORE its body runs, and the broad
    handler below would then drop the page in silence. The alternative -- call,
    catch `TypeError`, retry without the keyword -- is worse than useless: a
    `TypeError` raised INSIDE a sink that DOES accept the keyword is
    indistinguishable from the call-shape one, so a retry would either lose the
    page or emit it twice, on a stage whose measurement is already committed.
    See `_sink_accepts_role_snapshot()`.

    A FAILURE HERE NEVER FAILS THE RUN. Reporting is presentation layered
    on top of a measurement that has already been taken and, in several
    of these steps, already persisted -- so letting a rendering error
    propagate would turn a completed pipeline stage into an
    INCONCLUSIVE outcome and, worse, could strand a candidate whose
    write-once out-of-sample look had just been spent. The exception is
    logged with its stage rather than swallowed silently.
    """
    sink = deps.report_sink
    if sink is None:
        return
    try:
        identity = _report_identity(
            campaign=campaign,
            candidate=candidate,
            artifacts=artifacts,
            stage=stage,
            window_from=window_from,
            window_to=window_to,
        )
        trial_count = _search_trial_count(conn, artifacts)
        extra: dict[str, object] = {}
        campaign_public_id = getattr(campaign, "campaign_id", None)
        if (
            isinstance(campaign_public_id, str)
            and campaign_public_id
            and (
                _sink_accepts_family_key(sink)
                or _sink_accepts_family_identity_resolved(sink)
            )
        ):
            resolved_key = None
            try:
                from rtb.analytics.family_search_cost import resolve_campaign_family_key

                resolved_key = resolve_campaign_family_key(conn, campaign_public_id)
            except Exception:
                _LOG.exception(
                    "family identity is unavailable for campaign %s", campaign_public_id
                )
            if _sink_accepts_family_key(sink):
                extra["family_key"] = resolved_key
            if _sink_accepts_family_identity_resolved(sink):
                extra["family_identity_resolved"] = True
        if (
            _sink_accepts_family_campaign_trials(sink)
            and isinstance(campaign_public_id, str)
            and campaign_public_id
        ):
            try:
                from rtb.analytics.family_search_cost import resolve_campaign_trial_total

                extra["family_campaign_trials"] = resolve_campaign_trial_total(
                    conn, campaign_public_id
                )
            except Exception:
                _LOG.exception(
                    "family campaign trial total is unavailable for campaign %s",
                    campaign_public_id,
                )
        if role_snapshot is not None and _sink_accepts_role_snapshot(sink):
            extra["role_snapshot"] = role_snapshot
        elif role_snapshot is not None:
            _LOG.info("report sink %s does not accept retained role evidence", type(sink).__name__)
        if _sink_accepts_funnel_search_cost(sink):
            try:
                ExecutionFidelityRepository(conn).require(campaign.id)
            except ValueError:
                pass
            else:
                try:
                    extra["funnel_search_cost"] = (
                        StagedOptimizationRepository(conn).funnel_search_cost(candidate.id)
                    )
                except Exception:
                    _LOG.exception("funnel search-cost evidence is unavailable")
                    extra["funnel_search_cost"] = {
                        "source": "funnel-grid", "status": "unavailable",
                        "reason": "funnel evidence authority is unavailable", "trial_count": None,
                        "selection_counts": {}, "validation_counts": {},
                    }
        outcome = sink.emit_backtest(report, identity, trial_count=trial_count, **extra)
        _LOG.info("backtest report written: %s", outcome.page_path)
    except Exception:
        _LOG.exception("operator report generation failed for stage %s", stage)


def _sink_accepts_funnel_search_cost(sink: object) -> bool:
    import inspect

    try:
        parameters = inspect.signature(sink.emit_backtest).parameters.values()  # type: ignore[attr-defined]
    except (TypeError, ValueError, AttributeError):
        return False
    return any(
        item.kind is inspect.Parameter.VAR_KEYWORD
        or (item.name == "funnel_search_cost" and item.kind in (
            inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY,
        ))
        for item in parameters
    )


def _sink_accepts_family_key(sink: object) -> bool:
    """Whether this sink's `emit_backtest()` can be handed `family_key=`."""
    return _sink_accepts_keyword(sink, "family_key")


def _sink_accepts_family_campaign_trials(sink: object) -> bool:
    """Whether this sink's `emit_backtest()` accepts `family_campaign_trials=`."""
    return _sink_accepts_keyword(sink, "family_campaign_trials")


def _sink_accepts_family_identity_resolved(sink: object) -> bool:
    """Whether this sink's `emit_backtest()` accepts `family_identity_resolved=`."""
    return _sink_accepts_keyword(sink, "family_identity_resolved")


def _sink_accepts_keyword(sink: object, keyword: str) -> bool:
    import inspect

    try:
        signature = inspect.signature(sink.emit_backtest)  # type: ignore[attr-defined]
    except Exception:
        return False
    keyword_capable_kinds = (
        inspect.Parameter.POSITIONAL_OR_KEYWORD,
        inspect.Parameter.KEYWORD_ONLY,
    )
    return any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD
        or (
            parameter.name == keyword
            and parameter.kind in keyword_capable_kinds
        )
        for parameter in signature.parameters.values()
    )


def _sink_accepts_role_snapshot(sink: object) -> bool:
    """Whether this sink's `emit_backtest()` can be handed `role_snapshot=`.

    Decided from the sink's OWN SIGNATURE, before anything is invoked, because the
    only other way to learn it is to call the method and catch the `TypeError` --
    and a `TypeError` raised INSIDE a sink that does accept the keyword is
    indistinguishable from one raised because it does not. A retry would then
    either lose the page or write it twice.

    A `**kwargs` parameter counts on its own: it is how every recording double and
    wrapper in this suite forwards what it was given, and it accepts the keyword
    INDEPENDENTLY of any named parameter being present or keyword-capable.

    An explicit `role_snapshot` parameter counts ONLY WHEN THE KEYWORD CAN ACTUALLY
    BE BOUND TO IT. `POSITIONAL_OR_KEYWORD` and `KEYWORD_ONLY` accept
    `role_snapshot=`, while a `POSITIONAL_ONLY` parameter of that name does not --
    the keyword raises `TypeError` before the body runs, which is precisely the lost
    page this probe exists to predict. Matching on the NAME alone accepted that
    signature and then dropped the stage instead of falling back. An OPAQUE or
    unreadable signature -- an object with no such attribute, a builtin, a callable
    `inspect` cannot describe -- fails CLOSED to the legacy shape, which is what
    every sink written before the keyword had. Nothing here calls the sink, so the
    probe cannot have a side effect.
    """
    import inspect

    try:
        signature = inspect.signature(sink.emit_backtest)  # type: ignore[attr-defined]
    except Exception:
        return False
    keyword_capable_kinds = (
        inspect.Parameter.POSITIONAL_OR_KEYWORD,
        inspect.Parameter.KEYWORD_ONLY,
    )
    return any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD
        or (
            parameter.name == "role_snapshot"
            and parameter.kind in keyword_capable_kinds
        )
        for parameter in signature.parameters.values()
    )


def _committed_initial_is_role_snapshot(
    conn: sqlite3.Connection,
    *,
    candidate: Candidate,
    ingested: IngestResult,
) -> dict[str, object] | None:
    """The retained extension of the initial in-sample run JUST committed here.

    SELECT-only, and it is the DRIVER that reads it, never `rtb.reporting`: the
    reporting package must not import `rtb.storage`, so the entry travels to the
    page as DATA and this read stays on the side that already holds the scoped
    candidate identity.

    WHAT MAKES IT THIS RUN'S OWN ENTRY, exactly. `ingest_report()` returns the
    identity it committed (`backtest_id` plus the canonical `run_hash`), and an
    entry is accepted only when it is scoped to this candidate's own public slug
    and numeric row, carries the `initial_is` role for the `in-sample` stage,
    names that SAME committed `backtest_id` and that SAME `run_identity`, and
    documents no authenticated attempt. One failure of any of those is a refusal
    -- never a substitution -- so the page cannot be headed with a foreign
    measurement, with the selected-IS or final-OOS role, or with a first/latest
    PASS that merely happened to sort first.

    AVAILABILITY IS NOT PART OF THAT MATCH, and dropping the entry over it was a
    defect. A run persisted before the extension existed, or one whose extension
    could not be retained, is still THIS run, and its entry carries the only honest
    statement of why the extension is missing -- the reason AND its detail. Dropping
    it made the page say the opposite thing: `role_snapshot_not_supplied`, which
    asserts nobody tried, when the truth is that this exact run's extension was
    asked for and could not be given. What is matched instead is the IDENTITY:
    this candidate's numeric row and public slug, the `initial_is` role for the
    `in-sample` stage, this exact committed `backtest_id`, the same immutable
    `run_hash` -- restated by the entry when it carries one, and authenticated
    against the persisted `backtests` row when it legitimately does not, because
    "the extension stated no identity" must never be read as "any identity will
    do" -- and no authenticated attempt. Availability is then passed through
    UNTOUCHED: nothing here upgrades `unavailable` into `available`, invents an
    identity, defaults a missing field or substitutes another role. An AVAILABLE
    entry keeps everything the earlier rules required, including the unknown
    context values that are perfectly legitimate inside one.

    An entry that fails any of those is refused with `None` and NEVER replaced by
    another role or another entry -- the selected-IS and final-OOS roles, and a
    first/latest PASS that merely sorted first, are not this run's evidence. A read
    error is logged and also yields `None`: presentation may never fail a run whose
    measurement, run and candidate association are already committed.
    """
    from rtb.backtest_snapshot_contract import RunRole
    from rtb.storage.final_results_report import role_snapshots

    try:
        block = role_snapshots(
            conn,
            candidate_db_id=candidate.id,
            candidate_public_id=candidate.candidate_id,
        )
    except Exception:
        _LOG.exception(
            "the committed initial in-sample extension could not be read; the "
            "report is emitted without it"
        )
        return None
    for entry in block.get("roles") or ():
        if not isinstance(entry, dict) or entry.get("role") != RunRole.INITIAL_IS.value:
            continue
        if not _authenticates_as_this_runs_initial_is(
            conn, entry, candidate=candidate, ingested=ingested
        ):
            return None
        return entry
    return None


def _authenticates_as_this_runs_initial_is(
    conn: sqlite3.Connection,
    entry: dict[str, object],
    *,
    candidate: Candidate,
    ingested: IngestResult,
) -> bool:
    """Whether ONE role entry is this candidate's own initial-IS run, exactly.

    `scoped_candidate_db_id` / `scoped_candidate_id` are the scope the PUBLIC
    projection declared, and they are re-checked here because that reader prints the
    caller's own declaration even for a scope it REFUSED -- a slug naming another
    row answers with the refusal, no run and no values, and such an entry must never
    be attached as this run's evidence. The role and the stage are the two facts that
    make this the initial in-sample entry and not the selected-IS or final-OOS one,
    and the attempt fields must be absent, because an authenticated attempt is a
    different execution's evidence.

    The run binding is the one field an extension cannot always restate. A legacy or
    malformed extension reports `run_identity: None` and it is still this run's entry
    -- the run is named by the committed `backtest_id`, and the immutable hash is
    read from the `backtests` row through the same read-only repository the rest of
    this module uses. A row that cannot be read refuses the entry.
    """
    if entry.get("stage") != "in-sample":
        return False
    if entry.get("scoped_candidate_db_id") != candidate.id:
        return False
    if entry.get("scoped_candidate_id") != candidate.candidate_id:
        return False
    if entry.get("attempt_identity") is not None:
        return False
    if entry.get("scoped_attempt_identity") is not None:
        return False
    if entry.get("backtest_id") != ingested.backtest_id:
        return False
    run_identity = entry.get("run_identity")
    if run_identity is not None:
        return run_identity == ingested.run_hash
    return _persisted_committed_run_hash(conn, ingested.backtest_id) == ingested.run_hash


def _emit_committed_selected_is_report(
    report: BacktestReport,
    ingested: IngestResult,
    attempt_id: str,
    stage_binding: CandidateStageBinding,
    *,
    deps: TesterDeps,
    conn: sqlite3.Connection,
    campaign: Campaign,
    candidate: Candidate,
    artifacts: CandidateArtifacts,
) -> None:
    """Present the held selected report using its committed scope and observed window."""
    if deps.report_sink is None:
        return
    _emit_backtest_report(
        deps,
        report,
        conn=conn,
        campaign=campaign,
        candidate=candidate,
        artifacts=artifacts,
        stage="winner-revalidation",
        window_from=(
            _parse_date(stage_binding.evaluation_from_utc)
            if stage_binding.evaluation_from_utc is not None else None
        ),
        window_to=(
            _parse_date(stage_binding.evaluation_to_utc)
            if stage_binding.evaluation_to_utc is not None else None
        ),
        role_snapshot=_committed_selected_is_role_snapshot(
            conn, candidate=candidate, ingested=ingested, attempt_id=attempt_id
        ),
    )


def _committed_selected_is_role_snapshot(
    conn: sqlite3.Connection,
    *,
    candidate: Candidate,
    ingested: IngestResult,
    attempt_id: str,
) -> dict[str, object] | None:
    """Read this committed selected run's entry without changing its availability.

    The reader's resolved attempt must match even when the retained extension is
    unavailable. Missing retained identities can then be authenticated against
    the committed run, but foreign identities or another role are never accepted.
    """
    from rtb.backtest_snapshot_contract import RunRole
    from rtb.storage.final_results_report import role_snapshots

    try:
        block = role_snapshots(
            conn,
            candidate_db_id=candidate.id,
            candidate_public_id=candidate.candidate_id,
        )
        for entry in block.get("roles") or ():
            if not isinstance(entry, dict) or entry.get("role") != RunRole.SELECTED_IS.value:
                continue
            if (
                entry.get("stage") != "winner-revalidation"
                or entry.get("scoped_candidate_db_id") != candidate.id
                or entry.get("scoped_candidate_id") != candidate.candidate_id
                or entry.get("backtest_id") != ingested.backtest_id
                or entry.get("scoped_attempt_identity") != attempt_id
            ):
                return None
            retained_attempt = entry.get("attempt_identity")
            retained_run = entry.get("run_identity")
            if retained_attempt not in (None, attempt_id):
                return None
            if entry.get("availability") == "available" and (
                retained_attempt != attempt_id or retained_run != ingested.run_hash
            ):
                return None
            if retained_run is None:
                retained_run = _persisted_committed_run_hash(conn, ingested.backtest_id)
            if retained_run != ingested.run_hash:
                return None
            return entry
    except Exception:
        _LOG.exception("the committed selected in-sample extension could not be read")
    return None


def _persisted_committed_run_hash(
    conn: sqlite3.Connection, backtest_id: int
) -> str | None:
    """The immutable `run_hash` this database persists for one committed row.

    Used ONLY to authenticate an entry that documents no run identity of its own, so
    that an absent identity is not mistaken for a matching one. Read-only, through
    the repository this module already reads backtests with; an absent row answers
    `None`, which refuses the entry rather than accepting it.
    """
    try:
        return BacktestRepository(conn).get(backtest_id).run_hash
    except (KeyError, sqlite3.Error):
        return None


def _emit_committed_final_oos_report(
    report: BacktestReport,
    ingested: IngestResult,
    attempt_id: str,
    stage_binding: CandidateStageBinding,
    *,
    deps: TesterDeps,
    conn: sqlite3.Connection,
    campaign: Campaign,
    candidate: Candidate,
    artifacts: CandidateArtifacts,
) -> None:
    """Present the held final OOS report using its committed scope and observed window.

    `stage_binding` carries the window the AUTHENTICATED RECEIPT observed, never the
    campaign's declared bounds, and the extension is read back from the committed rows
    through the same public projection every other surface consumes. Both are DATA:
    nothing here re-parses, re-ingests, re-derives or spends another look, and an
    absent extension is reported as absent rather than replaced by another role.
    """
    if deps.report_sink is None:
        return
    _emit_backtest_report(
        deps,
        report,
        conn=conn,
        campaign=campaign,
        candidate=candidate,
        artifacts=artifacts,
        stage="out-of-sample",
        window_from=(
            _parse_date(stage_binding.evaluation_from_utc)
            if stage_binding.evaluation_from_utc is not None else None
        ),
        window_to=(
            _parse_date(stage_binding.evaluation_to_utc)
            if stage_binding.evaluation_to_utc is not None else None
        ),
        role_snapshot=_committed_final_oos_role_snapshot(
            conn, candidate=candidate, ingested=ingested, attempt_id=attempt_id
        ),
    )


def _committed_final_oos_role_snapshot(
    conn: sqlite3.Connection,
    *,
    candidate: Candidate,
    ingested: IngestResult,
    attempt_id: str,
) -> dict[str, object] | None:
    """Read this committed final OOS run's entry without changing its availability.

    The role's own PERSISTED stage is `out-of-sample`, while the attempt's native
    stage is `final-oos`; an entry is accepted only when it is scoped to this
    candidate's public slug and numeric row, carries the `final_oos` role for that
    persisted stage, names this exact committed `backtest_id` and the SAME
    authenticated attempt this commit bound, and either restates this run's immutable
    `run_hash` or legitimately carries none -- in which case the hash is authenticated
    against the persisted `backtests` row rather than assumed. An AVAILABLE entry must
    match on BOTH retained identities.

    A detached, foreign or mismatched entry is refused with `None` and is NEVER
    replaced by the initial-IS or selected-IS role, by another candidate's row, or by
    a first/latest PASS that merely sorted first. Availability itself is passed
    through UNTOUCHED: an unavailable extension keeps its own reason, detail and
    scoped attempt identity, and nothing here upgrades it into an available one.
    """
    from rtb.backtest_snapshot_contract import RunRole
    from rtb.storage.final_results_report import role_snapshots

    try:
        block = role_snapshots(
            conn,
            candidate_db_id=candidate.id,
            candidate_public_id=candidate.candidate_id,
        )
        for entry in block.get("roles") or ():
            if not isinstance(entry, dict) or entry.get("role") != RunRole.FINAL_OOS.value:
                continue
            if (
                entry.get("stage") != "out-of-sample"
                or entry.get("scoped_candidate_db_id") != candidate.id
                or entry.get("scoped_candidate_id") != candidate.candidate_id
                or entry.get("backtest_id") != ingested.backtest_id
                or entry.get("scoped_attempt_identity") != attempt_id
            ):
                return None
            retained_attempt = entry.get("attempt_identity")
            retained_run = entry.get("run_identity")
            if retained_attempt not in (None, attempt_id):
                return None
            if entry.get("availability") == "available" and (
                retained_attempt != attempt_id or retained_run != ingested.run_hash
            ):
                return None
            if retained_run is None:
                retained_run = _persisted_committed_run_hash(conn, ingested.backtest_id)
            if retained_run != ingested.run_hash:
                return None
            return entry
    except Exception:
        _LOG.exception("the committed final out-of-sample extension could not be read")
    return None


def _emit_grid_report(deps: TesterDeps, summary: object, *, stage: str) -> None:
    """Emit the ONE aggregate report for a whole structure of backtests.

    Same no-op-without-a-sink and never-fail-the-run discipline as
    `_emit_backtest_report()`. One page for the entire grid, never one
    per point -- see `rtb.reporting.html_grid`.
    """
    sink = deps.report_sink
    if sink is None:
        return
    try:
        outcome = sink.emit_grid(summary)
        _LOG.info("grid report written: %s", outcome.page_path)
    except Exception:
        _LOG.exception("operator grid report generation failed for stage %s", stage)


def _refuse_if_campaign_closed(
    conn: sqlite3.Connection, *, campaign: Campaign, dispatch: str
) -> None:
    """Read-only: refuse to dispatch `dispatch` unless the campaign is
    STILL `ACTIVE`, re-read FRESH from `conn` at the moment of the call.

    Every pipeline step that is about to launch a real external process
    calls this preflight, whether that process is a single compile/test
    or a whole optimization, walk-forward, or sensitivity structure.
    The guarded writers also open with the same fresh campaign-state
    check. Without this earlier check, a campaign closed
    out-of-band (`CAMPAIGN_REJECTED`/`COMPLETED`) was discovered only
    AFTER the runs were spent: N real backtests burned for a verdict
    that could never be recorded. Nothing was corrupted -- the gates
    fail closed correctly, which is why this is waste rather than a
    correctness defect -- but the runs are hours, and the answer was
    knowable before the first one.

    Same shape as `verify_robustness_config_usable()` above: a read-only
    precondition, checked where it is knowable, raising the SAME typed
    refusal the guarded writer itself would raise. It is a preflight,
    NOT a replacement for that writer's own check -- a campaign closed
    between this call and the gate is still caught there, inside the
    gate's own transaction, exactly as before.

    FRESH from `conn`, never the passed `campaign.state`: the dispatch
    loop does re-read the campaign per step, but `_run_with_retry()`
    re-invokes the same bound step with that SAME snapshot on every
    retry, so a snapshot read before a long failed attempt is exactly
    the stale value this check must not trust.

    A campaign row that has VANISHED is refused too, mirroring each
    gate's own `fresh_campaign_state is None` arm -- never read as
    "still active because nothing said otherwise"."""
    try:
        fresh_state: str | None = CampaignRepository(conn).get_by_row_id(campaign.id).state
    except KeyError:
        fresh_state = None

    if fresh_state is None or CampaignState(fresh_state) is not CampaignState.ACTIVE:
        raise CampaignClosedError(
            f"campaign {campaign.campaign_id!r} is {fresh_state!r}, not ACTIVE: "
            f"refusing to dispatch {dispatch} -- the gate that would "
            "record the result checks this same state and would refuse it, so every "
            "run dispatched here would be spent on a verdict that can never be "
            "persisted"
        )


def _refresh_oos_usage(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    now_fn: Callable[[], str],
    dispatch: str,
) -> tuple[Campaign, Candidate, CampaignUsage, str]:
    """Return the authoritative, just-checked OOS boundary snapshot.

    OOS producers are the irreversible boundary.  Re-read both persisted rows
    and derive every `CampaignUsage` field from them at one injected instant,
    then enforce before either producer, ingest, professional attempt, or OOS
    writer can run.  The returned usage is intentionally reused by the writer;
    it must not fall back to the drive-entry snapshot.
    """
    _refuse_if_campaign_closed(conn, campaign=campaign, dispatch=dispatch)
    fresh_campaign = CampaignRepository(conn).get(campaign.campaign_id)
    fresh_candidate = CandidateRepository(conn).get(candidate.candidate_id)
    checked_at = now_fn()
    fresh_usage = compose_campaign_usage(
        conn,
        campaign=fresh_campaign,
        candidate=fresh_candidate,
        now_fn=lambda: checked_at,
    )
    enforce_campaign_limits(
        conn,
        campaign=fresh_campaign,
        usage=fresh_usage,
        now_utc=checked_at,
    )
    return fresh_campaign, fresh_candidate, fresh_usage, checked_at


def _reserve_legacy_oos_dispatch(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    recorded_at_utc: str,
) -> None:
    """Durably claim a legacy campaign's OOS boundary before MT5 runs."""
    if conn.in_transaction:
        raise RuntimeError("durable OOS dispatch reservation requires no active transaction")
    with transaction(conn):
        row = conn.execute(
            "SELECT candidate_id FROM oos_dispatch_owners WHERE campaign_id=?",
            (campaign.id,),
        ).fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO oos_dispatch_owners "
                "(campaign_id,candidate_id,recorded_at_utc) VALUES (?,?,?)",
                (campaign.id, candidate.id, recorded_at_utc),
            )
            return
        if int(row[0]) != candidate.id:
            raise OOSWriteOnceViolationError(
                f"campaign {campaign.campaign_id!r} already reserved its locked "
                "out-of-sample dispatch for a different candidate"
            )


@contextmanager
def _claim_legacy_oos_step(
    conn: sqlite3.Connection, *, campaign: Campaign, candidate: Candidate
) -> Iterator[None]:
    """Serialize one file-backed campaign's legacy OOS-producing step."""
    filename = next(
        (filename for _, name, filename in conn.execute("PRAGMA database_list") if name == "main"),
        "",
    )
    if not filename:
        yield
        return
    try:
        with claim_handoff(
            conn,
            design_id=f"campaign-oos-dispatch:{campaign.id}",
            owner=f"candidate:{candidate.id}",
        ):
            yield
    except HandoffConflictError as exc:
        raise OOSWriteOnceViolationError(
            f"campaign {campaign.campaign_id!r} has an active legacy out-of-sample drive; "
            "wait for it to finish, then re-drive this candidate"
        ) from exc


def _step_backtested(
    conn: sqlite3.Connection,
    *,
    approved: ApprovedTarget,
    campaign: Campaign,
    candidate: Candidate,
    params: dict[str, object],
    artifacts: CandidateArtifacts,
    configs: PipelineConfigs,
    usage: CampaignUsage,
    now_fn: Callable[[], str],
    deps: TesterDeps,
) -> None:
    """Drive `BACKTESTED -> OPTIMIZED` (change
    `phase-9b-candidate-optimization`): generate the cross-product
    optimization grid from `params` (the candidate's own current
    effective params -- always its original `params_json` at this entry
    state, since no optimization pass has been recorded yet),
    dispatch `run_optimization()` bound to the campaign's IN-SAMPLE
    training window (`train_start_utc` .. `_in_sample_upper_bound()`,
    Judgment Day Phase-9 consolidated audit, item 1 -- strictly BEFORE
    `oos_start_utc`, never merely `train_end_utc`, honoring this
    codebase's half-open `[train_start_utc, oos_start_utc)` convention)
    via the SAME injectable `deps.run_backtest_fn`/`deps.parse_report_fn`
    seam every other step uses -- NEVER `oos_start_utc`/`oos_end_utc` --
    then `evaluate_optimization_gate()`, the sole sanctioned writer of
    `OPTIMIZED`.

    `base_params=params` is threaded straight into `run_optimization()`
    (Judgment Day FIX-1, CRITICAL) -- this caller already holds the
    candidate's own exact `params` (its parsed `params_json`), so the
    persisted `OptimizationResult.base_params` is guaranteed BYTE-
    IDENTICAL to `candidate.params_json`, never a float-arithmetic
    reconstruction that could silently disagree for a non-dyadic
    fractional axis (e.g. `base=0.1`, `step=0.7`).

    ONE optimization outcome does not reach the gate and is not
    `INCONCLUSIVE` either: `AllPointsUnprofitableError` (every measured
    grid point failed to make money) is caught HERE and persisted as
    `CANDIDATE_REJECTED` through `record_optimization_rejection()`, so
    the pipeline loop's next iteration returns
    `OutcomeKind.REJECTED_BY_GATE`. Structurally identical to
    `_step_generated()` catching `CompileError` and to
    `record_smoke_result()`'s dud path: a deterministic verdict about
    the candidate becomes a terminal rejection, not a "could not
    determine" the operator has to re-drive forever. Catching it here
    also keeps it away from `_run_with_retry()`, whose type-based
    classification would otherwise match its `NoSelectablePointError`
    base in `NONRETRYABLE_INCONCLUSIVE` -- that inheritance is the
    fail-closed backstop for any OTHER path, deliberately left in
    place.

    Opens with `_refuse_if_campaign_closed()`: the whole grid is
    dispatched before `evaluate_optimization_gate()` gets to check the
    campaign is still `ACTIVE`, so a campaign closed out-of-band cost N
    real backtests to discover. See that helper for why the check is a
    fresh re-read rather than this call's own `campaign` snapshot."""
    _refuse_if_campaign_closed(
        conn, campaign=campaign, dispatch="an optimization grid of real backtests"
    )
    train_start = _parse_date(campaign.train_start_utc)
    is_upper = _in_sample_upper_bound(campaign)
    grid = generate_optimization_grid(params, configs.optimization)
    cwd = artifacts.jobs_cwd / "optimization" if artifacts.jobs_cwd is not None else None
    point_summaries = _point_summary_collector(deps)
    # `None` when no sink is wired, which is what actually makes an
    # unreported run pay nothing: `run_optimization` skips the callback
    # entirely rather than calling a collector whose result is discarded.
    on_point_report = point_summaries.observe if point_summaries is not None else None
    profile_bound = (
        conn.execute(
        "SELECT 1 FROM campaign_execution_profiles WHERE campaign_id=?", (campaign.id,)
        ).fetchone()
        is not None
    )
    if isinstance(configs.optimization, AutomaticProfileConfig):
        if not profile_bound:
            raise InputBindingError("automatic profile requires persisted profile-bound execution")
        if candidate.lineage_strategy_id != configs.optimization.strategy_id:
            raise InputBindingError("automatic profile strategy reference differs from candidate")
        from rtb.storage.evidence import StagedOptimizationRepository

        grid = frozen_profile_plan(
            StagedOptimizationRepository(conn), candidate.id,
            auto_profile_baseline_parameters(conn, candidate), configs.optimization,
        ).grid()
    trial_receipts = ()
    try:
        # The only valid screening checkpoint follows Model1 robustness.
        # Legacy staged optimization starts with Model4, so it cannot reach
        # that checkpoint before dispatch; screening therefore requires the
        # execution_fidelity funnel rather than a reordered legacy route.
        if campaign.screening_opt_in and configs.execution_fidelity is None:
            raise InputBindingError(
                "profile-bound screening requires execution_fidelity: legacy staged "
                "optimization dispatches Model4 before the only valid post-Model1 "
                "screening checkpoint; configure execution_fidelity to use the funnel"
            )
        if profile_bound:
            if deps.optimization_fn is None:
                raise OptimizationEvidenceError(
                    "profile-bound optimization producer is unavailable"
                )
            produced = deps.optimization_fn(
                conn=conn,
                approved=approved,
                campaign=campaign,
                candidate=candidate,
                artifacts=artifacts,
                parameters=params,
                config=configs.optimization,
                execution_fidelity=configs.execution_fidelity,
                now_fn=now_fn,
            )
            expected_type = (
                FunnelSelectionResult
                if configs.execution_fidelity is not None
                else StagedOptimizationResult
            )
            if not isinstance(produced, expected_type):
                raise OptimizationEvidenceError(
                    "profile-bound optimization did not produce a staged result"
                )
            result = produced
        else:
            result = run_optimization(
                approved,
                artifacts.ex5_path,
                grid,
                configs.optimization,
                base_params=params,
                symbol=artifacts.symbol,
                period=artifacts.period,
                from_date=train_start,
                to_date=is_upper,
                run_backtest_fn=deps.run_backtest_fn,
                parse_report_fn=deps.parse_report_fn,
                on_point_report=on_point_report,
                before_dispatch=lambda point: _reserve_execution(
                    deps, kind="MODEL1", candidate=candidate, stage="optimization",
                    subject=f"config={configs.optimization!r};point={point.index};params={dict(point.params)!r}",
                ),
                cwd=cwd,
                **_model_kwargs(artifacts, configs, robustness=True),
            )
    except AllPointsUnprofitableError as exc:
        if profile_bound:
            from rtb.campaign.staged_optimization_gate import (
                require_profile_bound_optimization_loss,
            )
            authenticated = require_profile_bound_optimization_loss(
                conn, candidate, configs.optimization,
                (artifacts.jobs_cwd or Path("backend/var/tester_jobs")) / "exploratory",
            )
            if authenticated != exc.point_results:
                raise InputBindingError("staged loss differs from authenticated full grid") from exc
        # `configs.optimization.min_trades_per_point`, NOT
        # `exc.min_trades_per_point`: the writer re-derives the verdict
        # from the CAMPAIGN's own declared floor, so an exception
        # carrying some other floor fails that re-derivation loudly
        # instead of buying a rejection. (They are the same value on
        # every honest path -- `run_optimization()` threads this exact
        # config field into the builder.)
        # THE UNSELECTABLE GRID STILL GETS ITS REPORT, and it is the one
        # an operator most needs: every point was measured and every one
        # lost money. Emitting only on the success path left the whole
        # "no selectable point" branch of the page unreachable, so the
        # single outcome the aggregate report exists to explain produced
        # no report at all.
        _emit_unselectable_grid(
            deps,
            exc,
            campaign=campaign,
            candidate=candidate,
            artifacts=artifacts,
            grid=grid,
            base_params=params,
        )
        record_optimization_rejection(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=usage,
            point_results=exc.point_results,
            min_trades_per_point=configs.optimization.min_trades_per_point,
            now_utc=now_fn(),
        )
        return
    if isinstance(result, FunnelSelectionResult):
        _emit_staged_optimization_grid(
            conn, deps, result, campaign=campaign, candidate=candidate, artifacts=artifacts
        )
        evaluate_funnel_selection_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            usage=usage,
            now_utc=now_fn(),
        )
        return
    if isinstance(result, StagedOptimizationResult):
        _emit_staged_optimization_grid(
            conn, deps, result, campaign=campaign, candidate=candidate, artifacts=artifacts
        )
        evaluate_staged_optimization_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            usage=usage,
            now_utc=now_fn(),
        )
        return
    _emit_optimization_grid(
        deps,
        result,
        campaign=campaign,
        candidate=candidate,
        artifacts=artifacts,
        point_summaries=(point_summaries.summaries if point_summaries is not None else None),
    )
    evaluate_optimization_gate(
        conn,
        campaign=campaign,
        candidate=candidate,
        result=result,
        config=configs.optimization,
        evaluation_from_utc=train_start.isoformat(),
        evaluation_to_utc=is_upper.isoformat(),
        usage=usage,
        now_utc=now_fn(),
        trial_receipts=trial_receipts,
    )


@dataclasses.dataclass(slots=True)
class _PointSummaryCollector:
    """Keeps one operator metric table per optimization grid point.

    Fed by `rtb.optimization.runner`'s optional observer, which sees each
    point's parsed report while it is still in hand. Only a FIXED handful
    of scalars is retained per point -- never the deal table, which is
    what would make memory grow with the grid and is the cost the single
    aggregate report exists to avoid.

    An unreported run pays NOTHING, and the mechanism is
    `_point_summary_collector()` returning `None` rather than anything
    this class does. A previous version of this docstring claimed the
    saving while the call site wired `observe` unconditionally, so a run
    with no sink summarised every grid point and threw the results away.
    If you change either side, change both -- the claim is only true for
    as long as the factory really refuses to build a collector.
    """

    summaries: dict[int, object] = dataclasses.field(default_factory=dict)

    def observe(self, point: object, report: object) -> None:
        # `summarize_backtest_report()` REFUSES a report whose summary grid
        # disagrees with its deal rows -- correctly, since that means one of
        # them was extracted wrongly. Here that must cost this point's detail
        # columns and nothing else: the grid's own measurement is already
        # recorded, and a refusal to summarise must never propagate into it.
        try:
            from rtb.tester.performance import summarize_backtest_report

            self.summaries[point.index] = summarize_backtest_report(report)
        except Exception:
            _LOG.debug(
                "no per-point metric detail for grid point %s",
                getattr(point, "index", "?"),
                exc_info=True,
            )


def _point_summary_collector(deps: TesterDeps) -> _PointSummaryCollector | None:
    """A collector only when something will read what it collects.

    `None` when no report sink is wired. The gate belongs HERE rather
    than at the emission point, because by the time
    `_emit_optimization_grid()` checks the same condition every point has
    already been summarised -- the work would be done and discarded.
    """
    if deps.report_sink is None:
        return None
    return _PointSummaryCollector()


def _emit_staged_optimization_grid(
    conn: sqlite3.Connection,
    deps: TesterDeps,
    result: FunnelSelectionResult | StagedOptimizationResult,
    *,
    campaign: Campaign,
    candidate: Candidate,
    artifacts: CandidateArtifacts,
) -> None:
    """Emit one grid reconstructed from authenticated staged evidence.

    The staged result deliberately holds only identity and winner digests.
    Reauthenticate it before projecting completed plan, dispatch, and outcome
    records; reporting remains observational.
    """
    if deps.report_sink is None:
        return
    try:
        if isinstance(result, FunnelSelectionResult):
            reconstruct_funnel_selection(conn, candidate.id, result)
            stage = "SCREENING_MODEL1_M1_OHLC"
            plan = StagedOptimizationRepository(conn).get_plan(candidate.id)
            if plan is None:
                raise ValueError("authenticated staged plan is unavailable")
            ordinals = range(len(json.loads(plan.plan_json)["points"]))
        else:
            reconstruct_staged_optimization(conn, candidate.id, result)
            stage = "DECISIVE_MODEL4"
            promotion = conn.execute(
                "SELECT shortlist_json FROM staged_promotions WHERE candidate_id=?", (candidate.id,)
            ).fetchone()
            if promotion is None:
                raise ValueError("authenticated staged promotion is unavailable")
            ordinals = tuple(point["ordinal"] for point in json.loads(promotion[0])["shortlist"])
        repository = StagedOptimizationRepository(conn)
        evidence: list[dict[str, object]] = []
        for ordinal in ordinals:
            selection = resolve_staged_attempt(
                repository, candidate_id=candidate.id, stage=stage, ordinal=ordinal
            )
            if selection.outcome is None:
                raise ValueError("authenticated staged outcome is unavailable")
            _status, outcome_json, _receipt_json = selection.outcome
            # Resolution returns PASS with dispatch/receipt or raises; measured-but-unselectable
            # points remain reportable.
            outcome = json.loads(outcome_json)
            metrics = outcome.get("metrics", outcome)
            if not isinstance(metrics, dict):
                raise ValueError("authenticated staged metrics are malformed")
            identity = json.loads(selection.dispatch.identity_json)
            evidence.append({
                "ordinal": ordinal,
                "parameters": identity["parameters"],
                "net_profit": metrics["net_profit"],
                "max_drawdown": metrics["max_drawdown"],
                "total_trades": metrics["total_trades"],
                "objective": outcome["objective"],
                "selectable": outcome["selectable"],
            })
        from rtb.orchestrator.profile_evidence_binding import bind_staged_profile_evidence
        from rtb.reporting.builders import grid_from_staged_evidence

        try:
            profile_evidence = bind_staged_profile_evidence(
                conn, candidate_id=candidate.id, result=result,
                report_root=Path(artifacts.jobs_cwd or "backend/var/tester_jobs") / "exploratory",
            )
        except Exception:
            _LOG.exception("optional staged optimization profile evidence is unavailable")
            profile_evidence = None
        summary = grid_from_staged_evidence(
            base_params=json.loads(result.winner_parameters_json),
            evidence=evidence,
            winner_ordinal=result.winner_ordinal,
            profile_evidence_json=profile_evidence,
            identity=_report_identity(
                campaign=campaign, candidate=candidate, artifacts=artifacts, stage="optimization"
            ),
        )
    except Exception:
        _LOG.exception("could not build the staged optimization grid report")
        return
    _emit_grid_report(deps, summary, stage="optimization")


def _emit_optimization_grid(
    deps: TesterDeps,
    result: object,
    *,
    campaign: Campaign,
    candidate: Candidate,
    artifacts: CandidateArtifacts,
    point_summaries: dict[int, object] | None = None,
) -> None:
    """The optimization grid's single aggregate report.

    Emitted from HERE rather than from inside
    `rtb.optimization.runner.run_optimization()`, deliberately. That
    function is dispatched once per grid point and holds no parsed report
    after scoring a point, so a hook there would either write one page
    per point -- hundreds of files, multiplied run time -- or would need
    to retain every point's deal table in memory. The driver already
    holds the finished `OptimizationResult`, which carries exactly what
    an aggregate page needs.
    """
    if deps.report_sink is None:
        return
    try:
        from rtb.reporting.builders import grid_from_optimization

        summary = grid_from_optimization(
            result,  # type: ignore[arg-type]
            _report_identity(
                campaign=campaign,
                candidate=candidate,
                artifacts=artifacts,
                stage="optimization",
            ),  # type: ignore[arg-type]
            point_summaries=point_summaries,
        )
    except Exception:
        _LOG.exception("could not build the optimization grid report")
        return
    _emit_grid_report(deps, summary, stage="optimization")


def _emit_approval_summary(
    deps: TesterDeps,
    conn: sqlite3.Connection,
    *,
    candidate: Candidate,
    artifacts: CandidateArtifacts,
) -> None:
    """The whole expediente of a candidate that just reached
    APPROVED_FOR_DEMO.

    AFTER the freeze, not before: the summary reports the approval, so it
    must not exist for a candidate whose freeze then failed. And read
    from the same connection the freeze committed on, so what it shows is
    what was recorded.

    Same never-fail-the-run discipline as every other emission point, and
    here it is load-bearing rather than tidy: this is the LAST thing the
    pipeline does, and a rendering fault that propagated would turn a
    completed, correctly-approved campaign into a traceback. The approval
    is already durable in the database by this point; the page is a
    reading of it.
    """
    sink = deps.report_sink
    if sink is None:
        return
    try:
        from rtb.reporting import RunIdentity
        from rtb.reporting.approval import approval_view

        view = approval_view(
            conn,
            candidate.candidate_id,
            identity=RunIdentity(
                symbol=artifacts.symbol,
                period=artifacts.period,
                design_id=artifacts.design_id,
                code_sha256=artifacts.code_sha256,
            ),
        )
        outcome = sink.emit_approval(view)
        _LOG.info("approval summary written: %s", outcome.page_path)
    except Exception:
        _LOG.exception("operator approval summary generation failed")


def _emit_robustness_page(
    deps: TesterDeps,
    result: object,
    *,
    config: object,
    campaign: Campaign,
    candidate: Candidate,
    artifacts: CandidateArtifacts,
    stage: str,
    real_max_drawdown: float | None = None,
    real_net_profit: float | None = None,
    profile_context: object | None = None,
) -> None:
    """The dedicated page for ONE robustness stage.

    This REPLACED the generic aggregate grid page these two stages used
    to emit. That page draws a structure of backtests as an
    undifferentiated point cloud, which is the wrong reading for both: a
    fold's subject is TIME and a perturbation's is DISTANCE FROM THE
    CENTRE, and neither survives being sorted by result. Emitting both
    would also put two rows on the index for one measurement.

    `rtb.reporting.builders.grid_from_walk_forward` and
    `grid_from_sensitivity` therefore now have NO production caller --
    `python -m rtb.reporting grid` reaches only `grid_from_optimization`,
    since its `--result` argument takes an `OptimizationResult.to_json()`
    payload. They are kept, tested, for a caller holding one of those
    results in-process, and that is the whole justification. An earlier
    version of this docstring claimed the CLI reached them, which was
    false and would have sent the next reader to a subcommand that does
    not accept those results.

    Dispatched on `stage`, not on the result type, because the three
    view builders take DIFFERENT arguments -- a type switch would still
    need the branch, and would then carry a second way to be wrong.
    Same never-fail-the-run discipline as every other emission point:
    the measurement is already taken by the time this runs, and a
    rendering fault must not cost the gate.
    """
    sink = deps.report_sink
    if sink is None:
        return
    try:
        from rtb.reporting.robustness import (
            monte_carlo_view,
            sensitivity_view,
            true_walk_forward_view,
            walk_forward_view,
        )

        identity = _report_identity(
            campaign=campaign, candidate=candidate, artifacts=artifacts, stage=stage
        )
        if stage == "walk-forward":
            outcome = sink.emit_walk_forward(
                walk_forward_view(result, config, identity)  # type: ignore[arg-type]
            )
        elif stage == "true-walk-forward":
            outcome = sink.emit_true_walk_forward(
                true_walk_forward_view(result, config, identity)  # type: ignore[arg-type]
            )
        elif stage == "sensitivity":
            profile_evidence = None
            if profile_context is not None:
                from rtb.orchestrator.profile_evidence_binding import bind_oat_profile_evidence

                profile_evidence = bind_oat_profile_evidence(profile_context, result)
            outcome = sink.emit_sensitivity(
                sensitivity_view(result, config, identity,  # type: ignore[arg-type]
                                 profile_evidence_json=profile_evidence)
            )
        elif stage == "monte-carlo":
            outcome = sink.emit_monte_carlo(
                monte_carlo_view(
                    result,
                    config,
                    identity,  # type: ignore[arg-type]
                    real_max_drawdown=real_max_drawdown,
                    real_net_profit=real_net_profit,
                )
            )
        else:
            _LOG.warning("no robustness report builder for stage %s", stage)
            return
        _LOG.info("%s report written: %s", stage, outcome.page_path)
    except Exception:
        _LOG.exception("operator %s report generation failed", stage)


def _emit_unselectable_grid(
    deps: TesterDeps,
    error: AllPointsUnprofitableError,
    *,
    campaign: Campaign,
    candidate: Candidate,
    artifacts: CandidateArtifacts,
    grid: object,
    base_params: Mapping[str, object],
) -> None:
    """The aggregate page for a grid in which NO point was selectable.

    `AllPointsUnprofitableError` carries the measured `point_results`, so
    the grid is reported in full even though there is no winner -- which
    is the whole value here. The rejection is a VERDICT the factory
    genuinely measured, and an operator asked to accept it deserves the
    numbers behind it rather than a bare state transition.
    """
    if deps.report_sink is None:
        return
    try:
        from rtb.reporting.builders import grid_from_unselectable_points

        summary = grid_from_unselectable_points(
            error.point_results,
            grid,
            base_params,
            _report_identity(
                campaign=campaign,
                candidate=candidate,
                artifacts=artifacts,
                stage="optimization",
            ),
        )
    except Exception:
        _LOG.exception("could not build the unselectable-grid report")
        return
    _emit_grid_report(deps, summary, stage="optimization")


def _persist_profiled_final_oos_projection(
    conn: sqlite3.Connection,
    *,
    report: BacktestReport,
    binding: StrategyBinding,
    campaign: Campaign,
    candidate: Candidate,
    usage: CampaignUsage,
    oos_criterion: Callable[[BacktestMetrics], bool],
    promotion_policy: OOSPromotionPolicy | None,
    promotion_preflight: _OOSPromotionPreflight | None,
    now_fn: Callable[[], str],
    artifacts: CandidateArtifacts | None = None,
    capture: object | None = None,
    on_committed: Callable[
        [BacktestReport, IngestResult, str, CandidateStageBinding], None
    ] | None = None,
) -> int:
    """Commit the complete derived OOS projection as one SQLite unit.

    The authenticated professional attempt is deliberately committed before this
    helper is entered.  A crash here rolls back only the derived backtest/result/
    binding projection, allowing replay to reconstruct it without another spawn.
    `usage` was authoritatively recomputed and enforced immediately before the
    final-OOS producer; this writer reuses that exact snapshot.

    The attempt's own extension is built from the same authenticated attempt this
    writer binds, immediately BEFORE the derived projection is ingested: a run whose
    bytes cannot be retained refuses here, and the enclosing transaction rolls the
    whole projection back rather than leaving a committed OOS result whose
    evidence is missing.

    The optional `on_committed` observer is the postcommit seam: it receives the
    already-held report, the exact `IngestResult` this transaction committed, the
    authenticated attempt this binding names and the OBSERVED receipt window, and it
    runs ONLY after the owning commit -- never while another transaction still holds
    that commit open (`conn.in_transaction`). It observes the FIRST association of
    this candidate stage, so a canonical `run_hash` reuse still reports the run while
    a committed replay does not report it again. An observer that raises is logged
    and can change neither the committed measurement nor the returned backtest id.
    """
    from rtb.backtest_snapshot_contract import RunRole

    with transaction(conn):
        recorded_at_utc = now_fn()
        attempt = FinalOosRepository(conn).active_attempt(
            campaign_id=campaign.id, candidate_id=candidate.id
        )
        authenticated = ProfessionalAttemptRepository(conn).require_passing_attempt(
            attempt_id=attempt.attempt_id,
            candidate_id=candidate.id,
            stage=FinalOosRepository.STAGE,
        )
        receipt = TesterExecutionReceipt.from_json(authenticated.receipt_json or "")
        stage_binding = CandidateStageBinding(
            candidate_id=candidate.id,
            stage="out-of-sample",
            recorded_at_utc=recorded_at_utc,
        )
        # The window a page declares is the OBSERVED one the receipt attests, never the
        # campaign's declared bounds, and it travels as DATA: the persisted
        # association keeps its migration-025 shape untouched.
        observed = receipt.post_run_evidence
        emission_binding = CandidateStageBinding(
            candidate_id=candidate.id,
            stage="out-of-sample",
            recorded_at_utc=recorded_at_utc,
            evaluation_from_utc=(
                observed.actual_window_from_utc if observed is not None else None
            ),
            evaluation_to_utc=(
                observed.actual_window_to_utc if observed is not None else None
            ),
        )
        first_association = (
            on_committed is not None
            and CandidateBacktestRepository(conn).get(candidate.id, "out-of-sample") is None
        )
        snapshot = (
            _professional_snapshot_write(
                conn,
                capture=capture,
                role=RunRole.FINAL_OOS,
                stage="out-of-sample",
                attempt_id=attempt.attempt_id,
                report=report,
                binding=binding,
                stage_binding=stage_binding,
                receipt=receipt,
                campaign=campaign,
                candidate=candidate,
                artifacts=artifacts,
                recorded_at_utc=recorded_at_utc,
            )
            if artifacts is not None
            else None
        )
        ingest = ingest_report(
            conn,
            report,
            binding,
            ingested_at_utc=recorded_at_utc,
            candidate_stage=stage_binding,
            snapshot=snapshot,
        )
        raw_metrics_json = _metrics_json(report.metrics)
        positive_inconclusive = False
        if promotion_policy is None:
            passed = bool(oos_criterion(report.metrics))
            metrics_json = raw_metrics_json
        else:
            if promotion_preflight is None:
                raise DegradedInputError("OOS promotion preflight was not completed")
            promotion = _professional_oos_result(
                conn,
                backtest_id=ingest.backtest_id,
                metrics=report.metrics,
                policy=promotion_policy,
                preflight=promotion_preflight,
            )
            passed = promotion.verdict is EvidenceVerdict.PASS
            positive_inconclusive = promotion.verdict is EvidenceVerdict.POSITIVE_INCONCLUSIVE
            metrics_json = oos_decision_metrics_json(
                raw_metrics_json,
                result=promotion,
                policy=promotion_policy,
                search_cost=promotion_preflight.search_cost,
            )
        _, oos_result = record_oos_result(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=usage,
            passed=passed,
            backtest_id=ingest.backtest_id,
            metrics_json=metrics_json,
            now_utc=now_fn(),
            limits_already_checked=True,
            positive_inconclusive=positive_inconclusive,
        )
        attempt = FinalOosRepository(conn).active_attempt(
            campaign_id=campaign.id, candidate_id=candidate.id
        )
        authenticated = ProfessionalAttemptRepository(conn).require_passing_attempt(
            attempt_id=attempt.attempt_id,
            candidate_id=candidate.id,
            stage=FinalOosRepository.STAGE,
        )
        stored = BacktestRepository(conn).get(ingest.backtest_id)
        FinalOosRepository(conn).append_binding(
            campaign_id=campaign.id,
            candidate_id=candidate.id,
            attempt_id=attempt.attempt_id,
            receipt_sha256=authenticated.receipt_sha256 or "",
            report_sha256=receipt.report_sha256,
            outcome_sha256=hashlib.sha256((authenticated.outcome_json or "").encode()).hexdigest(),
            backtest_id=ingest.backtest_id,
            run_hash=stored.run_hash,
            oos_result_id=oos_result.id,
            metrics_sha256=hashlib.sha256(metrics_json.encode()).hexdigest(),
            recorded_at_utc=now_fn(),
        )
        _require_profiled_final_oos_binding(
            conn, campaign=campaign, candidate=candidate, binding=binding
        )
        committed_attempt_id = attempt.attempt_id
    if first_association and on_committed is not None and not conn.in_transaction:
        try:
            on_committed(report, ingest, committed_attempt_id, emission_binding)
        except Exception:
            _LOG.exception("final out-of-sample postcommit report observer failed")
    return ingest.backtest_id


def _measure_sensitivity(
    conn: sqlite3.Connection,
    *,
    approved: ApprovedTarget,
    campaign: Campaign,
    candidate: Candidate,
    binding: StrategyBinding,
    params: dict[str, object],
    artifacts: CandidateArtifacts,
    configs: PipelineConfigs,
    now_fn: Callable[[], str],
    deps: TesterDeps,
    report_contexts: list | None = None,
) -> tuple[SensitivityResult, date, date]:
    oat_plan = None
    if getattr(configs.sensitivity, "mode", None) == "percentage-oat-v1":
        from rtb.optimization.profile_plan import _typed, canonical
        from rtb.sensitivity.profile_plan import build_percentage_oat_plan
        from rtb.serialization import canonical_json_matches

        native = CandidateRepository(conn).get(candidate.candidate_id)
        effective = _resolve_effective_params(conn, native)
        pinned = CampaignRobustnessConfigRepository(conn).get(campaign.id)
        if (native.id != candidate.id or native.campaign_id != campaign.id
                or native.lineage_strategy_id != configs.sensitivity.strategy_id
                or binding.strategy_id != configs.sensitivity.strategy_id
                or canonical(_typed(params)) != canonical(_typed(effective))
                or canonical(_typed(json.loads(native.params_json))) != canonical(_typed(effective))
                or pinned is None
                or not canonical_json_matches(
                    pinned.sensitivity_json, canonical_config_json(configs.sensitivity)
                )):
            raise GridSpecError("percentage OAT native candidate/anchor/config binding differs")
        native_campaign = CampaignRepository(conn).get_by_row_id(native.campaign_id)
        window_fields = ("train_start_utc", "train_end_utc", "oos_start_utc")
        if (native_campaign.id != campaign.id
                or native_campaign.campaign_id != campaign.campaign_id
                or any(getattr(native_campaign, field) != getattr(campaign, field)
                       for field in window_fields)):
            raise GridSpecError("percentage OAT native campaign/window binding differs")
        oat_plan = build_percentage_oat_plan(effective, configs.sensitivity, anchor_provenance={
            "source": "native-current-candidate-and-selected-params",
            "candidate_id": native.candidate_id, "campaign_id": native_campaign.campaign_id,
            "strategy_id": native.lineage_strategy_id,
            "strategy_revision_reference": configs.sensitivity.strategy_revision,
            "evaluation_from_utc": native_campaign.train_start_utc,
            "evaluation_to_utc": _in_sample_upper_bound(native_campaign).isoformat(),
        })
    grid = (oat_plan.grid() if oat_plan is not None
            else generate_perturbation_grid(params, configs.sensitivity))
    cwd = artifacts.jobs_cwd / "sens" if artifacts.jobs_cwd is not None else None
    train_start = _parse_date(campaign.train_start_utc)
    is_upper = _in_sample_upper_bound(campaign)

    def _load_point(point: GridPoint) -> GridPointResult | None:
        evidence = CandidateBacktestRepository(conn).get_evidence(
            candidate.id, sensitivity_stage(point.index)
        )
        if evidence is None:
            return None
        if (
            evidence.inputs_json != canonical_point_inputs_json(point)
            or evidence.evaluation_from_utc != train_start.isoformat()
            or evidence.evaluation_to_utc != is_upper.isoformat()
        ):
            raise GridSpecError(
                f"persisted sensitivity evidence for point {point.index!r} is bound "
                "to different inputs or evaluation window"
            )
        stored = BacktestRepository(conn).get(evidence.backtest_id)
        return GridPointResult(
            index=point.index,
            param_name=point.param_name,
            offset=point.offset,
            net_profit=stored.total_net_profit,
            profit_factor=stored.profit_factor,
            expected_payoff=stored.expected_payoff,
            total_trades=stored.total_trades,
            max_drawdown=stored.max_drawdown,
            max_drawdown_percent=stored.max_drawdown_percent,
            backtest_id=stored.id,
        )

    def _persist_point(point: GridPoint, report: BacktestReport) -> int:
        recorded_at_utc = now_fn()
        return ingest_report(
            conn,
            report,
            binding,
            ingested_at_utc=recorded_at_utc,
            candidate_stage=CandidateStageBinding(
                candidate_id=candidate.id,
                stage=sensitivity_stage(point.index),
                recorded_at_utc=recorded_at_utc,
                inputs_json=canonical_point_inputs_json(point),
                evaluation_from_utc=train_start.isoformat(),
                evaluation_to_utc=is_upper.isoformat(),
            ),
        ).backtest_id

    result = run_sensitivity(
        approved,
        artifacts.ex5_path,
        grid,
        configs.sensitivity,
        symbol=artifacts.symbol,
        period=artifacts.period,
        from_date=train_start,
        to_date=is_upper,
        run_backtest_fn=deps.run_backtest_fn,
        parse_report_fn=deps.parse_report_fn,
        load_point_result_fn=_load_point,
        persist_point_report_fn=_persist_point,
        before_dispatch=lambda point: _reserve_execution(
            deps, kind="MODEL1", candidate=candidate, stage="sensitivity",
            subject=(f"config={configs.sensitivity!r};point={point.index};params={dict(point.params)!r}"
                     + (f";oat_plan={oat_plan.envelope_json}" if oat_plan is not None else "")),
        ),
        cwd=cwd,
        **_model_kwargs(artifacts, configs, robustness=True),
    )
    if oat_plan is not None and report_contexts is not None:
        from rtb.orchestrator.profile_evidence_binding import OatReportContext

        report_contexts.append(OatReportContext(
            oat_plan.envelope_json, candidate.candidate_id, campaign.campaign_id,
            (campaign.train_start_utc, is_upper.isoformat()),
        ))
    return result, train_start, is_upper


def _load_persisted_sensitivity_result(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    configs: PipelineConfigs,
) -> tuple[SensitivityResult, str, str, str, bool]:
    """Read-only validation and consumption of frozen sensitivity evidence."""
    stored = SensitivityResultRepository(conn).get(candidate.id)
    if stored is None:
        raise InputBindingError(
            f"candidate {candidate.candidate_id!r} reached WALK_FORWARD_PASSED without "
            "the required canonical pre-OOS sensitivity aggregate"
        )
    try:
        grid_points = tuple(
            GridPoint(
                index=point["index"],
                param_name=point["param_name"],
                offset=point["offset"],
                params=point["params"],
            )
            for point in json.loads(stored.grid_points_json)
        )
        point_results = tuple(
            GridPointResult(
                index=point["index"],
                param_name=point["param_name"],
                offset=point["offset"],
                net_profit=point["net_profit"],
                profit_factor=point["profit_factor"],
                expected_payoff=point["expected_payoff"],
                total_trades=point["total_trades"],
                max_drawdown=point["max_drawdown"],
                max_drawdown_percent=point["max_drawdown_percent"],
                backtest_id=point["backtest_id"],
            )
            for point in json.loads(stored.grid_metrics_json)
        )
        result = build_sensitivity_result(
            json.loads(stored.base_params_json),
            grid_points,
            point_results,
            max_neighbor_profit_degradation=configs.sensitivity.max_neighbor_profit_degradation,
        )
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise InputBindingError(
            f"candidate {candidate.candidate_id!r} has malformed canonical sensitivity evidence"
        ) from exc
    if candidate.campaign_id != campaign.id:
        raise InputBindingError("persisted sensitivity evidence has mismatched campaign ownership")
    try:
        _validate_sensitivity_evidence(
            conn, campaign, candidate, result, configs.sensitivity,
            evaluation_from_utc=stored.evaluation_from_utc,
            evaluation_to_utc=stored.evaluation_to_utc,
        )
        _validate_sensitivity_aggregates(
            candidate, result, configs.sensitivity.max_neighbor_profit_degradation
        )
    except CampaignError as exc:
        raise InputBindingError("persisted sensitivity evidence does not match its inputs") from exc
    if (
        result.robust_point_fraction != stored.robust_point_fraction
        or result.baseline_net_profit != stored.baseline_net_profit
    ):
        raise InputBindingError("persisted sensitivity evidence has aggregate drift")
    return (
        result,
        stored.evaluation_from_utc,
        stored.evaluation_to_utc,
        stored.recorded_at_utc,
        stored.passed,
    )


def _load_persisted_walk_forward_result(
    conn: sqlite3.Connection, *, approved: ApprovedTarget, campaign: Campaign, candidate: Candidate,
    params: Mapping[str, object], artifacts: CandidateArtifacts, configs: PipelineConfigs,
    deps: TesterDeps,
) -> tuple[object, str, bool]:
    """Read-only validation and consumption of frozen walk-forward evidence."""
    stored = WalkForwardResultRepository(conn).get(candidate.id)
    if stored is None:
        raise InputBindingError("persisted walk-forward evidence is missing")
    try:
        result = build_walk_forward_result(
            tuple(FoldWindow(**item) for item in json.loads(stored.fold_windows_json)),
            tuple(FoldResult(**item) for item in json.loads(stored.fold_metrics_json)),
        )
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise InputBindingError("persisted walk-forward evidence is malformed") from exc
    if candidate.campaign_id != campaign.id:
        raise InputBindingError("persisted walk-forward evidence has mismatched campaign ownership")
    windows = generate_fold_windows(
        campaign.train_start_utc, campaign.oos_start_utc, configs.walk_forward
    )
    try:
        stored_provenance = json.loads(stored.provenance_json)
        has_account = (isinstance(stored_provenance, dict)
                       and "m1_profile_account" in stored_provenance)
    except (TypeError, ValueError) as exc:
        raise InputBindingError("persisted walk-forward provenance is malformed") from exc
    account = _walk_forward_account(deps, artifacts, configs) if has_account else None
    if has_account and account is None:
        profiles = ExecutionProfileRepository(conn)
        profile_id = profiles.project_for_campaign(campaign.id).profile_id
        if profile_id is None:
            raise InputBindingError("persisted walk-forward account is unavailable")
        profile = profiles.runtime_projection(profile_id).runtime_profile
        account = {
            "deposit": float(profile.deposit), "currency": profile.currency,
            "leverage": profile.leverage,
        }
    provenance_json, provenance_sha256 = _walk_forward_provenance(
        approved=approved, campaign=campaign, candidate=candidate, params=params,
        artifacts=artifacts, configs=configs, windows=windows,
        m1_profile_account=account,
    )
    if (stored.provenance_json, stored.provenance_sha256) != (provenance_json, provenance_sha256):
        raise InputBindingError(
            "persisted walk-forward evidence provenance does not match its inputs"
        )
    try:
        _validate_walk_forward_config_binding(conn, campaign, configs.walk_forward)
        _validate_fold_confinement(campaign, result)
        _validate_walk_forward_aggregates(candidate, result)
    except CampaignError as exc:
        raise InputBindingError(
            "persisted walk-forward evidence does not match its inputs"
        ) from exc
    if (result.profitable_fold_fraction, result.max_fold_profit_share) != (
        stored.profitable_fold_fraction, stored.max_fold_profit_share
    ):
        raise InputBindingError("persisted walk-forward evidence has aggregate drift")
    return result, stored.recorded_at_utc, stored.passed


def _load_persisted_monte_carlo_result(
    conn: sqlite3.Connection, *, campaign: Campaign, candidate: Candidate, configs: PipelineConfigs
) -> tuple[MonteCarloResult, MonteCarloVisualizationV1, float, object, object, bool]:
    """Reconstruct and validate frozen Monte Carlo evidence without resampling."""
    stored = MonteCarloResultRepository(conn).get(candidate.id)
    if stored is None:
        raise InputBindingError("persisted Monte Carlo evidence is missing")
    config = configs.monte_carlo
    if config.seed is None:
        config = dataclasses.replace(
            config, seed=derive_seed(campaign.campaign_id, candidate.candidate_id),
        )
    baseline_id = CandidateBacktestRepository(conn).get(candidate.id, sensitivity_stage(0))
    artifact = MonteCarloVisualizationArtifactRepository(conn).get(candidate.id)
    if baseline_id is None or stored.backtest_id != baseline_id or artifact is None:
        raise InputBindingError("persisted Monte Carlo evidence is incomplete")
    try:
        payload = json.loads(stored.result_json)
        artifact_payload = json.loads(artifact.artifact_json)
        if not isinstance(payload, dict) or not isinstance(artifact_payload, dict):
            raise ValueError("Monte Carlo evidence must be an object")
        payload["methods"] = tuple(payload.get("methods", ()))
        result = MonteCarloResult(**payload)
        provenance = artifact_payload["provenance"]
        percentiles = artifact_payload["percentiles"]
        paths = artifact_payload["representative_paths"]
        if not (
            isinstance(provenance, dict)
            and isinstance(percentiles, dict)
            and isinstance(paths, list)
        ):
            raise ValueError("Monte Carlo visualization artifact is malformed")
        visualization = MonteCarloVisualizationV1(
            schema_version=artifact_payload["schema_version"],
            step_axis=tuple(artifact_payload["step_axis"]),
            unit=artifact_payload["unit"],
            observed=tuple(artifact_payload["observed"]),
            percentile_curves=tuple(
                tuple(percentiles[key]) for key in ("p05", "p10", "p25", "p50", "p75", "p90", "p95")
            ),
            representative_paths=tuple(
                RepresentativePathV1(
                    rank=path["rank"],
                    simulation_index=path["simulation_index"],
                    values=tuple(path["values"]),
                )
                for path in paths
            ),
            provenance=VisualizationProvenanceV1(
                seed=provenance["seed"],
                config_json=json.dumps(provenance["config"], sort_keys=True, separators=(",", ":")),
                input_sha256=provenance["input_sha256"],
                engine_version=provenance["engine_version"],
                numpy_version=provenance["numpy_version"],
            ),
        )
        deals = DealRepository(conn).list_for_backtest(baseline_id)
        cost_facts, cost_conversion = cost_inputs_for_evaluation(
            conn, campaign.id, config, candidate_row_id=candidate.id, backtest_id=baseline_id
        )
        series = extract_pnl_series(
            deals,
            config,
            opening_balance=opening_balance_for(conn, baseline_id),
            cost_facts=cost_facts,
            cost_conversion=cost_conversion,
        )
        baseline = BacktestRepository(conn).get(baseline_id)
    except (KeyError, TypeError, ValueError, json.JSONDecodeError, DegradedInputError) as exc:
        raise InputBindingError("persisted Monte Carlo evidence is malformed") from exc
    if (
        baseline.max_drawdown != stored.real_max_drawdown
        or result.to_json() != stored.result_json
        or result.seed != config.seed
        or artifact.schema_version != 1
        or visualization.to_json() != artifact.artifact_json
        or hashlib.sha256(artifact.artifact_json.encode()).hexdigest() != artifact.artifact_sha256
        or visualization.provenance.seed != config.seed
        or visualization.provenance.config_json != monte_carlo_provenance_json(config)
        or visualization.provenance.input_sha256 != pnl_series_sha256(series)
    ):
        raise InputBindingError("persisted Monte Carlo evidence does not match its inputs")
    return result, visualization, stored.real_max_drawdown, series, config, stored.passed


def _produce_revalidation_or_reject_inconclusive(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    usage: CampaignUsage,
    now_fn: Callable[[], str],
    produce: Callable[[], object],
) -> object | None:
    """Run the producer and terminally reject only exhausted lineage."""
    rejected = reject_exhausted_revalidation_retries(
        conn, campaign=campaign, candidate=candidate, usage=usage, now_fn=now_fn,
    )
    if rejected is not None:
        return None
    try:
        return produce()
    except WinnerRevalidationTechnicalInconclusiveError:
        rejected = reject_exhausted_revalidation_retries(
            conn, campaign=campaign, candidate=candidate, usage=usage, now_fn=now_fn,
        )
        if rejected is not None:
            return None
        raise


def _run_true_walk_forward_gate(
    conn, *, approved, campaign, candidate, params, artifacts, configs, usage, now_fn, deps,
) -> bool:
    """Produce or replay the pinned true-WFO gate; return True for a rejection."""
    if configs.true_walk_forward is None:
        raise FoldExecutionError(
            "profile-bound campaign requires configured true walk-forward"
        )
    true_wfo = TrueWalkForwardEvidenceRepository(conn).get(candidate.id)
    if true_wfo is None:
        if deps.true_walk_forward_fn is None:
            raise InputBindingError(
                "profile-bound campaign has no true walk-forward producer"
            )
        deps.true_walk_forward_fn(
            conn=conn,
            approved=approved,
            campaign=campaign,
            candidate=candidate,
            artifacts=artifacts,
            parameters=params,
            config=configs.true_walk_forward,
            optimization_config=configs.optimization,
            now_fn=now_fn,
        )
        true_wfo = TrueWalkForwardEvidenceRepository(conn).get(candidate.id)
    if (
        true_wfo is None
        or true_wfo.campaign_id != campaign.id
        or not configs.true_walk_forward.matches_persisted_json(true_wfo.config_json)
        or hashlib.sha256(true_wfo.result_json.encode()).hexdigest()
        != true_wfo.result_sha256
    ):
        raise FoldExecutionError(
            "profile-bound campaign lacks complete true walk-forward evidence"
        )
    result = TrueWalkForwardResult.from_json(true_wfo.result_json)
    _emit_robustness_page(
        deps,
        result,
        config=configs.true_walk_forward,
        campaign=campaign,
        candidate=candidate,
        artifacts=artifacts,
        stage="true-walk-forward",
    )
    if true_wfo.verdict == "FAIL":
        record_true_walk_forward_rejection(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=usage,
            config=configs.true_walk_forward,
            now_utc=now_fn(),
        )
        return True
    if true_wfo.verdict == "INCONCLUSIVE":
        raise TrueWalkForwardInconclusiveError(
            "profile-bound campaign true walk-forward evidence is "
            "INCONCLUSIVE and write-once; re-driving the same candidate "
            "cannot produce new evidence. Recovery: author and verify a new "
            "strategy design, then run freeze_and_mint to mint a new candidate; "
            "create a new campaign first if this campaign budget is exhausted."
        )
    if true_wfo.verdict != "PASS":
        raise FoldExecutionError(
            "profile-bound campaign true walk-forward verdict is unsupported"
        )
    if result.evidence_kind != "true_walk_forward" or not result.folds:
        raise FoldExecutionError(
            "profile-bound campaign true walk-forward summary is incomplete"
        )
    if true_walk_forward_verdict(result, configs.true_walk_forward) != "PASS":
        raise FoldExecutionError(
            "profile-bound campaign true walk-forward PASS disagrees with its evidence"
        )

    if configs.execution_fidelity is not None:
        require_authenticated_true_walk_forward_result(
            conn, campaign_id=campaign.id, candidate_id=candidate.id,
            attempt_repository=ProfessionalAttemptRepository(conn),
        )
    return False


def _step_optimized(
    conn: sqlite3.Connection,
    *,
    approved: ApprovedTarget,
    campaign: Campaign,
    candidate: Candidate,
    binding: StrategyBinding,
    params: dict[str, object],
    artifacts: CandidateArtifacts,
    configs: PipelineConfigs,
    usage: CampaignUsage,
    now_fn: Callable[[], str],
    deps: TesterDeps,
    oos_spend_confirmed: bool,
) -> int:
    """Drive `OPTIMIZED -> OUT_OF_SAMPLE_PASSED | CANDIDATE_REJECTED`.

    PRE-OOS WORK RUNS BEFORE THE HOLDOUT IS DISPATCHED. A rejection leaves
    the campaign's one write-once look UNTOUCHED. The holdout is
    per-CAMPAIGN (`oos_results.campaign_id` is `UNIQUE`), so a candidate
    rejected after spending it would take every sibling candidate's only
    chance with it.

    Under the closed `funnel-v1` policy, Model1 selection is already frozen
    at `BACKTESTED -> OPTIMIZED`. This step then runs Model1 sensitivity,
    classic walk-forward, and Monte Carlo robustness before sequentially
    revalidating the ordered two-point shortlist under attested Model4.
    The accepted Model4 run also supplies causal evidence. The first passing
    point fixes the parameters; if neither passes, revalidation records a
    rejection without dispatching OOS.

    The legacy profile-bound path without `execution_fidelity` retains its
    separate Model4 true-walk-forward and causal producers. Both paths run
    the immutable professional OOS-policy preflight before the holdout.

    Only a candidate clearing every applicable robustness and decisive gate
    reaches the dispatch below: the ONE locked-OOS backtest, then
    `record_oos_result()` -- the sole
    sanctioned writer of that write-once look (`rtb.campaign.service`).

    Pre-checks the campaign's OOS lock BEFORE dispatching/ingesting
    (Judgment Day Phase-9 consolidated audit, item 5): `record_oos_
    result()`'s own write-once guard only fires AFTER this function's
    `deps.run_backtest_fn()`/`ingest_report()` calls have already
    durably persisted a fresh backtest + deals for a SECOND candidate
    against a campaign whose one look is already locked by a DIFFERENT
    candidate -- a research-integrity leak (extra persisted evidence for
    a look that will never count), even though the candidate's own
    `state` is correctly left unchanged. Failing closed HERE, before any
    backtest/ingest happens, refuses with the SAME `OOSWriteOnceViolation
    Error` `record_oos_result()` itself would raise -- this is a
    defense-in-depth pre-check, not a replacement for that guard (a
    concurrent write between this check and the dispatch below is still
    caught by `record_oos_result()`'s own fresh re-read). The SAME-
    candidate resume path (a retry re-entering `_step_optimized()` for
    the candidate that already owns the lock, or one that legitimately
    has none yet) is untouched: only a DIFFERENT candidate's lock blocks
    dispatch.

    Ingestion atomically records a write-once
    `(candidate, "out-of-sample") -> backtest` association. If the later
    gate write fails, a retry loads that exact persisted backtest and
    recomputes the verdict from its stored metrics instead of spending
    the locked OOS run again. A different backtest can never replace the
    association, so an in-sample run cannot be mistaken for OOS evidence.
    """
    _refuse_if_campaign_closed(
        conn, campaign=campaign, dispatch="the campaign's locked out-of-sample backtest"
    )
    oos_repository = OOSResultRepository(conn)
    if not oos_spend_confirmed and oos_repository.locked(campaign.id):
        raise OperatorDecisionRequiredError(
            reason="OOS spend confirmation required; resume with --oos-spend-confirmed true",
            retry_hint="confirm-oos-spend",
        )
    existing_oos = oos_repository.get(campaign.id) if oos_spend_confirmed else None
    if existing_oos is not None and existing_oos.candidate_id != candidate.id:
        raise OOSWriteOnceViolationError(
            f"campaign {campaign.campaign_id!r} already has a recorded oos_results "
            f"row for a DIFFERENT candidate (row candidate id {existing_oos.candidate_id!r}, "
            f"this candidate {candidate.candidate_id!r} row id {candidate.id!r}): refusing to "
            "dispatch or ingest a second OOS backtest before the write-once lock would "
            "refuse it anyway -- the locked out-of-sample window may be evaluated at most "
            "once per campaign"
        )

    profile_bound = (
        conn.execute(
            "SELECT 1 FROM campaign_execution_profiles WHERE campaign_id=?", (campaign.id,)
        ).fetchone()
        is not None
    )
    promotion_preflight: _OOSPromotionPreflight | None = None
    promotion_search_cost: int | None = None
    if configs.oos_promotion_policy is not None:
        if not profile_bound or configs.execution_fidelity is None:
            raise DegradedInputError(
                "OOS promotion requires accepted decisive revalidation evidence"
            )
        promotion_search_cost = _strict_search_trial_count(
            conn, candidate=candidate, artifacts=artifacts
        )
    try:
        persisted_sensitivity_evidence = SensitivityResultRepository(conn).get(candidate.id)
        if persisted_sensitivity_evidence is None:
            report_contexts = []
            sensitivity, sensitivity_from, sensitivity_to = _measure_sensitivity(
                conn, approved=approved, campaign=campaign, candidate=candidate,
                binding=binding, params=params, artifacts=artifacts, configs=configs,
                now_fn=now_fn, deps=deps, report_contexts=report_contexts,
            )
            sensitivity_from = sensitivity_from.isoformat()
            sensitivity_to = sensitivity_to.isoformat()
            _emit_robustness_page(
                deps,
                sensitivity,
                config=configs.sensitivity,
                campaign=campaign,
                candidate=candidate,
                artifacts=artifacts,
                stage="sensitivity",
                profile_context=report_contexts[0] if report_contexts else None,
            )
        else:
            # Persisted evidence is the same durable measurement on resume,
            # not a new result, so it must not emit another sensitivity page.
            sensitivity, sensitivity_from, sensitivity_to, _, sensitivity_passed = (
                _load_persisted_sensitivity_result(
                    conn, campaign=campaign, candidate=candidate, configs=configs
                )
            )
        if SensitivityResultRepository(conn).get(candidate.id) is None:
            persisted_sensitivity = persist_sensitivity_aggregate(
                conn, campaign=campaign, candidate=candidate, result=sensitivity,
                config=configs.sensitivity, evaluation_from_utc=sensitivity_from,
                evaluation_to_utc=sensitivity_to,
                max_neighbor_profit_degradation=configs.sensitivity.max_neighbor_profit_degradation,
                now_utc=now_fn(), criterion=sensitivity_criterion_from_config(configs.sensitivity),
            )
            sensitivity_passed = persisted_sensitivity.passed
        if not sensitivity_passed:
            # Gate persistence and a FAIL transition are atomic. An OPTIMIZED
            # resume can only consume a verified persisted PASS; replaying the
            # gate would leave this candidate indefinitely retryable.
            if persisted_sensitivity_evidence is not None:
                raise InputBindingError(
                    "OPTIMIZED candidate has persisted failing sensitivity evidence; "
                    "the atomic gate transition is missing"
                )
            record_sensitivity_rejection(
                conn,
                campaign=campaign,
                candidate=candidate,
                usage=usage,
                result=sensitivity,
                config=configs.sensitivity,
                evaluation_from_utc=sensitivity_from,
                evaluation_to_utc=sensitivity_to,
                now_utc=now_fn(),
            )
            return 0

        if WalkForwardResultRepository(conn).get(candidate.id) is None:
            robust_campaign, robust_candidate, robust_usage, _ = _refresh_oos_usage(
                conn,
                campaign=campaign,
                candidate=candidate,
                now_fn=now_fn,
                dispatch="pre-OOS walk-forward robustness",
            )
            walk_forward_candidate = _measure_walk_forward(
                conn, approved=approved, campaign=robust_campaign, candidate=robust_candidate,
                params=params, artifacts=artifacts, configs=configs, usage=robust_usage,
                now_fn=now_fn, deps=deps,
            )
        else:
            _walk_forward, _, walk_forward_passed = _load_persisted_walk_forward_result(
                conn, approved=approved, campaign=campaign, candidate=candidate, params=params,
                artifacts=artifacts, configs=configs, deps=deps,
            )
            robust_campaign, robust_candidate, robust_usage = campaign, candidate, usage
            if not walk_forward_passed:
                raise InputBindingError(
                    "OPTIMIZED candidate has persisted failing walk-forward evidence; "
                    "the atomic gate transition is missing"
                )
            walk_forward_candidate = robust_candidate
        if walk_forward_candidate.state == CandidateState.CANDIDATE_REJECTED.value:
            return 0
        if MonteCarloResultRepository(conn).get(candidate.id) is None:
            robust_campaign, robust_candidate, robust_usage, _ = _refresh_oos_usage(
                conn,
                campaign=campaign,
                candidate=candidate,
                now_fn=now_fn,
                dispatch="pre-OOS Monte Carlo robustness",
            )
            monte_carlo_candidate = _measure_monte_carlo(
                conn, campaign=robust_campaign, candidate=robust_candidate, artifacts=artifacts,
                configs=configs, usage=robust_usage, now_fn=now_fn, deps=deps,
            )
            if monte_carlo_candidate.state == CandidateState.CANDIDATE_REJECTED.value:
                return 0
        else:
            _result, _visualization, _real_max_drawdown, _series, _config, stored_passed = (
                _load_persisted_monte_carlo_result(
                    conn, campaign=campaign, candidate=candidate, configs=configs
                )
            )
            # Gate persistence and a FAIL transition are atomic. An OPTIMIZED
            # resume can only consume a verified persisted PASS; replaying the
            # gate would resample evidence that is already frozen.
            if not stored_passed:
                raise InputBindingError(
                    "OPTIMIZED candidate has persisted failing Monte Carlo evidence; "
                    "the atomic gate transition is missing"
                )
        # This opt-in checkpoint follows all persisted M1 robustness evidence
        # and precedes every route that can dispatch Model4 work.
        if campaign.screening_opt_in:
            screening = ScreeningRepository(conn).get(candidate.id)
            if screening is None:
                raise OperatorDecisionRequiredError(
                    reason="operator screening decision required before Model4 revalidation",
                    retry_hint="screening-continue",
                )
            if screening.decision == "reject":
                transition(
                    conn, campaign=campaign, candidate=candidate,
                    target_state=CandidateState.CANDIDATE_REJECTED,
                    usage=usage, now_utc=now_fn(), reason="operator:screening-rejected",
                )
                return 0
            if not profile_bound:
                raise InputBindingError(
                    "screening continuation requires a profile-bound Model4 execution; "
                    "refusing unprofiled OOS dispatch"
                )

        if profile_bound and configs.execution_fidelity is None:
            if _run_true_walk_forward_gate(
                conn, approved=approved, campaign=campaign, candidate=candidate, params=params,
                artifacts=artifacts, configs=configs, usage=usage, now_fn=now_fn, deps=deps,
            ):
                return 0
        _log_oos_sample_advisory(conn, campaign=campaign, candidate=candidate)
        if profile_bound:
            # ONE capture channel per drive, created before EITHER Model4 role is
            # dispatched so the funnel revalidation and the legacy/final OOS
            # producer publish into the same call-scoped, non-durable channel. It
            # carries the exact bytes a boundary produced THROUGH the call that
            # produced them, and nothing survives it.
            from rtb.storage.backtest_snapshot_service import FreshProfessionalReportCapture

            capture = FreshProfessionalReportCapture()
            if configs.execution_fidelity is not None:
                if deps.revalidation_producer_fn is None:
                    raise CausalityPreconditionError(
                        "funnel campaign has no decisive revalidation producer"
                    )
                revalidation = _produce_revalidation_or_reject_inconclusive(
                    conn,
                    campaign=campaign,
                    candidate=candidate,
                    usage=usage,
                    now_fn=now_fn,
                    produce=lambda: deps.revalidation_producer_fn(
                        conn=conn,
                        approved=approved,
                        campaign=campaign,
                        candidate=candidate,
                        artifacts=artifacts,
                        parameters=params,
                        optimization_config=configs.optimization,
                        execution_fidelity=configs.execution_fidelity,
                        now_fn=now_fn,
                        capture_fresh_report_fn=capture.capture,
                    ),
                )
                if revalidation is None:
                    return 0
                if not isinstance(revalidation, RevalidationOutcome):
                    raise CausalityPreconditionError(
                        "funnel revalidation producer returned unsupported evidence"
                    )
                if revalidation.verdict == "FAIL":
                    record_revalidation_rejection(
                        conn, campaign=campaign, candidate=candidate,
                        usage=usage, now_utc=now_fn(),
                    )
                    return 0
                assert revalidation.selected_parameters_json is not None
                params = json.loads(revalidation.selected_parameters_json)
                selected_evidence = _selected_revalidation_backtest_id(
                    conn, candidate=candidate, binding=binding,
                    selected_parameters_json=revalidation.selected_parameters_json,
                    now_fn=now_fn,
                    require_report=configs.oos_promotion_policy is not None,
                    campaign=campaign,
                    artifacts=artifacts,
                    capture=capture,
                    on_committed=(
                        functools.partial(
                            _emit_committed_selected_is_report,
                            deps=deps,
                            conn=conn,
                            campaign=campaign,
                            candidate=candidate,
                            artifacts=artifacts,
                        )
                        if deps.report_sink is not None else None
                    ),
                )
                if configs.true_walk_forward is not None and configs.true_walk_forward.funnel_stage:
                    if _run_true_walk_forward_gate(
                        conn, approved=approved, campaign=campaign, candidate=candidate,
                        params=params, artifacts=artifacts, configs=configs, usage=usage,
                        now_fn=now_fn, deps=deps,
                    ):
                        return 0
                if configs.oos_promotion_policy is not None:
                    assert promotion_search_cost is not None
                    assert selected_evidence is not None
                    selected_backtest_id, selected_attempt_id = selected_evidence
                    promotion_preflight = _preflight_oos_promotion(
                        conn,
                        revalidation_backtest_id=selected_backtest_id,
                        search_cost=promotion_search_cost,
                    )
                    if promotion_preflight.in_sample_expectancy <= 0:
                        record_selected_revalidation_expectancy_rejection(
                            conn,
                            campaign=campaign,
                            candidate=candidate,
                            usage=usage,
                            selected_parameters_json=revalidation.selected_parameters_json,
                            attempt_id=selected_attempt_id,
                            backtest_id=selected_backtest_id,
                            now_utc=now_fn(),
                        )
                        return 0
        # The bounded job may persist decisive pre-OOS evidence, but must stop
        # before causal ownership or any final-OOS access.
        if not oos_spend_confirmed:
            raise OperatorDecisionRequiredError(
                reason="OOS spend confirmation required; resume with --oos-spend-confirmed true",
                retry_hint="confirm-oos-spend",
            )
        if profile_bound and configs.execution_fidelity is None:
            if deps.causal_producer_fn is None:
                raise CausalityPreconditionError(
                    "profile-bound campaign has no authenticated causal producer"
                )
            deps.causal_producer_fn(
                conn=conn, approved=approved, campaign=campaign,
                candidate=candidate, artifacts=artifacts,
                parameters=params, now_fn=now_fn,
            )
        require_oos_causality_precondition(
            conn,
            campaign_id=campaign.id,
            candidate_id=candidate.id,
            candidate_key=candidate.candidate_id,
            expected_code_sha256=artifacts.code_sha256,
        )
        oos_campaign, oos_candidate, oos_usage, checked_at = _refresh_oos_usage(
            conn,
            campaign=campaign,
            candidate=candidate,
            now_fn=now_fn,
            dispatch="the campaign's locked out-of-sample backtest",
        )
    except CampaignError:
        # Guard/invariant refusals retain their original type and message; only
        # the outer retry classifier decides retryable and inconclusive errors.
        raise

    if not profile_bound:
        _reserve_legacy_oos_dispatch(
            conn,
            campaign=oos_campaign,
            candidate=oos_candidate,
            recorded_at_utc=checked_at,
        )

    persisted_backtest_id = CandidateBacktestRepository(conn).get(oos_candidate.id, "out-of-sample")
    if profile_bound and persisted_backtest_id is not None:
        _require_profiled_final_oos_binding(
            conn, campaign=oos_campaign, candidate=oos_candidate, binding=binding
        )
    if persisted_backtest_id is None:
        if profile_bound:
            if deps.final_oos_fn is None:
                raise InputBindingError("profile-bound campaign has no owned final OOS producer")
            report = deps.final_oos_fn(
                conn=conn,
                approved=approved,
                campaign=oos_campaign,
                candidate=oos_candidate,
                artifacts=artifacts,
                parameters=params,
                now_fn=now_fn,
                capture_fresh_report_fn=capture.capture,
            )
            active_final_oos = FinalOosRepository(conn).active_attempt(
                campaign_id=oos_campaign.id, candidate_id=oos_candidate.id
            )
            ProfessionalAttemptRepository(conn).require_passing_attempt(
                attempt_id=active_final_oos.attempt_id,
                candidate_id=oos_candidate.id,
                stage=FinalOosRepository.STAGE,
            )
        else:
            cwd = artifacts.jobs_cwd / "oos" if artifacts.jobs_cwd is not None else None
            report_path = deps.run_backtest_fn(
                approved,
                artifacts.ex5_path,
                symbol=artifacts.symbol,
                period=artifacts.period,
                from_date=_parse_date(oos_campaign.oos_start_utc),
                to_date=_parse_date(oos_campaign.oos_end_utc),
                inputs=params,
                cwd=cwd,
                **artifacts.backtest_kwargs,
            )
            report = deps.parse_report_fn(report_path)
            # The legacy path has no authenticated attempt to point at, so it keeps
            # its DECLARED campaign window and stays truthfully unauthenticated.
            _emit_backtest_report(
                deps,
                report,
                conn=conn,
                campaign=oos_campaign,
                candidate=oos_candidate,
                artifacts=artifacts,
                stage="out-of-sample",
                window_from=_parse_date(oos_campaign.oos_start_utc),
                window_to=_parse_date(oos_campaign.oos_end_utc),
            )
        if profile_bound:
            # The profile-bound page describes the run only ONCE its owning commit is
            # durable. An outer transaction JOINS that commit, so the observer is
            # suppressed rather than handed authority it does not own.
            return _persist_profiled_final_oos_projection(
                conn,
                report=report,
                binding=binding,
                campaign=oos_campaign,
                candidate=oos_candidate,
                usage=oos_usage,
                oos_criterion=configs.oos_criterion,
                promotion_policy=effective_oos_promotion_policy(
                    conn, oos_campaign.id, configs.oos_promotion_policy
                ),
                promotion_preflight=promotion_preflight,
                now_fn=now_fn,
                artifacts=artifacts,
                capture=capture,
                on_committed=(
                    functools.partial(
                        _emit_committed_final_oos_report,
                        deps=deps,
                        conn=conn,
                        campaign=oos_campaign,
                        candidate=oos_candidate,
                        artifacts=artifacts,
                    )
                    if deps.report_sink is not None else None
                ),
            )
        recorded_at_utc = now_fn()
        ingest = ingest_report(
            conn,
            report,
            binding,
            ingested_at_utc=recorded_at_utc,
            candidate_stage=CandidateStageBinding(
                candidate_id=candidate.id,
                stage="out-of-sample",
                recorded_at_utc=recorded_at_utc,
            ),
        )
        persisted_backtest_id = ingest.backtest_id
        metrics = report.metrics
    else:
        if profile_bound:
            return persisted_backtest_id
        stored = BacktestRepository(conn).get(persisted_backtest_id)
        metrics = BacktestMetrics(
            total_net_profit=stored.total_net_profit,
            gross_profit=stored.gross_profit,
            gross_loss=stored.gross_loss,
            profit_factor=stored.profit_factor,
            expected_payoff=stored.expected_payoff,
            total_trades=stored.total_trades,
            max_drawdown=stored.max_drawdown,
            max_drawdown_percent=stored.max_drawdown_percent,
    )
    raw_metrics_json = _metrics_json(metrics)
    promotion_policy = effective_oos_promotion_policy(
        conn, oos_campaign.id, configs.oos_promotion_policy
    )
    positive_inconclusive = False
    if promotion_policy is None:
        passed = bool(configs.oos_criterion(metrics))
        metrics_json = raw_metrics_json
    else:
        if promotion_preflight is None:
            raise DegradedInputError("OOS promotion preflight was not completed")
        promotion = _professional_oos_result(
            conn,
            backtest_id=persisted_backtest_id,
            metrics=metrics,
            policy=promotion_policy,
            preflight=promotion_preflight,
        )
        passed = promotion.verdict is EvidenceVerdict.PASS
        positive_inconclusive = promotion.verdict is EvidenceVerdict.POSITIVE_INCONCLUSIVE
        metrics_json = oos_decision_metrics_json(
            raw_metrics_json,
            result=promotion,
            policy=promotion_policy,
            search_cost=promotion_preflight.search_cost,
        )
    record_oos_result(
        conn,
        campaign=oos_campaign,
        candidate=oos_candidate,
        usage=oos_usage,
        passed=passed,
        backtest_id=persisted_backtest_id,
        metrics_json=metrics_json,
        now_utc=now_fn(),
        positive_inconclusive=positive_inconclusive,
    )
    return persisted_backtest_id


def _measure_walk_forward(
    conn: sqlite3.Connection,
    *,
    approved: ApprovedTarget,
    campaign: Campaign,
    candidate: Candidate,
    params: dict[str, object],
    artifacts: CandidateArtifacts,
    configs: PipelineConfigs,
    usage: CampaignUsage,
    now_fn: Callable[[], str],
    deps: TesterDeps,
) -> Candidate:
    _refuse_if_campaign_closed(
        conn, campaign=campaign, dispatch="a walk-forward run of real backtests"
    )
    windows = generate_fold_windows(
        campaign.train_start_utc, campaign.oos_start_utc, configs.walk_forward
    )
    provenance_json, provenance_sha256 = _walk_forward_provenance(
        approved=approved, campaign=campaign, candidate=candidate, params=params,
        artifacts=artifacts, configs=configs, windows=windows,
        m1_profile_account=_walk_forward_account(deps, artifacts, configs),
    )
    cwd = artifacts.jobs_cwd / "wf" if artifacts.jobs_cwd is not None else None
    result = run_walk_forward(
        approved,
        artifacts.ex5_path,
        windows,
        configs.walk_forward,
        symbol=artifacts.symbol,
        period=artifacts.period,
        inputs=params,
        run_backtest_fn=deps.run_backtest_fn,
        parse_report_fn=deps.parse_report_fn,
        before_dispatch=lambda window: _reserve_execution(
            deps, kind="MODEL1", candidate=candidate, stage="walk-forward",
            subject=f"config={configs.walk_forward!r};fold={window.index};from={window.from_date};to={window.to_date}",
        ),
        cwd=cwd,
        **_model_kwargs(artifacts, configs, robustness=True),
    )
    _emit_robustness_page(
        deps,
        result,
        config=configs.walk_forward,
        campaign=campaign,
        candidate=candidate,
        artifacts=artifacts,
        stage="walk-forward",
    )
    return evaluate_walk_forward_gate(
        conn,
        campaign=campaign,
        candidate=candidate,
        result=result,
        config=configs.walk_forward,
        usage=usage,
        now_utc=now_fn(),
        provenance_json=provenance_json,
        provenance_sha256=provenance_sha256,
        criterion=walk_forward_criterion_from_config(configs.walk_forward),
    )


def _replay_robustness_transition(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    target: CandidateState,
    usage: CampaignUsage,
    now_utc: str,
    reason: str,
) -> None:
    enforce_campaign_limits(conn, campaign=campaign, usage=usage, now_utc=now_utc)
    with transaction(conn):
        campaign_state = conn.execute(
            "SELECT state FROM campaigns WHERE id=?", (campaign.id,)
        ).fetchone()
        if campaign_state is None or campaign_state[0] != CampaignState.ACTIVE.value:
            raise CampaignClosedError("campaign is not ACTIVE: robustness replay refused")
        updated = conn.execute(
            "UPDATE candidates SET state=? WHERE id=? AND campaign_id=? AND state=?",
            (target.value, candidate.id, campaign.id, candidate.state),
        )
        if updated.rowcount != 1:
            raise InputBindingError("candidate changed before robustness evidence replay")
        TransitionLogRepository(conn).append(
            campaign_id=campaign.id,
            candidate_id=candidate.id,
            from_state=candidate.state,
            to_state=target.value,
            reason=reason,
            occurred_at_utc=now_utc,
        )


def _step_out_of_sample_passed(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    usage: CampaignUsage,
    now_fn: Callable[[], str],
) -> None:
    evidence = WalkForwardResultRepository(conn).get(candidate.id)
    if evidence is None or not evidence.passed:
        raise InputBindingError(
            f"candidate {candidate.candidate_id!r} reached OUT_OF_SAMPLE_PASSED without "
            "compatible passed pre-OOS walk-forward evidence"
        )
    _replay_robustness_transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target=CandidateState.WALK_FORWARD_PASSED,
        usage=usage,
        now_utc=now_fn(),
        reason="walkforward:replayed-pre-oos-evidence",
    )


def _step_walk_forward_passed(
    conn: sqlite3.Connection,
    *,
    approved: ApprovedTarget,
    campaign: Campaign,
    candidate: Candidate,
    binding: StrategyBinding,
    params: dict[str, object],
    artifacts: CandidateArtifacts,
    configs: PipelineConfigs,
    usage: CampaignUsage,
    now_fn: Callable[[], str],
    deps: TesterDeps,
) -> None:
    """Reuse the canonical pre-OOS sensitivity aggregate and transition once."""
    result, evaluation_from_utc, evaluation_to_utc, evidence_recorded_at_utc, _ = (
        _load_persisted_sensitivity_result(
            conn, campaign=campaign, candidate=candidate, configs=configs
        )
    )
    # The pre-OOS sensitivity measurement was emitted exactly once before
    # its gate. This later replay consumes that persisted evidence and must
    # not emit a second sensitivity page.
    evaluate_sensitivity_gate(
        conn,
        campaign=campaign,
        candidate=candidate,
        result=result,
        config=configs.sensitivity,
        evaluation_from_utc=evaluation_from_utc,
        evaluation_to_utc=evaluation_to_utc,
        max_neighbor_profit_degradation=configs.sensitivity.max_neighbor_profit_degradation,
        usage=usage,
        now_utc=now_fn(),
        evidence_recorded_at_utc=evidence_recorded_at_utc,
        criterion=sensitivity_criterion_from_config(configs.sensitivity),
    )


def _capture_conversion_evidence_if_missing(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    backtest_id: int,
    config: MonteCarloConfig,
    deps: TesterDeps,
    now_fn: Callable[[], str],
) -> None:
    """Capture exact-close FX evidence for this baseline when it is missing (FX4b).

    Only for a declared cost stress on an unequal-currency bound profile whose
    evaluated input has no binding row yet, and only when the composition root
    wired `deps.cost_conversion_capture_fn`. No stress, same currency, an
    unreadable or unbound profile (which `cost_inputs_for_evaluation` refuses
    with its own message) or an existing binding (valid or not: it is verified,
    never replaced) captures nothing. One attempt per measurement: a failure is
    the producer's resumable `CostCoverageError` or an invariant error, and a
    later authorized drive tries again.
    """
    capture = getattr(deps, "cost_conversion_capture_fn", None)
    if config.cost_stress is None or capture is None:
        return
    profiles = ExecutionProfileRepository(conn)
    profile_id = profiles.project_for_campaign(campaign.id).profile_id
    if profile_id is None:
        return
    try:
        profile = profiles.runtime_projection(profile_id).runtime_profile
    except (KeyError, TypeError, ValueError):
        return
    profit = getattr(profile, "currency_profit", None)
    if profit is None or profit == getattr(profile, "currency", None):
        return
    bound = conn.execute(
        "SELECT 1 FROM cost_conversion_evidence_bindings "
        "WHERE candidate_id = ? AND backtest_id = ?",
        (candidate.id, backtest_id),
    ).fetchone()
    if bound is not None:
        return
    capture(conn, campaign=campaign, candidate=candidate, backtest_id=backtest_id, now_fn=now_fn)


def _measure_monte_carlo(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    artifacts: CandidateArtifacts,
    configs: PipelineConfigs,
    usage: CampaignUsage,
    now_fn: Callable[[], str],
    deps: TesterDeps,
) -> Candidate:
    """Drive `SENSITIVITY_PASSED -> MONTE_CARLO_PASSED`.

    `artifacts` and `deps` are used ONLY to emit the operator report --
    this step dispatches no backtest and resamples the frozen sensitivity
    baseline without reading final-OOS results.
    """
    baseline_id = CandidateBacktestRepository(conn).get(candidate.id, sensitivity_stage(0))
    if baseline_id is None:
        raise InputBindingError(
            f"candidate {candidate.candidate_id!r} has no frozen sensitivity baseline"
        )
    deals = DealRepository(conn).list_for_backtest(baseline_id)
    mc_config = configs.monte_carlo
    if mc_config.seed is None:
        mc_config = dataclasses.replace(
            mc_config, seed=derive_seed(campaign.campaign_id, candidate.candidate_id)
        )
    # A declared cost stress binds the campaign's immutable profile facts once,
    # here; a missing or unsupported fact refuses before any simulation.
    # An unequal profit/account currency also needs the exact-close conversion
    # evidence bound to this baseline; a missing proof is a coverage refusal
    # (INCONCLUSIVE), never a strategy verdict. FX4b first captures that proof
    # automatically, once, when it is missing and a capture producer is wired.
    _capture_conversion_evidence_if_missing(
        conn, campaign=campaign, candidate=candidate, backtest_id=baseline_id,
        config=mc_config, deps=deps, now_fn=now_fn,
    )
    cost_facts, cost_conversion = cost_inputs_for_evaluation(
        conn, campaign.id, mc_config, candidate_row_id=candidate.id, backtest_id=baseline_id
    )
    series = extract_pnl_series(
        deals,
        mc_config,
        opening_balance=opening_balance_for(conn, baseline_id),
        cost_facts=cost_facts,
        cost_conversion=cost_conversion,
    )
    result, visualization = run_monte_carlo_with_visualization(series, mc_config)
    baseline = BacktestRepository(conn).get(baseline_id)
    real_max_drawdown = baseline.max_drawdown
    # BEFORE the gate, like every other stage's emission, so a gate that
    # raises still leaves the operator the measurement behind it.
    _emit_robustness_page(
        deps,
        result,
        config=mc_config,
        campaign=campaign,
        candidate=candidate,
        artifacts=artifacts,
        stage="monte-carlo",
        real_max_drawdown=real_max_drawdown,
        real_net_profit=baseline.total_net_profit,
    )
    return evaluate_monte_carlo_gate(
        conn,
        campaign=campaign,
        candidate=candidate,
        result=result,
        visualization=visualization,
        real_max_drawdown=real_max_drawdown,
        series=series,
        config=mc_config,
        usage=usage,
        now_utc=now_fn(),
        backtest_id=baseline_id,
    )


def _require_pre_oos_monte_carlo(conn: sqlite3.Connection, candidate: Candidate) -> None:
    evidence = MonteCarloResultRepository(conn).get(candidate.id)
    baseline_id = CandidateBacktestRepository(conn).get(candidate.id, sensitivity_stage(0))
    if (
        evidence is None
        or not evidence.passed
        or baseline_id is None
        or evidence.backtest_id != baseline_id
        or CandidateBacktestRepository(conn).get(candidate.id, "out-of-sample") == baseline_id
    ):
        raise InputBindingError(
            f"candidate {candidate.candidate_id!r} reached SENSITIVITY_PASSED without "
            "compatible passed pre-OOS Monte Carlo evidence"
        )


def _step_sensitivity_passed(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    usage: CampaignUsage,
    now_fn: Callable[[], str],
) -> None:
    _require_pre_oos_monte_carlo(conn, candidate)
    _replay_robustness_transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target=CandidateState.MONTE_CARLO_PASSED,
        usage=usage,
        now_utc=now_fn(),
        reason="montecarlo:replayed-pre-oos-evidence",
    )


def _emit_candidate_tracking(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    strategy: Strategy,
    code_sha256: str,
    tracking: TrackingConfig,
) -> None:
    """Gather the just-approved candidate's FULL persisted evidence chain
    and hand it to `tracking.log_candidate_run_fn` (feat:
    orchestrator-tracking-wiring). Reads every record back exactly as the
    reference driver in `backend/tests/test_tracking_demo.py` does -- and,
    per the R2-A3 recipe, resolves the run identity from
    `oos_results.backtest_id -> backtests.run_hash` (NEVER by hashing an
    uningested report).

    `rtb.tracking` is a PURE OBSERVER: this reads already-persisted rows
    and calls the logger; it writes nothing to any engine/gate/schema
    table. Any record that MUST exist for an `APPROVED_FOR_DEMO`
    candidate but is missing raises `_TrackingAnomaly`, which the caller's
    fail-open guard (decision D1) turns into a swallowed WARNING -- this
    function never itself decides the pipeline outcome."""
    oos = OOSResultRepository(conn).get(campaign.id)
    if oos is None or oos.candidate_id != candidate.id or oos.backtest_id is None:
        raise _TrackingAnomaly(
            f"candidate {candidate.candidate_id!r} reached APPROVED_FOR_DEMO but "
            "has no same-candidate oos_results row with a non-null backtest_id to "
            "resolve rtb.run_hash from"
        )
    # `BacktestRepository.get()` RAISES KeyError for an unknown id -- it never
    # returns None -- so a dangling `oos_results.backtest_id` must be caught, not
    # None-checked, to become the designed `_TrackingAnomaly` (warn + skip) rather
    # than falling through to the generic "tracking failed" traceback branch.
    try:
        backtest = BacktestRepository(conn).get(oos.backtest_id)
    except KeyError as exc:
        raise _TrackingAnomaly(
            f"candidate {candidate.candidate_id!r}'s oos_results.backtest_id "
            f"{oos.backtest_id!r} resolves to no backtests row"
        ) from exc
    walk_forward = WalkForwardResultRepository(conn).get(candidate.id)
    sensitivity = SensitivityResultRepository(conn).get(candidate.id)
    monte_carlo = MonteCarloResultRepository(conn).get(candidate.id)
    if walk_forward is None or sensitivity is None or monte_carlo is None:
        raise _TrackingAnomaly(
            f"candidate {candidate.candidate_id!r} reached APPROVED_FOR_DEMO but is "
            "missing a walk-forward/sensitivity/monte-carlo evidence row"
        )
    tracking.log_candidate_run_fn(
        strategy=strategy,
        campaign=campaign,
        candidate=candidate,
        oos=oos,
        walk_forward=walk_forward,
        sensitivity=sensitivity,
        monte_carlo=monte_carlo,
        backtest_run_hash=backtest.run_hash,
        code_sha256=code_sha256,
        tracking_root=tracking.tracking_root,
    )


def _persist_professional_approval_evidence(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    strategy: Strategy,
    artifacts: CandidateArtifacts,
    recorded_at_utc: str,
) -> None:
    """Freeze one canonical professional lineage after every gate has passed."""
    profiles = ExecutionProfileRepository(conn)
    profile = profiles.project_for_campaign(campaign.id)
    if profile.profile_id is None:
        return
    _require_profiled_final_oos_binding(
        conn,
        campaign=campaign,
        candidate=candidate,
        binding=StrategyBinding(
            strategy.strategy_id,
            strategy.version,
            strategy.magic_number,
            artifacts.symbol,
            artifacts.period,
        ),
    )
    if profile.decisive_status != "PROFILE_ELIGIBLE" or profile.profile_sha256 is None:
        raise ValueError("professional approval profile is not decisive")
    runtime = profiles.runtime_projection(profile.profile_id)
    authority = CandidateCausalAuthorityRepository(conn).require(candidate.id)
    if authority.code_sha256 != artifacts.code_sha256:
        raise ValueError("professional approval code lineage differs")
    causal = CausalityEvidenceRepository(conn).get(candidate.id)
    true_wfo = TrueWalkForwardEvidenceRepository(conn).get(candidate.id)
    fidelity_row = conn.execute(
        "SELECT policy_json,policy_sha256 FROM campaign_execution_fidelity_policies "
        "WHERE campaign_id=?",
        (campaign.id,),
    ).fetchone()
    funnel = fidelity_row is not None
    wfo_pin = CampaignTrueWalkForwardConfigRepository(conn).get(campaign.id)
    funnel_wfo = bool(funnel and wfo_pin and json.loads(wfo_pin.config_json).get("funnel_stage"))
    robustness = CampaignRobustnessConfigRepository(conn).get(campaign.id)
    oos = OOSResultRepository(conn).get(campaign.id)
    walk_forward = WalkForwardResultRepository(conn).get(candidate.id)
    sensitivity = SensitivityResultRepository(conn).get(candidate.id)
    monte_carlo = MonteCarloResultRepository(conn).get(candidate.id)
    if (
        causal is None
        or causal.verdict != "PASS"
        or hashlib.sha256(causal.evidence_json.encode()).hexdigest() != causal.evidence_sha256
        or (
            not funnel
            and (
                true_wfo is None
                or true_wfo.verdict != "PASS"
                or hashlib.sha256(true_wfo.result_json.encode()).hexdigest()
                != true_wfo.result_sha256
            )
        )
        or robustness is None
        or oos is None
        or oos.candidate_id != candidate.id
        or not oos.passed
        or walk_forward is None
        or not walk_forward.passed
        or sensitivity is None
        or not sensitivity.passed
        or monte_carlo is None
        or not monte_carlo.passed
    ):
        raise ValueError("professional approval evidence is incomplete")

    if not funnel or funnel_wfo:
        require_authenticated_true_walk_forward_result(
            conn,
            campaign_id=campaign.id,
            candidate_id=candidate.id,
            attempt_repository=ProfessionalAttemptRepository(conn),
        )

    attempts = ProfessionalAttemptRepository(conn)
    if not attempts.has_authority():
        raise ValueError("professional approval authority is unavailable")
    if funnel:
        from rtb.storage.funnel import FunnelCalibrationRepository

        selection = require_funnel_approval_authority(conn, campaign=campaign, candidate=candidate)
        staged_search = {
            "integrity": "PASS", "kind": "MODEL1_SELECTION",
            "promotion_sha256": selection.promotion_sha256,
            "selection_root_sha256": selection.selection_root_sha256,
            "result_sha256": hashlib.sha256(selection.canonical_json().encode()).hexdigest(),
        }
        attempt_rows = conn.execute(
            "SELECT p.attempt_id,p.stage,p.ordinal FROM funnel_calibration_results AS f "
            "JOIN decisive_revalidation_attempts AS d ON d.candidate_id=f.candidate_id "
            "AND d.shortlist_position<=f.selected_shortlist_position "
            "JOIN professional_stage_attempts AS p ON p.attempt_id=d.professional_attempt_id "
            "WHERE f.candidate_id=? ORDER BY d.shortlist_position", (candidate.id,),
        ).fetchall()
        calibrated = FunnelCalibrationRepository(conn).outcome(candidate.id)
        if calibrated is None or len(attempt_rows) != calibrated.selected_shortlist_position:
            raise ValueError("professional funnel selected attempt is absent or ambiguous")
        if funnel_wfo:
            if true_wfo is None or wfo_pin is None or true_wfo.config_json != wfo_pin.config_json:
                raise ValueError("professional funnel true walk-forward pin differs")
            attempt_rows.extend(conn.execute(
                "SELECT attempt_id,stage,ordinal FROM professional_stage_attempts "
                "WHERE candidate_id=? AND stage LIKE 'wfo-%' ORDER BY stage,ordinal,attempt_id",
                (candidate.id,),
            ).fetchall())
    else:
        staged_search = StagedOptimizationRepository(conn).lineage_snapshot(candidate.id)
        if staged_search is None or staged_search["integrity"] != "PASS":
            raise ValueError("professional staged-search lineage is incomplete")
        attempt_rows = conn.execute(
            "SELECT attempt_id,stage,ordinal FROM professional_stage_attempts "
            "WHERE candidate_id=? AND "
            "(stage='causality' OR stage='optimization' OR stage LIKE 'wfo-%') "
            "ORDER BY stage,ordinal,attempt_id", (candidate.id,),
        ).fetchall()
    final_attempt = FinalOosRepository(conn).active_attempt(
        campaign_id=campaign.id, candidate_id=candidate.id
    )
    attempt_rows.append((final_attempt.attempt_id, final_attempt.stage, final_attempt.ordinal))
    if not attempt_rows:
        raise ValueError("professional approval attempts are absent")
    authenticated_attempts = []
    for attempt_id, stage, ordinal in attempt_rows:
        attempt = attempts.require_passing_attempt(
            attempt_id=attempt_id,
            candidate_id=candidate.id,
            stage=stage,
        )
        if attempt.receipt_sha256 is None or attempt.outcome_json is None:
            raise ValueError("professional approval attempt evidence is incomplete")
        authenticated_attempts.append(
            {
                "attempt_id": attempt.attempt_id,
                "identity_sha256": hashlib.sha256(attempt.identity_json.encode()).hexdigest(),
                "ordinal": ordinal,
                "outcome_sha256": hashlib.sha256(attempt.outcome_json.encode()).hexdigest(),
                "receipt_sha256": attempt.receipt_sha256,
                "stage": stage,
            }
        )

    policy_document = {
            "campaign_spec_sha256": hashlib.sha256(campaign.spec_json.encode()).hexdigest(),
            "monte_carlo": json.loads(robustness.monte_carlo_json),
            "optimization": json.loads(robustness.optimization_json),
            "sensitivity": json.loads(robustness.sensitivity_json),
            "walk_forward": json.loads(robustness.walk_forward_json),
        }
    if funnel:
        assert fidelity_row is not None
        policy_document["execution_fidelity"] = json.loads(fidelity_row[0])
    if not funnel or funnel_wfo:
        assert true_wfo is not None
        policy_document["true_walk_forward"] = json.loads(true_wfo.config_json)
    policy_json = json.dumps(
        policy_document,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    lineage_json = json.dumps(
        {
            "attempts": authenticated_attempts,
            "campaign_id": campaign.id,
            "campaign_key": campaign.campaign_id,
            "candidate_id": candidate.id,
            "candidate_key": candidate.candidate_id,
            "causal_authority_sha256": authority.authority_sha256,
            "causal_evidence_sha256": causal.evidence_sha256,
            "code_sha256": artifacts.code_sha256,
            "domain": "rtb.professional-approval-lineage",
            "legacy_gate_row_ids": {
                "monte_carlo": monte_carlo.id,
                "oos": oos.id,
                "sensitivity": sensitivity.id,
                "walk_forward": walk_forward.id,
            },
            "profile_sha256": profile.profile_sha256,
            "runtime_profile_sha256": runtime.runtime_profile_sha256,
            "schema_version": 3 if funnel else 2,
            "staged_search": staged_search,
            **(
                {"funnel_calibration": "PASS"}
                if funnel else {}
            ),
            **(
                {"true_walk_forward_result_sha256": true_wfo.result_sha256}
                if not funnel or funnel_wfo else {}
            ),
            **(
                {"true_walk_forward_pin_sha256": hashlib.sha256(
                    wfo_pin.config_json.encode()).hexdigest()}
                if funnel_wfo else {}
            ),
        },
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    repository = ProfessionalApprovalEvidenceRepository(conn)
    existing = repository.get(candidate.id)
    if existing is not None:
        if existing.policy_json != policy_json or existing.lineage_json != lineage_json:
            raise ValueError("professional approval lineage is write-once")
        return
    repository.append(
        candidate_id=candidate.id,
        policy_json=policy_json,
        lineage_json=lineage_json,
        tester_profile_status="PASS",
        statistical_status="PASS",
        causality_status="PASS",
        walk_forward_status="PASS",
        recorded_at_utc=recorded_at_utc,
    )


def _step_monte_carlo_passed(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    strategy: Strategy,
    artifacts: CandidateArtifacts,
    usage: CampaignUsage,
    now_fn: Callable[[], str],
    tracking: TrackingConfig | None,
    deps: TesterDeps,
) -> None:
    """Drive `MONTE_CARLO_PASSED -> APPROVED_FOR_DEMO`.

    `deps` is used ONLY to emit the approval summary -- this step
    dispatches no backtest, it freezes the package and reports it."""
    _require_pre_oos_monte_carlo(conn, candidate)
    moment = now_fn()
    _persist_professional_approval_evidence(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        artifacts=artifacts,
        recorded_at_utc=moment,
    )
    freeze_approved_package(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        code_sha256=artifacts.code_sha256,
        usage=usage,
        now_utc=moment,
    )

    # THE OPERATOR'S EXPEDIENTE, written the moment the candidate becomes
    # APPROVED_FOR_DEMO. This is the one state a human acts on, and the
    # evidence behind it was spread across seven pages and four tables --
    # an operator deciding on a demo account had to open each in turn.
    _emit_approval_summary(deps, conn, candidate=candidate, artifacts=artifacts)

    # feat: orchestrator-tracking-wiring -- the candidate is now
    # APPROVED_FOR_DEMO and every evidence row exists. Tracking is OFF by
    # default (decision D2): with no `TrackingConfig` injected the driver
    # does exactly what it did before -- no MLflow, no record gathering,
    # no new runtime work on this path. When tracking IS configured, log
    # AFTER the freeze succeeded (the approval is the source of truth; the
    # MLflow run is a shadow) and fail OPEN (decision D1): ANY exception
    # the tracking call raises -- a missing record anomaly, MLflow down,
    # disk full, a bug in tracking -- is caught, WARNED, and swallowed, so
    # the pipeline still returns its normal APPROVED_FOR_DEMO outcome.
    # `rtb.tracking` can never gain authority over a System-A decision.
    if tracking is None:
        return
    try:
        _emit_candidate_tracking(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            code_sha256=artifacts.code_sha256,
            tracking=tracking,
        )
    except _TrackingAnomaly as anomaly:
        _LOG.warning(
            "tracking skipped for approved candidate %r: %s",
            candidate.candidate_id,
            anomaly,
        )
    except Exception:
        _LOG.warning(
            "tracking failed for approved candidate %r -- research outcome is "
            "unaffected (rtb.tracking is a pure observer)",
            candidate.candidate_id,
            exc_info=True,
        )


# --- Target-owned strategy magic (feature `reusable-strategy-library`, T4b/2) ---
#
# THE INPUT EVERY NATIVE DISPATCH OF ONE CANDIDATE CARRIES, AND WHERE IT COMES
# FROM. A candidate minted from a library reuse was provisioned a TARGET-OWNED
# native strategy identity at materialization time (see
# `rtb.strategy_library.materialization.StrategyReuseMagicAuthority`), and its
# dispatches must run under that identity's `magic_number` -- never under the
# retained source's own compiled default, which belongs to the design the
# version was published FROM.
#
# THE MAGIC IS NOT PART OF THE CANDIDATE'S DECLARED PARAMETERS, deliberately.
# The gates in `rtb.campaign` compare an optimization/sensitivity result's
# `base_params` against `candidates.params_json`, so a magic folded into the
# declared parameter map would either break those guards or have to be written
# into `params_json` itself -- and `params_json` is the DESIGN's declared
# parameter set, not a native identity. It is therefore overlaid at the
# DISPATCH boundary: on `run_backtest_fn`'s `inputs`, and on the `parameters` a
# Model4 professional producer turns into its reservation and its tester run.


def _with_m1_tester_timeout(run_backtest_fn, timeout_seconds: float):
    """Wrap ONE tester seam so ordinary Model1 dispatches carry `timeout`.

    Task `m1-driver-timeout`. Wrapping the seam (the same reason
    `_with_target_owned_magic()` wraps it) is what makes the coverage
    complete rather than an enumerated list of call sites: the driver's
    own smoke / full in-sample / legacy out-of-sample runs AND the
    optimization / sensitivity / walk-forward runners all dispatch
    through this one callable. Those runners forward `**backtest_kwargs`
    verbatim, so `kwargs.setdefault()` is what preserves an explicit
    caller-supplied `timeout` (`CandidateArtifacts.backtest_kwargs`).

    Deliberately narrow in two directions:

    - ONLY an ordinary Model1 dispatch is bounded. An explicit
      `model` other than 1 (the funnel's decisive Model4
      revalidation, or a caller's own `backtest_kwargs={'model': 4}`)
      is passed through untouched. Those runs have their own producer
      arguments and their own cost; this operational bound is not
      their authority.
    - The wrapper is only ever installed for a CONFIGURED NON-DEFAULT
      value (`run_candidate_pipeline()` does that), so the exact
      legacy call shape -- no `timeout` key at all -- survives an
      omitted/default setting and cannot surprise a strict fake.

    This is transient dispatch configuration, never persisted evidence:
    it never touches `_model_kwargs()` or the walk-forward provenance
    dictionaries, which are byte-checked on resume.
    """

    def dispatch(approved, ex5_path, **kwargs):
        model = kwargs.get("model")
        if model is None or model == 1:
            kwargs.setdefault("timeout", timeout_seconds)
        return run_backtest_fn(approved, ex5_path, **kwargs)

    return dispatch


def _with_target_owned_magic(
    run_backtest_fn, magic_number: int, verify_dispatch_fn=None, *,
    effective_inputs=None,
    declared_parameter_names: frozenset[str] = frozenset(),
):
    """Wrap ONE tester seam so every dispatch it makes carries the magic.

    Wrapping the seam (rather than editing every call site) is what makes the
    coverage complete rather than enumerated: the driver's own Model1 runs AND
    the optimization / sensitivity / walk-forward runners all dispatch through
    this one callable.
    """

    def dispatch(approved, ex5_path, **kwargs):
        if verify_dispatch_fn is not None:
            verify_dispatch_fn(ex5_path)
        inputs = kwargs.get("inputs")
        kwargs["inputs"] = _dispatch_parameters(
            dict(inputs or {}), magic_number, effective_inputs, declared_parameter_names
        )
        return run_backtest_fn(approved, ex5_path, **kwargs)

    return dispatch


def _with_target_owned_magic_producer(
    producer, magic_number: int, verify_dispatch_fn=None, *,
    effective_inputs=None,
    declared_parameter_names: frozenset[str] = frozenset(),
):
    """Wrap ONE producer seam so its reservation and its run share the magic.

    `parameters` is what a producer turns into BOTH its reservation identity and
    the inputs it dispatches, so overlaying it there is what keeps a Model4
    attempt's requested parameters equal to the ones the tester actually
    observed -- the equality `rtb.tester.backtest` itself refuses to break.
    """
    if producer is None:
        return None

    def produce(**kwargs):
        if verify_dispatch_fn is not None:
            artifacts = kwargs.get("artifacts")
            ex5_path = getattr(artifacts, "ex5_path", None)
            if ex5_path is None:
                raise InputBindingError(
                    "linked reuse producer has no staged EX5 path to authenticate"
                )
            verify_dispatch_fn(ex5_path)
        parameters = kwargs.get("parameters")
        if parameters is not None:
            kwargs["parameters"] = _dispatch_parameters(
                dict(parameters), magic_number, effective_inputs, declared_parameter_names
            )
        return producer(**kwargs)

    return produce


def _target_owned_dispatch_deps(
    deps: TesterDeps, *, magic_number: int, effective_inputs=None,
    declared_parameter_names: frozenset[str] = frozenset(), verify_dispatch_fn=None
) -> TesterDeps:
    """The same deps, with the target-owned magic bound to every dispatch seam.

    Only the two families that reach a tester are wrapped -- the Model1
    `run_backtest_fn` and the producers that own their own reservation -- and
    every other field is carried through untouched, so reservation accounting,
    report parsing, compilation and reporting are unaffected.
    """
    return dataclasses.replace(
        deps,
        run_backtest_fn=_with_target_owned_magic(
            deps.run_backtest_fn,
            magic_number,
            verify_dispatch_fn,
            effective_inputs=effective_inputs,
            declared_parameter_names=declared_parameter_names,
        ),
        optimization_fn=_with_target_owned_magic_producer(
            deps.optimization_fn,
            magic_number,
            verify_dispatch_fn,
            effective_inputs=effective_inputs,
            declared_parameter_names=declared_parameter_names,
        ),
        causal_producer_fn=_with_target_owned_magic_producer(
            deps.causal_producer_fn,
            magic_number,
            verify_dispatch_fn,
            effective_inputs=effective_inputs,
            declared_parameter_names=declared_parameter_names,
        ),
        revalidation_producer_fn=_with_target_owned_magic_producer(
            deps.revalidation_producer_fn,
            magic_number,
            verify_dispatch_fn,
            effective_inputs=effective_inputs,
            declared_parameter_names=declared_parameter_names,
        ),
        true_walk_forward_fn=_with_target_owned_magic_producer(
            deps.true_walk_forward_fn,
            magic_number,
            verify_dispatch_fn,
            effective_inputs=effective_inputs,
            declared_parameter_names=declared_parameter_names,
        ),
        final_oos_fn=_with_target_owned_magic_producer(
            deps.final_oos_fn,
            magic_number,
            verify_dispatch_fn,
            effective_inputs=effective_inputs,
            declared_parameter_names=declared_parameter_names,
        ),
    )


def _verify_reused_target_source(
    conn: sqlite3.Connection,
    *,
    candidate: Candidate,
    workspace_root: Path | None,
    staged_ex5_path: Path | None = None,
) -> None:
    """Re-authenticate linked source/build artifacts from native authorities."""
    design_record = StrategyDesignRepository(conn).get_by_candidate(candidate.id)
    if design_record is None:
        return
    authority = StrategyReuseMagicAuthority(conn)
    try:
        binding = authority.dispatch_binding(
            design_id=design_record.design_id, campaign_row_id=candidate.campaign_id
        )
    except StrategyMagicBindingRefusedError as exc:
        raise InputBindingError(str(exc)) from exc
    if binding is None:
        return
    # Deferred import avoids coupling the strategy-library publication layer to
    # orchestrator composition during ordinary, non-reuse drives.
    from rtb.strategy_library.service import (
        ProvenanceMismatchError,
        ProvenanceUnavailableError,
        verify_reuse_dispatch_provenance,
    )

    try:
        verify_reuse_dispatch_provenance(
            conn,
            workspace_root=workspace_root,
            design_id=design_record.design_id,
            candidate_id=candidate.candidate_id,
            staged_ex5_path=staged_ex5_path,
        )
    except (ProvenanceMismatchError, ProvenanceUnavailableError) as exc:
        raise InputBindingError(str(exc)) from exc


def _reused_target_magic(
    conn: sqlite3.Connection,
    *,
    artifacts: CandidateArtifacts,
    candidate: Candidate,
    binding: StrategyBinding,
) -> StrategyMagicBinding | None:
    """The reused design's provisioned identity, or `None` for an authored one.

    `None` is every ordinary candidate: the design holds no reuse link, so there
    is nothing to bind and the drive is byte-identical to what it was before
    this seam existed. For a REUSE the answer is either a verified binding or a
    refusal, and the binding must agree with the identity this drive is being
    run under -- a different strategy, version, magic, symbol or timeframe is
    refused BEFORE any dispatch.

    `candidate.campaign_id` is the campaign the DISPATCH belongs to; the
    authority compares it with the campaign the design itself belongs to, so a
    candidate driven in another campaign cannot borrow a reuse's identity.

    THE SUBJECT IS THE PERSISTED NATIVE ROW WHEN THERE IS ONE, because a minted
    candidate ALWAYS carries a candidate->design row and that row alone cannot
    mean "this candidate belongs to a reuse". The drive is ordinary exactly when
    no reuse link records that design as a library reuse, and only the
    authority's own answer -- the absence of a preliminary link, of a
    candidate-bound link and of an unresolved marker -- can say that. So the
    ordinary answer is reached BEFORE the report label is ever compared, and
    `CandidateArtifacts.design_id` is consulted as a SUBJECT only as the
    fallback for a candidate whose native row is absent (a legacy, pre-library
    candidate). Once the design IS a reuse, the label is checked strictly: it
    may not be missing, and it may not name a different design.
    """
    design_record = StrategyDesignRepository(conn).get_by_candidate(candidate.id)
    design_id = (
        design_record.design_id if design_record is not None else artifacts.design_id
    )
    if design_id is None:
        # Pre-library legacy candidates may have no design row or label. They
        # remain supported because there is no reuse link to consult.
        return None

    authority = StrategyReuseMagicAuthority(conn)
    try:
        target = authority.dispatch_binding(
            design_id=design_id, campaign_row_id=candidate.campaign_id
        )
    except StrategyMagicBindingUnknownDesignError:
        # A LABEL THAT NAMES NO ROW IS NOT A REUSE. `CandidateArtifacts.
        # design_id` is documented as informational -- it is carried so a
        # generated report can name the design -- so a manually composed drive
        # may legitimately hand this function a design id whose row this
        # database does not hold. There is nothing to bind, and the drive is not
        # stopped over a reporting label.
        return None
    except StrategyMagicBindingRefusedError as exc:
        raise InputBindingError(str(exc)) from exc
    if target is None:
        # `None` is the authority's own honest-absence proof for the subject it
        # was given, so the drive is ordinary and the report label has nothing to
        # bind: a missing one, or one naming a different design, must not stop a
        # drive whose subject holds no reuse link at all.
        return None
    if design_record is None:
        raise InputBindingError(
            f"candidate {candidate.candidate_id!r} has no persisted candidate-to-design "
            f"binding, but design {design_id!r} is linked to a library reuse; refusing to "
            "borrow another design's reuse identity"
        )
    # The design IS a reuse, so the report label is no longer advisory: it must
    # agree with the native row, and a missing label cannot bypass the link.
    if artifacts.design_id != design_record.design_id:
        raise InputBindingError(
            f"candidate {candidate.candidate_id!r} is authoritatively linked to design "
            f"{design_record.design_id!r}, but CandidateArtifacts.design_id is "
            f"{artifacts.design_id!r}; refusing a missing or mismatched design label "
            "before dispatch"
        )
    try:
        authority.require_candidate_link(
            design_id=design_id,
            candidate_id=candidate.candidate_id,
            campaign_row_id=candidate.campaign_id,
        )
        target.require_matches(
            StrategyMagicBinding(
                strategy_id=binding.strategy_id,
                version=binding.version,
                magic_number=binding.magic_number,
                symbol=binding.symbol,
                timeframe=binding.timeframe,
            )
        )
    except StrategyMagicBindingRefusedError as exc:
        raise InputBindingError(str(exc)) from exc
    return target


def _require_in_sample_checkpoint(configs: PipelineConfigs, candidate: Candidate) -> None:
    """Stop BEFORE `_step_backtested()` when the operator pinned the checkpoint.

    Raised at the BRANCH, never inside the step, so the optimization grid is
    never generated, no grid point is dispatched, no reservation is taken and
    nothing downstream runs. The in-sample measurement the smoke step already
    persisted is therefore untouched: a decision, not an economic verdict.
    """
    if not configs.stop_after_in_sample:
        return
    raise OperatorDecisionRequiredError(
        reason=(
            "in-sample checkpoint: stop_after_in_sample is set, so this drive stops at "
            f"persisted BACKTESTED for candidate {candidate.candidate_id!r} before any "
            "optimization grid, robustness, Model4 or out-of-sample dispatch; resume by "
            "explicitly authorizing a new invocation whose profile omits the checkpoint"
        ),
        retry_hint="confirm-in-sample-checkpoint",
    )


def run_candidate_pipeline(
    conn: sqlite3.Connection,
    *,
    approved: ApprovedTarget,
    workspace_root: Path | None = None,
    campaign: Campaign,
    candidate: Candidate,
    strategy: Strategy,
    artifacts: CandidateArtifacts,
    configs: PipelineConfigs,
    usage: CampaignUsage,
    now_fn: Callable[[], str],
    tick_pin_terminal_dir: Path,
    oos_spend_confirmed: bool,
    retry_policy: RetryPolicy = _DEFAULT_RETRY_POLICY,
    deps: TesterDeps = _DEFAULT_TESTER_DEPS,
    tracking: TrackingConfig | None = None,
) -> PipelineOutcome:
    """Drive `candidate` through the full gate chain -- IS/OOS
    backtests, walk-forward, sensitivity, and Monte Carlo gates, and
    package freezing -- feeding every gate the candidate's REAL
    persisted inputs, re-reading `candidate`'s persisted `state` fresh
    every iteration and executing exactly the step that state demands.

    `candidate.state` MUST be one of `GENERATED` .. `MONTE_CARLO_PASSED`
    at entry (change `phase-9-compile-smoke-front` added `GENERATED`/
    `COMPILED`) -- any other state (including a terminal state, or a
    not-yet-generated state such as `IDEA`) raises
    `UnsupportedEntryStateError` before any read or write on `conn`.
    Resuming a mid-chain candidate after a restart is the
    sanctioned way to continue: this driver's own fresh re-read of
    `candidate.state` on the FIRST iteration is that same entry state,
    so it dispatches straight into the step that state demands, never
    re-running an already-completed write-once step.

    `approved` is a caller-minted `rtb.tester.guard.ApprovedTarget`
    (from `guard.approve()`) -- this function only forwards it to the
    guarded tester/walk-forward/sensitivity entry points; it never
    mints one itself.

    `tracking` (feat: orchestrator-tracking-wiring) is an OPTIONAL,
    OFF-by-default (`None`) seam. When `None`, this driver behaves
    exactly as before -- no MLflow, no `rtb.tracking` import executed on
    this path (decision D2). When a `TrackingConfig` is supplied, the
    candidate's full evidence chain is logged best-effort to MLflow AFTER
    it reaches `APPROVED_FOR_DEMO`; that logging is a pure observer and
    fails OPEN -- any tracking exception is warned and swallowed, never
    altering the returned outcome (decision D1). See
    `_step_monte_carlo_passed()`/`_emit_candidate_tracking()`.

    `tick_pin_terminal_dir` (SDD change `campaign-tick-data-pinning`) is
    required caller authority. Before any dispatch, this drive takes a
    `rtb.tester.tickdata.snapshot_tick_dataset()` snapshot of
    that directory's price caches for THIS candidate's own symbol
    (`binding.symbol` -- the same value its backtests are bound to, so
    the pin can never drift from what is actually replayed) and pins it
    write-once for the campaign via `CampaignTickDatasetRepository.
    put_once()`, once per drive, immediately AFTER the existing
    `campaign_robustness_configs` binding and BEFORE the dispatch loop
    (both are "bind this campaign's invariants once, verify on every
    later drive" writes, and belong together -- after, not before, so
    the existing config-binding refusal keeps its current precedence).
    A snapshot refusal (`rtb.tester.errors.TickDataUnavailableError`/
    `TickDataTooLargeError`) or a pin mismatch
    (`rtb.campaign.errors.TickDatasetMismatchError`) propagates
    UNCHANGED and stops the drive before any candidate state is
    advanced -- neither is caught or retried here.

    Residual: the first pinned drive self-certifies --
    whatever dataset it observes becomes canonical for that
    `(campaign, symbol)` pair purely because it arrived first.

    See the module docstring for the full failure/retry model."""
    entry_state = CandidateState(candidate.state)
    if entry_state not in _ENTRY_STATES:
        raise UnsupportedEntryStateError(
            f"run_candidate_pipeline() refuses to drive candidate "
            f"{candidate.candidate_id!r} from state {candidate.state!r}; only "
            f"{sorted(state.value for state in _ENTRY_STATES)} may be driven "
            "by this driver -- candidate generation/compilation truthing is "
            "out of scope for rtb.orchestrator"
        )

    # An in-sample checkpoint that this candidate's own persisted state can no
    # longer honour is a REFUSAL, never a silent no-op: ignoring it would drive
    # the very stages the caller asked to pause, downgrading it would claim an
    # earlier stop than the evidence shows, and remeasuring would spend real
    # dispatch to reproduce evidence that already exists. Raised HERE, before
    # every campaign-invariant write and reservation below, so nothing moves.
    if configs.stop_after_in_sample and entry_state in _PAST_IN_SAMPLE_CHECKPOINT_STATES:
        raise InputBindingError(
            "stop_after_in_sample was requested but candidate "
            f"{candidate.candidate_id!r} is already past the in-sample checkpoint at "
            f"{candidate.state!r}; refusing this incompatible scope before any dispatch "
            "rather than ignoring the checkpoint or remeasuring the persisted in-sample "
            "evidence"
        )

    divergence_decisions = DivergenceDecisionRepository(conn)
    pending_divergence = divergence_decisions.pending_for_candidate(candidate.id)
    if pending_divergence is not None:
        return PipelineOutcome(
            kind=OutcomeKind.OPERATOR_DECISION_REQUIRED,
            final_state=candidate.state,
            stopped_at=candidate.state,
            divergence_incident_id=pending_divergence.id,
        )

    # A persisted policy is campaign authority, never a launcher fallback.
    # Historical campaigns without it cannot be safely resumed or reinterpreted,
    # including through the legacy configuration path.
    try:
        persisted_fidelity = ExecutionFidelityRepository(conn).require(campaign.id)
    except ValueError as exc:
        raise InputBindingError(
            "campaign has no persisted execution fidelity policy; refusing unsafe "
            "legacy resume before tester dispatch"
        ) from exc
    if configs.execution_fidelity is None:
        if campaign.screening_opt_in:
            raise InputBindingError(
                "screening_opt_in requires a pinned execution fidelity policy"
            )
    else:
        if ExecutionProfileRepository(conn).project_for_campaign(campaign.id).profile_id is None:
            raise InputBindingError(
                "funnel execution requires a professional campaign profile before tester dispatch"
            )
        if persisted_fidelity != configs.execution_fidelity:
            raise InputBindingError(
                "pipeline execution fidelity differs from the immutable campaign policy"
            )

    try:
        OOSPromotionPolicyRepository(conn).require_match(
            campaign.id, configs.oos_promotion_policy
        )
    except ValueError as exc:
        raise InputBindingError(str(exc)) from exc
    # T2b: a campaign with no valid declared risk policy that never started is
    # refused here, after the existing campaign-authority refusals and before
    # its first pin, any event or any tester dispatch. A closed campaign keeps
    # its own closed-campaign refusal, which precedes every dispatch.
    if CampaignRepository(conn).get(campaign.campaign_id).state == CampaignState.ACTIVE.value:
        try:
            require_drivable_campaign(
                conn, campaign_row_id=campaign.id, campaign_public_id=campaign.campaign_id,
                unpinned_config=configs.monte_carlo,
            )
        except RiskPolicyAdmissionError as exc:
            raise InputBindingError(str(exc)) from exc

    latest_divergence = divergence_decisions.latest_for_candidate(candidate.id)
    if latest_divergence is not None and latest_divergence.status == "rejected":
        rejected = transition(
            conn,
            campaign=campaign,
            candidate=candidate,
            target_state=CandidateState.CANDIDATE_REJECTED,
            now_utc=now_fn(),
            usage=usage,
            reason="operator:rejected-potential-market-divergence",
        )
        return PipelineOutcome(
            kind=OutcomeKind.REJECTED_BY_OPERATOR,
            final_state=rejected.state,
            stopped_at=candidate.state,
            divergence_incident_id=latest_divergence.id,
        )

    from rtb.orchestrator.limit_dispatch import install_limit_dispatch

    if deps.run_backtest_fn is _DEFAULT_TESTER_DEPS.run_backtest_fn:
        from inspect import signature

        parameters = signature(deps.run_backtest_fn).parameters
        deps = dataclasses.replace(deps, m1_default_account={
            key: parameters[key].default for key in ("deposit", "currency", "leverage")
        })
    artifacts, deps = install_limit_dispatch(conn, approved, candidate, artifacts, deps)
    if artifacts.verified_limit_ex5_sha256 is not None:
        # A technical uncertainty cannot be hidden by replaying a whole stage.
        retry_policy = dataclasses.replace(retry_policy, max_attempts=1)
    binding = StrategyBinding(
        strategy_id=strategy.strategy_id,
        version=strategy.version,
        magic_number=strategy.magic_number,
        symbol=artifacts.symbol,
        timeframe=artifacts.period,
    )
    # THE TARGET-OWNED MAGIC, RESOLVED BEFORE ANY DISPATCH (feature
    # `reusable-strategy-library`, work unit T4b, part 2) -- and before the
    # campaign-invariant writes below, for the same reason every other
    # knowable refusal in this function is placed before a write: a drive that
    # cannot run under the identity its design was provisioned with must say so
    # while nothing has been committed. `None` means this design is not a
    # reused library version (no reuse link is recorded for it), so the whole
    # seam stays disengaged and an ordinary drive is unchanged.
    target_magic = _reused_target_magic(
        conn, artifacts=artifacts, candidate=candidate, binding=binding
    )
    if target_magic is not None:
        _verify_reused_target_source(
            conn,
            candidate=candidate,
            workspace_root=workspace_root,
        )
        def verify_dispatch(ex5_path: Path) -> None:
            _verify_reused_target_source(
                conn,
                candidate=candidate,
                workspace_root=workspace_root,
                staged_ex5_path=Path(ex5_path),
            )

        try:
            bound_inputs = StrategyReuseMagicAuthority(conn).dispatch_effective_inputs(
                design_id=artifacts.design_id,
                campaign_row_id=candidate.campaign_id,
                candidate_id=candidate.candidate_id,
            )
        except StrategyMagicBindingRefusedError as exc:
            raise InputBindingError(str(exc)) from exc
        if bound_inputs is None:
            raise InputBindingError("linked reuse has no authenticated effective inputs")
        design_record = StrategyDesignRepository(conn).get_by_candidate(candidate.id)
        if design_record is None or artifacts.design_id != design_record.design_id:
            raise InputBindingError("linked reuse design binding changed before dispatch")
        try:
            from rtb.flow.models import StrategyDesign

            declared_parameter_names = frozenset(
                parameter.name
                for parameter in StrategyDesign.model_validate_json(
                    design_record.design_json
                ).parameters
            )
        except (TypeError, ValueError) as exc:
            raise InputBindingError("linked reuse design declaration is invalid") from exc
        deps = _target_owned_dispatch_deps(
            deps,
            magic_number=target_magic.magic_number,
            effective_inputs=bound_inputs,
            declared_parameter_names=declared_parameter_names,
            verify_dispatch_fn=verify_dispatch,
        )

    # The ordinary-M1 tester timeout (task `m1-driver-timeout`), applied at the
    # SAME per-invocation seam and AFTER the target-owned-magic wrapping above,
    # so this is the FINAL shape of `deps` before any external dispatch.
    #
    # `dataclasses.replace()` on the LOCAL binding is the whole isolation
    # story: the caller's own `TesterDeps` object (and the module-level
    # `_DEFAULT_TESTER_DEPS`) keep their original `run_backtest_fn`, so nothing
    # this drive configures can leak into a later invocation that passes the
    # same object again.
    #
    # Installed ONLY for a configured non-default value. The default is the
    # tester's own default, so an omitted setting keeps the byte-identical
    # legacy call shape instead of re-stating a value the seam already knows.
    # It is NOT execution authority: a frozen job/mission deadline is
    # untouched, and it never reaches an explicit Model4 dispatch.
    if configs.m1_tester_timeout_seconds != DEFAULT_M1_TESTER_TIMEOUT_SECONDS:
        deps = dataclasses.replace(
            deps,
            run_backtest_fn=_with_m1_tester_timeout(
                deps.run_backtest_fn, configs.m1_tester_timeout_seconds
            ),
        )
    # Refuse an unusable robustness config BEFORE `put_once()` below
    # binds it to the campaign write-once (change
    # `campaign-robustness-config-preflight`). Placed here, between the
    # entry-state check and the first write, for the same reason design
    # D10 placed that check where it is: a refusal that is knowable
    # before a write must happen before that write, or what the caller
    # is left holding does not match what it was told. Read-only -- see
    # `verify_robustness_config_usable()` for the sections it checks, the
    # entry states each applies to, and the residuals it leaves open.
    verify_robustness_config_usable(conn, candidate=candidate, configs=configs)

    candidate_repo = CandidateRepository(conn)
    campaign_repo = CampaignRepository(conn)
    oos_repo = OOSResultRepository(conn)

    # Judgment Day round-1 "Residual A" closure: persist THIS call's
    # `configs` as the campaign's own canonical robustness config,
    # write-once, BEFORE the dispatch loop below and OUTSIDE any
    # transaction.
    #
    # Change `campaign-config-bound-at-creation` did NOT move or remove
    # this call, deliberately. A campaign created through the production
    # path (`POST /campaigns`) already carries its declared config, so
    # this call is the verify-only no-op branch and refuses a drive whose
    # `configs` disagree with the declaration -- which is exactly the
    # binding check that must still run here. A campaign created WITHOUT
    # a declared config (every campaign already in an existing database,
    # and any in-process caller that omits it) is still bound by THIS
    # call, unchanged. One call site, two entry conditions.
    #
    # (Original note, still accurate:) OUTSIDE any
    # transaction (`CampaignRobustnessConfigRepository.put_once()` opens
    # its own short transaction only for the first-ever write; every
    # later call for the SAME campaign -- one per candidate this
    # campaign ever drives -- is a pure read-only verify-compare). The
    # three robustness gates (`montecarlo_gate`/`sensitivity_gate`/
    # `walk_forward_gate`) each bind their own caller-supplied `config`
    # against this SAME persisted row -- a caller can no longer pass an
    # inflated `MonteCarloConfig.per_trade_cost`/`slippage_max` (or any
    # other config field) that disagrees with the campaign's own
    # declared config and still pass a gate. `canonical_monte_carlo_json()`
    # normalizes `MonteCarloConfig.seed` to `None` before serializing --
    # `configs.monte_carlo.seed` is `None` here (not yet resolved to the
    # per-candidate derived seed `_step_sensitivity_passed()` computes
    # later), so this is a no-op for THIS field specifically, but the
    # normalization matters for every OTHER caller of this same helper
    # (the three gates themselves, fed the per-candidate resolved seed).
    CampaignRobustnessConfigRepository(conn).put_once(
        campaign.id,
        walk_forward_json=canonical_config_json(configs.walk_forward),
        sensitivity_json=canonical_config_json(configs.sensitivity),
        monte_carlo_json=canonical_monte_carlo_json(configs.monte_carlo),
        optimization_json=canonical_config_json(configs.optimization),
        recorded_at_utc=now_fn(),
    )
    # The execution-fidelity authority was required above.  It is never
    # created or rewritten by a drive, so historical evidence cannot be
    # silently repinned under the funnel.

    # SDD change `campaign-tick-data-pinning`: pin THIS candidate's own
    # symbol (`binding.symbol`) write-once for the campaign,
    # immediately AFTER the robustness-config binding above and BEFORE
    # the dispatch loop below, exactly mirroring that binding's own
    # once-per-drive placement. A snapshot refusal or a pin mismatch
    # propagates unchanged, stopping the drive before any candidate
    # state is advanced.
    profile_row = conn.execute(
        "SELECT profile_id FROM campaign_execution_profiles WHERE campaign_id=?",
        (campaign.id,),
    ).fetchone()
    if profile_row is not None:
        if configs.true_walk_forward is None:
            raise InputBindingError("profile-bound campaign requires true walk-forward config")
        true_wfo_configs = CampaignTrueWalkForwardConfigRepository(conn)
        existing_true_wfo_config = true_wfo_configs.get(campaign.id)
        if existing_true_wfo_config is None:
            true_wfo_configs.put_once(
                campaign.id,
                config_json=configs.true_walk_forward.canonical_json(),
                recorded_at_utc=now_fn(),
            )
        elif not configs.true_walk_forward.matches_persisted_json(
            existing_true_wfo_config.config_json
        ):
            raise InputBindingError("campaign true walk-forward configuration differs")
        runtime_profile = (
            ExecutionProfileRepository(conn).runtime_projection(int(profile_row[0])).runtime_profile
        )
        planned = set(required_evaluation_windows(campaign, configs))
        try:
            manifest = require_professional_profile(
                runtime_profile,
                terminal_id=approved.terminal_id,
                symbol=binding.symbol,
                period=binding.timeframe,
                windows=planned,
            )
        except ValueError as exc:
            raise InputBindingError(str(exc)) from exc
        deps = _bind_m1_profile_account(deps, runtime_profile)
        snapshot_json = runtime_profile.dataset_snapshot_json
        snapshot_symbol = manifest.symbol
    else:
        snapshot = snapshot_tick_dataset(tick_pin_terminal_dir, binding.symbol)
        snapshot_json = canonical_tick_dataset_json(snapshot)
        snapshot_symbol = snapshot.symbol
    # `snapshot.symbol` (CASEFOLDED), NOT `binding.symbol` (the
    # caller's original-case value): the snapshot's own identity is
    # already the casefolded form its matcher used, and keying the
    # repository row on anything else would let 'EURUSD' and
    # 'eurusd' persist as two independent write-once rows for the
    # same dataset (SQLite's default BINARY collation on the
    # `symbol` column) -- see `TickDatasetSnapshot.symbol`'s own
    # docstring.
    CampaignTickDatasetRepository(conn).put_once(
        campaign.id,
        symbol=snapshot_symbol,
        snapshot_json=snapshot_json,
        snapshot_sha256=tick_dataset_sha256(snapshot_json),
        recorded_at_utc=now_fn(),
    )

    pipeline_start_utc = now_fn()
    oos_backtest_id: int | None = None
    last_step: str | None = None

    try:
        while True:
            current = candidate_repo.get(candidate.candidate_id)
            state = CandidateState(current.state)
            if not oos_spend_confirmed and state in {
                CandidateState.OUT_OF_SAMPLE_PASSED, CandidateState.WALK_FORWARD_PASSED,
                CandidateState.SENSITIVITY_PASSED, CandidateState.MONTE_CARLO_PASSED,
                CandidateState.APPROVED_FOR_DEMO, CandidateState.CANDIDATE_POSITIVE_INCONCLUSIVE,
            }:
                raise OperatorDecisionRequiredError(
                    reason=("OOS spend confirmation required; resume with "
                            "--oos-spend-confirmed true"),
                    retry_hint="confirm-oos-spend",
                )
            if target_magic is not None:
                _verify_reused_target_source(
                    conn,
                    candidate=current,
                    workspace_root=workspace_root,
                )

            profile_bound = (
                conn.execute(
                    "SELECT 1 FROM campaign_execution_profiles WHERE campaign_id=?",
                    (campaign.id,),
                ).fetchone()
                is not None
            )
            if profile_bound and (
                CandidateBacktestRepository(conn).get(current.id, "out-of-sample") is not None
                or oos_repo.locked(campaign.id)
            ):
                if not oos_spend_confirmed:
                    raise OperatorDecisionRequiredError(
                        reason=("OOS spend confirmation required; resume with "
                                "--oos-spend-confirmed true"),
                        retry_hint="confirm-oos-spend",
                    )
                try:
                    _require_profiled_final_oos_binding(
                        conn,
                        campaign=campaign,
                        candidate=current,
                        binding=binding,
                    )
                except Exception as exc:
                    raise _InconclusiveStop(failure=str(exc), attempts=1) from exc

            # Fresh effective-params re-read (change
            # `phase-9b-candidate-optimization`, fixing the driver.py:500
            # capture-once bug): computed EVERY iteration, never cached --
            # see `_resolve_effective_params()`'s own docstring.
            effective_params = _resolve_effective_params(conn, current)

            # Fresh re-read (Judgment Day FIX-1): the moment a same-
            # candidate `oos_results` row exists -- whether written by
            # THIS call's own OPTIMIZED step or already persisted before
            # a resumed entry -- populate `oos_backtest_id` from its
            # real persisted `backtest_id`, so the outcome this function
            # eventually returns is non-null on ANY path past OOS, never
            # only the fresh-run OPTIMIZED-dispatch path.
            if oos_spend_confirmed and oos_backtest_id is None:
                persisted_oos = oos_repo.get(campaign.id)
                if persisted_oos is not None and persisted_oos.candidate_id == current.id:
                    oos_backtest_id = persisted_oos.backtest_id

            if state is CandidateState.CANDIDATE_REJECTED:
                return PipelineOutcome(
                    kind=OutcomeKind.REJECTED_BY_GATE,
                    final_state=state.value,
                    oos_backtest_id=oos_backtest_id,
                    stopped_at=last_step,
                )
            if state is CandidateState.APPROVED_FOR_DEMO:
                return PipelineOutcome(
                    kind=OutcomeKind.APPROVED,
                    final_state=state.value,
                    oos_backtest_id=oos_backtest_id,
                )
            if state is CandidateState.CANDIDATE_POSITIVE_INCONCLUSIVE:
                return PipelineOutcome(
                    kind=OutcomeKind.POSITIVE_INCONCLUSIVE,
                    final_state=state.value,
                    oos_backtest_id=oos_backtest_id,
                    stopped_at=last_step,
                )

            last_step = state.value

            # Fresh campaign/usage re-read (Judgment Day FIX-6): never
            # the entry-time `campaign`/`usage` snapshot this call was
            # invoked with -- see the module docstring, "Fresh
            # campaign/usage per step".
            fresh_campaign = campaign_repo.get(campaign.campaign_id)
            fresh_usage = dataclasses.replace(
                usage,
                elapsed_runtime_seconds=(
                    usage.elapsed_runtime_seconds + _elapsed_seconds(pipeline_start_utc, now_fn())
                ),
            )

            if state is CandidateState.GENERATED:
                _run_with_retry(
                    functools.partial(
                        _step_generated,
                        conn,
                        approved=approved,
                        campaign=fresh_campaign,
                        candidate=current,
                        artifacts=artifacts,
                        usage=fresh_usage,
                        now_fn=now_fn,
                        deps=deps,
                    ),
                    retry_policy,
                    before_retry=_retry_reservation(deps, current, state.value),
                )
            elif state is CandidateState.COMPILED:
                _run_with_retry(
                    functools.partial(
                        _step_compiled,
                        conn,
                        approved=approved,
                        campaign=fresh_campaign,
                        candidate=current,
                        params=effective_params,
                        artifacts=artifacts,
                        configs=configs,
                        usage=fresh_usage,
                        now_fn=now_fn,
                        deps=deps,
                    ),
                    retry_policy,
                    before_retry=_retry_reservation(deps, current, state.value),
                )
            elif state is CandidateState.SMOKE_TEST_PASSED:
                _run_with_retry(
                    functools.partial(
                        _step_smoke_test_passed,
                        conn,
                        approved=approved,
                        campaign=fresh_campaign,
                        candidate=current,
                        binding=binding,
                        params=effective_params,
                        artifacts=artifacts,
                        configs=configs,
                        usage=fresh_usage,
                        now_fn=now_fn,
                        deps=deps,
                    ),
                    retry_policy,
                    before_retry=_retry_reservation(deps, current, state.value),
                )
            elif state is CandidateState.BACKTESTED:
                _require_in_sample_checkpoint(configs, current)
                _run_with_retry(
                    functools.partial(
                        _step_backtested,
                        conn,
                        approved=approved,
                        campaign=fresh_campaign,
                        candidate=current,
                        params=effective_params,
                        artifacts=artifacts,
                        configs=configs,
                        usage=fresh_usage,
                        now_fn=now_fn,
                        deps=deps,
                    ),
                    retry_policy,
                    before_retry=_retry_reservation(deps, current, state.value),
                )
            elif state is CandidateState.OPTIMIZED:
                claim = (
                    nullcontext()
                    if profile_bound
                    else _claim_legacy_oos_step(conn, campaign=fresh_campaign, candidate=current)
                )
                with claim:
                    _run_with_retry(
                        functools.partial(
                            _step_optimized,
                            conn,
                            approved=approved,
                            campaign=fresh_campaign,
                            candidate=current,
                            binding=binding,
                            params=effective_params,
                            artifacts=artifacts,
                            configs=configs,
                            usage=fresh_usage,
                            now_fn=now_fn,
                            deps=deps,
                            oos_spend_confirmed=oos_spend_confirmed,
                        ),
                        retry_policy,
                        before_retry=_retry_reservation(deps, current, state.value),
                    )
            elif state is CandidateState.OUT_OF_SAMPLE_PASSED:
                _run_with_retry(
                    functools.partial(
                        _step_out_of_sample_passed,
                        conn,
                        campaign=fresh_campaign,
                        candidate=current,
                        usage=fresh_usage,
                        now_fn=now_fn,
                    ),
                    retry_policy,
                    before_retry=_retry_reservation(deps, current, state.value),
                )
            elif state is CandidateState.WALK_FORWARD_PASSED:
                _run_with_retry(
                    functools.partial(
                        _step_walk_forward_passed,
                        conn,
                        approved=approved,
                        campaign=fresh_campaign,
                        candidate=current,
                        binding=binding,
                        params=effective_params,
                        artifacts=artifacts,
                        configs=configs,
                        usage=fresh_usage,
                        now_fn=now_fn,
                        deps=deps,
                    ),
                    retry_policy,
                    before_retry=_retry_reservation(deps, current, state.value),
                )
            elif state is CandidateState.SENSITIVITY_PASSED:
                _run_with_retry(
                    functools.partial(
                        _step_sensitivity_passed,
                        conn,
                        campaign=fresh_campaign,
                        candidate=current,
                        usage=fresh_usage,
                        now_fn=now_fn,
                    ),
                    retry_policy,
                    before_retry=_retry_reservation(deps, current, state.value),
                )
            elif state is CandidateState.MONTE_CARLO_PASSED:
                _run_with_retry(
                    functools.partial(
                        _step_monte_carlo_passed,
                        conn,
                        campaign=fresh_campaign,
                        candidate=current,
                        strategy=strategy,
                        artifacts=artifacts,
                        usage=fresh_usage,
                        now_fn=now_fn,
                        tracking=tracking,
                        deps=deps,
                    ),
                    retry_policy,
                    before_retry=_retry_reservation(deps, current, state.value),
                )
            else:  # pragma: no cover - unreachable given the entry guard above
                raise UnsupportedEntryStateError(
                    f"run_candidate_pipeline() encountered candidate "
                    f"{current.candidate_id!r} at unexpected state {state.value!r} "
                    "mid-chain"
                )
    except OperatorDecisionRequiredError as stop:
        final_state = candidate_repo.get(candidate.candidate_id).state
        return PipelineOutcome(
            kind=OutcomeKind.OPERATOR_DECISION_REQUIRED,
            final_state=final_state,
            oos_backtest_id=oos_backtest_id,
            stopped_at=last_step,
            divergence_incident_id=stop.incident_id,
            retry_hint=stop.retry_hint,
        )
    except _InconclusiveStop as stop:
        final_state = candidate_repo.get(candidate.candidate_id).state
        return PipelineOutcome(
            kind=OutcomeKind.INCONCLUSIVE,
            final_state=final_state,
            oos_backtest_id=oos_backtest_id,
            stopped_at=last_step,
            failure=stop.failure,
            attempts=stop.attempts,
            terminal_retry_disposition=stop.terminal_retry_disposition,
            retry_hint=(
                "relaunch-authorized-drive"
                if isinstance(stop.__cause__, WinnerRevalidationTechnicalInconclusiveError)
                else None
            ),
        )
