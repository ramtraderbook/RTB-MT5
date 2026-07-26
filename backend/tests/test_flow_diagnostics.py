"""Tests for `rtb.flow.diagnostics` (change `rtb-flow-generation-front`,
Slice 3, Unit 3a, task 2.11).

Covers design § "Diagnostic-log parser": RTB-marker line recognition
tolerant of an MT5-style prefix; non-RTB lines ignored; malformed-shape
RTB line raises; version mismatch raises; payload grammar (dup key,
missing `=`) raises; `SIGNAL_EVAL` reserved-key extraction + non-numeric
extra key raises; `sequence` numbering stable and 1-based.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rtb.flow.diagnostics import (
    DiagnosticRecord,
    SignalDecision,
    extract_signal_evals,
    parse_diagnostic_log,
)
from rtb.flow.errors import DiagnosticParseError

_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "diagnostics"
_KERNEL_VERSION = "1.0.0"


def _read_fixture(name: str) -> str:
    return (_FIXTURES_DIR / name).read_text(encoding="utf-8")


class TestLineRecognition:
    def test_rtb_marker_lines_tolerant_of_mt5_style_prefix(self) -> None:
        text = _read_fixture("good.log")
        records = parse_diagnostic_log(text, expected_kernel_version=_KERNEL_VERSION)
        assert len(records) == 3
        assert all(isinstance(record, DiagnosticRecord) for record in records)

    def test_non_rtb_lines_are_silently_skipped(self) -> None:
        text = _read_fixture("good.log")
        records = parse_diagnostic_log(text, expected_kernel_version=_KERNEL_VERSION)
        # Two ordinary Journal-noise lines exist in the fixture; neither
        # produced a DiagnosticRecord, and every RTB-marked line's event
        # is exactly SIGNAL_EVAL (noise never leaks through as an event).
        assert all(record.event == "SIGNAL_EVAL" for record in records)

    def test_sequence_numbering_is_1_based_and_counts_only_rtb_lines(self) -> None:
        text = _read_fixture("good.log")
        records = parse_diagnostic_log(text, expected_kernel_version=_KERNEL_VERSION)
        assert [record.sequence for record in records] == [1, 2, 3]

    def test_malformed_shape_line_raises(self) -> None:
        text = _read_fixture("bad_malformed.log")
        with pytest.raises(DiagnosticParseError):
            parse_diagnostic_log(text, expected_kernel_version=_KERNEL_VERSION)

    def test_kernel_version_mismatch_raises(self) -> None:
        text = _read_fixture("bad_version_mismatch.log")
        with pytest.raises(DiagnosticParseError):
            parse_diagnostic_log(text, expected_kernel_version=_KERNEL_VERSION)


class TestPayloadGrammar:
    def test_duplicate_payload_key_raises(self) -> None:
        text = _read_fixture("bad_payload_dup_key.log")
        with pytest.raises(DiagnosticParseError):
            parse_diagnostic_log(text, expected_kernel_version=_KERNEL_VERSION)

    def test_payload_segment_missing_equals_raises(self) -> None:
        text = _read_fixture("bad_payload_missing_eq.log")
        with pytest.raises(DiagnosticParseError):
            parse_diagnostic_log(text, expected_kernel_version=_KERNEL_VERSION)

    def test_payload_value_containing_equals_preserved_whole(self) -> None:
        line = (
            "RTB|1.0.0|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;signal=long;"
            "own_count=0;max_positions=1;lot=0.10;formula=a=b"
        )
        records = parse_diagnostic_log(line, expected_kernel_version=_KERNEL_VERSION)
        assert records[0].fields["formula"] == "a=b"


class TestSignalEvalExtraction:
    def test_reserved_keys_extracted_and_type_coerced(self) -> None:
        text = _read_fixture("good.log")
        records = parse_diagnostic_log(text, expected_kernel_version=_KERNEL_VERSION)
        signal_evals = extract_signal_evals(records)
        assert len(signal_evals) == 3
        first = signal_evals[0]
        assert first.sequence == 1
        assert first.bar_time == "2024.01.02 09:45:00"
        assert first.shift == 1
        assert first.signal is SignalDecision.LONG
        assert first.own_count == 0
        assert first.max_positions == 1
        assert first.lot == pytest.approx(0.10)
        assert first.conditions == {
            "rsi": pytest.approx(27.4),
            "close": pytest.approx(71.20),
            "ema": pytest.approx(70.80),
        }

    def test_sequence_preserved_from_original_diagnostic_record(self) -> None:
        text = _read_fixture("good.log")
        records = parse_diagnostic_log(text, expected_kernel_version=_KERNEL_VERSION)
        signal_evals = extract_signal_evals(records)
        assert [record.sequence for record in signal_evals] == [1, 2, 3]

    def test_non_numeric_extra_key_raises(self) -> None:
        text = _read_fixture("bad_signal_eval_nonnumeric_extra.log")
        records = parse_diagnostic_log(text, expected_kernel_version=_KERNEL_VERSION)
        with pytest.raises(DiagnosticParseError):
            extract_signal_evals(records)

    def test_missing_reserved_key_raises(self) -> None:
        text = _read_fixture("bad_signal_eval_missing_reserved.log")
        records = parse_diagnostic_log(text, expected_kernel_version=_KERNEL_VERSION)
        with pytest.raises(DiagnosticParseError):
            extract_signal_evals(records)

    def test_non_signal_eval_events_pass_through_parse_but_excluded_by_extract(self) -> None:
        line = "RTB|1.0.0|POSITION_EVENT|foo=bar"
        records = parse_diagnostic_log(line, expected_kernel_version=_KERNEL_VERSION)
        assert len(records) == 1
        assert records[0].event == "POSITION_EVENT"
        signal_evals = extract_signal_evals(records)
        assert signal_evals == ()

    def test_unrecognized_signal_value_raises(self) -> None:
        line = (
            "RTB|1.0.0|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;signal=up;"
            "own_count=0;max_positions=1;lot=0.10"
        )
        records = parse_diagnostic_log(line, expected_kernel_version=_KERNEL_VERSION)
        with pytest.raises(DiagnosticParseError):
            extract_signal_evals(records)


class TestNonFiniteNumbersAreRejected:
    """Judgment-Day round 1, HIGH group: `float()` accepts `"nan"`,
    `"inf"` and an overflowing literal like `"1e400"` without raising,
    so none of them was treated as malformed here.

    That mattered most for NaN, which compares FALSE against every
    bound: a NaN `lot` therefore passed `rtb.flow.semantics`'s
    min/max risk-sizing checks without being recorded as a violation,
    letting a design whose sizing was demonstrably broken still reach a
    VERIFIED outcome."""

    def _line(self, *, lot: str = "0.10", extra: str = "") -> str:
        return (
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;"
            f"signal=long;own_count=0;max_positions=1;lot={lot}{extra}"
        )

    @pytest.mark.parametrize("raw", ["nan", "NaN", "inf", "-inf", "Infinity", "1e400"])
    def test_non_finite_lot_raises(self, raw: str) -> None:
        records = parse_diagnostic_log(self._line(lot=raw), expected_kernel_version=_KERNEL_VERSION)
        with pytest.raises(DiagnosticParseError):
            extract_signal_evals(records)

    @pytest.mark.parametrize("raw", ["nan", "inf", "1e400"])
    def test_non_finite_condition_reading_raises(self, raw: str) -> None:
        records = parse_diagnostic_log(
            self._line(extra=f";rsi={raw}"), expected_kernel_version=_KERNEL_VERSION
        )
        with pytest.raises(DiagnosticParseError):
            extract_signal_evals(records)

    def test_ordinary_finite_values_still_parse(self) -> None:
        records = parse_diagnostic_log(
            self._line(lot="0.10", extra=";rsi=27.5;atr=0.0"),
            expected_kernel_version=_KERNEL_VERSION,
        )
        signal_evals = extract_signal_evals(records)
        assert len(signal_evals) == 1
        assert signal_evals[0].lot == 0.10
        assert signal_evals[0].conditions == {"rsi": 27.5, "atr": 0.0}
