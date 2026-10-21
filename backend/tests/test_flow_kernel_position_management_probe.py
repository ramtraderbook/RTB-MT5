"""Source contracts/extracted literal predicates, not native MQL execution."""
import re
from itertools import product
from pathlib import Path

import pytest

SOURCE = Path(__file__).parent / "fixtures/mql5/post_fill_bracket_probe.mq5"


def body(name: str) -> str:
    source = SOURCE.read_text(encoding="utf-8")
    match = re.search(rf"\b{name}\([^{{]*\)\s*\{{", source)
    assert match, f"missing fixture function {name}"
    start = match.end()
    depth = 1
    for end in range(start, len(source)):
        depth += (source[end] == "{") - (source[end] == "}")
        if depth == 0:
            return source[start:end]
    raise AssertionError("unclosed function")


def ordered(text: str, *parts: str) -> None:
    cursor = 0
    for part in parts:
        cursor = text.index(part, cursor) + len(part)


@pytest.mark.parametrize("ack,book_ok,positions,pending", tuple(product((False, True), repeat=4)))
def test_extracted_close_proof(ack, book_ok, positions, pending):
    expression = re.search(r"return (.*);", body("Probe_CloseVerified"))[1]
    expression = expression.replace("&&", " and ")
    assert eval(expression, {"__builtins__": {}}, locals()) == (
        ack and book_ok and positions == 0 and pending == 0
    )


def test_default_and_tester_admission():
    source = SOURCE.read_text(encoding="utf-8")
    assert "input ENUM_PROBE_MODE InpProbeMode = BRACKET_ONLY;" in source
    init = body("OnInit")
    ordered(init, "MQL_TESTER", "InpProbeMode != BRACKET_ONLY", "Context_Init")
    assert "InpProbeMode != CLOSE_ONLY" in init
    tick = body("OnTick")
    ordered(tick, "if(g_halted)", "if(g_attempted)", "InpProbeMode != BRACKET_ONLY && g_ready",
            "Probe_Manage();", "return;", "Trade_OpenLongPostFillBracket")
    assert source.count("Trade_OpenLongPostFillBracket(") == 1
    assert "Trade_OpenLongPostFillBracket(g_ctx, lot, requested_sl, reward_multiple)" in tick
    ordered(tick, "Trade_ReadOwnBook", "positions != 0 || pending != 0", "g_attempted = true;",
            "Trade_OpenLongPostFillBracket", "result != TRADE_BRACKET_FINALIZED",
            "Probe_Capture(requested_sl, tick_size)")
    assert "const double lot = 0.01;" in tick
    for forbidden in ("Trade_OpenLong(", "Trade_OpenShort(", "Trade_CloseAllOwn(", "CTrade",
                      "PositionClose(", "Trade_Tighten", "g_attempted = false;"):
        assert forbidden not in tick


def test_checked_readiness_and_identity():
    capture = body("Probe_Capture")
    ordered(capture, "Trade_ReadOwnBook", "positions != 1 || pending != 0",
            "Trade_ReadSingleOwnStop", "Probe_Valid", "g_initial = observed;", "g_ready = true;")
    valid = body("Probe_Valid")
    for field in ("ticket > 0", "identifier > 0", "side == POSITION_TYPE_BUY",
                  "volume == 0.01", "opened > 0.0", "tp > value.opened", "sl > 0.0"):
        assert field in valid
    identity = body("Probe_SameIdentity")
    for field in ("ticket", "identifier", "side", "volume", "opened", "tp"):
        assert f"value.{field} == g_initial.{field}" in identity
    assert "value.sl >= g_initial.sl" in identity


@pytest.mark.parametrize("field", ("ticket", "identifier", "side", "volume", "opened", "tp", "sl"))
def test_extracted_identity_refuses_churn(field):
    from types import SimpleNamespace

    baseline = dict(ticket=10, identifier=20, side=0, volume=0.01, opened=3000, tp=3003, sl=2999)
    initial = SimpleNamespace(**baseline)
    changed = dict(baseline)
    changed[field] -= 1
    expression = re.search(r"return ([\s\S]*?);", body("Probe_SameIdentity"))[1]
    expression = expression.replace("&&", " and ")
    expression = " ".join(expression.split())
    scope = {"g_initial": initial, "Probe_Valid": lambda value: True}
    assert eval(expression, {"__builtins__": {}}, dict(scope, value=initial))
    assert not eval(expression, {"__builtins__": {}},
                    dict(scope, value=SimpleNamespace(**changed)))


def test_close_order_and_absorbing_terminal():
    manage = body("Probe_Manage")
    ordered(manage, "Trade_IsBlocked()", "Trade_ReadOwnBook", "positions == 0 && pending == 0",
            'Probe_Halt("flat_unobserved_close")', "positions != 1 || pending != 0",
            "Trade_ReadOwnStopByTicket", "Probe_SameIdentity", "g_ready = false;",
            "const bool ack = Trade_CloseOwn(g_ctx, g_initial.ticket);",
            "const bool book_ok = Trade_ReadOwnBook", "Probe_CloseVerified(ack, book_ok",
            'Probe_Halt("close_verified")')
    assert SOURCE.read_text(encoding="utf-8").count("Trade_CloseOwn(") == 1
    halt = body("Probe_Halt")
    ordered(halt, "g_halted = true;", "g_ready = false;", "Signal_Log")
    assert "g_halted = false" not in manage


def extracted(name, **values):
    """Evaluate only a closed literal return expression, never an MQL program."""
    import math

    expression = re.search(r"return ([\s\S]*?);", body(name))[1]
    expression = expression.replace("&&", " and ").replace("||", " or ")
    expression = expression.replace("!be", "not be")
    expression = " ".join(expression.split())
    constants = {}
    for key, value in re.findall(r"const double (PROBE_\w+) = (.*);", SOURCE.read_text()):
        constants[key] = eval(value, {"__builtins__": {}}, constants)
    return eval(expression, {"__builtins__": {}},
                dict(MathIsValidNumber=math.isfinite, MathAbs=abs, **constants, **values))


@pytest.mark.parametrize("span,tick,expected", [
    (3.50, .01, False), (3.51, .01, False), (3.52, .01, True),
    (4, 0, False), (4, -1, False), (float("nan"), .01, False),
    (float("inf"), .01, False), (4, float("nan"), False),
])
def test_extracted_management_reachability(span, tick, expected):
    assert extracted("Probe_Reachable", span=span, tick_size=tick) == expected


@pytest.mark.parametrize("rr,ask,sl,expected", [
    (3, 3000, 2999, 3), (4, 3000, 2999, 4), (4, 2999.5, 2999, 2),
])
def test_extracted_planned_span(rr, ask, sl, expected):
    assert extracted("Probe_PlannedSpan", rr=rr, ask=ask, sl=sl) == expected


@pytest.mark.parametrize("rr", [0, -1, float("nan"), float("inf")])
def test_extracted_reward_refusals(rr):
    assert not extracted("Probe_RewardValid", rr=rr)


@pytest.mark.parametrize("be,profit,expected", [
    (False, 2.49, False), (False, 2.5, True), (True, 3.49, False),
    (True, 3.5, True), (False, -1, False), (True, float("nan"), False),
])
def test_extracted_phase_thresholds(be, profit, expected):
    assert extracted("Probe_Triggered", be=be, profit=profit) == expected


@pytest.mark.parametrize("be,trail,flat,expected", [
    (False, False, True, False), (True, False, True, False),
    (True, True, False, False), (True, True, True, True),
])
def test_extracted_full_coverage(be, trail, flat, expected):
    assert extracted("Probe_ManagementVerified", be=be, trail=trail, flat=flat) == expected


def test_management_bindings_and_order():
    source = SOURCE.read_text(encoding="utf-8")
    assert "BRACKET_ONLY, CLOSE_ONLY, MANAGEMENT" in source
    assert "input double InpProbeRewardMultiple = 3.0;" in source
    tick = body("OnTick")
    ordered(tick, "Probe_RewardValid(InpProbeRewardMultiple)", "Probe_Reachable(Probe_PlannedSpan",
            "g_attempted = true;", "Trade_OpenLongPostFillBracket")
    assert "InpProbeMode == MANAGEMENT ? InpProbeRewardMultiple : 3.0" in tick
    capture = body("Probe_Capture")
    ordered(capture, "g_initial = observed;", "Probe_Reachable(observed.tp - observed.opened",
            "g_unobservable = true;", "g_ready = true;")
    manage = body("Probe_Manage")
    ordered(manage, "Probe_SameIdentity", "Probe_ManagementTick(observed)", "Trade_CloseOwn")
    step = body("Probe_ManagementTick")
    ordered(step, "g_observations++", "PROBE_MAX_TICKS", "SymbolInfoTick", "Probe_Triggered",
            "Trade_StopOnTickGrid", "Trade_TightenOwnStopByTicket", "Trade_ReadOwnBook",
            "Probe_StableIdentity(after)", "Probe_TargetMatches", "g_initial.sl = after.sl;",
            "g_be_observed = true;")
    assert "return true;" in step  # consume tick after BE; never BE and trail together
    assert "target <= observed.sl" in step
    assert "observed.sl != g_initial.sl" in manage
    assert "Probe_ManagementVerified(g_be_observed, g_trail_observed, true)" in manage
    assert "management_milestones_unobserved" in manage
    assert "value.sl < value.opened" not in body("Probe_StableIdentity")
    assert "g_initial.tp =" not in source
    assert source.count("Trade_TightenOwnStopByTicket(") == 1
    assert "Trade_TightenOwnStop(" not in source
    assert "!tightened || !Trade_ReadOwnBook" in step
    assert "after.sl <= observed.sl" in step
    assert "!MathIsValidNumber(quote.bid) || quote.bid <= 0.0" in step
    assert "quote.bid - observed.opened" in step
    assert "g_be_observed ? quote.bid - PROBE_TRAIL : observed.opened" in step
    assert "g_unobservable || (g_be_observed && g_trail_observed)" in step
    assert "g_observations >= PROBE_MAX_TICKS" in step
    assert "const int PROBE_MAX_TICKS = 4096;" in source


@pytest.mark.parametrize("sl,target,tick,expected", [
    (3000, 3000, .01, True), (3000 + 1e-10, 3000, .01, True),
    (3000 + 1e-5, 3000, .01, False), (float("nan"), 3000, .01, False),
])
def test_extracted_target_readback_tolerance(sl, target, tick, expected):
    assert extracted("Probe_TargetMatches", sl=sl, target=target, tick_size=tick) == expected


@pytest.mark.parametrize("offset,expected", [(0, True), (1, True), (.01, False)])
def test_initial_capture_uses_actual_tolerant_readback(offset, expected):
    import math

    capture = body("Probe_Capture")
    assert "observed.sl != requested_sl" not in capture
    match = re.search(r"!Probe_TargetMatches\(([^)]+)\)", capture)
    assert match, "capture must consume the checked tick-relative predicate"
    assert match[1] == "observed.sl, requested_sl, tick_size"
    sl = 2999.0 + (math.ulp(2999.0) if offset == 1 else offset)
    assert extracted("Probe_TargetMatches", sl=sl, target=2999.0, tick_size=.01) == expected
    ordered(capture, match[0], "g_initial = observed;", "g_ready = true;")
    assert "observed.sl != g_initial.sl" in body("Probe_Manage")
    ordered(body("OnTick"), "tick_size <= 0.0", "Probe_Capture(requested_sl, tick_size)")


def test_stops_metadata_failure_halts_before_dependent_admission():
    tick = body("OnTick")
    getter = "SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL, stops_level)"
    assert "SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL)" not in tick
    ordered(tick, "long stops_level = 0;", "if(!" + getter,
            'Probe_Halt("stops_level_unconfirmed");', "return;", "minimum_ticks",
            "Probe_Reachable(Probe_PlannedSpan", "g_attempted = true;",
            "Trade_OpenLongPostFillBracket")
    assert re.search(r'if\(!' + re.escape(getter)
                     + r'\)\s*\{\s*Probe_Halt\("stops_level_unconfirmed"\);\s*return;\s*\}', tick)
    assert "stops_level < 0" in tick  # successful zero remains admissible
    ordered(body("OnTick"), "if(g_halted)", "return;", getter)
    assert "g_halted = true;" in body("Probe_Halt")


def test_stable_identity_remains_checked_after_be():
    from types import SimpleNamespace

    initial = SimpleNamespace(ticket=1, identifier=2, side=0, volume=.01,
                              opened=3000, sl=3000, tp=3005)
    scope = dict(value=initial, g_initial=initial, POSITION_TYPE_BUY=0)
    scope["Probe_Valid"] = lambda value: extracted(
        "Probe_Valid", value=value, POSITION_TYPE_BUY=0)
    assert extracted("Probe_StableIdentity", **scope)
    for field, invalid in (("ticket", 0), ("identifier", 0), ("side", 1),
                           ("volume", .02), ("opened", 3001), ("tp", 3006)):
        changed = SimpleNamespace(**vars(initial))
        setattr(changed, field, invalid)
        assert not extracted("Probe_StableIdentity", **dict(scope, value=changed))
