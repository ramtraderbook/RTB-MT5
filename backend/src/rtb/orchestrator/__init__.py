"""`rtb.orchestrator` -- the single-candidate research-factory driver
(Phase 9a).

Synchronous, state-dispatched driver (`rtb.orchestrator.driver.
run_candidate_pipeline()`) that takes an already-generated candidate
through the full gate chain -- IS/OOS backtests, walk-forward,
sensitivity, and Monte Carlo gates, and package freezing -- feeding
every gate the candidate's REAL persisted inputs. Composes existing
sanctioned capabilities (`rtb.campaign`, `rtb.tester`, `rtb.storage`,
the walk-forward/sensitivity/Monte-Carlo robustness engines) and
introduces no new state, schema, or capability.

Safety invariant: this package reaches the tester ONLY via the
existing guarded entry points (`rtb.tester.backtest.run_backtest`,
`rtb.walkforward.runner.run_walk_forward`,
`rtb.sensitivity.runner.run_sensitivity` -- each of which, in turn,
only ever spawns a process through `rtb.tester.process.launch()`).
This package never imports `subprocess`, never constructs a
trade-mutation surface, and never targets a foreign/`audit_readonly`
terminal.

Public surface re-exported here (Judgment Day FIX-4, matching the
`rtb.campaign`/`rtb.walkforward` idiom -- `from rtb.orchestrator import
run_candidate_pipeline` previously raised `ImportError` since this
module re-exported nothing): `run_candidate_pipeline()`, the result/
config value types (`PipelineOutcome`, `OutcomeKind`, `RetryPolicy`,
`CandidateArtifacts`, `PipelineConfigs`, `TesterDeps`,
`default_oos_criterion`), the 3-way error-classification tuples
(`RETRYABLE`, `NONRETRYABLE_INCONCLUSIVE`), and this package's own
typed error hierarchy (`OrchestratorError`, `UnsupportedEntryStateError`,
`InputBindingError`, `UnusableRobustnessConfigError`).
"""

from __future__ import annotations

from rtb.orchestrator.autonomous import (
    AutonomousResearchRequestOutcome,
    run_autonomous_design_pipeline,
    run_autonomous_request_pipeline,
)
from rtb.orchestrator.driver import (
    run_candidate_pipeline,
    verify_robustness_config_usable,
)
from rtb.orchestrator.errors import (
    HandoffConflictError,
    InputBindingError,
    OrchestratorError,
    UnsupportedEntryStateError,
    UnusableRobustnessConfigError,
)
from rtb.orchestrator.models import (
    NONRETRYABLE_INCONCLUSIVE,
    RETRYABLE,
    AutonomousDeps,
    AutonomousOutcome,
    AutonomousOutcomeKind,
    AutonomousRequest,
    CandidateArtifacts,
    CandidateDriveInput,
    OutcomeKind,
    PipelineConfigs,
    PipelineOutcome,
    RetryPolicy,
    TesterDeps,
    default_oos_criterion,
)

__all__ = [
    "NONRETRYABLE_INCONCLUSIVE",
    "RETRYABLE",
    "CandidateArtifacts",
    "AutonomousDeps",
    "AutonomousOutcome",
    "AutonomousOutcomeKind",
    "AutonomousRequest",
    "AutonomousResearchRequestOutcome",
    "CandidateDriveInput",
    "HandoffConflictError",
    "InputBindingError",
    "OrchestratorError",
    "OutcomeKind",
    "PipelineConfigs",
    "PipelineOutcome",
    "RetryPolicy",
    "TesterDeps",
    "UnsupportedEntryStateError",
    "UnusableRobustnessConfigError",
    "default_oos_criterion",
    "run_candidate_pipeline",
    "run_autonomous_design_pipeline",
    "run_autonomous_request_pipeline",
    "verify_robustness_config_usable",
]
