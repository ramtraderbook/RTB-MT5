"""Typed errors for `rtb.flow` — the pure, no-IO strategy-design
contract validator's own error hierarchy (change
`rtb-flow-generation-front`, Slice 1).

Mirrors `rtb.campaign.errors`'s discipline: `rtb.flow` never raises or
catches an `rtb.campaign`/`rtb.storage` exception type as part of its
own control flow, so the design contract and its validator stay
testable and reasoned about independently of the candidate state
machine and the storage layer.

- `ContradictionError`: raised by `validate_strategy_design()` when a
  `StrategyDesign`'s `risk` (position-sizing) mode is internally
  contradictory at the design level — defense-in-depth over
  `PositionSizing`'s own pydantic cross-field validator (design §
  "Validator", rule 1).
- `ParameterBoundsError`: raised when a `ParameterDefinition`'s numeric
  bounds are invalid — non-positive `step`, `minimum >= maximum`, or
  `default` outside `[minimum, maximum]` (design § "Validator", rule 2).
- `ParameterPolicyError`: raised for parameter-declaration POLICY
  violations that are not bounds violations — duplicate
  (case-insensitive) names, a name colliding with a kernel-reserved
  `Inp*` input, an `optimizable` parameter whose range yields exactly
  one value, or a declared/optimizable-parameter-count/grid-combination
  cap exceeded (design § "Validator", rules 3-4).
- `CapabilityPolicyError`: raised when a `StrategyDesign`'s
  `required_capabilities` declares a `tier == sensitive` capability
  (fail-closed security policy — DLLs/WebRequest/external
  processes/credentials) or a duplicate capability name (design §
  "Validator", rule 5).

Pydantic's own `ValidationError` remains the SHAPE/type layer's error —
`validate_strategy_design()` never raises it; it only ever raises one of
the four typed errors below, in first-violation-wins order.
"""

from __future__ import annotations

__all__ = [
    "CapabilityPolicyError",
    "ContradictionError",
    "DesignValidationError",
    "FlowError",
    "ParameterBoundsError",
    "ParameterPolicyError",
]


class FlowError(Exception):
    """Base class for every typed error raised by `rtb.flow`."""


class DesignValidationError(FlowError):
    """Base class for every semantic-policy violation
    `validate_strategy_design()` raises against an otherwise
    shape-valid `StrategyDesign`."""


class ContradictionError(DesignValidationError):
    """The design's `risk` (position-sizing) mode is internally
    contradictory — defense-in-depth re-check over `PositionSizing`'s
    own pydantic model validator."""


class ParameterBoundsError(DesignValidationError):
    """A `ParameterDefinition`'s numeric bounds are invalid:
    non-positive `step`, `minimum >= maximum`, or `default` outside
    `[minimum, maximum]`."""


class ParameterPolicyError(DesignValidationError):
    """A parameter-declaration POLICY violation: duplicate
    (case-insensitive) name, a name colliding with a kernel-reserved
    `Inp*` input, an unoptimizable `optimizable` range (exactly one
    value), or a declared-count/optimizable-count/grid-combination cap
    exceeded."""


class CapabilityPolicyError(DesignValidationError):
    """A `sensitive`-tier capability was declared (rejected fail-closed
    by security policy), or `required_capabilities` contains a
    duplicate capability name."""
