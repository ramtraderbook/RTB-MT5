"""Operator-facing performance summary for one backtest.

Every metric the operator protocol (`CLAUDE.md`, "Operator protocol --
driving a strategy end to end") requires after a backtest, assembled into
ONE deterministic value type. Two of those metrics -- the
return/max-drawdown ratio and the stagnation period -- existed nowhere in
this codebase before this module; the rest already come out of
`rtb.tester.report.parse_report()` or `compute_deal_analytics()` and are
carried through here so a caller assembles the table from a single
source instead of re-deriving it per call site.

WHY THIS MODULE TAKES PRIMITIVES, NOT MODELS. The same summary has to be
producible from a `rtb.tester.report.BacktestReport` (a freshly parsed
tester report) and from persisted `rtb.storage.models.Deal` rows, which
are different types owned by different packages. Accepting either model
here would make `rtb.analytics` import `rtb.tester`, a dependency it does
not currently have and does not need -- so every entry point takes plain
floats, ints and `(datetime, float)` pairs, and the two callers do their
own extraction. This mirrors the existing separation in this package:
`compute_deal_analytics()` owns `Deal`, and nothing in `rtb.analytics`
reaches into the tester.

BALANCE, NOT TRUE EQUITY. `max_stagnation_days()` walks the running
BALANCE series, because that is the only running level a tester report's
deal rows carry -- open-position floating P&L is not in them. This is the
same convention `rtb.analytics.deals._max_drawdown()` already follows
("max DD from balance column"), deliberately, so the two numbers describe
the same curve. A strategy holding a deeply losing open position across a
long flat stretch will therefore show LESS stagnation than its true
equity curve would justify. Stated rather than silently accepted: closing
it needs an equity series the report does not provide.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from rtb.analytics.errors import AnalyticsError

__all__ = [
    "PerformanceSummary",
    "max_stagnation_days",
    "return_to_max_drawdown",
    "summarize_performance",
]

_SECONDS_PER_DAY = 86400.0
"""A day is 24 hours of ELAPSED time here, never a calendar day.

Spans come from `timedelta.total_seconds()`, so a series carrying
tz-aware LOCAL timestamps across a DST transition reports a span that
differs from the wall-clock day count by the offset shift. Supplying UTC
(or naive UTC, which is what `rtb.tester.report.parse_report()` produces)
avoids the question entirely. Not guarded, because a correct tz-aware
UTC series and a correct tz-aware local series are indistinguishable
from inside this function -- what IS guarded is mixing the two kinds,
below.
"""


def _refuse_mixed_awareness(timestamps: Sequence[datetime], *, label: str) -> None:
    """Refuse a series mixing naive and tz-aware `datetime`s.

    Python raises a bare `TypeError` when the two are compared or
    subtracted, which would escape any handler catching this package's
    typed `AnalyticsError` -- the only input class in these functions
    that otherwise fails untyped. Checked up front rather than caught
    around the arithmetic so the message names the offending index.
    """
    if not timestamps:
        return
    first_is_aware = timestamps[0].tzinfo is not None
    for index, timestamp in enumerate(timestamps):
        if (timestamp.tzinfo is not None) != first_is_aware:
            kind = "tz-aware" if first_is_aware else "naive"
            raise AnalyticsError(
                f"{label} must be consistently naive or consistently tz-aware: "
                f"index 0 is {kind} but index {index} ({timestamp.isoformat()}) "
                "is not -- comparing or subtracting the two raises an untyped "
                "TypeError instead of this package's own error"
            )


def return_to_max_drawdown(*, net_profit: float, max_drawdown: float) -> float | None:
    """Net profit divided by maximum drawdown -- how much return the
    strategy bought per unit of the worst decline it put the account
    through.

    Returns `None` when `max_drawdown` is not strictly positive, never a
    substituted `0.0` and never `inf`. A zero drawdown makes the ratio
    genuinely undefined rather than infinitely good, and the difference
    matters here: `inf` would sort to the top of any ranking of
    candidates, so a strategy that took one trade and never drew down
    would outrank every real one. `None` forces the caller to treat it as
    "not measurable", which is what it is. This is the same explicit-
    `None`-over-a-fake-number discipline `DealAnalytics.profit_factor`
    and `max_drawdown_percent` already apply.

    A negative `max_drawdown` is refused rather than returned as a
    negative ratio: drawdown is a magnitude, so a negative value means
    the caller computed it wrong, and quietly propagating it would
    produce a plausible-looking ratio with an inverted sign.
    """
    if not math.isfinite(net_profit):
        raise AnalyticsError(f"net_profit must be finite, got {net_profit!r}")
    if not math.isfinite(max_drawdown):
        raise AnalyticsError(f"max_drawdown must be finite, got {max_drawdown!r}")
    if max_drawdown < 0.0:
        raise AnalyticsError(
            f"max_drawdown must be a non-negative magnitude, got {max_drawdown!r} -- "
            "a negative value indicates a miscomputed drawdown, and dividing by it "
            "would invert the sign of the returned ratio without any other symptom"
        )
    if max_drawdown == 0.0:
        return None
    return net_profit / max_drawdown


def max_stagnation_days(points: Sequence[tuple[datetime, float]]) -> float | None:
    """Longest stretch, in days, during which the balance series made no
    NEW high -- the time the account spent waiting to beat its own best
    level.

    `points` is `(timestamp, running_balance)` in chronological order.
    Returns `None` for a series of fewer than two points: a single
    observation spans no time, and reporting `0.0` there would be
    indistinguishable from a strategy that genuinely never stagnated.

    A NEW high is `value > peak`, strictly. A series sitting exactly AT
    its peak is therefore counted as stagnating, and that is the
    intended reading rather than an off-by-one: the metric answers "how
    long since the account last made progress", and re-touching an old
    high is not progress. It is also the conservative direction -- this
    number exists to help decide whether a strategy deserves capital, so
    over-reporting stagnation is the safe way to be wrong.

    THE TRAILING STRETCH COUNTS. If the series ends below its peak, the
    span from that peak to the LAST point is a stagnation candidate like
    any other. Omitting it would let a strategy that is still underwater
    on its final bar report the stagnation it had already recovered from
    instead of the one it is currently in -- understating exactly the
    case the operator most needs to see.

    Raises `AnalyticsError` on a non-finite balance, and on a timestamp
    that moves backwards (equal timestamps are fine -- several deals
    routinely share one -- but a decreasing one means the caller passed
    an unordered series, and sorting it here would hide that).

    The non-finite refusal is worded as a PROPERTY rather than a case
    list, deliberately: two earlier revisions of this docstring each
    enumerated the damage and each enumeration was falsified by a case
    it had missed. What is actually true is that a non-finite level
    corrupts the result through at least one of three channels --

    - it can BECOME the running peak, either by satisfying `value >
      peak` (`+inf`) or through the `peak_value is None` arm that index
      0 always takes, whatever the value;
    - once it is the peak it can FREEZE it permanently, because every
      comparison against NaN is false, so nothing later ever registers
      as a new high;
    - and even when the comparison merely SKIPS it, the point still
      advances `previous_time`, so a non-finite level at the END of the
      series stretches the trailing span out to its timestamp.

    -- and which channel applies depends on both the value and its
    position. Rather than claim a complete taxonomy again, this function
    refuses every non-finite level and lets the caller see which index
    was bad. The tests pin one worked example per channel.
    """
    if len(points) < 2:
        return None

    _refuse_mixed_awareness([timestamp for timestamp, _ in points], label="points")

    peak_value: float | None = None
    peak_time: datetime | None = None
    previous_time: datetime | None = None
    longest = 0.0

    for index, (timestamp, value) in enumerate(points):
        if not math.isfinite(value):
            raise AnalyticsError(
                f"balance at index {index} must be finite, got {value!r} -- such a "
                "level can seed or become the running peak, can freeze it "
                "permanently, or can be skipped while still advancing the trailing "
                "bound; every one of those produces a stagnation span with no "
                "visible symptom"
            )
        if previous_time is not None and timestamp < previous_time:
            raise AnalyticsError(
                f"points must be chronologically ordered: index {index} has "
                f"{timestamp.isoformat()} after {previous_time.isoformat()}"
            )
        previous_time = timestamp

        if peak_value is None or value > peak_value:
            if peak_time is not None:
                longest = max(longest, (timestamp - peak_time).total_seconds())
            peak_value = value
            peak_time = timestamp

    # The trailing stretch: the series ended without beating `peak_time`'s
    # level, so the wait is still open at the last observation.
    if peak_time is not None and previous_time is not None:
        longest = max(longest, (previous_time - peak_time).total_seconds())

    return longest / _SECONDS_PER_DAY


@dataclass(frozen=True, slots=True)
class PerformanceSummary:
    """The complete operator-facing metric set for one backtest.

    Every `| None` field is `None` only where its value is genuinely not
    measurable from the run -- an undefined ratio, an empty trade set --
    never as a stand-in for zero. `deal_count` is separately `| None`
    because a tester report is not required to carry a `Total Deals:`
    label (`rtb.tester.report.BacktestMetrics.total_deals`).

    `trade_count` and `deal_count` are DIFFERENT MT5 concepts and are
    both reported on purpose: one round-trip trade produces two deal
    rows, so a strategy opening two legs per signal shows four deals per
    decision. Reading a deal count as a decision count is how a
    9-decisions-per-year strategy reads as 36 events.

    `win_rate_percent` carries its unit IN THE NAME, and that is not
    decoration: the pre-existing `DealAnalytics.win_rate` on this same
    package's public surface is a FRACTION (`0.5`), while this one is a
    PERCENT (`50.0`). Both are re-exported from `rtb.analytics`, so two
    identically-named fields differing by a factor of 100 would sooner
    or later be formatted with the wrong one and print `5000%`. The
    older field cannot be renamed without breaking its persisted
    `analytics_json` consumers, so the new one is the one that spells
    itself out.

    `first_trade_at`/`last_trade_at` and
    `balance_series_starts_at`/`balance_series_ends_at` are likewise
    kept apart, and for the same class of reason. An MT5 deal series
    opens with a `type='balance'` deposit row at the test's start date,
    which is NOT a trade — so the two ranges differ by however long the
    strategy waited before its first entry, and for a selective strategy
    that is months. The balance range cannot simply start at the first
    trade either: `max_stagnation_days()` needs the opening level as its
    running-peak seed, exactly as `deals._max_drawdown(opening_balance=)`
    documents. Both are therefore reported, and the trade range is
    `None` unless the caller supplies real trade timestamps rather than
    being silently backfilled from the deposit row.
    """

    net_profit: float
    gross_profit: float
    gross_loss: float
    profit_factor: float | None
    return_to_max_drawdown: float | None
    trade_count: int
    deal_count: int | None
    max_drawdown: float
    max_drawdown_percent: float | None
    max_stagnation_days: float | None
    expected_payoff: float
    win_rate_percent: float | None
    average_win: float | None
    average_loss: float | None
    final_balance: float | None
    first_trade_at: datetime | None
    last_trade_at: datetime | None
    balance_series_starts_at: datetime | None
    balance_series_ends_at: datetime | None


def summarize_performance(
    *,
    net_profit: float,
    gross_profit: float,
    gross_loss: float,
    profit_factor: float | None,
    expected_payoff: float,
    trade_count: int,
    deal_count: int | None,
    max_drawdown: float,
    max_drawdown_percent: float | None,
    closing_profits: Sequence[float],
    balance_points: Sequence[tuple[datetime, float]],
    trade_times: Sequence[datetime] | None = None,
) -> PerformanceSummary:
    """Assemble the operator's metric table from already-extracted
    primitives.

    `closing_profits` is the realised result of each CLOSING deal, one
    entry per round-trip trade; `balance_points` is the running balance
    series as `(timestamp, balance)` in chronological order, including
    any opening balance-type row. The caller extracts both from whichever
    model it holds -- see this module's docstring for why that
    extraction is not done here.

    `trade_times` is the timestamps of the actual TRADE deals, and it is
    optional because only the caller can tell which rows those are: a
    `(timestamp, balance)` pair carries nothing that distinguishes an
    opening deposit from a fill. Omit it and `first_trade_at`/
    `last_trade_at` are `None` -- deliberately, rather than falling back
    to `balance_points`' endpoints, which would report the deposit date
    as the first trade and overstate the traded range by however long
    the strategy waited to enter.

    Zero-profit closings are counted in neither `average_win` nor
    `average_loss`, and are counted in the `win_rate_percent`
    DENOMINATOR. A scratch trade is a real trade that did not win, so
    folding it into the wins would flatter the rate and dropping it from
    the denominator would flatter it further.

    A NON-EMPTY `closing_profits` whose length disagrees with
    `trade_count` is refused. The two come from different parts of a
    tester report -- the summary grid and the deals table -- and a
    disagreement means one of them was extracted wrongly, which would
    otherwise surface as a table reading "18 trades, 50% win rate" where
    the rate was computed over four samples. An EMPTY `closing_profits`
    is still accepted for any `trade_count`: that is the caller saying
    it did not extract per-trade results, and the derived trade
    statistics come back `None` accordingly rather than being quietly
    computed over nothing.
    """
    if not math.isfinite(expected_payoff):
        raise AnalyticsError(f"expected_payoff must be finite, got {expected_payoff!r}")
    for label, value in (
        ("net_profit", net_profit),
        ("gross_profit", gross_profit),
        ("gross_loss", gross_loss),
    ):
        if not math.isfinite(value):
            raise AnalyticsError(f"{label} must be finite, got {value!r}")
    # Carried through onto the frozen summary verbatim, and both are
    # QUOTIENTS produced upstream (`gross_profit / abs(gross_loss)`,
    # `max_dd / peak`), so a degenerate divide there reaches the operator
    # table unflagged unless it is caught here. `None` is legitimate --
    # it is how the upstream reports an undefined quotient -- but a
    # non-finite float is not.
    for label, optional in (
        ("profit_factor", profit_factor),
        ("max_drawdown_percent", max_drawdown_percent),
    ):
        if optional is not None and not math.isfinite(optional):
            raise AnalyticsError(
                f"{label} must be finite or None, got {optional!r} -- None is how an "
                "undefined quotient is reported; a non-finite float is a miscomputed one"
            )
    if closing_profits and len(closing_profits) != trade_count:
        raise AnalyticsError(
            f"closing_profits has {len(closing_profits)} entries but trade_count is "
            f"{trade_count} -- one entry per round-trip trade is the stated contract, "
            "and a disagreement means one of the two was extracted wrongly"
        )
    for index, profit in enumerate(closing_profits):
        if not math.isfinite(profit):
            raise AnalyticsError(
                f"closing_profits[{index}] must be finite, got {profit!r}"
            )
    # `first_trade_at`/`last_trade_at` are read positionally, so an
    # unordered sequence would silently produce an inverted traded range.
    # Refused rather than sorted, on the same ground `max_stagnation_days()`
    # refuses an unordered `balance_points`: sorting here would hide that
    # the caller extracted the timestamps in ticket order.
    if trade_times is not None:
        _refuse_mixed_awareness(trade_times, label="trade_times")
        for index in range(1, len(trade_times)):
            if trade_times[index] < trade_times[index - 1]:
                raise AnalyticsError(
                    f"trade_times must be chronologically ordered: index {index} "
                    f"has {trade_times[index].isoformat()} before the preceding "
                    f"{trade_times[index - 1].isoformat()}"
                )

    wins = [profit for profit in closing_profits if profit > 0.0]
    losses = [profit for profit in closing_profits if profit < 0.0]

    win_rate_percent = (
        (100.0 * len(wins) / len(closing_profits)) if closing_profits else None
    )
    average_win = (sum(wins) / len(wins)) if wins else None
    average_loss = (sum(losses) / len(losses)) if losses else None

    return PerformanceSummary(
        net_profit=net_profit,
        gross_profit=gross_profit,
        gross_loss=gross_loss,
        profit_factor=profit_factor,
        return_to_max_drawdown=return_to_max_drawdown(
            net_profit=net_profit, max_drawdown=max_drawdown
        ),
        trade_count=trade_count,
        deal_count=deal_count,
        max_drawdown=max_drawdown,
        max_drawdown_percent=max_drawdown_percent,
        max_stagnation_days=max_stagnation_days(balance_points),
        expected_payoff=expected_payoff,
        win_rate_percent=win_rate_percent,
        average_win=average_win,
        average_loss=average_loss,
        final_balance=balance_points[-1][1] if balance_points else None,
        first_trade_at=trade_times[0] if trade_times else None,
        last_trade_at=trade_times[-1] if trade_times else None,
        balance_series_starts_at=balance_points[0][0] if balance_points else None,
        balance_series_ends_at=balance_points[-1][0] if balance_points else None,
    )
