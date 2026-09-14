"""Lazy public facade for the orchestrator package.

The API imports ``rtb.orchestrator.preflight`` directly. Keeping this package
initializer import-free preserves that tester-free boundary while retaining the
historic public facade for callers that deliberately resolve driver services.
"""

from __future__ import annotations

from importlib import import_module

_EXPORTS = {
    "run_candidate_pipeline": ("rtb.orchestrator.driver", "run_candidate_pipeline"),
    "verify_robustness_config_usable": (
        "rtb.orchestrator.driver",
        "verify_robustness_config_usable",
    ),
    "run_autonomous_design_pipeline": (
        "rtb.orchestrator.autonomous",
        "run_autonomous_design_pipeline",
    ),
    "HandoffConflictError": ("rtb.orchestrator.errors", "HandoffConflictError"),
    "InputBindingError": ("rtb.orchestrator.errors", "InputBindingError"),
    "OrchestratorError": ("rtb.orchestrator.errors", "OrchestratorError"),
    "UnsupportedEntryStateError": ("rtb.orchestrator.errors", "UnsupportedEntryStateError"),
    "UnusableRobustnessConfigError": ("rtb.orchestrator.errors", "UnusableRobustnessConfigError"),
    "NONRETRYABLE_INCONCLUSIVE": ("rtb.orchestrator.models", "NONRETRYABLE_INCONCLUSIVE"),
    "RETRYABLE": ("rtb.orchestrator.models", "RETRYABLE"),
    "AutonomousDeps": ("rtb.orchestrator.models", "AutonomousDeps"),
    "AutonomousOutcome": ("rtb.orchestrator.models", "AutonomousOutcome"),
    "AutonomousOutcomeKind": ("rtb.orchestrator.models", "AutonomousOutcomeKind"),
    "AutonomousRequest": ("rtb.orchestrator.models", "AutonomousRequest"),
    "CandidateArtifacts": ("rtb.orchestrator.models", "CandidateArtifacts"),
    "CandidateDriveInput": ("rtb.orchestrator.models", "CandidateDriveInput"),
    "OutcomeKind": ("rtb.orchestrator.models", "OutcomeKind"),
    "PipelineConfigs": ("rtb.orchestrator.models", "PipelineConfigs"),
    "PipelineOutcome": ("rtb.orchestrator.models", "PipelineOutcome"),
    "RetryPolicy": ("rtb.orchestrator.models", "RetryPolicy"),
    "TesterDeps": ("rtb.orchestrator.models", "TesterDeps"),
    "default_oos_criterion": ("rtb.orchestrator.models", "default_oos_criterion"),
}

__all__ = list(_EXPORTS)


def __getattr__(name: str) -> object:
    try:
        module_name, attribute = _EXPORTS[name]
    except KeyError as error:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from error
    value = getattr(import_module(module_name), attribute)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
