"""Tests for `rtb.flow.fingerprint` (change `rtb-flow-generation-front`,
Slice 5, design-slice5.md § 3, § 9.1) -- the pure `strategy_fingerprint()`
primitive: determinism, order-independence, structural-independence from
prose/values, discrimination on every structural input, empty-collection
edge cases, and a regression-anchored version-tag pin.

No DB, no clock, no randomness -- every case constructs a `StrategyDesign`
directly, mirroring `test_flow_authoring.py`'s own `_design()` helper
style."""

from __future__ import annotations

import hashlib
import json
import re

from rtb.flow.fingerprint import FINGERPRINT_VERSION, strategy_fingerprint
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

_HEX64 = re.compile(r"[0-9a-f]{64}")


def _parameter(name: str = "FastPeriod", **overrides: object) -> ParameterDefinition:
    fields: dict[str, object] = dict(
        name=name,
        type=ParameterType.INT,
        default=10,
        minimum=2,
        maximum=50,
        step=1,
        optimizable=True,
    )
    fields.update(overrides)
    return ParameterDefinition(**fields)


def _capability(name: str = "WebRequest", **overrides: object) -> CapabilityDefinition:
    fields: dict[str, object] = dict(name=name, tier=CapabilityTier.NATIVE, rationale="x")
    fields.update(overrides)
    return CapabilityDefinition(**fields)


def _design(
    *,
    strategy_id: str = "fingerprint-design-01",
    symbol: str = "EURUSD",
    timeframe: str = "M15",
    evaluate_on: EvaluationTiming = EvaluationTiming.CLOSED_BAR,
    sizing_mode: PositionSizingMode = PositionSizingMode.FIXED_CASH_RISK,
    risk_per_trade: float = 100.0,
    fixed_lot: float | None = None,
    max_positions: int = 1,
    capabilities: tuple[CapabilityDefinition, ...] = (),
    parameters: tuple[ParameterDefinition, ...] = (),
    behavior: str = "Buys on RSI oversold cross.",
    entry_description: str = "RSI(14) < 30",
    exit_description: str = "RSI(14) > 70",
    assumptions: tuple[str, ...] = ("spread < 2 pips",),
) -> StrategyDesign:
    if sizing_mode is PositionSizingMode.FIXED_CASH_RISK:
        risk = PositionSizing(mode=sizing_mode, risk_per_trade=risk_per_trade)
    else:
        risk = PositionSizing(mode=sizing_mode, fixed_lot=fixed_lot or 0.1)
    return StrategyDesign(
        schema_version=1,
        strategy_id=strategy_id,
        market=MarketSpec(symbol=symbol, timeframe=timeframe),
        behavior=behavior,
        signals=SignalSpec(entry_description=entry_description, exit_description=exit_description),
        risk=risk,
        execution=ExecutionSettings(evaluate_on=evaluate_on, max_positions=max_positions),
        required_capabilities=capabilities,
        parameters=parameters,
        assumptions=assumptions,
        acceptance_examples=(
            AcceptanceExample(example_id="ex1", given="RSI drops below 30", expect="opens long"),
        ),
    )


class TestDeterminism:
    def test_same_design_yields_identical_fingerprint_across_calls(self) -> None:
        design = _design(parameters=(_parameter(),), capabilities=(_capability(),))

        first = strategy_fingerprint(design)
        second = strategy_fingerprint(design)

        assert first == second
        assert _HEX64.fullmatch(first)

    def test_equivalent_but_separately_constructed_designs_match(self) -> None:
        first = strategy_fingerprint(_design(parameters=(_parameter(),)))
        second = strategy_fingerprint(_design(parameters=(_parameter(),)))

        assert first == second


class TestOrderIndependence:
    def test_reordering_parameters_does_not_change_fingerprint(self) -> None:
        a = _parameter(name="Alpha")
        b = _parameter(name="Beta")

        forward = strategy_fingerprint(_design(parameters=(a, b)))
        reversed_ = strategy_fingerprint(_design(parameters=(b, a)))

        assert forward == reversed_

    def test_reordering_capabilities_does_not_change_fingerprint(self) -> None:
        cap_a = _capability(name="Alpha")
        cap_b = _capability(name="Beta")

        forward = strategy_fingerprint(_design(capabilities=(cap_a, cap_b)))
        reversed_ = strategy_fingerprint(_design(capabilities=(cap_b, cap_a)))

        assert forward == reversed_


class TestStructuralIndependenceFromProse:
    def test_behavior_prose_is_excluded(self) -> None:
        base = strategy_fingerprint(_design(behavior="Buys on RSI oversold cross."))
        changed = strategy_fingerprint(_design(behavior="Completely different wording entirely."))

        assert base == changed

    def test_signal_descriptions_are_excluded(self) -> None:
        base = strategy_fingerprint(_design(entry_description="RSI(14) < 30"))
        changed = strategy_fingerprint(_design(entry_description="Something else entirely"))

        assert base == changed

    def test_assumptions_are_excluded(self) -> None:
        base = strategy_fingerprint(_design(assumptions=("spread < 2 pips",)))
        changed = strategy_fingerprint(_design(assumptions=("wildly different assumption",)))

        assert base == changed

    def test_strategy_id_is_excluded(self) -> None:
        base = strategy_fingerprint(_design(strategy_id="design-one"))
        changed = strategy_fingerprint(_design(strategy_id="a-totally-different-slug"))

        assert base == changed

    def test_acceptance_examples_are_excluded(self) -> None:
        design_a = _design(strategy_id="design-examples-a")
        design_b = _design(strategy_id="design-examples-b")
        object.__setattr__(
            design_b,
            "acceptance_examples",
            (
                AcceptanceExample(
                    example_id="different", given="different given", expect="different expect"
                ),
            ),
        )

        assert strategy_fingerprint(design_a) == strategy_fingerprint(design_b)


class TestIndependenceFromValuesAndRanges:
    def test_parameter_numeric_fields_are_excluded(self) -> None:
        base = strategy_fingerprint(
            _design(parameters=(_parameter(default=10, minimum=2, maximum=50, step=1),))
        )
        changed = strategy_fingerprint(
            _design(parameters=(_parameter(default=20, minimum=5, maximum=99, step=3),))
        )

        assert base == changed

    def test_parameter_optimizable_flag_is_excluded(self) -> None:
        base = strategy_fingerprint(_design(parameters=(_parameter(optimizable=True),)))
        changed = strategy_fingerprint(_design(parameters=(_parameter(optimizable=False),)))

        assert base == changed

    def test_risk_per_trade_value_is_excluded(self) -> None:
        base = strategy_fingerprint(_design(risk_per_trade=100.0))
        changed = strategy_fingerprint(_design(risk_per_trade=250.0))

        assert base == changed

    def test_fixed_lot_value_is_excluded(self) -> None:
        base = strategy_fingerprint(
            _design(sizing_mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1)
        )
        changed = strategy_fingerprint(
            _design(sizing_mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.5)
        )

        assert base == changed

    def test_max_positions_value_is_excluded(self) -> None:
        base = strategy_fingerprint(_design(max_positions=1))
        changed = strategy_fingerprint(_design(max_positions=5))

        assert base == changed

    def test_capability_tier_and_rationale_are_excluded(self) -> None:
        base = strategy_fingerprint(
            _design(capabilities=(_capability(tier=CapabilityTier.NATIVE, rationale="x"),))
        )
        changed = strategy_fingerprint(
            _design(capabilities=(_capability(tier=CapabilityTier.CUSTOM, rationale="y"),))
        )

        assert base == changed


class TestDiscrimination:
    def test_symbol_change_yields_different_fingerprint(self) -> None:
        base = strategy_fingerprint(_design(symbol="EURUSD"))
        changed = strategy_fingerprint(_design(symbol="EURUSD.m"))

        assert base != changed

    def test_timeframe_change_yields_different_fingerprint(self) -> None:
        base = strategy_fingerprint(_design(timeframe="M15"))
        changed = strategy_fingerprint(_design(timeframe="H1"))

        assert base != changed

    def test_evaluate_on_change_yields_different_fingerprint(self) -> None:
        base = strategy_fingerprint(_design(evaluate_on=EvaluationTiming.CLOSED_BAR))
        changed = strategy_fingerprint(_design(evaluate_on=EvaluationTiming.TICK))

        assert base != changed

    def test_sizing_mode_change_yields_different_fingerprint(self) -> None:
        base = strategy_fingerprint(_design(sizing_mode=PositionSizingMode.FIXED_CASH_RISK))
        changed = strategy_fingerprint(
            _design(sizing_mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1)
        )

        assert base != changed

    def test_capability_name_change_yields_different_fingerprint(self) -> None:
        base = strategy_fingerprint(_design(capabilities=(_capability(name="WebRequest"),)))
        changed = strategy_fingerprint(_design(capabilities=(_capability(name="FileWrite"),)))

        assert base != changed

    def test_parameter_name_change_yields_different_fingerprint(self) -> None:
        base = strategy_fingerprint(_design(parameters=(_parameter(name="FastPeriod"),)))
        changed = strategy_fingerprint(_design(parameters=(_parameter(name="SlowPeriod"),)))

        assert base != changed

    def test_parameter_type_change_yields_different_fingerprint(self) -> None:
        base = strategy_fingerprint(
            _design(
                parameters=(
                    _parameter(type=ParameterType.INT, default=10, minimum=2, maximum=50, step=1),
                )
            )
        )
        changed = strategy_fingerprint(
            _design(
                parameters=(
                    _parameter(
                        type=ParameterType.DOUBLE, default=10.0, minimum=2.0, maximum=50.0, step=1.0
                    ),
                )
            )
        )

        assert base != changed


class TestEmptyCollectionEdgeCases:
    def test_zero_parameters_and_zero_capabilities_produce_a_stable_hash(self) -> None:
        design = _design(parameters=(), capabilities=())

        fingerprint = strategy_fingerprint(design)

        assert _HEX64.fullmatch(fingerprint)
        assert strategy_fingerprint(design) == fingerprint

    def test_zero_parameters_serializes_as_empty_json_array(self) -> None:
        design = _design(parameters=(), capabilities=(_capability(),))
        payload = {
            "v": FINGERPRINT_VERSION,
            "symbol": design.market.symbol,
            "timeframe": design.market.timeframe,
            "evaluate_on": design.execution.evaluate_on.value,
            "sizing_mode": design.risk.mode.value,
            "capabilities": sorted(c.name for c in design.required_capabilities),
            "parameters": [],
        }
        expected = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

        assert strategy_fingerprint(design) == expected

    def test_zero_capabilities_serializes_as_empty_json_array(self) -> None:
        design = _design(parameters=(_parameter(),), capabilities=())
        payload = {
            "v": FINGERPRINT_VERSION,
            "symbol": design.market.symbol,
            "timeframe": design.market.timeframe,
            "evaluate_on": design.execution.evaluate_on.value,
            "sizing_mode": design.risk.mode.value,
            "capabilities": [],
            "parameters": sorted([p.name, p.type.value] for p in design.parameters),
        }
        expected = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

        assert strategy_fingerprint(design) == expected

    def test_single_parameter_and_single_capability_produce_a_stable_hash(self) -> None:
        design = _design(parameters=(_parameter(),), capabilities=(_capability(),))

        fingerprint = strategy_fingerprint(design)

        assert _HEX64.fullmatch(fingerprint)
        assert strategy_fingerprint(design) == fingerprint


class TestVersionTag:
    def test_hashed_payload_includes_the_version_tag_regression_anchor(self) -> None:
        design = _design(
            symbol="EURUSD",
            timeframe="M15",
            evaluate_on=EvaluationTiming.CLOSED_BAR,
            sizing_mode=PositionSizingMode.FIXED_CASH_RISK,
            capabilities=(),
            parameters=(_parameter(name="FastPeriod", type=ParameterType.INT),),
        )
        expected_payload = {
            "v": 1,
            "symbol": "EURUSD",
            "timeframe": "M15",
            "evaluate_on": "closed_bar",
            "sizing_mode": "fixed_cash_risk",
            "capabilities": [],
            "parameters": [["FastPeriod", "int"]],
        }
        expected = hashlib.sha256(
            json.dumps(expected_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

        assert FINGERPRINT_VERSION == 1
        assert strategy_fingerprint(design) == expected
