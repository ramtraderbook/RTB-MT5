"""Source contracts, not MQL execution or broker proof, for the 4UJ SMA48/ATR example."""
import json
from pathlib import Path

import pytest

from rtb.dependency_timeframes import timeframe_portable
from rtb.flow.models import StrategyDesign
from rtb.flow.staticcheck import run_static_checks
from rtb.tester.attestation import parse_mql_dependency_plan

ROOT = Path(__file__).resolve().parents[1] / "mql5/strategies/four_uj_sma48_atr_cross"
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


@pytest.fixture
def design_document():
    return json.loads((ROOT / "design.example.json").read_text(encoding="utf-8"))


def test_entry_rules_match_the_approved_interpretation(source):
    for rule in (
        "bool atr_up = atr[1] <= ma_prev && atr[0] > ma_now;",
        "bool atr_dn = atr[1] >= ma_prev && atr[0] < ma_now;",
        "bool above = bars[0].close > sma[0];",
        "bool below = bars[0].close < sma[0];",
        "bool flat = MathAbs(sma[0] - sma[SLOPE_BARS]) < flat_atr_mult * atr[0];",
        "bool spec = (bars[0].high - bars[0].low) > spec_atr_mult * atr[0];",
        "bool long_setup = above && atr_up && !flat && !spec;",
        "bool short_setup = below && atr_dn && !flat && !spec;",
        "const int SMA_PERIOD = 48;", "const int ATR_PERIOD = 14;",
        "const int ATR_MA_PERIOD = 14;", "const int SLOPE_BARS = 4;",
    ):
        assert rule in source


def test_stop_target_breakeven_and_risk(source):
    for rule in (
        "input double tp_pips = 110.0;", "input double be_trigger_pips = 27.5;",
        "input double sl_min_pips = 25.0;", "input double InpRiskPerTrade = 50.0;",
        "input int InpMaxPositions = 1;",
        "OnGrid(MathMin(bars[0].low, long_entry - sl_min_pips * pip))",
        "OnGrid(MathMax(bars[0].high, short_entry + sl_min_pips * pip))",
        "OnGrid(long_entry + tp_pips * pip)", "OnGrid(short_entry - tp_pips * pip)",
        "Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, long_dist)",
        "Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, short_dist)",
        "if(!Trade_OpenLong(g_ctx, lot, long_sl, long_tp))",
        "if(!Trade_OpenShort(g_ctx, lot, short_sl, short_tp))",
        "return (_Digits == 3 || _Digits == 5) ? 10.0 * _Point : _Point;",
    ):
        assert rule in source
    held = _block(_block(source, "void OnTick()"), "if(own == 1)")
    assert "double be_sl = OnGrid(snap.opened);" in held
    assert "if(!Trade_TightenOwnStop(g_ctx, be_sl))" in held
    assert "bool tighter = held_side == 1 ? be_sl > snap.sl : be_sl < snap.sl;" in held
    # Breakeven management never bypasses the closed-bar exit.
    assert "return;" not in held.split("Trade_TightenOwnStop(g_ctx, be_sl)", 1)[1]


def test_exit_reversal_and_atr_cross_alone_does_not_close(source):
    body = _block(source, "void OnTick()")
    assert "bool exit_long = held_long && (below || short_setup);" in body
    assert "bool exit_short = held_short && (above || long_setup);" in body
    assert "atr_dn" not in body.split("bool exit_long", 1)[1].split(";", 1)[0]
    close = _block(body, "if(exit_long || exit_short)")
    assert "if(Trade_CloseAllOwn(g_ctx) < 1)" in close
    assert close.index("if(after != 0 || after_pending != 0) return;") < close.index("own = 0;")
    assert "exited = true;" in close
    # A reversal enters only after the checked flat readback; one position at a time.
    assert "bool can_trade = !g_uncertain && !Trade_IsBlocked() && own == 0;" in body
    assert body.index("Trade_CloseAllOwn(g_ctx)") < body.index("Trade_OpenLong(g_ctx")
    assert body.index("Trade_CloseAllOwn(g_ctx)") < body.index("Trade_OpenShort(g_ctx")


def test_one_signal_eval_record_per_bar_before_entry(source):
    body = _block(source, "void OnTick()")
    assert body.count('"SIGNAL_EVAL"') == 1
    record = body.index('"SIGNAL_EVAL"')
    assert body.index("exited = true;") < record < body.index("Trade_OpenLong(g_ctx")
    assert "exit=%d;exit_requested=%d" in source
    assert "if(!new_bar) return;" in body
    assert body.index("if(!new_bar) return;") < body.index("CopyBuffer(")


def test_design_examples_reference_emitted_fields(source, design_document):
    record = source[source.index('"SIGNAL_EVAL", StringFormat("'):]
    record = record.split('"', 4)[3]
    emitted = {part.split("=", 1)[0] for part in record.split(";")}
    for example in design_document["acceptance_examples"]:
        assert set(example["conditions"]) <= emitted, example["example_id"]
    parameters = {p["name"]: p for p in design_document["parameters"]}
    assert (parameters["tp_pips"]["default"], parameters["tp_pips"]["step"]) == (110.0, 10.0)
    assert (parameters["be_trigger_pips"]["default"],
            parameters["be_trigger_pips"]["step"]) == (27.5, 2.5)
    assert parameters["tp_pips"]["optimizable"] and parameters["be_trigger_pips"]["optimizable"]
    assert not parameters["sl_min_pips"]["optimizable"]
    for name, parameter in parameters.items():
        assert f"input {parameter['type']} {name} = " in source


@pytest.mark.parametrize(
    "symbol,timeframe", [("EURUSD", "H1"), ("EURUSD", "M15"), ("USDJPY", "H4")]
)
def test_public_static_checks_and_dependency_portability(source, design_document, symbol,
                                                         timeframe):
    design_document["market"] = {"symbol": symbol, "timeframe": timeframe}
    design = StrategyDesign.model_validate(design_document)
    report = run_static_checks(source, design, require_dependency_declarations=True)
    assert report.passed, report.findings
    assert timeframe_portable(source)
    probes, _ = parse_mql_dependency_plan(source, run_timeframe=timeframe)
    assert len(probes) == 2
    market_literals = ("EURUSD", "USDJPY", "PERIOD_H1", "PERIOD_M15", "PERIOD_H4")
    assert not any(token in source for token in market_literals)
