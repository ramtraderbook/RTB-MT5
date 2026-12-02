"""EA31337 contracts; native execution requires separate verification."""
import math
import re
from pathlib import Path

import pytest

from rtb.dependency_timeframes import timeframe_portable
from rtb.flow.models import StrategyDesign
from rtb.flow.staticcheck import run_static_checks
from rtb.flow.validator import validate_strategy_design_for_registration
from rtb.tester.attestation import parse_mql_dependency_plan

SOURCE = Path(__file__).parents[1] / "mql5/strategies/ea31337_rsi/ea31337_rsi.mq5"
DESIGN = SOURCE.with_name("design.example.json")


@pytest.mark.parametrize("period", ["M15", "H1"])
def test_portable_dependency(period):
    source = SOURCE.read_text(encoding="utf-8")
    assert timeframe_portable(source)
    probes, _ = parse_mql_dependency_plan(source, run_timeframe=period)
    assert {(p.handle, p.buffer, p.shift) for p in probes} == {("g_rsi", 0, 1)}


def test_design_and_static_gate():
    design = StrategyDesign.model_validate_json(DESIGN.read_text(encoding="utf-8"))
    assert {p.name for p in design.parameters if p.optimizable} == {
        "RsiPeriod", "OpenLevel", "CloseLossPips", "CloseTimeBars"
    }
    assert math.prod(int((p.maximum - p.minimum) / p.step) + 1
                     for p in design.parameters if p.optimizable) == 81
    validate_strategy_design_for_registration(design)
    report = run_static_checks(SOURCE.read_text(encoding="utf-8"), design,
                               require_dependency_declarations=True)
    assert report.passed, report


def test_source_contract():
    source = SOURCE.read_text(encoding="utf-8")
    for fragment in ("RsiPeriod = 16", "RsiAppliedPrice = PRICE_WEIGHTED", "OpenLevel = 24",
                     "CloseLevel = 24", "CloseLossPips = 80", "CloseProfitPips = 80",
                     "CloseTimeBars = 30", "MaxSpreadPips = 4", "RiskUsd = 50",
                     "Trade_OpenLongChecked", "Trade_OpenShortChecked", "Trade_CloseAllOwn"):
        assert fragment in source
    code = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("//"))
    assert not re.search(r"EURUSD|PERIOD_(M|H|D|W)\d*\b|D'\d{4}", code)


def test_restart_and_bar_age_source_contract():
    source = SOURCE.read_text(encoding="utf-8")
    assert "g_entry_bar==0" in source
    assert "iBarShift(_Symbol,_Period,g_entry_bar,true)" in source
    assert "result==TRADE_MARKET_FILLED" in source
    assert "g_entry_bar=iTime(_Symbol,_Period,0)" in source
    assert not re.search(
        r"\b(?:PositionSelectByTicket|PositionGetInteger|GlobalVariable\w*)\s*\(", source
    )


def test_signal_and_execution_source_contract():
    source = SOURCE.read_text(encoding="utf-8")
    for fragment in (
        "CopyBuffer(g_rsi,0,1,3,rsi)",
        "rsi[0]<50-OpenLevel && rsi[0]>rsi[1] && change>OpenLevel/10.0",
        "rsi[0]>50+OpenLevel && rsi[0]<rsi[1] && change<OpenLevel/10.0",
        "rsi[0]>50+CloseLevel && rsi[0]<rsi[1] && change<CloseLevel/10.0",
        "rsi[0]<50-CloseLevel && rsi[0]>rsi[1] && change>CloseLevel/10.0",
        "held>=CloseTimeBars", "if(!opposite) return", "own!=0 || pending!=0",
        "tick.ask-tick.bid>MaxSpreadPips*pip",
        "Risk_LotForCashRisk(g_ctx,RiskUsd*tickvalue/lossvalue,distance/_Point)",
        "(_Digits==3 || _Digits==5) ? 10*_Point : _Point",
    ):
        assert fragment in source
