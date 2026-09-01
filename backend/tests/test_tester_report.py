"""Tests for backtest report parsing against the REAL MT5 Strategy
Tester HTML report format (change `phase-4c-real-terminal-compat`,
PR1).

Covers spec `backtest-report-parsing` scenarios: the parser produces
structured metrics and per-deal records from `real_backtest_report.htm`
(a GENUINELY CAPTURED real-terminal report, build 5833 —
`Darwinex-Demo`), the leading `type="balance"` Deals row is validated
then skipped (not returned as a trade, not mistaken for a symbol row),
the sibling `Orders` table never pollutes Deals extraction, the
donor-format `sample_backtest_report.xml` (SpreadsheetML XML, not HTML
— an approximation hand-built before a real terminal was available) is
now a NEGATIVE fixture that must raise `ReportParseError`, and every
"missing required metric" / "malformed input" / "unsupported grouping
separator" case fails closed rather than returning a partial result.

These are the MANDATORY RED tests for this PR: written to validate the
NEW HTML-based parser exclusively against the real fixture, they fail
until `rtb.tester.report` is rewritten as an `html.parser.HTMLParser`
table-model parser (this PR's own `report.py` rewrite). No live MT5
terminal is used anywhere in this file — everything is validated
against the committed real fixture plus small synthetic HTML/UTF-16LE
doubles built in-test.
"""

from __future__ import annotations

import codecs
from datetime import datetime
from pathlib import Path

import pytest

from rtb.tester import report as tester_report
from rtb.tester.errors import ReportParseError

_FIXTURE_DIR = Path(__file__).parent / "fixtures" / "tester_reports"
_REAL_REPORT = _FIXTURE_DIR / "real_backtest_report.htm"
_DONOR_XML_REPORT = _FIXTURE_DIR / "sample_backtest_report.xml"

# Expected values read directly off the real captured fixture's
# Results grid (Darwinex-Demo, build 5833, RtbValidationEA/EURUSD/H1).
_EXPECTED_REAL_METRICS = tester_report.BacktestMetrics(
    total_net_profit=-5.06,
    gross_profit=0.00,
    gross_loss=-5.06,
    profit_factor=0.00,
    expected_payoff=-5.06,
    total_trades=1,
    max_drawdown=5.06,
    max_drawdown_percent=0.05,
    total_deals=2,
)

# The Deals table has THREE rows in document order: a leading
# `type="balance"` initial-deposit row (deal ticket 1, validated then
# SKIPPED — see `report.py` docstring) followed by exactly two real
# trade deals (tickets 2 and 3). The bold totals row is not a deal.
_EXPECTED_REAL_DEALS = (
    tester_report.TesterDeal(
        time=datetime(2024, 1, 2, 0, 4, 0),
        deal=2,
        symbol="EURUSD",
        type="buy",
        direction="in",
        volume=0.1,
        price=1.10470,
        order=2,
        commission=-0.28,
        swap=0.0,
        profit=0.0,
        balance=9999.72,
        comment="",
    ),
    tester_report.TesterDeal(
        time=datetime(2024, 1, 2, 0, 42, 59),
        deal=3,
        symbol="EURUSD",
        type="sell",
        direction="out",
        volume=0.1,
        price=1.10425,
        order=3,
        commission=-0.28,
        swap=0.0,
        profit=-4.50,
        balance=9994.94,
        comment="",
    ),
)

_FULL_METRICS_ROWS = (
    "<tr><td>Total Net Profit:</td><td>10 000.00</td></tr>"
    "<tr><td>Gross Profit:</td><td>1.00</td></tr>"
    "<tr><td>Gross Loss:</td><td>-1.00</td></tr>"
    "<tr><td>Profit Factor:</td><td>1.00</td></tr>"
    "<tr><td>Expected Payoff:</td><td>1.00</td></tr>"
    "<tr><td>Total Trades:</td><td>1</td></tr>"
    "<tr><td>Balance Drawdown Maximal:</td><td>1.00 (1.00%)</td></tr>"
)

_DEAL_HEADER_ROW = (
    "<tr><td>Time</td><td>Deal</td><td>Symbol</td><td>Type</td><td>Direction</td>"
    "<td>Volume</td><td>Price</td><td>Order</td><td>Commission</td><td>Swap</td>"
    "<td>Profit</td><td>Balance</td><td>Comment</td></tr>"
)


def _build_synthetic_report(
    *, metrics_rows: str = _FULL_METRICS_ROWS, deal_rows: str = ""
) -> str:
    """Builds a minimal two-table HTML document shaped like the real
    report (Results table, then a Deals-marker table), for synthetic
    negative/edge-case tests that must not depend on the exact real
    fixture's content."""
    return (
        "<html><body>"
        "<table>" + metrics_rows + "</table>"
        "<table><tr><th>Deals</th></tr>" + _DEAL_HEADER_ROW + deal_rows + "</table>"
        "</body></html>"
    )


def _write_utf16le_report(path: Path, html: str) -> None:
    path.write_bytes(codecs.BOM_UTF16_LE + html.encode("utf-16-le"))


class TestFixtureDirectoryIsCommitted:
    """Spec scenario: parser tests are fixture-based, pinned to the
    exact renamed real fixture (spec `backtest-report-parsing`,
    requirement "Parser tests are fixture-based")."""

    def test_fixture_directory_exists_and_is_not_empty(self) -> None:
        assert _FIXTURE_DIR.is_dir()
        assert list(_FIXTURE_DIR.glob("*.htm")), (
            f"{_FIXTURE_DIR} must contain at least one committed real .htm report fixture"
        )

    def test_real_report_fixture_exists(self) -> None:
        assert _REAL_REPORT.is_file()

    def test_real_report_fixture_is_genuinely_utf16le(self) -> None:
        raw = _REAL_REPORT.read_bytes()
        assert raw.startswith(codecs.BOM_UTF16_LE), (
            "the real fixture must actually exercise the UTF-16LE decode "
            "path — a UTF-8 fixture here would make the encoding assumption vacuous"
        )


class TestRealFixtureIsLenientHtmlNotXml:
    """Spec requirement "Report Format Is Lenient HTML, Not
    SpreadsheetML XML" — the real fixture decodes and parses via the
    HTML parser without any XML well-formedness error."""

    def test_real_fixture_decodes_and_parses_without_xml_error(self) -> None:
        # No `xml.etree.ElementTree.ParseError` (or any well-
        # formedness error) — the DOCTYPE alone would reject an XML
        # parser; this must succeed cleanly via the HTML parser.
        parsed = tester_report.parse_report(_REAL_REPORT)
        assert parsed is not None


class TestParserProducesStructuredMetricsFromRealFixture:
    """MANDATORY RED test: parse the real fixture -> ALL required
    metrics with correct values, including the drawdown split into
    absolute/percent (spec `backtest-report-parsing`, requirements
    "Parser produces structured metrics" and "Balance Drawdown Maximal
    parsed as absolute-and-percent pair")."""

    def test_real_fixture_metrics_match_expected_values(self) -> None:
        parsed = tester_report.parse_report(_REAL_REPORT)

        assert parsed.metrics == _EXPECTED_REAL_METRICS

    def test_real_fixture_drawdown_split_into_absolute_and_percent(self) -> None:
        parsed = tester_report.parse_report(_REAL_REPORT)

        assert parsed.metrics.max_drawdown == 5.06
        assert parsed.metrics.max_drawdown_percent == 0.05

    def test_metrics_dataclass_is_frozen(self) -> None:
        parsed = tester_report.parse_report(_REAL_REPORT)

        with pytest.raises(AttributeError):
            parsed.metrics.total_net_profit = 0.0  # type: ignore[misc]


class TestResultsGridThreePairsPerRow:
    """Spec requirement "Results Grid Extracted By Exact Label, Up To
    Three Pairs Per Row" — the real fixture's Total Net Profit row
    also carries two OTHER (non-required) label/value pairs in the
    same `<tr>`; they must not be conflated with Total Net Profit."""

    def test_three_pairs_in_one_row_are_not_conflated(self) -> None:
        parsed = tester_report.parse_report(_REAL_REPORT)

        # "Total Net Profit:" -5.06 shares its row with "Balance
        # Drawdown Absolute:" 5.06 and "Equity Drawdown Absolute:"
        # 6.78 — a positional/adjacency bug would attribute the wrong
        # value to Total Net Profit.
        assert parsed.metrics.total_net_profit == -5.06


class TestParserProducesPerDealRecordsFromRealFixture:
    """MANDATORY RED test: parse the real fixture -> exactly the
    expected per-deal records, with the leading `type="balance"` row
    validated then skipped (spec `backtest-report-parsing`,
    requirements "Parser produces per-deal records" and "Deals table
    leading balance row and extra Orders table are handled")."""

    def test_real_fixture_deals_match_expected_records(self) -> None:
        parsed = tester_report.parse_report(_REAL_REPORT)

        assert len(parsed.deals) == len(_EXPECTED_REAL_DEALS) == 2
        assert parsed.deals == _EXPECTED_REAL_DEALS

    def test_leading_balance_row_is_not_returned_as_a_deal(self) -> None:
        parsed = tester_report.parse_report(_REAL_REPORT)

        assert all(deal.type != "balance" for deal in parsed.deals)
        assert [deal.deal for deal in parsed.deals] == [2, 3]

    def test_real_fixture_orders_are_typed_immutable_records(self) -> None:
        parsed = tester_report.parse_report(_REAL_REPORT)

        assert parsed.orders == (
            tester_report.TesterOrder(
                time=datetime(2024, 1, 2, 0, 4, 0), ticket=2, symbol="EURUSD",
                type="buy", state="filled", price=0.0, stop_loss=None, take_profit=None,
            ),
            tester_report.TesterOrder(
                time=datetime(2024, 1, 2, 0, 42, 59), ticket=3, symbol="EURUSD",
                type="sell", state="filled", price=0.0, stop_loss=None, take_profit=None,
            ),
        )
        with pytest.raises(AttributeError):
            parsed.orders[0].state = "changed"  # type: ignore[misc]


    def test_orders_table_does_not_pollute_deals_extraction(self) -> None:
        """The real fixture's second `<table>` contains an `Orders`
        section BEFORE the `Deals` marker — its two order rows (order
        tickets 2 and 3, `filled` state) must never appear as deals."""
        parsed = tester_report.parse_report(_REAL_REPORT)

        assert all(deal.comment != "filled" for deal in parsed.deals)
        assert len(parsed.deals) == 2

    def test_deals_are_returned_in_document_order(self) -> None:
        parsed = tester_report.parse_report(_REAL_REPORT)

        assert [deal.deal for deal in parsed.deals] == [2, 3]

    def test_deal_dataclass_is_frozen(self) -> None:
        parsed = tester_report.parse_report(_REAL_REPORT)

        with pytest.raises(AttributeError):
            parsed.deals[0].profit = 999.0  # type: ignore[misc]


class TestDonorXmlFixtureIsNowNegative:
    """MANDATORY RED test: `sample_backtest_report.xml` (the donor
    SpreadsheetML approximation, built before a real terminal report
    was available) is NOT the real MT5 format — it MUST now raise
    `ReportParseError` rather than parse successfully."""

    def test_donor_xml_fixture_exists(self) -> None:
        assert _DONOR_XML_REPORT.is_file()

    def test_donor_xml_fixture_raises_report_parse_error(self) -> None:
        with pytest.raises(ReportParseError):
            tester_report.parse_report(_DONOR_XML_REPORT)


class TestMalformedOrUnrecognizedReportsFailExplicitly:
    """MANDATORY RED tests: any missing required metric, or any
    malformed/unparseable input, raises `ReportParseError` — never a
    partial/default-filled result (spec `backtest-report-parsing`,
    requirement "Malformed or unrecognized reports fail explicitly")."""

    def test_missing_required_metric_raises_report_parse_error(self, tmp_path: Path) -> None:
        rows_missing_profit_factor = _FULL_METRICS_ROWS.replace(
            "<tr><td>Profit Factor:</td><td>1.00</td></tr>", ""
        )
        report_path = tmp_path / "missing_metric.htm"
        _write_utf16le_report(
            report_path, _build_synthetic_report(metrics_rows=rows_missing_profit_factor)
        )

        with pytest.raises(ReportParseError, match="Profit Factor"):
            tester_report.parse_report(report_path)

    def test_missing_total_trades_raises_report_parse_error(self, tmp_path: Path) -> None:
        rows_missing_total_trades = _FULL_METRICS_ROWS.replace(
            "<tr><td>Total Trades:</td><td>1</td></tr>", ""
        )
        report_path = tmp_path / "missing_total_trades.htm"
        _write_utf16le_report(
            report_path, _build_synthetic_report(metrics_rows=rows_missing_total_trades)
        )

        with pytest.raises(ReportParseError, match="Total Trades"):
            tester_report.parse_report(report_path)

    def test_malformed_html_with_no_tables_raises_report_parse_error(
        self, tmp_path: Path
    ) -> None:
        report_path = tmp_path / "not_a_report.htm"
        _write_utf16le_report(report_path, "this is not a strategy tester report at all")

        with pytest.raises(ReportParseError):
            tester_report.parse_report(report_path)

    def test_truncated_real_fixture_raises_report_parse_error(self, tmp_path: Path) -> None:
        original_bytes = _REAL_REPORT.read_bytes()
        truncated = tmp_path / "truncated_report.htm"
        # Chop the real fixture well before its Deals section -> the
        # required-metric/Deals-marker structure is genuinely gone,
        # not just differently shaped.
        truncated.write_bytes(original_bytes[: len(original_bytes) // 4])

        with pytest.raises(ReportParseError):
            tester_report.parse_report(truncated)

    def test_empty_file_raises_report_parse_error(self, tmp_path: Path) -> None:
        empty = tmp_path / "empty_report.htm"
        empty.write_bytes(b"")

        with pytest.raises(ReportParseError):
            tester_report.parse_report(empty)

    def test_missing_file_raises_report_parse_error(self, tmp_path: Path) -> None:
        missing = tmp_path / "does_not_exist.htm"

        with pytest.raises(ReportParseError):
            tester_report.parse_report(missing)

    def test_missing_deals_marker_raises_report_parse_error(self, tmp_path: Path) -> None:
        """A well-formed HTML report with valid summary metrics but no
        `Deals` table at all — never silently returned as zero deals;
        this is a structurally malformed report, distinct from a
        genuinely empty (zero-trade) backtest."""
        summary_only = "<html><body><table>" + _FULL_METRICS_ROWS + "</table></body></html>"
        report_path = tmp_path / "no_deals_section.htm"
        _write_utf16le_report(report_path, summary_only)

        with pytest.raises(ReportParseError, match="Deals"):
            tester_report.parse_report(report_path)

    def test_deals_header_with_wrong_column_count_raises(self, tmp_path: Path) -> None:
        report_path = tmp_path / "bad_deals_header.htm"
        html = (
            "<html><body><table>" + _FULL_METRICS_ROWS + "</table>"
            "<table><tr><th>Deals</th></tr>"
            "<tr><td>Time</td><td>Deal</td><td>Symbol</td></tr>"
            "</table></body></html>"
        )
        _write_utf16le_report(report_path, html)

        with pytest.raises(ReportParseError):
            tester_report.parse_report(report_path)

    def test_unrecognized_deal_row_shape_raises(self, tmp_path: Path) -> None:
        weird_row = (
            "<tr><td>x</td><td>1</td><td>2</td><td>3</td><td>4</td>"
            "<td>5</td><td>6</td><td>7</td><td>8</td><td>9</td></tr>"
        )
        report_path = tmp_path / "weird_deal_row.htm"
        _write_utf16le_report(report_path, _build_synthetic_report(deal_rows=weird_row))

        with pytest.raises(ReportParseError):
            tester_report.parse_report(report_path)

    def test_anomalous_balance_row_with_non_empty_symbol_raises(self, tmp_path: Path) -> None:
        """A `type="balance"` row is only ever validated-then-skipped
        when its Symbol/Order/Volume columns are genuinely empty — one
        that is NOT shaped that way is refused rather than silently
        guessed at as either a trade or the initial deposit."""
        bad_balance_row = (
            "<tr><td>2024.01.01 00:00:00</td><td>1</td><td>EURUSD</td><td>balance</td>"
            "<td></td><td></td><td></td><td></td><td>0.00</td><td>0.00</td>"
            "<td>10 000.00</td><td>10 000.00</td><td></td></tr>"
        )
        report_path = tmp_path / "anomalous_balance_row.htm"
        _write_utf16le_report(
            report_path, _build_synthetic_report(deal_rows=bad_balance_row)
        )

        with pytest.raises(ReportParseError):
            tester_report.parse_report(report_path)

    def test_unparseable_deal_field_raises_report_parse_error(self, tmp_path: Path) -> None:
        bad_deal_row = (
            "<tr><td>2024.01.02 00:04:00</td><td>2</td><td>EURUSD</td><td>buy</td>"
            "<td>in</td><td>0.1</td><td>NOT_A_NUMBER</td><td>2</td><td>-0.28</td>"
            "<td>0.00</td><td>0.00</td><td>9 999.72</td><td></td></tr>"
        )
        report_path = tmp_path / "unparseable_deal_field.htm"
        _write_utf16le_report(report_path, _build_synthetic_report(deal_rows=bad_deal_row))

        with pytest.raises(ReportParseError):
            tester_report.parse_report(report_path)


class TestNumberParsingHandlesSpaceThousandsSeparator:
    """MANDATORY RED tests: the confirmed real-terminal number format
    uses a SPACE thousands separator (`"10 000.00"`), which the parser
    MUST accept; a comma-grouped value is a DIFFERENT, unconfirmed
    convention and MUST be rejected (spec `backtest-report-parsing`,
    requirement "Ambiguous grouped-separator numbers fail closed")."""

    def test_real_fixture_deal_balance_uses_space_thousands_separator(self) -> None:
        # The real fixture's own deal balance values ("9 999.72",
        # "9 994.94") are space-grouped — this is the format's
        # genuine, in-the-wild confirmation, not just a synthetic
        # example.
        parsed = tester_report.parse_report(_REAL_REPORT)

        assert parsed.deals[0].balance == 9999.72
        assert parsed.deals[1].balance == 9994.94

    def test_space_grouped_metric_value_parses_correctly(self, tmp_path: Path) -> None:
        report_path = tmp_path / "space_separator.htm"
        _write_utf16le_report(report_path, _build_synthetic_report())

        parsed = tester_report.parse_report(report_path)

        assert parsed.metrics.total_net_profit == 10000.00

    def test_comma_grouped_metric_value_with_decimal_is_rejected(self, tmp_path: Path) -> None:
        rows = _FULL_METRICS_ROWS.replace(
            "<tr><td>Total Net Profit:</td><td>10 000.00</td></tr>",
            "<tr><td>Total Net Profit:</td><td>1,234.56</td></tr>",
        )
        report_path = tmp_path / "comma_separator_decimal.htm"
        _write_utf16le_report(report_path, _build_synthetic_report(metrics_rows=rows))

        with pytest.raises(ReportParseError):
            tester_report.parse_report(report_path)

    def test_comma_grouped_metric_value_without_decimal_is_rejected(
        self, tmp_path: Path
    ) -> None:
        rows = _FULL_METRICS_ROWS.replace(
            "<tr><td>Total Net Profit:</td><td>10 000.00</td></tr>",
            "<tr><td>Total Net Profit:</td><td>1,234</td></tr>",
        )
        report_path = tmp_path / "comma_separator_no_decimal.htm"
        _write_utf16le_report(report_path, _build_synthetic_report(metrics_rows=rows))

        with pytest.raises(ReportParseError):
            tester_report.parse_report(report_path)

    def test_plain_ungrouped_number_still_parses(self, tmp_path: Path) -> None:
        rows = _FULL_METRICS_ROWS.replace(
            "<tr><td>Total Net Profit:</td><td>10 000.00</td></tr>",
            "<tr><td>Total Net Profit:</td><td>1234</td></tr>",
        )
        report_path = tmp_path / "plain_ungrouped.htm"
        _write_utf16le_report(report_path, _build_synthetic_report(metrics_rows=rows))

        parsed = tester_report.parse_report(report_path)

        assert parsed.metrics.total_net_profit == 1234.0


class TestEncodingHandledCorrectly:
    """The report's encoding (UTF-16LE, the real fixture's confirmed
    convention) is handled correctly — and, for robustness, a UTF-8
    report with the same content is also decoded correctly rather than
    assuming one fixed encoding (decoder logic is UNCHANGED from the
    previous SpreadsheetML-era implementation)."""

    def test_utf16le_synthetic_report_parses_correctly(self, tmp_path: Path) -> None:
        report_path = tmp_path / "utf16le_report.htm"
        _write_utf16le_report(report_path, _build_synthetic_report())

        parsed = tester_report.parse_report(report_path)

        assert parsed.metrics.total_trades == 1

    def test_utf8_synthetic_report_parses_correctly(self, tmp_path: Path) -> None:
        report_path = tmp_path / "utf8_report.htm"
        report_path.write_bytes(
            codecs.BOM_UTF8 + _build_synthetic_report().encode("utf-8")
        )

        parsed = tester_report.parse_report(report_path)

        assert parsed.metrics.total_trades == 1

    def test_utf16be_synthetic_report_parses_correctly(self, tmp_path: Path) -> None:
        report_path = tmp_path / "utf16be_report.htm"
        report_path.write_bytes(
            codecs.BOM_UTF16_BE + _build_synthetic_report().encode("utf-16-be")
        )

        parsed = tester_report.parse_report(report_path)

        assert parsed.metrics.total_trades == 1


class TestTotalTradesFailsClosedOnFractionalOrMisgroupedValues:
    """MANDATORY RED test (phase-4c review backlog, WARNING fix #7):
    `Total Trades:` previously went through `_parse_float()` + `int()`
    — a fractional value silently TRUNCATED instead of being rejected,
    `nan`/`inf` raised a raw, unclear error (or worse, produced a
    nonsensical `int()` result), and a mis-grouped run of digits (e.g.
    `"1 2 3.45"`) was silently accepted as `123.45` -> truncated to
    `123`. `Total Trades:` now goes through fail-closed integer-SHAPE
    validation instead."""

    def test_fractional_total_trades_raises(self, tmp_path: Path) -> None:
        rows = _FULL_METRICS_ROWS.replace(
            "<tr><td>Total Trades:</td><td>1</td></tr>",
            "<tr><td>Total Trades:</td><td>1.5</td></tr>",
        )
        report_path = tmp_path / "fractional_total_trades.htm"
        _write_utf16le_report(report_path, _build_synthetic_report(metrics_rows=rows))

        with pytest.raises(ReportParseError, match="Total Trades"):
            tester_report.parse_report(report_path)

    def test_nan_total_trades_raises(self, tmp_path: Path) -> None:
        rows = _FULL_METRICS_ROWS.replace(
            "<tr><td>Total Trades:</td><td>1</td></tr>",
            "<tr><td>Total Trades:</td><td>nan</td></tr>",
        )
        report_path = tmp_path / "nan_total_trades.htm"
        _write_utf16le_report(report_path, _build_synthetic_report(metrics_rows=rows))

        with pytest.raises(ReportParseError):
            tester_report.parse_report(report_path)

    def test_inf_total_trades_raises(self, tmp_path: Path) -> None:
        rows = _FULL_METRICS_ROWS.replace(
            "<tr><td>Total Trades:</td><td>1</td></tr>",
            "<tr><td>Total Trades:</td><td>inf</td></tr>",
        )
        report_path = tmp_path / "inf_total_trades.htm"
        _write_utf16le_report(report_path, _build_synthetic_report(metrics_rows=rows))

        with pytest.raises(ReportParseError):
            tester_report.parse_report(report_path)

    def test_misgrouped_space_total_trades_raises(self, tmp_path: Path) -> None:
        """`"1 2 3.45"` would previously strip separators down to a
        plausible-looking `"123.45"` and silently truncate to `123` —
        this is refused outright now."""
        rows = _FULL_METRICS_ROWS.replace(
            "<tr><td>Total Trades:</td><td>1</td></tr>",
            "<tr><td>Total Trades:</td><td>1 2 3.45</td></tr>",
        )
        report_path = tmp_path / "misgrouped_total_trades.htm"
        _write_utf16le_report(report_path, _build_synthetic_report(metrics_rows=rows))

        with pytest.raises(ReportParseError):
            tester_report.parse_report(report_path)

    def test_well_grouped_total_trades_still_parses(self, tmp_path: Path) -> None:
        rows = _FULL_METRICS_ROWS.replace(
            "<tr><td>Total Trades:</td><td>1</td></tr>",
            "<tr><td>Total Trades:</td><td>10 000</td></tr>",
        )
        report_path = tmp_path / "well_grouped_total_trades.htm"
        _write_utf16le_report(report_path, _build_synthetic_report(metrics_rows=rows))

        parsed = tester_report.parse_report(report_path)

        assert parsed.metrics.total_trades == 10000

    def test_negative_total_trades_raises(self, tmp_path: Path) -> None:
        """A count metric (Total Trades/Total Deals) can never be
        negative — rejected explicitly, not silently accepted."""
        rows = _FULL_METRICS_ROWS.replace(
            "<tr><td>Total Trades:</td><td>1</td></tr>",
            "<tr><td>Total Trades:</td><td>-5</td></tr>",
        )
        report_path = tmp_path / "negative_total_trades.htm"
        _write_utf16le_report(report_path, _build_synthetic_report(metrics_rows=rows))

        with pytest.raises(ReportParseError):
            tester_report.parse_report(report_path)


class TestUngroupedIntegerMetricAccepted:
    """MANDATORY RED test (phase-4c softening-pass fix, item A): MT5
    space-grouping is only CONFIRMED for MONETARY values — an integer
    COUNT metric (`Total Trades:`/`Total Deals:`) may legitimately
    render UNGROUPED even at 4+ digits (e.g. `"1234"`). The prior
    fix-round's `_INTEGER_METRIC_PATTERN` rejected this shape outright
    (only exact 3-digit-grouped values passed for 4+ digit counts) —
    an over-strict regression against a legitimate report, corrected
    here: BOTH `"1234"` (ungrouped) and `"1 234"`/`"10 000"`
    (space-grouped) must parse correctly."""

    def test_ungrouped_four_digit_total_trades_parses(self, tmp_path: Path) -> None:
        rows = _FULL_METRICS_ROWS.replace(
            "<tr><td>Total Trades:</td><td>1</td></tr>",
            "<tr><td>Total Trades:</td><td>1234</td></tr>",
        )
        report_path = tmp_path / "ungrouped_total_trades.htm"
        _write_utf16le_report(report_path, _build_synthetic_report(metrics_rows=rows))

        parsed = tester_report.parse_report(report_path)

        assert parsed.metrics.total_trades == 1234

    def test_space_grouped_total_trades_still_parses(self, tmp_path: Path) -> None:
        rows = _FULL_METRICS_ROWS.replace(
            "<tr><td>Total Trades:</td><td>1</td></tr>",
            "<tr><td>Total Trades:</td><td>1 234</td></tr>",
        )
        report_path = tmp_path / "grouped_total_trades.htm"
        _write_utf16le_report(report_path, _build_synthetic_report(metrics_rows=rows))

        parsed = tester_report.parse_report(report_path)

        assert parsed.metrics.total_trades == 1234

    def test_well_grouped_10000_still_parses(self, tmp_path: Path) -> None:
        rows = _FULL_METRICS_ROWS.replace(
            "<tr><td>Total Trades:</td><td>1</td></tr>",
            "<tr><td>Total Trades:</td><td>10 000</td></tr>",
        )
        report_path = tmp_path / "well_grouped_10000.htm"
        _write_utf16le_report(report_path, _build_synthetic_report(metrics_rows=rows))

        parsed = tester_report.parse_report(report_path)

        assert parsed.metrics.total_trades == 10000

    def test_misgrouped_1_23_still_raises(self, tmp_path: Path) -> None:
        """`"1 23"` is neither a clean ungrouped run nor a valid
        3-digit group — must still be rejected."""
        rows = _FULL_METRICS_ROWS.replace(
            "<tr><td>Total Trades:</td><td>1</td></tr>",
            "<tr><td>Total Trades:</td><td>1 23</td></tr>",
        )
        report_path = tmp_path / "misgrouped_1_23.htm"
        _write_utf16le_report(report_path, _build_synthetic_report(metrics_rows=rows))

        with pytest.raises(ReportParseError):
            tester_report.parse_report(report_path)


class TestTotalDealsOptionalFieldCaptured:
    """MANDATORY RED test (phase-4c review backlog, WARNING fix #13):
    `BacktestMetrics.total_deals` captures `Total Deals:` when present
    (a DIFFERENT MT5 concept from `total_trades`), and defaults to
    `None` when the report has no such label at all."""

    def test_total_deals_present_is_captured(self, tmp_path: Path) -> None:
        rows = _FULL_METRICS_ROWS.replace(
            "<tr><td>Total Trades:</td><td>1</td></tr>",
            "<tr><td>Total Trades:</td><td>1</td></tr>"
            "<tr><td>Total Deals:</td><td>2</td></tr>",
        )
        report_path = tmp_path / "with_total_deals.htm"
        _write_utf16le_report(report_path, _build_synthetic_report(metrics_rows=rows))

        parsed = tester_report.parse_report(report_path)

        assert parsed.metrics.total_deals == 2

    def test_total_deals_absent_defaults_to_none(self, tmp_path: Path) -> None:
        report_path = tmp_path / "without_total_deals.htm"
        _write_utf16le_report(report_path, _build_synthetic_report())

        parsed = tester_report.parse_report(report_path)

        assert parsed.metrics.total_deals is None


_LEADING_BALANCE_ROW = (
    "<tr><td>2024.01.01 00:00:00</td><td>1</td><td></td><td>balance</td>"
    "<td></td><td></td><td></td><td></td><td>0.00</td><td>0.00</td>"
    "<td>10 000.00</td><td>10 000.00</td><td></td></tr>"
)
_NORMAL_DEAL_ROW = (
    "<tr><td>2024.01.02 00:04:00</td><td>2</td><td>EURUSD</td><td>buy</td>"
    "<td>in</td><td>0.1</td><td>1.10470</td><td>2</td><td>-0.28</td>"
    "<td>0.00</td><td>0.00</td><td>9 999.72</td><td></td></tr>"
)
_MIDRUN_BALANCE_ROW = (
    "<tr><td>2024.01.03 00:00:00</td><td>3</td><td></td><td>balance</td>"
    "<td></td><td></td><td></td><td></td><td>0.00</td><td>0.00</td>"
    "<td>10 000.00</td><td>10 000.00</td><td></td></tr>"
)


class TestMidRunBalanceRowIsIncludedAsADeal:
    """MANDATORY RED test (phase-4c softening-pass fix, item C): only
    the LEADING (position 0) `type="balance"` Deals row is ever the
    initial-deposit row and is validated-then-skipped. A
    `type="balance"` row appearing anywhere else is a LEGITIMATE
    mid-run `TesterDeposit()`/`TesterWithdrawal()` operation and MUST
    be INCLUDED in the returned deals as an ordinary `TesterDeal` —
    hard-failing the WHOLE report over a genuine non-leading balance
    row (the prior fix-round's behavior) was itself an over-strict
    regression against a legitimate EA input; this is corrected here.

    This test class supersedes the prior (over-strict)
    `TestMidRunBalanceRowFailsClosed`: its `..._raises_...` test would
    have PASSED under the old (over-strict) implementation and FAILS
    under the current one — that flip is the RED evidence for this
    fix."""

    def test_non_leading_balance_row_is_returned_as_a_deal_record(
        self, tmp_path: Path
    ) -> None:
        deal_rows = _LEADING_BALANCE_ROW + _NORMAL_DEAL_ROW + _MIDRUN_BALANCE_ROW
        report_path = tmp_path / "midrun_balance.htm"
        _write_utf16le_report(report_path, _build_synthetic_report(deal_rows=deal_rows))

        parsed = tester_report.parse_report(report_path)

        # Leading balance row (ticket 1) skipped; normal deal (ticket
        # 2) and the mid-run balance deal (ticket 3) both present.
        assert [deal.deal for deal in parsed.deals] == [2, 3]
        assert parsed.deals[1].type == "balance"
        assert parsed.deals[1].symbol == ""
        assert parsed.deals[1].order == 0
        assert parsed.deals[1].volume == 0.0

    def test_leading_balance_row_alone_still_skipped_correctly(self, tmp_path: Path) -> None:
        deal_rows = _LEADING_BALANCE_ROW + _NORMAL_DEAL_ROW
        report_path = tmp_path / "leading_only.htm"
        _write_utf16le_report(report_path, _build_synthetic_report(deal_rows=deal_rows))

        parsed = tester_report.parse_report(report_path)

        assert len(parsed.deals) == 1
        assert parsed.deals[0].deal == 2
        assert all(deal.type != "balance" for deal in parsed.deals)


class TestParseReportSizeBound:
    """MANDATORY RED test (phase-4c review backlog, WARNING fix #11):
    `parse_report()` must reject an oversized report file BEFORE
    loading the whole file into memory."""

    def test_oversized_report_raises_before_reading_whole_file(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(tester_report, "_MAX_REPORT_SIZE_BYTES", 1024)
        report_path = tmp_path / "oversized_report.htm"
        _write_utf16le_report(report_path, _build_synthetic_report())
        with open(report_path, "ab") as handle:
            handle.write(b"\x00" * 2000)

        with pytest.raises(ReportParseError, match="size bound"):
            tester_report.parse_report(report_path)

    def test_report_under_the_bound_still_parses(self, tmp_path: Path) -> None:
        report_path = tmp_path / "normal_size_report.htm"
        _write_utf16le_report(report_path, _build_synthetic_report())

        parsed = tester_report.parse_report(report_path)

        assert parsed.metrics.total_trades == 1
