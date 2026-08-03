"""The derived reading of one backtest: breakdowns, distribution, tails.

Everything here is a PURE function of already-extracted values. Nothing
in this module reads a file, consults a clock, or recomputes a metric
`rtb.tester.performance.summarize_backtest_report()` already owns -- the
operator metric table is carried through verbatim and only the
per-trade groupings, which no existing module produces, are derived.

## Empty buckets are carried, not dropped

Every categorical axis emits a bucket for each value in its DOMAIN, not
only for values the data happens to contain. A year with no trades, a
weekday the strategy never opened on, a hold band nothing fell into: all
present and flagged `is_empty`. The reason generalises the encargo's own
rule about years -- omitting an empty bucket redraws the axis around the
data and suggests a continuous series that does not exist. On the run
that motivated this package, the single most informative cell in the
whole report is a year containing zero trades, because an orphan
position had the account blocked for all of it.
"""

from __future__ import annotations

import statistics
from collections.abc import Sequence

from rtb.analytics.performance import PerformanceSummary
from rtb.reporting.models import (
    AnalysisBucket,
    BacktestAnalysis,
    HistogramBin,
    IntegrityReport,
    MonthCell,
    PairedTrade,
    RunIdentity,
    TradeExtremes,
)

__all__ = [
    "DURATION_BANDS",
    "WEEKDAY_KEYS",
    "assemble_analysis",
    "breakeven_win_rate_percent",
    "build_histogram",
    "payoff_ratio",
]

WEEKDAY_KEYS: tuple[str, ...] = ("0", "1", "2", "3", "4", "5", "6")
"""Monday..Sunday, `datetime.weekday()`'s own numbering.

All SEVEN are in the domain, including the weekend pair. An FX week has
no Saturday session, so those two buckets are normally empty -- and that
is worth SEEING rather than assuming: a trade timestamped on a Sunday is
either a broker whose week opens early or a timestamp bug, and an axis
that only draws weekdays can never show either.
"""

DURATION_BANDS: tuple[tuple[str, float, float], ...] = (
    ("<=1d", 0.0, 1.0),
    ("1-2d", 1.0, 2.0),
    ("2-3d", 2.0, 3.0),
    ("3-5d", 3.0, 5.0),
    ("5-10d", 5.0, 10.0),
    ("10-30d", 10.0, 30.0),
    (">30d", 30.0, float("inf")),
)
"""Hold bands, half-open as `(lower, upper]` except the first.

Fixed rather than derived from the data, deliberately: a band set
recomputed per run would make two runs of the same strategy
incomparable, which defeats the reason this breakdown exists. The upper
bands are wide because they are where a mean-reversion rule's failures
live -- the encargo calls this the most informative reading in the
report, and it is: everything closing inside the week wins, everything
that stretches past it loses.
"""


def _band_of(hold_days: float) -> str:
    for key, lower, upper in DURATION_BANDS:
        if hold_days <= upper and (hold_days > lower or lower == 0.0):
            return key
    return DURATION_BANDS[-1][0]


def _bucket(
    key: str, label: str, trades: Sequence[PairedTrade], *, empty_allowed: bool = True
) -> AnalysisBucket:
    return AnalysisBucket(
        key=key,
        label=label,
        net=sum(trade.net for trade in trades),
        trade_count=len(trades),
        win_count=sum(1 for trade in trades if trade.net > 0.0),
        is_empty=empty_allowed and not trades,
    )


def _group(
    trades: Sequence[PairedTrade],
    domain: Sequence[tuple[str, str]],
    key_of,
) -> tuple[AnalysisBucket, ...]:
    grouped: dict[str, list[PairedTrade]] = {key: [] for key, _ in domain}
    for trade in trades:
        grouped.setdefault(key_of(trade), []).append(trade)
    return tuple(_bucket(key, label, grouped.get(key, [])) for key, label in domain)


def payoff_ratio(average_win: float | None, average_loss: float | None) -> float | None:
    """Average win over the MAGNITUDE of the average loss.

    `None` unless both sides exist and the loss side is non-zero: a run
    with no losing trade has no payoff ratio, and reporting `inf` would
    put it at the top of any ranking. Same explicit-`None`-over-a-fake-
    number discipline `return_to_max_drawdown()` already applies.
    """
    if average_win is None or average_loss is None:
        return None
    magnitude = abs(average_loss)
    if magnitude == 0.0:
        return None
    return average_win / magnitude


def breakeven_win_rate_percent(ratio: float | None) -> float | None:
    """The hit rate a strategy with this payoff ratio needs to break
    even: `1 / (1 + ratio)`, as a percentage.

    Reported next to the ACTUAL hit rate because neither number means
    anything alone. A payoff of 0.428 is not "poor" in the abstract -- it
    is a standing requirement to win 70.0% of the time, and the gap
    between that requirement and the measured rate IS the expectancy,
    expressed in a unit an operator can act on.
    """
    if ratio is None or ratio <= -1.0:
        return None
    return 100.0 / (1.0 + ratio)


def build_histogram(nets: Sequence[float], bins: int = 14) -> tuple[HistogramBin, ...]:
    """Equal-width bins over the observed net results.

    THE DEGENERATE CASE IS THE POINT. When every trade returns the same
    net -- including the single-trade case -- the range is zero and an
    equal-width binning divides by it. Rather than widening the range by
    an arbitrary epsilon (which invents a spread that does not exist) or
    returning nothing (which hides real data), this emits ONE bin holding
    every observation, whose `low` and `high` are that shared value. The
    chart then draws a single column, which is exactly what the data is.
    """
    if not nets:
        return ()
    if bins < 1:
        raise ValueError(f"bins must be >= 1, got {bins!r}")
    low = min(nets)
    high = max(nets)
    if high == low:
        return (HistogramBin(low=low, high=high, count=len(nets)),)

    width = (high - low) / bins
    counts = [0] * bins
    for value in nets:
        index = int((value - low) / width)
        # The maximum lands exactly on the upper edge and would index
        # one past the last bin; clamped rather than special-cased so a
        # float that overshoots by one ulp is handled by the same line.
        counts[min(index, bins - 1)] += 1
    return tuple(
        HistogramBin(low=low + width * index, high=low + width * (index + 1), count=count)
        for index, count in enumerate(counts)
    )


def _streaks(nets: Sequence[float]) -> tuple[int, int]:
    """Longest runs of consecutive wins and of consecutive losses.

    A ZERO-net trade breaks both streaks and starts neither. A scratch
    trade is a real trade that neither won nor lost, so counting it into
    either run would overstate that run's length by an event that did not
    happen.
    """
    best_wins = best_losses = current_wins = current_losses = 0
    for net in nets:
        if net > 0.0:
            current_wins += 1
            current_losses = 0
        elif net < 0.0:
            current_losses += 1
            current_wins = 0
        else:
            current_wins = current_losses = 0
        best_wins = max(best_wins, current_wins)
        best_losses = max(best_losses, current_losses)
    return best_wins, best_losses


def _extremes(trades: Sequence[PairedTrade]) -> TradeExtremes:
    """Tail, streak and payoff statistics, all computed on NET.

    Net -- profit plus both legs' commission and swap -- rather than the
    gross closing profit `PerformanceSummary` uses. See
    `TradeExtremes`'s own docstring for why the distinction is
    load-bearing: a breakeven rate derived from net payoff has to be
    compared against a net hit rate, and quoting it against the gross one
    understates the gap the whole comparison exists to expose.

    A zero-net trade is counted in neither `wins` nor `losses` and IS
    counted in the `net_win_rate_percent` denominator, matching
    `summarize_performance()`'s own rule: a scratch trade is a real trade
    that did not win.
    """
    nets = [trade.net for trade in trades]
    holds = [trade.hold_days for trade in trades]
    wins = [net for net in nets if net > 0.0]
    losses = [net for net in nets if net < 0.0]
    max_win_streak, max_loss_streak = _streaks(nets)
    average_win = statistics.fmean(wins) if wins else None
    average_loss = statistics.fmean(losses) if losses else None
    ratio = payoff_ratio(average_win, average_loss)
    return TradeExtremes(
        largest_win=max(wins) if wins else None,
        largest_loss=min(losses) if losses else None,
        max_win_streak=max_win_streak,
        max_loss_streak=max_loss_streak,
        median_hold_days=statistics.median(holds) if holds else None,
        average_hold_days=statistics.fmean(holds) if holds else None,
        average_net_win=average_win,
        average_net_loss=average_loss,
        net_win_rate_percent=(100.0 * len(wins) / len(nets)) if nets else None,
        payoff_ratio=ratio,
        breakeven_win_rate_percent=breakeven_win_rate_percent(ratio),
    )


def _years_covered(
    trades: Sequence[PairedTrade], identity: RunIdentity
) -> tuple[int, ...]:
    """Every calendar year the report should show a row for.

    Spans the MEASURED window when one is available, so a year the
    strategy sat out entirely still appears. Falling back to the traded
    years alone would delete exactly the evidence the empty-bucket rule
    exists to preserve.

    THE MEASURED WINDOW, not the campaign's in-sample span. Seeding this
    axis from the train window made an out-of-sample report draw seven
    years of "empty" buckets for years that run never covered -- turning
    a rule that exists to prevent a false impression of continuity into
    the thing creating one.
    """
    years: set[int] = set()
    for bound in (
        identity.window_from or identity.in_sample_from,
        identity.window_to or identity.in_sample_to,
    ):
        if bound and len(bound) >= 4 and bound[:4].isdigit():
            years.add(int(bound[:4]))
    for trade in trades:
        years.add(trade.entry_time.year)
        years.add(trade.exit_time.year)
    if not years:
        return ()
    return tuple(range(min(years), max(years) + 1))


def assemble_analysis(
    *,
    identity: RunIdentity,
    summary: PerformanceSummary,
    trades: Sequence[PairedTrade],
    balance_curve: Sequence[tuple[object, float, float]],
    integrity: IntegrityReport,
) -> BacktestAnalysis:
    """Assemble every derived reading into one value.

    `summary` is carried through UNCHANGED. No field of it is recomputed
    here, and that is a rule rather than an accident: that module owns
    the MT5 extraction conventions (which rows are trades, which realise
    a result, where the balance series begins), and a second derivation
    in this package would drift from it silently -- producing a report
    whose headline table disagrees with its own trade list.
    """
    years = _years_covered(trades, identity)

    by_year = _group(
        trades,
        tuple((str(year), str(year)) for year in years),
        lambda trade: str(trade.entry_time.year),
    )
    by_weekday = _group(
        trades,
        tuple((key, key) for key in WEEKDAY_KEYS),
        lambda trade: str(trade.entry_time.weekday()),
    )
    by_duration = _group(
        trades,
        tuple((key, key) for key, _, _ in DURATION_BANDS),
        lambda trade: _band_of(trade.hold_days),
    )
    by_side = _group(
        trades,
        (("long", "long"), ("short", "short")),
        lambda trade: trade.side,
    )

    monthly_index: dict[tuple[int, int], list[PairedTrade]] = {}
    for trade in trades:
        monthly_index.setdefault(
            (trade.entry_time.year, trade.entry_time.month), []
        ).append(trade)
    monthly = tuple(
        MonthCell(
            year=year,
            month=month,
            net=sum(trade.net for trade in bucket),
            trade_count=len(bucket),
            win_count=sum(1 for trade in bucket if trade.net > 0.0),
        )
        for (year, month), bucket in sorted(monthly_index.items())
    )

    return BacktestAnalysis(
        identity=identity,
        summary=summary,
        trades=tuple(trades),
        balance_curve=tuple(balance_curve),  # type: ignore[arg-type]
        by_year=by_year,
        by_weekday=by_weekday,
        by_duration=by_duration,
        by_side=by_side,
        monthly=monthly,
        years_covered=years,
        histogram=build_histogram([trade.net for trade in trades]),
        extremes=_extremes(trades),
        integrity=integrity,
    )
