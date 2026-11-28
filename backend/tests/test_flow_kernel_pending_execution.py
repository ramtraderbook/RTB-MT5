"""Pending execution source contracts and synthetic broker evidence, not native proof."""
import math
import re
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from rtb.flow.staticcheck import _CHECKED_TRADE_WRAPPERS, _check_trade_result_unchecked
from tests.test_flow_kernel_pending_orders import Journal

KERNEL = Path(__file__).resolve().parents[1] / "mql5/kernel/TradeManagement.mqh"
PUBLIC = ("PlaceOwnStop", "CancelOwnStop", "OwnStopStatus")


@pytest.mark.parametrize("wrapper", PUBLIC)
def test_pending_results_must_be_consumed_directly_in_ontick(wrapper):
    name = f"Trade_{wrapper}"
    assert _check_trade_result_unchecked(f"void OnTick() {{ {name}(ctx); }}")
    assert _check_trade_result_unchecked(f"bool helper() {{ return {name}(ctx); }}")
    assert _check_trade_result_unchecked(f"#define alias {name}\nvoid OnTick() {{}}")
    assert not _check_trade_result_unchecked(f"void OnTick() {{ bool ok = {name}(ctx); }}")


def body(name):
    text = KERNEL.read_text()
    match = re.search(r"\b" + name + r"\([^;]*?\)\s*\{", text)
    assert match, f"missing executable {name}"
    start = match.end()
    depth = 1
    for index in range(start, len(text)):
        depth += (text[index] == "{") - (text[index] == "}")
        if not depth:
            return text[start:index]
    raise AssertionError("unbalanced function")


def test_reserve_precedes_single_pending_dispatch_and_broker_proof_precedes_live():
    code = body("Trade_PlaceOwnStop")
    assert code.index("RtbPending_Reserve(") < code.index("trade.BuyStop(")
    assert code.count("trade.BuyStop(") == code.count("trade.SellStop(") == 1
    assert code.index("RtbPending_Observe(") < code.index('"LIVE"')
    assert "ResultOrder()" in code and "ResultDeal()" in code


def test_cancel_reservation_precedes_one_delete_and_checked_terminal_proof():
    code = body("Trade_CancelOwnStop")
    assert code.index('"CANCEL_RESERVE"') < code.index("trade.OrderDelete(")
    assert code.count("trade.OrderDelete(") == 1
    assert "TRADE_PENDING_CANCELED" in code
    assert "g_trade_blocked" not in code  # known safe cancellation stays available


def test_pending_journal_preserves_stop_tags_and_refuses_dormant_limit_tags():
    decode = body("RtbPending_DecodeKind")
    assert all(f'"{tag}"' in decode for tag in ("BUY", "SELL", "BUY_LIMIT", "SELL_LIMIT"))
    wire = body("RtbPending_Spec")
    assert 'request.limit ? "BUY_LIMIT" : "BUY"' in wire
    assert 'request.limit ? "SELL_LIMIT" : "SELL"' in wire
    assert "limit && !RtbPending_TesterLimitAllowed()" in body("RtbPending_SpecValid")
    assert "request.limit = false" in body("Trade_PlaceOwnStop")
    assert "request.limit" in body("Trade_CancelOwnStop")


def test_limit_seal_writer_refuses_before_io_without_tester_and_complete_journal():
    code = body("RtbPending_WriteLimitCompletion")
    first_io = code.index("RtbPending_Open(")
    for predicate in ("MQLInfoInteger(MQL_TESTER)", "InpRTBRequireLimitCompletion"):
        assert code.index(predicate) < first_io
    marker_open = code.index("FileOpen(")
    for predicate in ("RtbPending_active_count != 0", "RtbPending_unsettled != 0",
                      "g_trade_blocked", "RtbPending_CompletionWire(", "FileIsExist("):
        assert code.index(predicate) < marker_open
    assert code.index("FileWriteArray(") < code.index("FileFlush(")
    assert code.index("FileFlush(") < code.index("FileReadArray(seal,")
    assert code.index("FileReadArray(seal,") < code.index("FileClose(seal)")
    publish = code.index("FileMove(staged, FILE_COMMON, path, FILE_COMMON)")
    assert code.index("FileClose(seal)") < publish
    assert "FileOpen(staged," in code and "FileOpen(path," not in code
    assert "FILE_REWRITE" not in code and "FileDelete(" not in code


@pytest.mark.parametrize("wrapper", ["OpenLong", "OpenShort", "OpenLongPostFillBracket"])
def test_market_entry_uses_shared_checked_admission(wrapper):
    assert "RtbPending_Admission(ctx)" in body(f"Trade_{wrapper}")


@dataclass(frozen=True)
class Facts:
    ticket: int = 42
    setup: int = 1700000000123
    magic: int = 123
    symbol: str = "XAUUSD"
    side: str = "BUY_STOP"
    entry: float = 2000
    sl: float = 1990
    tp: float = 0
    initial: float = .1
    remaining: float = .1
    expiry: int = 1700010000
    filling: str = "RETURN"
    state: str = "PLACED"
    executed: float = 0
    complete: bool = True


def classify(saved, observed, *, live):
    """Mirror exact identity + full-volume + complete-deal proof obligations."""
    if not observed or not observed.complete:
        return "UNKNOWN"
    fields = ("ticket", "setup", "magic", "symbol", "side", "entry", "sl", "tp",
              "initial", "expiry", "filling")
    if any(getattr(saved, key) != getattr(observed, key) for key in fields):
        return "UNKNOWN"
    if live:
        return "LIVE" if (observed.state == "PLACED" and observed.remaining == saved.initial
                          and observed.executed == 0) else "UNKNOWN"
    if (observed.state == "FILLED" and observed.executed == saved.initial
            and observed.remaining == 0):
        return "FILLED"
    if (observed.state in {"CANCELED", "EXPIRED"} and observed.executed == 0
            and observed.remaining == saved.initial):
        return observed.state
    return "UNKNOWN"


@pytest.mark.parametrize("state", ["CANCELED", "EXPIRED", "FILLED"])
def test_terminal_evidence_requires_matching_identity_and_no_partial_execution(state):
    saved = Facts()
    observed = replace(saved, state=state, executed=.1 if state == "FILLED" else 0,
                       remaining=0 if state == "FILLED" else .1)
    assert classify(saved, observed, live=False) == state
    assert classify(saved, replace(observed, executed=.05), live=False) == "UNKNOWN"
    assert classify(saved, replace(observed, setup=saved.setup + 1), live=False) == "UNKNOWN"
    assert classify(saved, replace(observed, complete=False), live=False) == "UNKNOWN"
    assert classify(saved, None, live=False) == "UNKNOWN"


@pytest.mark.parametrize("key,value", [
    ("ticket", 43), ("magic", 456), ("symbol", "EURUSD"), ("side", "BUY_LIMIT"),
    ("entry", 2001), ("sl", 1991), ("tp", 2005), ("initial", .2),
    ("remaining", .05), ("expiry", 0), ("filling", "FOK"), ("state", "PARTIAL"),
])
def test_foreign_changed_partial_live_facts_never_authenticate(key, value):
    saved = Facts()
    assert classify(saved, replace(saved, **{key: value}), live=True) == "UNKNOWN"


def test_native_proof_and_sdk_adapter_contracts():
    source = KERNEL.read_text()
    for token in ("class RtbPending_Trade", "CTrade::OrderSend(", "ORDER_FILLING_RETURN",
                  "RequestTypeFilling()", "ORDER_TIME_SETUP_MSC", "ORDER_VOLUME_INITIAL",
                  "ORDER_VOLUME_CURRENT", "ORDER_TYPE_FILLING", "HistorySelect(",
                  "DEAL_ORDER", "DEAL_VOLUME", "Risk_LotForCashRisk(",
                  'AccountInfoString(ACCOUNT_CURRENCY) != "USD"'):
        assert token in source
    assert "FillingCheck(" not in source
    assert body("RtbPending_Observe").index("RtbPending_Deals(") < body(
        "RtbPending_Observe").index("TRADE_PENDING_CANCELED")


def test_final_sdk_send_is_closed_single_synchronous_return_with_snapshot():
    source = KERNEL.read_text()
    adapter = source[source.index("class RtbPending_Trade"):
                     source.index("// Initial price-stop risk")]
    assert adapter.count("CTrade::OrderSend(") == 1
    signature = "virtual bool OrderSend(const MqlTradeRequest &request, MqlTradeResult &result)"
    assert signature in adapter
    assert adapter.index("request.action != TRADE_ACTION_PENDING") < adapter.index("sent = true")
    assert adapter.index("effective.type_filling = ORDER_FILLING_RETURN") < adapter.index(
        "m_request = effective") < adapter.index("CTrade::OrderSend(effective, result)")
    for field in ("type", "symbol", "magic", "volume", "price", "sl", "tp", "stoplimit",
                  "type_time", "expiration", "position", "position_by", "order"):
        assert f"request.{field}" in adapter
    assert "trade.SetAsyncMode(false)" in body("Trade_PlaceOwnStop")
    assert "trade.SetAsyncMode(false)" in body("Trade_CancelOwnStop")
    assert "RequestTypeFilling() == ORDER_FILLING_RETURN" in body("Trade_PlaceOwnStop")


def test_historical_unbound_live_identity_and_unknown_status_never_grant_admission():
    assert "row.setup == 0" in body("RtbPending_Observe")
    assert 'row.state != "REJECTED" && row.setup == 0' in body("RtbPending_Reconcile")
    assert "RtbPending_ClearToEnter()" in body("RtbPending_Admission")
    assert "TRADE_PENDING_NEVER_RESERVED" in body("Trade_OwnStopStatus")


def test_capacity_is_practical_and_finite():
    source = KERNEL.read_text()
    limits = dict(re.findall(r"const int RtbPending_(MAX_\w+) = (\d+);", source))
    assert int(limits.get("MAX_INTENTS", 0)) >= 65536
    assert int(limits.get("MAX_BYTES", 0)) >= 128 * 1024 * 1024
    assert int(limits.get("MAX_RECORD", 0)) == 2048
    assert "RtbPending_hash[131072]" in source
    assert "RtbPending_active_count" in body("RtbPending_Admission")
    assert "RtbPending_count" not in body("RtbPending_Admission")


_DEFAULT_FACTS = Facts()
SPEC = (f"BUY,{_DEFAULT_FACTS.entry:.17g},{_DEFAULT_FACTS.sl:.17g},"
        f"{_DEFAULT_FACTS.tp:.17g},{_DEFAULT_FACTS.initial:.17g},"
        f"{_DEFAULT_FACTS.expiry},50")


class Execution:
    """One-send synthetic state model sharing the journal wire/transition mirror."""
    def __init__(self, journal=None):
        self.journal = journal or Journal()
        self.sent = self.deleted = 0
        self.blocked = False
        self.saved = None

    def place(self, *, facts=_DEFAULT_FACTS, local=True, retcode="PLACED", result_ticket=42,
              result_deal=0, effective_filling="RETURN", early=False, ack=True):
        if self.blocked or not self.journal.gate() or "61" in self.journal.rows:
            return False
        if not self.journal.append("RESERVE", "61", SPEC, "0"):
            return False
        if not early:
            self.sent += 1
        proven = (not early and local and retcode in {"PLACED", "DONE"}
                  and result_ticket == 42 and result_deal == 0
                  and effective_filling == "RETURN"
                  and classify(Facts(), facts, live=True) == "LIVE")
        if not proven:
            self.journal.append("UNCERTAIN", "61", SPEC, "0")
            self.blocked = True
            return False
        assert self.journal.append("BIND", "61", SPEC + f",{facts.setup}", "42")
        self.saved = facts
        if not self.journal.append("LIVE", "61", SPEC, "42", fail=not ack):
            self.blocked = True
            return False
        return True

    def cancel(self, facts, *, retcode="DONE", ack=True):
        # Global entry block is intentionally not a cancellation gate.
        if self.journal.bad or self.journal.rows.get("61", (None,))[0] != "LIVE":
            return False
        if not self.journal.append("CANCEL_RESERVE", "61", SPEC, "42"):
            return False
        self.deleted += 1
        status = classify(self.saved, facts, live=False)
        if status in {"CANCELED", "EXPIRED", "FILLED"}:
            assert self.journal.append(status, "61", SPEC, "42", fail=not ack) == ack
            return ack and retcode == "DONE" and status == "CANCELED"
        self.journal.append("UNCERTAIN", "61", SPEC, "42")
        self.blocked = True
        return False


def test_verified_place_cancel_no_resend_and_exact_binding_replay():
    runtime = Execution()
    assert runtime.place()
    runtime.blocked = True
    assert runtime.cancel(replace(Facts(), state="CANCELED"))
    assert runtime.sent == runtime.deleted == 1
    replay = Journal(runtime.journal.wire)
    assert replay.bindings["61"] == ("42", Facts().setup)
    assert replay.rows["61"][0] == "CANCELED"
    assert not Execution(replay).place()


@pytest.mark.parametrize("overrides,sends", [
    ({"early": True}, 0), ({"local": False}, 1), ({"retcode": "TIMEOUT"}, 1),
    ({"retcode": "DONE_PARTIAL"}, 1), ({"result_ticket": 0}, 1),
    ({"result_ticket": 43}, 1), ({"result_deal": 9}, 1),
    ({"effective_filling": "FOK"}, 1), ({"facts": None}, 1),
    ({"facts": replace(Facts(), state="PARTIAL", remaining=.05)}, 1),
], ids=["preflight", "local-false", "timeout", "partial", "zero-ticket", "wrong-ticket",
        "immediate-deal", "wrong-filling", "absent", "partial-live"])
def test_unknown_outcomes_consume_once_block_restart_and_never_retry(overrides, sends):
    runtime = Execution()
    assert not runtime.place(**overrides)
    assert runtime.sent == sends and runtime.blocked
    restarted = Execution(Journal(runtime.journal.wire))
    assert not restarted.place()
    assert restarted.sent == 0


@pytest.mark.parametrize("state,executed,expected", [
    ("CANCELED", 0, True), ("EXPIRED", 0, False), ("FILLED", .1, False),
    ("CANCELED", .05, False), ("PARTIAL", .05, False),
])
def test_cancel_confirmation_never_confuses_fill_expiry_or_partial(state, executed, expected):
    runtime = Execution()
    assert runtime.place()
    assert runtime.cancel(replace(Facts(), state=state, executed=executed,
                                  remaining=0 if state == "FILLED" else .1)) == expected
    assert runtime.deleted == 1
    assert not runtime.cancel(replace(Facts(), state="CANCELED"))
    assert runtime.deleted == 1


def test_disappearance_alone_is_not_cancellation():
    runtime = Execution()
    assert runtime.place()
    assert not runtime.cancel(None)
    assert not Journal(runtime.journal.wire).gate()


@pytest.mark.parametrize("change", [{"magic": 999}, {"setup": 5}, {"filling": "FOK"}])
def test_foreign_cancel_history_refuses(change):
    runtime = Execution()
    assert runtime.place()
    assert not runtime.cancel(replace(Facts(), state="CANCELED", **change))
    assert runtime.blocked


def admission(*, positions=0, orders=0, maximum=2, legacy=False, known=True,
              uncertain=False, enumeration=True, partial=False, supported=True):
    return (enumeration and not partial and supported and not uncertain
            and (not orders or (not legacy and known)) and positions + orders < maximum)


@pytest.mark.parametrize("change", [
    {"positions": 1, "orders": 1}, {"legacy": True, "orders": 1},
    {"orders": 1, "known": False}, {"uncertain": True}, {"enumeration": False},
    {"partial": True}, {"supported": False},
])
def test_shared_capacity_and_unknown_books_refuse(change):
    assert not admission(**change)
    assert "RtbPending_Book(" in body("RtbPending_Admission")
    assert "own < ctx.max_positions" in body("RtbPending_Admission")


def test_empty_root_legacy_market_remains_usable_without_pending():
    assert admission(legacy=True, positions=1)
    source = body("RtbPending_Admission")
    assert 'InpRTBPendingCommonRoot == "" && InpRTBPendingProfileSha256 == ""' in source
    assert "!RtbPending_started" in source


def request_ok(*, buy=True, entry=2000, sl=1990, tp=0, bid=1980, ask=1981,
               tick=.5, point=.1, stops=1, freeze=1, volume=.1, minimum=.1,
               maximum=1, step=.1, limit=1, foreign=.2, budget=.2, currency="USD",
               now=1, deadline=5, specified=True, mode=True, permissions=True):
    values = (entry, sl, tp, bid, ask, tick, point, volume, step, limit, foreign, budget)
    if not all(math.isfinite(v) for v in values):
        return False
    if (currency != "USD" or deadline <= now or now <= 0 or not specified
            or not mode or not permissions or tick <= 0 or point <= 0 or step <= 0
            or bid <= 0 or ask < bid or stops < 0 or freeze < 0):
        return False
    if any(p <= 0 or abs(p - round(p / tick) * tick) > tick * 1e-7
           for p in (entry, sl, *([tp] if tp else []))):
        return False
    direction = 1 if buy else -1
    distances = [direction * (entry - (ask if buy else bid)), direction * (entry - sl)]
    if tp:
        distances.append(direction * (tp - entry))
    return (all(d > 0 and d >= stops * point and d > freeze * point for d in distances)
            and minimum <= volume <= maximum and volume <= budget
            and abs(volume - round(volume / step) * step) <= step * 1e-8
            and (limit == 0 or foreign + volume <= limit))


@pytest.mark.parametrize("change", [
    {"entry": 1981}, {"entry": 2000.1}, {"sl": 2001}, {"sl": 0}, {"tp": 1995},
    {"tp": float("nan")}, {"volume": .15}, {"volume": .3}, {"volume": .01},
    {"volume": 2}, {"currency": "EUR"}, {"deadline": 1}, {"specified": False},
    {"mode": False}, {"permissions": False}, {"foreign": 1}, {"freeze": 190},
])
def test_projected_usd_risk_prices_permissions_expiry_and_foreign_limit(change):
    assert not request_ok(**change)
    native = body("RtbPending_ValidRequest")
    for token in ("SYMBOL_VOLUME_LIMIT", "SYMBOL_VOLUME_STEP", "SYMBOL_EXPIRATION_SPECIFIED",
                  "SYMBOL_ORDER_SL", "SYMBOL_ORDER_TP", "Risk_LotForCashRisk("):
        assert token in native


def test_valid_zero_tp_and_sell_stop_geometry():
    assert request_ok()
    assert request_ok(buy=False, entry=1970, sl=1980, tp=1960)
    assert request_ok(limit=0)


def test_checked_wrapper_enumeration_covers_all_public_mutations_and_status():
    names = re.findall(r"^[A-Za-z_][A-Za-z0-9_]* "
                       r"Trade_(Open\w+|Close\w+|Tighten\w+|PlaceOwnStop|CancelOwnStop|OwnStopStatus)\(",
                       KERNEL.read_text(), re.MULTILINE)
    # Exclude the pre-existing internal proven-bracket-close helper, not a public API.
    public = set(names) - {"CloseProvenBracketPosition"}
    assert public == set(_CHECKED_TRADE_WRAPPERS)
    assert {"TightenOwnStop", "TightenOwnStopByTicket"} <= public
    assert not {"ReadOwnStopAt", "ReadOwnStopByTicket"} & public
