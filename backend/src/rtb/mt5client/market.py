"""Read-only market data + open positions/orders access.

Selectively adapted from `ariadng/metatrader-mcp-server` (MIT): only
`symbols_get()`, `symbol_info_tick()`, `copy_rates_from_pos()`,
`positions_get()`, `orders_get()` reads are ported. No trade/order-
mutation method exists here — there is no open/close/modify-position
function anywhere in this module.
"""

from __future__ import annotations

from rtb.mt5client.connection import MT5Connection
from rtb.mt5client.types import OpenOrderInfo, PositionInfo, RateBar, SymbolInfo, TickInfo

__all__ = [
    "get_rates",
    "get_symbol_info",
    "get_symbol_tick",
    "list_open_orders",
    "list_open_positions",
    "list_symbols",
]


def list_symbols(connection: MT5Connection) -> list[str]:
    """Read the full tradable-symbol list. Read-only."""
    raw = connection.api.symbols_get()
    if not raw:
        return []
    return [s.name for s in raw]


def get_symbol_info(connection: MT5Connection, symbol: str) -> SymbolInfo | None:
    """Read one symbol's static properties. Read-only."""
    raw = connection.api.symbol_info(symbol)
    if raw is None:
        return None
    return SymbolInfo(
        name=raw.name,
        bid=raw.bid,
        ask=raw.ask,
        point=raw.point,
        digits=raw.digits,
        trade_mode=raw.trade_mode,
    )


def get_symbol_tick(connection: MT5Connection, symbol: str) -> TickInfo | None:
    """Read a symbol's latest quote. Read-only."""
    raw = connection.api.symbol_info_tick(symbol)
    if raw is None:
        return None
    return TickInfo(
        symbol=symbol, time=raw.time, bid=raw.bid, ask=raw.ask, last=raw.last, volume=raw.volume
    )


def get_rates(
    connection: MT5Connection, symbol: str, timeframe: int, start_pos: int, count: int
) -> list[RateBar]:
    """Read historical OHLCV bars for a symbol/timeframe. Read-only."""
    raw = connection.api.copy_rates_from_pos(symbol, timeframe, start_pos, count)
    if raw is None:
        return []
    return [
        RateBar(
            time=bar["time"] if isinstance(bar, dict) else bar.time,
            open=bar["open"] if isinstance(bar, dict) else bar.open,
            high=bar["high"] if isinstance(bar, dict) else bar.high,
            low=bar["low"] if isinstance(bar, dict) else bar.low,
            close=bar["close"] if isinstance(bar, dict) else bar.close,
            tick_volume=bar["tick_volume"] if isinstance(bar, dict) else bar.tick_volume,
        )
        for bar in raw
    ]


def list_open_positions(connection: MT5Connection) -> list[PositionInfo]:
    """Read currently open positions. Read-only snapshot — there is no
    open/close/modify-position method anywhere in this client."""
    raw = connection.api.positions_get()
    if not raw:
        return []
    return [
        PositionInfo(
            ticket=p.ticket,
            symbol=p.symbol,
            type=p.type,
            volume=p.volume,
            price_open=p.price_open,
            price_current=p.price_current,
            profit=p.profit,
        )
        for p in raw
    ]


def list_open_orders(connection: MT5Connection) -> list[OpenOrderInfo]:
    """Read currently pending (not yet filled) orders. Read-only snapshot
    — there is no place/cancel/modify-order method anywhere in this
    client."""
    raw = connection.api.orders_get()
    if not raw:
        return []
    return [
        OpenOrderInfo(
            ticket=o.ticket,
            symbol=o.symbol,
            type=o.type,
            volume_initial=o.volume_initial,
            price_open=o.price_open,
            state=o.state,
        )
        for o in raw
    ]
