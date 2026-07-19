"""Deterministic deal analytics (task 4.7).

`compute_deal_analytics()` is a pure function over one backtest run's
already-loaded `deals` (from `DealRepository.list_for_backtest()` or
equivalent) -- no wall clock, no random seed, no dependency on
iteration/dict order (design decision "Determinism: pure functions, no
wall clock/random, kind='stable' sorts, fixed to_dict() key order,
double-run equality test"). It issues no SQL of its own.

Non-trade-level metrics (net profit, gross profit/loss, profit factor,
max drawdown, trade count, win rate, commission+swap totals,
long/short bias, monthly breakdown) are computed directly from the
per-deal rows and are ALWAYS available, regardless of pairing outcome
(spec `deal-analytics`, scenario "non-trade-level metrics ... still
computed normally"). Trade-level metrics (avg/median trade duration)
require successful FIFO pairing (`rtb.analytics.pairing.pair_deals()`)
and are `None` when `pairing_ok` is `False` -- the explicit degraded
fallback, never a silent guess.

`type='balance'` deals (deposits/withdrawals) are excluded from every
trading metric but ARE included in the max-drawdown calculation, which
reads the running `balance` column across ALL deals (design decision
"max DD from balance column").
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from rtb.analytics.models import DealAnalytics, MonthlyMetrics
from rtb.analytics.pairing import pair_deals
from rtb.storage.repositories import Deal

__all__ = ["compute_deal_analytics"]

# Pinned column order (design decision "DataFrame with pinned column
# order/dtypes, ordered by seq").
_DEAL_FRAME_COLUMNS = (
    "seq",
    "time_utc",
    "symbol",
    "type",
    "direction",
    "volume",
    "price",
    "commission",
    "swap",
    "profit",
    "balance",
)

_DEAL_FRAME_DTYPES: dict[str, str] = {
    "seq": "int64",
    "time_utc": "object",
    "symbol": "object",
    "type": "object",
    "direction": "object",
    "volume": "float64",
    "price": "float64",
    "commission": "float64",
    "swap": "float64",
    "profit": "float64",
    "balance": "float64",
}


def _deals_frame(deals: Sequence[Deal]) -> pd.DataFrame:
    """Fixed column order/dtype DataFrame view of `deals`, sorted by
    `seq` ascending with a stable sort -- document order, never
    `time_utc` alone (design decision "ordered by seq")."""
    rows = [
        {
            "seq": deal.seq,
            "time_utc": deal.time_utc,
            "symbol": deal.symbol,
            "type": deal.type,
            "direction": deal.direction,
            "volume": deal.volume,
            "price": deal.price,
            "commission": deal.commission,
            "swap": deal.swap,
            "profit": deal.profit,
            "balance": np.nan if deal.balance is None else deal.balance,
        }
        for deal in deals
    ]
    frame = pd.DataFrame(rows, columns=list(_DEAL_FRAME_COLUMNS))
    frame = frame.astype(_DEAL_FRAME_DTYPES)
    return frame.sort_values("seq", kind="stable").reset_index(drop=True)


def _max_drawdown(balance: pd.Series) -> tuple[float, float | None]:
    """Peak-to-trough decline of the running `balance` column across
    ALL deals, including `type='balance'` rows (design decision "max
    DD from balance column"). Returns `(max_drawdown,
    max_drawdown_percent)`; percent is `None` when the running peak at
    the point of maximum drawdown is zero -- division by zero avoided
    explicitly, never a silently substituted `0.0`."""
    values = balance.dropna().to_numpy(dtype=np.float64)
    if values.size == 0:
        return 0.0, None
    running_peak = np.maximum.accumulate(values)
    drawdown = running_peak - values
    max_dd_index = int(np.argmax(drawdown))
    max_dd = float(drawdown[max_dd_index])
    peak_at_max_dd = float(running_peak[max_dd_index])
    max_dd_pct = (max_dd / peak_at_max_dd * 100.0) if peak_at_max_dd != 0.0 else None
    return max_dd, max_dd_pct


def compute_deal_analytics(deals: Sequence[Deal]) -> DealAnalytics:
    """Deterministic analytics over `deals` (spec `deal-analytics`).

    Same `deals` content ALWAYS produces byte-identical
    `DealAnalytics.to_json()` output, regardless of the input
    iteration order (internally re-sorted by `seq`). `deals` is
    expected to be one strategy+magic backtest run's full, already
    stored/loaded deal set (e.g. from
    `DealRepository.list_for_backtest()`); this function issues no SQL
    of its own.
    """
    frame = _deals_frame(deals)
    max_dd, max_dd_pct = _max_drawdown(frame["balance"])

    trading = frame[frame["type"] != "balance"].reset_index(drop=True)

    profit = trading["profit"].to_numpy(dtype=np.float64)
    commission = trading["commission"].to_numpy(dtype=np.float64)
    swap = trading["swap"].to_numpy(dtype=np.float64)

    net_profit = float(profit.sum() + commission.sum() + swap.sum())
    gross_profit = float(profit[profit > 0].sum())
    gross_loss = float(profit[profit < 0].sum())
    profit_factor = (gross_profit / abs(gross_loss)) if gross_loss != 0.0 else None

    out_mask = trading["direction"] == "out"
    in_mask = trading["direction"] == "in"

    trade_count = int(out_mask.sum())
    wins = int((out_mask & (trading["profit"] > 0)).sum())
    win_rate = (wins / trade_count) if trade_count > 0 else 0.0

    # Long/short bias is derived directly from each deal's own `type`
    # (MT5 convention: a long is opened by "buy"/closed by "sell", a
    # short is opened by "sell"/closed by "buy") -- this never depends
    # on FIFO pairing succeeding, so it stays available even when
    # `pairing_ok` is `False`.
    long_count = int((in_mask & (trading["type"] == "buy")).sum())
    short_count = int((in_mask & (trading["type"] == "sell")).sum())
    long_profit = float(trading.loc[out_mask & (trading["type"] == "sell"), "profit"].sum())
    short_profit = float(trading.loc[out_mask & (trading["type"] == "buy"), "profit"].sum())

    total_commission = float(commission.sum())
    total_swap = float(swap.sum())

    pairing_result = pair_deals(deals)
    if pairing_result.pairing_ok and pairing_result.trades:
        durations = np.array(
            [trade.duration_seconds for trade in pairing_result.trades], dtype=np.float64
        )
        avg_duration: float | None = float(durations.mean())
        median_duration: float | None = float(np.median(durations))
    else:
        avg_duration = None
        median_duration = None

    monthly_frame = trading.copy()
    monthly_frame["month"] = monthly_frame["time_utc"].map(lambda value: value[:7])
    monthly_frame["net_contribution"] = (
        monthly_frame["profit"] + monthly_frame["commission"] + monthly_frame["swap"]
    )
    grouped = monthly_frame.groupby("month", sort=True).agg(
        net_profit=("net_contribution", "sum"),
        trade_count=("direction", lambda column: int((column == "out").sum())),
    )
    monthly_breakdown = tuple(
        MonthlyMetrics(
            month=str(month),
            net_profit=float(row["net_profit"]),
            trade_count=int(row["trade_count"]),
        )
        for month, row in grouped.iterrows()
    )

    return DealAnalytics(
        net_profit=net_profit,
        gross_profit=gross_profit,
        gross_loss=gross_loss,
        profit_factor=profit_factor,
        max_drawdown=max_dd,
        max_drawdown_percent=max_dd_pct,
        trade_count=trade_count,
        win_rate=win_rate,
        avg_trade_duration_seconds=avg_duration,
        median_trade_duration_seconds=median_duration,
        total_commission=total_commission,
        total_swap=total_swap,
        long_count=long_count,
        short_count=short_count,
        long_profit=long_profit,
        short_profit=short_profit,
        monthly_breakdown=monthly_breakdown,
        pairing_ok=pairing_result.pairing_ok,
        ambiguous_deal_count=pairing_result.ambiguous_deal_count,
        trades=pairing_result.trades,
    )
