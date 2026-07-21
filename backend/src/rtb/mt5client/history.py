"""Read-only deal/order history access.

Selectively adapted from `ariadng/metatrader-mcp-server` (MIT): only
`history_deals_get()` / `history_orders_get()` reads are ported. No
trade/order-mutation method exists here.
"""

from __future__ import annotations

from datetime import datetime

from rtb.mt5client.connection import MT5Connection
from rtb.mt5client.types import DealRecord, OrderRecord

__all__ = ["HistoryUnavailableError", "get_deals", "get_orders_history"]


class HistoryUnavailableError(RuntimeError):
    """Raised when an MT5 history read returns `None` — the API's
    error signal — as distinct from an empty tuple, which is the genuine
    "no records in range" result.

    Mirrors `account.AccountInfoUnavailableError`: conflating an IPC/
    connection error (`None`) with "zero records" (`()`) would let an
    audit tool silently report an empty history when the terminal link
    actually failed. Fail loud instead, consulting `last_error()`."""


def get_deals(
    connection: MT5Connection, date_from: datetime, date_to: datetime
) -> list[DealRecord]:
    """Read closed-deal history for a date range. Read-only.

    Maps the widened `entry`/`commission`/`swap`/`fee`/`position_id`
    fields (change `phase-7-audit-tooling`, PR1, spec
    `mt5-readonly-client`) from the SAME `history_deals_get()` payload
    already fetched below -- exactly one call per invocation, no new
    API surface.

    Raises `HistoryUnavailableError` if the API returns `None` (an
    error); an empty tuple (genuinely no deals in range) returns `[]`."""
    raw_deals = connection.api.history_deals_get(date_from, date_to)
    if raw_deals is None:
        code, message = connection.api.last_error()
        raise HistoryUnavailableError(
            f"history_deals_get() returned None (code={code}, message={message!r})"
        )
    if not raw_deals:
        return []
    return [
        DealRecord(
            ticket=d.ticket,
            order=d.order,
            time=d.time,
            symbol=d.symbol,
            type=d.type,
            volume=d.volume,
            price=d.price,
            profit=d.profit,
            entry=d.entry,
            commission=d.commission,
            swap=d.swap,
            fee=d.fee,
            position_id=d.position_id,
        )
        for d in raw_deals
    ]


def get_orders_history(
    connection: MT5Connection, date_from: datetime, date_to: datetime
) -> list[OrderRecord]:
    """Read historical (already closed/canceled) order records for a date
    range. Read-only.

    Raises `HistoryUnavailableError` if the API returns `None` (an
    error); an empty tuple (genuinely no orders in range) returns `[]`."""
    raw_orders = connection.api.history_orders_get(date_from, date_to)
    if raw_orders is None:
        code, message = connection.api.last_error()
        raise HistoryUnavailableError(
            f"history_orders_get() returned None (code={code}, message={message!r})"
        )
    if not raw_orders:
        return []
    return [
        OrderRecord(
            ticket=o.ticket,
            time_setup=o.time_setup,
            symbol=o.symbol,
            type=o.type,
            volume_initial=o.volume_initial,
            price_open=o.price_open,
            state=o.state,
        )
        for o in raw_orders
    ]
