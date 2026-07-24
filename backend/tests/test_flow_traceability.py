"""Tests for `rtb.flow.traceability` (change `rtb-flow-generation-front`,
Slice 3, Unit 3a, task 4.3).

Covers design § "Traceability": byte-identical re-build for identical
`(design, static_report, semantic_evaluation)` inputs; every requirement
row present exactly once; `evidence` string and structured fields never
disagree (spot-check each row kind); empty `structural_violations`/
`example_verdicts` edge cases (`NOT_APPLICABLE` design) produce
well-formed entries, not crashes.
"""

from __future__ import annotations

import json
from pathlib import Path

from rtb.flow.diagnostics import SignalDecision, SignalEvalRecord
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
from rtb.flow.semantics import (
    ANTI_LOOKAHEAD_VIOLATION_PREFIX,
    RISK_SIZING_VIOLATION_PREFIX,
    ExampleVerdict,
    SemanticEvaluation,
    SemanticOutcome,
    evaluate_semantics,
)
from rtb.flow.staticcheck import StaticCheckCode, StaticCheckReport, StaticFinding, StaticSeverity
from rtb.flow.traceability import build_traceability_entries, write_traceability


def _design(
    *,
    acceptance_examples: tuple[AcceptanceExample, ...] | None = None,
) -> StrategyDesign:
    return StrategyDesign(
        schema_version=1,
        strategy_id="traceability-fixture",
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        behavior="Fixture design for rtb.flow.traceability tests.",
        signals=SignalSpec(entry_description="RSI(14) < 30", exit_description="RSI(14) > 70"),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1),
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


_EMPTY_STATIC_REPORT = StaticCheckReport(findings=())


class TestByteIdenticalRebuild:
    def test_repeated_build_and_write_is_byte_identical(self, tmp_path: Path) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="RSI drops below 30",
            expect="opens long",
            conditions={"rsi": 27.0},
            expected_long_signal=True,
        )
        design = _design(acceptance_examples=(example,))
        records = (
            SignalEvalRecord(
                sequence=1,
                bar_time="2024.01.02 09:45:00",
                shift=1,
                signal=SignalDecision.LONG,
                own_count=0,
                max_positions=1,
                lot=0.10,
                conditions={"rsi": 27.0},
            ),
        )
        evaluation = evaluate_semantics(design, records)

        entries_1 = build_traceability_entries(
            design, static_report=_EMPTY_STATIC_REPORT, semantic_evaluation=evaluation
        )
        entries_2 = build_traceability_entries(
            design, static_report=_EMPTY_STATIC_REPORT, semantic_evaluation=evaluation
        )

        (tmp_path / "run1").mkdir()
        (tmp_path / "run2").mkdir()
        write_traceability(tmp_path / "run1", entries_1)
        write_traceability(tmp_path / "run2", entries_2)

        first_bytes = (tmp_path / "run1" / "traceability.json").read_bytes()
        second_bytes = (tmp_path / "run2" / "traceability.json").read_bytes()
        assert first_bytes == second_bytes


class TestEveryRequirementRowPresentExactlyOnce:
    def test_four_fixed_rows_plus_one_per_example(self, tmp_path: Path) -> None:
        design = _design(
            acceptance_examples=(
                AcceptanceExample(example_id="ex1", given="a", expect="b"),
                AcceptanceExample(example_id="ex2", given="c", expect="d"),
            )
        )
        evaluation = evaluate_semantics(design, ())
        entries = build_traceability_entries(
            design, static_report=_EMPTY_STATIC_REPORT, semantic_evaluation=evaluation
        )
        code_refs = [entry.code_ref for entry in entries]
        assert code_refs == [
            "signals.entry",
            "signals.exit",
            "risk",
            "execution.evaluate_on",
            "ex1",
            "ex2",
        ]
        assert len(code_refs) == len(set(code_refs))


class TestEvidenceNeverDisagreesWithStructuredFields:
    def test_entry_row_semantic_verdict_matches_overall_outcome(self) -> None:
        design = _design()
        evaluation = evaluate_semantics(design, ())
        entries = build_traceability_entries(
            design, static_report=_EMPTY_STATIC_REPORT, semantic_evaluation=evaluation
        )
        entry_row = next(entry for entry in entries if entry.code_ref == "signals.entry")
        assert entry_row.semantic_verdict == evaluation.outcome.value
        assert entry_row.semantic_verdict in entry_row.evidence

    def test_example_row_semantic_verdict_matches_its_own_verdict(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="RSI drops below 30",
            expect="opens long",
            conditions={"rsi": 27.0},
            expected_long_signal=True,
        )
        design = _design(acceptance_examples=(example,))
        records = (
            SignalEvalRecord(
                sequence=1,
                bar_time="2024.01.02 09:45:00",
                shift=1,
                signal=SignalDecision.LONG,
                own_count=0,
                max_positions=1,
                lot=0.10,
                conditions={"rsi": 27.0},
            ),
        )
        evaluation = evaluate_semantics(design, records)
        entries = build_traceability_entries(
            design, static_report=_EMPTY_STATIC_REPORT, semantic_evaluation=evaluation
        )
        example_row = next(entry for entry in entries if entry.code_ref == "ex1")
        assert example_row.semantic_verdict == "VERIFIED"
        assert example_row.verification_record_ids == (1,)

    def test_static_check_codes_only_lists_passing_codes(self) -> None:
        static_report = StaticCheckReport(
            findings=(
                StaticFinding(
                    code=StaticCheckCode.TRADE_BYPASS,
                    severity=StaticSeverity.FAIL,
                    message="bad",
                    line=1,
                ),
            )
        )
        design = _design()
        evaluation = evaluate_semantics(design, ())
        entries = build_traceability_entries(
            design, static_report=static_report, semantic_evaluation=evaluation
        )
        entry_row = next(entry for entry in entries if entry.code_ref == "signals.entry")
        assert "TRADE_BYPASS" not in entry_row.static_check_codes
        assert "POSITION_BYPASS" in entry_row.static_check_codes

    def test_risk_row_static_check_codes_is_none(self) -> None:
        design = _design()
        evaluation = evaluate_semantics(design, ())
        entries = build_traceability_entries(
            design, static_report=_EMPTY_STATIC_REPORT, semantic_evaluation=evaluation
        )
        risk_row = next(entry for entry in entries if entry.code_ref == "risk")
        assert risk_row.static_check_codes is None


class TestNotApplicableDesignProducesWellFormedEntries:
    def test_zero_records_and_prose_only_examples_never_crash(self, tmp_path: Path) -> None:
        design = _design()
        evaluation = evaluate_semantics(design, ())
        assert evaluation.structural_violations == ()
        entries = build_traceability_entries(
            design, static_report=_EMPTY_STATIC_REPORT, semantic_evaluation=evaluation
        )
        assert len(entries) == 5  # 4 fixed rows + 1 acceptance example
        write_traceability(tmp_path, entries)
        payload = json.loads((tmp_path / "traceability.json").read_text(encoding="utf-8"))
        assert len(payload) == 5
        for row in payload:
            assert row["evidence"]

    def test_risk_and_execution_verdicts_are_not_checked_with_zero_records(self) -> None:
        design = _design()
        evaluation = evaluate_semantics(design, ())
        entries = build_traceability_entries(
            design, static_report=_EMPTY_STATIC_REPORT, semantic_evaluation=evaluation
        )
        risk_row = next(entry for entry in entries if entry.code_ref == "risk")
        execution_row = next(
            entry for entry in entries if entry.code_ref == "execution.evaluate_on"
        )
        assert risk_row.semantic_verdict == "NOT_CHECKED"
        assert execution_row.semantic_verdict == "NOT_CHECKED"


class TestStructuralViolationPrefixSingleSource:
    """Pins the coupling between `rtb.flow.semantics`'s own structural-
    violation message prefixes (`RISK_SIZING_VIOLATION_PREFIX`,
    `ANTI_LOOKAHEAD_VIOLATION_PREFIX`) and this module's `startswith`
    classification -- a directly-constructed `SemanticEvaluation`
    (bypassing `evaluate_semantics()`) so future wording drift between
    the two modules is caught even though this REFUTED branch is
    currently unreachable on the loop's own traceability-build path."""

    def test_risk_and_anti_lookahead_structural_violations_derive_refuted(self) -> None:
        design = _design()
        record = SignalEvalRecord(
            sequence=1,
            bar_time="2024.01.02 09:45:00",
            shift=0,
            signal=SignalDecision.LONG,
            own_count=0,
            max_positions=1,
            lot=0.50,
            conditions={},
        )
        evaluation = SemanticEvaluation(
            outcome=SemanticOutcome.REFUTED,
            example_verdicts={"ex1": ExampleVerdict.UNCHECKED},
            structural_violations=(
                f"{RISK_SIZING_VIOLATION_PREFIX} 1 SIGNAL_EVAL record(s) report a lot value "
                "inconsistent with design.risk (mode=fixed_lot) (sequences: [1])",
                f"{ANTI_LOOKAHEAD_VIOLATION_PREFIX} 1 SIGNAL_EVAL record(s) evaluated with "
                "shift < 1 despite execution.evaluate_on == closed_bar (sequences: [1])",
            ),
            records_observed=1,
            records=(record,),
        )
        entries = build_traceability_entries(
            design, static_report=_EMPTY_STATIC_REPORT, semantic_evaluation=evaluation
        )
        risk_row = next(entry for entry in entries if entry.code_ref == "risk")
        execution_row = next(
            entry for entry in entries if entry.code_ref == "execution.evaluate_on"
        )
        assert risk_row.semantic_verdict == "REFUTED"
        assert execution_row.semantic_verdict == "REFUTED"
