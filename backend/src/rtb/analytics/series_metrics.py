"""Descriptive metrics for an ordered net trade P&L series.

SQN is sqrt(n) times the mean divided by the sample standard deviation;
unlike SQX, n is not capped. Stability uses the initial balance and every
subsequent balance as points in a linear regression against trade index.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass

from rtb.native_report_analysis import _streaks, payoff_ratio


@dataclass(frozen=True, slots=True)
class TradeMetrics:
    net_profit: float | None
    profit_factor: float | None
    win_rate_percent: float | None
    expectancy: float | None
    payout_ratio: float | None
    max_loss: float | None
    max_consecutive_losses: int | None
    stagnation_trades: int | None
    max_drawdown: float | None
    max_drawdown_percent: float | None
    sqn: float | None
    stability_r_squared: float | None


def trade_metrics(
    pnl: Sequence[float], *, starting_capital: float | None = None
) -> TradeMetrics:
    """Return metrics; undefined ratios and missing input are represented by None."""
    values = tuple(float(v) for v in pnl)
    if not all(math.isfinite(v) for v in values):
        raise ValueError("trade P&L must be finite")
    if starting_capital is not None and not math.isfinite(starting_capital):
        raise ValueError("starting capital must be finite")
    if not values:
        return TradeMetrics(*([None] * 12))
    wins = [v for v in values if v > 0]
    losses = [v for v in values if v < 0]
    average = statistics.fmean(values)
    sd = statistics.stdev(values) if len(values) > 1 else 0
    balance = peak = 0.0
    maximum_dd = 0.0
    maximum_dd_pct = 0.0
    pct_available = starting_capital is not None and starting_capital > 0
    stagnation = longest = 0
    curve = [0.0]
    for value in values:
        balance += value
        curve.append(balance)
        if balance > peak:
            peak = balance
            stagnation = 0
        else:
            stagnation += 1
            longest = max(longest, stagnation)
        dd = peak - balance
        maximum_dd = max(maximum_dd, dd)
        if pct_available:
            maximum_dd_pct = max(maximum_dd_pct, 100 * dd / (starting_capital + peak))
    mean_y = statistics.fmean(curve)
    mean_x = (len(curve) - 1) / 2
    ss_y = sum((y - mean_y) ** 2 for y in curve)
    ss_x = sum((i - mean_x) ** 2 for i in range(len(curve)))
    covariance = sum((i - mean_x) * (y - mean_y) for i, y in enumerate(curve))
    return TradeMetrics(
        net_profit=sum(values),
        profit_factor=sum(wins) / -sum(losses) if losses else None,
        win_rate_percent=100 * len(wins) / len(values),
        expectancy=average,
        payout_ratio=payoff_ratio(statistics.fmean(wins) if wins else None,
                                  statistics.fmean(losses) if losses else None),
        max_loss=min(losses) if losses else None,
        max_consecutive_losses=_streaks(values)[1],
        stagnation_trades=longest,
        max_drawdown=maximum_dd,
        max_drawdown_percent=maximum_dd_pct if pct_available else None,
        sqn=math.sqrt(len(values)) * average / sd if sd else None,
        stability_r_squared=covariance ** 2 / (ss_x * ss_y) if ss_y else None,
    )
