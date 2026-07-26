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
    """Audit finding F6 (Judgment Day round 2): an explicit
    `condition_tolerances` value used to have NO upper bound at all --
    `condition_tolerances={"rsi": 1000.0}` matched literally any
    observed reading, reopening the exact "a wrong reading reads as a
    match" hole `rtb.flow.semantics`'s own default-tolerance ceiling
    (`_CONDITION_MAXIMUM_TOLERANCE`, 1.0) exists to close. This shape
    gate rejects a value that would loosen matching beyond that ceiling
    at construction time -- the abusive design in the audit finding can
    no longer even be REGISTERED."""

    def test_value_exceeding_the_ceiling_is_rejected(self) -> None:
        with pytest.raises(ValidationError, match="must not exceed"):
            AcceptanceExample(
                example_id="ex1",
                given="g",
                expect="e",
                conditions={"rsi": 27.0},
                expected_long_signal=True,
                condition_tolerances={"rsi": 1000.0},
            )

    def test_value_exactly_at_the_ceiling_is_accepted(self) -> None:
        """Boundary control: the ceiling itself (1.0) is a legal value --
        only values ABOVE it are rejected."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 27.0},
            expected_long_signal=True,
            condition_tolerances={"rsi": 1.0},
        )
        assert example.condition_tolerances == {"rsi": 1.0}

    def test_legitimate_tightening_value_below_the_ceiling_is_still_accepted(self) -> None:
        """Control: the legitimate use case (a design stating it needs
        TIGHTER precision than the default provides) must keep working
        unmodified -- only an abusive WIDENING past the ceiling is newly
        rejected."""
        example = AcceptanceExample(
            example_id="ex1",
            given="g",
            expect="e",
            conditions={"rsi": 70.0},
            expected_long_signal=True,
            condition_tolerances={"rsi": 0.01},
        )
        assert example.condition_tolerances == {"rsi": 0.01}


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
