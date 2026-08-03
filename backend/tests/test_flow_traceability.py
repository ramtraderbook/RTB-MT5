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
from rtb.flow.traceability import (
    _continuous_exposure_semantic_verdict,
    _example_evidence,
    build_traceability_entries,
    write_traceability,
)


def _design(
    *,
    acceptance_examples: tuple[AcceptanceExample, ...] | None = None,
    risk: PositionSizing | None = None,
    evaluate_on: EvaluationTiming = EvaluationTiming.CLOSED_BAR,
    max_continuous_exposure_bars: int | None = None,
) -> StrategyDesign:
    return StrategyDesign(
        schema_version=1,
        strategy_id="traceability-fixture",
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        behavior="Fixture design for rtb.flow.traceability tests.",
        signals=SignalSpec(entry_description="RSI(14) < 30", exit_description="RSI(14) > 70"),
        risk=risk or PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(
            evaluate_on=evaluate_on,
            max_positions=1,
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


class TestWriteTraceabilityNeverTranslatesLineEndings:
    """D3 (cross-agent Judgment Day round 1, tasks.md 3.4): the original
    `Path.write_text(payload, encoding="utf-8")` opened its file in TEXT
    mode with the default `newline=None`, which enables Python's
    universal-newline TRANSLATION on write -- every `\\n` `json.dumps()`
    emits was rewritten to `os.linesep` (`\\r\\n` on Windows, the
    platform this codebase's toolchain actually runs on per `CLAUDE.md`).
    The docstring's own "byte-identical for identical `entries`" claim
    was therefore false ACROSS platforms, even though `TestByteIdentical
    Rebuild` above already proved it true on any ONE platform. Fixed by
    opening with `newline=""` (mirrors `rtb/tracking/logger.py`'s own
    established convention for this identical problem) so the written
    bytes contain only the plain `\\n` `json.dumps()` itself emits."""

    def test_written_bytes_contain_no_carriage_return(self, tmp_path: Path) -> None:
        design = _design()
        evaluation = evaluate_semantics(design, ())
        entries = build_traceability_entries(
            design, static_report=_EMPTY_STATIC_REPORT, semantic_evaluation=evaluation
        )

        write_traceability(tmp_path, entries)

        written_bytes = (tmp_path / "traceability.json").read_bytes()
        assert b"\r" not in written_bytes

    def test_written_bytes_equal_the_utf8_encoded_payload_exactly(self, tmp_path: Path) -> None:
        design = _design()
        evaluation = evaluate_semantics(design, ())
        entries = build_traceability_entries(
            design, static_report=_EMPTY_STATIC_REPORT, semantic_evaluation=evaluation
        )
        expected_payload = json.dumps(
            [entry.model_dump(mode="json") for entry in entries],
            indent=2,
            sort_keys=True,
        )

        write_traceability(tmp_path, entries)

        written_bytes = (tmp_path / "traceability.json").read_bytes()
        assert written_bytes == expected_payload.encode("utf-8")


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


class TestExampleEvidenceExitUnobserved:
    """Judgment Day CRITICAL 1 (bounded fix round): `_example_evidence()`
    had branches for UNCHECKED/NOT_OBSERVED/VERIFIED and a catch-all
    ("at least one contradicted the expected signal") -- `ExampleVerdict.
    EXIT_UNOBSERVED` (change `rtb-flow-exit-verification`) fell into that
    catch-all, fabricating a contradiction that never happened: matching
    bars were observed, they simply never carried the `exit` key at all.
    This class pins the new dedicated branch, and that the fabricated
    "contradicted" wording never appears for this verdict."""

    def test_exit_unobserved_evidence_states_no_contradiction(self) -> None:
        example = AcceptanceExample(
            example_id="ex1",
            given="RSI drops below 30",
            expect="opens long, then closes",
            conditions={"rsi": 27.0},
            expected_exit=True,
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
                exit_reported=None,
            ),
            SignalEvalRecord(
                sequence=2,
                bar_time="2024.01.02 10:00:00",
                shift=1,
                signal=SignalDecision.LONG,
                own_count=0,
                max_positions=1,
                lot=0.10,
                conditions={"rsi": 27.0},
                exit_reported=None,
            ),
        )
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts["ex1"] is ExampleVerdict.EXIT_UNOBSERVED

        entries = build_traceability_entries(
            design, static_report=_EMPTY_STATIC_REPORT, semantic_evaluation=evaluation
        )
        example_row = next(entry for entry in entries if entry.code_ref == "ex1")

        assert example_row.semantic_verdict == "EXIT_UNOBSERVED"
        assert "2 matching bar(s) observed" in example_row.evidence
        assert "none of them reported an exit outcome" in example_row.evidence
        assert "neither confirmed nor refuted" in example_row.evidence
        # The defect this test guards against: the catch-all's fabricated
        # wording must never appear for this verdict.
        assert "contradicted" not in example_row.evidence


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


class TestRiskRecordIdsAgreeWithEvaluator:
    """Audit finding G3.2: `_risk_record_ids()` filtered `lot > 0.0`
    while `semantics._check_risk_sizing()` evaluates every `lot != 0.0`
    -- a run whose only non-zero lots were NEGATIVE was `REFUTED` by the
    evaluator (G2.5: a negative lot is always a violation) yet this row
    reported `NOT_CHECKED` with an empty `verification_record_ids`,
    claiming the check never ran when it in fact ran and refuted the
    design. The two predicates must always agree."""

    def test_negative_only_lots_are_refuted_not_not_checked(self) -> None:
        design = _design(
            risk=PositionSizing(mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=100.0)
        )
        record = SignalEvalRecord(
            sequence=7,
            bar_time="2024.01.02 09:45:00",
            shift=1,
            signal=SignalDecision.LONG,
            own_count=0,
            max_positions=1,
            lot=-0.5,
            conditions={},
        )
        evaluation = evaluate_semantics(design, (record,))
        assert evaluation.outcome is SemanticOutcome.REFUTED

        entries = build_traceability_entries(
            design, static_report=_EMPTY_STATIC_REPORT, semantic_evaluation=evaluation
        )
        risk_row = next(entry for entry in entries if entry.code_ref == "risk")

        assert risk_row.semantic_verdict == "REFUTED"
        assert risk_row.verification_record_ids == (7,)
        assert "REFUTED" in risk_row.evidence

    def test_positive_lots_still_agree_regression(self) -> None:
        """Control: the pre-existing positive-lot path must keep
        behaving identically (the predicate widened from `lot > 0.0` to
        `lot != 0.0`, which changes nothing for a positive value)."""
        design = _design()
        record = SignalEvalRecord(
            sequence=3,
            bar_time="2024.01.02 09:45:00",
            shift=1,
            signal=SignalDecision.LONG,
            own_count=0,
            max_positions=1,
            lot=0.10,
            conditions={},
        )
        evaluation = evaluate_semantics(design, (record,))
        entries = build_traceability_entries(
            design, static_report=_EMPTY_STATIC_REPORT, semantic_evaluation=evaluation
        )
        risk_row = next(entry for entry in entries if entry.code_ref == "risk")

        assert risk_row.semantic_verdict == "VERIFIED"
        assert risk_row.verification_record_ids == (3,)


class TestNewbarGateNeverRunIsNeverReportedAsPassing:
    """Audit finding G3.3: `_check_newbar_gate()` (`rtb.flow.staticcheck`)
    returns immediately, WITHOUT evaluating anything, whenever
    `design.execution.evaluate_on != closed_bar` -- it therefore never
    emits a `NEWBAR_GATE_MISSING` FAIL finding for a `tick` design, but
    NOT because the design passed the check; the check never ran.
    `_passing_codes()` alone cannot distinguish "ran and passed" from
    "never ran" (both look like "no FAIL finding"), so reporting
    `NEWBAR_GATE_MISSING` as a passing static code here contradicted
    both `semantics.py`'s own "absence of counter-evidence is never
    evidence" discipline and this SAME row's own `semantic_verdict`
    (`NOT_CHECKED`)."""

    def test_tick_design_execution_row_reports_no_static_codes_at_all(self) -> None:
        design = _design(evaluate_on=EvaluationTiming.TICK)
        # A real `StaticCheckReport` over a tick design emits NO
        # NEWBAR_GATE_MISSING finding at all (`_check_newbar_gate()`
        # returns `[]` immediately) -- the empty fixture report below
        # models exactly that real shape.
        evaluation = evaluate_semantics(design, ())
        entries = build_traceability_entries(
            design, static_report=_EMPTY_STATIC_REPORT, semantic_evaluation=evaluation
        )
        execution_row = next(
            entry for entry in entries if entry.code_ref == "execution.evaluate_on"
        )

        assert execution_row.semantic_verdict == "NOT_CHECKED"
        # The check never ran -- it must never be reported as a passing
        # static code (previously `static_check_codes ==
        # ("NEWBAR_GATE_MISSING",)`, contradicting `semantic_verdict`
        # above).
        assert execution_row.static_check_codes is None

    def test_closed_bar_design_still_reports_the_passing_code(self) -> None:
        """Control: a `closed_bar` design where the gate genuinely ran
        and passed must keep reporting `NEWBAR_GATE_MISSING` as a
        passing static code, unchanged."""
        design = _design(evaluate_on=EvaluationTiming.CLOSED_BAR)
        evaluation = evaluate_semantics(design, ())
        entries = build_traceability_entries(
            design, static_report=_EMPTY_STATIC_REPORT, semantic_evaluation=evaluation
        )
        execution_row = next(
            entry for entry in entries if entry.code_ref == "execution.evaluate_on"
        )

        assert execution_row.static_check_codes == ("NEWBAR_GATE_MISSING",)


class TestContinuousExposureRow:
    """Judgment Day round 2: the `execution.max_continuous_exposure_bars`
    row and its verdict helper shipped in the round-1 fix commit with
    ZERO coverage, in a file where every other structural-check row has
    dedicated tests. It exists because the `execution.evaluate_on` row's
    verdict is computed from the anti-lookahead prefix alone, so a design
    REFUTED purely on exposure was reported there as VERIFIED."""

    def _records(self, own_counts: tuple[int, ...]) -> tuple[SignalEvalRecord, ...]:
        return tuple(
            SignalEvalRecord(
                sequence=index + 1,
                bar_time=f"2024.01.{index + 1:02d} 09:45:00",
                shift=1,
                signal=SignalDecision.NONE,
                own_count=own_count,
                max_positions=1,
                lot=0.0,
                conditions={},
            )
            for index, own_count in enumerate(own_counts)
        )

    def _rows(self, design, records):
        evaluation = evaluate_semantics(design, records)
        entries = build_traceability_entries(
            design, static_report=_EMPTY_STATIC_REPORT, semantic_evaluation=evaluation
        )
        return {entry.code_ref: entry for entry in entries}, evaluation

    def test_no_row_when_the_ceiling_is_undeclared(self) -> None:
        rows, _ = self._rows(_design(), self._records((1, 1, 1, 1, 0)))

        assert "execution.max_continuous_exposure_bars" not in rows

    def test_a_compliant_run_reports_verified_with_the_measurement(self) -> None:
        rows, evaluation = self._rows(
            _design(max_continuous_exposure_bars=10), self._records((0, 1, 1, 1, 0))
        )

        row = rows["execution.max_continuous_exposure_bars"]
        assert row.semantic_verdict == "VERIFIED"
        assert "3 distinct bar(s)" in row.evidence
        assert "ceiling of 10" in row.evidence
        assert evaluation.structural_violations == ()

    def test_a_breach_reports_refuted_and_agrees_with_the_overall_outcome(self) -> None:
        """The row can never contradict the design's own outcome: a
        REFUTED verdict here requires a violation message, and any
        structural violation forces the overall outcome to REFUTED."""
        design = _design(max_continuous_exposure_bars=3)
        rows, evaluation = self._rows(design, self._records((0, 1, 1, 1, 1, 1, 0)))

        row = rows["execution.max_continuous_exposure_bars"]
        assert row.semantic_verdict == "REFUTED"
        assert evaluation.outcome is SemanticOutcome.REFUTED
        assert "5 distinct bar(s)" in row.evidence

    def test_the_evaluate_on_row_is_not_the_one_reporting_it(self) -> None:
        """The defect this row exists to fix: before it, the execution
        row said VERIFIED while the design was REFUTED on exposure."""
        rows, _ = self._rows(
            _design(max_continuous_exposure_bars=3), self._records((0, 1, 1, 1, 1, 1, 0))
        )

        assert rows["execution.evaluate_on"].semantic_verdict == "VERIFIED"
        assert rows["execution.max_continuous_exposure_bars"].semantic_verdict == "REFUTED"

    def test_zero_records_reports_not_checked(self) -> None:
        rows, _ = self._rows(_design(max_continuous_exposure_bars=3), ())

        assert rows["execution.max_continuous_exposure_bars"].semantic_verdict == "NOT_CHECKED"

    def test_the_undeclared_guard_is_a_precondition_not_a_reachable_branch(self) -> None:
        """`build_traceability_entries` omits the row entirely when the
        ceiling is undeclared, so the helper's own `None` guard is
        unreachable through production wiring. It is kept as a defensive
        precondition -- dropping it would make a direct call return
        VERIFIED for a check that never ran -- and exercised here so it is
        covered rather than merely dead."""
        verdict = _continuous_exposure_semantic_verdict(
            _design(), evaluate_semantics(_design(), self._records((1, 1, 1)))
        )

        assert verdict == "NOT_CHECKED"


class TestEvidenceNamesTheClaimThatWasActuallyJudged:
    """`_example_evidence`'s VERIFIED and REFUTED strings said "the
    expected signal" whatever the example asserted, so an `expected_exit`
    example that was verified or contradicted had the wrong claim named
    in a durable `traceability.json`.

    Same class of false statement in a persisted artifact that the
    `EXIT_UNOBSERVED` branch beside them was added to stop, left in the
    two branches next to it. It stopped being hypothetical when a real
    EURUSD D1 design produced 12 exit contradictions."""

    def test_a_refuted_exit_example_names_the_exit_claim(self) -> None:
        evidence = _example_evidence(ExampleVerdict.REFUTED, (1, 2), declares_exit=True)

        assert "expected_exit claim" in evidence
        assert "expected signal" not in evidence

    def test_a_verified_exit_example_names_the_exit_claim(self) -> None:
        evidence = _example_evidence(ExampleVerdict.VERIFIED, (1, 2), declares_exit=True)

        assert "expected_exit claim" in evidence
        assert "expected signal" not in evidence

    def test_a_signal_example_still_names_the_signal(self) -> None:
        """The default must not drift: an ordinary long/short example
        keeps its original wording, so this is additive rather than a
        rename of every existing evidence string."""
        for verdict in (ExampleVerdict.VERIFIED, ExampleVerdict.REFUTED):
            evidence = _example_evidence(verdict, (1, 2))
            assert "expected signal" in evidence, verdict
            assert "expected_exit" not in evidence, verdict
