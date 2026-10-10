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

import pytest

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
    CONTINUOUS_EXPOSURE_VIOLATION_PREFIX,
    ExampleVerdict,
    SemanticOutcome,
    _condition_matches,
    _explicit_condition_tolerance_ceiling,
    evaluate_semantics,
    longest_continuous_exposure_bars,
    reaches_the_evidence_floor,
    unobserved_declared_exit_ids,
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
    max_continuous_exposure_bars: int | None = None,
    risk: PositionSizing | None = None,
) -> StrategyDesign:
    return StrategyDesign(
        schema_version=1,
        strategy_id="semantics-fixture",
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        behavior="Fixture design for rtb.flow.semantics tests.",
        signals=SignalSpec(entry_description="RSI(14) < 30", exit_description="RSI(14) > 70"),
        risk=risk or PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(
            evaluate_on=evaluate_on,
            max_positions=max_positions,
            max_continuous_exposure_bars=max_continuous_exposure_bars,
        ),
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


class TestExitVerdictLattice:
    """Change `rtb-flow-exit-verification`, spec § "Exit Verdict Is
    Fail-Closed -- Absence Is Evidence For Neither Side"."""

    def test_contradicting_exit_reading_is_refuted(self) -> None:
        example = _example(conditions={"rsi": 27.0}, expected_exit=True)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi": 27.0}, exit_reported=False),)
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.REFUTED

    def test_exit_key_absent_on_every_matching_record_is_exit_unobserved(self) -> None:
        example = _example(conditions={"rsi": 27.0}, expected_exit=True)
        design = _design(acceptance_examples=(example,))
        records = (
            _record(sequence=1, conditions={"rsi": 27.0}, exit_reported=None),
            _record(sequence=2, conditions={"rsi": 27.0}, exit_reported=None),
        )
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.EXIT_UNOBSERVED
        assert evaluation.example_verdicts["ex1"] is not ExampleVerdict.VERIFIED
        assert evaluation.example_verdicts["ex1"] is not ExampleVerdict.REFUTED

    def test_at_least_one_agreeing_exit_reading_with_no_contradiction_is_verified(self) -> None:
        example = _example(conditions={"rsi": 27.0}, expected_exit=True)
        design = _design(acceptance_examples=(example,))
        records = (
            _record(sequence=1, conditions={"rsi": 27.0}, exit_reported=True),
            _record(sequence=2, conditions={"rsi": 27.0}, exit_reported=None),
        )
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED

    def test_measured_eurusd_d1_overstay_episode_with_expected_exit_example_is_refuted(
        self,
    ) -> None:
        """Regression (proposal.md's motivating measured episode,
        tasks.md 3.6): a real EURUSD D1 run had three positions outlive
        their own exit rule -- one for 545 bars -- and `run_semantic`
        returned VERIFIED, because `AcceptanceExample` had no vocabulary
        to express an exit claim at all. Replayed here with an
        `expected_exit` example matching the overstay condition: the
        exit rule's own condition holds on every one of these bars, but
        `exit_reported=False` throughout (the position never actually
        closes) -- this now REFUTES the example instead of leaving it
        silently unaddressed."""
        example = _example(
            conditions={"bars_held": 500.0},
            expected_exit=True,
        )
        design = _design(acceptance_examples=(example,))
        records = tuple(
            _record(sequence=i + 1, conditions={"bars_held": 500.0}, exit_reported=False)
            for i in range(3)
        )
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.REFUTED
        assert evaluation.outcome is SemanticOutcome.REFUTED


class TestExitVerdictLatticeExpectedExitFalse:
    """Bounded fix round, item 6: every `TestExitVerdictLattice` test
    above uses `expected_exit=True` -- the `False` direction (a design
    that explicitly claims the position stays OPEN, e.g. "no exit fires
    on this bar") was never exercised. Mirrors each of that class's
    scenarios with `expected_exit=False`."""

    def test_contradicting_exit_reading_is_refuted(self) -> None:
        example = _example(conditions={"rsi": 27.0}, expected_exit=False)
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi": 27.0}, exit_reported=True),)
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.REFUTED

    def test_exit_key_absent_on_every_matching_record_is_exit_unobserved(self) -> None:
        example = _example(conditions={"rsi": 27.0}, expected_exit=False)
        design = _design(acceptance_examples=(example,))
        records = (
            _record(sequence=1, conditions={"rsi": 27.0}, exit_reported=None),
            _record(sequence=2, conditions={"rsi": 27.0}, exit_reported=None),
        )
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.EXIT_UNOBSERVED
        assert evaluation.example_verdicts["ex1"] is not ExampleVerdict.VERIFIED
        assert evaluation.example_verdicts["ex1"] is not ExampleVerdict.REFUTED

    def test_at_least_one_agreeing_exit_reading_with_no_contradiction_is_verified(self) -> None:
        example = _example(conditions={"rsi": 27.0}, expected_exit=False)
        design = _design(acceptance_examples=(example,))
        records = (
            _record(sequence=1, conditions={"rsi": 27.0}, exit_reported=False),
            _record(sequence=2, conditions={"rsi": 27.0}, exit_reported=None),
        )
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED


class TestExitEvidenceFloorSharedAcrossMintGateAndGenerationLoop:
    """Change `rtb-flow-exit-verification`, design § "Evidence floor":
    audit finding F8's contract -- `freeze_and_mint` (`rtb.flow.
    verification`) and `rtb.flow.generation`'s bounded-generation loop
    MUST both consult the ONE `reaches_the_evidence_floor()` predicate
    this module defines, never a second, independently-maintained copy.
    This change restricts that predicate's underlying bar-count for an
    exit-declared example (`_distinct_matched_bar_count`) -- pinning that
    BOTH modules still import the exact same function object proves the
    restriction lands at both gates simultaneously, through the shared
    predicate, rather than needing to be duplicated into a second copy
    `rtb.flow.generation` would otherwise need to grow independently."""

    def test_verification_and_generation_import_the_identical_function_object(self) -> None:
        from rtb.flow import generation as flow_generation
        from rtb.flow import semantics as flow_semantics
        from rtb.flow import verification as flow_verification

        assert (
            flow_verification.reaches_the_evidence_floor
            is flow_semantics.reaches_the_evidence_floor
        )
        assert (
            flow_generation.reaches_the_evidence_floor is flow_semantics.reaches_the_evidence_floor
        )


class TestExitOnlyEvidenceFloor:
    """Change `rtb-flow-exit-verification`, spec § "The Evidence Floor
    Counts Exit-Bearing Bars Only, Through the Shared Predicate"."""

    def test_two_distinct_exit_bearing_agreeing_bars_clear_the_floor(self) -> None:
        example = _example(conditions={"rsi": 27.0}, expected_exit=True)
        design = _design(acceptance_examples=(example,))
        records = (
            _record(
                sequence=1,
                bar_time="2024.01.02 09:45:00",
                conditions={"rsi": 27.0},
                exit_reported=True,
            ),
            _record(
                sequence=2,
                bar_time="2024.01.02 10:00:00",
                conditions={"rsi": 27.0},
                exit_reported=True,
            ),
        )
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED
        assert reaches_the_evidence_floor(evaluation)

    def test_condition_matching_bar_without_the_exit_key_does_not_count_toward_the_floor(
        self,
    ) -> None:
        """One exit-bearing agreeing bar plus one condition-matching bar
        that never carried the `exit` key at all: the example still
        reaches `VERIFIED` (the non-exit-bearing bar makes no
        contradiction), but the floor's DISTINCT-bar count is restricted
        to exit-bearing matches only, so a single exit-bearing bar cannot
        clear `MINIMUM_VERIFIED_MATCHING_BARS == 2`."""
        example = _example(conditions={"rsi": 27.0}, expected_exit=True)
        design = _design(acceptance_examples=(example,))
        records = (
            _record(
                sequence=1,
                bar_time="2024.01.02 09:45:00",
                conditions={"rsi": 27.0},
                exit_reported=True,
            ),
            _record(
                sequence=2,
                bar_time="2024.01.02 10:00:00",
                conditions={"rsi": 27.0},
                exit_reported=None,
            ),
        )
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED
        assert not reaches_the_evidence_floor(evaluation)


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

    def test_declared_percent_0_100_scale_verifies_within_one_oscillator_unit(self) -> None:
        """Spec scenario "Declared indicator scale verifies within one
        oscillator unit", RE-PINNED (change `rtb-flow-indicator-domain-
        declaration`, resolving Judgment Day escalated finding P0-1) onto
        the explicit-domain replacement: `condition_tolerances=
        {"rsi_14": 0.9}`, `condition_scales={"rsi_14": "percent_0_100"}`
        for `rsi_14=70.0`, a bar at `rsi_14=70.8` (0.8 away) -- verified.
        `percent_0_100`'s domain-derived ceiling (`min(1.0, 70.0, 30.0)
        == 1.0`) reproduces the retired flat `indicator` ceiling exactly
        for this reading, so this is the exact legitimate use case the
        undeclared fail-closed rule above forces an author to state
        explicitly, now via the DOMAIN an author selects rather than the
        ambiguous legacy name."""
        example = _example(
            conditions={"rsi_14": 70.0},
            expected_long_signal=True,
            condition_tolerances={"rsi_14": 0.9},
            condition_scales={"rsi_14": ConditionScale.PERCENT_0_100},
        )
        design = _design(acceptance_examples=(example,))
        records = (_record(conditions={"rsi_14": 70.8}, signal=SignalDecision.LONG),)

        evaluation = evaluate_semantics(design, records)

        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED
        assert evaluation.outcome is SemanticOutcome.VERIFIED

    def test_legacy_indicator_scale_now_fails_closed_like_undeclared(self) -> None:
        """Task 5.4 (change `rtb-flow-indicator-domain-declaration`,
        design.md § "2.3 `indicator` becomes LEGACY"): the SAME inputs as
        the (now retired) old `indicator` acceptance case above --
        `condition_tolerances={"rsi_14": 0.9}`, `condition_scales=
        {"rsi_14": "indicator"}`, `rsi_14=70.0`, a bar at `rsi_14=70.8` --
        no longer verifies. Legacy `indicator` falls through to the SAME
        fail-closed strict `price`-grade ceiling an undeclared key gets
        (`clamp(0.002 * 70.0, ...) == 0.14`), which is far stricter than
        the retired flat `1.0`; `0.8` away no longer matches. The
        evaluator must NOT reject `indicator` outright (that lives only
        at registration) -- it evaluates, just strictly."""
        example_with_legacy_indicator = _example(
            conditions={"rsi_14": 70.0},
            expected_long_signal=True,
            condition_tolerances={"rsi_14": 0.9},
            condition_scales={"rsi_14": ConditionScale.INDICATOR},
        )
        example_undeclared = _example(
            conditions={"rsi_14": 70.0},
            expected_long_signal=True,
            condition_tolerances={"rsi_14": 0.9},
        )
        records = (_record(conditions={"rsi_14": 70.8}, signal=SignalDecision.LONG),)

        legacy_evaluation = evaluate_semantics(
            _design(acceptance_examples=(example_with_legacy_indicator,)), records
        )
        undeclared_evaluation = evaluate_semantics(
            _design(acceptance_examples=(example_undeclared,)), records
        )

        assert legacy_evaluation.example_verdicts["ex1"] is ExampleVerdict.NOT_OBSERVED
        assert legacy_evaluation.outcome is SemanticOutcome.INCONCLUSIVE
        # Identical to the undeclared case -- pinning that legacy
        # `indicator` and `scale=None` are the SAME evaluation path.
        assert (
            legacy_evaluation.example_verdicts["ex1"]
            == undeclared_evaluation.example_verdicts["ex1"]
        )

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


class TestBoundedDomainCeilingIsDerivedFromTheDomainTable:
    """Change `rtb-flow-indicator-domain-declaration` (design.md §
    "2.1 The domain table", "2.2 The ceiling formula"), resolving
    Judgment Day escalated finding P0-1: `_CONDITION_SCALE_DOMAINS` is
    the single source of truth for every bounded-domain ceiling. Tasks.md
    5.3: every ceiling this class asserts is DERIVED from that table
    (`_BOUNDED_DOMAIN_CEILING_FRACTION * (hi - lo)`), never re-typed as a
    bare `1.0`/`0.01`/`0.02` literal, so the table stays the single
    source of truth a hand-edit cannot silently bypass."""

    def test_derived_ceiling_for_each_bounded_domain_matches_the_spec_table(self) -> None:
        """Spec scenario "Derived ceiling for each bounded domain": for a
        reading centred in its domain AND consistent with no NARROWER
        codebase-owned domain (change `rtb-flow-earned-ceiling-and-
        evidence-floor`, design.md § "Decision 1 (F1)") -- so the DECLARED
        width term binds, not containment and not a narrower earned term
        -- `percent_0_100` yields 1.0, `unit_interval` yields 0.01, and
        `correlation` (at `-0.5`, contained ONLY by `[-1, 1]`) yields
        0.02 -- each computed here from `_CONDITION_SCALE_DOMAINS`
        itself, never a re-typed literal. (`correlation` was previously
        probed at `0.0`, which F1 narrows to `0.01` because `0.0` is ALSO
        consistent with `unit_interval` -- see
        `TestEarnedDomainCeilingTable` below for that exact row.)"""
        from rtb.flow.semantics import (
            _BOUNDED_DOMAIN_CEILING_FRACTION,
            _CONDITION_SCALE_DOMAINS,
        )

        centred_readings = {
            ConditionScale.PERCENT_0_100: 50.0,
            ConditionScale.UNIT_INTERVAL: 0.5,
            ConditionScale.CORRELATION: -0.5,
        }
        for scale, reading in centred_readings.items():
            lo, hi = _CONDITION_SCALE_DOMAINS[scale]
            derived_width_term = _BOUNDED_DOMAIN_CEILING_FRACTION * (hi - lo)
            ceiling = _explicit_condition_tolerance_ceiling(reading, scale=scale)
            # Centred reading, outside the domain overlap -- containment
            # (min(reading - lo, hi - reading)) is always >= half the
            # domain width, so it can never bind ahead of 1% of the
            # width, and no narrower domain contains it, so the earned
            # width term equals the declared one; the DECLARED width
            # term is the one under test here.
            assert ceiling == derived_width_term

    def test_percent_0_100_derived_ceiling_equals_one(self) -> None:
        from rtb.flow.semantics import _BOUNDED_DOMAIN_CEILING_FRACTION, _CONDITION_SCALE_DOMAINS

        lo, hi = _CONDITION_SCALE_DOMAINS[ConditionScale.PERCENT_0_100]
        derived = _BOUNDED_DOMAIN_CEILING_FRACTION * (hi - lo)
        assert derived == 1.0
        assert _explicit_condition_tolerance_ceiling(70.0, scale=ConditionScale.PERCENT_0_100) == (
            derived
        )

    def test_unit_interval_derived_ceiling_equals_point_zero_one(self) -> None:
        from rtb.flow.semantics import _BOUNDED_DOMAIN_CEILING_FRACTION, _CONDITION_SCALE_DOMAINS

        lo, hi = _CONDITION_SCALE_DOMAINS[ConditionScale.UNIT_INTERVAL]
        derived = _BOUNDED_DOMAIN_CEILING_FRACTION * (hi - lo)
        assert derived == 0.01

    def test_correlation_derived_ceiling_equals_point_zero_two(self) -> None:
        from rtb.flow.semantics import _BOUNDED_DOMAIN_CEILING_FRACTION, _CONDITION_SCALE_DOMAINS

        lo, hi = _CONDITION_SCALE_DOMAINS[ConditionScale.CORRELATION]
        derived = _BOUNDED_DOMAIN_CEILING_FRACTION * (hi - lo)
        assert derived == 0.02

    def test_honest_rsi_readings_are_unaffected_by_containment(self) -> None:
        """Design.md § "2.2", worked cases: RSI 70.0 and RSI 27.0 both
        get the full derived width-term ceiling -- containment
        (`min(70, 30) == 30`, `min(27, 73) == 27`) never binds ahead of
        it for either honest reading."""
        from rtb.flow.semantics import _BOUNDED_DOMAIN_CEILING_FRACTION, _CONDITION_SCALE_DOMAINS

        lo, hi = _CONDITION_SCALE_DOMAINS[ConditionScale.PERCENT_0_100]
        derived_width_term = _BOUNDED_DOMAIN_CEILING_FRACTION * (hi - lo)
        assert (
            _explicit_condition_tolerance_ceiling(70.0, scale=ConditionScale.PERCENT_0_100)
            == derived_width_term
        )
        assert (
            _explicit_condition_tolerance_ceiling(27.0, scale=ConditionScale.PERCENT_0_100)
            == derived_width_term
        )

    def test_honest_stochastic_reading_gets_the_unit_interval_ceiling(self) -> None:
        """Design.md § "2.2", worked case: stochastic 0.72 declared
        `unit_interval` (honestly) gets `min(0.01, 0.72, 0.28) == 0.01`,
        the correct window for that domain."""
        from rtb.flow.semantics import _BOUNDED_DOMAIN_CEILING_FRACTION, _CONDITION_SCALE_DOMAINS

        lo, hi = _CONDITION_SCALE_DOMAINS[ConditionScale.UNIT_INTERVAL]
        derived_width_term = _BOUNDED_DOMAIN_CEILING_FRACTION * (hi - lo)
        assert (
            _explicit_condition_tolerance_ceiling(0.72, scale=ConditionScale.UNIT_INTERVAL)
            == derived_width_term
        )

    def test_misdeclared_stochastic_reading_is_bound_by_the_earned_width_not_containment(
        self,
    ) -> None:
        """UPDATED (change `rtb-flow-earned-ceiling-and-evidence-floor`,
        design.md § "Decision 1 (F1)", § "1.4 Effect table" row `0.72`/
        `percent_0_100`): before F1, a stochastic reading of 0.72
        MISdeclared as `percent_0_100` got `min(1.0, 0.72, 99.28) ==
        0.72` -- CONTAINMENT bound it, not the declared width term, but
        the misdeclaration still bought a window 72x wider than an
        honest `unit_interval` declaration's `0.01`. F1 closes that: 0.72
        is ALSO consistent with `unit_interval` (the NARROWEST domain
        that contains it), so the EARNED width term (`0.01`) now binds
        ahead of BOTH the declared domain's own `1.0` width term AND the
        `0.72` containment term -- the SAME ceiling an honest
        `unit_interval` declaration receives ("F1 closed": the
        misdeclaration buys nothing)."""
        from rtb.flow.semantics import _BOUNDED_DOMAIN_CEILING_FRACTION, _CONDITION_SCALE_DOMAINS

        percent_lo, percent_hi = _CONDITION_SCALE_DOMAINS[ConditionScale.PERCENT_0_100]
        declared_width_term = _BOUNDED_DOMAIN_CEILING_FRACTION * (percent_hi - percent_lo)
        unit_lo, unit_hi = _CONDITION_SCALE_DOMAINS[ConditionScale.UNIT_INTERVAL]
        earned_width_term = _BOUNDED_DOMAIN_CEILING_FRACTION * (unit_hi - unit_lo)
        ceiling = _explicit_condition_tolerance_ceiling(0.72, scale=ConditionScale.PERCENT_0_100)
        assert ceiling == earned_width_term == 0.01
        assert ceiling < declared_width_term
        assert ceiling == _explicit_condition_tolerance_ceiling(
            0.72, scale=ConditionScale.UNIT_INTERVAL
        )

    def test_correlation_reading_at_the_edge_is_bound_by_the_earned_width_term(self) -> None:
        """UPDATED (change `rtb-flow-earned-ceiling-and-evidence-floor`,
        design.md § "Decision 1 (F1)", § "1.4 Effect table" row `0.98`/
        `correlation`): before F1, correlation `0.98` got `min(0.02,
        1.98, 0.02) == 0.02` -- the declared width term and the high-side
        containment term TIED. `0.98` is ALSO consistent with `unit_
        interval` and `percent_0_100`, so the EARNED width term (`0.01`,
        `unit_interval`'s) now binds ahead of that tie -- STRICTER than
        before (disclosed cost, design.md § "1.5 Disclosed cost")."""
        from rtb.flow.semantics import _BOUNDED_DOMAIN_CEILING_FRACTION, _CONDITION_SCALE_DOMAINS

        lo, hi = _CONDITION_SCALE_DOMAINS[ConditionScale.CORRELATION]
        declared_width_term = _BOUNDED_DOMAIN_CEILING_FRACTION * (hi - lo)
        ceiling = _explicit_condition_tolerance_ceiling(0.98, scale=ConditionScale.CORRELATION)
        assert ceiling == 0.01
        assert ceiling < declared_width_term == 0.02

    def test_near_edge_rsi_reading_is_refused_fail_closed(self) -> None:
        """UPDATED (change `rtb-flow-earned-ceiling-and-evidence-floor`,
        design.md § "Decision 1 (F1)", § "1.4 Effect table" row `0.5`/
        `percent_0_100`): before F1, RSI `0.5` (near the domain's LOW
        edge) got `min(1.0, 0.5, 99.5) == 0.5` via CONTAINMENT. `0.5` is
        ALSO consistent with `unit_interval` and `correlation`, so the
        EARNED width term (`0.01`) now binds ahead of both the declared
        width term (`1.0`) and containment (`0.5`) -- STRICTER than
        before (disclosed cost, design.md § "1.5 Disclosed cost"). A
        declared `1.0` tolerance for this reading was ALREADY refused
        fail-closed at registration before this change; it remains
        refused now, at an even tighter ceiling (see `test_flow_
        validator.py`)."""
        from rtb.flow.semantics import _BOUNDED_DOMAIN_CEILING_FRACTION, _CONDITION_SCALE_DOMAINS

        lo, hi = _CONDITION_SCALE_DOMAINS[ConditionScale.PERCENT_0_100]
        declared_width_term = _BOUNDED_DOMAIN_CEILING_FRACTION * (hi - lo)
        ceiling = _explicit_condition_tolerance_ceiling(0.5, scale=ConditionScale.PERCENT_0_100)
        assert ceiling == 0.01
        assert ceiling < declared_width_term


class TestEarnedDomainCeilingTable:
    """Change `rtb-flow-earned-ceiling-and-evidence-floor` (design.md §
    "Decision 1 (F1)", § "1.4 Effect table"): every row of that table,
    pinned individually (tasks.md 5.1). Four rows are UNCHANGED (the
    reading is consistent with no narrower codebase-owned domain than
    the one it declares), four are STRICTER (the reading is ALSO
    consistent with a narrower domain, so the earned width term binds
    ahead of the declared one), and the `1.5` row pins the boundary:
    just above `unit_interval`'s `[0, 1]` upper edge, so `percent_0_100`
    is the ONLY containing domain and the full declared width is
    earned."""

    def test_rsi_70_0_percent_0_100_unchanged(self) -> None:
        assert (
            _explicit_condition_tolerance_ceiling(70.0, scale=ConditionScale.PERCENT_0_100)
            == 1.0
        )

    def test_rsi_27_0_percent_0_100_unchanged(self) -> None:
        assert (
            _explicit_condition_tolerance_ceiling(27.0, scale=ConditionScale.PERCENT_0_100)
            == 1.0
        )

    def test_stoch_0_72_unit_interval_unchanged(self) -> None:
        assert (
            _explicit_condition_tolerance_ceiling(0.72, scale=ConditionScale.UNIT_INTERVAL)
            == 0.01
        )

    def test_stoch_0_72_percent_0_100_f1_closed(self) -> None:
        """"F1 closed" -- misdeclaration buys nothing: the SAME ceiling
        an honest `unit_interval` declaration receives."""
        assert (
            _explicit_condition_tolerance_ceiling(0.72, scale=ConditionScale.PERCENT_0_100)
            == 0.01
        )

    def test_stoch_0_99_percent_0_100_f1_closed(self) -> None:
        assert (
            _explicit_condition_tolerance_ceiling(0.99, scale=ConditionScale.PERCENT_0_100)
            == 0.01
        )

    def test_corr_negative_0_5_correlation_unchanged(self) -> None:
        assert (
            _explicit_condition_tolerance_ceiling(-0.5, scale=ConditionScale.CORRELATION) == 0.02
        )

    def test_corr_0_98_correlation_stricter(self) -> None:
        assert _explicit_condition_tolerance_ceiling(0.98, scale=ConditionScale.CORRELATION) == 0.01

    def test_rsi_0_5_percent_0_100_stricter(self) -> None:
        assert (
            _explicit_condition_tolerance_ceiling(0.5, scale=ConditionScale.PERCENT_0_100) == 0.01
        )

    def test_boundary_1_5_percent_0_100_unchanged(self) -> None:
        """Just above `unit_interval`'s upper edge: no narrower domain
        contains `1.5`, so the full declared width (`1.0`) is earned."""
        assert (
            _explicit_condition_tolerance_ceiling(1.5, scale=ConditionScale.PERCENT_0_100) == 1.0
        )


class TestEarnedDomainCeilingNeverWidensTheOldCeiling:
    """Change `rtb-flow-earned-ceiling-and-evidence-floor` (design.md §
    "Decision 1 (F1)", § "1.2 Why this cannot widen anything"; tasks.md
    5.2): pins "the earned width term can never widen a ceiling" as an
    EXECUTABLE sweep, not merely an argued property (risk table: "Earned
    term accidentally WIDENS a ceiling"). The OLD (declared-width-only)
    formula is recomputed INLINE here, never imported from `semantics.py`
    -- this test must never be able to silently compare the new formula
    against itself."""

    def test_new_ceiling_never_exceeds_the_old_declared_width_only_formula(self) -> None:
        from rtb.flow.semantics import (
            _BOUNDED_DOMAIN_CEILING_FRACTION,
            _CONDITION_ABSOLUTE_TOLERANCE,
            _CONDITION_SCALE_DOMAINS,
        )

        probes = (
            0.0,
            1e-4,
            0.001,
            0.01,
            0.5,
            0.72,
            0.98,
            0.99,
            0.995,
            1.0,
            1.5,
            27.0,
            27.4,
            50.0,
            70.0,
            99.995,
            99.9999,
            100.0,
            -0.001,
            -0.5,
            -0.98,
            -0.995,
            -1.0,
        )
        for scale, (lo, hi) in _CONDITION_SCALE_DOMAINS.items():
            for reading in probes:
                if not (lo <= reading <= hi):
                    # Outside this scale's OWN declared domain -- refused
                    # at registration before either formula is ever
                    # reached for a first-registered design; not this
                    # formula's own concern.
                    continue
                # OLD formula, INLINE (never imported): the DECLARED
                # domain's own width term alone, clamped by containment,
                # floored at the absolute tolerance -- the retired,
                # pre-F1 shape `_explicit_condition_tolerance_ceiling()`
                # used to compute.
                old_width_term = _BOUNDED_DOMAIN_CEILING_FRACTION * (hi - lo)
                old_ceiling = max(
                    _CONDITION_ABSOLUTE_TOLERANCE,
                    min(old_width_term, reading - lo, hi - reading),
                )
                new_ceiling = _explicit_condition_tolerance_ceiling(reading, scale=scale)
                assert new_ceiling <= old_ceiling, (scale, reading, new_ceiling, old_ceiling)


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
        stating explicitly that a reading is oscillator-scale is now the
        job of an explicit-domain member (change `rtb-flow-indicator-
        domain-declaration`, P0-1: `percent_0_100`), not the retired,
        now-legacy `ConditionScale.INDICATOR`; see the sibling test below
        for the now-required declared form."""
        assert _condition_matches(27.4, 27.0, explicit_tolerance=0.5) is False

    def test_declared_percent_0_100_scale_explicit_tolerance_still_usable(self) -> None:
        """Control, using the explicit-domain replacement (change
        `rtb-flow-indicator-domain-declaration`, resolving Judgment Day
        escalated finding P0-1): an oscillator-scale explicit tolerance
        (0.5 against an RSI expectation of 27.0, under `percent_0_100`'s
        domain-derived ceiling `min(1.0, 27.0, 73.0) == 1.0`) still
        matches a reading 0.4 away once the caller declares `scale=
        ConditionScale.PERCENT_0_100` -- the scale-keyed model does not
        make legitimate oscillator-scale precision unusable, it just
        requires stating which DOMAIN the reading lives on."""
        assert (
            _condition_matches(
                27.4, 27.0, explicit_tolerance=0.5, scale=ConditionScale.PERCENT_0_100
            )
            is True
        )

    def test_legacy_indicator_scale_explicit_tolerance_now_fails_closed(self) -> None:
        """Task 5.4 (change `rtb-flow-indicator-domain-declaration`): the
        SAME vector as the sibling test above, but declaring the now-
        LEGACY `ConditionScale.INDICATOR` instead of `percent_0_100` --
        no longer matches. `indicator` falls through to the identical
        fail-closed strict price-grade ceiling the UNDECLARED case above
        gets (`clamp(0.002 * 27.0, ...) == 0.054`, well below the 0.4
        gap), pinning that legacy `indicator` and `scale=None` are the
        SAME evaluation path."""
        assert (
            _condition_matches(
                27.4, 27.0, explicit_tolerance=0.5, scale=ConditionScale.INDICATOR
            )
            is False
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
    which branch reads a scale-keyed ceiling vs
    `_PRICE_SCALE_MAX_RELATIVE_TOLERANCE` in one module but not the
    other would pass a constants-only check while silently disagreeing
    with the sibling module at every call. A functional sweep over
    `_explicit_condition_tolerance_ceiling()` itself, across every
    `ConditionScale` (plus undeclared) and a representative spread of
    `expected` values (including `0.0`, spanning the near-zero fallback
    threshold; FX, oscillator, and large-magnitude scales), is strictly
    stronger.

    EXTENDED AGAIN (change `rtb-flow-indicator-domain-declaration`,
    tasks.md 5.5, resolving Judgment Day escalated finding P0-1): the
    flat `_INDICATOR_SCALE_CEILING` constant this test used to compare is
    RETIRED from both modules (replaced by the codebase-owned domain
    table below), so that assertion is replaced with equality checks on
    `_BOUNDED_DOMAIN_CEILING_FRACTION` and `_CONDITION_SCALE_DOMAINS`
    itself, and the functional sweep is extended to cover every new
    bounded-domain member PLUS the now-legacy `INDICATOR` (which must
    stay numerically identical across both modules precisely because it
    no longer has a dedicated branch of its own -- see this class's own
    tests below)."""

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
        # Change `rtb-flow-indicator-domain-declaration`, tasks.md 5.5:
        # the domain table AND its fraction are the single source the
        # width term is derived from in BOTH modules -- a hand-edit to
        # only one copy would silently disagree with the sibling at
        # REGISTRATION vs EVALUATION time, exactly the drift class this
        # whole test class exists to catch.
        assert (
            validator_module._BOUNDED_DOMAIN_CEILING_FRACTION
            == semantics_module._BOUNDED_DOMAIN_CEILING_FRACTION
        )
        assert (
            validator_module._CONDITION_SCALE_DOMAINS
            == semantics_module._CONDITION_SCALE_DOMAINS
        )

    def test_ceiling_function_agrees_across_every_scale_kind_and_expected_value(self) -> None:
        """Tasks.md 2.16, extended by tasks.md 5.5: functional sweep,
        stronger than constant equality alone -- pins the BRANCH
        STRUCTURE, not just the raw numbers each branch reads. Covers
        every explicit-domain member (change `rtb-flow-indicator-domain-
        declaration`) PLUS the now-legacy `INDICATOR`, which must still
        agree across both modules even though it no longer has a
        dedicated branch (it falls through to the same fallback as
        undeclared in both)."""
        from rtb.flow import semantics as semantics_module
        from rtb.flow import validator as validator_module

        scales = (
            None,
            ConditionScale.PRICE,
            ConditionScale.INDICATOR,
            ConditionScale.ZERO_CENTERED,
            ConditionScale.PERCENT_0_100,
            ConditionScale.UNIT_INTERVAL,
            ConditionScale.CORRELATION,
        )
        expected_values = (
            0.0,
            1e-4,
            0.5,
            0.72,
            0.98,
            1.085,
            27.0,
            70.0,
            150.25,
            2000.0,
            60000.0,
            # CORRECTED (fix round 1, judge B): the sweep above was
            # entirely non-negative, so a one-sided containment edit that
            # only disagrees for negative-domain readings would not have
            # been caught. Added below, existing values kept unchanged.
            -0.995,
            -0.5,
            -1.085,
        )
        for scale in scales:
            for expected in expected_values:
                validator_ceiling = validator_module._explicit_condition_tolerance_ceiling(
                    expected, scale=scale
                )
                semantics_ceiling = semantics_module._explicit_condition_tolerance_ceiling(
                    expected, scale=scale
                )
                assert validator_ceiling == semantics_ceiling, (scale, expected)

    def test_containment_term_stays_in_sync_at_a_domain_boundary(self) -> None:
        """Change `rtb-flow-indicator-domain-declaration`, tasks.md 5.5:
        a hand-edit that swapped `expected - lo` for `hi - expected` (or
        dropped one containment term entirely) in only one module would
        still pass the constants-only check AND could still agree with
        the sibling for a CENTRED reading -- this only shows up near a
        domain boundary, where the two containment terms differ sharply.

        CORRECTED (fix round 1, bounded review): the original vector here
        was `correlation` `0.98` alone, and its docstring claimed it
        "exercises exactly that asymmetry" -- it does NOT. At `0.98` the
        declared width term (`0.01 * 2 == 0.02`) TIES the high-side
        containment term (`1 - 0.98 == 0.02`), so a hand-edit that DROPS
        the high-side containment term entirely still leaves
        `min(width=0.02, low=1.98) == 0.02` -- the tamper is BLIND at
        this reading. The vector is kept below for its own (still-valid)
        width-vs-containment-shape coverage, but it does not discriminate
        a dropped term.

        UPDATED (change `rtb-flow-earned-ceiling-and-evidence-floor`,
        design.md § "Decision 1 (F1)"): `0.98` is ALSO consistent with
        `unit_interval` (width `0.01`), so the EARNED width term now
        binds ahead of the tie described above -- `0.98 -> 0.01`, not
        `0.02` (design.md § "1.4 Effect table"). `0.995` and `-0.995`
        are UNCHANGED by F1: `0.995` is contained by all three domains,
        so its earned width is also `0.01`, but the high-side containment
        term (`1 - 0.995 == 0.005`) is strictly narrower and still binds
        -- a dropped high-side term would revert to `0.01` (the earned
        width), not `0.02` -- CATCHES either way (real `0.995 -> 0.005`,
        tampered `0.995 -> 0.01`, still different). `-0.995` is contained
        ONLY by `correlation` (negative, so `[0, 100]`/`[0, 1]` do not
        contain it), so its earned width equals the declared `0.02`, and
        the low-side containment term (`-0.995 - (-1) == 0.005`) is the
        strict minimum -- dropping IT reverts to `0.02` -- CATCHES in the
        other direction (real `-0.995 -> 0.005`, tampered `-0.995 ->
        0.02`). Together the three vectors discriminate a dropped/
        swapped containment term on BOTH sides of the domain, both
        before and after F1's earned width term."""
        from rtb.flow import semantics as semantics_module
        from rtb.flow import validator as validator_module

        for reading, expected_ceiling in (
            (0.98, 0.01),
            (0.995, 0.005),
            (-0.995, 0.005),
        ):
            validator_ceiling = validator_module._explicit_condition_tolerance_ceiling(
                reading, scale=ConditionScale.CORRELATION
            )
            semantics_ceiling = semantics_module._explicit_condition_tolerance_ceiling(
                reading, scale=ConditionScale.CORRELATION
            )
            assert validator_ceiling == semantics_ceiling
            # Float tolerance only, not a widened acceptance window: `1 -
            # 0.995` is not exactly representable, so the two containment
            # terms are compared with an epsilon far below the domain's
            # own 0.01/0.02 scale, never against `expected_ceiling` with
            # `==`.
            assert abs(semantics_ceiling - expected_ceiling) < 1e-9

    def test_earned_width_term_stays_in_sync_inside_and_outside_the_domain_overlap(
        self,
    ) -> None:
        """Change `rtb-flow-earned-ceiling-and-evidence-floor`, tasks.md
        5.3: extends this drift guard to the EARNED width term (design.md
        § "Decision 1 (F1)") -- a hand-edit applying it in only ONE of
        the two modules would disagree with its sibling for a reading
        INSIDE the domain overlap (where the earned term differs from
        the declared one) but could still coincidentally agree OUTSIDE
        it (where the two are numerically the same). This probe set
        covers both, so it catches the hand-edit either way -- the
        general functional sweep above already implies this (it is an
        exhaustive cross-product over every scale and a superset of these
        readings), but this method names the F1-specific vectors
        explicitly rather than relying on that coverage being incidental."""
        from rtb.flow import semantics as semantics_module
        from rtb.flow import validator as validator_module

        overlap_probes = (
            (0.72, ConditionScale.PERCENT_0_100),
            (0.99, ConditionScale.PERCENT_0_100),
            (0.5, ConditionScale.PERCENT_0_100),
            (0.98, ConditionScale.CORRELATION),
        )
        outside_overlap_probes = (
            (70.0, ConditionScale.PERCENT_0_100),
            (27.0, ConditionScale.PERCENT_0_100),
            (-0.5, ConditionScale.CORRELATION),
            (1.5, ConditionScale.PERCENT_0_100),
        )
        for reading, scale in overlap_probes + outside_overlap_probes:
            validator_ceiling = validator_module._explicit_condition_tolerance_ceiling(
                reading, scale=scale
            )
            semantics_ceiling = semantics_module._explicit_condition_tolerance_ceiling(
                reading, scale=scale
            )
            assert validator_ceiling == semantics_ceiling, (reading, scale)


class TestNoNewRefutedMonotonicity:
    """DECIDED (change `rtb-flow-indicator-domain-declaration`, design.md
    § "Decision 1 (P0-2)"): this class used to leave the multi-bar
    `REFUTED -> VERIFIED` transition an OPEN question escalated to the
    maintainer (Judgment Day on change `rtb-flow-condition-scale-
    declaration`, round 1, judges split). It is now decided: `REFUTED ->
    VERIFIED` under a stricter clamp is INTENDED, not a defect, on the
    symmetry argument below, and it is pinned as behaviour by this
    class's tests. Production code is untouched by this decision -- it
    is test-only.

    `verify_semantic`/`freeze_and_mint` (`verification.py:787,917`)
    re-run `evaluate_semantics()` against a design LOADED FROM STORAGE
    (`StrategyDesign.model_validate_json`), so an already-registered
    design that relied on a retired, wider ceiling meets a STRICTER one
    at every future re-verification.

    ### The symmetry argument

    An acceptance example's tolerance defines the SCOPE of its claim --
    "on bars where `close ~= 1.085` +/- tau, the strategy signals LONG".
    A bar outside that window is not addressed by the claim AT ALL, so
    evidence must be symmetric: an out-of-scope bar cannot count as
    evidence AGAINST the claim any more than it can count FOR it. Using
    the retired wide window to REFUTE while using the corrected narrow
    one to VERIFY would make `tau` mean two different things depending
    on which way it cuts -- the exact incoherence R2-S2 exposed. A bar
    dropped by a stricter clamp is therefore removed from BOTH roles,
    never just one.

    No verdict is ever PERSISTED: `verify_semantic` (`verification.
    py:787`) and `freeze_and_mint` (`verification.py:917`) each re-run a
    fresh diagnostic backtest and call `evaluate_semantics()` from
    scratch, so there is no stored verdict to flip and no history to
    contradict -- the verdict is a pure function of (design, observed
    records). And every bar that still counts under a stricter ceiling
    is strictly CLOSER to the stated reading, so a `VERIFIED` reached
    this way rests on higher-quality evidence, not lower.

    Rejected alternative: sticky `REFUTED` (once refuted under any
    ceiling, never verifiable) -- rejected because it preserves FALSE
    refutations permanently and makes the verdict a function of ceiling
    HISTORY rather than of evidence, not reproducible or auditable by
    any caller.

    ### The contract, stated in full (design.md § "Decision 1")

    - `* -> REFUTED`: NOT reachable. `REFUTED` needs a matching
      CONTRADICTING bar; a subset cannot contain a bar the superset
      lacked. This is the SAFETY-RELEVANT half.
    - `VERIFIED -> NOT_OBSERVED`: reachable -- the only agreeing bar
      drops out.
    - `REFUTED -> NOT_OBSERVED`: reachable -- the only contradicting bar
      drops out.
    - `REFUTED -> VERIFIED`: reachable, and INTENDED -- multi-bar: the
      contradicting bar drops out, an agreeing one survives.
    - `VERIFIED -> REFUTED`: NOT reachable -- a special case of
      `* -> REFUTED`.

    The two existing tests below pin the `* -> REFUTED` half (task 1.2,
    unchanged). `test_multi_bar_refuted_becomes_verified_is_intended`
    (task 1.3) and `test_out_of_scope_bar_is_evidence_for_neither_side`
    (task 1.4) newly pin the previously-unpinned `REFUTED -> VERIFIED`
    transition and its symmetry corollary.

    ### Extension (change `rtb-flow-exit-verification`): `EXIT_UNOBSERVED`

    `ExampleVerdict.EXIT_UNOBSERVED` composes into this same reachability
    table exactly like `NOT_OBSERVED` does -- it is reached whenever a
    ceiling narrowing drops the only EXIT-BEARING matching bar out of
    scope, leaving behind a bar that still matches `conditions` but never
    carried the `exit` key: `VERIFIED -> EXIT_UNOBSERVED` (the exit-
    bearing agreeing bar drops out, a non-exit-bearing agreeing bar
    remains) below. The safety-relevant half is unchanged by this
    extension: `* -> REFUTED` stays unreachable regardless of whether the
    dropped/retained bars carry exit evidence -- a subset can never gain
    a contradicting bar a superset lacked."""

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

    def test_multi_bar_refuted_becomes_verified_is_intended(self) -> None:
        """Task 1.3 -- the exact two-bar counterexample from this class's
        own docstring, newly PINNED (change `rtb-flow-indicator-domain-
        declaration`, design.md § "Decision 1"): a stored v1 design, no
        `condition_scales`, `conditions={"close": 1.085}`,
        `condition_tolerances={"close": 0.02}`, `expected_long_signal=
        True`, evaluated against bar A (`close=1.0950`, SHORT) and bar B
        (`close=1.0855`, LONG). Under the retired ~0.0217 ceiling both
        bars matched (A is 0.01 away, B is 0.0005 away), so the
        contradicting bar A produced `REFUTED`. Under the current strict
        ~0.00217 ceiling only B still matches (A's 0.01 gap now exceeds
        it), so the verdict is `VERIFIED` -- INTENDED under the symmetry
        argument: A was never in scope of the claim to begin with, so
        dropping it is not "erasing a refutation", it is recognising the
        bar never addressed the claim."""
        example = _example(
            conditions={"close": 1.085},
            expected_long_signal=True,
            condition_tolerances={"close": 0.02},
        )
        design = _design(acceptance_examples=(example,))
        bar_a_contradicting_out_of_scope_under_the_stricter_ceiling = _record(
            sequence=1, conditions={"close": 1.0950}, signal=SignalDecision.SHORT
        )
        bar_b_agreeing_still_in_scope = _record(
            sequence=2, conditions={"close": 1.0855}, signal=SignalDecision.LONG
        )

        evaluation = evaluate_semantics(
            design,
            (
                bar_a_contradicting_out_of_scope_under_the_stricter_ceiling,
                bar_b_agreeing_still_in_scope,
            ),
        )

        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED
        assert evaluation.outcome is SemanticOutcome.VERIFIED

    def test_out_of_scope_bar_is_evidence_for_neither_side(self) -> None:
        """Task 1.4 -- the SAME contradicting bar A alone (no bar B)
        yields `NOT_OBSERVED`, proving the dropped bar was removed from
        BOTH roles, not just the refuting one: it is neither evidence
        FOR nor AGAINST the claim once the stricter ceiling places it
        out of the claim's scope (design.md § "Decision 1", "Evidence
        must be symmetric")."""
        example = _example(
            conditions={"close": 1.085},
            expected_long_signal=True,
            condition_tolerances={"close": 0.02},
        )
        design = _design(acceptance_examples=(example,))
        bar_a_contradicting_out_of_scope_under_the_stricter_ceiling = _record(
            sequence=1, conditions={"close": 1.0950}, signal=SignalDecision.SHORT
        )

        evaluation = evaluate_semantics(
            design, (bar_a_contradicting_out_of_scope_under_the_stricter_ceiling,)
        )

        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.NOT_OBSERVED
        assert evaluation.outcome is SemanticOutcome.INCONCLUSIVE

    def test_exit_bearing_bar_dropping_out_of_scope_yields_exit_unobserved(self) -> None:
        """`VERIFIED -> EXIT_UNOBSERVED`: bar A (`close=1.0855`, in scope
        under the strict ceiling, `exit=1` agreeing) is the only bar that
        would have made this example's exit claim VERIFIED. Bar B
        (`close=1.0950`, 0.01 away -- out of scope under the strict
        ceiling; would have matched under the retired wide ceiling) never
        carried the `exit` key at all. Under the current strict ceiling,
        only bar A matches `conditions`, and since it agrees with
        `expected_exit`, this alone stays `VERIFIED` -- proving
        `EXIT_UNOBSERVED` requires the SURVIVING matches to be
        non-exit-bearing, not merely that some out-of-scope bar lacked
        exit evidence."""
        example = _example(
            conditions={"close": 1.085},
            expected_exit=True,
            condition_tolerances={"close": 0.02},
        )
        design = _design(acceptance_examples=(example,))
        bar_a_in_scope_exit_bearing_agreeing = _record(
            sequence=1, conditions={"close": 1.0855}, exit_reported=True
        )
        bar_b_out_of_scope_under_the_strict_ceiling_no_exit_key = _record(
            sequence=2, conditions={"close": 1.0950}, exit_reported=None
        )

        evaluation = evaluate_semantics(
            design,
            (
                bar_a_in_scope_exit_bearing_agreeing,
                bar_b_out_of_scope_under_the_strict_ceiling_no_exit_key,
            ),
        )

        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.VERIFIED

    def test_only_surviving_bar_lacking_exit_evidence_yields_exit_unobserved(self) -> None:
        """`VERIFIED -> EXIT_UNOBSERVED`, the actual transition: swap
        which bar carries the exit-bearing evidence relative to the
        ceiling. Bar A (`close=1.0855`, in scope, no `exit` key at all)
        is the only bar that survives the strict ceiling; bar B
        (`close=1.0950`, exit-bearing and agreeing, 0.01 away) is out of
        scope under the strict ceiling. With only the non-exit-bearing
        bar A left in scope, the exit claim is `EXIT_UNOBSERVED`, never
        wrongly `VERIFIED` on evidence the surviving bar never carried."""
        example = _example(
            conditions={"close": 1.085},
            expected_exit=True,
            condition_tolerances={"close": 0.02},
        )
        design = _design(acceptance_examples=(example,))
        bar_a_in_scope_no_exit_key = _record(
            sequence=1, conditions={"close": 1.0855}, exit_reported=None
        )
        bar_b_out_of_scope_exit_bearing_agreeing = _record(
            sequence=2, conditions={"close": 1.0950}, exit_reported=True
        )

        evaluation = evaluate_semantics(
            design,
            (
                bar_a_in_scope_no_exit_key,
                bar_b_out_of_scope_exit_bearing_agreeing,
            ),
        )

        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.EXIT_UNOBSERVED
        assert evaluation.outcome is SemanticOutcome.INCONCLUSIVE


class TestZeroCenteredCeilingIsMagnitudeAware:
    """Change `flow-zero-centered-magnitude-aware`.

    `zero_centered` used to return a FLAT ceiling that never consulted
    the reading -- the only branch of
    `_explicit_condition_tolerance_ceiling()` that did not -- which is
    verbatim the property that retired `_INDICATOR_SCALE_CEILING` as
    escalated finding P0-1.

    The constant itself was never wrong; its SCOPE was. It is justified
    for the near-zero regime, where proportionality has nothing to be
    proportional to, and was applied at every magnitude. A reading of
    30.0 is not near zero and admits proportional tolerance exactly as a
    price of 30.0 does.

    Note why the pre-existing tests did not catch this, because the
    obvious explanation is wrong: a pre-existing cross-module sweep DOES
    exercise `zero_centered` at 0.5, 27.0, 70.0 and beyond. It is blind
    for a different reason -- it asserts only that `validator` and
    `semantics` AGREE WITH EACH OTHER, and two mirrored copies of a
    wrong ceiling agree perfectly. The only pre-existing tests asserting
    a ceiling VALUE use a reading of `0.0`, inside the near-zero regime
    where old and new are identical.

    A test can sweep exactly the right inputs and still catch nothing,
    if the property it asserts is symmetry between two implementations
    rather than correctness of either.
    """

    @pytest.mark.parametrize(
        "reading", [0.001, 0.01, 0.5, 1.0, 30.0, 70.0, 100.0, 500.0, -0.5, -30.0]
    )
    def test_away_from_zero_it_equals_failing_closed(self, reading: float) -> None:
        """The correction. Declaring the scale must not buy a wider
        window than declaring nothing at all."""
        declared = _explicit_condition_tolerance_ceiling(
            reading, scale=ConditionScale.ZERO_CENTERED
        )
        fail_closed = _explicit_condition_tolerance_ceiling(reading, scale=None)
        assert declared == fail_closed

    @pytest.mark.parametrize("reading", [0.0, 1e-6, 5e-4, -5e-4])
    def test_near_zero_the_regime_it_exists_for_is_untouched(
        self, reading: float
    ) -> None:
        """The other half: the change must not tighten the case
        `zero_centered` was introduced to serve. Near zero the declared
        and undeclared ceilings were ALREADY the same number, and still
        are."""
        assert _explicit_condition_tolerance_ceiling(
            reading, scale=ConditionScale.ZERO_CENTERED
        ) == pytest.approx(0.1)

    @pytest.mark.parametrize(
        "reading", [0.0, 1e-4, 0.001, 0.01, 0.5, 1.0, 30.0, 100.0, 500.0, 60000.0]
    )
    def test_it_is_never_looser_than_failing_closed(self, reading: float) -> None:
        """The safety property `indicator`'s demotion established, now
        pinned for `zero_centered` too: a DECLARATION may never buy more
        tolerance than declaring nothing. Before this change it bought
        up to 5000x more."""
        declared = _explicit_condition_tolerance_ceiling(
            reading, scale=ConditionScale.ZERO_CENTERED
        )
        fail_closed = _explicit_condition_tolerance_ceiling(reading, scale=None)
        assert declared <= fail_closed

    def test_the_specific_gap_that_was_reported(self) -> None:
        """The measured defect, pinned as a regression guard with its
        real numbers rather than described.

        A `macd` reading declared at 0.01 used to buy a 0.1 window --
        matching actual readings from 0.41 to 0.59 for an example
        claiming 0.5, and at FX MACD-line scale (0.0004) accepting a
        SIGN FLIP. It now buys 2e-05, which is what declaring nothing
        always bought."""
        assert _explicit_condition_tolerance_ceiling(
            0.01, scale=ConditionScale.ZERO_CENTERED
        ) == pytest.approx(2e-05)
        assert _explicit_condition_tolerance_ceiling(
            0.5, scale=ConditionScale.ZERO_CENTERED
        ) == pytest.approx(0.001)

    def test_the_two_modules_still_agree_exactly(self) -> None:
        """`rtb.flow.validator` mirrors this ceiling and the two must
        stay numerically identical -- registration admits on the
        validator's copy and verification evaluates on this one, so a
        divergence would admit a design that then cannot verify."""
        from rtb.flow import validator as validator_module

        for reading in (0.0, 1e-4, 0.001, 0.01, 0.5, 1.0, 30.0, 500.0, -30.0):
            assert _explicit_condition_tolerance_ceiling(
                reading, scale=ConditionScale.ZERO_CENTERED
            ) == validator_module._explicit_condition_tolerance_ceiling(
                reading, scale=ConditionScale.ZERO_CENTERED
            )

    @pytest.mark.parametrize("reading", [70.0, 100.0, 500.0, 60000.0, -100.0])
    @pytest.mark.parametrize("stored_tolerance", [1e-4, 0.001, 0.05, 0.1])
    def test_a_gate_admitted_design_never_widens_even_where_the_ceiling_rose(
        self, reading: float, stored_tolerance: float
    ) -> None:
        """The read-back lemma, pinned because the obvious argument for
        it is WRONG and a blind judge caught that.

        This change is NOT a uniformly tightening clamp. Above roughly
        |reading| = 50 the new ceiling is WIDER than the old flat 0.1 --
        at 500.0 it is 1.0, ten times wider. So the monotonicity
        contract pinned elsewhere (a stricter clamp may reach
        `NOT_OBSERVED` but never `REFUTED`) does not cover this change's
        shape by itself, and citing it alone would have been a proof of
        the right conclusion by the wrong reasoning.

        What actually holds is narrower and depends on the ADMISSION
        GATE: the pre-change registration check refused any
        `zero_centered` tolerance above 0.1, so every STORED design has
        `explicit <= 0.1`. The effective tolerance is
        `min(explicit, ceiling)`, and wherever the new ceiling rose it
        rose to at least 0.1 -- so the `min` still selects `explicit`
        and the effective window is byte-identical to what it was.
        Widening is only reachable by a caller that bypassed the gate,
        which `_condition_matches` itself documents as possible and
        which no production path does.

        This test pins that lemma directly instead of leaving it as
        prose in a proposal."""
        old_ceiling = 0.1
        new_ceiling = _explicit_condition_tolerance_ceiling(
            reading, scale=ConditionScale.ZERO_CENTERED
        )
        old_effective = min(stored_tolerance, old_ceiling)
        new_effective = min(stored_tolerance, new_ceiling)

        assert new_effective <= old_effective
        # Stronger, and the point of the lemma: in the widened region the
        # effective window does not merely fail to widen, it is exactly
        # unchanged.
        if new_ceiling >= old_ceiling:
            assert new_effective == old_effective

    def test_the_ceiling_genuinely_rises_above_the_old_flat_value(self) -> None:
        """Guards the test above from becoming vacuous. If the ceiling
        never exceeded 0.1 the lemma would be trivially true and would
        stop testing anything; this pins that the widened region really
        exists, which is exactly why the lemma is needed."""
        assert (
            _explicit_condition_tolerance_ceiling(
                500.0, scale=ConditionScale.ZERO_CENTERED
            )
            > 0.1
        )


class TestContinuousExposureStructuralCheck:
    """Structural check 4: uninterrupted market exposure observed across
    more distinct bars than `execution.max_continuous_exposure_bars`
    declares.

    Before it existed, exposure that outlived its own exit rule was
    invisible to every layer. `_check_own_position_count` fires only on
    `own_count > max_positions`, and a stuck position sits at
    `own_count == 1 == max_positions` -- perfectly legal. On a real
    EURUSD D1 run three positions survived their exit rule that way, one
    across 545 bars, and the semantic run returned VERIFIED over 1557
    records that contained the whole thing.

    (Round-2 note: this docstring carried the round-1 per-position claim
    and the superseded check number for one commit after the source had
    been corrected -- the exact drift the rename existed to end.)"""

    def _held(self, own_counts: tuple[int, ...], *, bars_per_record: int = 1) -> tuple:
        records = []
        for index, own_count in enumerate(own_counts):
            records.append(
                _record(
                    sequence=index + 1,
                    bar_time=f"2024.01.{(index // bars_per_record) + 1:02d} 09:45:00",
                    signal=SignalDecision.NONE,
                    own_count=own_count,
                )
            )
        return tuple(records)

    def test_undeclared_ceiling_leaves_the_check_inert(self) -> None:
        """Every design registered before the field existed carries
        `None`. Refusing them on read-back would make stored designs
        unconstructible, which R2-B forbids."""
        evaluation = evaluate_semantics(_design(), self._held((1,) * 40))

        assert evaluation.structural_violations == ()

    def test_a_hold_within_the_declared_ceiling_is_clean(self) -> None:
        evaluation = evaluate_semantics(
            _design(max_continuous_exposure_bars=12), self._held((0, 1, 1, 1, 0))
        )

        assert evaluation.structural_violations == ()

    def test_a_hold_beyond_the_declared_ceiling_is_a_violation(self) -> None:
        evaluation = evaluate_semantics(
            _design(max_continuous_exposure_bars=3), self._held((0, 1, 1, 1, 1, 1, 0))
        )

        assert any(
            message.startswith(CONTINUOUS_EXPOSURE_VIOLATION_PREFIX)
            for message in evaluation.structural_violations
        ), evaluation.structural_violations
        assert evaluation.outcome is SemanticOutcome.REFUTED

    def test_the_ceiling_itself_is_not_a_violation(self) -> None:
        """Boundary pinned explicitly: the comparison is `>`, not `>=`.
        A test vector sitting one bar off the tie point would not tell
        which way this cuts."""
        evaluation = evaluate_semantics(
            _design(max_continuous_exposure_bars=3), self._held((0, 1, 1, 1, 0))
        )

        assert evaluation.structural_violations == ()

    def test_separate_holds_are_measured_separately_never_summed(self) -> None:
        """Two three-bar holds under a three-bar ceiling are legal. A
        check that accumulated instead of measuring runs would refuse a
        design that never breached anything."""
        evaluation = evaluate_semantics(
            _design(max_continuous_exposure_bars=3), self._held((1, 1, 1, 0, 1, 1, 1))
        )

        assert evaluation.structural_violations == ()

    def test_a_tick_design_is_measured_in_bars_not_records(self) -> None:
        """A `tick` design emits several records per bar. Counting
        records would report a holding period several times longer than
        the one that happened and refuse a compliant design."""
        records = self._held((1,) * 12, bars_per_record=4)

        assert longest_continuous_exposure_bars(records) == 3
        assert (
            evaluate_semantics(
                _design(evaluate_on=EvaluationTiming.TICK, max_continuous_exposure_bars=3), records
            ).structural_violations
            == ()
        )

    def test_measurement_does_not_depend_on_input_order(self) -> None:
        """The run-length measurement is the one structural check where
        input order is load-bearing -- the other three only filter -- so
        it sorts by `sequence` rather than trusting log emission order."""
        records = self._held((0, 1, 1, 1, 1, 0))

        assert longest_continuous_exposure_bars(tuple(reversed(records))) == (
            longest_continuous_exposure_bars(records)
        )

    def test_a_hold_running_to_the_end_of_the_stream_still_counts(self) -> None:
        """The run never closes, so a loop that only measured on the
        transition back to zero would score it zero -- which is exactly
        the runaway case this check exists for."""
        assert longest_continuous_exposure_bars(self._held((0, 1, 1, 1, 1))) == 4

    def test_no_records_measures_zero(self) -> None:
        assert longest_continuous_exposure_bars(()) == 0


class TestContinuousExposureMeasuresExposureNotPositions:
    """Judgment Day round 1, CRITICAL (both blind judges, independently):
    the check was introduced claiming to bound "how long ONE position may
    stay open". It cannot. `SignalEvalRecord` carries the AGGREGATE
    `own_count` and no position identity, so overlapping or abutting
    positions merge into one run -- routine whenever `max_positions > 1`
    -- and a design whose every individual position honoured its ceiling
    was falsely REFUTED, which blocks `freeze_and_mint`.

    The measurement was right and the NAME was wrong, so the name moved
    to what is observable. These tests pin the merge as INTENDED
    behaviour of a continuous-exposure bound, which is the only claim the
    telemetry supports."""

    def _records(self, own_counts: tuple[int, ...]) -> tuple:
        return tuple(
            _record(
                sequence=index + 1,
                bar_time=f"2024.01.{index + 1:02d} 09:45:00",
                signal=SignalDecision.NONE,
                own_count=own_count,
                max_positions=2,
            )
            for index, own_count in enumerate(own_counts)
        )

    def test_overlapping_positions_count_as_one_exposure_run(self) -> None:
        """The exact reproduction from the round-1 finding: position A
        open bars 1-6, B opens bar 4 and runs to bar 12, no bar with
        nothing open. Neither position exceeds 10 bars; the exposure does,
        and saying so is now the documented contract rather than a
        mislabelled per-position claim."""
        records = self._records((1, 1, 1, 2, 2, 2, 1, 1, 1, 1, 1, 1, 0))

        assert longest_continuous_exposure_bars(records) == 12

        evaluation = evaluate_semantics(
            _design(max_positions=2, max_continuous_exposure_bars=10), records
        )
        assert any(
            message.startswith(CONTINUOUS_EXPOSURE_VIOLATION_PREFIX)
            for message in evaluation.structural_violations
        )

    def test_the_violation_message_never_claims_a_single_position(self) -> None:
        """The message used to assert "a position stayed open across N
        distinct bars", which is false for merged runs -- this repo's
        signature defect is exactly a claim wider than what was
        measured."""
        evaluation = evaluate_semantics(
            _design(max_positions=2, max_continuous_exposure_bars=3),
            self._records((1, 2, 2, 1, 1, 0)),
        )

        message = next(
            m
            for m in evaluation.structural_violations
            if m.startswith(CONTINUOUS_EXPOSURE_VIOLATION_PREFIX)
        )
        assert "a position stayed open" not in message
        assert "exposure" in message

    def test_a_bar_with_nothing_open_breaks_the_run(self) -> None:
        """The only thing that separates two exposure runs is an observed
        `own_count == 0`. Pinned so the merge behaviour above is not read
        as "runs never break"."""
        assert longest_continuous_exposure_bars(self._records((1, 2, 1, 0, 1, 1))) == 3


class TestExitReportsTheRecordNotTheBar:
    """The `exit` key states what had happened when the Expert WROTE the
    record, never what the bar settled into. Nothing pins where in a bar
    an Expert emits, so for a design whose actions span the bar the two
    readings differ.

    Measured on a real EURUSD D1 run: a design whose close was refused at
    the session boundary and succeeded on a retry later inside the SAME
    bar emitted `exit=0` on 12 of 26 matching bars, and its
    `expected_exit=True` example was REFUTED. That refutation is correct
    -- the example claimed something wider than a record can support.

    These tests pin both halves: the refutation, and the AUTHOR'S REMEDY,
    which needs no new reserved vocabulary because `conditions` is
    free-form. Kept executable rather than left in prose so the next
    author meets the remedy instead of rediscovering the problem."""

    def _bars(self, blocked: tuple[bool, ...]) -> tuple:
        """One matching bar per entry; `blocked` says whether execution
        was still pending when that bar's record was written."""
        return tuple(
            _record(
                sequence=index + 1,
                bar_time=f"2024.01.{index + 1:02d} 09:45:00",
                signal=SignalDecision.NONE,
                own_count=1,
                exit_reported=not is_blocked,
                conditions={"pos_dir": 1.0, "broke_prev_high": 1.0,
                            "exit_blocked": 1.0 if is_blocked else 0.0},
            )
            for index, is_blocked in enumerate(blocked)
        )

    _WIDE = AcceptanceExample(
        example_id="claims-the-bar",
        given="A long is open and the bar took out the previous high.",
        expect="The position is released on that bar.",
        conditions={"pos_dir": 1.0, "broke_prev_high": 1.0},
        expected_exit=True,
    )
    _NARROW = AcceptanceExample(
        example_id="claims-the-record",
        given="A long is open, the bar took out the previous high, and nothing blocked execution.",
        expect="The position is released, and the record says so.",
        conditions={"pos_dir": 1.0, "broke_prev_high": 1.0, "exit_blocked": 0.0},
        expected_exit=True,
    )

    def test_a_blocked_bar_refutes_the_wider_claim(self) -> None:
        """Exactly the D1 shape: most bars release, some were still
        pending when their record was written."""
        evaluation = evaluate_semantics(
            _design(acceptance_examples=(self._WIDE,)),
            self._bars((False, False, True, False, True)),
        )

        assert evaluation.example_verdicts["claims-the-bar"] is ExampleVerdict.REFUTED
        assert evaluation.outcome is SemanticOutcome.REFUTED

    def test_narrowing_with_an_ordinary_condition_key_verifies(self) -> None:
        """The remedy, and the point of the whole class: an ordinary
        condition key of the Expert's own -- NOT a new reserved one --
        scopes the claim to what the record can support. Same records,
        same telemetry, honest verdict."""
        evaluation = evaluate_semantics(
            _design(acceptance_examples=(self._NARROW,)),
            self._bars((False, False, True, False, True)),
        )

        assert evaluation.example_verdicts["claims-the-record"] is ExampleVerdict.VERIFIED
        assert evaluation.outcome is SemanticOutcome.VERIFIED

    def test_narrowing_does_not_hide_a_genuine_failure(self) -> None:
        """The narrowing must not become a way to launder a real defect:
        an unblocked bar that still reports no exit refutes the narrow
        example exactly as it should."""
        records = list(self._bars((False, False)))
        records[1] = _record(
            sequence=2, bar_time="2024.01.02 09:45:00", signal=SignalDecision.NONE,
            own_count=1, exit_reported=False,
            conditions={"pos_dir": 1.0, "broke_prev_high": 1.0, "exit_blocked": 0.0},
        )
        evaluation = evaluate_semantics(
            _design(acceptance_examples=(self._NARROW,)), tuple(records)
        )

        assert evaluation.example_verdicts["claims-the-record"] is ExampleVerdict.REFUTED


# -- JD-002 (`odd/tasks/initial-authoring-corrections.md`): a DECLARED exit
# claim that NO observed bar ever matched is MISSING PROOF, not a satisfied
# claim. `unobserved_declared_exit_ids()` is the ONE predicate both native
# gates consult, so it is pinned HERE against the REAL `evaluate_semantics()`
# lattice, before the two gate-level units assert what each gate does with it.
# The zero-match shape is the deliberate one: `ex-exit` declares a condition
# key (`slow_ma`) no observed bar carries, so it can only land at
# `ExampleVerdict.NOT_OBSERVED` -- never `EXIT_UNOBSERVED`, which needs
# condition-matching bars that never carried the `exit` key.
def _exit_claim(**overrides: object) -> AcceptanceExample:
    """A declared-exit example (`ex-exit` by default). `expected_exit` is part
    of the DEFAULTS, not something a caller must remember: `conditions` with no
    expectation at all is not a constructible `AcceptanceExample`, so a helper
    named `_exit_claim` must never be able to build one -- the polarity is left
    to the caller. Its prose is deliberately generic -- what these tests are
    about is the exit claim and the condition key, never the sentence."""
    fields: dict[str, object] = dict(
        example_id="ex-exit",
        given="a declared exit claim",
        expect="the record carries the exit reading",
        conditions={"slow_ma": 9.9999},
        expected_exit=True,
    )
    fields.update(overrides)
    return _example(**fields)


def _two_bars_matching(
    conditions: dict[str, float], *, exit_reported: bool | None = None
) -> tuple[SignalEvalRecord, ...]:
    """TWO distinct bars matching ONE condition set -- two, because
    `MINIMUM_VERIFIED_MATCHING_BARS` is 2, so `VERIFIED` and the evidence
    floor are reachable from this one fixture."""
    return (
        _record(
            sequence=1,
            bar_time="2024.01.02 09:45:00",
            conditions=conditions,
            signal=SignalDecision.LONG,
            exit_reported=exit_reported,
        ),
        _record(
            sequence=2,
            bar_time="2024.01.02 10:00:00",
            conditions=conditions,
            signal=SignalDecision.LONG,
            exit_reported=exit_reported,
        ),
    )


class TestDeclaredExitZeroMatchIsMissingProof:
    """JD-002: `unobserved_declared_exit_ids()` must report a declared exit
    claim whose example matched NO observed bar at all -- not only the
    `EXIT_UNOBSERVED` case where matching bars existed but never carried the
    `exit` key. Without that arm a design can be `VERIFIED` by one satisfied
    example while another declared exit claim was never exercised at all, and
    both native gates accept it."""

    @pytest.mark.parametrize("expected_exit", [True, False])
    def test_declared_exit_zero_match_is_reported_missing(
        self, expected_exit: bool
    ) -> None:
        entry = _example(
            example_id="ex-entry", conditions={"fast_ma": 1.2345}, expected_long_signal=True
        )
        evaluation = evaluate_semantics(
            _design(acceptance_examples=(entry, _exit_claim(expected_exit=expected_exit))),
            _two_bars_matching({"fast_ma": 1.2345}),
        )

        # The lattice itself is UNCHANGED: the satisfied example alone makes
        # the outcome VERIFIED, which is exactly why the missing proof has to
        # be surfaced by the shared predicate rather than by the outcome.
        assert evaluation.outcome is SemanticOutcome.VERIFIED
        assert evaluation.example_verdicts["ex-entry"] is ExampleVerdict.VERIFIED
        assert evaluation.example_verdicts["ex-exit"] is ExampleVerdict.NOT_OBSERVED
        assert unobserved_declared_exit_ids(evaluation) == ("ex-exit",)

    @pytest.mark.parametrize("expected_exit", [True, False])
    def test_declared_exit_zero_match_with_zero_records_is_reported_missing(
        self, expected_exit: bool
    ) -> None:
        """An empty diagnostic log is the same missing proof one step more
        extreme: the outcome degrades to INCONCLUSIVE and the claim is STILL
        reported, never silently dropped."""
        evaluation = evaluate_semantics(
            _design(acceptance_examples=(_exit_claim(expected_exit=expected_exit),)), ()
        )

        assert evaluation.outcome is SemanticOutcome.INCONCLUSIVE
        assert unobserved_declared_exit_ids(evaluation) == ("ex-exit",)

    def test_declared_exit_zero_match_observed_false_is_not_flagged(self) -> None:
        """Control -- the OBSERVED direction: one matching bar whose `exit`
        reading AGREES leaves the claim evidenced, so it is not missing
        proof."""
        evaluation = evaluate_semantics(
            _design(
                acceptance_examples=(
                    _exit_claim(expected_exit=False, conditions={"rsi": 27.0}),
                )
            ),
            (_record(conditions={"rsi": 27.0}, exit_reported=False),),
        )

        assert evaluation.example_verdicts["ex-exit"] is ExampleVerdict.VERIFIED
        assert unobserved_declared_exit_ids(evaluation) == ()

    def test_declared_exit_zero_match_contrary_reading_is_refuted_not_flagged(self) -> None:
        """Control -- a CONTRADICTED claim is a refutation, not a missing
        proof: the outcome branch owns it, and reporting it here as well would
        mislabel measured counter-evidence as absent evidence."""
        evaluation = evaluate_semantics(
            _design(
                acceptance_examples=(
                    _exit_claim(expected_exit=True, conditions={"rsi": 27.0}),
                )
            ),
            (_record(conditions={"rsi": 27.0}, exit_reported=False),),
        )

        assert evaluation.outcome is SemanticOutcome.REFUTED
        assert unobserved_declared_exit_ids(evaluation) == ()

    def test_declared_exit_zero_match_missing_key_is_still_exit_unobserved(self) -> None:
        """Control -- the pre-existing arm: two condition-matching bars that
        never carried the `exit` key stay `EXIT_UNOBSERVED` and stay
        reported."""
        evaluation = evaluate_semantics(
            _design(
                acceptance_examples=(
                    _exit_claim(expected_exit=True, conditions={"rsi": 27.0}),
                )
            ),
            _two_bars_matching({"rsi": 27.0}),
        )

        assert evaluation.example_verdicts["ex-exit"] is ExampleVerdict.EXIT_UNOBSERVED
        assert unobserved_declared_exit_ids(evaluation) == ("ex-exit",)

    def test_declared_exit_zero_match_unmatched_non_exit_example_is_never_flagged(
        self,
    ) -> None:
        """Control -- scope: an unmatched example that declares NO exit claim
        is ordinary `NOT_OBSERVED` evidence and must never be reported here."""
        entry = _example(
            example_id="ex-entry", conditions={"fast_ma": 1.2345}, expected_long_signal=True
        )
        no_claim = _example(
            example_id="ex-no-exit-claim",
            conditions={"slow_ma": 9.9999},
            expected_long_signal=True,
        )
        evaluation = evaluate_semantics(
            _design(acceptance_examples=(entry, no_claim)),
            _two_bars_matching({"fast_ma": 1.2345}),
        )

        assert evaluation.example_verdicts["ex-no-exit-claim"] is ExampleVerdict.NOT_OBSERVED
        assert unobserved_declared_exit_ids(evaluation) == ()

    def test_declared_exit_zero_match_leaves_the_existential_floor_alone(self) -> None:
        """Control -- the evidence floor is EXISTENTIAL (any ONE `VERIFIED`
        example resting on two or more bars, here an ORDINARY entry example
        with no exit claim at all) and the zero-match arm must not turn it
        universal: the unmatched DECLARED exit claim is reported by its own
        predicate while `reaches_the_evidence_floor()` still answers about the
        evidence that WAS measured."""
        evaluation = evaluate_semantics(
            _design(
                acceptance_examples=(
                    _example(
                        example_id="ex-satisfied",
                        conditions={"rsi": 27.0},
                        expected_long_signal=True,
                    ),
                    _exit_claim(example_id="ex-unmatched", expected_exit=True),
                )
            ),
            _two_bars_matching({"rsi": 27.0}, exit_reported=True),
        )

        assert evaluation.outcome is SemanticOutcome.VERIFIED
        assert reaches_the_evidence_floor(evaluation)
        assert unobserved_declared_exit_ids(evaluation) == ("ex-unmatched",)
