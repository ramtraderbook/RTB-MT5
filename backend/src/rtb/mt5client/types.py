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

    `timeout_ms` (change `phase-4c-real-terminal-compat`, PR3 — traced
    to incident Engram `rtb-mt5/terminal-isolation-process-kill`): a
    real-terminal cold-start `initialize()` call returned MT5 error
    -10005 (IPC timeout) using the underlying library's own short
    default. `MT5Connection.connect()` always passes this value as the
    `timeout` kwarg to `initialize()`. The default, 120 seconds, is
    deliberately generous for a cold start; callers with a faster
    terminal may configure a shorter value.

    `portable` (phase-4c review backlog, CONFIRMED-SEVERE fix —
    `connect()` previously hardcoded `portable=True` for every
    terminal, unconditionally) is passed through verbatim as the
    `portable` kwarg to `initialize()`. Defaults to `True` because a
    research terminal's cold start always runs in portable mode (the
    same convention `process.launch()`'s own `/portable` flag
    establishes for the tester runner). A standard/non-portable
    demo/real terminal (a genuinely non-portable install, distinct
    from the research terminal's own convention) may configure
    `portable=False`."""

    path: str | None
    installed: bool = True
    timeout_ms: int = 120_000
    portable: bool = True


@dataclass(frozen=True, slots=True)
class AccountInfo:
    """Read-only snapshot of the connected terminal's account state.

    `trade_mode` (change `phase-7-audit-tooling`, PR1) is the raw MT5
    `ACCOUNT_TRADE_MODE_*` integer -- read-only pass-through, no
    demo/real interpretation here. Interpreting it (0 -> demo, 2 ->
    real, anything else fail-closed) is `rtb.audit.runner.run_audit()`'s
    responsibility, not this read layer's."""

    login: int
    balance: float
    equity: float
    margin: float
    margin_free: float
    currency: str
    leverage: int
    margin_mode: int
    trade_mode: int


@dataclass(frozen=True, slots=True)
class DealRecord:
    """Read-only snapshot of one closed deal from account history.

    `entry`, `commission`, `swap`, `fee`, and `position_id` (change
    `phase-7-audit-tooling`, PR1, spec `mt5-readonly-client`) are
    additive provenance fields already present in the raw
    `history_deals_get()` payload but previously dropped by
    `get_deals()`'s mapping -- no new MT5 API call is introduced. No
    default values: construction fails closed if any raw field is
    missing rather than silently substituting a guessed value."""

    ticket: int
    order: int
    time: float
    symbol: str
    type: int
    volume: float
    price: float
    profit: float
    entry: int
    commission: float
    swap: float
    fee: float
    position_id: int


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
