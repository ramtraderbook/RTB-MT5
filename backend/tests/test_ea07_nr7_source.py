"""EA07 source portability contract; not native execution evidence."""
import re
from pathlib import Path

import pytest

from rtb.dependency_timeframes import timeframe_portable
from rtb.optimization.config import OptimizationConfig
from rtb.optimization.grid import generate_optimization_grid
from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
from rtb.sensitivity.grid import generate_perturbation_grid
from rtb.tester.attestation import instrument_mql_lifecycle, parse_mql_dependency_plan

SOURCE = Path(__file__).parents[1] / "mql5/strategies/nr7/strategy.mq5"


@pytest.mark.parametrize("period", ["M15", "H1", "H4", "D1"])
def test_chart_relative_observations(period):
    source = SOURCE.read_text(encoding="utf-8")
    assert timeframe_portable(source)
    probes, manifest = parse_mql_dependency_plan(source, run_timeframe=period)
    assert {(p.indicator, p.timeframe, p.handle, p.buffer, p.shift) for p in probes} == {
        ("atr", "PERIOD_" + period, "g_atr", 0, 1),
        ("ema", "PERIOD_" + period, "g_ema", 0, 1),
        ("ema_prev", "PERIOD_" + period, "g_ema", 0, 6),
    }
    assert set(manifest) == {("atr", period, 100), ("ema", period, 56), ("ema_prev", period, 56)}
    instrumented = instrument_mql_lifecycle(source, generation_input_sha256="a" * 64,
                                             dependencies=probes, run_timeframe=period)
    assert parse_mql_dependency_plan(instrumented, run_timeframe=period) == (probes, manifest)


def test_stop_buffer_source_contract():
    source = SOURCE.read_text(encoding="utf-8")
    assert "input int stop_buffer_atr_x100 = 10;" in source
    init = source.split("int OnInit()", 1)[1].split("void OnDeinit", 1)[0]
    guard = ("if(stop_buffer_atr_x100 != 8 && stop_buffer_atr_x100 != 10 &&\n"
             "      stop_buffer_atr_x100 != 12)\n      return INIT_PARAMETERS_INCORRECT;")
    assert init.strip().startswith("{\n   " + guard)
    assert "double stop_buffer = stop_buffer_atr_x100 / 100.0;" in source
    assert ("double raw_sl = side == 1 ? bars[chosen].low - stop_buffer * atr[0] : "
            "bars[chosen].high + stop_buffer * atr[0];") in source
    assert 10 / 100.0 == 0.1
    assert "Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, distance / _Point)" in source


def test_fixed_optimization_and_oat_grid_fixture():
    # Grid behavior only; this is not the frozen campaign pipeline.
    base = {"stop_buffer_atr_x100": 10, "other": 42}
    optimization = generate_optimization_grid(base, OptimizationConfig(axes=()))
    sensitivity = generate_perturbation_grid(
        base,
        SensitivityConfig(perturbations=(
            ParameterPerturbation(name="stop_buffer_atr_x100", step=2, n_steps=1),
        )),
    )
    assert [point.params for point in optimization] == [base]
    assert [point.params for point in sensitivity] == [
        {"stop_buffer_atr_x100": value, "other": 42} for value in (10, 8, 12)
    ]
    assert base == {"stop_buffer_atr_x100": 10, "other": 42}


def test_oninit_chart_mode_dispatch():
    source = SOURCE.read_text(encoding="utf-8")
    init = source.split("int OnInit()", 1)[1].split("void OnDeinit", 1)[0]
    dispatch = re.search(
        r"if\(_Period == PERIOD_M15\).*?else return INIT_PARAMETERS_INCORRECT;",
        init,
        re.DOTALL,
    )
    assert dispatch is not None
    branches = re.findall(
        r"(?:if|else if)\(_Period == PERIOD_(\w+)\)\s*"
        r"\{\s*g_cooldown = (\d+);\s*g_rr = ([\d.]+);\s*\}",
        dispatch.group(),
    )
    assert branches == [
        ("M15", "10", "1.5"),
        ("H1", "6", "2.0"),
        ("H4", "6", "2.0"),
        ("D1", "4", "2.0"),
    ]
    assert init.index(dispatch.group()) < init.index("Context_Init(")


def test_fill_anchor_and_cooldown_source_contract():
    source = SOURCE.read_text(encoding="utf-8")
    assignments = re.findall(r"\bg_entry_bar\s*=\s*([^;]+);", source)
    assert assignments == ["0", "current", "current"]
    assert source.count("if(result == TRADE_MARKET_FILLED) g_entry_bar = current;") == 2
    assert "if(g_entry_bar != 0)" in source
    assert "history[g_cooldown - 1].time <= g_entry_bar" in source


def test_startup_observation_and_recoverable_clock_source_contract():
    source = SOURCE.read_text(encoding="utf-8")
    init = source.split("int OnInit()", 1)[1].split("void OnDeinit", 1)[0]
    tick = source.split("void OnTick()", 1)[1]
    assert "CopyRates(_Symbol, _Period, 0, 1, clock) == 1" in init
    assert "g_seen_bar = clock[0].time" in init
    assert "g_clock_synced = true" in init
    assert "{ g_clock_synced = false; return; }" in tick
    assert "if(!g_clock_synced)" in tick
    assert "if(current > g_seen_bar) g_seen_bar = current;" in tick
    assert "if(current <= g_seen_bar) return;" in tick
    assert tick.index("g_seen_bar = current; // Consume") < tick.index(
        "if(!Context_IsNewBar(g_ctx)) return;"
    )
    assert "if(!Trade_ReadOwnBook(g_ctx, own, pending)) return;" in tick
    assert tick.count("g_fault = true") == 2


def test_diagnostic_observations_are_evidence_only():
    source = SOURCE.read_text(encoding="utf-8")
    tick = source.split("void OnTick()", 1)[1]
    volatile = tick.split("if(atr[0] > 2.0 * (sum / 100.0))", 1)[1].split("int side =", 1)[0]
    assert "if(InpDiagnosticMode &&" in volatile
    assert "Trade_ReadOwnBook(g_ctx, own, pending)" in volatile
    assert "signal=none;own_count=%d;max_positions=%d;lot=0;volatile=1" in volatile
    assert "g_fault" not in volatile
    assert "      return;\n     }" in volatile
    for condition in ("bars[0].close > bars[chosen].high", "bars[0].close < bars[chosen].low",
                      "ema[0] > ema[5]", "ema[0] < ema[5]"):
        assert condition in tick.split("Signal_Log(g_ctx, \"SIGNAL_EVAL\"")[-1]
    assert "close_above_high=%d;close_below_low=%d;ema_rising=%d;ema_falling=%d;volatile=0" in tick
    assert tick.index("double lot = Risk_LotForCashRisk") < tick.rindex("Signal_Log(g_ctx")
    assert tick.rindex("Signal_Log(g_ctx") < tick.index("Trade_OpenLongChecked")


def test_indicator_missing_and_warmup_source_contract():
    source = SOURCE.read_text(encoding="utf-8")
    period = re.search(r"iATR\(_Symbol, _Period, (\d+)\)", source)
    window = re.search(r"CopyBuffer\(g_atr, 0, (\d+), (\d+), atr\)", source)
    minimum = re.search(r"BarsCalculated\(g_atr\) < (\d+)", source)
    assert period is not None and window is not None and minimum is not None
    shift, count = map(int, window.groups())
    # The oldest slot needs a predecessor close for its first true range.
    assert int(minimum[1]) == shift + count + int(period[1])
    assert "BarsCalculated(g_ema) < 56" in source
    assert "atr[a] == EMPTY_VALUE" in source
    assert "atr[a] < 0.0" in source
    assert "atr[a] <= 0.0" not in source
    assert "ema[0] == EMPTY_VALUE" in source
    assert "ema[5] == EMPTY_VALUE" in source
    assert "atr[0] > 2.0 * (sum / 100.0)" in source
