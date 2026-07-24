"""Pure, no-IO semantic-policy validator for `StrategyDesign` (change
`rtb-flow-generation-front`, Slice 1).

`validate_strategy_design()` enforces SEMANTIC policy pydantic's own
shape/type validation cannot express — deterministic, first-violation-
wins order (mirrors `rtb.campaign.limits.first_violated_limit()`'s
purity discipline): no IO, no clock, no randomness; identical input
always yields the identical outcome (return `None`, or raise the SAME
typed error).

Rule order (design § "Validator (`validator.py`) — rules and caps"):

1. Contradictions (`ContradictionError`) — defense-in-depth re-check of
   the position-sizing mode, over `PositionSizing`'s own pydantic
   cross-field validator.
2. Bounds (`ParameterBoundsError`) — per parameter, in declared order:
   `step > 0`, `minimum < maximum`, `minimum <= default <= maximum`.
3. Redundancy (`ParameterPolicyError`) — one forward pass over
   `parameters` (declared order): duplicate (case-insensitive) names;
   names colliding with a kernel-reserved `Inp*` input; an
   `optimizable` parameter whose range yields exactly one value
   (unoptimizable range = redundant declaration).
4. Caps (`ParameterPolicyError`) — `MAX_PARAMETERS` (total declared
   count), `MAX_OPTIMIZABLE_PARAMETERS` (`optimizable=True` count),
   `MAX_TOTAL_GRID_COMBINATIONS` (product over optimizable parameters
   of per-axis value counts, computed with `fractions.Fraction` so a
   float `step`'s platform-dependent rounding can never change the
   count — overflow-safe, short-circuits the moment the running
   product exceeds the cap).
5. Capabilities (`CapabilityPolicyError`) — `tier == sensitive`
   rejected fail-closed (DLLs/WebRequest/external processes/
   credentials); duplicate capability names rejected.

Non-goal (Slice 1, documented): `evaluate_on == tick` combined with
prose acceptance examples that reference closed-bar semantics is NOT
detected here — that requires Slice 3's semantic-evidence layer.
"""

from __future__ import annotations

from fractions import Fraction

from rtb.flow.errors import (
    CapabilityPolicyError,
    ContradictionError,
    ParameterBoundsError,
    ParameterPolicyError,
)
from rtb.flow.models import (
    CapabilityTier,
    ParameterDefinition,
    PositionSizingMode,
    StrategyDesign,
)

__all__ = [
    "MAX_OPTIMIZABLE_PARAMETERS",
    "MAX_PARAMETERS",
    "MAX_TOTAL_GRID_COMBINATIONS",
    "RESERVED_INPUT_NAMES",
    "validate_strategy_design",
]

MAX_PARAMETERS = 16
"""Total declared-parameter ceiling (design § "Validator", cap 4a) --
generous but bounded; mirrors the campaign `max_parameter_count`
discipline without a DB read."""

MAX_OPTIMIZABLE_PARAMETERS = 8
"""`optimizable=True` parameter ceiling (design § "Validator", cap 4b)
-- sensitivity (OAT) and walk-forward re-optimization cost grow with
axis count; 8 keeps downstream Phase-5/9b engines tractable."""

MAX_TOTAL_GRID_COMBINATIONS = 10_000
"""Product-over-optimizable-axes value-count ceiling (design §
"Validator", cap 4c) -- 100x `rtb.optimization.config.MAX_GRID_POINTS`
(100), leaving headroom for MT5's own genetic optimizer while staying
finite (AgentQuant lesson: an unbounded search space is overfitting
fuel)."""

RESERVED_INPUT_NAMES: frozenset[str] = frozenset(
    {"InpMagicNumber", "InpMaxPositions", "InpRiskPerTrade", "InpFixedLot", "InpDiagnosticMode"}
)
"""The kernel's own reserved `input` namespace (design § "Kernel public
interface contract") -- no `ParameterDefinition.name` may collide with
one of these, CASE-INSENSITIVELY (MQL5 identifiers are case-sensitive at
compile time, but a near-miss casing still shadows operator intent
identically to the sibling case-insensitive duplicate-name rule; design
§ "Validator", rule 3)."""

_RESERVED_INPUT_NAMES_LOWER: frozenset[str] = frozenset(
    name.lower() for name in RESERVED_INPUT_NAMES
)


def _check_contradiction(design: StrategyDesign) -> None:
    """Rule 1: defense-in-depth re-check of `design.risk`'s sizing
    mode, over `PositionSizing`'s own pydantic cross-field validator.
    The general `min_lot <= max_lot` bound sanity-check runs BEFORE the
    mode-specific `fixed_lot` checks below, so a design with both a
    degenerate `min_lot`/`max_lot` pair AND a `fixed_lot` outside it
    raises the more fundamental bound violation first."""
    sizing = design.risk
    if (
        sizing.min_lot is not None
        and sizing.max_lot is not None
        and sizing.min_lot > sizing.max_lot
    ):
        raise ContradictionError(
            f"risk.min_lot ({sizing.min_lot!r}) must be <= risk.max_lot ({sizing.max_lot!r})"
        )
    if sizing.mode is PositionSizingMode.FIXED_CASH_RISK:
        if sizing.risk_per_trade is None or sizing.risk_per_trade <= 0:
            raise ContradictionError(
                "risk.mode == fixed_cash_risk requires risk_per_trade > 0"
            )
        if sizing.fixed_lot is not None:
            raise ContradictionError(
                "risk.mode == fixed_cash_risk must not also declare fixed_lot"
            )
    elif sizing.mode is PositionSizingMode.FIXED_LOT:
        if sizing.fixed_lot is None or sizing.fixed_lot <= 0:
            raise ContradictionError("risk.mode == fixed_lot requires fixed_lot > 0")
        if sizing.risk_per_trade is not None:
            raise ContradictionError(
                "risk.mode == fixed_lot must not also declare risk_per_trade"
            )
        if sizing.min_lot is not None and sizing.fixed_lot < sizing.min_lot:
            raise ContradictionError(
                f"risk.mode == fixed_lot: fixed_lot ({sizing.fixed_lot!r}) must be >= "
                f"min_lot ({sizing.min_lot!r})"
            )
        if sizing.max_lot is not None and sizing.fixed_lot > sizing.max_lot:
            raise ContradictionError(
                f"risk.mode == fixed_lot: fixed_lot ({sizing.fixed_lot!r}) must be <= "
                f"max_lot ({sizing.max_lot!r})"
            )


def _check_bounds(parameter: ParameterDefinition) -> None:
    """Rule 2, per parameter: `step > 0`, `minimum < maximum`,
    `minimum <= default <= maximum`."""
    if parameter.step <= 0:
        raise ParameterBoundsError(
            f"parameter {parameter.name!r}: step must be > 0, got {parameter.step!r}"
        )
    if parameter.minimum >= parameter.maximum:
        raise ParameterBoundsError(
            f"parameter {parameter.name!r}: minimum ({parameter.minimum!r}) must be < "
            f"maximum ({parameter.maximum!r})"
        )
    if not (parameter.minimum <= parameter.default <= parameter.maximum):
        raise ParameterBoundsError(
            f"parameter {parameter.name!r}: default ({parameter.default!r}) must be within "
            f"[minimum, maximum] = [{parameter.minimum!r}, {parameter.maximum!r}]"
        )


def _axis_value_count(parameter: ParameterDefinition) -> int:
    """Exact, drift-free axis value count (design § "Validator", cap
    4c): `floor((max - min) / step) + 1`, computed over
    `Fraction(str(x))` for every one of the three operands so a float
    `step` never introduces platform-dependent rounding drift into the
    combination count (e.g. `minimum=0, maximum=0.3, step=0.1` -> 4
    values, not a float-drift-corrupted count)."""
    span = Fraction(str(parameter.maximum)) - Fraction(str(parameter.minimum))
    step = Fraction(str(parameter.step))
    return int(span / step) + 1


def _check_redundancy(parameters: tuple[ParameterDefinition, ...]) -> None:
    """Rule 3: one forward pass, in declared order -- duplicate
    (case-insensitive) names; reserved-input-name collisions; an
    `optimizable` parameter whose range yields exactly one value."""
    seen_lower: dict[str, str] = {}
    for parameter in parameters:
        lowered = parameter.name.lower()
        if lowered in seen_lower:
            raise ParameterPolicyError(
                f"parameter name {parameter.name!r} collides case-insensitively with "
                f"already-declared {seen_lower[lowered]!r}"
            )
        seen_lower[lowered] = parameter.name

        if lowered in _RESERVED_INPUT_NAMES_LOWER:
            raise ParameterPolicyError(
                f"parameter name {parameter.name!r} collides with a kernel-reserved "
                f"input name ({sorted(RESERVED_INPUT_NAMES)!r})"
            )

        if parameter.optimizable:
            value_count = _axis_value_count(parameter)
            if value_count <= 1:
                raise ParameterPolicyError(
                    f"parameter {parameter.name!r} is optimizable but its range yields "
                    f"exactly {value_count} value(s) -- an unoptimizable range is a "
                    "redundant declaration"
                )


def _check_caps(parameters: tuple[ParameterDefinition, ...]) -> None:
    """Rule 4: `MAX_PARAMETERS`, `MAX_OPTIMIZABLE_PARAMETERS`,
    `MAX_TOTAL_GRID_COMBINATIONS` (overflow-safe, short-circuits once
    the running product exceeds the cap)."""
    if len(parameters) > MAX_PARAMETERS:
        raise ParameterPolicyError(
            f"design declares {len(parameters)} parameter(s), exceeding MAX_PARAMETERS "
            f"({MAX_PARAMETERS})"
        )

    optimizable = [parameter for parameter in parameters if parameter.optimizable]
    if len(optimizable) > MAX_OPTIMIZABLE_PARAMETERS:
        raise ParameterPolicyError(
            f"design declares {len(optimizable)} optimizable parameter(s), exceeding "
            f"MAX_OPTIMIZABLE_PARAMETERS ({MAX_OPTIMIZABLE_PARAMETERS})"
        )

    total_combinations = 1
    for parameter in optimizable:
        total_combinations *= _axis_value_count(parameter)
        if total_combinations > MAX_TOTAL_GRID_COMBINATIONS:
            raise ParameterPolicyError(
                f"design's optimizable parameters generate {total_combinations}+ grid "
                f"combinations, exceeding MAX_TOTAL_GRID_COMBINATIONS "
                f"({MAX_TOTAL_GRID_COMBINATIONS})"
            )


def _check_capabilities(design: StrategyDesign) -> None:
    """Rule 5: `tier == sensitive` rejected fail-closed; duplicate
    capability names rejected."""
    seen_names: set[str] = set()
    for capability in design.required_capabilities:
        if capability.tier is CapabilityTier.SENSITIVE:
            raise CapabilityPolicyError(
                f"capability {capability.name!r} declares tier=sensitive -- sensitive "
                "capabilities (DLLs/WebRequest/external processes/credentials) are "
                "rejected fail-closed"
            )
        if capability.name in seen_names:
            raise CapabilityPolicyError(
                f"capability name {capability.name!r} is declared more than once"
            )
        seen_names.add(capability.name)


def validate_strategy_design(design: StrategyDesign) -> None:
    """Enforce every semantic policy rule against `design`, in
    first-violation-wins order (rules 1-5, this module's own
    docstring). Pure: no IO, no clock, no randomness. Returns `None` if
    every rule passes; raises the first violated rule's typed error
    otherwise."""
    _check_contradiction(design)
    for parameter in design.parameters:
        _check_bounds(parameter)
    _check_redundancy(design.parameters)
    _check_caps(design.parameters)
    _check_capabilities(design)
