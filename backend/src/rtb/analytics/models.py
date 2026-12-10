"""Frozen, JSON-serializable dataclasses for `rtb.analytics` (task
4.6).

Every dataclass here exposes `to_dict()` with a FIXED key order
(design decision "fixed to_dict() key order") -- the same input always
produces the same `dict`, and therefore the same `json.dumps()` output
when serialized with `separators=(",", ":")` and no `sort_keys`
(sorting would be redundant work; the order is already fixed by
`to_dict()`'s own code, not by post-hoc sorting).
"""

from __future__ import annotations

import json
from dataclasses import dataclass

__all__ = ["DealAnalytics", "MonthlyMetrics", "PairingResult", "Trade"]


@dataclass(frozen=True, slots=True)
class Trade:
    """One paired entry/exit trade slice produced by
    `rtb.analytics.pairing.pair_deals()`. A single closing deal that
    spans multiple opening deals (or vice versa, via partial closes)
    produces one `Trade` per matched entry/exit slice, each with
    prorated cost/profit shares (design decision "slice = one trade
    ..., pro-rated costs, duration seconds")."""

    symbol: str
    side: str  # "long" | "short" -- derived from the entry deal's type.
    entry_deal_ticket: int
    exit_deal_ticket: int
    entry_time: str
    exit_time: str
    volume: float
    entry_price: float
    exit_price: float
    profit: float
    commission: float
    swap: float
    duration_seconds: float
    attribution_basis: str = "unavailable"

    def to_dict(self) -> dict[str, object]:
        return {
            "symbol": self.symbol,
            "side": self.side,
            "entry_deal_ticket": self.entry_deal_ticket,
            "exit_deal_ticket": self.exit_deal_ticket,
            "entry_time": self.entry_time,
            "exit_time": self.exit_time,
            "volume": self.volume,
            "entry_price": self.entry_price,
            "exit_price": self.exit_price,
            "profit": self.profit,
            "commission": self.commission,
            "swap": self.swap,
            "duration_seconds": self.duration_seconds,
            "attribution_basis": self.attribution_basis,
        }


@dataclass(frozen=True, slots=True)
class PairingResult:
    """Outcome of `pair_deals()` over one backtest run's deals.

    `pairing_ok=False` means at least one deal could not be paired
    unambiguously (spec `deal-analytics`, requirement "Trade-Level
    Metrics Require Entry/Exit Pairing With a Defined Fallback") --
    callers MUST treat `trades` as a partial, degraded result in that
    case, never as the full trade-level truth."""

    trades: tuple[Trade, ...]
    pairing_ok: bool
    ambiguous_deal_count: int

    @property
    def attribution_basis(self) -> str:
        bases = {trade.attribution_basis for trade in self.trades}
        if not bases:
            return "unavailable"
        return next(iter(bases)) if len(bases) == 1 else "mixed"

    def to_dict(self) -> dict[str, object]:
        return {
            "attribution_basis": self.attribution_basis,
            "trades": [trade.to_dict() for trade in self.trades],
            "pairing_ok": self.pairing_ok,
            "ambiguous_deal_count": self.ambiguous_deal_count,
        }


@dataclass(frozen=True, slots=True)
class MonthlyMetrics:
    """One calendar-month slice of the chronological monthly
    breakdown (design decision "chronological monthly breakdown")."""

    month: str  # "YYYY-MM"
    net_profit: float
    trade_count: int

    def to_dict(self) -> dict[str, object]:
        return {
            "month": self.month,
            "net_profit": self.net_profit,
            "trade_count": self.trade_count,
        }


@dataclass(frozen=True, slots=True)
class DealAnalytics:
    """The full deterministic metric set produced by
    `compute_deal_analytics()` (spec `deal-analytics`, requirement
    "Analytics Cover Net Profit, Risk, Trade, and Timing Metrics").

    `profit_factor` and `max_drawdown_percent` are `None` when their
    denominator would be zero (no losing trades / zero peak balance)
    -- an explicit `None`, never a silently substituted `0.0` or
    `inf`. `avg_trade_duration_seconds` and
    `median_trade_duration_seconds` are `None` when `pairing_ok` is
    `False` or there are no paired trades -- the degraded-fallback
    signal (spec requirement "flagged degraded, falls back to per-deal
    stats").
    """

    net_profit: float
    gross_profit: float
    gross_loss: float
    profit_factor: float | None
    max_drawdown: float
    max_drawdown_percent: float | None
    trade_count: int
    win_rate: float
    avg_trade_duration_seconds: float | None
    median_trade_duration_seconds: float | None
    total_commission: float
    total_swap: float
    long_count: int
    short_count: int
    long_profit: float
    short_profit: float
    monthly_breakdown: tuple[MonthlyMetrics, ...]
    pairing_ok: bool
    ambiguous_deal_count: int
    trades: tuple[Trade, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "net_profit": self.net_profit,
            "gross_profit": self.gross_profit,
            "gross_loss": self.gross_loss,
            "profit_factor": self.profit_factor,
            "max_drawdown": self.max_drawdown,
            "max_drawdown_percent": self.max_drawdown_percent,
            "trade_count": self.trade_count,
            "win_rate": self.win_rate,
            "avg_trade_duration_seconds": self.avg_trade_duration_seconds,
            "median_trade_duration_seconds": self.median_trade_duration_seconds,
            "total_commission": self.total_commission,
            "total_swap": self.total_swap,
            "long_count": self.long_count,
            "short_count": self.short_count,
            "long_profit": self.long_profit,
            "short_profit": self.short_profit,
            "monthly_breakdown": [month.to_dict() for month in self.monthly_breakdown],
            "pairing_ok": self.pairing_ok,
            "ambiguous_deal_count": self.ambiguous_deal_count,
            "trades": [trade.to_dict() for trade in self.trades],
        }

    def to_json(self) -> str:
        """Compact, deterministic JSON serialization -- same input
        always produces byte-identical output (spec `deal-analytics`,
        requirement "Analytics Are Deterministic Given the Same Stored
        Deals")."""
        return json.dumps(self.to_dict(), separators=(",", ":"))
