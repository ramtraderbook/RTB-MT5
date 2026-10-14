"""Python contract model/source checks only: NOT MQL5 compilation or execution."""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from rtb.flow.staticcheck import (
    StaticCheckCode,
    _check_trade_bypass,
    _check_trade_result_unchecked,
)

_KERNEL = Path(__file__).resolve().parents[2] / "backend/mql5/kernel/TradeManagement.mqh"


@dataclass(frozen=True)
class _Position:
    ticket: int = 7
    identifier: int = 11
    magic: int = 123
    symbol: str = "XAUUSD"
    side: str = "BUY"
    sl: float = 90.0
    tp: float = 120.0
    volume: float = 1.0
    opened: float = 95.0


def _grid(price: float, tick: float) -> bool:
    return (
        math.isfinite(price) and price > 0 and math.isfinite(tick) and tick > 0
        and math.isfinite(price / tick)
        and abs(price - round(price / tick) * tick) <= tick * 1e-7
    )


def _model(
    positions: list[_Position], new_sl: float, *, tick: float = 0.25,
    point: float = 0.01, stops: int = 100, freeze: int = 50,
    bid: float = 100.0, ask: float = 100.25, blocked: bool = False,
    before: _Position | None = None, after: _Position | None = None,
    local_ok: bool = True, retcode: str = "DONE", readable: bool = True,
    after_readable: bool = True, ticket: int | None = None,
    effects: list[_Position] | None = None,
) -> tuple[bool, bool, int]:
    """Mirror the specified safety contract, not a substitute for the MQL5 body."""
    own = [p for p in positions if p.magic == 123 and p.symbol == "XAUUSD"]
    if ticket is not None:
        own = [p for p in own if p.ticket == ticket and ticket > 0]
    if blocked or len(own) != 1 or not readable:
        return False, blocked, 0
    p = own[0]
    if p.ticket <= 0 or p.identifier <= 0 or p.side not in {"BUY", "SELL"}:
        return False, blocked, 0
    if not all(_grid(v, tick) for v in (p.sl, new_sl)):
        return False, blocked, 0
    if p.tp != 0 and not _grid(p.tp, tick):
        return False, blocked, 0
    if not all(math.isfinite(v) and v > 0 for v in (point, bid, ask, p.volume, p.opened)):
        return False, blocked, 0
    if stops < 0 or freeze < 0 or ask < bid:
        return False, blocked, 0
    if (p.side == "BUY" and new_sl <= p.sl) or (p.side == "SELL" and new_sl >= p.sl):
        return False, blocked, 0
    market = bid if p.side == "BUY" else ask
    distances = [market - new_sl, market - p.sl, p.tp - market]
    if p.side == "SELL":
        distances = [-v for v in distances]
    if distances[0] <= 0 or distances[0] < stops * point:
        return False, blocked, 0
    if distances[0] <= freeze * point or distances[1] <= freeze * point:
        return False, blocked, 0
    if p.tp and (distances[2] < stops * point or distances[2] <= freeze * point):
        return False, blocked, 0
    if before is not None and before != p:
        return False, blocked, 0
    expected = replace(p, sl=new_sl)
    observed = expected if after is None else after
    matches = (
        after_readable and replace(observed, sl=p.sl, tp=p.tp) == p
        and (observed.sl > p.sl if p.side == "BUY" else observed.sl < p.sl)
        and abs(observed.sl - new_sl) <= tick * 1e-7
        and (observed.tp == 0 if p.tp == 0 else abs(observed.tp - p.tp) <= tick * 1e-7)
    )
    success = local_ok and retcode in {"DONE", "NO_CHANGES"} and matches
    if success and effects is not None:
        effects.extend(observed if item.ticket == p.ticket else item for item in positions)
    return success, not success, 1


@pytest.mark.parametrize("side,old,new,tp", [("BUY", 90, 96, 120), ("SELL", 110, 104, 80)])
@pytest.mark.parametrize("retcode", ["DONE", "NO_CHANGES"])
@pytest.mark.parametrize("has_tp", [True, False])
def test_model_completed_readback_preserves_tp(side, old, new, tp, retcode, has_tp):
    p = _Position(side=side, sl=old, tp=tp if has_tp else 0)
    assert _model([p], new, retcode=retcode) == (True, False, 1)


@pytest.mark.parametrize("new", [float("nan"), float("inf"), -1, 0, 90, 89, 96.1])
def test_model_invalid_or_non_tightening_input_sends_nothing(new):
    assert _model([_Position()], new) == (False, False, 0)


@pytest.mark.parametrize("changes", [
    {"sl": 0}, {"sl": float("nan")}, {"tp": -1}, {"tp": 120.1},
    {"identifier": 0}, {"ticket": 0}, {"side": "UNKNOWN"}, {"volume": 0},
])
def test_model_invalid_existing_position_refuses(changes):
    assert _model([replace(_Position(), **changes)], 96) == (False, False, 0)


@pytest.mark.parametrize("positions", [
    [], [_Position(magic=999)], [_Position(symbol="EURUSD")],
    [_Position(), _Position(ticket=8, identifier=12)],
])
def test_model_non_unique_ownership_refuses(positions):
    assert _model(positions, 96) == (False, False, 0)


def test_model_foreign_neighbors_are_not_modified():
    assert _model([_Position(), _Position(magic=999)], 96) == (True, False, 1)


@pytest.mark.parametrize("kwargs", [
    {"stops": 500}, {"freeze": 400}, {"freeze": 1000},
    {"tick": 0}, {"point": float("nan")}, {"bid": float("inf")},
    {"ask": 99}, {"stops": -1}, {"freeze": -1}, {"readable": False},
    {"before": _Position(identifier=12)}, {"before": _Position(sl=91)},
    {"before": _Position(tp=121)}, {"before": _Position(volume=2)},
])
def test_model_pre_dispatch_refusals(kwargs):
    assert _model([_Position()], 96, **kwargs) == (False, False, 0)


@pytest.mark.parametrize("kwargs", [
    {"retcode": "TIMEOUT"}, {"retcode": "PLACED"}, {"retcode": "DONE_PARTIAL"},
    {"retcode": "INVALID_STOPS"}, {"local_ok": False}, {"after_readable": False},
    {"after": _Position(sl=96, identifier=12)},
    {"after": _Position(sl=96, magic=999)}, {"after": _Position(sl=96, symbol="EURUSD")},
    {"after": _Position(sl=95)}, {"after": _Position(sl=96, tp=121)},
    {"after": _Position(sl=96, side="SELL")}, {"after": _Position(sl=96, volume=2)},
])
def test_model_every_unconfirmed_mutation_blocks_without_retry_or_close(kwargs):
    assert _model([_Position()], 96, **kwargs) == (False, True, 1)


@pytest.mark.parametrize("side,old,new,tp", [("BUY", 90, 96, 120), ("SELL", 110, 104, 80)])
def test_model_stop_boundary_inclusive_freeze_boundary_excluded(side, old, new, tp):
    p = _Position(side=side, sl=old, tp=tp)
    market = 100 if side == "BUY" else 100.25
    distance = abs(market - new)
    assert _model([p], new, point=0.25, stops=int(distance / 0.25), freeze=0) == (
        True, False, 1
    )
    assert _model([p], new, point=0.25, stops=0, freeze=int(distance / 0.25)) == (
        False, False, 0
    )


@pytest.mark.parametrize("side,sl,new", [("BUY", 90, 89), ("SELL", 110, 111)])
def test_model_both_sides_refuse_loosening(side, sl, new):
    p = _Position(side=side, sl=sl, tp=0)
    assert _model([p], new) == (False, False, 0)


def test_model_retained_tp_must_clear_broker_limits():
    p = _Position(tp=100.5)
    assert _model([p], 96) == (False, False, 0)
    assert _model([p], 96, stops=0, freeze=50) == (False, False, 0)


def test_model_disabled_tp_must_remain_exactly_disabled():
    p = _Position(tp=0)
    assert _model([p], 96, after=replace(p, sl=96, tp=1e-9)) == (False, True, 1)


def test_model_tick_representation_noise_is_not_permission_to_loosen_readback():
    p = _Position()
    assert _model([p], 96, after=replace(p, sl=96 + 1e-9)) == (True, False, 1)
    assert _model([p], 90 + 1e-9, after=replace(p, sl=90 - 1e-9)) == (False, True, 1)


def test_model_existing_latch_cannot_be_cleared():
    assert _model([_Position()], 96, blocked=True) == (False, True, 0)


def test_mql_source_binds_unique_checked_snapshot_and_one_modify():
    text = _KERNEL.read_text(encoding="utf-8")
    assert "bool Trade_TightenOwnStop(" in text
    body = text.split("bool Trade_TightenOwnStop(", 1)[1].split("//+---", 1)[0]
    assert body.count("trade.PositionModify(ticket, new_sl, original.tp)") == 1
    assert body.count("Trade_ReadSingleOwnStop(ctx,") == 3
    for required in (
        "if(g_trade_blocked)", "Trade_StopSnapshotMatches(original, before)",
        "Trade_StopSnapshotMatches(expected, after)",
        "Trade_ModifyRetcodeCompleted(retcode)", "Trade_Block(ctx,",
        "Trade_StopPricesValid(ctx, original, new_sl, tick_size)",
    ):
        assert required in body
    assert "PositionClose(" not in body and "g_trade_blocked =" not in body
    for prop in ("MAGIC", "IDENTIFIER", "TYPE", "SL", "TP", "VOLUME", "PRICE_OPEN"):
        assert f"POSITION_{prop}," in text
    assert "PositionGetString(POSITION_SYMBOL," in text
    assert "return found == 1;" in text
    assert "SYMBOL_TRADE_STOPS_LEVEL" in text and "SYMBOL_TRADE_FREEZE_LEVEL" in text
    for guard in (
        "if(++found > 1 || !Ownership_IsOwn(ctx, ticket))",
        "magic != ctx.magic || symbol != ctx.symbol",
        "value.identifier <= 0", "value.sl <= 0.0", "value.tp < 0.0",
        "expected.ticket == observed.ticket", "expected.identifier == observed.identifier",
        "new_sl <= original.sl", "new_sl >= original.sl",
        "sl_distance >= stop_distance", "sl_distance > freeze_distance",
        "old_distance > freeze_distance", "tp_distance > freeze_distance",
        "tp_distance >= stop_distance", "trade.SetAsyncMode(false)",
        "after.sl > original.sl", "after.sl < original.sl",
    ):
        assert guard in text


@pytest.mark.parametrize("statement", [
    "Trade_TightenOwnStop(g_ctx, 96.0);", "(void)Trade_TightenOwnStop(g_ctx, 96.0);",
    "((Trade_TightenOwnStop(g_ctx, 96.0)));",
])
def test_static_discard_is_rejected(statement):
    findings = _check_trade_result_unchecked(f"void OnTick(){{ {statement} }}")
    assert any(f.code is StaticCheckCode.TRADE_RESULT_UNCHECKED for f in findings)


@pytest.mark.parametrize("replacement", ["Trade_TightenOwnStop", "(Trade_TightenOwnStop)"])
def test_static_alias_is_rejected(replacement):
    assert _check_trade_result_unchecked(f"#define TIGHTEN {replacement}\n")


def test_static_direct_consumption_passes_but_forwarding_does_not():
    assert not _check_trade_result_unchecked(
        "void OnTick(){ if(!Trade_TightenOwnStop(g_ctx, 96.0)) return; }"
    )
    assert _check_trade_result_unchecked(
        "bool Helper(){ return Trade_TightenOwnStop(g_ctx, 96.0); }"
    )


@pytest.mark.parametrize("ticket", [7, 8])
def test_ticket_model_two_owned_positions_preserves_neighbor_and_tp(ticket):
    positions = [_Position(), _Position(ticket=8, identifier=12, tp=125)]
    original = list(positions)
    target = next(p for p in positions if p.ticket == ticket)
    result = []
    assert _model(positions, 96, ticket=ticket, effects=result) == (True, False, 1)
    assert next(p for p in result if p.ticket == ticket).sl == 96
    assert positions == original
    assert next(p for p in result if p.ticket != ticket) == next(
        p for p in original if p.ticket != ticket
    )
    assert next(p for p in result if p.ticket == ticket).tp == target.tp
    assert _model(positions, 96) == (False, False, 0)


@pytest.mark.parametrize("ticket", [0, -1, 9, 10, 11])
def test_ticket_model_foreign_missing_stale_refuse(ticket):
    positions = [_Position(), _Position(ticket=10, magic=999),
                 _Position(ticket=11, symbol="EURUSD")]
    assert _model(positions, 96, ticket=ticket) == (False, False, 0)


@pytest.mark.parametrize("kwargs,expected", [
    ({"before": _Position(identifier=12)}, (False, False, 0)),
    ({"before": _Position(tp=121)}, (False, False, 0)),
    ({"before": _Position(volume=2)}, (False, False, 0)),
    ({"after_readable": False}, (False, True, 1)),
    ({"after": _Position(ticket=8, sl=96)}, (False, True, 1)),
    ({"after": _Position(sl=96, opened=94)}, (False, True, 1)),
    ({"retcode": "INVALID_STOPS"}, (False, True, 1)),
    ({"freeze": 1000}, (False, False, 0)),
])
def test_ticket_model_rechecks_same_identity_and_latches(kwargs, expected):
    assert _model([_Position(), _Position(ticket=8)], 96, ticket=7, **kwargs) == expected


@pytest.mark.parametrize("new", [float("nan"), float("inf"), 90, 89, 96.1])
def test_ticket_model_invalid_stop_refuses(new):
    assert _model([_Position(), _Position(ticket=8)], new, ticket=7) == (False, False, 0)


def test_ticket_source_requires_checked_readers_and_shared_dispatch():
    text = _KERNEL.read_text(encoding="utf-8")
    for name in ("Trade_ReadOwnStopAt", "Trade_ReadOwnStopByTicket",
                 "Trade_TightenOwnStopByTicket"):
        assert f"bool {name}(" in text
    reader = text.split("bool Trade_ReadOwnStopByTicket(", 1)[1].split(
        "bool Trade_ReadOwnStopAt(", 1
    )[0]
    for guard in ("ticket == 0", "PositionSelectByTicket(ticket)",
                  "magic != ctx.magic || symbol != ctx.symbol", "Ownership_IsOwn(ctx, ticket)"):
        assert guard in reader
    enumeration = text.split("bool Trade_ReadOwnStopAt(", 1)[1].split(
        "bool Trade_ReadSingleOwnStop(", 1
    )[0]
    assert "owned_index < 0" in enumeration
    assert "Trade_ReadOwnStopByTicket(ctx, ticket, value)" in enumeration
    assert "if(found++ == owned_index)" in enumeration
    body = text.split("bool Trade_TightenOwnStopByTicket(", 1)[1].split("//+---", 1)[0]
    assert body.count("Trade_ReadOwnStopByTicket(ctx, ticket,") == 3
    assert body.count("trade.PositionModify(ticket, new_sl, original.tp)") == 1
    for guard in ("if(g_trade_blocked)", "trade.SetAsyncMode(false)",
                  "Trade_StopPricesValid(ctx, original, new_sl, tick_size)",
                  "Trade_StopSnapshotMatches(original, before)",
                  "Trade_StopSnapshotMatches(expected, after)",
                  "Trade_ModifyRetcodeCompleted(retcode)", "Trade_Block(ctx,",
                  "after.sl > original.sl", "after.sl < original.sl"):
        assert guard in body
    assert "Trade_ReadSingleOwnStop" not in body
    assert "PositionClose(" not in body and "g_trade_blocked =" not in body


def _snapshot_at(positions, index, *, readable=True):
    if index < 0 or not readable:
        return None
    own = [p for p in positions if p.magic == 123 and p.symbol == "XAUUSD"]
    if index >= len(own):
        return None
    p = own[index]
    return p if p.ticket > 0 and p.identifier > 0 else None


@pytest.mark.parametrize("index,expected", [(-1, None), (0, 7), (1, 8), (2, None)])
def test_snapshot_enumeration_filters_foreign_and_bounds(index, expected):
    positions = [_Position(ticket=9, magic=999), _Position(),
                 _Position(ticket=10, symbol="EURUSD"), _Position(ticket=8)]
    snapshot = _snapshot_at(positions, index)
    assert (snapshot.ticket if snapshot else None) == expected
    assert _snapshot_at(positions, index, readable=False) is None
    assert _snapshot_at([], index) is None


def test_snapshot_index_is_transient_ticket_does_not_retarget():
    positions = [_Position(), _Position(ticket=8, identifier=12)]
    snapshot = _snapshot_at(positions, 0)
    assert snapshot.ticket == 7
    remaining = positions[1:]
    assert _snapshot_at(remaining, 0).ticket == 8
    assert _model(remaining, 96, ticket=snapshot.ticket) == (False, False, 0)


@pytest.mark.parametrize("statement", [
    "Trade_TightenOwnStopByTicket(g_ctx, 7, 96.0);",
    "(void)Trade_TightenOwnStopByTicket(g_ctx, 7, 96.0);",
    "bool Helper(){ return Trade_TightenOwnStopByTicket(g_ctx, 7, 96.0); }",
    "#define TIGHTEN (Trade_TightenOwnStopByTicket)\n",
])
def test_ticket_mutator_checked_direct_boundary(statement):
    assert _check_trade_result_unchecked(statement)


def test_readonly_stop_helpers_do_not_require_consumption():
    assert not _check_trade_result_unchecked(
        "void Helper(){ Trade_ReadOwnStopAt(g_ctx, 0, s); "
        "Trade_ReadOwnStopByTicket(g_ctx, 7, s); }"
    )


def test_native_modify_bypass_remains_banned():
    assert _check_trade_bypass("void OnTick(){ x.PositionModify(7, 96.0, 120.0); }")
