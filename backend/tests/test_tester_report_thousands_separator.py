"""Tests for `rtb.tester.report._parse_float`'s thousands-separator
handling.

## History

Originally written for phase-4b's `sdd/phase-4b-resilience-hardening`
WU-3 (backlog #2877, gap 3(b)) fix, which accepted a US-style
comma-grouped value (`"1,234.56"`) as a thousands-grouping convention
(while a no-decimal-point grouped value like `"10,000"` stayed
fail-closed as genuinely ambiguous with EU-style decimal-comma
formatting). At that time, no real MT5-terminal report had been
captured, so the comma convention was an assumption, not a
confirmation.

## Superseded by change `phase-4c-real-terminal-compat`

A genuinely captured real-terminal report
(`backend/tests/fixtures/tester_reports/real_backtest_report.htm`,
build 5833) confirms the real MT5 thousands-grouping separator is a
SPACE (e.g. `"10 000.00"`, `"9 994.94"`) — never a comma. Spec
`backtest-report-parsing`'s MODIFIED requirement "Ambiguous
grouped-separator numbers fail closed" now explicitly REJECTS
comma-grouped values of ANY form (with or without a decimal point) as
an unconfirmed, unsupported convention, rather than treating
with-decimal comma values as accepted US-style grouping. This
deliberately TIGHTENS the prior WU-3 behavior — flagged in this
change's spec as a deliberate behavior change, not merely an
extension. Every comma-grouped assertion below is updated to expect
`ReportParseError` accordingly; space/no-break-space grouping
continues to work exactly as before.
"""

from __future__ import annotations

import pytest

from rtb.tester import report as tester_report
from rtb.tester.errors import ReportParseError


class TestParseFloatRejectsCommaThousandsSeparators:
    """Comma is not the confirmed real-terminal grouping separator —
    every comma-grouped shape fails closed, with or without a decimal
    point (spec `backtest-report-parsing`, requirement "Ambiguous
    grouped-separator numbers fail closed")."""

    def test_comma_thousands_separator_with_decimal_is_rejected(self) -> None:
        with pytest.raises(ReportParseError):
            tester_report._parse_float("1,234.56", field="Total Net Profit", path="report.xml")

    def test_comma_thousands_separator_multiple_groups_is_rejected(self) -> None:
        with pytest.raises(ReportParseError):
            tester_report._parse_float(
                "1,234,567.89", field="Total Net Profit", path="report.xml"
            )

    def test_negative_comma_thousands_separator_is_rejected(self) -> None:
        with pytest.raises(ReportParseError):
            tester_report._parse_float("-1,786.44", field="Gross Loss", path="report.xml")

    def test_comma_thousands_separator_no_decimal_is_rejected(self) -> None:
        with pytest.raises(ReportParseError):
            tester_report._parse_float("10,000", field="Total Net Profit", path="report.xml")

    def test_comma_thousands_separator_no_decimal_short_value_is_rejected(self) -> None:
        with pytest.raises(ReportParseError):
            tester_report._parse_float("1,234", field="Total Net Profit", path="report.xml")


class TestParseFloatAcceptsConfirmedRealSeparators:
    """Space (and close Unicode relatives) is the CONFIRMED real
    MT5-terminal thousands-grouping separator."""

    def test_space_grouping_still_works(self) -> None:
        assert tester_report._parse_float(
            "10 000.00", field="Total Net Profit", path="report.xml"
        ) == pytest.approx(10000.0)

    def test_nbsp_grouping_still_works(self) -> None:
        assert tester_report._parse_float(
            "10\xa0000.00", field="Total Net Profit", path="report.xml"
        ) == pytest.approx(10000.0)

    def test_narrow_nbsp_grouping_works(self) -> None:
        assert tester_report._parse_float(
            "10 000.00", field="Total Net Profit", path="report.xml"
        ) == pytest.approx(10000.0)

    def test_thin_space_grouping_works(self) -> None:
        assert tester_report._parse_float(
            "10 000.00", field="Total Net Profit", path="report.xml"
        ) == pytest.approx(10000.0)

    def test_plain_value_still_parses(self) -> None:
        assert tester_report._parse_float(
            "1234.56", field="Total Net Profit", path="report.xml"
        ) == pytest.approx(1234.56)


class TestParseFloatEuDecimalCommaStaysFailClosed:
    def test_eu_decimal_comma_stays_fail_closed(self) -> None:
        """Deliberately deferred — must NOT be silently (mis)parsed as
        a thousands-grouped value; still raises `ReportParseError`."""
        with pytest.raises(ReportParseError):
            tester_report._parse_float("1234,56", field="Total Net Profit", path="report.xml")


class TestParseFloatRejectsNonFiniteAndUnderscoreLiterals:
    """MANDATORY RED tests (fix `phase-2-tester-hardening`, F2): bare
    `float()` also happily parses "nan"/"inf"/"infinity"/"-inf"
    (case-insensitively) and underscore-grouped literals ("1_000") —
    none of which is a genuine MT5-rendered report value. The sibling
    `_parse_integer_metric()` already rejects these via its own strict
    shape regex; `_parse_float()` must match that discipline."""

    @pytest.mark.parametrize(
        "hostile_value",
        ["nan", "NaN", "NAN", "inf", "Inf", "-inf", "infinity", "Infinity", "-Infinity"],
    )
    def test_non_finite_literal_is_rejected(self, hostile_value: str) -> None:
        with pytest.raises(ReportParseError):
            tester_report._parse_float(
                hostile_value, field="Total Net Profit", path="report.xml"
            )

    @pytest.mark.parametrize("hostile_value", ["1_000", "1_000.50", "1_000_000"])
    def test_underscore_grouped_literal_is_rejected(self, hostile_value: str) -> None:
        with pytest.raises(ReportParseError):
            tester_report._parse_float(
                hostile_value, field="Total Net Profit", path="report.xml"
            )

    def test_legitimate_negative_decimal_still_parses(self) -> None:
        assert tester_report._parse_float(
            "-1786.44", field="Gross Loss", path="report.xml"
        ) == pytest.approx(-1786.44)

    def test_legitimate_space_grouped_decimal_still_parses(self) -> None:
        assert tester_report._parse_float(
            "10 000.00", field="Total Net Profit", path="report.xml"
        ) == pytest.approx(10000.0)


class TestParseFloatAcceptsShapesBareFloatAccepts:
    """MANDATORY RED tests (fix `phase-2-tester-hardening`, R2-A4): the
    F2 strict-shape regex was TOO strict — it also rejected legitimate
    numeric shapes bare `float()` itself happily parses: scientific
    notation, a leading `+`, and a bare fraction (no leading digit
    before the `.`). No confirmed real-MT5 report has needed these
    shapes yet, but rejecting them was an unintended over-tightening,
    not a deliberate fail-closed decision — broadened to accept them
    while `nan`/`inf`/`infinity`/underscore-grouped literals remain
    rejected (`TestParseFloatRejectsNonFiniteAndUnderscoreLiterals`
    above, unchanged)."""

    def test_scientific_notation_parses(self) -> None:
        assert tester_report._parse_float(
            "1.5e-05", field="Total Net Profit", path="report.xml"
        ) == pytest.approx(1.5e-05)

    def test_leading_plus_sign_parses(self) -> None:
        assert tester_report._parse_float(
            "+1.5", field="Total Net Profit", path="report.xml"
        ) == pytest.approx(1.5)

    def test_bare_fraction_parses(self) -> None:
        assert tester_report._parse_float(
            ".5", field="Total Net Profit", path="report.xml"
        ) == pytest.approx(0.5)
