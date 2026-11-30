"""EA13 source contract; these checks are not native execution evidence."""
import re
from pathlib import Path

import pytest

from rtb.dependency_timeframes import timeframe_portable
from rtb.flow.models import StrategyDesign
from rtb.flow.staticcheck import run_static_checks
from rtb.tester.attestation import instrument_mql_lifecycle, parse_mql_dependency_plan

SOURCE = Path(__file__).parents[1] / "mql5/strategies/ea13_hastoch/ea13_hastoch.mq5"
DESIGN = SOURCE.with_name("design.example.json")


@pytest.mark.parametrize("period", ["M15", "H1"])
def test_chart_relative_observations(period):
    source = SOURCE.read_text(encoding="utf-8")
    assert timeframe_portable(source)
    probes, manifest = parse_mql_dependency_plan(source, run_timeframe=period)
    assert {(p.handle, p.buffer, p.shift) for p in probes} == {("g_atr", 0, 1)}
    instrumented = instrument_mql_lifecycle(
        source, generation_input_sha256="a" * 64, dependencies=probes, run_timeframe=period
    )
    assert parse_mql_dependency_plan(instrumented, run_timeframe=period) == (probes, manifest)


def test_static_checks_and_design():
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
    for fragment in (
        "StochLevel = 40", "MinCounterBars = 4", "StochPeriod = 14", "StochSmooth = 7",
        "StochSignal = 3", "SlLookback = 5", "SlAtrBuffer = 0.1", "RewardRisk = 2.0",
        "CooldownBars = 6", "VolatileAtrMult = 1.8", "VolatileLookback = 100",
        "InpRiskPerTrade = 50.0", "HA_WARMUP = 300", "StochLevel > 60",
        "(bars[h].open + bars[h].high + bars[h].low + bars[h].close) / 4.0",
        "ha_open = (ha_open + ha_close) / 2.0",
        "(bars[HA_WARMUP - 1].open + bars[HA_WARMUP - 1].close) / 2.0",
        "(rates[t].close - lowest) / range * 100.0", "SmoothedK(bars, 2)",
        "bear_run >= MinCounterBars && ha_bull_1 == 1 && ha_bull_0 == 1",
        "bull_run >= MinCounterBars && ha_bear_1 == 1 && ha_bear_0 == 1",
        "stoch_k <= StochLevel", "stoch_k >= 100 - StochLevel",
        "iATR(_Symbol, _Period, 14)", "atr[0] > VolatileAtrMult * (sum / VolatileLookback)",
        "extreme - side * SlAtrBuffer * atr[0]", "entry + side * RewardRisk * distance",
        "Risk_LotForCashRisk",
    ):
        assert fragment in source
    assert "iStochastic" not in source
    assert source.count("if(result == TRADE_MARKET_FILLED) g_entry_bar = current;") == 2
