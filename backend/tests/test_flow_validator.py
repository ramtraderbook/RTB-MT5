"""Tests for `rtb.flow.validator` (change `rtb-flow-generation-front`,
Slice 1, task 3.2).

Covers design § "Testing Strategy", `test_flow_validator.py` row: each
rule raises its exact typed error in first-violation-wins order;
boundary cases (`default==min/max`, cap and cap+1); `Fraction`
grid-count vs float-drift case (min=0, max=0.3, step=0.1 -> 4 values).
"""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from rtb.flow.errors import (
    AcceptanceExamplePolicyError,
    CapabilityPolicyError,
    ContradictionError,
    DesignValidationError,
    DirectionDeclarationError,
    ParameterBoundsError,
    ParameterPolicyError,
)
from rtb.flow.models import (
    AcceptanceExample,
    CapabilityDefinition,
    CapabilityTier,
    ConditionScale,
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
)
from rtb.flow.validator import (
    MAX_OPTIMIZABLE_PARAMETERS,
    MAX_PARAMETERS,
    MAX_TOTAL_GRID_COMBINATIONS,
    RESERVED_INPUT_NAMES,
    _axis_value_count,
    validate_strategy_design,
    validate_strategy_design_for_registration,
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
    schema_version: int = 1,
    # DEFAULT `(Direction.LONG,)`, and that is a fact about THIS fixture
    # rather than a convenience: it is a LONG-ONLY strategy stated in its
    # own fields -- `behavior="Buys on RSI oversold cross."`, and the
    # single `acceptance_examples` entry below reads `expect="opens long"`.
    # Only because both say LONG may a design built from this fixture be
    # admitted as LONG. `None` stays accepted and is passed EXPLICITLY by
    # the historical/null read-back tests below: an absent declaration is
    # UNKNOWN (R2-B), never a direction this fixture may invent.
    declared_directions: tuple[Direction, ...] | None = (Direction.LONG,),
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
        schema_version=schema_version,
        strategy_id="rsi-cross-01",
        # Defaults to LONG because this fixture's own fields declare LONG
        # (see the parameter comment above). An explicit `None` still
        # builds the historical/undeclared shape (R2-B read-back safety),
        # and a test that needs SHORT or BOTH passes its own override
        # instead of inheriting this one.
        declared_directions=declared_directions,
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        behavior="Buys on RSI oversold cross.",
        signals=SignalSpec(entry_description="RSI(14) < 30", exit_description="RSI(14) > 70"),
        # B3 (cross-agent Judgment Day round 1, design.md § "B3",
        # tasks.md 2.2; R2-B, CRITICAL, design-round2.md § R2-B, moved
        # this rule OUT of the structural `validate_strategy_design()`
        # and into the admission-only `validate_strategy_design_for_
        # registration()` -- see `TestRiskEnvelopeDeclaredIsAdmissionOnly`
        # below): a `fixed_cash_risk` design registered fresh must
        # declare at least one of `min_lot`/`max_lot` -- this default
        # fallback keeps declaring one so every test in this module that
        # exercises the FULL registration path via `validate_strategy_
        # design_for_registration()` constructs a genuinely admissible
        # design rather than tripping B3 before the rule under test ever
        # gets a chance to run.
        risk=risk
        if risk is not None
        else PositionSizing(
            mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=100.0, max_lot=1.0
        ),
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
        # UPDATED for B3 (cross-agent Judgment Day round 1, design.md §
        # "B3", tasks.md 2.2): a `fixed_cash_risk` design must now
        # declare at least one of `min_lot`/`max_lot` -- this probe used
        # to omit both, which the new rule now (correctly) rejects; see
        # `TestRule1FixedCashRiskMustDeclareARiskEnvelope` below for the
        # dedicated coverage of that new rejection.
        risk = PositionSizing(
            mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=100.0, max_lot=1.0
        )
        assert validate_strategy_design(_design_with_raw_risk(risk)) is None


class TestFixedCashRiskMustDeclareARiskEnvelope:
    """B3 (cross-agent Judgment Day round 1, design.md § "B3", tasks.md
    2.2): `rtb.flow.semantics._check_risk_sizing` evaluates a
    `fixed_cash_risk` design's observed lots against `min_lot`/`max_lot`
    "wherever present". With NEITHER declared, the only rejection left
    is a negative lot -- ANY positive lot is then consistent with the
    declared policy, so the risk requirement is structurally
    unverifiable. `validate_strategy_design_for_registration()` rejects
    this at REGISTRATION time, naming the reason, rather than minting a
    candidate whose risk rule was never checked against anything.

    R2-B (CRITICAL, design-round2.md § R2-B) moved this rule OUT of
    `_check_contradiction()` (part of the shared, STRUCTURAL
    `validate_strategy_design()`) and into `validate_strategy_design_
    for_registration()` -- see `TestRiskEnvelopeDeclaredIsAdmissionOnly`
    below for the proof that the structural function alone no longer
    rejects this (the read-back-bricking bug this fixes)."""

    def test_neither_bound_declared_raises(self) -> None:
        risk = PositionSizing(mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=100.0)
        with pytest.raises(ContradictionError, match="must declare min_lot, max_lot, or both"):
            validate_strategy_design_for_registration(_design(risk=risk))

    def test_min_lot_alone_is_accepted(self) -> None:
        risk = PositionSizing(
            mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=100.0, min_lot=0.01
        )
        assert validate_strategy_design_for_registration(_design(risk=risk)) is None

    def test_max_lot_alone_is_accepted(self) -> None:
        risk = PositionSizing(
            mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=100.0, max_lot=1.0
        )
        assert validate_strategy_design_for_registration(_design(risk=risk)) is None

    def test_both_bounds_declared_is_accepted(self) -> None:
        risk = PositionSizing(
            mode=PositionSizingMode.FIXED_CASH_RISK,
            risk_per_trade=100.0,
            min_lot=0.01,
            max_lot=1.0,
        )
        assert validate_strategy_design_for_registration(_design(risk=risk)) is None

    def test_fixed_lot_mode_is_unaffected(self) -> None:
        """B3 is scoped to `fixed_cash_risk` only -- `fixed_lot` mode
        never relied on `min_lot`/`max_lot` to be verifiable (the
        declared `fixed_lot` value itself is what `_check_risk_sizing`
        checks against), so it must not be newly rejected for omitting
        them."""
        risk = PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10)
        assert validate_strategy_design_for_registration(_design(risk=risk)) is None


class TestRiskEnvelopeDeclaredIsAdmissionOnly:
    """R2-B (CRITICAL, design-round2.md § R2-B): the structural
    `validate_strategy_design()` -- the one `minting.py` calls
    DEFENSIVELY against a design freshly re-read from an already-
    registered, write-once `design_json` -- must NOT reject a
    `fixed_cash_risk` design with no declared `min_lot`/`max_lot`.
    Reproduced (round 1's actual defect): a grandfathered design of this
    exact shape survived compile/static/smoke, then failed at the very
    END of `freeze_and_mint()`, after a full diagnostic backtest had
    already been spent, because `minting.py`'s defensive re-check ran
    B3 too."""

    def test_structural_validate_does_not_reject_missing_risk_envelope(self) -> None:
        risk = PositionSizing(mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=100.0)
        assert validate_strategy_design(_design(risk=risk)) is None


class TestRule2Bounds:
    def test_non_positive_step_raises(self) -> None:
        design = _design(parameters=(_parameter(step=0),))
        with pytest.raises(ParameterBoundsError):
            validate_strategy_design(design)

    def test_minimum_not_less_than_maximum_raises(self) -> None:
        design = _design(parameters=(_parameter(minimum=30, maximum=30),))
        with pytest.raises(ParameterBoundsError):
            validate_strategy_design(design)

    def test_fixed_parameter_uses_equal_canonical_bounds(self) -> None:
        design = _design(parameters=(
            _parameter(default=30, minimum=30, maximum=30, optimizable=False),
        ))
        assert validate_strategy_design(design) is None

    def test_fixed_equal_bounds_must_equal_default(self) -> None:
        design = _design(parameters=(
            _parameter(default=29, minimum=30, maximum=30, optimizable=False),
        ))
        with pytest.raises(ParameterBoundsError, match="fixed value"):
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


def _design_with_acceptance_examples(
    examples: tuple[AcceptanceExample, ...], **overrides: object
) -> StrategyDesign:
    """Splices `examples` into an otherwise-valid `_design()` via
    `model_copy(update=...)` -- unlike ordinary construction, this never
    re-runs `StrategyDesign`'s own validators, which is irrelevant here
    (R2-B moved B1/B5 out of the shape layer entirely, so ordinary
    construction of an out-of-scale/contradictory example no longer
    raises), but mirrors this module's own `_design_with_raw_risk()`
    convention for splicing a field in after construction."""
    design = _design(**overrides)
    return design.model_copy(update={"acceptance_examples": examples})


class TestConditionToleranceCeiling:
    """B1 (cross-agent Judgment Day round 1, design.md § "B1 + B2") --
    ADMISSION policy, R2-B (CRITICAL, design-round2.md § R2-B): an
    explicit `condition_tolerances` value must not exceed a ceiling
    computed from that key's own DECLARED scale kind. Moved here from
    `models.py` (`test_flow_models.py`'s `TestAcceptanceExampleCondition
    ToleranceCeiling` now PINS that the shape layer no longer rejects
    any of this) so it gates FIRST registration only, never a read-back
    re-validation.

    RE-PINNED (change `rtb-flow-condition-scale-declaration`, audit
    finding R2-S2, CRITICAL, tasks.md 2.7-2.11): the flat 2% proportional
    factor this class used to pin is RETIRED -- it granted ~217 pips at
    FX scale, not the ~22 pips its own justification assumed. The
    ceiling is now keyed to the key's DECLARED `condition_scales` entry
    (undeclared fails closed to the strict `price`-grade ceiling)."""

    def test_undeclared_wide_tolerance_at_fx_scale_raises_r2_s2_regression(self) -> None:
        """Spec scenario "Undeclared wide explicit tolerance rejected at
        registration (R2-S2 regression)": `condition_tolerances=
        {"close": 0.02}` against `conditions={"close": 1.085}`, no
        `condition_scales` entry -- this is the EXACT vector R2-S2
        measured passing registration and then VERIFYING a bar 100 pips
        away."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"close": 1.085},
            expected_long_signal=True,
            condition_tolerances={"close": 0.02},
        )
        design = _design_with_acceptance_examples((example,))
        with pytest.raises(AcceptanceExamplePolicyError, match="must not exceed"):
            validate_strategy_design_for_registration(design)

    def test_declared_price_scale_still_enforces_the_strict_ceiling(self) -> None:
        """Spec scenario "Declared price scale still enforces strict
        ceiling": declaring `condition_scales={"close": "price"}` does
        NOT relax the ceiling -- `0.02` still exceeds the ~0.2% price
        ceiling (~0.00217, ~22 pips at 1.085)."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"close": 1.085},
            expected_long_signal=True,
            condition_tolerances={"close": 0.02},
            condition_scales={"close": ConditionScale.PRICE},
        )
        design = _design_with_acceptance_examples((example,), schema_version=2)
        with pytest.raises(AcceptanceExamplePolicyError, match="must not exceed"):
            validate_strategy_design_for_registration(design)

    def test_declared_percent_0_100_scale_within_ceiling_accepted(self) -> None:
        """Spec scenario "Declared indicator scale within ceiling
        accepted", RE-PINNED (change `rtb-flow-indicator-domain-
        declaration`, resolving Judgment Day escalated finding P0-1) onto
        the explicit-domain replacement: `condition_tolerances=
        {"rsi_14": 0.9}`, `condition_scales={"rsi_14": "percent_0_100"}`
        for `rsi_14=70.0` -- within the domain-derived 1.0 ceiling
        (`min(1.0, 70.0, 30.0) == 1.0`), the exact case spec scenario
        "Honest bounded-oscillator tolerance accepted" also pins."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi_14": 70.0},
            expected_long_signal=True,
            condition_tolerances={"rsi_14": 0.9},
            condition_scales={"rsi_14": ConditionScale.PERCENT_0_100},
        )
        design = _design_with_acceptance_examples((example,), schema_version=2)
        assert validate_strategy_design_for_registration(design) is None

    def test_value_exceeding_the_percent_0_100_ceiling_raises(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_long_signal=True,
            condition_tolerances={"rsi": 1.5},
            condition_scales={"rsi": ConditionScale.PERCENT_0_100},
        )
        design = _design_with_acceptance_examples((example,), schema_version=2)
        with pytest.raises(AcceptanceExamplePolicyError, match="must not exceed"):
            validate_strategy_design_for_registration(design)

    def test_value_exactly_at_the_percent_0_100_ceiling_is_accepted(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_long_signal=True,
            condition_tolerances={"rsi": 1.0},
            condition_scales={"rsi": ConditionScale.PERCENT_0_100},
        )
        design = _design_with_acceptance_examples((example,), schema_version=2)
        assert validate_strategy_design_for_registration(design) is None

    def test_zero_centered_scale_ceiling_is_point_one_near_zero(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"macd_diff": 0.0},
            expected_long_signal=True,
            condition_tolerances={"macd_diff": 0.1},
            condition_scales={"macd_diff": ConditionScale.ZERO_CENTERED},
        )
        design = _design_with_acceptance_examples((example,), schema_version=2)
        assert validate_strategy_design_for_registration(design) is None

    def test_zero_centered_scale_ceiling_rejects_above_point_one(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"macd_diff": 0.0},
            expected_long_signal=True,
            condition_tolerances={"macd_diff": 0.11},
            condition_scales={"macd_diff": ConditionScale.ZERO_CENTERED},
        )
        design = _design_with_acceptance_examples((example,), schema_version=2)
        with pytest.raises(AcceptanceExamplePolicyError, match="must not exceed"):
            validate_strategy_design_for_registration(design)

    def test_declared_price_scale_has_no_absolute_outer_clamp(self) -> None:
        """Design.md § "Decision 1": declared `price` has NO 1.0 outer
        clamp -- 0.2% of a BTCUSD reading of 60000 is 120, well above
        1.0, and that IS the declared semantic (an absolute clamp would
        reintroduce the quote-unit accident R2-S2 closed)."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"close": 60000.0},
            expected_long_signal=True,
            condition_tolerances={"close": 110.0},
            condition_scales={"close": ConditionScale.PRICE},
        )
        design = _design_with_acceptance_examples((example,), schema_version=2)
        assert validate_strategy_design_for_registration(design) is None

    def test_legitimate_tightening_value_below_the_ceiling_is_accepted(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 70.0},
            expected_long_signal=True,
            condition_tolerances={"rsi": 0.01},
        )
        design = _design_with_acceptance_examples((example,))
        assert validate_strategy_design_for_registration(design) is None

    def test_rejection_message_names_the_computed_ceiling(self) -> None:
        """R3-7 (design-round3.md § R3-7): the rejection message must
        name the computed per-key ceiling, not just the offending value
        -- `_check_condition_tolerance_ceiling` already computes it
        (`_explicit_condition_tolerance_ceiling`) and previously
        discarded it, leaving an operator to reverse-engineer the
        formula. `conditions={"rsi": 27.0}`, UNDECLARED -> strict
        price-grade ceiling `clamp(0.002 * 27.0, ...) == 0.054`."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_long_signal=True,
            condition_tolerances={"rsi": 1000.0},
        )
        design = _design_with_acceptance_examples((example,))
        with pytest.raises(AcceptanceExamplePolicyError, match=r"ceiling 0\.054"):
            validate_strategy_design_for_registration(design)

    def test_rejection_message_names_the_remedy(self) -> None:
        """The rejection message must also name the remedy (declare
        `condition_scales`) so an operator does not have to
        reverse-engineer that the fix is a schema declaration."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_long_signal=True,
            condition_tolerances={"rsi": 1000.0},
        )
        design = _design_with_acceptance_examples((example,))
        with pytest.raises(AcceptanceExamplePolicyError, match="condition_scales"):
            validate_strategy_design_for_registration(design)


class TestLegacyIndicatorScaleRefusedAtRegistration:
    """Change `rtb-flow-indicator-domain-declaration` (design.md §
    "2.4 Registration checks added", item 1; resolving Judgment Day
    escalated finding P0-1): registration REFUSES any key declared with
    the LEGACY `ConditionScale.INDICATOR` kind, naming the three
    explicit-domain replacements. Tasks.md 5.6."""

    def test_legacy_indicator_kind_refused_at_registration(self) -> None:
        """Spec scenario "Legacy indicator kind refused at registration":
        even a tolerance that would have been WITHIN the retired flat
        indicator ceiling is refused -- the refusal is unconditional on
        the declared kind itself, never on the tolerance value."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi_14": 70.0},
            expected_long_signal=True,
            condition_tolerances={"rsi_14": 0.9},
            condition_scales={"rsi_14": ConditionScale.INDICATOR},
        )
        design = _design_with_acceptance_examples((example,), schema_version=2)
        with pytest.raises(AcceptanceExamplePolicyError, match="LEGACY"):
            validate_strategy_design_for_registration(design)

    def test_refusal_message_names_the_three_replacements(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_long_signal=True,
            condition_scales={"rsi": ConditionScale.INDICATOR},
        )
        design = _design_with_acceptance_examples((example,), schema_version=2)
        with pytest.raises(
            AcceptanceExamplePolicyError,
            match="percent_0_100.*unit_interval.*correlation",
        ):
            validate_strategy_design_for_registration(design)

    def test_legacy_indicator_refusal_does_not_re_run_on_read_back(self) -> None:
        """Spec scenario "Registration rules never re-run on read-back":
        the STRUCTURAL `validate_strategy_design()` -- the one
        `minting.py` calls defensively against an already-registered
        design's read-back -- must NOT reject a design carrying the
        legacy `indicator` kind."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_long_signal=True,
            condition_scales={"rsi": ConditionScale.INDICATOR},
        )
        design = _design_with_acceptance_examples((example,), schema_version=2)
        assert validate_strategy_design(design) is None

    def test_refusal_message_routes_unbounded_readings_to_price_and_zero_centered(self) -> None:
        """Change `rtb-flow-earned-ceiling-and-evidence-floor`, design.md
        § "Decision 3 (F3)", tasks.md 3.2, spec scenario "Refusal
        messages route unbounded readings": the legacy-`indicator`
        refusal message names `price` for unbounded readings away from
        zero and `zero_centered` for unbounded readings crossing zero."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"cci_14": 150.0},
            expected_long_signal=True,
            condition_scales={"cci_14": ConditionScale.INDICATOR},
        )
        design = _design_with_acceptance_examples((example,), schema_version=2)
        with pytest.raises(
            AcceptanceExamplePolicyError, match="price.*zero_centered"
        ):
            validate_strategy_design_for_registration(design)


class TestBoundedDomainReadingMustLieWithinItsOwnDeclaredDomain:
    """Change `rtb-flow-indicator-domain-declaration` (design.md §
    "2.4 Registration checks added", item 2): registration REFUSES a
    bounded-domain key whose `conditions[key]` reading falls OUTSIDE its
    own declared domain. Tasks.md 5.6."""

    def test_reading_outside_its_own_declared_domain_is_refused(self) -> None:
        """Spec scenario "Reading outside its own declared domain
        refused": a `correlation` reading of 1.4 is outside `[-1, 1]`."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"corr_20": 1.4},
            expected_long_signal=True,
            condition_scales={"corr_20": ConditionScale.CORRELATION},
        )
        design = _design_with_acceptance_examples((example,), schema_version=2)
        with pytest.raises(AcceptanceExamplePolicyError, match=r"corr_20.*1\.4"):
            validate_strategy_design_for_registration(design)

    def test_reading_inside_its_own_declared_domain_is_accepted(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"corr_20": 0.85},
            expected_long_signal=True,
            condition_scales={"corr_20": ConditionScale.CORRELATION},
        )
        design = _design_with_acceptance_examples((example,), schema_version=2)
        assert validate_strategy_design_for_registration(design) is None

    def test_refusal_message_routes_unbounded_readings_to_price_and_zero_centered(self) -> None:
        """Change `rtb-flow-earned-ceiling-and-evidence-floor`, design.md
        § "Decision 3 (F3)", tasks.md 3.2, spec scenario "Refusal
        messages route unbounded readings": the out-of-domain refusal
        message ALSO names `price`/`zero_centered` for an unbounded
        reading that was forced onto a bounded-domain kind."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"corr_20": 1.4},
            expected_long_signal=True,
            condition_scales={"corr_20": ConditionScale.CORRELATION},
        )
        design = _design_with_acceptance_examples((example,), schema_version=2)
        with pytest.raises(
            AcceptanceExamplePolicyError, match="price.*zero_centered"
        ):
            validate_strategy_design_for_registration(design)

    def test_out_of_domain_refusal_does_not_re_run_on_read_back(self) -> None:
        """The STRUCTURAL `validate_strategy_design()` must not reject a
        design carrying an out-of-domain reading -- ADMISSION-only,
        never re-fired against an already-registered design's read-back
        (spec scenario "Registration rules never re-run on read-back")."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"corr_20": 1.4},
            expected_long_signal=True,
            condition_scales={"corr_20": ConditionScale.CORRELATION},
        )
        design = _design_with_acceptance_examples((example,), schema_version=2)
        assert validate_strategy_design(design) is None


class TestMisdeclaredNarrowRangeReadingRefusedByContainment:
    """Change `rtb-flow-indicator-domain-declaration` (design.md §
    "2.2 The ceiling formula", "Window containment"): a bounded-domain
    reading that is honestly WITHIN its declared domain (so the out-of-
    domain check above does not fire) can still be refused at the
    tolerance-ceiling check when the CONTAINMENT term binds tighter than
    the width term -- the misdeclaration hole a width term alone would
    leave open. Tasks.md 5.6.

    UPDATED (change `rtb-flow-earned-ceiling-and-evidence-floor`,
    design.md § "Decision 1 (F1)"): for a reading inside the domain
    OVERLAP (like `0.72`), F1's EARNED width term now binds ahead of
    containment -- the misdeclaration is refused by the earned width,
    not containment, and gets the SAME ceiling an honest declaration of
    the narrower domain would. `test_misdeclared_stochastic_reading_
    is_refused_by_the_earned_width` below replaces the old containment-
    binding vector for this exact reading; `test_reading_outside_the_
    domain_overlap_is_still_refused_by_containment` keeps this class's
    original coverage alive for a reading OUTSIDE the overlap, where F1
    does not narrow anything and containment still binds exactly as
    before."""

    def test_misdeclared_stochastic_reading_is_refused_by_the_earned_width(self) -> None:
        """Spec scenario "Misdeclared narrow-range reading refused by the
        earned width" (design.md § "1.4 Effect table" row `0.72`/
        `percent_0_100`): a stochastic reading of 0.72 MISdeclared as
        `percent_0_100` (honestly inside `[0, 100]`, so the domain check
        does not fire) with a declared tolerance of 1.0 -- the EARNED
        width term (`0.01`, `unit_interval`'s -- the narrowest domain
        `0.72` is also consistent with) now refuses it, naming that
        narrower domain in the message."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"stoch_k": 0.72},
            expected_long_signal=True,
            condition_tolerances={"stoch_k": 1.0},
            condition_scales={"stoch_k": ConditionScale.PERCENT_0_100},
        )
        design = _design_with_acceptance_examples((example,), schema_version=2)
        with pytest.raises(
            AcceptanceExamplePolicyError,
            match=r"ceiling 0\.01.*earned domain width.*unit_interval",
        ):
            validate_strategy_design_for_registration(design)

    def test_reading_outside_the_domain_overlap_is_still_refused_by_containment(self) -> None:
        """Control preserving this class's original coverage: a reading
        near the domain's OWN boundary but OUTSIDE the overlap with any
        narrower domain (`99.995`, consistent with `percent_0_100` ONLY)
        keeps the EARNED width equal to the declared width (`1.0`), so
        window CONTAINMENT (`min(99.995, 0.005) == 0.005`) still binds
        tighter -- F1 changes nothing here."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi_14": 99.995},
            expected_long_signal=True,
            condition_tolerances={"rsi_14": 1.0},
            condition_scales={"rsi_14": ConditionScale.PERCENT_0_100},
        )
        design = _design_with_acceptance_examples((example,), schema_version=2)
        with pytest.raises(AcceptanceExamplePolicyError, match="window containment"):
            validate_strategy_design_for_registration(design)

    def test_honestly_declared_unit_interval_stochastic_is_accepted(self) -> None:
        """Control: the SAME reading, HONESTLY declared `unit_interval`,
        with a tolerance at its correct ceiling (`0.01`) is accepted."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"stoch_k": 0.72},
            expected_long_signal=True,
            condition_tolerances={"stoch_k": 0.01},
            condition_scales={"stoch_k": ConditionScale.UNIT_INTERVAL},
        )
        design = _design_with_acceptance_examples((example,), schema_version=2)
        assert validate_strategy_design_for_registration(design) is None


class TestEarnedDomainNamedInTheRejectionMessage:
    """Change `rtb-flow-earned-ceiling-and-evidence-floor`, design.md §
    "Decision 1 (F1)", tasks.md 2.2, 5.4: when the earned width is
    narrower than the declared domain's own width, the rejection message
    names the narrower kind the reading is ALSO consistent with, so a
    misdeclaring author can see the honest remedy."""

    def test_message_names_the_earned_domain_and_binding_term(self) -> None:
        """Spec scenario "Misdeclared narrow-range reading refused by the
        earned width": reading `0.99` declared `percent_0_100` with
        `tau = 0.99` -- refused because the earned ceiling is `0.01`, and
        the message names `unit_interval` as the narrower kind."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"stoch_k": 0.99},
            expected_long_signal=True,
            condition_tolerances={"stoch_k": 0.99},
            condition_scales={"stoch_k": ConditionScale.PERCENT_0_100},
        )
        design = _design_with_acceptance_examples((example,), schema_version=2)
        with pytest.raises(
            AcceptanceExamplePolicyError,
            match=r"0\.99.*ceiling 0\.01.*earned domain width.*unit_interval.*\[0\.0, 1\.0\]",
        ):
            validate_strategy_design_for_registration(design)

    def test_honest_bounded_oscillator_tolerance_still_accepted(self) -> None:
        """Spec scenario "Honest bounded-oscillator tolerance still
        accepted": reading `70.0` declared `percent_0_100` with
        `tau = 1.0` -- unaffected by F1 (no narrower domain contains
        `70.0`), still accepted."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi_14": 70.0},
            expected_long_signal=True,
            condition_tolerances={"rsi_14": 1.0},
            condition_scales={"rsi_14": ConditionScale.PERCENT_0_100},
        )
        design = _design_with_acceptance_examples((example,), schema_version=2)
        assert validate_strategy_design_for_registration(design) is None

    def test_message_does_not_name_an_earned_domain_when_none_is_narrower(self) -> None:
        """Control: for a reading consistent with NO narrower domain (a
        pure width-term rejection, `27.0` declared `percent_0_100`), the
        message names the plain `domain width` binding term and never an
        earned-domain clause."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_long_signal=True,
            condition_tolerances={"rsi": 1.5},
            condition_scales={"rsi": ConditionScale.PERCENT_0_100},
        )
        design = _design_with_acceptance_examples((example,), schema_version=2)
        with pytest.raises(AcceptanceExamplePolicyError) as exc_info:
            validate_strategy_design_for_registration(design)
        message = str(exc_info.value)
        assert "binding term: domain width" in message
        assert "earned domain width" not in message
        assert "also consistent with" not in message


class TestSchemaVersionRequiredWhenConditionScalesDeclared:
    """Change `rtb-flow-condition-scale-declaration` (design.md §
    "Decision 4.3"), tasks.md 2.10: `schema_version` must be `2` when any
    `acceptance_example` declares `condition_scales`; `schema_version ==
    2` WITHOUT any declared scales stays legal."""

    def test_schema_version_1_with_declared_scales_raises(self) -> None:
        """RE-PINNED onto `percent_0_100` (change `rtb-flow-indicator-
        domain-declaration`): the fixture used to declare the now-
        REFUSED legacy `indicator` kind, which would raise for its OWN
        reason before this rule ever got a chance to run -- an
        explicit-domain member keeps this test isolated to the
        `schema_version` rule it actually pins."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 70.0},
            expected_long_signal=True,
            condition_tolerances={"rsi": 0.9},
            condition_scales={"rsi": ConditionScale.PERCENT_0_100},
        )
        design = _design_with_acceptance_examples((example,), schema_version=1)
        with pytest.raises(AcceptanceExamplePolicyError, match="schema_version"):
            validate_strategy_design_for_registration(design)

    def test_schema_version_2_with_declared_scales_is_accepted(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 70.0},
            expected_long_signal=True,
            condition_tolerances={"rsi": 0.9},
            condition_scales={"rsi": ConditionScale.PERCENT_0_100},
        )
        design = _design_with_acceptance_examples((example,), schema_version=2)
        assert validate_strategy_design_for_registration(design) is None

    def test_schema_version_2_without_declared_scales_is_legal(self) -> None:
        design = _design(schema_version=2)
        assert validate_strategy_design_for_registration(design) is None


class TestConditionToleranceCeilingStructuralIsUnaffected:
    """R2-B: the structural `validate_strategy_design()` -- the one
    `minting.py` calls defensively against an already-registered
    design's read-back -- must NOT reject an out-of-scale
    `condition_tolerances` value. This is the exact bricking scenario
    the prompt asks to be proven: a design carrying `condition_
    tolerances={"close": 0.5}` against `conditions={"close": 1.085}`
    (legal under the PRE-round-1 flat-1.0 ceiling, illegal under round
    1's own tightened proportional ceiling of ~0.0217) must still pass
    the structural check."""

    def test_structural_validate_does_not_reject_out_of_scale_tolerance(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"close": 1.085},
            expected_long_signal=True,
            condition_tolerances={"close": 0.5},
        )
        design = _design_with_acceptance_examples((example,))
        assert validate_strategy_design(design) is None


class TestStructuredExpectationContradiction:
    """B5 (cross-agent Judgment Day round 1, tasks.md 2.4) -- ADMISSION
    policy, R2-B (CRITICAL, design-round2.md § R2-B): both `expected_
    long_signal`/`expected_short_signal` set to the SAME value is
    rejected. Moved here from `models.py` (`test_flow_models.py`'s
    `TestAcceptanceExampleMutuallyContradictoryExpectations` now PINS
    that the shape layer no longer rejects either shape) so it gates
    FIRST registration only, never a read-back re-validation."""

    def test_both_true_raises(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_long_signal=True,
            expected_short_signal=True,
        )
        design = _design_with_acceptance_examples((example,))
        with pytest.raises(AcceptanceExamplePolicyError, match="never reach VERIFIED"):
            validate_strategy_design_for_registration(design)

    def test_both_false_raises(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_long_signal=False,
            expected_short_signal=False,
        )
        design = _design_with_acceptance_examples((example,))
        with pytest.raises(AcceptanceExamplePolicyError, match="no discriminating evidence"):
            validate_strategy_design_for_registration(design)

    def test_mixed_true_false_is_accepted(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_long_signal=True,
            expected_short_signal=False,
        )
        design = _design_with_acceptance_examples((example,))
        assert validate_strategy_design_for_registration(design) is None


class TestExitConditionKeyRefusedAtRegistration:
    """Change `rtb-flow-exit-verification` -- ADMISSION policy, moved here
    by Judgment Day CRITICAL 2 (bounded fix round): a design must not use
    `exit` as an `AcceptanceExample.conditions` key. Originally a
    `field_validator` on `AcceptanceExample` (`models.py`), which ran on
    EVERY construction including read-back -- `test_flow_models.py`'s
    `TestAcceptanceExampleExpectedExitExtension.
    test_condition_named_exit_no_longer_rejected_at_shape_layer` now PINS
    that the shape layer no longer rejects it, so this gates FIRST
    registration only, never a read-back re-validation."""

    def test_exit_condition_key_raises_at_registration(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"exit": 1.0},
            expected_exit=True,
        )
        design = _design_with_acceptance_examples((example,))
        with pytest.raises(AcceptanceExamplePolicyError, match="'exit'"):
            validate_strategy_design_for_registration(design)

    def test_ordinary_condition_name_still_accepted(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_exit=True,
        )
        design = _design_with_acceptance_examples((example,))
        assert validate_strategy_design_for_registration(design) is None

    def test_structural_validate_does_not_reject_the_exit_key(self) -> None:
        """R2-B-class rule: `validate_strategy_design()` (the STRUCTURAL
        function `minting.py` re-runs defensively against an already-
        registered design) must NOT reject `exit` as a conditions key --
        only the ADMISSION-only registration gate does."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"exit": 1.0},
            expected_exit=True,
        )
        design = _design_with_acceptance_examples((example,))
        assert validate_strategy_design(design) is None


class TestStructuredExpectationContradictionStructuralIsUnaffected:
    """R2-B: the structural `validate_strategy_design()` must NOT reject
    a design carrying `expected_long_signal=False, expected_short_
    signal=False` -- legal under the pre-round-1 contract, and exactly
    the shape the prompt asks to be proven safe on read-back."""

    def test_structural_validate_does_not_reject_contradictory_expectations(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_long_signal=False,
            expected_short_signal=False,
        )
        design = _design_with_acceptance_examples((example,))
        assert validate_strategy_design(design) is None


class TestDeclaredDirectionsRequiredAtRegistration:
    """Feature `rtbmt5-001-pivot-r2-verification`, work unit T4a: a NEW
    design admission must DECLARE the directions it supports.

    The refusal is ADMISSION-only (R2-B): `validate_strategy_design()` --
    the structural function `minting.py` re-runs defensively against an
    already-registered, write-once `design_json` -- keeps accepting a
    design whose `declared_directions` is `None`, so every design
    registered before this field existed still reads back. Only the FIRST
    registration boundary refuses the omission.

    DECLARED, NEVER INFERRED: the gate reads `StrategyDesign.
    declared_directions` and nothing else. It does not consult
    `StrategyRequest.directions`, the `logic` prose, the accepted
    examples, the authored source or the market, because none of those is
    an author's declaration of supported direction.
    """

    def test_the_refusal_is_a_typed_design_validation_error(self) -> None:
        """The MCP authoring adapter maps `FlowError` to a structured
        failure, so the refusal must stay inside that hierarchy rather
        than escaping as a bare `Exception`."""
        assert issubclass(DirectionDeclarationError, DesignValidationError)

    def test_missing_declaration_is_refused(self) -> None:
        document = _design(declared_directions=None).model_dump(
            mode="json", exclude={"declared_directions"}
        )
        assert "declared_directions" not in document
        with pytest.raises(DirectionDeclarationError, match="declared_directions"):
            validate_strategy_design_for_registration(StrategyDesign.model_validate(document))

    def test_explicit_null_declaration_is_refused(self) -> None:
        """Canonical serialization writes `"declared_directions": null`,
        so the explicit null and the absent key are the same refusal."""
        with pytest.raises(DirectionDeclarationError, match="declared_directions"):
            validate_strategy_design_for_registration(_design(declared_directions=None))

    def test_long_alone_is_admitted(self) -> None:
        assert (
            validate_strategy_design_for_registration(
                _design(declared_directions=(Direction.LONG,))
            )
            is None
        )

    def test_short_alone_is_admitted(self) -> None:
        assert (
            validate_strategy_design_for_registration(
                _design(declared_directions=(Direction.SHORT,))
            )
            is None
        )

    def test_both_directions_are_admitted(self) -> None:
        assert (
            validate_strategy_design_for_registration(
                _design(declared_directions=(Direction.LONG, Direction.SHORT))
            )
            is None
        )

    def test_an_empty_declaration_is_refused_by_the_shape_layer(self) -> None:
        """`[]` is a POSITIVE claim ("this strategy trades no direction"),
        never a synonym for absent -- refused before any admission check
        runs, and refused for every consumer of the model rather than only
        at registration."""
        with pytest.raises(ValidationError, match="at least one direction"):
            _design(declared_directions=())

    def test_an_invalid_token_is_refused_by_the_shape_layer(self) -> None:
        with pytest.raises(ValidationError, match="not one of"):
            _design(declared_directions=("SIDEWAYS",))

    # `model_copy(update=...)` never re-runs a model's FIELD validators, so
    # the shapes below reach this gate with `models.py`'s `_canonical_
    # declared_directions` never having seen them. The gate therefore
    # re-checks the declaration's own SHAPE instead of trusting that the
    # shape layer already did -- the same defense-in-depth `_design_with_
    # raw_risk()` above exercises for `risk`. Splitting "the shape layer
    # refuses this" from "this gate refuses this" is exactly the bypass
    # that let an empty or unknown declaration be admitted.
    def test_an_empty_tuple_spliced_past_the_shape_layer_is_refused(self) -> None:
        design = _design().model_copy(update={"declared_directions": ()})
        assert design.declared_directions == ()
        with pytest.raises(DirectionDeclarationError, match="at least one direction"):
            validate_strategy_design_for_registration(design)

    def test_an_unknown_token_spliced_past_the_shape_layer_is_refused(self) -> None:
        design = _design().model_copy(update={"declared_directions": ("SIDEWAYS",)})
        with pytest.raises(DirectionDeclarationError, match="SIDEWAYS"):
            validate_strategy_design_for_registration(design)

    def test_a_non_direction_member_spliced_past_the_shape_layer_is_refused(self) -> None:
        design = _design().model_copy(update={"declared_directions": (1,)})
        with pytest.raises(DirectionDeclarationError, match="declared_directions"):
            validate_strategy_design_for_registration(design)

    def test_a_bare_string_spliced_past_the_shape_layer_is_refused(self) -> None:
        """A lone `"LONG"` is not a declaration at all -- iterating it
        would yield four characters, none of them a direction -- so the
        gate refuses the CONTAINER rather than reading a direction out of
        its letters."""
        design = _design().model_copy(update={"declared_directions": "LONG"})
        with pytest.raises(DirectionDeclarationError, match="declared_directions"):
            validate_strategy_design_for_registration(design)

    @pytest.mark.parametrize(
        "declared",
        [
            (Direction.LONG,),
            (Direction.SHORT,),
            (Direction.LONG, Direction.SHORT),
        ],
    )
    def test_a_valid_splice_stays_admitted(
        self, declared: tuple[Direction, ...]
    ) -> None:
        """The re-check must not cost a legitimately spliced, fully
        explicit declaration anything: LONG alone, SHORT alone and both
        together are all admissible, exactly as they are through ordinary
        construction."""
        design = _design().model_copy(update={"declared_directions": declared})
        assert validate_strategy_design_for_registration(design) is None

    @pytest.mark.parametrize("declared", [(), ("SIDEWAYS",), (1,), "LONG"])
    def test_the_structural_function_still_accepts_the_spliced_shapes(
        self, declared: object
    ) -> None:
        """ADMISSION-only, R2-B: `minting.py`'s defensive re-check calls
        ONLY `validate_strategy_design()`, so the new shape re-check must
        not reach it. A stored document is read back through
        `model_validate_json()` (which canonicalizes the field anyway),
        so nothing the structural function can be handed may newly fail
        there."""
        design = _design().model_copy(update={"declared_directions": declared})
        assert validate_strategy_design(design) is None

    def test_structural_validate_still_admits_a_design_with_no_declaration(self) -> None:
        """R2-B read-back safety: the structural function must NOT refuse
        an undeclared design, or every pre-field design would brick the
        moment it was next verified or minted."""
        assert validate_strategy_design(_design(declared_directions=None)) is None

    def test_a_legacy_stored_document_reads_back_as_unknown(self) -> None:
        """The exact legacy bytes -- a v1 document with no
        `declared_directions` key at all -- stay constructible, report
        `None` (unknown, never "trades nothing"), and still register-
        refuse, which is the one thing that must NOT have been true of
        them before this change."""
        document = json.loads(_design(declared_directions=None).model_dump_json())
        assert document["declared_directions"] is None
        del document["declared_directions"]

        read_back = StrategyDesign.model_validate_json(json.dumps(document))

        assert read_back.declared_directions is None
        assert validate_strategy_design(read_back) is None
        with pytest.raises(DirectionDeclarationError, match="declared_directions"):
            validate_strategy_design_for_registration(read_back)

    def test_an_earlier_admission_rule_still_wins(self) -> None:
        """The guard is appended LAST so existing policy precedence is
        unchanged: an undeclared design that also violates B3's risk
        envelope still reports B3's error."""
        risk = PositionSizing(mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=100.0)
        with pytest.raises(ContradictionError, match="must declare min_lot, max_lot, or both"):
            validate_strategy_design_for_registration(
                _design(risk=risk, declared_directions=None)
            )

    def test_an_earlier_structural_rule_still_wins(self) -> None:
        design = _design(parameters=(_parameter(step=0),))
        with pytest.raises(ParameterBoundsError):
            validate_strategy_design_for_registration(design)

    def test_a_declared_design_tripping_a_later_policy_rule_reports_that_rule(self) -> None:
        """And the reverse: declaring a direction does NOT mask the
        admission rules that already ran before the new guard."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_long_signal=True,
            condition_tolerances={"rsi": 1000.0},
        )
        design = _design_with_acceptance_examples(
            (example,), declared_directions=(Direction.LONG,)
        )
        with pytest.raises(AcceptanceExamplePolicyError, match="must not exceed"):
            validate_strategy_design_for_registration(design)
