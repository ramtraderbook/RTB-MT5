"""Shared pure net-slice statistics and value types for native report consumers.

Reporting and read-only API projections use these same calculations; importing
this module never loads reporting, tester, or any execution surface.
"""
from __future__ import annotations

import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class PairedTrade:
    """One round-trip position, entry matched to exit.

    `net` is the WHOLE cost of the round trip -- the exit's realised
    profit plus BOTH legs' commission and swap. An operator comparing
    this against the tester's own `profit` column will see a different
    number, and the difference is exactly the costs MT5 reports on
    separate rows. Reporting gross where the operator expects net is how
    a strategy that loses money on commission reads as breakeven.

    `hold_days` is ELAPSED calendar time between the two fills, not bar
    count and not session time. That is the only span derivable from a
    tester report's deal rows, and it is the span the orphan rule below
    is defined against.
    """

    number: int
    side: str
    entry_time: datetime
    exit_time: datetime
    hold_days: float
    volume: float
    entry_price: float
    exit_price: float
    gross: float
    commission: float
    swap: float
    net: float
    balance_after: float | None
    is_orphan: bool = False
    attribution_basis: str = "unavailable"


@dataclass(frozen=True, slots=True)
class TradeExtremes:
    """Tail and streak statistics -- the facts an average hides.

    `payoff_ratio` is average win over the MAGNITUDE of average loss, and
    `breakeven_win_rate_percent` is the hit rate that ratio needs to
    break even (`1 / (1 + payoff)`). The pair is reported together
    because neither is interpretable alone: a payoff of 0.43 is not
    "bad", it is a requirement to win 70% of the time, and the gap
    between that requirement and the actual hit rate IS the expectancy.

    EVERYTHING IN THIS TYPE IS COMPUTED ON NET, and that is a correction
    rather than a preference. Net means the round trip's true result --
    realised profit plus BOTH legs' commission and swap -- while
    `PerformanceSummary.average_win`/`average_loss`/`win_rate_percent`
    are derived from each closing deal's GROSS profit column, because
    that is what an MT5 summary grid reports.

    The two bases give different answers, and mixing them produces a
    comparison that looks rigorous and is not: on the run this package
    was built against, the net payoff of 0.428 demands a 70.0% hit rate
    while the GROSS hit rate is 61.8% and the NET one is 58.2%. Quoting
    the net requirement against the gross achievement (which the approved
    report this package reproduces did) understates the gap. So
    `net_win_rate_percent` is carried here explicitly: it is the figure
    `breakeven_win_rate_percent` must be compared against, and the
    summary's gross rate stays in the metric table under its own name.
    """

    largest_win: float | None
    largest_loss: float | None
    max_win_streak: int
    max_loss_streak: int
    median_hold_days: float | None
    average_hold_days: float | None
    average_net_win: float | None
    average_net_loss: float | None
    net_win_rate_percent: float | None
    payoff_ratio: float | None
    breakeven_win_rate_percent: float | None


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
