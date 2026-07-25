"""Public re-exports for `rtb.flow` — the strategy-design contract +
pure semantic validator (Slice 1), the open-generation + bounded
repair loop + static validator, validation B (Slice 2), and the
diagnostic-log parser + semantic verdict lattice + traceability +
SEMANTIC loop stage (Slice 3), change `rtb-flow-generation-front`.

NO MQL5 trade symbol exists anywhere in this package (STRUCTURALLY
enforced by `backend/tests/test_permissions.py`'s whole-tree source
scan, which walks all of `backend/src/rtb`) — the audited kernel these
contracts are the counterpart to lives OUTSIDE `src/rtb`, under
`backend/mql5/kernel/` (see `backend/tests/test_flow_kernel_layout.py`).
"""

from __future__ import annotations

from rtb.flow.adapters import make_real_compile_fn, make_real_diagnostic_fn, make_real_smoke_fn
from rtb.flow.authoring import (
    AuthoringWorkspace,
    list_project_files,
    read_project_file,
    register_strategy_design,
    write_project_file,
)
from rtb.flow.deps import (
    CompileProjectFn,
    DiagnosticBacktestFn,
    GenerateMq5Fn,
    GenerationDeps,
    GenerationLimits,
    SmokeBacktestFn,
    SmokeReport,
)
from rtb.flow.diagnostics import (
    DiagnosticRecord,
    SignalDecision,
    SignalEvalRecord,
    extract_signal_evals,
    parse_diagnostic_log,
)
from rtb.flow.errors import (
    AuthoringError,
    CapabilityPolicyError,
    ContradictionError,
    DesignRegistrationError,
    DesignValidationError,
    DiagnosticParseError,
    FlowError,
    GenerationConfigError,
    GenerationError,
    GenerationNotSuccessfulError,
    KernelIntegrityError,
    MintingError,
    ParameterBoundsError,
    ParameterPolicyError,
    ProjectFileNotFoundError,
    ProjectLayoutError,
    StrategyDesignBindingError,
    WorkspacePathError,
)
from rtb.flow.generation import (
    DEFAULT_KERNEL_ROOT,
    DEFAULT_WORKSPACE_ROOT,
    GenerationOutcomeKind,
    GenerationResult,
    GenerationStage,
    StageFeedback,
    run_generation_loop,
    scaffold_project,
)
from rtb.flow.minting import mint_generated_candidate, record_generation_failure
from rtb.flow.models import (
    AcceptanceExample,
    CapabilityDefinition,
    CapabilityTier,
    Direction,
    EvaluationTiming,
    ExecutionSettings,
    MarketSpec,
    ParameterDefinition,
    ParameterType,
    PositionSizing,
    PositionSizingMode,
    SignalSpec,
    StrategyDesign,
    StrategyRequest,
    TraceabilityEntry,
)
from rtb.flow.semantics import (
    ExampleVerdict,
    SemanticEvaluation,
    SemanticOutcome,
    evaluate_semantics,
)
from rtb.flow.staticcheck import (
    StaticCheckCode,
    StaticCheckReport,
    StaticFinding,
    StaticSeverity,
    run_static_checks,
)
from rtb.flow.traceability import build_traceability_entries, write_traceability
from rtb.flow.validator import (
    MAX_OPTIMIZABLE_PARAMETERS,
    MAX_PARAMETERS,
    MAX_TOTAL_GRID_COMBINATIONS,
    RESERVED_INPUT_NAMES,
    validate_strategy_design,
)

__all__ = [
    "DEFAULT_KERNEL_ROOT",
    "DEFAULT_WORKSPACE_ROOT",
    "MAX_OPTIMIZABLE_PARAMETERS",
    "MAX_PARAMETERS",
    "MAX_TOTAL_GRID_COMBINATIONS",
    "RESERVED_INPUT_NAMES",
    "AcceptanceExample",
    "AuthoringError",
    "AuthoringWorkspace",
    "CapabilityDefinition",
    "CapabilityPolicyError",
    "CapabilityTier",
    "CompileProjectFn",
    "ContradictionError",
    "DesignRegistrationError",
    "DesignValidationError",
    "DiagnosticBacktestFn",
    "DiagnosticParseError",
    "DiagnosticRecord",
    "Direction",
    "EvaluationTiming",
    "ExampleVerdict",
    "ExecutionSettings",
    "FlowError",
    "GenerateMq5Fn",
    "GenerationConfigError",
    "GenerationDeps",
    "GenerationError",
    "GenerationLimits",
    "GenerationNotSuccessfulError",
    "GenerationOutcomeKind",
    "GenerationResult",
    "GenerationStage",
    "KernelIntegrityError",
    "MarketSpec",
    "MintingError",
    "ParameterBoundsError",
    "ParameterDefinition",
    "ParameterPolicyError",
    "ParameterType",
    "PositionSizing",
    "PositionSizingMode",
    "ProjectFileNotFoundError",
    "ProjectLayoutError",
    "SemanticEvaluation",
    "SemanticOutcome",
    "SignalDecision",
    "SignalEvalRecord",
    "SignalSpec",
    "SmokeBacktestFn",
    "SmokeReport",
    "StageFeedback",
    "scaffold_project",
    "StaticCheckCode",
    "StaticCheckReport",
    "StaticFinding",
    "StaticSeverity",
    "StrategyDesign",
    "StrategyDesignBindingError",
    "StrategyRequest",
    "TraceabilityEntry",
    "WorkspacePathError",
    "build_traceability_entries",
    "evaluate_semantics",
    "extract_signal_evals",
    "list_project_files",
    "make_real_compile_fn",
    "make_real_diagnostic_fn",
    "make_real_smoke_fn",
    "mint_generated_candidate",
    "parse_diagnostic_log",
    "read_project_file",
    "record_generation_failure",
    "register_strategy_design",
    "run_generation_loop",
    "run_static_checks",
    "validate_strategy_design",
    "write_project_file",
    "write_traceability",
]
