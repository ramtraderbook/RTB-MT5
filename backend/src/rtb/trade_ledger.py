"""Read-only ledger projection from persisted deal rows."""
from __future__ import annotations

from itertools import groupby
from typing import Any

from rtb.analytics.pairing import pair_deals
from rtb.storage.repositories import DealRepository


def trade_ledger(conn: Any, backtest_id: int | None) -> dict[str, Any]:
    opening = None
    if backtest_id is not None:
        row = conn.execute(
            "SELECT opening_balance FROM backtest_openings WHERE backtest_id=?", (backtest_id,)
        ).fetchone()
        opening = row[0] if row is not None else None
    result: dict[str, Any] = {
        "status": "unavailable", "reason": "persisted deals are unavailable",
        "pairing": "fifo", "attribution_basis": "unavailable",
        "trade_attribution_bases": [], "initial_balance": opening, "trades": [],
        "clock": "broker_server_naive_unknown_offset",
    }
    if backtest_id is None:
        result["reason"] = "bound backtest is unavailable"
        return result
    deals = DealRepository(conn).list_for_backtest(backtest_id)
    if not deals:
        return result
    tickets = [deal.deal_ticket for deal in deals]
    if len(set(tickets)) != len(tickets):
        result["reason"] = "deal tickets are not unique"
        return result
    assumed: set[int] = set()
    try:
        pairing = pair_deals(deals, fifo_assumed_tickets=assumed)
    except (ValueError, TypeError, OverflowError):
        result["reason"] = "persisted deals cannot be paired"
        return result
    if not pairing.pairing_ok or not pairing.trades:
        result["reason"] = "persisted deals cannot be paired completely"
        return result
    by_ticket = {deal.deal_ticket: deal for deal in deals}
    trades = []
    trade_attribution_bases = []
    for ticket, slices_iter in groupby(pairing.trades, key=lambda trade: trade.exit_deal_ticket):
        slices = list(slices_iter)
        close = by_ticket[ticket]
        volume = sum(item.volume for item in slices)
        commission = sum(item.commission for item in slices)
        swap = sum(item.swap for item in slices)
        profit = sum(item.profit for item in slices)
        bases = {item.attribution_basis for item in slices}
        trade_attribution_bases.append(next(iter(bases)) if len(bases) == 1 else "mixed")
        trades.append({
            "sequence": len(trades) + 1, "ticket": ticket, "symbol": close.symbol,
            "direction": slices[0].side, "open_time": slices[0].entry_time,
            "open_price": sum(item.entry_price * item.volume for item in slices) / volume,
            "volume": volume, "close_time": close.time_value, "close_price": close.price,
            "profit": profit, "commission": commission, "swap": swap,
            "net": profit + commission + swap, "balance_after": close.balance,
            "close_comment": close.comment,
            "duration_seconds": (
                sum(item.duration_seconds * item.volume for item in slices) / volume
            ),
            "fifo_assumed": ticket in assumed,
        })
    basis = pairing.attribution_basis
    result.update(status="available", reason=None,
                  pairing="fifo" if basis == "fifo-assumed" else basis,
                  attribution_basis=basis, trade_attribution_bases=trade_attribution_bases,
                  trades=trades)
    return result
