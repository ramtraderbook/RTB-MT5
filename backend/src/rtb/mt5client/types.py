"""Read-only dataclasses shared across the `mt5client` package.

Every type here is an immutable snapshot of data returned by a read-only
MT5 API call (`account_info`, `history_deals_get`, `symbols_get`, ...).
None of these types is constructed from, or feeds into, an order/trade
placement call — see spec `mt5-readonly-client`, requirement "No
Write/Trade Methods Exist".
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TerminalConnectionConfig:
    """Minimal input `MT5Connection` needs to attach to a terminal.

    `installed` mirrors the terminal registry's filesystem-presence flag
    (see design's "Registry paths" decision, implemented in PR3). Phase 2
    only needs `path` and `installed` — the full `TerminalConfig` model
    (id, mode, ...) is PR3 scope.
    """

    path: str | None
    installed: bool = True


@dataclass(frozen=True, slots=True)
class AccountInfo:
    """Read-only snapshot of the connected terminal's account state."""

    login: int
    balance: float
    equity: float
    margin: float
    margin_free: float
    currency: str
    leverage: int
    margin_mode: int


@dataclass(frozen=True, slots=True)
class DealRecord:
    """Read-only snapshot of one closed deal from account history."""

    ticket: int
    order: int
    time: float
    symbol: str
    type: int
    volume: float
    price: float
    profit: float


@dataclass(frozen=True, slots=True)
class OrderRecord:
    """Read-only snapshot of one historical order (already closed/canceled)."""

    ticket: int
    time_setup: float
    symbol: str
    type: int
    volume_initial: float
    price_open: float
    state: int


@dataclass(frozen=True, slots=True)
class SymbolInfo:
    """Read-only snapshot of one tradable symbol's static properties."""

    name: str
    bid: float
    ask: float
    point: float
    digits: int
    trade_mode: int


@dataclass(frozen=True, slots=True)
class TickInfo:
    """Read-only snapshot of a symbol's latest quote."""

    symbol: str
    time: float
    bid: float
    ask: float
    last: float
    volume: float


@dataclass(frozen=True, slots=True)
class RateBar:
    """Read-only snapshot of one OHLCV bar."""

    time: float
    open: float
    high: float
    low: float
    close: float
    tick_volume: int


@dataclass(frozen=True, slots=True)
class PositionInfo:
    """Read-only snapshot of one currently open position."""

    ticket: int
    symbol: str
    type: int
    volume: float
    price_open: float
    price_current: float
    profit: float


@dataclass(frozen=True, slots=True)
class OpenOrderInfo:
    """Read-only snapshot of one currently pending (not yet filled) order."""

    ticket: int
    symbol: str
    type: int
    volume_initial: float
    price_open: float
    state: int
