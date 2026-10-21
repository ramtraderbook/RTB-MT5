"""Checked own-book contract; deterministic mirror, not native runtime proof."""
from pathlib import Path

import pytest

KERNEL = Path(__file__).resolve().parents[1] / "mql5" / "kernel"


def read_book(passes, *, valid_context=True, native_ok=True, totals=(0, 0)):
    """Mirror two bounded inventories of (ticket, symbol, magic, kind, volume)."""
    if not valid_context or not native_ok or min(totals) < 0:
        return False, 0, 0
    baseline = None
    for positions, orders in passes:
        if len(positions) > 4096 or len(orders) > 4096:
            return False, 0, 0
        counts = []
        for rows, kinds in ((positions, {0, 1}), (orders, set(range(2, 8)))):
            seen = set()
            count = 0
            for ticket, symbol, magic, kind, volume in rows:
                if (ticket <= 0 or ticket in seen or not symbol or magic < 0
                        or kind not in kinds or not 0 < volume < float("inf")):
                    return False, 0, 0
                seen.add(ticket)
                count += symbol == "EURUSD" and magic == 42
            counts.append(count)
        snapshot = (positions, orders)
        if baseline is not None and snapshot != baseline:
            return False, 0, 0
        baseline = snapshot
    return True, *counts


@pytest.mark.parametrize("positions,orders,expected", [
    ([], [], (0, 0)),
    ([(1, "EURUSD", 42, 0, 1)], [], (1, 0)),
    ([(1, "EURUSD", 42, 0, 1), (2, "EURUSD", 42, 1, 1)],
     [(3, "EURUSD", 42, 2, 1)], (2, 1)),
    ([(1, "GBPUSD", 42, 0, 1)], [(2, "EURUSD", 7, 7, 1)], (0, 0)),
])
def test_checked_counts_repeat_without_cache(positions, orders, expected):
    for _ in range(2):
        assert read_book([(positions, orders)] * 2) == (True, *expected)


@pytest.mark.parametrize("field,value", [(0, 0), (1, ""), (2, -1),
                                         (3, 9), (4, float("nan")), (4, 0)])
def test_unverifiable_identity_or_properties_refuse(field, value):
    row = [1, "EURUSD", 42, 2, 1]
    row[field] = value
    assert read_book([([], [tuple(row)])] * 2) == (False, 0, 0)


def test_invalid_context_capacity_and_duplicate_refuse():
    assert read_book([([], [])] * 2, valid_context=False) == (False, 0, 0)
    row = (1, "EURUSD", 42, 0, 1)
    for rows in ([row] * 4097, [row, row]):
        assert read_book([(rows, [])] * 2) == (False, 0, 0)


def test_native_failures_never_prove_flat():
    assert read_book([([], [])] * 2, native_ok=False) == (False, 0, 0)
    assert read_book([([], [])] * 2, totals=(-1, 0)) == (False, 0, 0)


@pytest.mark.parametrize("kind", range(2, 8))
def test_every_resting_order_kind_counts(kind):
    assert read_book([([], [(1, "EURUSD", 42, kind, 1)])] * 2) == (True, 0, 1)


def test_fill_between_scans_cannot_prove_false_flat():
    # First position scan precedes fill, first order scan follows it.
    assert read_book([([], []), ([(1, "EURUSD", 42, 0, 1)], [])]) == (False, 0, 0)
    # Equal inventory totals are insufficient when ticket identity changes.
    assert read_book([([(1, "EURUSD", 42, 0, 1)], []),
                      ([(2, "EURUSD", 42, 0, 1)], [])]) == (False, 0, 0)


def test_real_getter_checks_properties_identity_bounds_and_no_mutation():
    text = (KERNEL / "TradeManagement.mqh").read_text(encoding="utf-8")
    start = text.index("bool Trade_ReadOwnBook(")
    body = text[start:text.index("// Public read-only API: Trade_ReadOwnCloseBetween", start)]
    for token in ("own_positions = 0", "own_pending = 0", "pass < 2", "4096",
                  "positions < 0", "orders < 0", "ResetLastError()", "GetLastError()",
                  "PositionSelectByTicket(ticket)", "OrderSelect(ticket)",
                  "POSITION_TICKET", "POSITION_IDENTIFIER", "POSITION_MAGIC",
                  "POSITION_SYMBOL", "POSITION_TYPE", "POSITION_VOLUME",
                  "ORDER_TICKET", "ORDER_MAGIC", "ORDER_SYMBOL", "ORDER_TYPE",
                  "ORDER_VOLUME_CURRENT", "MathIsValidNumber(volume)",
                  "position_tickets[i] != ticket", "order_tickets[i] != ticket",
                  "positions != PositionsTotal()", "orders != OrdersTotal()",
                  "ORDER_TYPE_BUY_LIMIT", "ORDER_TYPE_SELL_STOP_LIMIT"):
        assert token in body
    for forbidden in ("RtbPending_", "FileOpen", "HistorySelect", "static ",
                      "Trade_Block", "Ownership_CountOwn", "g_trade_blocked"):
        assert forbidden not in body
