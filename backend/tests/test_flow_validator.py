"""Tests for `rtb.flow.validator` (change `rtb-flow-generation-front`,
Slice 1, task 3.2).

Covers design § "Testing Strategy", `test_flow_validator.py` row: each
rule raises its exact typed error in first-violation-wins order;
boundary cases (`default==min/max`, cap and cap+1); `Fraction`
grid-count vs float-drift case (min=0, max=0.3, step=0.1 -> 4 values).
"""

from __future__ import annotations

import pytest

from rtb.flow.errors import (
    CapabilityPolicyError,
    ContradictionError,
    ParameterBoundsError,
    ParameterPolicyError,
)
from rtb.flow.models import (
    AcceptanceExample,
    CapabilityDefinition,
    CapabilityTier,
    EvaluationTiming,
    ExecutionSettings,
    MarketSpec,
    ParameterDefinition,
    ParameterType,
    PositionSizing,
    PositionSizingMode,
    SignalSpec,
    StrategyDesign,
)
from rtb.flow.validator import (
    MAX_OPTIMIZABLE_PARAMETERS,
    MAX_PARAMETERS,
    MAX_TOTAL_GRID_COMBINATIONS,
    RESERVED_INPUT_NAMES,
    _axis_value_count,
    validate_strategy_design,
)


def _parameter(name: str = "InpRsiPeriod", **overrides: object) -> ParameterDefinition:
    fields: dict[str, object] = dict(
        name=name,
        type=ParameterType.INT,
        default=14,
        minimum=5,
        maximum=30,
        step=1,
        optimizable=True,
    )
    fields.update(overrides)
    return ParameterDefinition(**fields)


def _design(
    *,
    risk: PositionSizing | None = None,
    parameters: tuple[ParameterDefinition, ...] = (),
    required_capabilities: tuple[CapabilityDefinition, ...] = (),
) -> StrategyDesign:
    """Builds a `StrategyDesign` through ordinary (validating)
    construction. `risk` here MUST already be a model-valid
    `PositionSizing` -- pydantic v2 revalidates nested model-typed
    field values by default, so an invalid `risk` raises here rather
    than reaching `validate_strategy_design()`. Use
    `_design_with_raw_risk()` below to bypass that and exercise the
    design-level `_check_contradiction()` guard directly against a
    genuinely-contradictory `risk`."""
    return StrategyDesign(
        schema_version=1,
        strategy_id="rsi-cross-01",
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        behavior="Buys on RSI oversold cross.",
        signals=SignalSpec(entry_description="RSI(14) < 30", exit_description="RSI(14) > 70"),
        risk=risk
        if risk is not None
        else PositionSizing(mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=100.0),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1),
        required_capabilities=required_capabilities
        or (CapabilityDefinition(name="iRSI", tier=CapabilityTier.NATIVE, rationale="indicator"),),
        parameters=parameters or (_parameter(),),
        assumptions=("spread < 2 pips",),
        acceptance_examples=(
            AcceptanceExample(
                example_id="ex1", given="RSI drops below 30", expect="opens long"
            ),
        ),
    )


def _design_with_raw_risk(
    risk: PositionSizing, **overrides: object
) -> StrategyDesign:
    """Builds a valid `StrategyDesign` then splices in `risk` via
    `model_copy(update=...)`, which -- unlike ordinary construction --
    never re-runs validators. This is the only way to exercise
    `_check_contradiction()`'s own raise paths against a genuinely-
    contradictory `PositionSizing` (built via `PositionSizing.
    model_construct()`, itself bypassing `PositionSizing`'s own
    cross-field validator), proving the design-level defense-in-depth
    guard independently of the model layer it mirrors."""
    design = _design(**overrides)
    return design.model_copy(update={"risk": risk})


class TestValidDesignPasses:
    def test_valid_design_returns_none(self) -> None:
        assert validate_strategy_design(_design()) is None


class TestRule1Contradiction:
    """`PositionSizing`'s own pydantic cross-field validator already
    rejects every one of these contradictions at ordinary construction
    time -- `_check_contradiction()` is DEFENSE-IN-DEPTH over that same
    guard (design § "Validator", rule 1). `PositionSizing.model_construct()`
    bypasses field/model validators entirely, which is the only way to
    build a genuinely-contradictory instance to prove the design-level
    guard independently fires the SAME rule (e.g. against a design
    object round-tripped from a legacy/untrusted source that never went
    through the model validator)."""

    def test_fixed_cash_risk_without_risk_per_trade_raises(self) -> None:
        risk = PositionSizing.model_construct(
            mode=PositionSizingMode.FIXED_CASH_RISK,
            risk_per_trade=None,
            fixed_lot=None,
            min_lot=None,
            max_lot=None,
        )
        with pytest.raises(ContradictionError, match="risk_per_trade > 0"):
            validate_strategy_design(_design_with_raw_risk(risk))

    def test_fixed_cash_risk_with_non_positive_risk_per_trade_raises(self) -> None:
        risk = PositionSizing.model_construct(
            mode=PositionSizingMode.FIXED_CASH_RISK,
            risk_per_trade=0.0,
            fixed_lot=None,
            min_lot=None,
            max_lot=None,
        )
        with pytest.raises(ContradictionError, match="risk_per_trade > 0"):
            validate_strategy_design(_design_with_raw_risk(risk))

    def test_fixed_cash_risk_also_declaring_fixed_lot_raises(self) -> None:
        risk = PositionSizing.model_construct(
            mode=PositionSizingMode.FIXED_CASH_RISK,
            risk_per_trade=100.0,
            fixed_lot=0.1,
            min_lot=None,
            max_lot=None,
        )
        with pytest.raises(ContradictionError, match="must not also declare fixed_lot"):
            validate_strategy_design(_design_with_raw_risk(risk))

    def test_fixed_lot_without_fixed_lot_value_raises(self) -> None:
        risk = PositionSizing.model_construct(
            mode=PositionSizingMode.FIXED_LOT,
            risk_per_trade=None,
            fixed_lot=None,
            min_lot=None,
            max_lot=None,
        )
        with pytest.raises(ContradictionError, match="fixed_lot > 0"):
            validate_strategy_design(_design_with_raw_risk(risk))

    def test_fixed_lot_also_declaring_risk_per_trade_raises(self) -> None:
        risk = PositionSizing.model_construct(
            mode=PositionSizingMode.FIXED_LOT,
            risk_per_trade=100.0,
            fixed_lot=0.1,
            min_lot=None,
            max_lot=None,
        )
        with pytest.raises(ContradictionError, match="must not also declare risk_per_trade"):
            validate_strategy_design(_design_with_raw_risk(risk))

    def test_min_lot_exceeding_max_lot_raises(self) -> None:
        risk = PositionSizing.model_construct(
            mode=PositionSizingMode.FIXED_LOT,
            risk_per_trade=None,
            fixed_lot=0.1,
            min_lot=1.0,
            max_lot=0.5,
        )
        with pytest.raises(ContradictionError, match="must be <= risk.max_lot"):
            validate_strategy_design(_design_with_raw_risk(risk))

    def test_fixed_lot_above_max_lot_raises(self) -> None:
        """`fixed_lot` outside its own declared `min_lot`/`max_lot`
        clamp is a design-level contradiction (Judgment Day audit
        finding 6) -- `PositionSizing`'s own model validator doesn't
        cross-check `fixed_lot` against `min_lot`/`max_lot`, so this
        reaches `_check_contradiction()` via ordinary construction."""
        risk = PositionSizing(
            mode=PositionSizingMode.FIXED_LOT, fixed_lot=5.0, max_lot=1.0
        )
        with pytest.raises(ContradictionError, match="fixed_lot"):
            validate_strategy_design(_design(risk=risk))

    def test_fixed_lot_below_min_lot_raises(self) -> None:
        risk = PositionSizing(
            mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1, min_lot=0.5
        )
        with pytest.raises(ContradictionError, match="fixed_lot"):
            validate_strategy_design(_design(risk=risk))

    def test_fixed_lot_within_min_max_lot_passes(self) -> None:
        risk = PositionSizing(
            mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.5, min_lot=0.1, max_lot=1.0
        )
        assert validate_strategy_design(_design(risk=risk)) is None

    def test_valid_risk_passes(self) -> None:
        risk = PositionSizing(mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=100.0)
        assert validate_strategy_design(_design_with_raw_risk(risk)) is None


class TestRule2Bounds:
    def test_non_positive_step_raises(self) -> None:
        design = _design(parameters=(_parameter(step=0),))
        with pytest.raises(ParameterBoundsError):
            validate_strategy_design(design)

    def test_minimum_not_less_than_maximum_raises(self) -> None:
        design = _design(parameters=(_parameter(minimum=30, maximum=30),))
        with pytest.raises(ParameterBoundsError):
            validate_strategy_design(design)

    def test_default_below_minimum_raises(self) -> None:
        design = _design(parameters=(_parameter(default=4, minimum=5, maximum=30),))
        with pytest.raises(ParameterBoundsError):
            validate_strategy_design(design)

    def test_default_above_maximum_raises(self) -> None:
        design = _design(parameters=(_parameter(default=31, minimum=5, maximum=30),))
        with pytest.raises(ParameterBoundsError):
            validate_strategy_design(design)

    def test_default_equal_minimum_passes(self) -> None:
        design = _design(parameters=(_parameter(default=5, minimum=5, maximum=30),))
        assert validate_strategy_design(design) is None

    def test_default_equal_maximum_passes(self) -> None:
        design = _design(parameters=(_parameter(default=30, minimum=5, maximum=30),))
        assert validate_strategy_design(design) is None


class TestRule3Redundancy:
    def test_duplicate_names_case_insensitive_raises(self) -> None:
        design = _design(
            parameters=(
                _parameter(name="InpRsiPeriod"),
                _parameter(name="inprsiperiod", optimizable=False),
            )
        )
        with pytest.raises(ParameterPolicyError, match="collides case-insensitively"):
            validate_strategy_design(design)

    @pytest.mark.parametrize("reserved_name", sorted(RESERVED_INPUT_NAMES))
    def test_reserved_input_name_collision_raises(self, reserved_name: str) -> None:
        design = _design(parameters=(_parameter(name=reserved_name),))
        with pytest.raises(ParameterPolicyError, match="kernel-reserved"):
            validate_strategy_design(design)

    def test_reserved_input_name_collision_is_case_insensitive(self) -> None:
        """`inpMagicNumber` (mismatched casing from the exact reserved
        `InpMagicNumber`) must still collide -- rule 3 compares reserved
        names case-insensitively, mirroring the sibling duplicate-name
        rule (Judgment Day audit finding 5)."""
        design = _design(parameters=(_parameter(name="inpMagicNumber"),))
        with pytest.raises(ParameterPolicyError, match="kernel-reserved"):
            validate_strategy_design(design)

    def test_reserved_input_name_collision_is_case_insensitive_fixed_lot(self) -> None:
        design = _design(parameters=(_parameter(name="inpFixedLot"),))
        with pytest.raises(ParameterPolicyError, match="kernel-reserved"):
            validate_strategy_design(design)

    def test_unoptimizable_range_raises(self) -> None:
        design = _design(
            parameters=(
                _parameter(
                    type=ParameterType.DOUBLE,
                    default=5,
                    minimum=5,
                    maximum=5.999,
                    step=1,
                    optimizable=True,
                ),
            )
        )
        with pytest.raises(ParameterPolicyError, match="unoptimizable range"):
            validate_strategy_design(design)

    def test_non_optimizable_single_value_range_is_allowed(self) -> None:
        design = _design(
            parameters=(
                _parameter(
                    type=ParameterType.DOUBLE,
                    default=5,
                    minimum=5,
                    maximum=5.999,
                    step=1,
                    optimizable=False,
                ),
            )
        )
        assert validate_strategy_design(design) is None


class TestRule4Caps:
    def test_max_parameters_cap_passes_at_exactly_the_cap(self) -> None:
        parameters = tuple(
            _parameter(name=f"InpParam{i}", optimizable=False) for i in range(MAX_PARAMETERS)
        )
        design = _design(parameters=parameters)
        assert validate_strategy_design(design) is None

    def test_max_parameters_cap_plus_one_raises(self) -> None:
        parameters = tuple(
            _parameter(name=f"InpParam{i}", optimizable=False)
            for i in range(MAX_PARAMETERS + 1)
        )
        design = _design(parameters=parameters)
        with pytest.raises(ParameterPolicyError, match="MAX_PARAMETERS"):
            validate_strategy_design(design)

    def test_max_optimizable_parameters_passes_at_exactly_the_cap(self) -> None:
        parameters = tuple(
            _parameter(
                name=f"InpOptim{i}", default=0, minimum=0, maximum=1, step=1, optimizable=True
            )
            for i in range(MAX_OPTIMIZABLE_PARAMETERS)
        )
        design = _design(parameters=parameters)
        assert validate_strategy_design(design) is None

    def test_max_optimizable_parameters_plus_one_raises(self) -> None:
        parameters = tuple(
            _parameter(
                name=f"InpOptim{i}", default=0, minimum=0, maximum=1, step=1, optimizable=True
            )
            for i in range(MAX_OPTIMIZABLE_PARAMETERS + 1)
        )
        design = _design(parameters=parameters)
        with pytest.raises(ParameterPolicyError, match="MAX_OPTIMIZABLE_PARAMETERS"):
            validate_strategy_design(design)

    def test_grid_combinations_at_exactly_the_cap_passes(self) -> None:
        # 1 optimizable parameter with exactly MAX_TOTAL_GRID_COMBINATIONS
        # values: minimum=0, step=1, maximum=(MAX_TOTAL_GRID_COMBINATIONS-1).
        parameter = _parameter(
            name="InpOptim0",
            minimum=0,
            maximum=MAX_TOTAL_GRID_COMBINATIONS - 1,
            step=1,
            optimizable=True,
        )
        assert _axis_value_count(parameter) == MAX_TOTAL_GRID_COMBINATIONS
        design = _design(parameters=(parameter,))
        assert validate_strategy_design(design) is None

    def test_grid_combinations_cap_plus_one_raises(self) -> None:
        parameter = _parameter(
            name="InpOptim0",
            minimum=0,
            maximum=MAX_TOTAL_GRID_COMBINATIONS,
            step=1,
            optimizable=True,
        )
        assert _axis_value_count(parameter) == MAX_TOTAL_GRID_COMBINATIONS + 1
        design = _design(parameters=(parameter,))
        with pytest.raises(ParameterPolicyError, match="MAX_TOTAL_GRID_COMBINATIONS"):
            validate_strategy_design(design)

    def test_multi_axis_grid_combinations_over_cap_raises_on_product(self) -> None:
        """Three optimizable parameters, each individually well under
        `MAX_TOTAL_GRID_COMBINATIONS` (22 values each), whose PRODUCT
        (22**3 == 10648) exceeds the cap -- proves `_check_caps()`'s
        running-product short-circuit actually multiplies across axes
        rather than only ever checking a single axis (Judgment Day
        audit finding 7)."""
        parameters = tuple(
            _parameter(name=f"InpOptim{i}", minimum=0, maximum=21, step=1, optimizable=True)
            for i in range(3)
        )
        for parameter in parameters:
            assert _axis_value_count(parameter) == 22
        assert 22**3 > MAX_TOTAL_GRID_COMBINATIONS
        design = _design(parameters=parameters)
        with pytest.raises(ParameterPolicyError, match="MAX_TOTAL_GRID_COMBINATIONS"):
            validate_strategy_design(design)

    def test_fraction_based_count_avoids_float_drift(self) -> None:
        parameter = _parameter(
            name="InpFrac",
            type=ParameterType.DOUBLE,
            default=0.0,
            minimum=0.0,
            maximum=0.3,
            step=0.1,
            optimizable=True,
        )
        assert _axis_value_count(parameter) == 4


class TestRule5Capabilities:
    def test_sensitive_capability_rejected(self) -> None:
        design = _design(
            required_capabilities=(
                CapabilityDefinition(
                    name="WebRequest", tier=CapabilityTier.SENSITIVE, rationale="http call"
                ),
            )
        )
        with pytest.raises(CapabilityPolicyError, match="sensitive"):
            validate_strategy_design(design)

    def test_duplicate_capability_name_rejected(self) -> None:
        design = _design(
            required_capabilities=(
                CapabilityDefinition(name="iRSI", tier=CapabilityTier.NATIVE, rationale="a"),
                CapabilityDefinition(name="iRSI", tier=CapabilityTier.AUDITED, rationale="b"),
            )
        )
        with pytest.raises(CapabilityPolicyError, match="declared more than once"):
            validate_strategy_design(design)

    @pytest.mark.parametrize(
        "tier", [CapabilityTier.AUDITED, CapabilityTier.NATIVE, CapabilityTier.CUSTOM]
    )
    def test_non_sensitive_tiers_are_accepted(self, tier: CapabilityTier) -> None:
        design = _design(
            required_capabilities=(
                CapabilityDefinition(name="iRSI", tier=tier, rationale="indicator"),
            )
        )
        assert validate_strategy_design(design) is None


class TestFirstViolationWinsOrder:
    def test_bounds_violation_wins_over_redundancy_violation(self) -> None:
        """A parameter with BOTH an invalid bound (rule 2) and a
        reserved-name collision (rule 3) must raise the bounds error --
        rule 2 runs before rule 3."""
        design = _design(
            parameters=(
                ParameterDefinition(
                    name="InpMagicNumber",  # reserved (rule 3)
                    type=ParameterType.INT,
                    default=1,
                    minimum=5,  # minimum >= maximum (rule 2 violation)
                    maximum=5,
                    step=1,
                    optimizable=False,
                ),
            )
        )
        with pytest.raises(ParameterBoundsError):
            validate_strategy_design(design)

    def test_contradiction_wins_over_bounds_violation(self) -> None:
        """rule 1 (contradiction) runs before rule 2 (bounds) -- an
        invalid `risk` alongside an invalid parameter bound must raise
        `ContradictionError`, not `ParameterBoundsError`."""
        risk = PositionSizing.model_construct(
            mode=PositionSizingMode.FIXED_CASH_RISK,
            risk_per_trade=None,
            fixed_lot=None,
            min_lot=None,
            max_lot=None,
        )
        design = _design_with_raw_risk(risk, parameters=(_parameter(step=0),))
        with pytest.raises(ContradictionError):
            validate_strategy_design(design)

    def test_redundancy_violation_wins_over_caps_violation(self) -> None:
        """rule 3 (redundancy) runs before rule 4 (caps) -- a duplicate
        name alongside an over-cap parameter count must raise the
        redundancy error, not the caps error."""
        parameters = tuple(
            _parameter(name=f"InpParam{i}", optimizable=False)
            for i in range(MAX_PARAMETERS + 1)
        )
        # Force a duplicate at the front of the declaration order.
        parameters = (_parameter(name="InpParam0", optimizable=False),) + parameters
        design = _design(parameters=parameters)
        with pytest.raises(ParameterPolicyError, match="collides case-insensitively"):
            validate_strategy_design(design)

    def test_caps_violation_wins_over_capability_violation(self) -> None:
        """rule 4 (caps) runs before rule 5 (capabilities) -- an
        over-cap parameter count alongside a sensitive capability must
        raise the caps error, not the capability error."""
        parameters = tuple(
            _parameter(name=f"InpParam{i}", optimizable=False)
            for i in range(MAX_PARAMETERS + 1)
        )
        design = _design(
            parameters=parameters,
            required_capabilities=(
                CapabilityDefinition(
                    name="WebRequest", tier=CapabilityTier.SENSITIVE, rationale="http call"
                ),
            ),
        )
        with pytest.raises(ParameterPolicyError, match="MAX_PARAMETERS"):
            validate_strategy_design(design)
