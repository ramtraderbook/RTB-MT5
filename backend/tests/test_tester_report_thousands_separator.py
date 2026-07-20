"""RED tests for the thousands-separator parsing fix in
`rtb.tester.report._parse_float` (Judgment Day Phases 1-3 audit fix
pass, Engram `rtb-mt5/phase1-3-audit`, FIX 2 — confirmed by both
judges).

`_parse_float` previously stripped only space and `\\xa0` (non-breaking
space) before calling `float()`, so a US/English-MT5-formatted number
using a comma thousands separator (e.g. `1,234.56`) raised
`ReportParseError` instead of parsing correctly. These tests were
written BEFORE the fix and are expected to FAIL (RED) for the
comma-grouped cases; a plain `1234.56` (no separators) already passed
before the fix and must keep passing after it.

EU-style decimal-comma formatting (e.g. `1234,56`) is deliberately NOT
handled — it must stay fail-closed until validated against a real
captured MT5 report (see `report.py`'s module docstring, "Fixture
provenance").

**WU-3 addendum** (`sdd/phase-4b-resilience-hardening`, design decision
6; backlog #2877, gap 3(b)): the ORIGINAL fix above made
`_US_THOUSANDS_GROUPED_PATTERN`'s decimal part OPTIONAL, so a
NO-decimal-point grouped value like `1,234` or `10,000` silently
parsed as `1234.0`/`10000.0` — but that pattern is genuinely AMBIGUOUS
with an EU-style value using `,` as a thousands separator on a
3+-digit fractional part (e.g. a literal `1,234` meaning "1.234" in
some locales). This was flagged as a re-judge silent-wrong regression:
a fail-closed parser must never guess between two plausible
readings. The decimal part is now MANDATORY in the grouped pattern —
`10,000`/`1,234` (no dot) fall through to a bare `float()` call, which
raises `ValueError` on the un-stripped comma, and `_parse_float` wraps
that in `ReportParseError` (fail-closed restored). `1,234.56` (WITH a
decimal point) is unambiguous and still de-commas/parses correctly."""

from __future__ import annotations

import pytest

from rtb.tester import report as tester_report
from rtb.tester.errors import ReportParseError


class TestParseFloatHandlesUsThousandsSeparators:
    def test_comma_thousands_separator_with_decimal(self) -> None:
        assert tester_report._parse_float(
            "1,234.56", field="Total Net Profit", path="report.xml"
        ) == pytest.approx(1234.56)

    def test_comma_thousands_separator_multiple_groups(self) -> None:
        assert tester_report._parse_float(
            "1,234,567.89", field="Total Net Profit", path="report.xml"
        ) == pytest.approx(1234567.89)

    def test_negative_comma_thousands_separator(self) -> None:
        assert tester_report._parse_float(
            "-1,786.44", field="Gross Loss", path="report.xml"
        ) == pytest.approx(-1786.44)

    def test_comma_thousands_separator_no_decimal_fails_closed(self) -> None:
        """WU-3: ambiguous no-decimal-point grouped value (`10,000`)
        must fail closed with `ReportParseError`, never silently guess
        it means "10000.0" — this replaces the prior (now considered a
        silent-wrong regression) behavior of parsing it as 10000.0."""
        with pytest.raises(ReportParseError):
            tester_report._parse_float("10,000", field="Total Net Profit", path="report.xml")

    def test_comma_thousands_separator_no_decimal_short_value_fails_closed(self) -> None:
        """WU-3 mandated case: `1,234` (no decimal point) must raise
        `ReportParseError`, never silently return `1234.0`."""
        with pytest.raises(ReportParseError):
            tester_report._parse_float("1,234", field="Total Net Profit", path="report.xml")

    def test_comma_thousands_separator_with_decimal_still_unambiguous(self) -> None:
        """`1,234.56` HAS a decimal point, so it is unambiguous and
        must still de-comma and parse correctly."""
        assert tester_report._parse_float(
            "1,234.56", field="Total Net Profit", path="report.xml"
        ) == pytest.approx(1234.56)

    def test_space_grouping_still_works(self) -> None:
        assert tester_report._parse_float(
            "10 000.00", field="Total Net Profit", path="report.xml"
        ) == pytest.approx(10000.0)

    def test_nbsp_grouping_still_works(self) -> None:
        assert tester_report._parse_float(
            "10\xa0000.00", field="Total Net Profit", path="report.xml"
        ) == pytest.approx(10000.0)

    def test_plain_value_still_parses(self) -> None:
        assert tester_report._parse_float(
            "1234.56", field="Total Net Profit", path="report.xml"
        ) == pytest.approx(1234.56)

    def test_eu_decimal_comma_stays_fail_closed(self) -> None:
        """Deliberately deferred — must NOT be silently (mis)parsed as
        a thousands-grouped value; still raises `ReportParseError`."""
        with pytest.raises(ReportParseError):
            tester_report._parse_float("1234,56", field="Total Net Profit", path="report.xml")
