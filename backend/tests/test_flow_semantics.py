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

    def test_negative_lot_with_no_declared_bounds_is_still_a_violation(self) -> None:
        """Vector (audit finding G2.5): a `fixed_cash_risk` design with
        NEITHER `min_lot` NOR `max_lot` declared previously let
        `lot=-0.5` through with no violation at all -- the check skipped
        only `lot == 0.0`, and neither declared bound existed to catch a
        negative value. A negative trade volume is never executable
        regardless of what bounds a design happened to declare, so this
        must now be `REFUTED` independent of the (absent) bounds."""
        design = _design(
            risk=PositionSizing(mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=100.0)
        )
        records = (_record(lot=-0.5),)

        evaluation = evaluate_semantics(design, records)

        assert evaluation.outcome is SemanticOutcome.REFUTED
        assert any(
            "risk-sizing consistency" in message for message in evaluation.structural_violations
        )

    def test_negative_lot_with_declared_bounds_is_still_a_violation(self) -> None:
        """Control: the same negative lot WITH bounds declared was
        already `REFUTED` before this fix (it fails the `min_lot`
        comparison) -- must keep behaving identically now that the
        explicit negative-lot guard also runs."""
        design = _design(
            risk=PositionSizing(
                mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=100.0, min_lot=0.05
            )
        )
        records = (_record(lot=-0.5),)

        evaluation = evaluate_semantics(design, records)

        assert evaluation.outcome is SemanticOutcome.REFUTED
        assert any(
            "risk-sizing consistency" in message for message in evaluation.structural_violations
        )

    def test_lot_zero_stays_legal_even_though_negative_lot_is_not(self) -> None:
        """Control: `lot == 0.0` (the kernel's do-not-trade sentinel)
        must stay legal -- the new negative-lot guard must not
        accidentally widen to also flag zero."""
        design = _design(
            risk=PositionSizing(mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=100.0)
        )
        records = (_record(lot=0.0),)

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
        # Audit finding G2.4 recalibration: `_CONDITION_RELATIVE_TOLERANCE`
        # is now 0.5% (was 1%), so at `expected=100.0` the (pre-ceiling)
        # relative term is `0.5`, not `1.0` -- these boundary values move
        # with it. `100.0` stays well under the ceiling's new `200.0`
        # engagement point (see `TestConditionToleranceIsBounded` below),
        # so this exercises the plain relative term, unclamped.
        example = _example(conditions={"rsi": 100.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi": 100.49}, signal=SignalDecision.LONG),)
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED

    def test_just_outside_relative_tolerance_does_not_match(self) -> None:
        example = _example(conditions={"rsi": 100.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi": 100.51}, signal=SignalDecision.SHORT),)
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

    def test_large_scale_reading_at_the_ceiling_engagement_point_still_matches(self) -> None:
        """The ceiling is expressed in the units the tolerance was
        designed for -- one whole unit -- so a reading right at the
        point the ceiling first engages still matches. Recalibrated for
        audit finding G2.4: with `_CONDITION_RELATIVE_TOLERANCE` at 0.5%
        (was 1%), the ceiling now first engages at `expected == 200`
        (`0.005 * 200 == 1.0`), not `100` -- a bounded 0-100 oscillator
        (RSI/Stochastic/MFI/Williams %R) never reaches this point at all
        any more (see `TestOscillatorScaleStaysUsableAfterTightening`
        below); this test demonstrates the ceiling itself still exists
        for a larger-scale reading (e.g. an index level)."""
        example = _example(conditions={"index_level": 200.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"index_level": 200.9}, signal=SignalDecision.LONG),)

        evaluation = evaluate_semantics(design, records)

        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED


class TestFxScaleTolerancePlausibilityFixRound:
    """Audit finding G2.4: at the OLD 1% default, an FX-scale price
    condition matched ANY reading within roughly 100 pips of it -- wide
    enough that a genuinely WRONG condition (a full "big figure" away)
    was read as a match. Fixed by tightening the DEFAULT relative term
    to 0.5% and, separately, letting a design state an EXPLICIT
    per-condition-key tolerance (`AcceptanceExample.condition_tolerances`)
    when it needs a precision the default cannot safely guess."""

    def test_vector_hundred_pip_miss_no_longer_matches_at_the_default_tolerance(self) -> None:
        """Vector: `expected=1.085`, `actual=1.095` -- today (pre-fix)
        this returned `True` (old tolerance 0.01085 > the 0.01 gap); with
        the tightened 0.5% default (tolerance 0.005425) it must not."""
        example = _example(conditions={"close": 1.085}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"close": 1.095}, signal=SignalDecision.LONG),)

        evaluation = evaluate_semantics(design, records)

        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.NOT_OBSERVED

    def test_control_oscillator_scale_claim_still_usable_at_the_tightened_default(self) -> None:
        """Control: `expected=70`, `actual=70.1` (about one tenth of an
        oscillator unit away) must keep matching at the new 0.5%
        default -- tightening the FX-scale default must never make a
        legitimate oscillator-scale claim unusable."""
        example = _example(conditions={"rsi": 70.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi": 70.1}, signal=SignalDecision.LONG),)

        evaluation = evaluate_semantics(design, records)

        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED

    def test_control_expected_zero_stays_strict(self) -> None:
        """Control: `expected == 0` must stay strict (the relative term
        is itself `0` there -- only the absolute floor governs, tested
        directly in `TestConditionToleranceBoundary` above; this pins
        the same guarantee through a `condition_tolerances`-free
        acceptance example, the ordinary/default path)."""
        example = _example(conditions={"macd_hist": 0.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"macd_hist": 0.5}, signal=SignalDecision.LONG),)

        evaluation = evaluate_semantics(design, records)

        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.NOT_OBSERVED

    def test_explicit_condition_tolerance_overrides_the_default_to_permit_a_wider_match(
        self,
    ) -> None:
        """A design that KNOWS its own claim carries a wider precision
        than the 0.5% default states so explicitly, rather than the
        module guessing wrong in either direction."""
        example = _example(
            conditions={"close": 1.085},
            expected_long_signal=True,
            condition_tolerances={"close": 0.02},
        )
        design = _design(acceptance_examples=(example,))
        # 0.01 away -- would NOT match at the tightened 0.5% default
        # (see the vector test above), but DOES match once the design
        # explicitly states it means +/-0.02 by "around 1.085".
        records = (_record(conditions={"close": 1.095}, signal=SignalDecision.LONG),)

        evaluation = evaluate_semantics(design, records)

        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED

    def test_explicit_condition_tolerance_overrides_the_default_to_require_tighter_precision(
        self,
    ) -> None:
        """The reverse: a design can also state it needs TIGHTER
        precision than the default would grant."""
        example = _example(
            conditions={"rsi": 70.0},
            expected_long_signal=True,
            condition_tolerances={"rsi": 0.01},
        )
        design = _design(acceptance_examples=(example,))
        # 0.1 away -- MATCHES at the ordinary 0.5% default (see the
        # control test above), but must NOT once this example demands
        # +/-0.01 precision explicitly.
        records = (_record(conditions={"rsi": 70.1}, signal=SignalDecision.LONG),)

        evaluation = evaluate_semantics(design, records)

        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.NOT_OBSERVED

    def test_explicit_condition_tolerance_still_floored_at_the_absolute_tolerance(self) -> None:
        """A design cannot request a strictly-zero-width comparison --
        `rtb.flow.semantics` still floors an explicit tolerance at
        `_CONDITION_ABSOLUTE_TOLERANCE` (1e-6), because float
        non-determinism across a real backtest run would otherwise turn
        an exact-equality request into a spurious refutation on every
        replay."""
        example = _example(
            conditions={"rsi": 70.0},
            expected_long_signal=True,
            condition_tolerances={"rsi": 0.0000001},  # narrower than the 1e-6 floor
        )
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi": 70.0000005}, signal=SignalDecision.LONG),)

        evaluation = evaluate_semantics(design, records)

        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED


class TestExplicitConditionToleranceIsClampedToTheCeiling:
    """Audit finding F6 (Judgment Day round 2): the explicit-tolerance
    branch of `_condition_matches()` used to have NO ceiling at all --
    `condition_tolerances={"rsi": 1000.0}` matched literally any observed
    reading. `rtb.flow.models.AcceptanceExample` now rejects an
    out-of-bounds value at construction time (see `test_flow_models.py`'s
    `TestAcceptanceExampleConditionToleranceCeiling`), but this module's
    `_condition_matches()` is a PURE function any caller may feed
    directly, so it independently clamps to the same ceiling
    (`_CONDITION_MAXIMUM_TOLERANCE`, 1.0) rather than trusting that shape
    gate alone. These vectors construct the `SignalEvalRecord`/evaluation
    call directly (bypassing `AcceptanceExample`'s own tolerance-value
    validation is not possible here since `_example()` goes through the
    real model -- these tests exercise the CLAMP itself via a value at/
    below the ceiling that models.py already allows through)."""

    def test_widening_tolerance_at_the_ceiling_does_not_let_a_wrong_reading_match(self) -> None:
        """Concrete audit vector (adapted to respect `models.py`'s new
        ceiling so the example still constructs): `condition_tolerances`
        set to exactly the ceiling (1.0) against an RSI expectation of
        27.0 must NOT match an actual reading of 85.0 (58 away, far
        outside even the full ceiling) -- before the F6 fix, an
        unclamped explicit value (e.g. 1000.0) matched this vector and
        the design would reach `VERIFIED`/mint on evidence that never
        supported the claim."""
        example = _example(
            conditions={"rsi": 27.0},
            expected_long_signal=True,
            condition_tolerances={"rsi": 1.0},
        )
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi": 85.0}, signal=SignalDecision.LONG),)

        evaluation = evaluate_semantics(design, records)

        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.NOT_OBSERVED
        assert evaluation.outcome is SemanticOutcome.INCONCLUSIVE

    def test_legitimate_tightening_tolerance_still_works(self) -> None:
        """Control: a design that explicitly TIGHTENS matching (a legal,
        intended use of `condition_tolerances`) must be unaffected by the
        new ceiling clamp -- the clamp only ever caps values ABOVE the
        ceiling, it never widens or otherwise changes a value already at
        or below it."""
        example = _example(
            conditions={"rsi": 70.0},
            expected_long_signal=True,
            condition_tolerances={"rsi": 0.01},
        )
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi": 70.1}, signal=SignalDecision.LONG),)

        evaluation = evaluate_semantics(design, records)

        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.NOT_OBSERVED
        assert evaluation.outcome is SemanticOutcome.INCONCLUSIVE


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
