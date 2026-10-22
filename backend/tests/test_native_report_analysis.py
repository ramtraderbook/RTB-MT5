"""API-safe calculations share the existing reporting interfaces, not formulas."""
from __future__ import annotations

import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

from rtb.native_report import parse_report
from rtb.native_report_analysis import _extremes, _streaks
from rtb.native_report_performance import summarize_backtest_report
from rtb.native_report_trades import build_paired_trades, pair_report_deals


def test_shared_calculations_import_without_reporting_or_tester() -> None:
    result = subprocess.run(
        [sys.executable, "-B", "-c", (
            "import sys; import rtb.native_report_analysis; "
            "import rtb.native_report_performance; import rtb.native_report_trades; "
            "assert not any(n == 'rtb.tester' or n.startswith('rtb.tester.') "
            "or n == 'rtb.reporting' or n.startswith('rtb.reporting.') "
            "for n in sys.modules)"
        )], capture_output=True, text=True, check=False,
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_compatibility_exports_are_the_same_calculations_and_types() -> None:
    from rtb.native_report_analysis import PairedTrade, TradeExtremes
    from rtb.reporting import analysis, models, trades
    from rtb.tester import performance

    assert analysis._extremes is _extremes
    assert analysis._streaks is _streaks
    assert performance.summarize_backtest_report is summarize_backtest_report
    assert trades.pair_report_deals is pair_report_deals
    assert trades.build_paired_trades is build_paired_trades
    assert models.PairedTrade is PairedTrade
    assert models.TradeExtremes is TradeExtremes


def test_captured_report_has_identical_summary_and_paired_statistics() -> None:
    from rtb.reporting.models import RunIdentity
    from rtb.reporting.sink import analyze_backtest_report

    report = parse_report(
        Path(__file__).parent / "fixtures/tester_reports/real_backtest_report.htm"
    )
    analysis = analyze_backtest_report(report, RunIdentity(symbol="EURUSD"))
    assert asdict(analysis.summary) == asdict(summarize_backtest_report(report))
    pairing = pair_report_deals(report)
    assert pairing.pairing_ok
    assert asdict(analysis.extremes) == asdict(_extremes(build_paired_trades(report, pairing)))
    assert _streaks([1, 2, 0, 1, -1, -2]) == (2, 2)
