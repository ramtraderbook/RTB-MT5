"""Tests for `rtb.flow.diagnostics` (change `rtb-flow-generation-front`,
Slice 3, Unit 3a, task 2.11).

Covers design § "Diagnostic-log parser": RTB-marker line recognition
tolerant of an MT5-style prefix; non-RTB lines ignored; malformed-shape
RTB line raises; version mismatch raises; payload grammar (dup key,
missing `=`) raises; `SIGNAL_EVAL` reserved-key extraction + non-numeric
extra key raises; `sequence` numbering stable and 1-based.

Also covers the schema/minting hardening round's two diagnostic-log
findings:

- G5.3 (`TestRecordInjectionIsNeutralised` below): one `Signal_Log()`
  call could inject MORE THAN ONE parseable record by embedding a line
  break plus a forged `RTB|...` substring inside `payload`. The fix is
  primarily kernel-side (`Signal_Log()` now sanitises `event`/`payload`
  before formatting -- see `backend/mql5/kernel/SignalLogger.mqh`), so
  these tests mirror that sanitisation in pure Python (SignalLogger.mqh
  is MQL5 and not compiled/executed by this test suite) to prove the
  exact injection vector the finding describes collapses to at most one
  physical line, plus a defense-in-depth test of the parser's own
  rejection of a `|`/`\\r`/`\\n` that somehow still reaches it.
- G5.4 (`TestReservedSentinelKeyCannotLeakIntoConditions` below): a
  DUPLICATED `end=1` sentinel (`...;rsi=27.4;end=1;end=1`) used to parse
  successfully with the first copy silently kept as a phantom `end`
  condition reading.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rtb.flow.diagnostics import (
    _OPTIONAL_SIGNAL_EVAL_KEYS,
    _RESERVED_SENTINEL_KEY,
    DiagnosticRecord,
    SignalDecision,
    extract_signal_evals,
    parse_diagnostic_log,
)
from rtb.flow.errors import DiagnosticParseError

_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "diagnostics"
_ALL_FIXTURE_LOGS = tuple(sorted(_FIXTURES_DIR.glob("*.log")))
_KERNEL_VERSION = "1.0.0"

# H3 (Judgment Day fix round, blind judge A): pins the real
# `SignalLogger.mqh` source, mirroring the established
# `TestMirrorMatchesAuditedSource` pattern in
# `test_flow_kernel_arithmetic.py`.
_REPO_ROOT = Path(__file__).resolve().parents[2]
_SIGNAL_LOGGER_MQH = _REPO_ROOT / "backend" / "mql5" / "kernel" / "SignalLogger.mqh"


def _read_fixture(name: str) -> str:
    return (_FIXTURES_DIR / name).read_text(encoding="utf-8")


def _kernel_sanitize_field(raw: str) -> str:
    """Pure-Python mirror of `Signal_SanitizeField()`
    (`backend/mql5/kernel/SignalLogger.mqh`, audit finding G5.3).
    `SignalLogger.mqh` is MQL5 and is not compiled/executed by this test
    suite, so this reproduces its documented behaviour exactly (replace,
    never drop): `\\r`/`\\n` become a space, `|` becomes `/`."""
    sanitized = raw.replace("\r", " ")
    sanitized = sanitized.replace("\n", " ")
    sanitized = sanitized.replace("|", "/")
    return sanitized


def _kernel_signal_log_line(*, event: str, payload: str, version: str = _KERNEL_VERSION) -> str:
    """Pure-Python mirror of the FULL `Signal_Log()` emission (audit
    finding G5.3): sanitize `event`/`payload`, THEN append the fixed
    `end=1` sentinel, THEN format the `RTB|<version>|<event>|<payload>`
    line -- in that exact order, matching the MQL5 source."""
    safe_event = _kernel_sanitize_field(event)
    safe_payload = _kernel_sanitize_field(payload)
    sentinel_payload = "end=1" if len(safe_payload) == 0 else safe_payload + ";end=1"
    return f"RTB|{version}|{safe_event}|{sentinel_payload}"


def _kernel_bracket_success_payload(event: str) -> str:
    """Mirror the successful bracket payloads emitted by TradeManagement.mqh."""
    payloads = {
        "trade_bracket_provisional": (
            "ask=100.0000000000;raw_tp=115.0000000000;provisional_tp=115.0000000000;"
            "provisional_rounding=0.0000000000"
        ),
        "trade_bracket_fill": (
            "ticket=42;requested_volume=0.10000000;executed_volume=0.10000000;partial=false"
        ),
        "trade_bracket_final": (
            "ticket=42;fill=100.0000000000;raw_tp=115.0000000000;final_tp=115.0000000000;"
            "final_rounding=0.0000000000"
        ),
        "trade_bracket_finalized": "ticket=42;modified=true;retcode=10009",
    }
    return payloads[event]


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

    @pytest.mark.parametrize(
        ("event", "payload"),
        (
            ("trade_bracket_blocked", "reason=position_ambiguous;deal=7002"),
            ("trade_bracket_closed", "reason=final_tp_invalid;ticket=11"),
            ("trade_bracket_escalated", "reason=modify_unconfirmed;ticket=11"),
            ("trade_error", "operation=bracket_close;retcode=10021"),
        ),
    )
    def test_post_fill_bracket_events_use_named_payload_fields(
        self, event: str, payload: str
    ) -> None:
        line = f"RTB|{_KERNEL_VERSION}|{event}|{payload};end=1"
        records = parse_diagnostic_log(line, expected_kernel_version=_KERNEL_VERSION)
        assert records[0].event == event
        assert records[0].fields

    @pytest.mark.parametrize("payload", ("bracket_result_position_ambiguous", "reason=ok;bare"))
    def test_post_fill_bracket_bare_payload_segment_is_rejected(self, payload: str) -> None:
        line = f"RTB|{_KERNEL_VERSION}|trade_bracket_blocked|{payload};end=1"
        with pytest.raises(DiagnosticParseError):
            parse_diagnostic_log(line, expected_kernel_version=_KERNEL_VERSION)


class TestSuccessfulPostFillBracketPayloadParsing:
    @pytest.mark.parametrize(
        ("event", "expected_fields"),
        (
            (
                "trade_bracket_provisional",
                {
                    "ask": "100.0000000000",
                    "raw_tp": "115.0000000000",
                    "provisional_tp": "115.0000000000",
                    "provisional_rounding": "0.0000000000",
                },
            ),
            (
                "trade_bracket_fill",
                {
                    "ticket": "42",
                    "requested_volume": "0.10000000",
                    "executed_volume": "0.10000000",
                    "partial": "false",
                },
            ),
            (
                "trade_bracket_final",
                {
                    "ticket": "42",
                    "fill": "100.0000000000",
                    "raw_tp": "115.0000000000",
                    "final_tp": "115.0000000000",
                    "final_rounding": "0.0000000000",
                },
            ),
            (
                "trade_bracket_finalized",
                {"ticket": "42", "modified": "true", "retcode": "10009"},
            ),
        ),
    )
    def test_successful_bracket_event_fields_are_extracted_exactly(
        self, event: str, expected_fields: dict[str, str]
    ) -> None:
        line = f"RTB|{_KERNEL_VERSION}|{event}|{_kernel_bracket_success_payload(event)};end=1"
        records = parse_diagnostic_log(line, expected_kernel_version=_KERNEL_VERSION)
        assert records[0].fields == expected_fields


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


class TestFloatPathPlainAsciiDecimalDiscipline:
    """Cross-agent Judgment Day round 1, finding C1 (tasks.md 3.1):
    `_parse_finite_float()` (the `lot` reserved key AND every
    `conditions` extra key) used to call bare `float()` directly, which
    accepted every coercion the INTEGER path (`TestReservedKeyRange
    Validation` above) already refused for the identical underlying
    reason: digit-grouped literals (`"1_0"` -> `10.0`), non-ASCII
    decimal-digit scripts, and surrounding whitespace (silently
    stripped)."""

    def _line(self, *, lot: str = "0.10", rsi: str = "27.4") -> str:
        return (
            "RTB|1.0.0|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;signal=long;"
            f"own_count=0;max_positions=1;lot={lot};rsi={rsi};end=1"
        )

    def test_underscore_grouped_lot_raises(self) -> None:
        # `float("1_0")` == 10.0 -- silently changes the value by an
        # order of magnitude instead of raising.
        records = parse_diagnostic_log(
            self._line(lot="1_0"), expected_kernel_version=_KERNEL_VERSION
        )
        with pytest.raises(DiagnosticParseError):
            extract_signal_evals(records)

    def test_underscore_grouped_condition_value_raises(self) -> None:
        records = parse_diagnostic_log(
            self._line(rsi="2_7"), expected_kernel_version=_KERNEL_VERSION
        )
        with pytest.raises(DiagnosticParseError):
            extract_signal_evals(records)

    def test_non_ascii_decimal_digits_in_lot_raise(self) -> None:
        # Arabic-Indic digits (U+0660-U+0669) parse fine under bare
        # `float()` but are not plain ASCII decimal.
        records = parse_diagnostic_log(
            self._line(lot="١٢"), expected_kernel_version=_KERNEL_VERSION
        )
        with pytest.raises(DiagnosticParseError):
            extract_signal_evals(records)

    def test_non_ascii_decimal_digits_in_condition_value_raise(self) -> None:
        records = parse_diagnostic_log(
            self._line(rsi="١٢"), expected_kernel_version=_KERNEL_VERSION
        )
        with pytest.raises(DiagnosticParseError):
            extract_signal_evals(records)

    def test_surrounding_whitespace_in_lot_raises(self) -> None:
        # `float(" 1.0 ")` == 1.0 -- bare `float()` silently strips
        # leading/trailing whitespace instead of raising.
        records = parse_diagnostic_log(
            self._line(lot=" 1.0 "), expected_kernel_version=_KERNEL_VERSION
        )
        with pytest.raises(DiagnosticParseError):
            extract_signal_evals(records)

    def test_surrounding_whitespace_in_condition_value_raises(self) -> None:
        records = parse_diagnostic_log(
            self._line(rsi=" 27.4 "), expected_kernel_version=_KERNEL_VERSION
        )
        with pytest.raises(DiagnosticParseError):
            extract_signal_evals(records)

    def test_ordinary_float_forms_still_parse(self) -> None:
        # `1.0`, `-0.5`, `1e-3`, `0` -- design.md § A2's sibling table
        # (tasks.md 3.1) for the float shape gate.
        for raw in ("1.0", "-0.5", "1e-3", "0"):
            records = parse_diagnostic_log(
                self._line(lot="0.10", rsi=raw), expected_kernel_version=_KERNEL_VERSION
            )
            signal_evals = extract_signal_evals(records)
            assert signal_evals[0].conditions["rsi"] == pytest.approx(float(raw))


class TestRecordInjectionIsNeutralised:
    """Audit finding G5.3 (schema/minting hardening round): a single
    `Signal_Log(ctx, event, payload)` call could inject MORE THAN ONE
    parseable record -- `payload` was caller-supplied free text, so
    embedding a line break plus a second, fully fabricated
    `RTB|<version>|<event>|<payload>` substring made this parser's own
    line splitter see TWO complete records where only one call happened.
    The sentinel did not help, because the forged text supplied its own.

    The fix is primarily kernel-side (`Signal_Log()` now sanitises
    `event`/`payload` before formatting -- see
    `backend/mql5/kernel/SignalLogger.mqh`). `SignalLogger.mqh` is MQL5
    and is not compiled/executed by this suite, so these tests use
    `_kernel_signal_log_line()` (a faithful pure-Python mirror of that
    exact sanitize-then-sentinel-then-format sequence) to prove the
    injection vector the finding describes collapses to at most one
    physical line once the fixed kernel emits it, plus a defense-in-depth
    test of the PARSER's own rejection of a `|`/`\\r`/`\\n` that somehow
    still reaches it (`_FORGERY_CHARACTERS_PATTERN`)."""

    def test_full_injection_vector_collapses_to_one_line_and_is_rejected(self) -> None:
        # The exact vector the audit finding describes: a payload
        # embedding `\n` plus a forged `RTB|...` substring, positioned
        # (as the attack naturally is) right after the payload's own
        # `end=1` text.
        line = _kernel_signal_log_line(
            event="SIGNAL_EVAL",
            payload="a=1;end=1\nRTB|" + _KERNEL_VERSION + "|SIGNAL_EVAL|<fully fabricated record>",
        )
        # ONE physical line reaches Python -- the sanitised kernel never
        # emits a raw `\r`/`\n` inside payload, so the injected line
        # break the attack depends on to smuggle a second record past
        # the line splitter never survives to the log at all.
        assert "\n" not in line
        assert "\r" not in line
        # The forged substring merges into a single payload segment
        # whose key is the reserved sentinel `end` (it now reads
        # `end=1 RTB/.../SIGNAL_EVAL/<...>`), which the G5.4 reserved-key
        # check below rejects outright -- fail-closed, never partially
        # trusted, and certainly never split into a second record.
        with pytest.raises(DiagnosticParseError):
            parse_diagnostic_log(line, expected_kernel_version=_KERNEL_VERSION)

    def test_injection_vector_not_touching_the_sentinel_yields_exactly_one_record(self) -> None:
        # A variant of the same vector that does NOT happen to land its
        # forged text against the `end` key -- isolates the G5.3 "one
        # call, one record" guarantee from the separate G5.4 reserved-key
        # check: the forged `RTB|...` substring becomes fully inert text
        # inside a single legitimate field, never a second record.
        line = _kernel_signal_log_line(
            event="NOTE",
            payload="reading=1\nRTB|" + _KERNEL_VERSION + "|SIGNAL_EVAL|forged=999",
        )
        records = parse_diagnostic_log(line, expected_kernel_version=_KERNEL_VERSION)
        assert len(records) == 1
        assert records[0].event == "NOTE"
        # The forged marker survives only as harmless, visible text
        # embedded in the ONE legitimate field's value -- never a
        # separate event/record of its own.
        expected_reading = "1 RTB/" + _KERNEL_VERSION + "/SIGNAL_EVAL/forged=999"
        assert records[0].fields["reading"] == expected_reading

    def test_control_legitimate_multi_line_log_still_parses_into_multiple_records(self) -> None:
        # Control: two SEPARATE, genuine `Signal_Log()` calls (i.e. two
        # real newline-separated printed lines) still parse into two
        # records -- proves the fix does not merely collapse everything
        # to one record, only the FORGED single-call injection vector.
        text = (
            _kernel_signal_log_line(event="SIGNAL_EVAL", payload="a=1")
            + "\n"
            + _kernel_signal_log_line(event="SIGNAL_EVAL", payload="a=2")
        )
        records = parse_diagnostic_log(text, expected_kernel_version=_KERNEL_VERSION)
        assert len(records) == 2
        assert [record.sequence for record in records] == [1, 2]
        assert records[0].fields["a"] == "1"
        assert records[1].fields["a"] == "2"

    def test_parser_defense_in_depth_rejects_pipe_in_payload(self) -> None:
        # H4 (Judgment Day fix round, blind judge A): the ORIGINAL form
        # of this test used `RTB|<v>|SIGNAL_EVAL|a=1|end=1`, whose
        # payload -- `a=1|end=1`, the third capture group's greedy
        # `(.*)` reaching to end of line -- splits on `;` to a SINGLE
        # segment `a=1|end=1`, whose LAST (and only) segment is not the
        # literal sentinel `end=1`. That means the PRE-EXISTING trailing-
        # sentinel check inside `_parse_payload()` (G2.2, not this
        # finding's own forgery-character check) already has independent
        # grounds to reject it -- confirmed by execution: with
        # `_FORGERY_CHARACTERS_PATTERN` patched to never match (simulating
        # this fix's absence), that original line STILL raised
        # `DiagnosticParseError`, via the "missing the required trailing
        # 'end=1' sentinel" message, not the forgery message. The test
        # therefore passed with or without the fix it claimed to pin --
        # it did not discriminate.
        #
        # This rebuilt payload, `a=1|b=2;end=1`, satisfies the trailing-
        # sentinel check (the LAST `;`-delimited segment genuinely IS
        # `end=1`) while still carrying a `|` EARLIER, inside the first
        # segment -- so the sentinel check alone has nothing to reject.
        # Confirmed by the same technique: with `_FORGERY_CHARACTERS_
        # PATTERN` patched to never match, this line parses SUCCESSFULLY
        # (`fields == {"a": "1|b=2"}`) instead of raising at all -- proof
        # the forgery check, and only the forgery check, is what makes it
        # fail once restored below.
        line = f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|a=1|b=2;end=1"
        with pytest.raises(DiagnosticParseError, match="carriage return, or newline"):
            parse_diagnostic_log(line, expected_kernel_version=_KERNEL_VERSION)

    def test_control_pipe_free_payload_with_the_same_shape_still_parses(self) -> None:
        # Control for the rebuilt test above: the identical shape minus
        # the `|` parses cleanly -- isolates the forgery check from the
        # ordinary "value containing text" case it must never
        # false-positive on.
        line = f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|a=1 b=2;end=1"
        records = parse_diagnostic_log(line, expected_kernel_version=_KERNEL_VERSION)
        assert records[0].fields["a"] == "1 b=2"

    def test_ordinary_sanitised_line_is_unaffected(self) -> None:
        # Control: a clean payload (no forged characters at all) is
        # completely unaffected by sanitisation -- byte-identical
        # round-trip through `_kernel_signal_log_line()`.
        line = _kernel_signal_log_line(event="SIGNAL_EVAL", payload="rsi=27.4")
        records = parse_diagnostic_log(line, expected_kernel_version=_KERNEL_VERSION)
        assert len(records) == 1
        assert records[0].fields["rsi"] == "27.4"


class TestReservedSentinelKeyCannotLeakIntoConditions:
    """Audit finding G5.4 (schema/minting hardening round): a payload
    ending `...;rsi=27.4;end=1;end=1` used to parse successfully -- the
    LAST `end=1` satisfied the trailing-sentinel check, and the FIRST
    `end=1` was consumed as an ordinary payload segment, so `extract_
    signal_evals()` returned `conditions={'rsi': 27.4, 'end': 1.0}`: a
    phantom `end` indicator reading, injected merely by duplicating the
    sentinel, that then flowed into `rtb.flow.semantics`'s condition
    matching as if it were a real observed value. `end` is now a
    reserved key outright -- `_parse_payload()` rejects ANY occurrence
    of it outside the mandatory final sentinel segment."""

    def _line(self, *, extra: str) -> str:
        return (
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;"
            f"signal=long;own_count=0;max_positions=1;lot=0.10{extra};end=1"
        )

    def test_duplicated_sentinel_is_rejected_not_silently_kept_as_a_condition(self) -> None:
        line = self._line(extra=";rsi=27.4;end=1")
        with pytest.raises(DiagnosticParseError):
            parse_diagnostic_log(line, expected_kernel_version=_KERNEL_VERSION)

    def test_well_formed_line_still_parses(self) -> None:
        line = self._line(extra=";rsi=27.4")
        records = parse_diagnostic_log(line, expected_kernel_version=_KERNEL_VERSION)
        signal_evals = extract_signal_evals(records)
        assert signal_evals[0].conditions == {"rsi": pytest.approx(27.4)}
        assert "end" not in records[0].fields

    def test_line_missing_sentinel_entirely_is_still_rejected(self) -> None:
        line = (
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10"
        )
        with pytest.raises(DiagnosticParseError):
            parse_diagnostic_log(line, expected_kernel_version=_KERNEL_VERSION)

    def test_sentinel_in_non_final_position_is_still_rejected(self) -> None:
        # Pre-existing behavior, kept green: this already raised via the
        # segments[-1] != "end=1" shape check; it now ALSO independently
        # raises via the reserved-key check below, so it stays rejected
        # either way.
        line = self._line(extra=";end=1;rsi=27.4")
        with pytest.raises(DiagnosticParseError):
            parse_diagnostic_log(line, expected_kernel_version=_KERNEL_VERSION)

    def test_zero_lot_stays_legal_alongside_the_reserved_key_check(self) -> None:
        line = (
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.0;end=1"
        )
        records = parse_diagnostic_log(line, expected_kernel_version=_KERNEL_VERSION)
        signal_evals = extract_signal_evals(records)
        assert signal_evals[0].lot == 0.0


class TestOptionalExitKey:
    """Change `rtb-flow-exit-verification`, spec § "Optional Reserved
    `exit` Key Parses to a Backward-Compatible Tri-State". `exit` is
    OPTIONAL (`_OPTIONAL_SIGNAL_EVAL_KEYS`, distinct from the mandatory
    `_RESERVED_SIGNAL_EVAL_KEYS`): its absence is never an error, and it
    must never leak into `conditions` -- an early draft of this parser
    slot risked exactly that (design § "Parser slot")."""

    def _line(self, *, extra: str = "") -> str:
        return (
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;"
            f"signal=long;own_count=0;max_positions=1;lot=0.10{extra};end=1"
        )

    def test_exit_1_parses_true(self) -> None:
        records = parse_diagnostic_log(
            self._line(extra=";exit=1"), expected_kernel_version=_KERNEL_VERSION
        )
        signal_evals = extract_signal_evals(records)
        assert signal_evals[0].exit_reported is True

    def test_exit_0_parses_false(self) -> None:
        records = parse_diagnostic_log(
            self._line(extra=";exit=0"), expected_kernel_version=_KERNEL_VERSION
        )
        signal_evals = extract_signal_evals(records)
        assert signal_evals[0].exit_reported is False

    def test_absent_exit_key_parses_as_none(self) -> None:
        records = parse_diagnostic_log(self._line(), expected_kernel_version=_KERNEL_VERSION)
        signal_evals = extract_signal_evals(records)
        assert signal_evals[0].exit_reported is None

    def test_malformed_exit_value_raises(self) -> None:
        records = parse_diagnostic_log(
            self._line(extra=";exit=maybe"), expected_kernel_version=_KERNEL_VERSION
        )
        with pytest.raises(DiagnosticParseError):
            extract_signal_evals(records)

    def test_exit_key_never_leaks_into_conditions(self) -> None:
        records = parse_diagnostic_log(
            self._line(extra=";exit=1;rsi=27.4"), expected_kernel_version=_KERNEL_VERSION
        )
        signal_evals = extract_signal_evals(records)
        assert "exit" not in signal_evals[0].conditions
        assert signal_evals[0].conditions == {"rsi": pytest.approx(27.4)}
        assert signal_evals[0].exit_reported is True

    def test_uppercase_exit_key_is_not_recognized_and_leaks_into_conditions(self) -> None:
        """DISCLOSED (bounded fix round, item 11): the reservation is an
        EXACT-MATCH lowercase comparison. `EXIT=1` is not recognized as
        the reserved exit-signal key at all -- it falls through into the
        ordinary `conditions` loop and parses as an indicator reading
        literally named `"EXIT"`, and `exit_reported` stays `None`.
        Not reachable via the audited kernel (`Signal_Log()` only ever
        emits lowercase `exit`), but nothing in this parser case-folds a
        payload key before comparing it."""
        records = parse_diagnostic_log(
            self._line(extra=";EXIT=1"), expected_kernel_version=_KERNEL_VERSION
        )
        signal_evals = extract_signal_evals(records)
        assert signal_evals[0].exit_reported is None
        assert signal_evals[0].conditions == {"EXIT": pytest.approx(1.0)}

    def test_every_stored_diagnostic_fixture_still_parses_unchanged(self) -> None:
        """Backward-compat proof (tasks.md 1.4): none of the stored
        fixtures under `fixtures/diagnostics/` contains an `exit` key, so
        every record that parses at all (the intentionally malformed
        `bad_*.log` fixtures still raise exactly as before, for reasons
        unrelated to `exit`) must report `exit_reported is None`."""
        assert len(_ALL_FIXTURE_LOGS) > 0
        exercised_at_least_one_signal_eval = False
        for fixture_path in _ALL_FIXTURE_LOGS:
            text = fixture_path.read_text(encoding="utf-8")
            try:
                records = parse_diagnostic_log(text, expected_kernel_version=_KERNEL_VERSION)
                signal_evals = extract_signal_evals(records)
            except DiagnosticParseError:
                # The `bad_*.log` fixtures are deliberately malformed for
                # reasons this change does not touch -- already covered
                # by the dedicated tests above.
                continue
            for signal_eval in signal_evals:
                assert signal_eval.exit_reported is None
                exercised_at_least_one_signal_eval = True
        assert exercised_at_least_one_signal_eval


class TestReservedSentinelKeyStaysInSyncWithModelsShapeGate:
    """Judgment Day fix round finding H1: `rtb.flow.models.
    AcceptanceExample.conditions` now duplicates this module's own
    `_RESERVED_SENTINEL_KEY` as a local literal
    (`_RESERVED_DIAGNOSTIC_SENTINEL_KEY`) rather than importing it --
    `models.py` is the shape layer and must never import from a
    downstream consumer of its own shapes (see that module's own
    comment for the full rationale). Duplicating a magic string across
    modules without anything to catch drift is exactly the silent-
    duplication trap this finding warns against, so this test pins both
    copies equal to each other AND to the literal `"end"` -- a future
    edit to either constant alone fails this test loudly instead of the
    two modules quietly disagreeing about which key is reserved."""

    def test_models_and_diagnostics_reserved_key_constants_agree(self) -> None:
        from rtb.flow import models as flow_models

        assert flow_models._RESERVED_DIAGNOSTIC_SENTINEL_KEY == "end"
        assert flow_models._RESERVED_DIAGNOSTIC_SENTINEL_KEY == _RESERVED_SENTINEL_KEY


class TestReservedExitConditionKeyStaysInSyncWithDiagnosticsOptionalKey:
    """Bounded fix round, item 5: the sibling of
    `TestReservedSentinelKeyStaysInSyncWithModelsShapeGate` above for the
    `exit` reservation (change `rtb-flow-exit-verification`) -- this drift
    risk was flagged for `end`/`_RESERVED_DIAGNOSTIC_SENTINEL_KEY` but had
    no sibling test for `exit`/`_RESERVED_EXIT_CONDITION_KEY`, an
    identically duplicated magic string. Pins `rtb.flow.models.
    _RESERVED_EXIT_CONDITION_KEY` equal to the literal `"exit"` AND to
    this module's own `_OPTIONAL_SIGNAL_EVAL_KEYS`'s one entry -- a future
    edit to either constant alone fails this test loudly instead of the
    two modules quietly disagreeing about which key is reserved."""

    def test_models_and_diagnostics_exit_key_constants_agree(self) -> None:
        from rtb.flow import models as flow_models

        assert flow_models._RESERVED_EXIT_CONDITION_KEY == "exit"
        assert _OPTIONAL_SIGNAL_EVAL_KEYS == (flow_models._RESERVED_EXIT_CONDITION_KEY,)


class TestSignalSanitizeFieldMirrorMatchesAuditedSource:
    """H3 (Judgment Day fix round, blind judge A, schema/minting
    hardening round): pins source, not behavior.

    Every test above that exercises `_kernel_sanitize_field()` /
    `_kernel_signal_log_line()` (this file's pure-Python mirror of
    `Signal_SanitizeField()` and `Signal_Log()`) proves something about
    that MIRROR, never the real audited kernel -- `backend/mql5/kernel/
    SignalLogger.mqh` is MQL5 and is never compiled or executed anywhere
    in this repository (there is no MetaEditor/MT5 terminal in this CI
    environment), exactly as `test_flow_kernel_arithmetic.py`'s own
    `TestMirrorMatchesAuditedSource` documents for `RiskSizing.mqh`.
    Reverting `Signal_SanitizeField()` (or its call sites inside
    `Signal_Log()`) in the real `.mqh` would leave every test above
    green, since none of them ever reads the real file --
    `test_flow_kernel_layout.py` only pins the kernel-version macro in a
    DIFFERENT file and says nothing about this one. This class closes
    that gap the same cheap way `TestMirrorMatchesAuditedSource` does:
    it pins the exact source substrings the mirror above models, so an
    un-mirrored edit to the real kernel fails this suite loudly instead
    of the mirror silently drifting out of sync with what actually
    ships."""

    def test_mqh_file_exists(self) -> None:
        assert _SIGNAL_LOGGER_MQH.is_file()

    def test_pinned_sanitizer_and_call_sites_present(self) -> None:
        text = _SIGNAL_LOGGER_MQH.read_text(encoding="utf-8")
        expected_substrings = (
            # Signal_SanitizeField() itself -- the replace-not-drop
            # sanitisation `_kernel_sanitize_field()` mirrors above.
            "string Signal_SanitizeField(const string raw)",
            'StringReplace(sanitized, "\\r", " ");',
            'StringReplace(sanitized, "\\n", " ");',
            'StringReplace(sanitized, "|", "/");',
            # Signal_Log()'s call sites -- sanitize BOTH event and
            # payload, in that order, before ever formatting the line;
            # `_kernel_signal_log_line()` mirrors this exact sequence.
            "const string safe_event   = Signal_SanitizeField(event);",
            "const string safe_payload = Signal_SanitizeField(payload);",
            # The fixed `end=1` sentinel appended AFTER sanitisation
            # (G2.2), from a kernel-owned literal never itself passed
            # through Signal_SanitizeField.
            'const string sentinel_payload = (StringLen(safe_payload) == 0)',
            '"end=1"',
            'safe_payload + ";end=1";',
            # The one and only formatting call -- proves the sanitised
            # values, not the raw caller-supplied ones, are what
            # actually reaches PrintFormat().
            'PrintFormat("RTB|%s|%s|%s", RTB_KERNEL_VERSION, safe_event, sentinel_payload);',
        )
        missing = [s for s in expected_substrings if s not in text]
        assert not missing, (
            "SignalLogger.mqh's Signal_SanitizeField()/Signal_Log() no longer matches what "
            "test_flow_diagnostics.py's _kernel_sanitize_field()/_kernel_signal_log_line() "
            f"model -- missing substring(s): {missing!r}. Update the mirror to match the "
            "new kernel source, then update this pinned list."
        )
