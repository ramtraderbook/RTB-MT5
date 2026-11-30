"""EA11 source contract; these checks are not native execution evidence."""
import re
from pathlib import Path

import pytest

from rtb.dependency_timeframes import timeframe_portable
from rtb.flow.models import StrategyDesign
from rtb.flow.staticcheck import run_static_checks
from rtb.tester.attestation import instrument_mql_lifecycle, parse_mql_dependency_plan

SOURCE = Path(__file__).parents[1] / "mql5/strategies/ea11_bbrevert/ea11_bbrevert.mq5"
DESIGN = SOURCE.with_name("design.example.json")


@pytest.mark.parametrize("period", ["M15", "H1", "H4", "D1"])
def test_chart_relative_observations(period):
    source = SOURCE.read_text(encoding="utf-8")
    assert timeframe_portable(source)
    probes, manifest = parse_mql_dependency_plan(source, run_timeframe=period)
    assert {(p.handle, p.buffer, p.shift) for p in probes} == {
        ("g_bands", 0, 1), ("g_bands", 1, 1), ("g_bands", 2, 1),
        ("g_rsi", 0, 1), ("g_adx", 0, 1), ("g_atr", 0, 1),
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
        "BbPeriod = 20", "BbDeviation = 2.0", "AdxMax = 20.0", "CooldownBars = 6",
        "VolatileAtrMult = 1.5", "VolatileLookback = 100", "RsiBuyMax = 40.0",
        "RsiSellMin = 60.0", "SlAtrBuffer = 0.3", "MinRiskAtr = 0.5",
        "MaxRiskAtr = 3.0", "MinRR = 1.0", "InpRiskPerTrade = 50.0",
        "atr[0] > VolatileAtrMult * (sum / VolatileLookback)",
        "bars[1].low < lower[0]", "bars[1].high > upper[0]",
        "distance < MinRiskAtr * atr[0]", "distance > MaxRiskAtr * atr[0]",
        "reward / distance < MinRR", "Risk_LotForCashRisk",
    ):
        assert fragment in source
    assert source.count("if(result == TRADE_MARKET_FILLED) g_entry_bar = current;") == 2
