"""EA09 failbreak source portability contract; not native execution evidence."""
import re
from pathlib import Path

import pytest

from rtb.dependency_timeframes import timeframe_portable
from rtb.flow.models import StrategyDesign
from rtb.flow.staticcheck import run_static_checks
from rtb.tester.attestation import instrument_mql_lifecycle, parse_mql_dependency_plan

SOURCE = Path(__file__).parents[1] / "mql5/strategies/ea09_failbreak/ea09_failbreak.mq5"
DESIGN = SOURCE.with_name("design.example.json")


@pytest.mark.parametrize("period", ["M15", "H1", "H4", "D1"])
def test_chart_relative_observations(period):
    source = SOURCE.read_text(encoding="utf-8")
    assert timeframe_portable(source)
    probes, manifest = parse_mql_dependency_plan(source, run_timeframe=period)
    assert {(p.indicator, p.timeframe, p.handle, p.buffer, p.shift) for p in probes} == {
        ("atr", "PERIOD_" + period, "g_atr", 0, 1),
        ("adx", "PERIOD_" + period, "g_adx", 0, 1),
    }
    assert set(manifest) == {("atr", period, 50), ("adx", period, 100)}
    instrumented = instrument_mql_lifecycle(source, generation_input_sha256="a" * 64,
                                             dependencies=probes, run_timeframe=period)
    assert parse_mql_dependency_plan(instrumented, run_timeframe=period) == (probes, manifest)


def test_static_checks_pass():
    design = StrategyDesign.model_validate_json(DESIGN.read_text(encoding="utf-8"))
    report = run_static_checks(SOURCE.read_text(encoding="utf-8"), design,
                               require_dependency_declarations=True)
    assert report.passed, report


def test_no_fixed_market_or_dates():
    source = SOURCE.read_text(encoding="utf-8")
    code = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("//"))
    assert not re.search(r"EURUSD|PERIOD_(M|H|D|W)\d*\b|D'\d{4}", code)
    assert "_Symbol" in code and "_Period" in code


def test_approved_rule_contract():
    source = SOURCE.read_text(encoding="utf-8")
    for default in ("LookbackBars = 32", "ReturnBars = 3", "RewardRisk = 1.8",
                    "CooldownBars = 8", "AtrPad = 0.15", "AdxThreshold = 25.0",
                    "InpRiskPerTrade = 50.0"):
        assert default in source
    # Most recent candidate first; strict break, no intervening reclaim, strict return.
    assert "for(int j = 2; j <= ReturnBars + 1; j++)" in source
    assert "bars[j].close >= extreme : bars[j].close <= extreme) continue" in source
    assert "bars[m].close > extreme : bars[m].close < extreme" in source
    assert "bars[1].close > extreme : bars[1].close < extreme" in source
    # Both sides qualifying, or a trending ADX, blocks the entry.
    assert "if(trend == 0 && raw_buy != raw_sell)" in source
    assert "adx[0] >= AdxThreshold" in source
    assert "iADXWilder(_Symbol, _Period, 14)" in source
    assert "extreme - side * AtrPad * atr[0]" in source
    assert "RewardRisk * distance" in source
    assert source.count("if(result == TRADE_MARKET_FILLED) g_entry_bar = current;") == 2
    assert "history[CooldownBars + 1].time < g_entry_bar" in source
