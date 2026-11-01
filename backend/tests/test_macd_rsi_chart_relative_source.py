"""Technical source contracts, not native compilation or trading-performance proof."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

from rtb.dependency_timeframes import timeframe_portable
from rtb.tester.attestation import (
    instrument_mql_lifecycle,
    mql_tick_attestation_source,
    parse_mql_dependency_plan,
)

_SOURCE = Path(__file__).parents[1] / "mql5" / "strategies" / "MacdRsiDailyTrend.mq5"
# These characterize revision 2, not git history or runtime evidence.
_INPUTS = "418d54e0639e9b14aa45c352916a6bbf3af7b513fa67cb6b1cc069d50e586ad8"
_INIT = "a3e37da152a41d201e0e72df0f113f2e320851289881636c1447bc76bcb1769e"
_DEINIT = "7f0abc92c86afbb28bb39675f4fa151aa3125c8efe3df628ac302b4b5babf6ff"
_TICK = "d346235e01d261e296af794d1481d3159bc275cb30b5f0e5ec7606d6702b797a"


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def test_technical_revision_preserves_trading_behavior_and_inputs():
    source = _SOURCE.read_text(encoding="utf-8")
    assert _digest("\n".join(s for s in source.splitlines() if s.startswith("input "))) == _INPUTS
    init = source.split("int OnInit()", 1)[1].split("void OnDeinit", 1)[0]
    init = init.replace("   const ENUM_TIMEFRAMES tf = (ENUM_TIMEFRAMES)_Period;\n", "")
    init = init.replace("_Symbol, tf,", "_Symbol, _Period,")
    assert _digest(re.sub(r"\s+", "", init)) == _INIT
    assert _digest(source.split("void OnDeinit", 1)[1].split("void OnTick()", 1)[0]) == _DEINIT
    assert _digest(source.split("void OnTick()", 1)[1]) == _TICK


@pytest.mark.parametrize("period", ["M30", "M15", "H1"])
def test_same_revision_resolves_all_observations_for_the_requested_chart(period):
    source = _SOURCE.read_text(encoding="utf-8")
    before = _SOURCE.read_bytes()
    assert timeframe_portable(source)
    probes, manifest = parse_mql_dependency_plan(source, run_timeframe=period)
    expected = (
        ("atr", period, "g_atr_handle", 0, 1, 64),
        ("daily_sma", "D1", "g_trend_handle", 0, 1, 202),
        ("macd_main", period, "g_macd_handle", 0, 1, 64),
        ("macd_main_prev", period, "g_macd_handle", 0, 2, 64),
        ("macd_signal", period, "g_macd_handle", 1, 1, 64),
        ("macd_signal_prev", period, "g_macd_handle", 1, 2, 64),
        ("rsi", period, "g_rsi_handle", 0, 1, 64),
    )
    assert tuple((p.indicator, p.timeframe, p.handle, p.buffer, p.shift) for p in probes) == tuple(
        (name, "PERIOD_" + tf, handle, buffer, shift)
        for name, tf, handle, buffer, shift, _warmup in expected
    )
    assert manifest == tuple((name, tf, warmup) for name, tf, *_rest, warmup in expected)
    observer = mql_tick_attestation_source(dependencies=probes)
    assert "PERIOD_CURRENT" not in observer
    for p in probes:
        assert f"CopyBuffer({p.handle},{p.buffer},{p.shift},1,observed)" in observer
        assert f"iTime(_Symbol,{p.timeframe},{p.shift})" in observer
    instrumented = instrument_mql_lifecycle(
        source, generation_input_sha256="a" * 64, dependencies=probes, run_timeframe=period,
    )
    assert parse_mql_dependency_plan(instrumented, run_timeframe=period) == (probes, manifest)
    assert _SOURCE.read_bytes() == before
