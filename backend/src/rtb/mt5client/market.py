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
    "MarketDataUnavailableError",
    "get_rates",
    "get_symbol_info",
    "get_symbol_tick",
    "list_open_orders",
    "list_open_positions",
    "list_symbols",
]


class MarketDataUnavailableError(RuntimeError):
    """Raised when an MT5 market/positions/orders read returns `None` —
    the API's error signal — as distinct from an empty tuple, which is
    the genuine "no records" result.

    Mirrors `account.AccountInfoUnavailableError`: conflating an IPC/
    connection error (`None`) with "zero records" (`()`) would let a
    read-only snapshot silently report an empty market/positions view
    when the terminal link actually failed. Fail loud instead,
    consulting `last_error()`. Does NOT apply to `get_symbol_info` /
    `get_symbol_tick`, whose `None` return legitimately means "symbol
    not found", not an error."""


def _bar_field(bar: object, name: str) -> object:
    """Read one OHLCV field from a single rate row.

    `copy_rates_from_pos()` returns a numpy structured ndarray whose rows
    are `numpy.void` — string-indexable (`bar["time"]`) but NOT attribute-
    accessible (`bar.time` raises `AttributeError`). A dict row is also
    string-indexable, while a plain namedtuple-ish object is attribute-
    accessible only. Try index access first (covers dict AND numpy.void),
    then fall back to attribute access (namedtuple-ish / plain objects).

    Bugfix (`jd-fix-round-5`, FIX-4, trivial nit): when BOTH accesses
    fail (e.g. `bar` is `None`, or any row matching neither of the three
    supported shapes), the original index-access exception -- often the
    MORE diagnostic one (e.g. `numpy.void`'s own `ValueError` naming the
    missing structured field) -- used to be silently replaced by the
    fallback's bare `AttributeError`, which says only "no such
    attribute", not WHY. Re-raised here instead -- the exact SAME
    original exception OBJECT the index access itself failed with,
    chained with the attribute failure as its cause -- no diagnostic is
    lost. `ValueError` is deliberately kept in the caught set below: it
    is exactly what `numpy.void` raises for a missing structured field,
    and the fallback for the three valid row shapes still depends on it
    unchanged.

    Bugfix (`jd-fix-round-6`, R2-4): the first version of this
    re-raise called `type(index_exc)(msg)` to build a NEW exception of
    the same type with a folded-together message. That construction
    itself can raise `TypeError` for any exception type whose
    constructor is not a plain single-message shape (e.g. a
    multi-argument exception subclass) -- fragile precisely in the
    already-exceptional path this function exists to make MORE robust.
    Simplified to re-raise the ORIGINAL exception OBJECT unchanged
    (`raise index_exc from attribute_exc`): bulletproof regardless of
    the caught type's constructor shape, and preserves the real
    original message verbatim rather than a reconstructed one."""
    try:
        return bar[name]  # type: ignore[index]
    except (TypeError, KeyError, IndexError, ValueError) as index_exc:
        try:
            return getattr(bar, name)
        except AttributeError as attribute_exc:
            raise index_exc from attribute_exc


def list_symbols(connection: MT5Connection) -> list[str]:
    """Read the full tradable-symbol list. Read-only.

    Raises `MarketDataUnavailableError` if the API returns `None` (an
    error); an empty tuple (genuinely no symbols) returns `[]`."""
    raw = connection.api.symbols_get()
    if raw is None:
        code, message = connection.api.last_error()
        raise MarketDataUnavailableError(
            f"symbols_get() returned None (code={code}, message={message!r})"
        )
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
    """Read historical OHLCV bars for a symbol/timeframe. Read-only.

    Raises `MarketDataUnavailableError` if the API returns `None` (an
    error); an empty result (genuinely no bars) returns `[]`.

    Bugfix (`jd-fix-round-5`, FIX-5, trivial nit): a real `copy_rates_
    from_pos()` result is a numpy structured array, so `_bar_field()`
    yields numpy scalar types (`np.int64`/`np.float64`), not the native
    `float`/`int` `RateBar` declares (see `mt5client.types`). `RateBar`
    is a frozen dataclass -- it does not coerce -- so a numpy scalar
    would otherwise ride along silently; harmless today, but it would
    stringify oddly under `json.dumps(default=str)` (numpy scalar
    `repr`, not a plain number literal). Each field is coerced to its
    declared Python type here, at the single construction site, rather
    than widening `RateBar`'s own field types."""
    raw = connection.api.copy_rates_from_pos(symbol, timeframe, start_pos, count)
    if raw is None:
        code, message = connection.api.last_error()
        raise MarketDataUnavailableError(
            f"copy_rates_from_pos() returned None (code={code}, message={message!r})"
        )
    return [
        RateBar(
            time=float(_bar_field(bar, "time")),
            open=float(_bar_field(bar, "open")),
            high=float(_bar_field(bar, "high")),
            low=float(_bar_field(bar, "low")),
            close=float(_bar_field(bar, "close")),
            tick_volume=int(_bar_field(bar, "tick_volume")),
        )
        for bar in raw
    ]


def list_open_positions(connection: MT5Connection) -> list[PositionInfo]:
    """Read currently open positions. Read-only snapshot — there is no
    open/close/modify-position method anywhere in this client.

    Raises `MarketDataUnavailableError` if the API returns `None` (an
    error); an empty tuple (genuinely no open positions) returns `[]`."""
    raw = connection.api.positions_get()
    if raw is None:
        code, message = connection.api.last_error()
        raise MarketDataUnavailableError(
            f"positions_get() returned None (code={code}, message={message!r})"
        )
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
    client.

    Raises `MarketDataUnavailableError` if the API returns `None` (an
    error); an empty tuple (genuinely no pending orders) returns `[]`."""
    raw = connection.api.orders_get()
    if raw is None:
        code, message = connection.api.last_error()
        raise MarketDataUnavailableError(
            f"orders_get() returned None (code={code}, message={message!r})"
        )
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
