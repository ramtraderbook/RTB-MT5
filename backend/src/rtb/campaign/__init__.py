"""`rtb.campaign` — pure orchestration for Phase 4 (change
`phase-4-campaign-state-machine`): the candidate/campaign state machine
(`states.py`, `machine.py`), the campaign limit guards (`limits.py`),
and this package's own typed errors (`errors.py`).

This package holds no SQL schema of its own -- persistence is
`rtb.storage.campaigns` (migration 002, PR1). `rtb.campaign.machine`
and `rtb.campaign.limits` read/write through a caller-supplied
`sqlite3.Connection` using `rtb.storage.campaigns` repositories for
reads/inserts, and their own minimal parameterized `UPDATE` statements
for the `state` column transitions this package is the sole authority
for validating.

PR2 (done): `states`, `machine`, `limits`, `errors`. PR3 (done) adds
`service.py` -- `record_oos_result()`, the one-look OOS write-once
service and the only code path allowed to write
`OUT_OF_SAMPLE_PASSED`, plus its two companion guards
(`guard_candidate_generation_allowed()`,
`guard_candidate_mutable()`) for callers outside this package. PR4
adds `pipeline.py` -- `record_backtest_result()` wires
`rtb.tester.report.BacktestReport` as the `BACKTESTED` transition's
sole evidence source, and `generate_candidate()` wires PR3's guards
plus PR2's limits into the candidate-generation call site.

Phase 5 slice 1 (`phase-5-monte-carlo-robustness`) adds
`montecarlo_gate.py` -- `evaluate_monte_carlo_gate()`, driving
`SENSITIVITY_PASSED -> MONTE_CARLO_PASSED | CANDIDATE_REJECTED`. Phase
5 slice 2 (change `campaign-walk-forward`) adds `walk_forward_gate.py`
-- `evaluate_walk_forward_gate()`, a structural mirror of the
Monte-Carlo gate driving
`OUT_OF_SAMPLE_PASSED -> WALK_FORWARD_PASSED | CANDIDATE_REJECTED`.
Phase 5 slice 3, FINAL (change `campaign-sensitivity`) adds
`sensitivity_gate.py` -- `evaluate_sensitivity_gate()`, a structural
mirror of the walk-forward gate driving
`WALK_FORWARD_PASSED -> SENSITIVITY_PASSED | CANDIDATE_REJECTED`.

Phase 6 (change `phase-6-approved-package-freezing`) adds
`manifest.py` -- the pure canonical-manifest/checksum builder -- and
`approval_gate.py` -- `freeze_approved_package()`, the sole sanctioned
path onto the terminal `MONTE_CARLO_PASSED -> APPROVED_FOR_DEMO` edge.
`machine.transition()` refuses that target unconditionally (mirroring
the OOS lock).
"""

from __future__ import annotations

from rtb.campaign.approval_gate import freeze_approved_package
from rtb.campaign.errors import (
    AggregateMismatchError,
    ApprovalFreezeViolationError,
    CampaignClosedError,
    CampaignError,
    CampaignLimitExceededError,
    CandidateOwnershipError,
    FoldConfinementError,
    IllegalTransitionError,
    IncompleteApprovalEvidenceError,
    MissingLimitsError,
    MonteCarloEvidenceError,
    OOSWriteOnceViolationError,
    OptimizationEvidenceError,
    RobustnessConfigMismatchError,
    RobustnessGateWriteOnceViolationError,
    SensitivityEvidenceError,
    StaleCandidateStateError,
)
from rtb.campaign.limits import (
    CampaignLimits,
    CampaignUsage,
    enforce_campaign_limits,
    first_violated_limit,
)
from rtb.campaign.machine import transition
from rtb.campaign.manifest import (
    MANIFEST_VERSION,
    build_manifest,
    canonical_manifest_json,
    hash_ea_source,
    package_sha256,
    validate_code_sha256,
)
from rtb.campaign.montecarlo_gate import (
    MonteCarloCriterion,
    default_monte_carlo_criterion,
    evaluate_monte_carlo_gate,
    monte_carlo_criterion_with_ruin_ceiling,
)
from rtb.campaign.optimization_gate import evaluate_optimization_gate
from rtb.campaign.pipeline import (
    generate_candidate,
    record_backtest_result,
    record_compile_result,
    record_smoke_result,
)
from rtb.campaign.sensitivity_gate import (
    SensitivityCriterion,
    default_sensitivity_criterion,
    evaluate_sensitivity_gate,
    sensitivity_criterion,
    sensitivity_criterion_from_config,
)
from rtb.campaign.service import (
    guard_candidate_generation_allowed,
    guard_candidate_mutable,
    record_oos_result,
)
from rtb.campaign.states import (
    CAMPAIGN_TERMINAL_STATES,
    CAMPAIGN_TRANSITIONS,
    CANDIDATE_TERMINAL_STATES,
    CANDIDATE_TRANSITIONS,
    CampaignState,
    CandidateState,
)
from rtb.campaign.walk_forward_gate import (
    WalkForwardCriterion,
    default_walk_forward_criterion,
    evaluate_walk_forward_gate,
    walk_forward_criterion,
    walk_forward_criterion_from_config,
)

__all__ = [
    "AggregateMismatchError",
    "ApprovalFreezeViolationError",
    "CAMPAIGN_TERMINAL_STATES",
    "CAMPAIGN_TRANSITIONS",
    "CANDIDATE_TERMINAL_STATES",
    "CANDIDATE_TRANSITIONS",
    "CampaignClosedError",
    "CampaignError",
    "CampaignLimitExceededError",
    "CampaignLimits",
    "CampaignState",
    "CampaignUsage",
    "CandidateOwnershipError",
    "CandidateState",
    "FoldConfinementError",
    "IllegalTransitionError",
    "IncompleteApprovalEvidenceError",
    "MANIFEST_VERSION",
    "MissingLimitsError",
    "MonteCarloCriterion",
    "MonteCarloEvidenceError",
    "OOSWriteOnceViolationError",
    "OptimizationEvidenceError",
    "RobustnessConfigMismatchError",
    "RobustnessGateWriteOnceViolationError",
    "SensitivityCriterion",
    "SensitivityEvidenceError",
    "StaleCandidateStateError",
    "WalkForwardCriterion",
    "build_manifest",
    "canonical_manifest_json",
    "default_monte_carlo_criterion",
    "default_sensitivity_criterion",
    "default_walk_forward_criterion",
    "enforce_campaign_limits",
    "evaluate_monte_carlo_gate",
    "evaluate_optimization_gate",
    "evaluate_sensitivity_gate",
    "evaluate_walk_forward_gate",
    "first_violated_limit",
    "freeze_approved_package",
    "generate_candidate",
    "guard_candidate_generation_allowed",
    "guard_candidate_mutable",
    "hash_ea_source",
    "monte_carlo_criterion_with_ruin_ceiling",
    "package_sha256",
    "record_backtest_result",
    "record_compile_result",
    "record_oos_result",
    "record_smoke_result",
    "sensitivity_criterion",
    "sensitivity_criterion_from_config",
    "transition",
    "validate_code_sha256",
    "walk_forward_criterion",
    "walk_forward_criterion_from_config",
]
