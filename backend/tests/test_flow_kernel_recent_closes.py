"""Conservative history-query model and executable-branch source contracts.

Synthetic evidence only: these checks do not compile or execute MQL5.
"""
from pathlib import Path

import pytest

KERNEL = Path(__file__).resolve().parents[1] / "mql5/kernel/TradeManagement.mqh"
LIMIT = 4096


def query(history, start=100, end=200, now=200, failure=False):
    """Mirror snapshot-before-lineage, all-entry ownership, fail-closed INOUT."""
    if failure or not 0 < start <= end <= now or len(history) > LIMIT:
        return False, False
    candidates = []
    for deal in history:
        if deal is None:
            return False, False
        symbol, magic, entry, stamp, position = deal
        if not 0 < stamp <= now or position <= 0:
            return False, False
        if start <= stamp <= end and symbol == "XAUUSD" and entry != "IN":
            candidates.append(deal)
    found = False
    work = len(history)
    for candidate in candidates:
        work += sum(deal[4] == candidate[4] for deal in history)
        if work > 16384:
            return False, False
        entries = []
        entry_times = []
        for deal in history:  # a new position selection replaces native selection
            symbol, magic, entry, stamp, position = deal
            if position != candidate[4]:
                continue
            if symbol != "XAUUSD" or entry == "INOUT":
                return False, False
            if entry == "IN":
                entries.append(magic == 7)
                entry_times.append(stamp)
        if (not entries or any(entries) != all(entries)
                or min(entry_times) > candidate[3]):
            return False, False
        found |= all(entries)
    return True, found


def d(entry="OUT", magic=7, stamp=150, position=1, symbol="XAUUSD"):
    return symbol, magic, entry, stamp, position


@pytest.mark.parametrize(("history", "expected"), [
    ([], (True, False)),
    ([d("IN", stamp=50), d()], (True, True)),
    ([d("IN", stamp=50), d(magic=0)], (True, True)),
    ([d("IN", stamp=50), d("OUT_BY")], (True, True)),
    ([d("IN", stamp=50), d(), d(stamp=160)], (True, True)),
    ([d("IN", magic=8, stamp=50), d()], (True, False)),
    ([d(symbol="EURUSD")], (True, False)),
    ([d("IN", stamp=50), d("IN", magic=8, stamp=60), d()], (False, False)),
    ([d("IN", stamp=50), d("INOUT")], (False, False)),
    ([d()], (False, False)),
    ([d("IN", stamp=180), d()], (False, False)),
    ([d("IN", stamp=50)] + [d()] * 128, (False, False)),
    ([None], (False, False)),
    ([d(position=0)], (False, False)),
    ([d(stamp=201)], (False, False)),
    ([d()] * (LIMIT + 1), (False, False)),
    ([d("IN", stamp=50), d(), d("IN", magic=8, stamp=60, position=2),
      d(position=2)], (True, True)),
])
def test_history_model(history, expected):
    assert query(history) == expected
    assert query(list(history)) == expected  # restart: no instance cache


@pytest.mark.parametrize("kwargs", [
    {"start": 0}, {"start": 201}, {"end": 201}, {"failure": True},
])
def test_invalid_query(kwargs):
    assert query([], **kwargs) == (False, False)


def test_native_algorithm_contract():
    text = KERNEL.read_text(encoding="utf-8")
    assert "bool Trade_ReadOwnCloseBetween(" in text
    body = text.split("bool Trade_ReadOwnCloseBetween(", 1)[1].split(
        "// End owned-close query", 1)[0]
    for branch in (
        "has_close = false;", "from_time > to_time", "to_time > now",
        "HistorySelect(from_time, to_time)", "total > 4096",
        "HistorySelectByPosition(positions[c])", "own && foreign",
        "entry == DEAL_ENTRY_INOUT", "stamp > (long)now * 1000 + 999",
        "HistoryDealGetInteger(ticket, DEAL_POSITION_ID, position)",
        "HistoryDealGetString(ticket, DEAL_SYMBOL, symbol)",
        "HistoryDealGetInteger(ticket, DEAL_MAGIC, magic)",
        "has_close = found;", "work > 16384", "first_entry > close_stamp",
        "GetLastError() != 0", "!seen || (!own && !foreign)",
        "if(magic == ctx.magic) own = true;", "else foreign = true;",
        "if(own) found = true;", "entry != DEAL_ENTRY_OUT_BY",
    ):
        assert branch in body
    assert body.index("positions[count] = position") < body.index(
        "HistorySelectByPosition(positions[c])")
    for forbidden in ("CTrade", "FileOpen", "g_trade_", "OrderSend", "static "):
        assert forbidden not in body


def test_getter_not_mutator_and_history_bypass_still_banned():
    from rtb.flow.staticcheck import _CHECKED_TRADE_WRAPPERS

    assert "Trade_ReadOwnCloseBetween" not in _CHECKED_TRADE_WRAPPERS
    source = (Path(__file__).resolve().parents[1] / "src/rtb/flow/staticcheck.py"
              ).read_text(encoding="utf-8")
    assert '"HistorySelect"' in source
    assert '"HistorySelectByPosition"' in source
