"""Tests for `rtb.flow.semantics` (change `rtb-flow-generation-front`,
Slice 3, Unit 3a, task 3.6).

Covers design § "Verdict lattice": every `ExampleVerdict` case
individually; every `SemanticOutcome` combination per the lattice's
first-match-wins order (including the `NOT_APPLICABLE` vs
`INCONCLUSIVE` distinction); anti-lookahead/ownership/risk-sizing
structural violations individually, plus the `tick`-mode anti-lookahead
no-op case and the `lot == 0.0` non-violation case; condition tolerance
boundary (just-inside vs. just-outside); one-contradicting-bar-refutes-
whole-example (fail-closed).
"""

from __future__ import annotations

from pathlib import Path

from rtb.flow.diagnostics import (
    SignalDecision,
    SignalEvalRecord,
    extract_signal_evals,
    parse_diagnostic_log,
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
from rtb.flow.semantics import ExampleVerdict, SemanticOutcome, evaluate_semantics

_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "diagnostics"
_KERNEL_VERSION = "1.0.0"


def _read_fixture(name: str) -> str:
    return (_FIXTURES_DIR / name).read_text(encoding="utf-8")


def _example(**overrides: object) -> AcceptanceExample:
    fields: dict[str, object] = dict(
        example_id="ex1", given="RSI drops below 30", expect="opens long"
    )
    fields.update(overrides)
    return AcceptanceExample(**fields)


def _design(
    *,
    acceptance_examples: tuple[AcceptanceExample, ...] | None = None,
    evaluate_on: EvaluationTiming = EvaluationTiming.CLOSED_BAR,
    max_positions: int = 1,
    risk: PositionSizing | None = None,
) -> StrategyDesign:
    return StrategyDesign(
        schema_version=1,
        strategy_id="semantics-fixture",
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        behavior="Fixture design for rtb.flow.semantics tests.",
        signals=SignalSpec(entry_description="RSI(14) < 30", exit_description="RSI(14) > 70"),
        risk=risk or PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(evaluate_on=evaluate_on, max_positions=max_positions),
        required_capabilities=(
            CapabilityDefinition(name="iRSI", tier=CapabilityTier.NATIVE, rationale="indicator"),
        ),
        parameters=(
            ParameterDefinition(
                name="InpRsiPeriod",
                type=ParameterType.INT,
                default=14,
                minimum=5,
                maximum=30,
                step=1,
                optimizable=True,
            ),
        ),
        assumptions=(),
        acceptance_examples=acceptance_examples
        or (AcceptanceExample(example_id="ex1", given="RSI drops below 30", expect="opens long"),),
    )


def _record(**overrides: object) -> SignalEvalRecord:
    fields: dict[str, object] = dict(
        sequence=1,
        bar_time="2024.01.02 09:45:00",
        shift=1,
        signal=SignalDecision.LONG,
        own_count=0,
        max_positions=1,
        lot=0.10,
        conditions={"rsi": 27.0},
    )
    fields.update(overrides)
    return SignalEvalRecord(**fields)


class TestExampleVerdictUnchecked:
    def test_prose_only_example_is_unchecked(self) -> None:
        design = _design(
            acceptance_examples=(_example(),)
        )
        evaluation = evaluate_semantics(design, ())
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.UNCHECKED


class TestExampleVerdictNotObserved:
    def test_structured_example_with_no_matching_bar_is_not_observed(self) -> None:
        example = _example(conditions={"rsi": 27.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi": 90.0}, signal=SignalDecision.LONG),)
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.NOT_OBSERVED

    def test_missing_condition_key_on_bar_counts_as_no_match(self) -> None:
        example = _example(conditions={"rsi": 27.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"ema": 70.0}, signal=SignalDecision.LONG),)
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.NOT_OBSERVED


class TestExampleVerdictVerified:
    def test_matching_bar_agreeing_with_expectation_is_verified(self) -> None:
        example = _example(conditions={"rsi": 27.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi": 27.0}, signal=SignalDecision.LONG),)
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED

    def test_short_expectation_verified(self) -> None:
        example = _example(conditions={"rsi": 72.0}, expected_short_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi": 72.0}, signal=SignalDecision.SHORT),)
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED


class TestExampleVerdictRefuted:
    def test_matching_bar_contradicting_expectation_is_refuted(self) -> None:
        example = _example(conditions={"rsi": 27.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi": 27.0}, signal=SignalDecision.SHORT),)
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.REFUTED

    def test_one_contradicting_bar_refutes_whole_example_despite_agreeing_bars(self) -> None:
        # Fail-closed: a design does not get to explain away a
        # counter-example by pointing at other bars that happened to
        # agree.
        example = _example(conditions={"rsi": 27.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (
            _record(sequence=1, conditions={"rsi": 27.0}, signal=SignalDecision.LONG),
            _record(sequence=2, conditions={"rsi": 27.0}, signal=SignalDecision.LONG),
            _record(sequence=3, conditions={"rsi": 27.0}, signal=SignalDecision.SHORT),
        )
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.REFUTED


class TestSemanticOutcomeLattice:
    def test_not_applicable_when_every_example_unchecked(self) -> None:
        design = _design(acceptance_examples=(_example(),))
        evaluation = evaluate_semantics(design, ())
        assert evaluation.outcome is SemanticOutcome.NOT_APPLICABLE

    def test_inconclusive_when_structured_example_never_fires(self) -> None:
        example = _example(conditions={"rsi": 27.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi": 90.0}, signal=SignalDecision.LONG),)
        evaluation = evaluate_semantics(design, records)
        assert evaluation.outcome is SemanticOutcome.INCONCLUSIVE

    def test_verified_when_at_least_one_example_verified_and_none_refuted(self) -> None:
        example = _example(conditions={"rsi": 27.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi": 27.0}, signal=SignalDecision.LONG),)
        evaluation = evaluate_semantics(design, records)
        assert evaluation.outcome is SemanticOutcome.VERIFIED

    def test_refuted_when_any_example_refuted_even_if_another_verified(self) -> None:
        verified_example = _example(
            example_id="ex-verified", conditions={"rsi": 27.0}, expected_long_signal=True
        )
        refuted_example = _example(
            example_id="ex-refuted", conditions={"rsi": 72.0}, expected_short_signal=True
        )
        design = _design(acceptance_examples=(verified_example, refuted_example))
        records = (
            _record(sequence=1, conditions={"rsi": 27.0}, signal=SignalDecision.LONG),
            _record(sequence=2, conditions={"rsi": 72.0}, signal=SignalDecision.LONG),
        )
        evaluation = evaluate_semantics(design, records)
        assert evaluation.outcome is SemanticOutcome.REFUTED

    def test_refuted_when_structural_violation_even_if_example_verified(self) -> None:
        example = _example(conditions={"rsi": 27.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (
            _record(sequence=1, conditions={"rsi": 27.0}, signal=SignalDecision.LONG, shift=0),
        )
        evaluation = evaluate_semantics(design, records)
        assert evaluation.outcome is SemanticOutcome.REFUTED
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED


class TestAntiLookaheadStructuralCheck:
    def test_shift_below_one_on_closed_bar_is_violation(self) -> None:
        design = _design(evaluate_on=EvaluationTiming.CLOSED_BAR)
        records = (_record(shift=0),)
        evaluation = evaluate_semantics(design, records)
        assert any("anti-lookahead" in message for message in evaluation.structural_violations)

    def test_shift_at_least_one_is_no_violation(self) -> None:
        design = _design(evaluate_on=EvaluationTiming.CLOSED_BAR)
        records = (_record(shift=1),)
        evaluation = evaluate_semantics(design, records)
        assert not any("anti-lookahead" in message for message in evaluation.structural_violations)

    def test_tick_mode_is_a_no_op(self) -> None:
        design = _design(evaluate_on=EvaluationTiming.TICK)
        records = (_record(shift=0),)
        evaluation = evaluate_semantics(design, records)
        assert not any("anti-lookahead" in message for message in evaluation.structural_violations)


class TestOwnPositionStructuralCheck:
    def test_own_count_exceeding_max_positions_is_violation(self) -> None:
        design = _design(max_positions=1)
        records = (_record(own_count=2, max_positions=1),)
        evaluation = evaluate_semantics(design, records)
        assert any(
            "own-position bound" in message for message in evaluation.structural_violations
        )

    def test_record_max_positions_disagreeing_with_design_is_violation(self) -> None:
        design = _design(max_positions=1)
        records = (_record(own_count=0, max_positions=2),)
        evaluation = evaluate_semantics(design, records)
        assert any(
            "own-position bound" in message for message in evaluation.structural_violations
        )

    def test_own_count_within_bound_and_matching_telemetry_is_no_violation(self) -> None:
        design = _design(max_positions=1)
        records = (_record(own_count=1, max_positions=1),)
        evaluation = evaluate_semantics(design, records)
        assert not any(
            "own-position bound" in message for message in evaluation.structural_violations
        )


class TestRiskSizingStructuralCheck:
    def test_fixed_lot_mismatch_is_violation(self) -> None:
        design = _design(risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10))
        records = (_record(lot=0.50),)
        evaluation = evaluate_semantics(design, records)
        assert any(
            "risk-sizing consistency" in message for message in evaluation.structural_violations
        )

    def test_fixed_lot_match_is_no_violation(self) -> None:
        design = _design(risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10))
        records = (_record(lot=0.10),)
        evaluation = evaluate_semantics(design, records)
        assert not any(
            "risk-sizing consistency" in message for message in evaluation.structural_violations
        )

    def test_lot_zero_is_never_a_violation(self) -> None:
        design = _design(risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10))
        records = (_record(lot=0.0),)
        evaluation = evaluate_semantics(design, records)
        assert not any(
            "risk-sizing consistency" in message for message in evaluation.structural_violations
        )

    def test_fixed_cash_risk_below_min_lot_is_violation(self) -> None:
        design = _design(
            risk=PositionSizing(
                mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=100.0, min_lot=0.05
            )
        )
        records = (_record(lot=0.01),)
        evaluation = evaluate_semantics(design, records)
        assert any(
            "risk-sizing consistency" in message for message in evaluation.structural_violations
        )

    def test_fixed_cash_risk_above_max_lot_is_violation(self) -> None:
        design = _design(
            risk=PositionSizing(
                mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=100.0, max_lot=1.0
            )
        )
        records = (_record(lot=5.0),)
        evaluation = evaluate_semantics(design, records)
        assert any(
            "risk-sizing consistency" in message for message in evaluation.structural_violations
        )

    def test_fixed_cash_risk_undeclared_bounds_are_never_checked(self) -> None:
        design = _design(
            risk=PositionSizing(mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=100.0)
        )
        records = (_record(lot=999.0),)
        evaluation = evaluate_semantics(design, records)
        assert not any(
            "risk-sizing consistency" in message for message in evaluation.structural_violations
        )


class TestConditionToleranceBoundary:
    def test_just_inside_absolute_tolerance_matches(self) -> None:
        example = _example(conditions={"rsi": 0.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi": 9e-7}, signal=SignalDecision.LONG),)
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED

    def test_just_outside_absolute_tolerance_does_not_match(self) -> None:
        example = _example(conditions={"rsi": 0.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi": 2e-6}, signal=SignalDecision.SHORT),)
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.NOT_OBSERVED

    def test_just_inside_relative_tolerance_matches(self) -> None:
        example = _example(conditions={"rsi": 100.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi": 100.9}, signal=SignalDecision.LONG),)
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED

    def test_just_outside_relative_tolerance_does_not_match(self) -> None:
        example = _example(conditions={"rsi": 100.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi": 101.5}, signal=SignalDecision.SHORT),)
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.NOT_OBSERVED


class TestRecordsObservedAndDeterministicOrder:
    def test_records_observed_matches_input_length(self) -> None:
        design = _design(acceptance_examples=(_example(),))
        records = (_record(sequence=1), _record(sequence=2))
        evaluation = evaluate_semantics(design, records)
        assert evaluation.records_observed == 2

    def test_example_verdicts_iterate_in_declared_order(self) -> None:
        design = _design(
            acceptance_examples=(
                _example(example_id="ex-a"),
                _example(example_id="ex-b"),
            )
        )
        evaluation = evaluate_semantics(design, ())
        assert list(evaluation.example_verdicts.keys()) == ["ex-a", "ex-b"]


class TestViolationFixturesEndToEnd:
    """Exercises the REAL `parse_diagnostic_log()` -> `extract_signal_
    evals()` -> `evaluate_semantics()` pipeline against each dedicated
    violation fixture under `tests/fixtures/diagnostics/` -- proves the
    parse/coerce/evaluate integration for a structural violation, which
    the rest of this module's `_record()` helper deliberately bypasses
    (it constructs a `SignalEvalRecord` directly, never touching
    `rtb.flow.diagnostics` at all)."""

    def test_lookahead_violation_fixture_is_refuted_via_anti_lookahead(self) -> None:
        design = _design(evaluate_on=EvaluationTiming.CLOSED_BAR)
        text = _read_fixture("lookahead_violation.log")
        diagnostic_records = parse_diagnostic_log(text, expected_kernel_version=_KERNEL_VERSION)
        records = extract_signal_evals(diagnostic_records)
        evaluation = evaluate_semantics(design, records)
        assert evaluation.outcome is SemanticOutcome.REFUTED
        assert any("anti-lookahead" in message for message in evaluation.structural_violations)

    def test_ownership_violation_fixture_is_refuted_via_own_position_bound(self) -> None:
        design = _design(max_positions=1)
        text = _read_fixture("ownership_violation.log")
        diagnostic_records = parse_diagnostic_log(text, expected_kernel_version=_KERNEL_VERSION)
        records = extract_signal_evals(diagnostic_records)
        evaluation = evaluate_semantics(design, records)
        assert evaluation.outcome is SemanticOutcome.REFUTED
        assert any(
            "own-position bound" in message for message in evaluation.structural_violations
        )

    def test_risk_violation_fixture_is_refuted_via_risk_sizing_consistency(self) -> None:
        design = _design(risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10))
        text = _read_fixture("risk_violation.log")
        diagnostic_records = parse_diagnostic_log(text, expected_kernel_version=_KERNEL_VERSION)
        records = extract_signal_evals(diagnostic_records)
        evaluation = evaluate_semantics(design, records)
        assert evaluation.outcome is SemanticOutcome.REFUTED
        assert any(
            "risk-sizing consistency" in message for message in evaluation.structural_violations
        )


class TestConditionToleranceIsBounded:
    """Judgment-Day round 1, MEDIUM group: the relative term grew
    without limit with the magnitude of the expected value, so the
    window that decides "this bar matches the example" widened to
    absurdity on price-scale readings -- 1% of an EURUSD level is 108
    pips, 1% of a BTCUSD level is 600 dollars. A wrong condition could
    therefore be read as a match, which is precisely what the verdict
    lattice exists to prevent."""

    def test_price_scale_reading_outside_the_ceiling_does_not_match(self) -> None:
        example = _example(conditions={"close": 60000.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        # 500.0 away: inside the old unbounded 1% window (600.0), well
        # outside the ceiling.
        records = (_record(conditions={"close": 60500.0}, signal=SignalDecision.LONG),)

        evaluation = evaluate_semantics(design, records)

        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.NOT_OBSERVED

    def test_oscillator_scale_reading_inside_the_ceiling_still_matches(self) -> None:
        """The ceiling is expressed in the units the tolerance was
        designed for -- one whole unit of a 0-100 oscillator -- so the
        readings it was built to accept keep matching."""
        example = _example(conditions={"rsi": 100.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi": 100.9}, signal=SignalDecision.LONG),)

        evaluation = evaluate_semantics(design, records)

        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED


class TestNonFiniteLotIsAStructuralViolation:
    """Judgment-Day round 1, HIGH group: every bound test in the
    risk-sizing check is a `<`/`>` comparison, all of which are FALSE
    for NaN. `rtb.flow.diagnostics` now refuses to parse a non-finite
    reading at all, but this module is a pure function over records any
    caller may construct, so it carries its own guard."""

    def test_nan_lot_with_no_declared_bounds_is_recorded_as_a_violation(self) -> None:
        design = _design(
            risk=PositionSizing(mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=50.0)
        )
        records = (_record(lot=float("nan")),)

        evaluation = evaluate_semantics(design, records)

        assert evaluation.outcome is SemanticOutcome.REFUTED
        assert any(
            "risk-sizing consistency" in message for message in evaluation.structural_violations
        )
