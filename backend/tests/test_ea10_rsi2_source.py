"""EA10 source contract; these checks are not native execution evidence."""
import re
from pathlib import Path

import pytest

from rtb.dependency_timeframes import timeframe_portable
from rtb.flow.models import StrategyDesign
from rtb.flow.staticcheck import run_static_checks
from rtb.tester.attestation import instrument_mql_lifecycle, parse_mql_dependency_plan

SOURCE = Path(__file__).parents[1] / "mql5/strategies/ea10_rsi2/ea10_rsi2.mq5"
DESIGN = SOURCE.with_name("design.example.json")


@pytest.mark.parametrize("period", ["M15", "H1"])
def test_chart_relative_observations(period):
    source = SOURCE.read_text(encoding="utf-8")
    assert timeframe_portable(source)
    probes, manifest = parse_mql_dependency_plan(source, run_timeframe=period)
    assert {(p.handle, p.buffer, p.shift) for p in probes} == {
        ("g_rsi", 0, 1), ("g_ema", 0, 1), ("g_atr", 0, 1),
    }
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
        "Direction = 0", "RsiLo = 8", "SlAtrMult = 1.5", "RewardRisk = 1.0",
        "CooldownBars = 6", "VolatileAtrMult = 1.8", "VolatileLookback = 100",
        "InpRiskPerTrade = 50.0", "100 - RsiLo", "iRSI(_Symbol, _Period, 2, PRICE_CLOSE)",
        "iMA(_Symbol, _Period, 200, 0, MODE_EMA, PRICE_CLOSE)",
        "iATR(_Symbol, _Period, 14)", "atr[0] > VolatileAtrMult * (sum / VolatileLookback)",
        "rsi[0] < RsiLo", "rsi[0] > hi", "bars[1].close > ema[0]",
        "bars[1].close < ema[0]", "Risk_LotForCashRisk",
    ):
        assert fragment in source
    assert source.count("if(result == TRADE_MARKET_FILLED) g_entry_bar = current;") == 2
