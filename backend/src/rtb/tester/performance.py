"""The production seam between a parsed tester report and the operator's
metric table.

`rtb.analytics.performance.summarize_performance()` takes primitives on
purpose, so that `rtb.analytics` never imports `rtb.tester`. Something
still has to do the extraction, and doing it at each call site is exactly
the drift this module exists to prevent: which rows count as closing
deals, which are trades at all, and where the balance series actually
BEGINS are MT5 report conventions rather than obvious properties, and
getting any of them wrong changes a number the operator reads without
another symptom.

IMPORT COST, stated because an earlier revision of this docstring
claimed the opposite. Importing `rtb.analytics.performance` runs
`rtb/analytics/__init__.py` first -- Python always executes a parent
package's `__init__` before a submodule -- and that `__init__` is eager,
so `pandas`, `numpy` and `rtb.storage.repositories` all load. The
submodule form avoids NOTHING. That is why this module is deliberately
NOT re-exported from `rtb.tester.__init__`: importing the tester facade
must not drag the analytics stack behind it for every caller that only
wanted `run_backtest`. Import it directly:

    from rtb.tester.performance import summarize_backtest_report

The direction that IS load-bearing: `rtb.analytics` imports nothing from
`rtb.tester`, so there is no cycle. Verified, unlike the claim above it
replaced.
"""

from __future__ import annotations

from datetime import datetime

from rtb.analytics.errors import AnalyticsError
from rtb.analytics.performance import PerformanceSummary, summarize_performance
from rtb.tester.report import BacktestReport, TesterDeal

__all__ = ["summarize_backtest_report"]

_BALANCE_DEAL_TYPE = "balance"
_CLOSING_DIRECTION_MARKER = "out"


def _is_trade(deal: TesterDeal) -> bool:
    """A deal that moved a position, as opposed to a balance-type
    deposit/withdrawal row.

    `rtb.tester.report` passes the report's `Type` cell through
    verbatim and special-cases only the exact lowercase literal
    `balance`, so this compares casefolded to catch a capitalised
    variant the parser would let through. It is a `balance`-vs-anything
    -else split, NOT an enumeration of MT5's trade types: an exotic
    non-trade type (`credit`, `charge`, `correction`) would be counted
    as a trade here and would widen the reported traded range. No such
    row has been observed in a tester report, and inventing a closed
    list of types this codebase has never seen is how the two
    enumerations in `max_stagnation_days()`'s history got falsified.
    """
    return deal.type.strip().casefold() != _BALANCE_DEAL_TYPE


def _is_closing(deal: TesterDeal) -> bool:
    """A deal that CLOSED a position, i.e. realised a result.

    Substring-matched on `out` rather than compared for equality, so
    that every direction MT5 spells with `out` counts: plain `out`,
    `in/out` for a reversal that closes one position and opens the
    opposite, and `out by` for a close-by. All three realise a result,
    and testing for equality would silently drop the last two from the
    win rate. Deliberately a substring RULE rather than a list, for the
    reason `_is_trade()` gives.
    """
    return _CLOSING_DIRECTION_MARKER in deal.direction.strip().casefold()


def summarize_backtest_report(report: BacktestReport) -> PerformanceSummary:
    """The operator's full metric table for one parsed tester report.

    Every extraction rule is applied here, once:

    - `balance_points` is the OPENING BALANCE ROW followed by every
      returned deal. The opening pair comes from
      `BacktestReport.opening_balance`/`opening_balance_at`, because
      `parse_report()` validates the Deals table's leading
      `type='balance'` deposit and then keeps it OUT of `deals` -- it is
      not a trade. It still has to seed the series: without it the
      running peak starts at the first deal's POST-COMMISSION balance,
      already below where the account began, and a decline from the real
      opening level is invisible. On this repo's captured real report
      that omission understated the stagnation span by roughly 38x.
      Same reasoning as `rtb.analytics.deals._max_drawdown`'s explicit
      `opening_balance` seam. A report with no leading balance row
      simply starts at its first deal.
    - `trade_times` EXCLUDES balance-type rows, so the traded range does
      not begin at the deposit date.
    - `closing_profits` is one entry per position-closing deal.
      `summarize_performance()` refuses it against
      `BacktestMetrics.total_trades` if the two disagree. That the two
      agree is an ASSUMPTION about how MT5's summary grid counts a
      round trip, not a proven fact: the only real report captured in
      this repo has exactly one `in` and one `out` deal against
      `Total Trades: 1`, which cannot distinguish "counts plain `out`
      only" from "counts `out` + `in/out` + `out by`". If a reversal- or
      close-by-heavy report ever refuses here, that assumption is what
      broke, and the refusal is the intended way to find out rather than
      to report a win rate over the wrong denominator.
    """
    deals = report.deals
    has_level = report.opening_balance is not None
    has_time = report.opening_balance_at is not None
    if has_level != has_time:
        # Refused rather than dropped. `parse_report()` always writes the
        # two together, but `BacktestReport` declares them as independent
        # optionals, so a hand-constructed report can carry exactly one --
        # and silently ignoring the pair in that case would re-open the
        # very understated-stagnation defect this seeding exists to close,
        # with no symptom. The whole point is that a missing seed is
        # invisible in the OUTPUT.
        raise AnalyticsError(
            "BacktestReport carries only one half of the opening balance pair "
            f"(opening_balance={report.opening_balance!r}, "
            f"opening_balance_at={report.opening_balance_at!r}) -- both or "
            "neither, since a level without a time cannot seed the balance "
            "series and a time without a level cannot either"
        )

    balance_points: list[tuple[datetime, float]] = []
    if has_level and has_time:
        assert report.opening_balance_at is not None  # narrowed by has_time
        assert report.opening_balance is not None  # narrowed by has_level
        balance_points.append((report.opening_balance_at, report.opening_balance))
    balance_points.extend((deal.time, deal.balance) for deal in deals)

    return summarize_performance(
        net_profit=report.metrics.total_net_profit,
        gross_profit=report.metrics.gross_profit,
        gross_loss=report.metrics.gross_loss,
        profit_factor=report.metrics.profit_factor,
        expected_payoff=report.metrics.expected_payoff,
        trade_count=report.metrics.total_trades,
        deal_count=report.metrics.total_deals,
        max_drawdown=report.metrics.max_drawdown,
        max_drawdown_percent=report.metrics.max_drawdown_percent,
        closing_profits=[deal.profit for deal in deals if _is_closing(deal)],
        balance_points=balance_points,
        trade_times=[deal.time for deal in deals if _is_trade(deal)],
    )
