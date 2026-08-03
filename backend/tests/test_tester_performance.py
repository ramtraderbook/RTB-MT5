"""Tests for `rtb.tester.performance.summarize_backtest_report`.

This is the seam that turns a parsed tester report into the operator's
metric table, and every defect it can carry is an EXTRACTION defect:
counting the opening deposit as a trade, dropping reversal deals from the
win rate, or seeding the stagnation walk from the wrong level. The
arithmetic itself is covered by `test_analytics_performance.py`; what is
pinned here is which rows go where.

Fixture shapes here mirror what `parse_report()` ACTUALLY returns, which
is the lesson an earlier revision of this file learned the hard way. It
built `BacktestReport.deals` with a leading `type='balance'` row — a
tuple the parser can never produce, because it validates that row and
then keeps it OUT of `deals`. Three tests passed against a contract
production never reached, and a real 38x understatement of the stagnation
span shipped green underneath them. `TestAgainstTheRealCapturedReport`
below therefore drives the actual captured report end to end.
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import pytest

from rtb.analytics.errors import AnalyticsError
from rtb.tester.performance import summarize_backtest_report
from rtb.tester.report import BacktestMetrics, BacktestReport, parse_report
from rtb.tester.report import TesterDeal as _TesterDeal

_REAL_REPORT = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "tester_reports"
    / "real_backtest_report.htm"
)


def _at(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _deal(
    *,
    time: str,
    type: str = "buy",
    direction: str = "in",
    profit: float = 0.0,
    balance: float = 10000.0,
    deal: int = 1,
) -> _TesterDeal:
    return _TesterDeal(
        time=_at(time),
        deal=deal,
        symbol="EURUSD",
        type=type,
        direction=direction,
        volume=0.10,
        price=1.1000,
        order=deal,
        commission=0.0,
        swap=0.0,
        profit=profit,
        balance=balance,
        comment="",
    )


def _metrics(**overrides: object) -> BacktestMetrics:
    base: dict = {
        "total_net_profit": 300.0,
        "gross_profit": 500.0,
        "gross_loss": -200.0,
        "profit_factor": 2.5,
        "expected_payoff": 150.0,
        "total_trades": 2,
        "max_drawdown": 200.0,
        "max_drawdown_percent": 2.0,
        # Two round trips = four deal rows. MT5's Total Deals EXCLUDES
        # the leading balance row, matching `deals` below.
        "total_deals": 4,
    }
    base.update(overrides)
    return BacktestMetrics(**base)  # type: ignore[arg-type]


# What `parse_report()` actually returns: NO leading balance row inside
# `deals`. The account opened at 10000.00 on 2023-01-01, and the first
# fill is 53 days later -- that gap is what separates the traded range
# from the balance-series range, and it survives only because the opening
# pair travels on its own fields.
_DEALS = (
    _deal(time="2023-02-23 10:00", direction="in", balance=10000.0, deal=2),
    _deal(time="2023-02-24 10:00", type="sell", direction="out", profit=500.0,
          balance=10500.0, deal=3),
    _deal(time="2023-05-10 10:00", type="sell", direction="in", balance=10500.0, deal=4),
    _deal(time="2023-06-01 10:00", direction="out", profit=-200.0, balance=10300.0,
          deal=5),
)
_OPENING_AT = _at("2023-01-01 00:00")
_OPENING_BALANCE = 10000.0


class TestSummarizeBacktestReport:
    def _summary(
        self,
        deals=_DEALS,
        *,
        opening_balance=_OPENING_BALANCE,
        opening_balance_at=_OPENING_AT,
        **metric_overrides,
    ):
        return summarize_backtest_report(
            BacktestReport(
                metrics=_metrics(**metric_overrides),
                deals=tuple(deals),
                opening_balance=opening_balance,
                opening_balance_at=opening_balance_at,
            )
        )

    def test_it_carries_the_report_metrics_through(self) -> None:
        summary = self._summary()
        assert summary.net_profit == 300.0
        assert summary.profit_factor == 2.5
        assert summary.trade_count == 2
        assert summary.deal_count == 4
        assert summary.max_drawdown == 200.0

    def test_the_traded_range_excludes_the_opening_deposit(self) -> None:
        """The deposit sits 53 days before the first fill; reading it as
        the first trade would overstate the traded range by that gap."""
        summary = self._summary()
        assert summary.first_trade_at == _at("2023-02-23 10:00")
        assert summary.last_trade_at == _at("2023-06-01 10:00")

    def test_the_balance_series_starts_at_the_deposit_not_the_first_deal(self) -> None:
        summary = self._summary()
        assert summary.balance_series_starts_at == _OPENING_AT
        assert summary.balance_series_ends_at == _at("2023-06-01 10:00")

    def test_only_closing_deals_reach_the_win_rate(self) -> None:
        summary = self._summary()
        assert summary.win_rate_percent == pytest.approx(50.0)
        assert summary.average_win == pytest.approx(500.0)
        assert summary.average_loss == pytest.approx(-200.0)

    @pytest.mark.parametrize("direction", ["out", "in/out", "out by"])
    def test_every_out_bearing_direction_counts_as_a_closing(
        self, direction: str
    ) -> None:
        """MT5 spells a close three ways: plain `out`, `in/out` for a
        reversal, and `out by` for a close-by. All three realise a
        result, so matching on equality would silently drop two of them
        from the win rate."""
        deals = (
            _deal(time="2023-02-23 10:00", direction="in", balance=10000.0, deal=2),
            _deal(time="2023-02-24 10:00", type="sell", direction=direction,
                  profit=500.0, balance=10500.0, deal=3),
        )
        summary = self._summary(deals=deals, total_trades=1, total_deals=2)
        assert summary.win_rate_percent == pytest.approx(100.0)

    def test_a_balance_type_row_is_not_counted_as_a_trade(self) -> None:
        """A NON-leading balance row is a legitimate mid-run deposit and
        DOES reach `deals`. It must not extend the traded range."""
        deals = (
            *_DEALS,
            _deal(time="2023-08-01 10:00", type="balance", direction="",
                  balance=10300.0, deal=6),
        )
        summary = self._summary(deals=deals, total_deals=5)
        assert summary.last_trade_at == _at("2023-06-01 10:00")
        # ...but it IS part of the balance series.
        assert summary.balance_series_ends_at == _at("2023-08-01 10:00")

    def test_the_closing_count_is_cross_checked_against_total_trades(self) -> None:
        with pytest.raises(AnalyticsError, match="but trade_count is"):
            self._summary(total_trades=7)

    def test_the_maximum_alone_does_not_reveal_the_seeding(self) -> None:
        """Pinned as a NEGATIVE result, because it is how an earlier
        revision shipped the omission green: the trailing wait
        (2023-02-24 -> 2023-06-01, day 55 -> day 152 = 97 days)
        dominates whether or not the deposit seeds the series, so an
        assertion on the maximum tells the two apart not at all."""
        with_opening = self._summary()
        without = self._summary(opening_balance=None, opening_balance_at=None)
        assert with_opening.max_stagnation_days == pytest.approx(97.0)
        assert without.max_stagnation_days == pytest.approx(97.0)
        assert without.balance_series_starts_at == _at("2023-02-23 10:00")

    def test_the_deposit_seeding_changes_the_completed_wait(self) -> None:
        """The half the maximum hides, and the one that actually pins
        the fix. Truncating the series just after the first new high
        isolates the completed wait: 54 d 10 h from the deposit
        (2023-01-01 00:00 -> 2023-02-24 10:00), but only 1 day if the
        peak seeds at the first deal instead."""
        deals = _DEALS[:2]
        with_opening = self._summary(deals=deals, total_trades=1, total_deals=2)
        without = self._summary(
            deals=deals, total_trades=1, total_deals=2,
            opening_balance=None, opening_balance_at=None,
        )
        assert with_opening.max_stagnation_days == pytest.approx(54 + 10 / 24)
        assert without.max_stagnation_days == pytest.approx(1.0)

    def test_a_report_with_no_deals_at_all_reports_nothing_derived(self) -> None:
        summary = self._summary(deals=(), total_trades=0, total_deals=0)
        assert summary.first_trade_at is None
        assert summary.last_trade_at is None
        assert summary.win_rate_percent is None
        assert summary.balance_series_starts_at == _OPENING_AT
        # One point spans no time, so the stagnation is not measurable.
        assert summary.max_stagnation_days is None


class TestTheOpeningPairIsAllOrNothing:
    def test_a_half_populated_opening_pair_is_refused(self) -> None:
        """`BacktestReport` declares the two as independent optionals, so
        a hand-constructed report can carry exactly one. Dropping the
        pair silently in that case would re-open the understated-span
        defect with no symptom — a missing seed is invisible in the
        OUTPUT, which is the whole reason it shipped green once."""
        for level, moment in ((10000.0, None), (None, _OPENING_AT)):
            report = BacktestReport(
                metrics=_metrics(total_trades=2, total_deals=4),
                deals=_DEALS,
                opening_balance=level,
                opening_balance_at=moment,
            )
            with pytest.raises(AnalyticsError, match="both or neither"):
                summarize_backtest_report(report)

    def test_neither_is_accepted_and_starts_the_series_at_the_first_deal(self) -> None:
        report = BacktestReport(
            metrics=_metrics(total_trades=2, total_deals=4), deals=_DEALS
        )
        summary = summarize_backtest_report(report)
        assert summary.balance_series_starts_at == _at("2023-02-23 10:00")


class TestTheFacadeStaysAnalyticsFree:
    def test_importing_rtb_tester_does_not_pull_the_analytics_stack(self) -> None:
        """`rtb.tester.performance` is deliberately NOT re-exported from
        `rtb.tester.__init__`, because importing it loads the whole
        `rtb.analytics` package (Python runs a parent `__init__` first,
        and that one is eager) and with it pandas, numpy and
        `rtb.storage.repositories`. That property was asserted in four
        docstrings and enforced by nothing; this pins it, mirroring
        `test_permissions.py`'s existing `rtb.api` -> `rtb.tester` pin.
        """
        import subprocess

        probe = (
            "import sys; import rtb.tester; "
            "leaked = [m for m in ('rtb.analytics', 'pandas', 'numpy') "
            "if m in sys.modules]; "
            "print(','.join(leaked))"
        )
        result = subprocess.run(  # noqa: S603
            [sys.executable, "-c", probe],
            capture_output=True,
            text=True,
            check=True,
        )
        assert result.stdout.strip() == "", (
            "importing rtb.tester leaked: " + result.stdout.strip()
        )


class TestAgainstTheRealCapturedReport:
    """End to end over the real terminal report checked into this repo,
    parsed by the real parser. Independent verification: the expected
    numbers are read off the report's own HTML and computed by hand."""

    def test_the_opening_deposit_row_is_captured_by_the_parser(self) -> None:
        report = parse_report(_REAL_REPORT)
        # The Deals table's leading row is `2024.01.01 00:00:00 ...
        # balance ... 10 000.00`, and it is NOT a deal.
        assert report.opening_balance == pytest.approx(10000.0)
        assert report.opening_balance_at == _at("2024-01-01 00:00:00")
        assert all(deal.type != "balance" for deal in report.deals)
        assert len(report.deals) == 2

    def test_the_stagnation_span_runs_from_the_deposit(self) -> None:
        """By hand from the report: the account opens at 10 000.00 on
        2024-01-01 00:00:00 and never beats it — the first deal lands at
        9 999.72 (commission -0.28) and the last at 9 994.94. So the
        whole run is one open wait, 2024-01-01 00:00:00 ->
        2024-01-02 00:42:59 = 88 979 s = 1.029849 days.

        Seeding from the first DEAL instead gives
        (00:42:59 - 00:04:00) = 2 339 s = 0.027072 days, a 38x
        understatement. That was the shipped behaviour before this fix.
        """
        summary = summarize_backtest_report(parse_report(_REAL_REPORT))
        assert summary.max_stagnation_days == pytest.approx(88979 / 86400.0)
        assert summary.max_stagnation_days == pytest.approx(1.029849, abs=1e-6)

    def test_the_real_report_survives_the_trade_count_cross_check(self) -> None:
        """One `in` + one `out` against `Total Trades: 1`. If the
        cross-check were over-strict for a real report shape, this is
        where it would surface."""
        summary = summarize_backtest_report(parse_report(_REAL_REPORT))
        assert summary.trade_count == 1
        assert summary.win_rate_percent == pytest.approx(0.0)
        assert summary.average_loss == pytest.approx(-4.5)

    def test_the_traded_range_starts_at_the_first_fill_not_the_deposit(self) -> None:
        summary = summarize_backtest_report(parse_report(_REAL_REPORT))
        assert summary.first_trade_at == _at("2024-01-02 00:04:00")
        assert summary.balance_series_starts_at == _at("2024-01-01 00:00:00")
