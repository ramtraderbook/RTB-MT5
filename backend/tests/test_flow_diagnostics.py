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
            "own_count=0;max_positions=1;lot=0.10;formula=a=b;end=1"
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
        line = "RTB|1.0.0|POSITION_EVENT|foo=bar;end=1"
        records = parse_diagnostic_log(line, expected_kernel_version=_KERNEL_VERSION)
        assert len(records) == 1
        assert records[0].event == "POSITION_EVENT"
        signal_evals = extract_signal_evals(records)
        assert signal_evals == ()

    def test_unrecognized_signal_value_raises(self) -> None:
        line = (
            "RTB|1.0.0|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;signal=up;"
            "own_count=0;max_positions=1;lot=0.10;end=1"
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
            f"signal=long;own_count=0;max_positions=1;lot={lot}{extra};end=1"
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


class TestTruncationSentinel:
    """Judgment-Day round 2, audit finding G2.2, vector A: `_RTB_LINE_
    PATTERN`'s trailing `(.*)` payload capture is greedy-to-end-of-line,
    so a well-formed line with its tail cut off used to still match the
    4-field shape and was silently accepted as complete. `Signal_Log()`
    now appends a fixed `end=1` sentinel as the LAST payload segment,
    and `parse_diagnostic_log()` requires it -- these tests prove the
    sentinel is enforced, its absence/corruption is detected regardless
    of exactly how much of the tail was cut, and a genuinely complete
    line (carrying the sentinel) keeps parsing."""

    _COMPLETE_LINE = (
        "RTB|1.0.0|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;signal=long;"
        "own_count=0;max_positions=1;lot=0.10;rsi=27.4;end=1"
    )

    def test_well_formed_line_with_sentinel_parses(self) -> None:
        records = parse_diagnostic_log(self._COMPLETE_LINE, expected_kernel_version=_KERNEL_VERSION)
        signal_evals = extract_signal_evals(records)
        assert len(signal_evals) == 1
        assert signal_evals[0].conditions == {"rsi": pytest.approx(27.4)}
        # the sentinel is a transport artifact, never a domain field
        assert "end" not in records[0].fields

    def test_line_truncated_by_three_characters_raises(self) -> None:
        # Vector A, exactly as the fix contract states it: the last
        # three characters of an otherwise well-formed line are gone.
        # This lands squarely inside the `end=1` sentinel segment
        # (`;end=1` -> `;end=`), so the sentinel check refuses it --
        # before this fix the 4-field shape still matched and the line
        # parsed with its last field's value silently shortened.
        truncated = self._COMPLETE_LINE[:-3]
        with pytest.raises(DiagnosticParseError):
            parse_diagnostic_log(truncated, expected_kernel_version=_KERNEL_VERSION)

    @pytest.mark.parametrize("cut", [1, 2, 3, 4, 5, 6, 7, 10])
    def test_line_truncated_by_any_amount_touching_the_sentinel_raises(self, cut: int) -> None:
        # Any truncation from the tail removes some or all of the
        # trailing `end=1` (or the `;` that introduces it), so the
        # sentinel can never survive intact -- proving the detection is
        # not sensitive to the exact number of bytes a truncation drops.
        truncated = self._COMPLETE_LINE[:-cut]
        with pytest.raises(DiagnosticParseError):
            parse_diagnostic_log(truncated, expected_kernel_version=_KERNEL_VERSION)

    def test_line_missing_sentinel_entirely_raises(self) -> None:
        line = (
            "RTB|1.0.0|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;signal=long;"
            "own_count=0;max_positions=1;lot=0.10"
        )
        with pytest.raises(DiagnosticParseError):
            parse_diagnostic_log(line, expected_kernel_version=_KERNEL_VERSION)

    def test_sentinel_present_but_not_last_segment_raises(self) -> None:
        # Judgment-Day round 2, audit finding F12: the earlier version of
        # this test built a line with NO trailing sentinel at all (its
        # last segment was `lot=0.10`), so it raised for the same
        # trivial reason as `test_line_missing_sentinel_entirely_raises`
        # above -- it would still have passed against a weaker
        # implementation that merely searched the payload for an `end=1`
        # segment anywhere, never checking POSITION. This line instead
        # carries a genuine `end=1` sentinel followed by one more
        # real segment (`rsi=27.4`), so the last segment is `rsi=27.4`,
        # not `end=1` -- the only way this can raise is if the parser
        # actually enforces "the sentinel must be the LAST segment",
        # exactly the positional requirement the test name claims to
        # pin.
        line = (
            "RTB|1.0.0|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;signal=long;"
            "own_count=0;max_positions=1;lot=0.10;end=1;rsi=27.4"
        )
        with pytest.raises(DiagnosticParseError):
            parse_diagnostic_log(line, expected_kernel_version=_KERNEL_VERSION)


class TestUnicodeLineBoundarySplitting:
    """Judgment-Day round 2, audit finding G2.2, vector B:
    `str.splitlines()` also splits on `\\v`, `\\f`, `\\x1c`-`\\x1e`,
    `\\x85`, U+2028 and U+2029 -- a stray one of those code points
    embedded inside a payload value used to silently split ONE emitted
    record into two Python "lines": the first still shape-matched as a
    truncated-but-plausible record (a value cut short exactly as a raw
    byte truncation would do), and the second -- carrying no `RTB|`
    marker -- was discarded as ordinary Journal noise, with no signal
    the record's tail was ever lost. `parse_diagnostic_log()` now splits
    on `\\r\\n`/`\\r`/`\\n` only, so the whole logical line survives
    intact and the corrupted value fails value-level validation instead
    of vanishing silently."""

    def test_embedded_line_separator_is_not_treated_as_a_line_break(self) -> None:
        # The stray U+2028 sits inside what would otherwise be
        # `rsi=27.4` -- splitting there would previously fabricate a
        # bogus "rsi=2" record and silently drop everything after the
        # separator as unmarked noise.
        line = (
            "RTB|1.0.0|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;signal=long;"
            "own_count=0;max_positions=1;lot=0.10;rsi=2 7.4;end=1"
        )
        records = parse_diagnostic_log(line, expected_kernel_version=_KERNEL_VERSION)
        # ONE record, not split into a truncated first half plus a
        # discarded, unmarked second half.
        assert len(records) == 1
        with pytest.raises(DiagnosticParseError):
            # the merged value is not a valid float -- fails closed
            # rather than silently becoming "rsi=2.0"
            extract_signal_evals(records)

    def test_embedded_paragraph_separator_is_not_treated_as_a_line_break(self) -> None:
        line = (
            "RTB|1.0.0|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;signal=long;"
            "own_count=0;max_positions=1;lot=0.10;rsi=2 7.4;end=1"
        )
        records = parse_diagnostic_log(line, expected_kernel_version=_KERNEL_VERSION)
        assert len(records) == 1
        with pytest.raises(DiagnosticParseError):
            extract_signal_evals(records)

    @pytest.mark.parametrize("separator", ["\v", "\f", "\x1c", "\x1d", "\x1e", "\x85"])
    def test_other_unicode_line_boundary_characters_do_not_split_a_record(
        self, separator: str
    ) -> None:
        line = (
            "RTB|1.0.0|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;signal=long;"
            f"own_count=0;max_positions=1;lot=0.10;rsi=2{separator}7.4;end=1"
        )
        records = parse_diagnostic_log(line, expected_kernel_version=_KERNEL_VERSION)
        assert len(records) == 1

    def test_real_crlf_and_lone_lf_still_split_records(self) -> None:
        # Control: genuine line endings still separate records exactly
        # as before -- only the extra Unicode boundaries were removed.
        text = (
            "RTB|1.0.0|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;signal=long;"
            "own_count=0;max_positions=1;lot=0.10;end=1\r\n"
            "RTB|1.0.0|SIGNAL_EVAL|bar_time=2024.01.02 10:00:00;shift=1;signal=none;"
            "own_count=0;max_positions=1;lot=0.00;end=1\n"
        )
        records = parse_diagnostic_log(text, expected_kernel_version=_KERNEL_VERSION)
        assert len(records) == 2
        assert [record.sequence for record in records] == [1, 2]


class TestReservedKeyRangeValidation:
    """Audit finding G2.6: `design-slice3.md` pins `own_count >= 0`,
    `max_positions >= 1`, `lot >= 0` (`lot == 0.0` stays legal -- the
    kernel's own documented do-not-trade sentinel), but only type
    coercion ran previously, not range validation. Also covers `int()`'s
    overly permissive forms: digit-grouped literals (`"1_0"` -> `10`)
    and non-ASCII decimal-digit scripts, both silently accepted by bare
    `int()`."""

    def _line(self, *, own_count: str = "0", max_positions: str = "1", lot: str = "0.10") -> str:
        return (
            "RTB|1.0.0|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;signal=long;"
            f"own_count={own_count};max_positions={max_positions};lot={lot};end=1"
        )

    def test_negative_own_count_raises(self) -> None:
        records = parse_diagnostic_log(
            self._line(own_count="-5"), expected_kernel_version=_KERNEL_VERSION
        )
        with pytest.raises(DiagnosticParseError):
            extract_signal_evals(records)

    def test_zero_max_positions_raises(self) -> None:
        records = parse_diagnostic_log(
            self._line(max_positions="0"), expected_kernel_version=_KERNEL_VERSION
        )
        with pytest.raises(DiagnosticParseError):
            extract_signal_evals(records)

    def test_negative_lot_raises(self) -> None:
        records = parse_diagnostic_log(
            self._line(lot="-1.0"), expected_kernel_version=_KERNEL_VERSION
        )
        with pytest.raises(DiagnosticParseError):
            extract_signal_evals(records)

    def test_zero_lot_stays_legal(self) -> None:
        # `lot == 0.0` is RiskSizing.mqh's own documented do-not-trade
        # sentinel -- never itself a violation.
        records = parse_diagnostic_log(
            self._line(lot="0.0"), expected_kernel_version=_KERNEL_VERSION
        )
        signal_evals = extract_signal_evals(records)
        assert signal_evals[0].lot == 0.0

    def test_underscore_grouped_own_count_raises(self) -> None:
        # `int("1_0")` == 10 -- silently changes the value by an order
        # of magnitude instead of raising. Refused here as malformed.
        records = parse_diagnostic_log(
            self._line(own_count="1_0"), expected_kernel_version=_KERNEL_VERSION
        )
        with pytest.raises(DiagnosticParseError):
            extract_signal_evals(records)

    def test_non_ascii_decimal_digits_raise(self) -> None:
        # Arabic-Indic digits (U+0660-U+0669) parse fine under bare
        # `int()` but are not plain ASCII decimal.
        records = parse_diagnostic_log(
            self._line(max_positions="١"), expected_kernel_version=_KERNEL_VERSION
        )
        with pytest.raises(DiagnosticParseError):
            extract_signal_evals(records)

    def test_valid_reserved_values_still_parse(self) -> None:
        records = parse_diagnostic_log(
            self._line(own_count="0", max_positions="1", lot="0.10"),
            expected_kernel_version=_KERNEL_VERSION,
        )
        signal_evals = extract_signal_evals(records)
        assert signal_evals[0].own_count == 0
        assert signal_evals[0].max_positions == 1
        assert signal_evals[0].lot == pytest.approx(0.10)
