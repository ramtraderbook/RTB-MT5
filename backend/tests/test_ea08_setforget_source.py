"""EA08 r1 authored-source contracts; these checks are not native evidence."""

from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "mql5/strategies/ea08_setforget/ea08_setforget.mq5"


@pytest.fixture
def authored_source() -> str:
    return _PATH.read_text(encoding="utf-8")


def test_strategy_is_chart_relative_without_a_frozen_asset_or_window(authored_source):
    assert "EURUSD" not in authored_source
    assert "PERIOD_M15" not in authored_source and "PERIOD_H1" not in authored_source
    assert "PERIOD_CURRENT" in authored_source
    assert "input int AtrPeriod = 14;" in authored_source
    assert "2022-01-01" not in authored_source and "2026-08-30" not in authored_source


@pytest.mark.parametrize("period", ("M15", "H1"))
def test_audited_dependencies_resolve_in_each_run_context(authored_source, period):
    from rtb.dependency_timeframes import timeframe_portable
    from rtb.tester.attestation import parse_mql_dependency_plan

    assert timeframe_portable(authored_source)
    probes, _requirements = parse_mql_dependency_plan(authored_source, run_timeframe=period)
    assert {(probe.indicator, probe.timeframe, probe.shift) for probe in probes} == {
        ("sma50", f"PERIOD_{period}", 1),
        ("sma50_previous", f"PERIOD_{period}", 11),
        ("sma200", f"PERIOD_{period}", 1),
    }


def test_tester_only_lifecycle_matches_the_native_proof_contract(authored_source):
    source = "".join(authored_source.split())
    assert "intOnInit(){if(!MQLInfoInteger(MQL_TESTER))returnINIT_FAILED;" in source
    before_signal = source.split("voidOnTick(){", 1)[1]
    assert before_signal.startswith("if(!Trade_ServiceOwnLimits(")
    assert "Context_IsNewBar(" in before_signal
    assert before_signal.index("Trade_ServiceOwnLimits(") < before_signal.index("Context_IsNewBar(")
    assert "if(!Trade_PlaceOwnLimit(" in before_signal
    assert "doubleOnTester(){returnTrade_FinalizeOwnLimits(" in source
    assert ")?1.0:0.0;}" in source.split("doubleOnTester(){", 1)[1]


def test_causal_swing_horizon_and_ties(authored_source):
    assert "CopyRates(_Symbol, _Period, 0, EA08_RATES_REQUIRED, bars)" in authored_source
    assert "EA08_RATES_REQUIRED = EA08_WILDER_HISTORY + 2" in authored_source
    assert "for(int j = 5; j <= 151; j++)" in authored_source
    assert "bars[j].low >= bars[j-n].low" in authored_source
    assert "bars[j].low >= bars[j+n].low" in authored_source
    assert "ld + price_epsilon < low_distance" in authored_source
    assert "hd + price_epsilon < high_distance" in authored_source
    # Shift 5 is the first pivot with four closed newer bars; 151 is
    # 150 bars older than shift 1 and its oldest neighbour is shift 155.
    assert 5 - 4 == 1 and 151 - 1 == 150 and 151 + 4 == 155
    assert 4 - 4 == 0  # only three newer closed bars, so not confirmed


def test_approved_example_and_priority(authored_source):
    atr, high, low, opening, close, swing = .001, 1.1008, 1.0998, 1.1004, 1.1006, 1.0997
    span = high - low
    assert min(opening, close) - low >= .6 * span
    assert abs(close - opening) <= .35 * span
    entry = (high + low) / 2
    stop = min(low, swing) - .1 * atr
    assert entry == pytest.approx(1.1003)
    assert stop == pytest.approx(1.0996)
    assert entry + 2 * (entry - stop) == pytest.approx(1.1017)
    assert "const bool pin = buy_pin_setup || sell_pin_setup;" in authored_source
    assert "pin ? buy_pin_setup : (buy_engulf && buy_context)" in authored_source
    assert "pin ? sell_pin_setup : (sell_engulf && sell_context)" in authored_source
    assert "if(pin)" in authored_source
    assert "(bars[1].close > sma200[0] || sma50[0] > sma50[10])" in authored_source
    assert "(bars[1].close < sma200[0] || sma50[0] < sma50[10])" in authored_source
    assert "bars[1].close >= bars[2].open && bars[1].open <= bars[2].close" in authored_source
    assert "bars[1].close <= bars[2].open && bars[1].open >= bars[2].close" in authored_source


def test_cooldown_and_risk_are_checked_before_dispatch(authored_source):
    assert "Trade_ReadOwnCloseBetween(ctx, bars[3].time, now, recent_close)" in authored_source
    assert "own != 0 || pending != 0 || recent_close || Trade_IsBlocked()" in authored_source
    assert "distance + price_epsilon < 0.5 * atr" in authored_source
    assert "distance - price_epsilon > 3.0 * atr" in authored_source
    assert "SizeForLossTicks(" in authored_source
    assert "InpRiskPerTrade != 50.0" in authored_source
    assert "AccountInfoString(ACCOUNT_CURRENCY) != \"USD\"" in authored_source
    assert "SYMBOL_TRADE_TICK_VALUE_LOSS" in authored_source
    assert "MathAbs(sl_steps - nearest_sl_step) <= 1e-8" in authored_source
    assert "MathFloor(sl_steps)" in authored_source
    assert "MathCeil(sl_steps)" in authored_source
    assert "Trade_OpenLongChecked(ctx, lot, sl, tp)" in authored_source
    assert "Trade_OpenShortChecked(ctx, lot, sl, tp)" in authored_source
    assert "Trade_FinalizeOwnLimits(ctx) ? 1.0 : 0.0" in authored_source
    assert "signal=none" in authored_source and "signal=%s" in authored_source


def test_only_approved_atr_values(authored_source):
    assert "AtrPeriod != 12 && AtrPeriod != 14 && AtrPeriod != 16" in authored_source
    assert "CalculateWilderAtr(bars, AtrPeriod, atr)" in authored_source
    assert "iATR(" not in authored_source
    assert "MathAbs(bars[shift].high - bars[shift + 1].close)" in authored_source
    assert "MathAbs(bars[shift].low - bars[shift + 1].close)" in authored_source
    assert "atr = seed / period;" in authored_source
    assert "(atr * (period - 1) + TrueRangeAt(bars, shift)) / period" in authored_source
    # From a seed on TR [1, 2, 3], the next TR 6 gives Wilder 10/3, not SMA 11/3.
    assert ((1 + 2 + 3) / 3 * 2 + 6) / 3 == pytest.approx(10 / 3)


def test_loss_value_sizing_and_exact_grid_contract(authored_source):
    assert "double SizeForLossTicks(" in authored_source
    assert "SYMBOL_TRADE_TICK_VALUE_LOSS" in authored_source
    assert "SYMBOL_VOLUME_MIN" in authored_source
    assert "SYMBOL_VOLUME_MAX" in authored_source
    assert "SYMBOL_VOLUME_STEP" in authored_source
    assert "MathFloor(" in authored_source
    assert "Risk_LotForCashRisk(ctx" not in authored_source
    assert "entry_ticks - stop_ticks" in authored_source
    assert "InpRiskPerTrade != 50.0" in authored_source


def test_epsilon_is_price_scaled_not_a_tick(authored_source):
    assert "double PriceEpsilon(" in authored_source
    assert "DBL_EPSILON" in authored_source
    assert "range + price_epsilon >= 0.8 * atr" in authored_source
    assert "body <= 0.35 * range + price_epsilon" in authored_source
    assert "ld <= 0.5 * atr + price_epsilon" in authored_source
    # Roundoff tolerance accepts representation noise, not an adjacent tick.
    import sys
    eps = 8 * sys.float_info.epsilon * 1.2
    assert abs((1.1008 - 1.1) - .0008) < eps < .00001
    assert .0008 - .00001 + eps < .0008


def test_new_bar_pending_until_decision_or_dispatch(authored_source):
    tick = authored_source.split("void OnTick()", 1)[1]
    assert "g_pending_bar" in tick
    assert "if(Context_IsNewBar(ctx))" in tick
    assert "bars[0].time != g_pending_bar" in tick
    commit = tick.index("g_pending_bar = 0; // Commit before dispatch")
    assert commit < tick.index("Trade_PlaceOwnLimit(")
    assert "if(!SymbolInfoTick" in tick


@pytest.mark.real_terminal
def test_native_authored_wilder_uses_only_closed_bars(tmp_path, monkeypatch, authored_source):
    from tests.test_flow_kernel_limit_expiry_native import _run_probe

    start = authored_source.index("const int EA08_WILDER_HISTORY")
    functions = authored_source[start:authored_source.index("int OnInit()", start)]
    observed = _run_probe(
        tmp_path, monkeypatch, name="tester_ea08_wilder_probe", period="M15", model=1,
        event="ea08_wilder_probe", substitutions={"CALCULATION": functions},
    )
    assert observed == {"wilder": "1", "short_history_refused": "1"}


@pytest.mark.real_terminal
def test_native_authored_signal_decisions_at_controlled_boundaries(
    tmp_path, monkeypatch, authored_source,
):
    from tests.test_flow_kernel_limit_expiry_native import _run_probe

    helpers = authored_source[
        authored_source.index("SStrategyContext ctx;"):authored_source.index("int OnInit()")
    ]
    tick = authored_source[
        authored_source.index("void OnTick()"):authored_source.index("double OnTester()")
    ]
    observed = _run_probe(
        tmp_path, monkeypatch, name="tester_ea08_decisions_probe", period="M15", model=1,
        event="ea08_decisions_probe", substitutions={"HELPERS": helpers, "TICK": tick},
    )
    assert observed == {
        "buy": "1", "sell": "1", "unconfirmed": "1", "cooldown": "1", "retry": "1",
        "market": "1", "tie": "1",
    }
