"""Public re-exports for `rtb.flow` — the strategy-design contract +
pure semantic validator (change `rtb-flow-generation-front`, Slice 1).

NO MQL5 trade symbol exists anywhere in this package (STRUCTURALLY
enforced by `backend/tests/test_permissions.py`'s whole-tree source
scan, which walks all of `backend/src/rtb`) — the audited kernel these
contracts are the counterpart to lives OUTSIDE `src/rtb`, under
`backend/mql5/kernel/` (see `backend/tests/test_flow_kernel_layout.py`).
"""

from __future__ import annotations

from rtb.flow.errors import (
    CapabilityPolicyError,
    ContradictionError,
    DesignValidationError,
    FlowError,
    ParameterBoundsError,
    ParameterPolicyError,
)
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
from rtb.flow.validator import (
    MAX_OPTIMIZABLE_PARAMETERS,
    MAX_PARAMETERS,
    MAX_TOTAL_GRID_COMBINATIONS,
    RESERVED_INPUT_NAMES,
    validate_strategy_design,
)

__all__ = [
    "MAX_OPTIMIZABLE_PARAMETERS",
    "MAX_PARAMETERS",
    "MAX_TOTAL_GRID_COMBINATIONS",
    "RESERVED_INPUT_NAMES",
    "AcceptanceExample",
    "CapabilityDefinition",
    "CapabilityPolicyError",
    "CapabilityTier",
    "ContradictionError",
    "DesignValidationError",
    "Direction",
    "EvaluationTiming",
    "ExecutionSettings",
    "FlowError",
    "MarketSpec",
    "ParameterBoundsError",
    "ParameterDefinition",
    "ParameterPolicyError",
    "ParameterType",
    "PositionSizing",
    "PositionSizingMode",
    "SignalSpec",
    "StrategyDesign",
    "StrategyRequest",
    "TraceabilityEntry",
    "validate_strategy_design",
]
