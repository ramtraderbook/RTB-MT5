"""Tests for backtest report parsing (PR5, Phase 2).

Covers spec `backtest-report-parsing` scenarios: the parser produces
structured metrics, produces per-deal records, malformed/unrecognized
reports fail explicitly (no partial/default-filled result), and the
suite is fixture-based (a committed report file, not inline literals
duplicating production data) — plus the orchestrator-mandated RED
tests for this PR: parse the committed fixture -> expected metrics +
per-deal records; a malformed/truncated report raises
`ReportParseError` (never silent success); and both UTF-16LE (the
committed fixture's real encoding) and UTF-8 report bytes are decoded
correctly.

These are the MANDATORY RED tests: written before
`rtb.tester.report` existed, they fail at collection/import time
(`ModuleNotFoundError`) until that module is implemented (task 5.5).

`backend/tests/fixtures/tester_reports/sample_backtest_report.xml` is
a DONOR-FORMAT-BASED approximation of a real MT5 Strategy Tester XML
(SpreadsheetML) report — no research terminal is installed in this
environment, so it was hand-built to match MT5's documented XML
(Excel 2003) export dialect rather than captured from an actual run.
See `report.py`'s module docstring, "Fixture provenance", for the
full caveat: this parser and fixture MUST be re-validated against a
genuinely captured report once a research terminal is installed.
"""

from __future__ import annotations

import codecs
from datetime import datetime
from pathlib import Path

import pytest

from rtb.tester import report as tester_report
from rtb.tester.errors import ReportParseError

_FIXTURE_DIR = Path(__file__).parent / "fixtures" / "tester_reports"
_SAMPLE_REPORT = _FIXTURE_DIR / "sample_backtest_report.xml"

_EXPECTED_METRICS = tester_report.BacktestMetrics(
    total_net_profit=1234.56,
    gross_profit=3021.00,
    gross_loss=-1786.44,
    profit_factor=1.69,
    expected_payoff=8.34,
    total_trades=2,
    max_drawdown=150.23,
    max_drawdown_percent=5.67,
)

_EXPECTED_DEALS = (
    tester_report.TesterDeal(
        time=datetime(2024, 1, 2, 0, 15, 0),
        deal=1,
        symbol="EURUSD",
        type="buy",
        direction="in",
        volume=0.10,
        price=1.10450,
        order=1,
        commission=0.0,
        swap=0.0,
        profit=0.0,
        balance=10000.00,
        comment="",
    ),
    tester_report.TesterDeal(
        time=datetime(2024, 1, 3, 10, 30, 0),
        deal=2,
        symbol="EURUSD",
        type="sell",
        direction="out",
        volume=0.10,
        price=1.10870,
        order=1,
        commission=-0.20,
        swap=0.0,
        profit=42.00,
        balance=10042.00,
        comment="tp",
    ),
    tester_report.TesterDeal(
        time=datetime(2024, 1, 5, 8, 0, 0),
        deal=3,
        symbol="EURUSD",
        type="sell",
        direction="in",
        volume=0.20,
        price=1.10500,
        order=2,
        commission=0.0,
        swap=0.0,
        profit=0.0,
        balance=10042.00,
        comment="",
    ),
    tester_report.TesterDeal(
        time=datetime(2024, 1, 6, 14, 45, 0),
        deal=4,
        symbol="EURUSD",
        type="buy",
        direction="out",
        volume=0.20,
        price=1.10200,
        order=2,
        commission=-0.40,
        swap=-1.10,
        profit=60.00,
        balance=10100.50,
        comment="sl",
    ),
)


class TestFixtureDirectoryIsCommitted:
    """Spec scenario: parser tests are fixture-based (spec
    `backtest-report-parsing`, requirement "Parser tests are
    fixture-based")."""

    def test_fixture_directory_exists_and_is_not_empty(self) -> None:
        assert _FIXTURE_DIR.is_dir()
        assert list(_FIXTURE_DIR.glob("*.xml")), (
            f"{_FIXTURE_DIR} must contain at least one committed report fixture"
        )

    def test_sample_report_fixture_exists(self) -> None:
        assert _SAMPLE_REPORT.is_file()


class TestParserProducesStructuredMetrics:
    """MANDATORY RED test: parse the committed fixture -> expected
    metrics (spec `backtest-report-parsing`, requirement "Parser
    produces structured metrics", task 5.2)."""

    def test_fixture_metrics_match_expected_values(self) -> None:
        parsed = tester_report.parse_report(_SAMPLE_REPORT)

        assert parsed.metrics == _EXPECTED_METRICS

    def test_metrics_dataclass_is_frozen(self) -> None:
        parsed = tester_report.parse_report(_SAMPLE_REPORT)

        with pytest.raises(AttributeError):
            parsed.metrics.total_net_profit = 0.0  # type: ignore[misc]


class TestParserProducesPerDealRecords:
    """MANDATORY RED test: parse the committed fixture -> exactly N
    per-deal records matching fixture data (spec
    `backtest-report-parsing`, requirement "Parser produces per-deal
    records", task 5.3)."""

    def test_fixture_deals_match_expected_records(self) -> None:
        parsed = tester_report.parse_report(_SAMPLE_REPORT)

        assert len(parsed.deals) == len(_EXPECTED_DEALS) == 4
        assert parsed.deals == _EXPECTED_DEALS

    def test_deals_are_returned_in_document_order(self) -> None:
        parsed = tester_report.parse_report(_SAMPLE_REPORT)

        assert [deal.deal for deal in parsed.deals] == [1, 2, 3, 4]

    def test_deal_dataclass_is_frozen(self) -> None:
        parsed = tester_report.parse_report(_SAMPLE_REPORT)

        with pytest.raises(AttributeError):
            parsed.deals[0].profit = 999.0  # type: ignore[misc]


class TestMalformedOrTruncatedReportsFailExplicitly:
    """MANDATORY RED test: malformed/truncated report raises
    `ReportParseError` — never a silent/partial success (spec
    `backtest-report-parsing`, requirement "Malformed/unrecognized
    reports fail explicitly", task 5.4)."""

    def test_truncated_xml_raises_report_parse_error(self, tmp_path: Path) -> None:
        original_bytes = _SAMPLE_REPORT.read_bytes()
        truncated = tmp_path / "truncated_report.xml"
        # Chop the file well before its closing tags -> guaranteed
        # unbalanced/invalid XML, not just a differently-shaped
        # document.
        truncated.write_bytes(original_bytes[: len(original_bytes) // 2])

        with pytest.raises(ReportParseError):
            tester_report.parse_report(truncated)

    def test_non_xml_content_raises_report_parse_error(self, tmp_path: Path) -> None:
        not_xml = tmp_path / "not_a_report.xml"
        not_xml.write_text("this is not a strategy tester report at all", encoding="utf-8")

        with pytest.raises(ReportParseError):
            tester_report.parse_report(not_xml)

    def test_empty_file_raises_report_parse_error(self, tmp_path: Path) -> None:
        empty = tmp_path / "empty_report.xml"
        empty.write_bytes(b"")

        with pytest.raises(ReportParseError):
            tester_report.parse_report(empty)

    def test_missing_file_raises_report_parse_error(self, tmp_path: Path) -> None:
        missing = tmp_path / "does_not_exist.xml"

        with pytest.raises(ReportParseError):
            tester_report.parse_report(missing)

    def test_missing_deals_marker_raises_report_parse_error(self, tmp_path: Path) -> None:
        """Well-formed XML, valid summary metrics, but the report was
        cut before the 'Deals' section — never silently returned as
        zero deals; this is a structurally malformed report, distinct
        from a genuinely empty (zero-trade) backtest."""
        summary_only = (
            "<?xml version=\"1.0\"?>"
            "<Workbook xmlns=\"urn:schemas-microsoft-com:office:spreadsheet\">"
            "<Worksheet><Table>"
            "<Row><Cell><Data>Total Net Profit:</Data></Cell>"
            "<Cell><Data>1.0</Data></Cell></Row>"
            "</Table></Worksheet></Workbook>"
        )
        report_path = tmp_path / "no_deals_section.xml"
        report_path.write_text(summary_only, encoding="utf-8")

        with pytest.raises(ReportParseError, match="Deals"):
            tester_report.parse_report(report_path)

    def test_missing_required_metric_raises_report_parse_error(self, tmp_path: Path) -> None:
        missing_metric = (
            "<?xml version=\"1.0\"?>"
            "<Workbook xmlns=\"urn:schemas-microsoft-com:office:spreadsheet\">"
            "<Worksheet><Table>"
            "<Row><Cell><Data>Total Net Profit:</Data></Cell>"
            "<Cell><Data>1.0</Data></Cell></Row>"
            "<Row><Cell><Data>Deals</Data></Cell></Row>"
            "<Row><Cell><Data>Time</Data></Cell>"
            "<Cell><Data>Deal</Data></Cell>"
            "<Cell><Data>Symbol</Data></Cell>"
            "<Cell><Data>Type</Data></Cell>"
            "<Cell><Data>Direction</Data></Cell>"
            "<Cell><Data>Volume</Data></Cell>"
            "<Cell><Data>Price</Data></Cell>"
            "<Cell><Data>Order</Data></Cell>"
            "<Cell><Data>Commission</Data></Cell>"
            "<Cell><Data>Swap</Data></Cell>"
            "<Cell><Data>Profit</Data></Cell>"
            "<Cell><Data>Balance</Data></Cell>"
            "<Cell><Data>Comment</Data></Cell></Row>"
            "</Table></Worksheet></Workbook>"
        )
        report_path = tmp_path / "missing_metric.xml"
        report_path.write_text(missing_metric, encoding="utf-8")

        with pytest.raises(ReportParseError, match="missing required summary metric"):
            tester_report.parse_report(report_path)

    def test_unparseable_deal_row_raises_report_parse_error(self, tmp_path: Path) -> None:
        original_bytes = _SAMPLE_REPORT.read_bytes()
        text = original_bytes.decode("utf-16-le").lstrip("﻿")
        corrupted = text.replace(
            '<Data ss:Type="Number">1.10450</Data>',
            '<Data ss:Type="String">NOT_A_NUMBER</Data>',
        )
        assert corrupted != text, "expected replacement to actually match fixture content"

        report_path = tmp_path / "corrupted_deal_row.xml"
        report_path.write_bytes(codecs.BOM_UTF16_LE + corrupted.encode("utf-16-le"))

        with pytest.raises(ReportParseError):
            tester_report.parse_report(report_path)


class TestEncodingHandledCorrectly:
    """MANDATORY RED test: the report's encoding (UTF-16LE, MT5's real
    convention) is handled correctly — and, for robustness, a UTF-8
    report with the same content is also decoded correctly rather than
    assuming one fixed encoding."""

    def test_committed_fixture_is_genuinely_utf16le(self) -> None:
        raw = _SAMPLE_REPORT.read_bytes()
        assert raw.startswith(codecs.BOM_UTF16_LE), (
            "the committed fixture must actually exercise the UTF-16LE decode "
            "path — a UTF-8 fixture here would make the encoding RED test vacuous"
        )
        # A genuinely UTF-16LE-encoded ASCII-heavy XML document has a
        # zero byte after (nearly) every ASCII character; confirm this
        # is not accidentally UTF-8 content merely carrying a BOM-like
        # prefix.
        payload = raw[len(codecs.BOM_UTF16_LE) :]
        assert payload[1] == 0x00

    def test_committed_utf16le_fixture_parses_correctly(self) -> None:
        parsed = tester_report.parse_report(_SAMPLE_REPORT)

        assert parsed.metrics == _EXPECTED_METRICS
        assert parsed.deals == _EXPECTED_DEALS

    def test_same_content_as_utf8_also_parses_correctly(self, tmp_path: Path) -> None:
        text = _SAMPLE_REPORT.read_bytes().decode("utf-16-le").lstrip("﻿")
        # Re-declare the XML encoding attribute to match the bytes
        # actually being written below — a genuinely UTF-8-emitting
        # writer would declare UTF-8, not carry over the source
        # fixture's UTF-16 declaration unchanged.
        text = text.replace('encoding="UTF-16"', 'encoding="UTF-8"', 1)
        utf8_report = tmp_path / "utf8_report.xml"
        utf8_report.write_bytes(text.encode("utf-8"))

        parsed = tester_report.parse_report(utf8_report)

        assert parsed.metrics == _EXPECTED_METRICS
        assert parsed.deals == _EXPECTED_DEALS

    def test_utf16be_content_also_parses_correctly(self, tmp_path: Path) -> None:
        text = _SAMPLE_REPORT.read_bytes().decode("utf-16-le").lstrip("﻿")
        utf16be_report = tmp_path / "utf16be_report.xml"
        utf16be_report.write_bytes(codecs.BOM_UTF16_BE + text.encode("utf-16-be"))

        parsed = tester_report.parse_report(utf16be_report)

        assert parsed.metrics == _EXPECTED_METRICS
        assert parsed.deals == _EXPECTED_DEALS
