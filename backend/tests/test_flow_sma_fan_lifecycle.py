"""Source contracts, not MQL execution or broker proof, for a portable EA example."""
import json
import re
from pathlib import Path

import pytest

from rtb.dependency_timeframes import timeframe_portable
from rtb.flow.models import StrategyDesign
from rtb.flow.staticcheck import run_static_checks
from rtb.tester.attestation import parse_mql_dependency_plan

ROOT = Path(__file__).resolve().parents[1] / "mql5/strategies/sma_two_groups_fan"
SOURCE = ROOT / "strategy.mq5"


def _block(source: str, marker: str) -> str:
    """Extract a block in this constrained fixture; not a production MQL parser."""
    start = source.index("{", source.index(marker))
    depth = 1
    for end in range(start + 1, len(source)):
        depth += (source[end] == "{") - (source[end] == "}")
        if depth == 0:
            return source[start + 1:end]
    raise AssertionError(f"Unclosed fixture block: {marker}")


@pytest.fixture
def source():
    return SOURCE.read_text(encoding="utf-8")


def test_held_management_does_not_bypass_closed_bar_exit(source):
    body = _block(source, "void OnTick()")
    held = _block(body, "if(own == 1)")
    trailing_tail = held.split("Trade_TightenOwnStop(g_ctx, trail_sl)", 1)[1]
    assert "return;" not in trailing_tail
    closed_bar = _block(body, "if(new_bar)\n")
    assert "held_long && (cross_down || short_setup)" in closed_bar
    assert "held_short && (cross_up || long_setup)" in closed_bar
    assert "Trade_CloseAllOwn(g_ctx)" in closed_bar


def test_expiry_and_invalidation_precede_entry_dispatch(source):
    body = _block(source, "void OnTick()")
    expiry = body.index("g_arm_age > pending_expiry_bars")
    for side in ("Long", "Short"):
        assert expiry < body.index(f"Trade_Open{side}(g_ctx")
    closed_bar = _block(body, "if(new_bar)\n")
    cancellation = _block(closed_bar, "if(g_arm_side != 0)")
    assert body.count("g_arm_age++;") == 1
    assert "if(new_bar && g_arm_side != 0) g_arm_age++;" in body
    assert body.index("g_arm_age++;") < body.index("CopyBuffer(")
    assert "g_arm_age > pending_expiry_bars" in cancellation
    assert "g_arm_age >= pending_expiry_bars" not in cancellation
    assert "g_arm_side == 1 && (cross_down || short_setup)" in cancellation
    assert "g_arm_side == -1 && (cross_up || long_setup)" in cancellation
    assert "g_arm_side = 0;" in cancellation


def test_failed_bar_reads_cannot_authorize_stale_entry(source):
    body = _block(source, "void OnTick()")
    assert body.count("Context_IsNewBar(g_ctx)") == 1
    assert "if(new_bar) g_bar_ready = false;" in body
    closed_bar = _block(body, "if(new_bar)\n")
    assert closed_bar.rstrip().endswith("g_bar_ready = true;")
    assert closed_bar.index("CopyBuffer(") < closed_bar.index("g_bar_ready = true;")
    guard = (
        "if(own != 0 || pending != 0 || g_uncertain || !g_bar_ready "
        "|| Trade_IsBlocked()) return;"
    )
    for side in ("Long", "Short"):
        assert body.index(guard) < body.index(f"Trade_Open{side}(g_ctx")


def test_close_readback_precedes_rearming_and_dispatch(source):
    body = _block(source, "void OnTick()")
    close = _block(body, "if(exit_long || exit_short)")
    assert "if(Trade_CloseAllOwn(g_ctx) < 1)" in close
    assert "Trade_ReadOwnBook(g_ctx, after, after_pending)" in close
    assert close.index("if(after != 0 || after_pending != 0) return;") < close.index("own = 0;")
    assert 'if(own == 0 && signal == "long")' in body
    assert 'else if(own == 0 && signal == "short")' in body
    assert body.index("Trade_CloseAllOwn(g_ctx)") < body.index("g_bar_ready = true;")
    assert body.index("g_bar_ready = true;") < body.index("Trade_OpenLong(g_ctx")


def test_intra_bar_entries_keep_actual_quote_sizing_and_consume_arm(source):
    body = _block(source, "void OnTick()")
    assert "if(!new_bar && g_held_side == 0 && g_arm_side == 0) return;" in body
    for predicate, side, distance in (
        ("if(g_arm_side == 1 && tick.ask >= g_arm_level)", "Long", "tick.ask - g_arm_sl"),
        ("if(g_arm_side == -1 && tick.bid <= g_arm_level)", "Short", "g_arm_sl - tick.bid"),
    ):
        entry = _block(body, predicate)
        assert distance in entry
        assert "Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, dist)" in entry
        assert entry.index("g_arm_side = 0;") < entry.index(f"Trade_Open{side}")
        assert f"if(!Trade_Open{side}(g_ctx, entry_lot, g_arm_sl, 0.0))" in entry


def test_trailing_is_an_atr_multiple_and_other_rules_are_retained(source):
    for declaration in (
        "input double trail_atr_mult = 2.0;", "input double flat_atr_mult = 0.5;",
        "input int pending_expiry_bars = 3;", "input double InpRiskPerTrade = 50.0;",
        "input int InpMaxPositions = 1;", "const double MIN_SL_POINTS = 50.0;",
        "const double TRAIL_MIN_STEP_POINTS = 5.0;",
        "tick.bid - trail_atr_mult * g_trail_atr", "tick.ask + trail_atr_mult * g_trail_atr",
        "if(g_trail_atr > 0.0 && better && snap.sl > 0.0)",
        "if(!Trade_TightenOwnStop(g_ctx, trail_sl))",
    ):
        assert declaration in source
    assert "trail_points" not in source
    body = _block(source, "void OnTick()")
    held = _block(body, "if(own == 1)")
    assert "g_trail_atr > 0.0" in held
    closed_bar = _block(body, "if(new_bar)\n")
    cache = closed_bar.index("g_trail_atr = atr[0];")
    assert closed_bar.index("CopyBuffer(g_atr, 0, 1, 1, atr)") < cache
    assert cache < closed_bar.index("g_bar_ready = true;")


def test_design_example_declares_atr_trailing_parameter():
    document = json.loads((ROOT / "design.example.json").read_text(encoding="utf-8"))
    parameters = {p["name"]: p for p in document["parameters"]}
    assert "trail_points" not in parameters
    trail = parameters["trail_atr_mult"]
    assert (trail["type"], trail["default"], trail["optimizable"]) == ("double", 2.0, True)
    assert trail["minimum"] <= 1.5 and trail["maximum"] >= 3.0
    assert "Revision 3" in document["behavior"]


def test_checked_exit_example_references_observation_not_signal_intent(source):
    document = json.loads((ROOT / "design.example.json").read_text(encoding="utf-8"))
    example = next(e for e in document["acceptance_examples"] if e["example_id"] == "checked-exit")
    assert example["expected_exit"] is True
    assert example["conditions"] == {"exit_checked": 1, "exit_requested": 1}
    assert "exit=%d;exit_checked=1;exit_requested=%d" in source
    close = _block(source, "if(exit_long || exit_short)")
    refusal = close.index("if(after != 0 || after_pending != 0) return;")
    assert refusal < close.index("exited = true;")


def test_generic_lifecycle_guide_link_resolves():
    readme = ROOT / "README.md"
    links = re.findall(r"\]\(([^)]+)\)", readme.read_text(encoding="utf-8"))
    guide = next(link for link in links if "EA_LIFECYCLE_VERIFICATION.md" in link)
    assert (readme.parent / guide).resolve().is_file()


@pytest.mark.parametrize(
    "symbol,timeframe", [("EURUSD", "H1"), ("XAUUSD", "M15"), ("USDJPY", "H4")]
)
def test_public_static_checks_and_dependency_portability(source, symbol, timeframe):
    document = json.loads((ROOT / "design.example.json").read_text(encoding="utf-8"))
    document["market"] = {"symbol": symbol, "timeframe": timeframe}
    design = StrategyDesign.model_validate(document)
    report = run_static_checks(source, design, require_dependency_declarations=True)
    assert report.passed, report.findings
    assert timeframe_portable(source)
    probes, _ = parse_mql_dependency_plan(source, run_timeframe=timeframe)
    assert len(probes) == 13
    market_literals = ("EURUSD", "XAUUSD", "USDJPY", "PERIOD_H1", "PERIOD_M15")
    assert not any(token in source for token in market_literals)
