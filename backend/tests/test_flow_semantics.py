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
    ConditionScale,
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
from rtb.flow.semantics import (
    ExampleVerdict,
    SemanticOutcome,
    _condition_matches,
    evaluate_semantics,
)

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

    def test_fixed_lot_small_broker_normalisation_deviation_is_no_violation(self) -> None:
        """R2-E (WARNING, design-round2.md § R2-E): B1+B2's tightening of
        the CONDITION default (0.5% -> 0.1%) silently tightened this
        `fixed_lot` comparison too, since it reused `_condition_matches()`
        with no relative tolerance of its own. Reproduced: `lot=0.2995`
        against a declared `fixed_lot=0.30` (a 0.167% deviation of
        exactly the kind broker volume-step normalisation produces) is
        WITHIN the restored pre-round-1 0.5% window (`0.005 * 0.30 =
        0.0015`, and `|0.2995 - 0.30| = 0.0005 <= 0.0015`) but would have
        REFUTED under the tightened 0.1% window (`0.001 * 0.30 =
        0.0003 < 0.0005`)."""
        design = _design(risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.30))
        records = (_record(lot=0.2995),)
        evaluation = evaluate_semantics(design, records)
        assert not any(
            "risk-sizing consistency" in message for message in evaluation.structural_violations
        )

    def test_fixed_lot_boundary_just_inside_the_restored_tolerance_is_no_violation(self) -> None:
        """Boundary control: `0.3014` sits just INSIDE the restored
        `_LOT_RELATIVE_TOLERANCE` window (`0.30 +/- 0.005 * 0.30 ==
        0.30 +/- 0.0015`, and float arithmetic puts `|0.3014 - 0.30|`
        fractionally under that ceiling) -- still a match."""
        design = _design(risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.30))
        records = (_record(lot=0.3014),)
        evaluation = evaluate_semantics(design, records)
        assert not any(
            "risk-sizing consistency" in message for message in evaluation.structural_violations
        )

    def test_fixed_lot_boundary_just_outside_the_restored_tolerance_is_violation(self) -> None:
        """Boundary control, the other direction: one unit past the
        restored tolerance window's edge is still correctly REFUTED --
        the window is real, not accidentally unbounded."""
        design = _design(risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.30))
        records = (_record(lot=0.3016),)
        evaluation = evaluate_semantics(design, records)
        assert any(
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
        # UPDATED for cross-agent Judgment Day round 1, findings B1+B2
        # (design.md § "B1 + B2"): `_CONDITION_RELATIVE_TOLERANCE` is now
        # 0.1% (was 0.5%, itself recalibrated from 1% for audit finding
        # G2.4), so at `expected=100.0` the (pre-ceiling) relative term
        # is `0.1`, not `0.5` -- these boundary values move with it.
        # `100.0` stays well under the ceiling's new `1000.0` engagement
        # point (see `TestConditionToleranceIsBounded` below), so this
        # exercises the plain relative term, unclamped.
        example = _example(conditions={"rsi": 100.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi": 100.099}, signal=SignalDecision.LONG),)
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED

    def test_just_outside_relative_tolerance_does_not_match(self) -> None:
        # UPDATED alongside the test above for the same 0.1% default
        # (design.md § "B1 + B2").
        example = _example(conditions={"rsi": 100.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi": 100.101}, signal=SignalDecision.SHORT),)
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
        point the ceiling first engages still matches. UPDATED for
        cross-agent Judgment Day round 1, findings B1+B2 (design.md §
        "B1 + B2"): with `_CONDITION_RELATIVE_TOLERANCE` now at 0.1%
        (was 0.5%, itself recalibrated from 1% for audit finding G2.4),
        the DEFAULT branch's ceiling now first engages at `expected ==
        1000` (`0.001 * 1000 == 1.0`), not `200` -- a bounded 0-100
        oscillator (RSI/Stochastic/MFI/Williams %R) never reaches this
        point at all any more (see `TestOscillatorScaleStaysUsableAfter
        Tightening` below); this test demonstrates the ceiling itself
        still exists for a larger-scale reading (e.g. an index level)."""
        example = _example(conditions={"index_level": 1000.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"index_level": 1000.9}, signal=SignalDecision.LONG),)

        evaluation = evaluate_semantics(design, records)

        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED


class TestFxScaleTolerancePlausibilityFixRound:
    """Audit finding G2.4: at the OLD 1% default, an FX-scale price
    condition matched ANY reading within roughly 100 pips of it -- wide
    enough that a genuinely WRONG condition (a full "big figure" away)
    was read as a match. Fixed by tightening the DEFAULT relative term,
    first to 0.5% (G2.4), then to 0.1% (cross-agent Judgment Day round
    1, findings B1+B2, design.md § "B1 + B2" -- 0.5% was STILL too loose
    at price scale: a 50-pip miss on a `1.085` claim still matched with
    no explicit tolerance involved at all) and, separately, letting a
    design state an EXPLICIT per-condition-key tolerance
    (`AcceptanceExample.condition_tolerances`, now bounded by a
    scale-PROPORTIONAL ceiling rather than a flat one) when it needs a
    precision the default cannot safely guess."""

    def test_vector_hundred_pip_miss_no_longer_matches_at_the_default_tolerance(self) -> None:
        """Vector: `expected=1.085`, `actual=1.095` -- before the G2.4
        fix this returned `True` (old 1% tolerance 0.01085 > the 0.01
        gap); at the current 0.1% default (tolerance 0.001085) it still
        correctly does not match."""
        example = _example(conditions={"close": 1.085}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"close": 1.095}, signal=SignalDecision.LONG),)

        evaluation = evaluate_semantics(design, records)

        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.NOT_OBSERVED

    def test_control_oscillator_scale_claim_still_usable_at_the_tightened_default(self) -> None:
        """Control, UPDATED for cross-agent Judgment Day round 1,
        findings B1+B2 (design.md § "B1 + B2"): `expected=70`,
        `actual=70.05` (about one twentieth of an oscillator unit away,
        inside the current 0.1% default's `0.07` window) must keep
        matching -- tightening the FX-scale default to 0.1% must never
        make a legitimate oscillator-scale claim unusable for ordinary
        float noise around the claimed reading."""
        example = _example(conditions={"rsi": 70.0}, expected_long_signal=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi": 70.05}, signal=SignalDecision.LONG),)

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
        than the 0.1% default states so explicitly, rather than the
        module guessing wrong in either direction.

        RE-PINNED (change `rtb-flow-condition-scale-declaration`, audit
        finding R2-S2, CRITICAL): this test used to declare
        `condition_tolerances={"close": 0.02}` and assert `VERIFIED` for
        a bar 0.01 away -- exactly the R2-S2 vector (the retired flat 2%
        factor granted ~217 pips at FX scale, 10x looser than its own
        ~22-pip justification). `0.02` against `close=1.085` now fails
        closed to the strict price-grade ceiling (`~0.00217`) regardless
        of declaration -- see `TestUndeclaredExplicitToleranceFailsClosed
        ToStrictPriceGrade` below for that exact regression pin. Here,
        the "widen beyond default" demonstration is re-picked to a
        tolerance that stays INSIDE the new strict price-grade ceiling
        but still ABOVE the 0.1% default -- `0.002` sits between the
        default window (`0.001085`) and the ceiling (`0.00217`)."""
        example = _example(
            conditions={"close": 1.085},
            expected_long_signal=True,
            condition_tolerances={"close": 0.002},
        )
        design = _design(acceptance_examples=(example,))
        # 0.0018 away -- would NOT match at the 0.1% default (0.001085 <
        # 0.0018), but DOES match once the design explicitly states it
        # means +/-0.002 by "around 1.085" (still under the new strict
        # price-grade ceiling of ~0.00217, so no clamping occurs).
        records = (_record(conditions={"close": 1.0868}, signal=SignalDecision.LONG),)

        evaluation = evaluate_semantics(design, records)

        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED


class TestConditionScaleDeclarationEnforcement:
    """Change `rtb-flow-condition-scale-declaration` (design.md §
    "Decision 2", spec § "Semantic Evaluator Clamps Explicit Tolerance by
    Declared Scale"): pins the three spec scenarios for
    `evaluate_semantics()`'s scale-keyed clamp directly."""

    def test_undeclared_explicit_tolerance_cannot_verify_a_hundred_pip_miss(self) -> None:
        """R2-S2 regression, spec scenario "Undeclared explicit tolerance
        cannot verify a 100-pip miss": `condition_tolerances={"close":
        0.02}`, no `condition_scales` entry, `close=1.085` vs a bar at
        `close=1.095` (0.01 away, 100 pips) -- this is the EXACT vector
        R2-S2 measured passing registration and then VERIFYING. Must no
        longer verify, and the design-wide outcome must not be
        VERIFIED."""
        example = _example(
            conditions={"close": 1.085},
            expected_long_signal=True,
            condition_tolerances={"close": 0.02},
        )
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"close": 1.095}, signal=SignalDecision.LONG),)

        evaluation = evaluate_semantics(design, records)

        assert evaluation.example_verdicts["ex1"] is not ExampleVerdict.VERIFIED
        assert evaluation.outcome is not SemanticOutcome.VERIFIED

    def test_declared_price_scale_still_caps_at_the_price_ceiling(self) -> None:
        """Spec scenario "Declared price scale still caps at price
        ceiling": declaring `condition_scales={"close": "price"}` does
        not relax the ceiling -- same inputs as above, still not
        verified (declared `price` and undeclared use the identical
        formula for a reading this small; only the outer clamp differs,
        which never engages at FX scale)."""
        example = _example(
            conditions={"close": 1.085},
            expected_long_signal=True,
            condition_tolerances={"close": 0.02},
            condition_scales={"close": ConditionScale.PRICE},
        )
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"close": 1.095}, signal=SignalDecision.LONG),)

        evaluation = evaluate_semantics(design, records)

        assert evaluation.example_verdicts["ex1"] is not ExampleVerdict.VERIFIED
        assert evaluation.outcome is not SemanticOutcome.VERIFIED

    def test_declared_indicator_scale_verifies_within_one_oscillator_unit(self) -> None:
        """Spec scenario "Declared indicator scale verifies within one
        oscillator unit": `condition_tolerances={"rsi_14": 0.9}`,
        `condition_scales={"rsi_14": "indicator"}` for `rsi_14=70.0`, a
        bar at `rsi_14=70.8` (0.8 away) -- verified. This is the exact
        legitimate use case the undeclared fail-closed rule above forces
        an author to state explicitly."""
        example = _example(
            conditions={"rsi_14": 70.0},
            expected_long_signal=True,
            condition_tolerances={"rsi_14": 0.9},
            condition_scales={"rsi_14": ConditionScale.INDICATOR},
        )
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi_14": 70.8}, signal=SignalDecision.LONG),)

        evaluation = evaluate_semantics(design, records)

        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED
        assert evaluation.outcome is SemanticOutcome.VERIFIED

    def test_explicit_condition_tolerance_overrides_the_default_to_require_tighter_precision(
        self,
    ) -> None:
        """The reverse: a design can also state it needs TIGHTER
        precision than the default would grant.

        R2-F item 3 (design-round2.md § R2-F): this test used a `0.1`
        gap against `conditions={"rsi": 70.0}` with an explicit `0.01`
        tolerance -- but the CURRENT (post-B2) default window for that
        reading is `clamp(0.001 * 70.0, ...) == 0.07`, and `0.1 > 0.07`
        too, so the record was `NOT_OBSERVED` with OR WITHOUT the
        explicit tolerance: the test passed while demonstrating nothing
        about tightening at all. Re-picked to a `0.05` gap -- INSIDE the
        `0.07` default window, OUTSIDE the explicit `0.01` window -- and
        both directions are now asserted explicitly: WITH the explicit
        tolerance the same evidence is `NOT_OBSERVED` (tightening
        actually excludes a bar the default would have matched); WITHOUT
        it (an otherwise-identical example, default precision only) the
        SAME evidence is `VERIFIED`."""
        tightened_example = _example(
            conditions={"rsi": 70.0},
            expected_long_signal=True,
            condition_tolerances={"rsi": 0.01},
        )
        tightened_design = _design(acceptance_examples=(tightened_example,))
        # 0.05 away -- inside the 0.07 default window, outside the
        # explicit 0.01 window: the ONE gap that actually discriminates
        # between the two.
        records = (_record(conditions={"rsi": 70.05}, signal=SignalDecision.LONG),)

        tightened_evaluation = evaluate_semantics(tightened_design, records)
        assert tightened_evaluation.example_verdicts["ex1"] is ExampleVerdict.NOT_OBSERVED

        default_example = _example(conditions={"rsi": 70.0}, expected_long_signal=True)
        default_design = _design(acceptance_examples=(default_example,))
        default_evaluation = evaluate_semantics(default_design, records)
        assert default_evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED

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
    reading. Cross-agent Judgment Day round 1, finding B1 (design.md §
    "B1 + B2") then replaced F6's own flat ceiling (`_CONDITION_
    MAXIMUM_TOLERANCE`, 1.0, applied uniformly regardless of the reading
    it bounds) with a per-key PROPORTIONAL one, later RETIRED (change
    `rtb-flow-condition-scale-declaration`, audit finding R2-S2) in
    favor of a ceiling keyed to the DECLARED `ConditionScale` -- an
    UNDECLARED RSI-style reading of 27.0 now fails closed to the strict
    `price`-grade ceiling (`~0.054`), not the retired flat-2% factor's
    `~0.54`. R2-B (design-round2.md § R2-B) moved the ceiling check OUT
    of `models.py`'s shape layer entirely, so construction alone
    ACCEPTS any value -- see `test_flow_models.py`'s
    `TestAcceptanceExampleConditionToleranceCeiling`, which PINS exactly
    that; `test_flow_validator.py`'s `TestConditionToleranceCeiling` now
    owns the REJECTION tests, at the authoring/registration boundary.
    `rtb.flow.semantics._condition_matches()` is a PURE function any
    caller may feed directly, so it independently clamps to the same
    scale-keyed ceiling rather than trusting that shape gate alone."""

    def test_widening_tolerance_at_the_ceiling_does_not_let_a_wrong_reading_match(self) -> None:
        """Concrete audit vector, RE-PINNED (change `rtb-flow-condition-
        scale-declaration`, audit finding R2-S2): `condition_tolerances`
        set ABOVE the current UNDECLARED strict price-grade ceiling for
        an RSI expectation of 27.0 (`clamp(0.002 * 27.0, ...) == 0.054`,
        clamping the declared `0.54` down) must NOT match an actual
        reading of 85.0 (58 away, far outside even the retired flat
        `1.0` ceiling) -- before the F6 fix, an unclamped explicit value
        (e.g. 1000.0) matched this vector and the design would reach
        `VERIFIED`/mint on evidence that never supported the claim."""
        example = _example(
            conditions={"rsi": 27.0},
            expected_long_signal=True,
            condition_tolerances={"rsi": 0.54},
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


class TestConditionMatchesDirectUnit:
    """Cross-agent Judgment Day round 1, findings B1+B2 (design.md § "B1
    + B2", tasks.md 2.1) -- direct unit tests against `_condition_
    matches()` itself (rather than only through `evaluate_semantics()`),
    pinning the exact vectors design.md's own "What this produces" table
    reasons about."""

    def test_hundred_pip_scale_miss_no_longer_matches_by_default(self) -> None:
        """The B2 half of the finding: at the OLD 0.5% default, `expected
        =1.085` matched `actual=1.090` (a 50-pip miss) with NO explicit
        tolerance involved at all. At the current 0.1% default
        (tolerance ~0.001085), it must not."""
        assert _condition_matches(1.090, 1.085) is False

    def test_explicit_tolerance_is_clamped_independently_of_the_shape_gate(self) -> None:
        """The B1 half of the finding, exercised as a PURE function call
        that bypasses the registration-time ADMISSION gate entirely
        (CORRECTED, design-round3.md § R3-6, item 8: this used to say
        "`models.py`'s construction-time shape gate" -- R2-B,
        design-round2.md § R2-B, moved the ceiling check out of
        `models.py` entirely, so the gate this call actually bypasses is
        `validator.validate_strategy_design_for_registration()`, never a
        `models.py` shape validator):
        `explicit_tolerance=1.0` against `expected=1.085`, no `scale`
        (undeclared), is clamped to that reading's strict price-grade
        ceiling -- RE-PINNED (change `rtb-flow-condition-scale-
        declaration`, audit finding R2-S2) from the retired flat 2%
        factor's `clamp(0.02 * 1.085, ...) ~= 0.0217` to the corrected
        `clamp(0.002 * 1.085, ...) ~= 0.00217` -- so `actual=2.05` (0.965
        away) still does not match, even though the CALLER supplied a
        raw tolerance value the registration gate would have rejected
        outright."""
        assert _condition_matches(2.05, 1.085, explicit_tolerance=1.0) is False

    def test_undeclared_rsi_scale_explicit_tolerance_now_fails_closed(self) -> None:
        """RE-PINNED (change `rtb-flow-condition-scale-declaration`,
        audit finding R2-S2): this test used to be named `..._still_
        usable` and pass `explicit_tolerance=0.5` UNDECLARED against
        `expected=27.0`, asserting a match 0.4 away -- legal under the
        retired flat 2% factor (`clamp(0.02 * 27.0, ...) == 0.54`, well
        above 0.4). An UNDECLARED key now fails closed to the strict
        `price`-grade ceiling regardless of the reading's own
        neighbourhood (`clamp(0.002 * 27.0, ...) == 0.054`, BELOW 0.4) --
        the whole reason `ConditionScale.INDICATOR` exists is to let a
        design state explicitly that a reading is oscillator-scale
        rather than price-scale; see the sibling test below for the
        now-required declared form."""
        assert _condition_matches(27.4, 27.0, explicit_tolerance=0.5) is False

    def test_declared_indicator_scale_explicit_tolerance_still_usable(self) -> None:
        """Control, using the NEW declared form: an oscillator-scale
        explicit tolerance (0.5 against an RSI expectation of 27.0,
        under the flat `_INDICATOR_SCALE_CEILING = 1.0`) still matches a
        reading 0.4 away once the caller declares `scale=ConditionScale.
        INDICATOR` -- the scale-keyed model does not make legitimate
        oscillator-scale precision unusable, it just requires stating
        which scale kind the reading lives on."""
        assert (
            _condition_matches(
                27.4, 27.0, explicit_tolerance=0.5, scale=ConditionScale.INDICATOR
            )
            is True
        )


class TestConditionMatchesNearZeroFallbackCeiling:
    """R2-C (WARNING, design-round2.md § R2-C): the plain proportional
    formula is undefined AT zero -- a zero-centred reading (a MACD
    histogram, momentum, any difference series) carries no scale
    information in `expected`, so the relative term collapses to `0` and
    the ceiling floors out at the module's absolute tolerance (1e-6)
    regardless of what an author explicitly declared."""

    def test_reproduced_macd_zero_reading_explicit_tolerance_now_usable(self) -> None:
        """Reproduced exactly: `conditions={"macd_diff": 0.0}` with an
        explicit `condition_tolerances={"macd_diff": 0.05}` -- legal
        before this round -- used to be silently overridden down to
        `1e-6` by the plain proportional ceiling, so `actual=0.01` (0.01
        away) did not match despite the explicit 0.05 window. The R2-C
        fallback ceiling (`_ZERO_SCALE_CEILING = 0.1`, since `|0.0| <
        _ZERO_SCALE_THRESHOLD`) now honours it."""
        assert _condition_matches(0.01, 0.0, explicit_tolerance=0.05) is True

    def test_fx_scale_ceiling_is_untouched_by_the_fallback(self) -> None:
        """R2-C must not reopen B1: at FX scale (1.085, well above
        `_ZERO_SCALE_THRESHOLD`), the ceiling stays the ordinary
        undeclared strict price-grade ceiling -- RE-PINNED (change
        `rtb-flow-condition-scale-declaration`, audit finding R2-S2) from
        `~0.0217` (the retired flat 2% factor) to `~0.00217` (the
        corrected 0.2% factor) -- an explicit `1.0` (the original B1
        exploit) is still clamped down, not granted the near-zero
        fallback."""
        assert _condition_matches(2.05, 1.085, explicit_tolerance=1.0) is False

    def test_near_zero_fallback_ceiling_itself_is_a_hard_cutoff(self) -> None:
        """Boundary control: an explicit tolerance ABOVE the `0.1`
        fallback ceiling is still clamped to it, not honoured verbatim
        -- the fallback is bounded, not a blanket exemption."""
        assert _condition_matches(0.5, 0.0, explicit_tolerance=10.0) is False
        assert _condition_matches(0.1, 0.0, explicit_tolerance=10.0) is True


class TestValidatorSemanticsConditionToleranceConstantsStayInSync:
    """Cross-agent Judgment Day round 1, findings B1+B2 (design.md § "B1
    + B2", tasks.md 2.1) -- `validator.py` and `semantics.py` each keep
    their OWN copy of the condition-tolerance constants (the module-
    local-constant convention this codebase already documents). A
    hand-edit to one copy that misses the other would silently change
    WHICH designs get rejected at REGISTRATION time versus WHICH
    readings actually match at semantic-evaluation time -- this drift
    guard mirrors the existing `end`-sentinel drift test (`test_flow_
    diagnostics.py`/`test_flow_models.py`) for the identical reason.

    R2-F item 1 (design-round2.md § R2-F): this test used to compare
    `rtb.flow.models` against `rtb.flow.semantics`, and `models.py`'s own
    comment claimed BOTH `test_flow_models.py` and this file asserted
    the drift guard -- verified false, `test_flow_models.py` never
    imported `rtb.flow.semantics` at all. R2-B (CRITICAL, design-
    round2.md § R2-B) has since made the wrong-comment question moot a
    different way: the constants themselves moved OUT of `models.py`
    entirely, into `rtb.flow.validator` (the admission-only ceiling
    check now lives there, not in a `model_validator`) -- so this test
    is UPDATED to compare `validator` against `semantics`, the two
    modules that now actually own a copy each, rather than adding a
    now-meaningless assertion to `test_flow_models.py` for constants
    that module no longer has.

    EXTENDED (change `rtb-flow-condition-scale-declaration`, tasks.md
    2.16): constant equality alone pins the NUMBERS but not the BRANCH
    STRUCTURE that picks between them -- a hand-edit that, say, swapped
    which branch reads `_INDICATOR_SCALE_CEILING` vs
    `_PRICE_SCALE_MAX_RELATIVE_TOLERANCE` in one module but not the
    other would pass a constants-only check while silently disagreeing
    with the sibling module at every call. A functional sweep over
    `_explicit_condition_tolerance_ceiling()` itself, across every
    `ConditionScale` (plus undeclared) and a representative spread of
    `expected` values (including `0.0`, spanning the near-zero fallback
    threshold; FX, indicator, and large-magnitude scales), is strictly
    stronger."""

    def test_constants_are_numerically_identical_across_modules(self) -> None:
        from rtb.flow import semantics as semantics_module
        from rtb.flow import validator as validator_module

        assert (
            validator_module._CONDITION_ABSOLUTE_TOLERANCE
            == semantics_module._CONDITION_ABSOLUTE_TOLERANCE
        )
        assert (
            validator_module._PRICE_SCALE_MAX_RELATIVE_TOLERANCE
            == semantics_module._PRICE_SCALE_MAX_RELATIVE_TOLERANCE
        )
        assert (
            validator_module._INDICATOR_SCALE_CEILING
            == semantics_module._INDICATOR_SCALE_CEILING
        )
        assert (
            validator_module._CONDITION_MAXIMUM_TOLERANCE
            == semantics_module._CONDITION_MAXIMUM_TOLERANCE
        )
        # R2-C (WARNING, design-round2.md § R2-C): the near-zero
        # fallback ceiling must ALSO stay in sync -- an admission-time
        # rejection here disagreeing with what match time would actually
        # accept (or vice versa) is exactly the class of bug R2-C fixed.
        assert (
            validator_module._ZERO_SCALE_THRESHOLD == semantics_module._ZERO_SCALE_THRESHOLD
        )
        assert validator_module._ZERO_SCALE_CEILING == semantics_module._ZERO_SCALE_CEILING

    def test_ceiling_function_agrees_across_every_scale_kind_and_expected_value(self) -> None:
        """Tasks.md 2.16: functional sweep, stronger than constant
        equality alone -- pins the BRANCH STRUCTURE, not just the raw
        numbers each branch reads."""
        from rtb.flow import semantics as semantics_module
        from rtb.flow import validator as validator_module

        scales = (
            None,
            ConditionScale.PRICE,
            ConditionScale.INDICATOR,
            ConditionScale.ZERO_CENTERED,
        )
        expected_values = (0.0, 1e-4, 0.5, 1.085, 27.0, 70.0, 150.25, 2000.0, 60000.0)
        for scale in scales:
            for expected in expected_values:
                validator_ceiling = validator_module._explicit_condition_tolerance_ceiling(
                    expected, scale=scale
                )
                semantics_ceiling = semantics_module._explicit_condition_tolerance_ceiling(
                    expected, scale=scale
                )
                assert validator_ceiling == semantics_ceiling, (scale, expected)


class TestNoNewRefutedMonotonicity:
    """Change `rtb-flow-condition-scale-declaration` (design.md §
    "Decision 5"): tasks.md 2.17 -- `verify_semantic`/`freeze_and_mint`
    (`verification.py:787,917`) re-run `evaluate_semantics()` against a
    design LOADED FROM STORAGE (`StrategyDesign.model_validate_json`),
    so an already-registered design that relied on the retired, wider
    ceiling meets the STRICTER one at every future re-verification.
    Monotonicity argument: a stricter clamp can only ever SHRINK the
    matching-bar set (never grow it), and `ExampleVerdict.REFUTED`
    requires a MATCHING bar that contradicts the expectation -- a
    subset of the old matches cannot contain a contradicting bar the
    superset itself lacked. So `* -> REFUTED` never happens as a result
    of this change alone. That half is the safety-relevant one and it
    holds.

    CORRECTED (Judgment Day on this change, round 1, confirmed
    independently by both judges): this docstring previously went on to
    claim "the only legal transitions are `VERIFIED -> NOT_OBSERVED`
    and `REFUTED -> NOT_OBSERVED`". That enumeration is INCOMPLETE.
    Shrinking the match set can also drop the CONTRADICTING bar while
    leaving an agreeing one, which maps `{contradicting, agreeing} ->
    {agreeing}`, i.e. `REFUTED -> VERIFIED`.

    Counterexample (both judges reached the same one): a stored
    `schema_version` 1 design with no `condition_scales`,
    `conditions={"close": 1.085}`, `condition_tolerances={"close":
    0.02}`, `expected_long_signal=True`, evaluated against TWO bars --
    A at 1.0950 signalling SHORT and B at 1.0855 signalling LONG. Under
    the retired 0.0217 ceiling both bars matched, so the contradicting
    bar A produced `REFUTED`. Under the current 0.00217 ceiling only B
    matches, and the verdict is `VERIFIED`. `rtb.flow.verification`'s
    mint gate rejects only REFUTED/INCONCLUSIVE/NOT_APPLICABLE, so a
    stored design that could NOT mint before this change now can.

    Whether that is a defect or the intended consequence of an honest
    ceiling is an OPEN question escalated to the maintainer, not
    settled here: a bar 100 pips from the stated reading arguably
    should not count as evidence for OR against the claim, in which
    case dropping it from both roles is correct. What is NOT arguable
    is that the previous wording asserted a guarantee the code does not
    provide, and was used to justify the change's safety.

    The tests below pin the `* -> REFUTED` half only. The multi-bar
    `REFUTED -> VERIFIED` transition is deliberately left UNPINNED
    until that decision is made -- pinning it now would freeze either
    answer by accident."""

    def test_previously_verified_design_never_becomes_refuted_under_the_new_ceiling(self) -> None:
        """A design registered under the OLD flat-2% regime with
        `condition_tolerances={"close": 0.02}`, UNDECLARED scale (no
        `condition_scales` -- exactly what every pre-change stored
        `design_json` row looks like), and an observed bar 0.01 away
        (100 pips) that AGREES with the expectation used to reach
        `VERIFIED`. Re-evaluating the SAME design/bar pair with the new
        scale-keyed clamp (this module's current `evaluate_semantics`)
        must land on `NOT_OBSERVED`/`INCONCLUSIVE` -- the bar no longer
        matches at all -- and must NEVER land on `REFUTED`."""
        example = _example(
            conditions={"close": 1.085},
            expected_long_signal=True,
            condition_tolerances={"close": 0.02},
        )
        design = _design(acceptance_examples=(example,))
        agreeing_bar_that_matched_under_the_old_ceiling = _record(
            conditions={"close": 1.095}, signal=SignalDecision.LONG
        )

        evaluation = evaluate_semantics(
            design, (agreeing_bar_that_matched_under_the_old_ceiling,)
        )

        assert evaluation.example_verdicts["ex1"] is not ExampleVerdict.REFUTED
        assert evaluation.outcome is not SemanticOutcome.REFUTED
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.NOT_OBSERVED
        assert evaluation.outcome is SemanticOutcome.INCONCLUSIVE

    def test_previously_refuted_design_moves_toward_not_observed_never_wrongly_verified(
        self,
    ) -> None:
        """Control, the other direction: a bar that CONTRADICTED the
        expectation and matched under the OLD ceiling (`REFUTED`) simply
        stops matching at all under the new stricter one -- transitions
        to `NOT_OBSERVED`, never silently becomes (or stays) `VERIFIED`
        on evidence that no longer supports it."""
        example = _example(
            conditions={"close": 1.085},
            expected_long_signal=True,
            condition_tolerances={"close": 0.02},
        )
        design = _design(acceptance_examples=(example,))
        contradicting_bar_that_matched_under_the_old_ceiling = _record(
            conditions={"close": 1.095}, signal=SignalDecision.SHORT
        )

        evaluation = evaluate_semantics(
            design, (contradicting_bar_that_matched_under_the_old_ceiling,)
        )

        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.NOT_OBSERVED
        assert evaluation.outcome is not SemanticOutcome.VERIFIED
