"""Tests for `rtb.flow.models` (change `rtb-flow-generation-front`,
Slice 1, task 3.1).

Covers design § "Testing Strategy", `test_flow_models.py` row: valid
request/design round-trips; `extra="forbid"` rejects unknown fields;
inf/NaN rejected; int-param integrality; sizing-mode contradictions
rejected at model layer; frozen instances.
"""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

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
    StrategyRequest,
    TraceabilityEntry,
)


def _valid_parameter(**overrides: object) -> ParameterDefinition:
    fields: dict[str, object] = dict(
        name="InpRsiPeriod",
        type=ParameterType.INT,
        default=14,
        minimum=5,
        maximum=30,
        step=1,
        optimizable=True,
    )
    fields.update(overrides)
    return ParameterDefinition(**fields)


def _valid_design(**overrides: object) -> StrategyDesign:
    fields: dict[str, object] = dict(
        schema_version=1,
        strategy_id="rsi-cross-01",
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        behavior="Buys on RSI oversold cross.",
        signals=SignalSpec(entry_description="RSI(14) < 30", exit_description="RSI(14) > 70"),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=100.0),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1),
        required_capabilities=(
            CapabilityDefinition(name="iRSI", tier=CapabilityTier.NATIVE, rationale="indicator"),
        ),
        parameters=(_valid_parameter(),),
        assumptions=("spread < 2 pips",),
        acceptance_examples=(
            AcceptanceExample(
                example_id="ex1", given="RSI drops below 30", expect="opens long"
            ),
        ),
    )
    fields.update(overrides)
    return StrategyDesign(**fields)


def _valid_request(**overrides: object) -> StrategyRequest:
    fields: dict[str, object] = dict(
        symbol="EURUSD",
        timeframe="M15",
        directions=frozenset({Direction.LONG}),
        reference_capital=10_000.0,
        position_sizing=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1),
        logic="Buy when RSI(14) < 30, sell when RSI(14) > 70.",
    )
    fields.update(overrides)
    return StrategyRequest(**fields)


class TestValidRoundTrips:
    def test_valid_strategy_request_round_trips(self) -> None:
        request = _valid_request()
        assert request.symbol == "EURUSD"
        assert request.directions == frozenset({Direction.LONG})

    def test_valid_strategy_design_round_trips(self) -> None:
        design = _valid_design()
        assert design.strategy_id == "rsi-cross-01"
        assert len(design.parameters) == 1
        assert design.parameters[0].name == "InpRsiPeriod"

    def test_strategy_design_json_round_trip(self) -> None:
        design = _valid_design()
        dumped = design.model_dump_json()
        rebuilt = StrategyDesign.model_validate_json(dumped)
        assert rebuilt == design


class TestSchemaVersionWidening:
    """Change `rtb-flow-condition-scale-declaration`, Slice A, task 1.5:
    `StrategyDesign.schema_version` widens `Literal[1]` -> `Literal[1,
    2]`. `2` documents "this design may declare `condition_scales`"; it
    never itself gates evaluator/validator behavior (design.md Decision
    4.3) -- so `schema_version=1` (every pre-change stored design)
    remains legal unchanged, `schema_version=2` becomes newly legal, and
    every other integer stays rejected."""

    def test_schema_version_1_still_accepted(self) -> None:
        design = _valid_design(schema_version=1)
        assert design.schema_version == 1

    def test_schema_version_2_is_now_accepted(self) -> None:
        design = _valid_design(schema_version=2)
        assert design.schema_version == 2

    def test_schema_version_3_is_still_rejected(self) -> None:
        with pytest.raises(ValidationError):
            _valid_design(schema_version=3)


class TestGrandfatheredDesignsSurviveReadBack:
    """R2-B (CRITICAL, design-round2.md § R2-B): a design that was LEGAL
    under a PREVIOUS contract must still load successfully via
    `StrategyDesign.model_validate_json()` -- read-back IS construction
    (`verification.py`'s `_load_design` calls exactly this at every
    `verify_*`/`freeze_and_mint`), and `strategy_designs.design_json` is
    write-once (migration 016), so a `model_validator`/`field_validator`
    that gains a NEW rule a previously-legal design could fail bricks it
    permanently, with no repair path. Both shapes below were REJECTED by
    round 1's `models.py` validators and are proven here to construct,
    dump, and re-validate cleanly after R2-B moved those checks to the
    authoring/registration-only `rtb.flow.validator.validate_strategy_
    design_for_registration()` instead."""

    def test_out_of_scale_condition_tolerance_survives_json_round_trip(self) -> None:
        """B1 (design.md § "B1 + B2"): `condition_tolerances={"close":
        0.5}` against `conditions={"close": 1.085}` is legal under the
        PRE-round-1 flat 1.0 ceiling (0.5 <= 1.0) and exceeded round 1's
        own tightened flat-2% proportional ceiling (~0.0217) by ~23x.
        RE-PINNED (change `rtb-flow-condition-scale-declaration`, audit
        finding R2-S2, tasks.md 2.19): that flat-2% ceiling is itself
        retired -- the CURRENT undeclared/strict-price ceiling is
        ~0.00217 (0.2%, not 2%), so `0.5` now exceeds it by ~230x. Either
        way, this class's own point is unaffected: the SHAPE layer
        (`models.py`) never enforced this ceiling at all -- only
        `rtb.flow.validator.validate_strategy_design_for_registration()`
        does, and only at first registration."""
        design = _valid_design(
            acceptance_examples=(
                AcceptanceExample(
                    example_id="ex1",
                    given="price crosses above 1.085",
                    expect="opens long",
                    conditions={"close": 1.085},
                    expected_long_signal=True,
                    condition_tolerances={"close": 0.5},
                ),
            )
        )
        dumped = design.model_dump_json()
        rebuilt = StrategyDesign.model_validate_json(dumped)
        assert rebuilt == design
        assert rebuilt.acceptance_examples[0].condition_tolerances == {"close": 0.5}

    def test_contradictory_expected_signals_survive_json_round_trip(self) -> None:
        """B5 (tasks.md 2.4): `expected_long_signal=False,
        expected_short_signal=False` is legal under the pre-round-1
        contract (B5 did not exist yet) and, unlike B4's bool-coercion
        check, would have re-triggered round 1's OWN `model_validator`
        on every read-back had it stayed in `models.py` -- `bool` fields
        round-trip losslessly through JSON, no coercion erases it."""
        design = _valid_design(
            acceptance_examples=(
                AcceptanceExample(
                    example_id="ex1",
                    given="neither condition holds",
                    expect="no position is opened",
                    conditions={"rsi": 50.0},
                    expected_long_signal=False,
                    expected_short_signal=False,
                ),
            )
        )
        dumped = design.model_dump_json()
        rebuilt = StrategyDesign.model_validate_json(dumped)
        assert rebuilt == design
        assert rebuilt.acceptance_examples[0].expected_long_signal is False
        assert rebuilt.acceptance_examples[0].expected_short_signal is False


class TestExtraForbid:
    def test_strategy_request_rejects_unknown_field(self) -> None:
        with pytest.raises(ValidationError):
            _valid_request(unexpected_field=True)  # type: ignore[call-arg]

    def test_strategy_design_rejects_unknown_field(self) -> None:
        with pytest.raises(ValidationError):
            _valid_design(unexpected_field=True)  # type: ignore[call-arg]

    def test_parameter_definition_rejects_unknown_field(self) -> None:
        with pytest.raises(ValidationError):
            _valid_parameter(unexpected_field=True)

    def test_position_sizing_rejects_unknown_field(self) -> None:
        with pytest.raises(ValidationError):
            PositionSizing(
                mode=PositionSizingMode.FIXED_LOT,
                fixed_lot=0.1,
                unexpected_field=True,  # type: ignore[call-arg]
            )


class TestNonFiniteRejected:
    @pytest.mark.parametrize("bad_value", [math.inf, -math.inf, math.nan])
    def test_reference_capital_rejects_non_finite(self, bad_value: float) -> None:
        with pytest.raises(ValidationError):
            _valid_request(reference_capital=bad_value)

    @pytest.mark.parametrize("bad_value", [math.inf, -math.inf, math.nan])
    def test_parameter_default_rejects_non_finite(self, bad_value: float) -> None:
        with pytest.raises(ValidationError):
            _valid_parameter(type=ParameterType.DOUBLE, default=bad_value)

    @pytest.mark.parametrize("bad_value", [math.inf, -math.inf, math.nan])
    def test_position_sizing_risk_per_trade_rejects_non_finite(self, bad_value: float) -> None:
        with pytest.raises(ValidationError):
            PositionSizing(mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=bad_value)


class TestIntParameterIntegrality:
    def test_int_type_normalizes_integral_float_default_to_int(self) -> None:
        parameter = _valid_parameter(type=ParameterType.INT, default=14.0)
        assert parameter.default == 14
        assert isinstance(parameter.default, int)

    def test_int_type_rejects_non_integral_default(self) -> None:
        with pytest.raises(ValidationError):
            _valid_parameter(type=ParameterType.INT, default=14.5)

    def test_int_type_rejects_non_integral_step(self) -> None:
        with pytest.raises(ValidationError):
            _valid_parameter(type=ParameterType.INT, step=0.5)

    def test_int_type_rejects_non_integral_minimum(self) -> None:
        with pytest.raises(ValidationError):
            _valid_parameter(type=ParameterType.INT, minimum=5.5)

    def test_int_type_rejects_non_integral_maximum(self) -> None:
        with pytest.raises(ValidationError):
            _valid_parameter(type=ParameterType.INT, maximum=30.5)

    def test_double_type_accepts_non_integral_values(self) -> None:
        parameter = _valid_parameter(
            type=ParameterType.DOUBLE, default=1.5, minimum=0.5, maximum=3.5, step=0.5
        )
        assert parameter.default == 1.5

    def test_int_type_normalizes_every_integral_float_field_to_int(self) -> None:
        parameter = _valid_parameter(
            type=ParameterType.INT, default=14.0, minimum=5.0, maximum=30.0, step=1.0
        )
        assert (parameter.default, parameter.minimum, parameter.maximum, parameter.step) == (
            14,
            5,
            30,
            1,
        )
        assert all(
            isinstance(value, int)
            for value in (parameter.default, parameter.minimum, parameter.maximum, parameter.step)
        )


class TestBoolRejectedForNumericFields:
    """`bool` is a Python `int` subclass -- every numeric field must
    reject it explicitly, mirroring the `isinstance(x, bool)` guard
    convention in `rtb.optimization.grid`/`config` and
    `rtb.campaign.limits` (Judgment Day audit finding 1)."""

    @pytest.mark.parametrize("bad_value", [True, False])
    def test_parameter_default_rejects_bool(self, bad_value: bool) -> None:
        with pytest.raises(ValidationError):
            _valid_parameter(default=bad_value)

    @pytest.mark.parametrize("bad_value", [True, False])
    def test_parameter_minimum_rejects_bool(self, bad_value: bool) -> None:
        with pytest.raises(ValidationError):
            _valid_parameter(minimum=bad_value)

    @pytest.mark.parametrize("bad_value", [True, False])
    def test_parameter_maximum_rejects_bool(self, bad_value: bool) -> None:
        with pytest.raises(ValidationError):
            _valid_parameter(maximum=bad_value)

    @pytest.mark.parametrize("bad_value", [True, False])
    def test_parameter_step_rejects_bool(self, bad_value: bool) -> None:
        with pytest.raises(ValidationError):
            _valid_parameter(step=bad_value)

    @pytest.mark.parametrize("bad_value", [True, False])
    def test_execution_settings_max_positions_rejects_bool(self, bad_value: bool) -> None:
        with pytest.raises(ValidationError):
            ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=bad_value)

    @pytest.mark.parametrize("bad_value", [True, False])
    def test_strategy_request_reference_capital_rejects_bool(self, bad_value: bool) -> None:
        with pytest.raises(ValidationError):
            _valid_request(reference_capital=bad_value)

    @pytest.mark.parametrize("bad_value", [True, False])
    def test_position_sizing_risk_per_trade_rejects_bool(self, bad_value: bool) -> None:
        with pytest.raises(ValidationError):
            PositionSizing(mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=bad_value)

    @pytest.mark.parametrize("bad_value", [True, False])
    def test_position_sizing_fixed_lot_rejects_bool(self, bad_value: bool) -> None:
        with pytest.raises(ValidationError):
            PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=bad_value)

    @pytest.mark.parametrize("bad_value", [True, False])
    def test_position_sizing_min_lot_rejects_bool(self, bad_value: bool) -> None:
        with pytest.raises(ValidationError):
            PositionSizing(
                mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1, min_lot=bad_value
            )

    @pytest.mark.parametrize("bad_value", [True, False])
    def test_position_sizing_max_lot_rejects_bool(self, bad_value: bool) -> None:
        with pytest.raises(ValidationError):
            PositionSizing(
                mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1, max_lot=bad_value
            )


class TestSizingModeContradictionAtModelLayer:
    def test_fixed_cash_risk_requires_positive_risk_per_trade(self) -> None:
        with pytest.raises(ValidationError):
            PositionSizing(mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=None)

    def test_fixed_cash_risk_requires_risk_per_trade_positive_value(self) -> None:
        with pytest.raises(ValidationError):
            PositionSizing(mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=0.0)

    def test_fixed_cash_risk_rejects_also_declaring_fixed_lot(self) -> None:
        with pytest.raises(ValidationError):
            PositionSizing(
                mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=100.0, fixed_lot=0.1
            )

    def test_fixed_lot_requires_positive_fixed_lot(self) -> None:
        with pytest.raises(ValidationError):
            PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=None)

    def test_fixed_lot_rejects_also_declaring_risk_per_trade(self) -> None:
        with pytest.raises(ValidationError):
            PositionSizing(
                mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1, risk_per_trade=100.0
            )

    def test_min_lot_must_not_exceed_max_lot(self) -> None:
        with pytest.raises(ValidationError):
            PositionSizing(
                mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1, min_lot=1.0, max_lot=0.5
            )

    def test_min_lot_equal_max_lot_is_accepted(self) -> None:
        sizing = PositionSizing(
            mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1, min_lot=0.5, max_lot=0.5
        )
        assert sizing.min_lot == sizing.max_lot

    def test_min_lot_rejects_zero(self) -> None:
        with pytest.raises(ValidationError):
            PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1, min_lot=0.0)

    def test_min_lot_rejects_negative(self) -> None:
        with pytest.raises(ValidationError):
            PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1, min_lot=-0.1)

    def test_max_lot_rejects_zero(self) -> None:
        with pytest.raises(ValidationError):
            PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1, max_lot=0.0)

    def test_max_lot_rejects_negative(self) -> None:
        with pytest.raises(ValidationError):
            PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1, max_lot=-0.1)


class TestFrozenInstances:
    def test_strategy_design_is_frozen(self) -> None:
        design = _valid_design()
        with pytest.raises(ValidationError):
            design.strategy_id = "other-id"  # type: ignore[misc]

    def test_strategy_request_is_frozen(self) -> None:
        request = _valid_request()
        with pytest.raises(ValidationError):
            request.symbol = "GBPUSD"  # type: ignore[misc]

    def test_parameter_definition_is_frozen(self) -> None:
        parameter = _valid_parameter()
        with pytest.raises(ValidationError):
            parameter.default = 20  # type: ignore[misc]

    def test_position_sizing_is_frozen(self) -> None:
        sizing = PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1)
        with pytest.raises(ValidationError):
            sizing.fixed_lot = 0.2  # type: ignore[misc]


class TestFieldSpecificValidation:
    def test_strategy_request_rejects_empty_symbol(self) -> None:
        with pytest.raises(ValidationError):
            _valid_request(symbol="")

    def test_strategy_request_strips_whitespace_padded_symbol(self) -> None:
        request = _valid_request(symbol="  EURUSD  ")
        assert request.symbol == "EURUSD"

    def test_market_spec_strips_whitespace_padded_symbol(self) -> None:
        market = MarketSpec(symbol="  EURUSD  ", timeframe="M15")
        assert market.symbol == "EURUSD"

    def test_strategy_request_rejects_unknown_timeframe(self) -> None:
        with pytest.raises(ValidationError):
            _valid_request(timeframe="M7")

    def test_strategy_request_rejects_empty_directions(self) -> None:
        with pytest.raises(ValidationError):
            _valid_request(directions=frozenset())

    def test_strategy_request_rejects_empty_logic(self) -> None:
        with pytest.raises(ValidationError):
            _valid_request(logic="")

    def test_strategy_request_rejects_non_positive_reference_capital(self) -> None:
        with pytest.raises(ValidationError):
            _valid_request(reference_capital=0.0)

    def test_execution_settings_rejects_zero_max_positions(self) -> None:
        with pytest.raises(ValidationError):
            ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=0)

    def test_parameter_definition_rejects_illegal_identifier(self) -> None:
        with pytest.raises(ValidationError):
            _valid_parameter(name="1BadName")

    def test_strategy_design_rejects_illegal_strategy_id_slug(self) -> None:
        with pytest.raises(ValidationError):
            _valid_design(strategy_id="AB")

    def test_strategy_design_rejects_empty_acceptance_examples(self) -> None:
        with pytest.raises(ValidationError):
            _valid_design(acceptance_examples=())


class TestAcceptanceExampleAdditiveExtension:
    """Slice 3 (change `rtb-flow-generation-front`, design-slice3.md §
    "Model extension") -- `AcceptanceExample` gains four optional
    fields (the fourth, `condition_tolerances`, added by the fix round,
    audit finding G2.4). Every EXISTING Slice 1 prose-only construction
    (the fixture used throughout this file) must stay unchanged and
    green (regression pin); new cases below cover the additive fields."""

    def test_existing_prose_only_construction_is_unchanged(self) -> None:
        example = AcceptanceExample(example_id="ex1", given="a given", expect="an expect")
        assert example.example_id == "ex1"
        assert example.given == "a given"
        assert example.expect == "an expect"
        assert example.conditions is None
        assert example.expected_long_signal is None
        assert example.expected_short_signal is None
        assert example.condition_tolerances is None
        assert example.is_structured is False

    def test_structured_example_round_trips_with_all_three_fields_set(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="RSI drops below 30",
            expect="opens long",
            conditions={"rsi": 27.0, "close": 71.2},
            expected_long_signal=True,
            expected_short_signal=False,
        )
        assert example.conditions == {"rsi": 27.0, "close": 71.2}
        assert example.expected_long_signal is True
        assert example.expected_short_signal is False
        assert example.is_structured is True

    def test_conditions_without_any_expectation_is_rejected(self) -> None:
        with pytest.raises(ValidationError):
            AcceptanceExample(
                example_id="ex1", given="g", expect="e", conditions={"rsi": 27.0}
            )

    def test_expectation_without_conditions_is_rejected(self) -> None:
        with pytest.raises(ValidationError):
            AcceptanceExample(
                example_id="ex1", given="g", expect="e", expected_long_signal=True
            )

    def test_empty_dict_conditions_is_rejected(self) -> None:
        with pytest.raises(ValidationError):
            AcceptanceExample(
                example_id="ex1",
                given="g",
                expect="e",
                conditions={},
                expected_long_signal=True,
            )

    def test_structured_example_json_round_trip(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_long_signal=True,
        )
        rebuilt = AcceptanceExample.model_validate_json(example.model_dump_json())
        assert rebuilt == example


class TestAcceptanceExampleExpectedExitExtension:
    """Change `rtb-flow-exit-verification`, spec § "Design Contract
    Supports an Optional Exit Expectation". `expected_exit` is additive
    and optional, joining `structured_intent` on equal footing with
    `expected_long_signal`/`expected_short_signal` -- `conditions` set
    with ONLY `expected_exit` set is a valid, exit-only structured
    example.

    The `exit`-as-condition-name refusal USED TO be pinned here too
    (`test_condition_named_exit_is_rejected`) -- Judgment Day CRITICAL 2
    (bounded fix round) moved it OUT of this shape layer and into
    `rtb.flow.validator.validate_strategy_design_for_registration()`,
    mirroring how R2-B already moved B1/B3/B5 out for the identical
    read-back-bricking reason (`_conditions_nonempty_when_present()`'s
    own comment in `models.py` has the full rationale). `test_flow_
    validator.py`'s `TestExitConditionKeyRefusedAtRegistration` now owns
    the REJECTION tests; this class instead PINS that the shape layer
    accepts the key unconditionally (proving a grandfathered design
    loads)."""

    def test_expected_exit_without_conditions_is_rejected(self) -> None:
        with pytest.raises(ValidationError):
            AcceptanceExample(
                example_id="ex1", given="g", expect="e", expected_exit=True
            )

    def test_conditions_with_only_expected_exit_set_is_valid(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="a closing bar occurs",
            expect="the position is closed",
            conditions={"rsi": 27.0},
            expected_exit=True,
        )
        assert example.expected_exit is True
        assert example.expected_long_signal is None
        assert example.expected_short_signal is None
        assert example.is_structured is True

    def test_condition_named_exit_no_longer_rejected_at_shape_layer(self) -> None:
        """CRITICAL 2 (Judgment Day, bounded fix round): construction
        alone must NOT reject this -- only `validate_strategy_design_
        for_registration()` does, and only at the authoring/registration
        boundary, never on read-back (a design predating this rule that
        legitimately used `exit` as an ordinary condition name must still
        load)."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"exit": 1.0},
            expected_exit=True,
        )
        assert example.conditions == {"exit": 1.0}
        rebuilt = AcceptanceExample.model_validate_json(example.model_dump_json())
        assert rebuilt == example

    def test_pre_change_stored_design_lacking_expected_exit_still_constructs(self) -> None:
        """A design registered before this change never carried
        `expected_exit` in its stored `design_json` at all -- proves
        `model_validate_json()` still loads such a payload cleanly,
        defaulting the new field to `None`."""
        pre_change_json = (
            '{"example_id": "ex1", "given": "g", "expect": "e", '
            '"conditions": {"rsi": 27.0}, "expected_long_signal": true}'
        )
        rebuilt = AcceptanceExample.model_validate_json(pre_change_json)
        assert rebuilt.expected_exit is None
        assert rebuilt.expected_long_signal is True

    def test_structured_example_json_round_trip_with_expected_exit(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_exit=True,
        )
        rebuilt = AcceptanceExample.model_validate_json(example.model_dump_json())
        assert rebuilt == example


class TestAcceptanceExampleConditionsRejectsBool:
    """B4 (cross-agent Judgment Day round 1, tasks.md 2.3): `conditions=
    {"rsi": True}` used to coerce silently to `{"rsi": 1.0}` -- `bool` is
    an `int` subclass in Python, so pydantic's own numeric coercion
    accepted it as an ordinary reading with no signal anything unusual
    happened. Mirrors `condition_tolerances`'s own existing bool-
    rejection exactly."""

    def test_bool_condition_value_is_rejected(self) -> None:
        with pytest.raises(ValidationError, match="must not be a bool"):
            AcceptanceExample(
                example_id="ex1",
                given="g",
                expect="e",
                conditions={"rsi": True},
                expected_long_signal=True,
            )

    def test_ordinary_float_condition_value_still_accepted(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 1.0},
            expected_long_signal=True,
        )
        assert example.conditions == {"rsi": 1.0}


class TestAcceptanceExampleMutuallyContradictoryExpectations:
    """B5 (cross-agent Judgment Day round 1, tasks.md 2.4): both
    `expected_long_signal` and `expected_short_signal` declared to the
    SAME value is a mutually contradictory (or discrimination-free)
    expectation.

    R2-B (CRITICAL, design-round2.md § R2-B) moved this rejection OUT of
    `AcceptanceExample`'s own `model_validator` (this shape layer) and
    into `rtb.flow.validator.validate_strategy_design_for_registration()`
    -- a `bool` field round-trips losslessly through JSON, so enforcing
    this HERE meant it re-fired on every `StrategyDesign.model_validate_
    json()` read-back, permanently bricking an already-registered design
    that predated the rule. `test_flow_validator.py`'s
    `TestStructuredExpectationContradiction` now owns the REJECTION
    tests; this class instead PINS that the shape layer accepts both
    shapes unconditionally (proving a grandfathered design loads)."""

    def test_both_true_no_longer_rejected_at_shape_layer(self) -> None:
        """R2-B: construction alone must NOT reject this -- only
        `validate_strategy_design_for_registration()` does, and only at
        the authoring/registration boundary, never on read-back."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_long_signal=True,
            expected_short_signal=True,
        )
        assert example.expected_long_signal is True
        assert example.expected_short_signal is True

    def test_both_false_no_longer_rejected_at_shape_layer(self) -> None:
        """R2-B: construction alone must NOT reject this -- see
        `test_both_true_no_longer_rejected_at_shape_layer`'s own
        docstring."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_long_signal=False,
            expected_short_signal=False,
        )
        assert example.expected_long_signal is False
        assert example.expected_short_signal is False

    def test_mixed_true_false_still_validates(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_long_signal=True,
            expected_short_signal=False,
        )
        assert example.expected_long_signal is True
        assert example.expected_short_signal is False

    def test_single_sided_true_still_validates(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_long_signal=True,
        )
        assert example.expected_long_signal is True
        assert example.expected_short_signal is None

    def test_single_sided_false_still_validates(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_short_signal=False,
        )
        assert example.expected_short_signal is False
        assert example.expected_long_signal is None


class TestAcceptanceExampleReservedSentinelKeyRejectedAtShapeLayer:
    """Judgment Day fix round finding H1 (schema/minting hardening
    round, confirmed by blind judge A AND the reliability lens): before
    this fix, nothing at the authoring/shape layer stopped a design
    from naming an acceptance-example condition `end` --
    `rtb.flow.diagnostics._parse_payload()` reserves that exact key for
    its own mandatory trailing `end=1` sentinel segment (audit finding
    G5.4) and rejects it anywhere else, so a design authored with a
    condition named `end` validated cleanly here, then failed EVERY
    diagnostic-log parse forever: structurally unverifiable from the
    moment it was minted. `AcceptanceExample.conditions` now rejects the
    reserved key `end` outright, at construction time."""

    def test_condition_named_end_is_rejected(self) -> None:
        with pytest.raises(ValidationError, match="reserved sentinel key"):
            AcceptanceExample(
                example_id="ex1",
                given="g",
                expect="e",
                conditions={"rsi": 27.0, "end": 1.0},
                expected_long_signal=True,
            )

    def test_condition_named_end_alone_is_rejected(self) -> None:
        with pytest.raises(ValidationError, match="reserved sentinel key"):
            AcceptanceExample(
                example_id="ex1",
                given="g",
                expect="e",
                conditions={"end": 1.0},
                expected_long_signal=True,
            )

    def test_control_an_ordinary_condition_key_still_validates(self) -> None:
        """Control: an everyday condition key (not the reserved
        sentinel) must keep validating exactly as before -- this fix
        must not weaken or narrow the pre-existing free-form
        `conditions` shape for anything other than the one reserved
        key `rtb.flow.diagnostics` itself reserves."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0, "ending_balance": 5.0},
            expected_long_signal=True,
        )
        assert example.conditions == {"rsi": 27.0, "ending_balance": 5.0}


class TestAcceptanceExampleConditionTolerancesExtension:
    """Audit finding G2.4: `AcceptanceExample.condition_tolerances`
    (design-slice3.md § "Condition-matching tolerance") -- an optional,
    per-condition-key explicit match-tolerance override, additive and
    keyed identically to `conditions`."""

    def test_round_trips_with_conditions(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0, "close": 1.085},
            expected_long_signal=True,
            condition_tolerances={"close": 0.0005},
        )
        assert example.condition_tolerances == {"close": 0.0005}

    def test_json_round_trip(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"close": 1.085},
            expected_long_signal=True,
            condition_tolerances={"close": 0.0005},
        )
        rebuilt = AcceptanceExample.model_validate_json(example.model_dump_json())
        assert rebuilt == example

    def test_set_without_conditions_is_rejected(self) -> None:
        with pytest.raises(ValidationError):
            AcceptanceExample(
                example_id="ex1",
                given="g",
                expect="e",
                condition_tolerances={"close": 0.0005},
            )

    def test_key_not_present_in_conditions_is_rejected(self) -> None:
        with pytest.raises(ValidationError):
            AcceptanceExample(
                example_id="ex1",
                given="g",
                expect="e",
                conditions={"rsi": 27.0},
                expected_long_signal=True,
                condition_tolerances={"close": 0.0005},
            )

    def test_empty_dict_is_rejected(self) -> None:
        with pytest.raises(ValidationError):
            AcceptanceExample(
                example_id="ex1",
                given="g",
                expect="e",
                conditions={"rsi": 27.0},
                expected_long_signal=True,
                condition_tolerances={},
            )

    def test_non_positive_value_is_rejected(self) -> None:
        with pytest.raises(ValidationError):
            AcceptanceExample(
                example_id="ex1",
                given="g",
                expect="e",
                conditions={"rsi": 27.0},
                expected_long_signal=True,
                condition_tolerances={"rsi": 0.0},
            )

    def test_negative_value_is_rejected(self) -> None:
        with pytest.raises(ValidationError):
            AcceptanceExample(
                example_id="ex1",
                given="g",
                expect="e",
                conditions={"rsi": 27.0},
                expected_long_signal=True,
                condition_tolerances={"rsi": -0.5},
            )

    def test_bool_value_is_rejected(self) -> None:
        with pytest.raises(ValidationError):
            AcceptanceExample(
                example_id="ex1",
                given="g",
                expect="e",
                conditions={"rsi": 27.0},
                expected_long_signal=True,
                condition_tolerances={"rsi": True},
            )

    def test_none_stays_valid_alongside_structured_conditions(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_long_signal=True,
        )
        assert example.condition_tolerances is None


class TestAcceptanceExampleConditionToleranceCeiling:
    """Audit finding F6 (Judgment Day round 2) / cross-agent Judgment Day
    round 1, finding B1 (design.md § "B1 + B2"): a `condition_tolerances`
    value must not exceed a ceiling computed from that key's own
    DECLARED scale kind (change `rtb-flow-condition-scale-declaration`)
    or, undeclared, its strict price-grade fallback.

    R2-B (CRITICAL, design-round2.md § R2-B) moved this ceiling check OUT
    of `AcceptanceExample`'s own `model_validator` (this shape layer) and
    into `rtb.flow.validator.validate_strategy_design_for_registration()`
    -- enforcing it HERE meant it ran on every `StrategyDesign.model_
    validate_json()` read-back, permanently bricking an already-
    registered design whose stored tolerance was legal under an older
    (or absent) ceiling. `test_flow_validator.py`'s
    `TestConditionToleranceCeiling` now owns the REJECTION tests; this
    class instead PINS that the shape layer accepts an out-of-scale
    value unconditionally (proving a grandfathered design loads)."""

    def test_out_of_scale_value_no_longer_rejected_at_shape_layer(self) -> None:
        """R2-B: construction alone must NOT reject this -- only
        `validate_strategy_design_for_registration()` does, and only at
        the authoring/registration boundary, never on read-back. `1000.0`
        is far above the ceiling for `conditions={"rsi": 27.0}`
        UNDECLARED (`clamp(0.002 * 27.0, ...) == 0.054`, RE-PINNED for
        change `rtb-flow-condition-scale-declaration`, audit finding
        R2-S2 -- was `clamp(0.02 * 27.0, ...) == 0.54` under the retired
        flat 2% factor) under either the old flat `1.0`, the retired flat
        2%, or the current scale-keyed ceiling -- construction must
        still succeed regardless."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_long_signal=True,
            condition_tolerances={"rsi": 1000.0},
        )
        assert example.condition_tolerances == {"rsi": 1000.0}

    def test_close_scale_tolerance_above_the_proportional_ceiling_no_longer_rejected(
        self,
    ) -> None:
        """R2-B: the exact reproduced FX-scale exploit (`condition_
        tolerances={"close": 1.0}` against `conditions={"close": 1.085}`)
        must still CONSTRUCT -- the shape layer no longer bounds it at
        all; `validate_strategy_design_for_registration()` is the only
        gate now. RE-PINNED (change `rtb-flow-condition-scale-
        declaration`, audit finding R2-S2): `1.0` is `~46x` the retired
        flat-2% ceiling (`~0.0217`) and `~460x` the CURRENT undeclared
        strict-price-grade ceiling (`~0.00217`)."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"close": 1.085},
            expected_long_signal=True,
            condition_tolerances={"close": 1.0},
        )
        assert example.condition_tolerances == {"close": 1.0}

    def test_legitimate_tightening_value_below_the_ceiling_is_still_accepted(self) -> None:
        """Control: the legitimate use case (a design stating it needs
        TIGHTER precision than the default provides) must keep working
        unmodified."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 70.0},
            expected_long_signal=True,
            condition_tolerances={"rsi": 0.01},
        )
        assert example.condition_tolerances == {"rsi": 0.01}


class TestAcceptanceExampleConditionScales:
    """Change `rtb-flow-condition-scale-declaration`, Slice A (schema
    only, behavior-inert): `AcceptanceExample.condition_scales` is an
    OPTIONAL, additive `Mapping[str, ConditionScale]`. Its only rules
    here are shape rules -- non-empty when present, and every key must
    also be a key of `conditions` -- mirroring `condition_tolerances`'s
    own subset check. Slice B (not this slice) is what makes the
    DECLARED scale actually change evaluator/validator behavior."""

    def test_declaration_accepted_for_a_subset_of_condition_keys(self) -> None:
        """Spec scenario: "Declaration accepted for a subset of
        condition keys" -- `conditions` includes "close" and "rsi_14";
        `condition_scales` declares only "close"."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"close": 1.085, "rsi_14": 27.0},
            expected_long_signal=True,
            condition_scales={"close": ConditionScale.PRICE},
        )
        assert example.condition_scales == {"close": ConditionScale.PRICE}

    def test_declaration_for_a_key_outside_conditions_is_rejected(self) -> None:
        """Spec scenario: "Declaration for a key outside conditions is
        rejected" -- `conditions` includes only "close"; `condition_
        scales` declares "rsi_14"."""
        with pytest.raises(ValidationError, match="condition_scales"):
            AcceptanceExample(
                example_id="ex1",
                given="g",
                expect="e",
                conditions={"close": 1.085},
                expected_long_signal=True,
                condition_scales={"rsi_14": ConditionScale.INDICATOR},
            )

    def test_absent_declaration_triggers_no_rule(self) -> None:
        """Spec scenario: "Absent declaration triggers no consistency
        rule" -- `condition_scales` unset must not raise, regardless of
        whether `conditions` is set."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"close": 1.085},
            expected_long_signal=True,
        )
        assert example.condition_scales is None

    def test_empty_mapping_is_rejected(self) -> None:
        with pytest.raises(ValidationError, match="condition_scales"):
            AcceptanceExample(
                example_id="ex1",
                given="g",
                expect="e",
                conditions={"close": 1.085},
                expected_long_signal=True,
                condition_scales={},
            )

    def test_condition_scales_without_conditions_is_rejected(self) -> None:
        with pytest.raises(ValidationError, match="condition_scales"):
            AcceptanceExample(
                example_id="ex1",
                given="g",
                expect="e",
                condition_scales={"close": ConditionScale.PRICE},
            )

    def test_all_three_scale_kinds_are_accepted(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"close": 1.085, "rsi_14": 27.0, "macd_hist": 0.0002},
            expected_long_signal=True,
            condition_scales={
                "close": ConditionScale.PRICE,
                "rsi_14": ConditionScale.INDICATOR,
                "macd_hist": ConditionScale.ZERO_CENTERED,
            },
        )
        assert example.condition_scales == {
            "close": ConditionScale.PRICE,
            "rsi_14": ConditionScale.INDICATOR,
            "macd_hist": ConditionScale.ZERO_CENTERED,
        }


class TestExplicitDomainConditionScaleMembers:
    """Change `rtb-flow-indicator-domain-declaration` (design.md §
    "Decision 2 (P0-1)"), tasks.md 5.1: `PERCENT_0_100`, `UNIT_INTERVAL`,
    `CORRELATION` are ADDITIVE values of the already-v2-gated `condition_
    scales` field -- shape-layer construction accepts them exactly like
    every other `ConditionScale` member, with no new validator (the
    subset-of-`conditions` rule already covers them, unchanged)."""

    def test_all_three_explicit_domain_members_are_accepted(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi_14": 70.0, "stoch_k": 0.72, "corr_20": 0.85},
            expected_long_signal=True,
            condition_scales={
                "rsi_14": ConditionScale.PERCENT_0_100,
                "stoch_k": ConditionScale.UNIT_INTERVAL,
                "corr_20": ConditionScale.CORRELATION,
            },
        )
        assert example.condition_scales == {
            "rsi_14": ConditionScale.PERCENT_0_100,
            "stoch_k": ConditionScale.UNIT_INTERVAL,
            "corr_20": ConditionScale.CORRELATION,
        }

    def test_explicit_domain_members_round_trip_through_json(self) -> None:
        """Task 5.1: the three new members construct and round-trip
        through `model_validate_json()` -- ordinary construction, not
        yet a "grandfathered read-back" concern (they are new, never
        legacy), but round-tripping through JSON pins the `StrEnum`
        VALUE (not just the Python identity) survives serialization."""
        design = _valid_design(
            acceptance_examples=(
                AcceptanceExample(
                    example_id="ex1",
                    given="g",
                    expect="e",
                    conditions={"rsi_14": 70.0, "stoch_k": 0.72, "corr_20": 0.85},
                    expected_long_signal=True,
                    condition_scales={
                        "rsi_14": ConditionScale.PERCENT_0_100,
                        "stoch_k": ConditionScale.UNIT_INTERVAL,
                        "corr_20": ConditionScale.CORRELATION,
                    },
                ),
            ),
            schema_version=2,
        )
        rebuilt = StrategyDesign.model_validate_json(design.model_dump_json())
        assert rebuilt == design
        assert rebuilt.acceptance_examples[0].condition_scales == {
            "rsi_14": ConditionScale.PERCENT_0_100,
            "stoch_k": ConditionScale.UNIT_INTERVAL,
            "corr_20": ConditionScale.CORRELATION,
        }

    def test_legacy_indicator_value_still_constructs_and_round_trips(self) -> None:
        """Spec scenario "Legacy indicator value still constructs":
        `condition_scales={"rsi_14": "indicator"}` remains a legal,
        constructible value FOREVER (R2-B lesson) -- read via ordinary
        construction AND via `StrategyDesign.model_validate_json()`,
        simulating a design ALREADY persisted with this exact shape."""
        design = _valid_design(
            acceptance_examples=(
                AcceptanceExample(
                    example_id="ex1",
                    given="g",
                    expect="e",
                    conditions={"rsi_14": 70.0},
                    expected_long_signal=True,
                    condition_scales={"rsi_14": ConditionScale.INDICATOR},
                ),
            ),
            schema_version=2,
        )
        stored_json = design.model_dump_json()
        assert "indicator" in stored_json
        rebuilt = StrategyDesign.model_validate_json(stored_json)
        assert rebuilt == design
        assert rebuilt.acceptance_examples[0].condition_scales == {
            "rsi_14": ConditionScale.INDICATOR
        }


class TestConditionScaleDocstringRoutesUnboundedReadings:
    """Change `rtb-flow-earned-ceiling-and-evidence-floor` (design.md §
    "Decision 3 (F3)"), tasks.md 3.1, 5.7: `ConditionScale`'s docstring
    states where an UNBOUNDED reading belongs, and states explicitly that
    no member is added for an unbounded oscillator (CCI, the MACD line).
    Asserts the ROUTING WORDS are present, not the whole prose, mirroring
    this codebase's own `__doc__`-normalisation convention (`test_storage_
    attestation.py`'s `MigrationLedgerMismatchError.__doc__` pattern)."""

    def _normalized_docstring(self) -> str:
        return " ".join((ConditionScale.__doc__ or "").split())

    def test_docstring_routes_unbounded_readings_away_from_zero_to_price(self) -> None:
        docstring = self._normalized_docstring()
        assert "price" in docstring
        assert "stays away from zero" in docstring

    def test_docstring_routes_unbounded_readings_crossing_zero_to_zero_centered(self) -> None:
        docstring = self._normalized_docstring()
        assert "zero_centered" in docstring
        assert "crosses zero" in docstring

    def test_docstring_names_cci_and_states_why_no_member_is_added(self) -> None:
        docstring = self._normalized_docstring()
        assert "CCI" in docstring
        assert "NO member is added" in docstring
        assert "false domain declaration" in docstring


class TestLegacyDesignsSurviveReadBackWithoutConditionScales:
    """Change `rtb-flow-condition-scale-declaration`, Slice A, task 1.4:
    every `strategy_designs` row persisted BEFORE this change has no
    `condition_scales` key anywhere in its `design_json`. Because the
    field is optional and its absence triggers no validator, that JSON
    must still construct unchanged via `StrategyDesign.model_validate_
    json()` -- read-back IS construction (see `TestGrandfatheredDesigns
    SurviveReadBack`'s own docstring above for the full rationale)."""

    def test_legacy_json_without_condition_scales_still_constructs(self) -> None:
        design = _valid_design(
            acceptance_examples=(
                AcceptanceExample(
                    example_id="ex1",
                    given="price crosses above 1.085",
                    expect="opens long",
                    conditions={"close": 1.085},
                    expected_long_signal=True,
                    condition_tolerances={"close": 0.5},
                ),
            )
        )
        # `exclude_none=True` faithfully simulates a genuinely pre-change
        # stored row: the `condition_scales` KEY is entirely absent from
        # the JSON text, not merely set to `null` -- a real row persisted
        # before this field existed never had the key in the first
        # place.
        legacy_json = design.model_dump_json(exclude_none=True)
        assert "condition_scales" not in legacy_json
        rebuilt = StrategyDesign.model_validate_json(legacy_json)
        assert rebuilt == design
        assert rebuilt.acceptance_examples[0].condition_scales is None


class TestTraceabilityEntryAdditiveExtension:
    """Slice 3 -- `TraceabilityEntry` gains three optional fields. Every
    EXISTING Slice 1/2 schema-only construction stays valid unchanged."""

    def test_existing_schema_only_construction_is_unchanged(self) -> None:
        entry = TraceabilityEntry(
            requirement="entry signal", code_ref="signals.entry", evidence="n/a"
        )
        assert entry.requirement == "entry signal"
        assert entry.code_ref == "signals.entry"
        assert entry.evidence == "n/a"
        assert entry.static_check_codes is None
        assert entry.semantic_verdict is None
        assert entry.verification_record_ids is None

    def test_structured_entry_round_trips_with_all_three_fields_set(self) -> None:
        entry = TraceabilityEntry(
            requirement="entry signal",
            code_ref="signals.entry",
            evidence="VERIFIED: 2 static check(s) passed",
            static_check_codes=("TRADE_BYPASS", "POSITION_BYPASS"),
            semantic_verdict="VERIFIED",
            verification_record_ids=(1, 2, 3),
        )
        assert entry.static_check_codes == ("TRADE_BYPASS", "POSITION_BYPASS")
        assert entry.semantic_verdict == "VERIFIED"
        assert entry.verification_record_ids == (1, 2, 3)

    def test_structured_entry_json_round_trip(self) -> None:
        entry = TraceabilityEntry(
            requirement="entry signal",
            code_ref="signals.entry",
            evidence="n/a",
            static_check_codes=("TRADE_BYPASS",),
            semantic_verdict="NOT_APPLICABLE",
            verification_record_ids=(),
        )
        rebuilt = TraceabilityEntry.model_validate_json(entry.model_dump_json())
        assert rebuilt == entry


class TestAcceptanceExampleIdUniqueness:
    """Judgment-Day round 1, MEDIUM group: `example_id` keys the verdict
    map `rtb.flow.semantics` builds, so a repeated id made the later
    example silently overwrite the earlier one's verdict. Since the
    overall outcome is computed from that map's VALUES, a REFUTED
    example could be erased by a later duplicate that happened to
    verify, flipping the whole design to VERIFIED."""

    def test_duplicate_example_id_is_rejected(self) -> None:
        with pytest.raises(ValidationError, match="duplicate example_id"):
            _valid_design(
                acceptance_examples=(
                    AcceptanceExample(
                        example_id="ex1",
                        given="RSI drops below 30",
                        expect="opens long",
                        conditions={"rsi": 27.0},
                        expected_long_signal=True,
                    ),
                    AcceptanceExample(
                        example_id="ex1",
                        given="RSI drops below 30 again",
                        expect="opens long again",
                        conditions={"rsi": 28.0},
                        expected_long_signal=True,
                    ),
                )
            )

    def test_distinct_example_ids_are_accepted(self) -> None:
        design = _valid_design(
            acceptance_examples=(
                AcceptanceExample(example_id="ex1", given="a", expect="b"),
                AcceptanceExample(example_id="ex2", given="c", expect="d"),
            )
        )
        assert [example.example_id for example in design.acceptance_examples] == ["ex1", "ex2"]


class TestExecutionSettingsContinuousExposureCeiling:
    """`execution.max_continuous_exposure_bars` (2026-08-03) ships its own
    bool rejection and a `ge=1` bound, mirroring `max_positions`. Judgment
    Day round 1 flagged that neither had a model-level test -- coverage
    existed only indirectly through the semantics suite, which never
    passes a bool, a zero or a negative."""

    def _execution(self, **overrides: object) -> ExecutionSettings:
        fields: dict[str, object] = dict(
            evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1
        )
        fields.update(overrides)
        return ExecutionSettings(**fields)

    def test_defaults_to_undeclared(self) -> None:
        assert self._execution().max_continuous_exposure_bars is None

    def test_accepts_a_positive_ceiling(self) -> None:
        assert self._execution(max_continuous_exposure_bars=12).max_continuous_exposure_bars == 12

    def test_rejects_bool(self) -> None:
        """`True` is an `int` in Python, so without the explicit
        rejection it would silently become a ceiling of one bar."""
        with pytest.raises(ValidationError, match="max_continuous_exposure_bars"):
            self._execution(max_continuous_exposure_bars=True)

    def test_rejects_zero_and_negative(self) -> None:
        for value in (0, -1):
            with pytest.raises(ValidationError):
                self._execution(max_continuous_exposure_bars=value)


class TestAnUnreachableExampleIsAllowedOnPurpose:
    """A DECISION PIN on a deliberate non-refusal.

    An example whose `conditions` describe a bar the instrument never
    prints contributes no evidence and never will -- the reason is the
    market, not the window. It stays legal anyway, and this class exists
    so that a future refusal has to argue with a test instead of sliding
    in as a tidy-up.

    Two reasons it must stay legal. Reachability depends on the
    INSTRUMENT, which the shape layer cannot see: the sizing example
    below is inert on EURUSD H1/H4 and perfectly ordinary on something
    whose stop distance can outrun the risk budget. And `design_json` is
    write-once (migration 016), so a rule that refuses on construction
    also refuses on READ-BACK and permanently bricks every stored design
    that carried such an example -- the exact R2-B failure mode that
    moved B1/B3/B5 out of this module.

    Delete this only by stating what decided it. The signal an author is
    meant to act on is `example_match_counts`, reported per example by
    `verify_semantic` and `freeze_and_mint`; a zero there is the finding,
    and it is advisory by design.
    """

    def _unreachable(self) -> AcceptanceExample:
        # Matches only a bar where a breakout could not be sized at the
        # declared cash risk. On EURUSD that needs `2 * ATR` past roughly
        # 500 pips; measured zero matches across ten in-sample runs on
        # two timeframes.
        return AcceptanceExample(
            example_id="no-entry-when-risk-cannot-be-sized",
            given="A breakout the declared cash risk cannot size.",
            expect="The evaluator reports no long signal.",
            conditions={"above_upper": 1.0, "flat": 1.0, "sized": 0.0},
            expected_long_signal=False,
        )

    def test_it_constructs(self) -> None:
        assert self._unreachable().is_structured is True

    def test_it_survives_a_json_round_trip(self) -> None:
        """Read-back is construction. A refusal added later would reject
        an already-stored, already-minted design on the next
        `verify_*`/`freeze_and_mint` call, with no repair path."""
        example = self._unreachable()
        restored = AcceptanceExample.model_validate_json(example.model_dump_json())
        assert restored == example

    def test_a_design_carrying_only_that_example_is_still_a_design(self) -> None:
        """`acceptance_examples` has `min_length=1` and nothing inspects
        reachability, so this is the minimum legal design shape even
        though its single example can never match."""
        design = StrategyDesign(
            schema_version=2,
            strategy_id="unreachable-example-design",
            market=MarketSpec(symbol="EURUSD", timeframe="H4"),
            behavior="Pins that reachability is not a shape-layer concern.",
            signals=SignalSpec(entry_description="e", exit_description="x"),
            risk=PositionSizing(
                mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=50.0
            ),
            execution=ExecutionSettings(
                evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1
            ),
            required_capabilities=(),
            parameters=(),
            assumptions=(),
            acceptance_examples=(self._unreachable(),),
        )
        assert len(design.acceptance_examples) == 1


class TestDesignLevelDirectionDeclaration:
    """Feature `reusable-strategy-library`, work unit T4a.

    `StrategyDesign.declared_directions` is the OPTIONAL, immutable declaration
    that gives the reusable library a direction authority to consult at all.
    What is pinned here is the SHAPE contract: absent means unknown (never "no
    direction"), a declaration is canonicalized so the persisted bytes are a
    function of the declared SET rather than of the author's casing or ordering
    (`design_json` is write-once and `mint_generated_candidate()` byte-compares a
    fresh dump against the stored text), and read-back stays constructible
    forever. The VERDICT rules -- which direction a published version may
    actually be reused for -- belong to `rtb.strategy_library` and are pinned in
    `test_strategy_library_preview.py`.
    """

    def test_absent_means_unknown_and_is_not_a_claim(self) -> None:
        assert _valid_design().declared_directions is None

    def test_a_declared_direction_is_kept_and_survives_a_json_round_trip(self) -> None:
        design = _valid_design(declared_directions=["LONG"])

        assert design.declared_directions == (Direction.LONG,)
        restored = StrategyDesign.model_validate_json(design.model_dump_json())
        assert restored.declared_directions == (Direction.LONG,)

    def test_the_declaration_is_canonicalized_regardless_of_case_and_order(self) -> None:
        """`long`/`LONG`/`Long` are one declaration, and the order is the enum's.

        Both halves matter for the same reason: the design document is hashed
        into the library provenance chain and byte-compared at mint, so two
        spellings of one declaration must not be two different designs.
        """
        declared = _valid_design(declared_directions=["short", "LONG", "Long"])

        assert declared.declared_directions == (Direction.LONG, Direction.SHORT)
        assert declared.model_dump_json() == _valid_design(
            declared_directions=["LONG", "SHORT"]
        ).model_dump_json()

    def test_an_empty_declaration_is_refused_because_absence_already_says_unknown(self) -> None:
        with pytest.raises(ValidationError):
            _valid_design(declared_directions=[])

    @pytest.mark.parametrize(
        "declared",
        [
            ["BOTH"],
            ["LONG", "SIDEWAYS"],
            ["long_signal"],
            [1],
            [None],
            "LONG",
            "long",
            {"LONG": True},
        ],
    )
    def test_anything_that_is_not_a_closed_direction_name_is_refused(
        self, declared: object
    ) -> None:
        """A bare string is refused as well: `"LONG"` is a sequence of
        characters, so accepting it would silently declare `L`, `O`, `N`, `G`."""
        with pytest.raises(ValidationError):
            _valid_design(declared_directions=declared)

    def test_the_other_direction_may_be_declared_without_any_evidence(self) -> None:
        """The DECLARATION is not evidence, and the shape layer does not pretend
        otherwise: a `SHORT` declaration with no `expected_short_signal` example
        is a legal design. The library reports it `unknown` for reuse rather than
        refusing the author, because a declaration is what the human confirmed
        and its verification is a separate, later question."""
        design = _valid_design(declared_directions=["SHORT"])

        assert design.declared_directions == (Direction.SHORT,)
        assert all(
            example.expected_short_signal is None for example in design.acceptance_examples
        )

    def test_a_design_minted_before_the_field_existed_reads_back_unchanged(self) -> None:
        """A stored document with NO `declared_directions` key is the legacy case
        and must stay constructible -- the R2-B rule every additive field here
        follows, since `design_json` is write-once and read-back IS construction."""
        legacy = _valid_design().model_dump_json().replace(
            '"declared_directions":null,', "", 1
        )
        assert '"declared_directions"' not in legacy

        restored = StrategyDesign.model_validate_json(legacy)

        assert restored.declared_directions is None
        assert restored.strategy_id == "rsi-cross-01"

    def test_the_request_directions_do_not_become_the_design_declaration(self) -> None:
        """`StrategyRequest.directions` is authoring INTENT and is not persisted
        into the design. The two must stay separable, or the library would read a
        direction out of a request nobody confirmed as a design fact."""
        request = _valid_request(directions=frozenset({Direction.LONG, Direction.SHORT}))

        assert request.directions == frozenset({Direction.LONG, Direction.SHORT})
        assert _valid_design().declared_directions is None
