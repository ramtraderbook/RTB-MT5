"""Host arithmetic and source contracts only: NOT MQL execution or market evidence."""
from __future__ import annotations

import hashlib
import json
import math
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from pathlib import Path

import pytest

from rtb.flow.models import StrategyDesign
from rtb.flow.staticcheck import run_static_checks
from rtb.flow.validator import validate_strategy_design_for_registration

ROOT = Path(__file__).resolve().parents[2]
OLD = ROOT / 'config/research-20261015-xauusd-h1-bb-atr-cachefix/strategy.mq5'
NEW = ROOT / 'config/research-20261015-xauusd-h1-bb-atr-r2/strategy.mq5'
DECL = ROOT / 'config/strategy-20261015-xauusd-h1-bb-atr-r2-001.json'
OLD_DECL = ROOT / 'config/strategy-20261014-xauusd-h1-bb-atr-001.json'


def host_round(price, tick, up):
    """Mirror of the bounded helper; independent Decimal oracle below."""
    if not all(math.isfinite(x) and x > 0 for x in (price, tick)):
        return None
    scaled = price / tick
    if not math.isfinite(scaled) or scaled >= 2**53:
        return None
    nearest = round(scaled) * tick
    tolerance = tick * 1e-8
    result = nearest if abs(price - nearest) <= tolerance else (
        math.ceil(scaled) if up else math.floor(scaled)
    ) * tick
    movement = result - price if up else price - result
    if not math.isfinite(result) or result <= 0 or not -tolerance <= movement <= tick + tolerance:
        return None
    if abs(result - round(result / tick) * tick) > tolerance:
        return None
    return result


def test_source_rounding_and_final_risk_contract():
    source = NEW.read_text()
    for fragment in (
        'bool RoundOutward(', 'scaled >= 9007199254740992.0',
        'MathAbs(price - nearest) <= tolerance',
        'up ? MathCeil(scaled) : MathFloor(scaled)',
        'movement < -tolerance || movement > tick_size + tolerance',
        'RoundOutward(open + direction * offset, tick_size, direction > 0, entry[side])',
        'RoundOutward(entry[side] - direction * distance, tick_size, direction < 0, sl[side])',
        'const double final_distance = direction * (entry[side] - sl[side]);',
        'final_distance >= 3.0 && final_distance <= 20.0',
        'Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, final_distance / point,',
        'distance >= 3.0 && distance <= 20.0',
        'bbatr-r2-',
    ):
        assert fragment in source
    for operation in (
        'const double scaled = price / tick_size;',
        'if(!Positive(price) || !Positive(tick_size))',
        'const double tolerance = tick_size * 1e-8;',
        'const double nearest = MathRound(scaled) * tick_size;',
        'const double movement = up ? candidate - price : price - candidate;',
        'if(!Positive(candidate) || !MathIsValidNumber(movement)',
        '|| !OnGrid(candidate, tick_size))',
        'result = candidate;',
    ):
        assert operation in source
    assert 'NormalizeDouble' not in source
    grid_check = source.index('!OnGrid(tp[side], tick_size)', source.index('double entry[2]'))
    assert grid_check < source.index(
        'Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, final_distance / point,')


@pytest.mark.parametrize('tick', ['.001', '.01', '.05', '.1', '.25'])
@pytest.mark.parametrize('up', [False, True])
def test_decimal_reference_and_idempotence(tick, up):
    t = Decimal(tick)
    for price in ['1890.396152428405', '1768.5238475715951', '3000', '0.53127']:
        p = Decimal(price)
        expected = (p / t).to_integral_value(rounding=ROUND_CEILING if up else ROUND_FLOOR) * t
        actual = host_round(float(p), float(t), up)
        assert actual == pytest.approx(float(expected), abs=float(t) * 1e-8)
        assert host_round(actual, float(t), up) == actual
        movement = actual - float(p) if up else float(p) - actual
        assert -float(t)*1e-8 <= movement <= float(t)*(1+1e-8)
    grid = float(Decimal('3000') * t)
    for drift in [-0.25, 0, 0.25]:
        actual = host_round(grid + drift * float(t)*1e-8, float(t), up)
        assert actual == pytest.approx(grid, abs=float(t)*1e-8)


@pytest.mark.parametrize('price,tick', [(math.inf, .01), (math.nan, .01), (1, 0),
                                        (-1, .01), (1, 1e-320), (2**53, 1)])
def test_invalid_or_unrepresentable_refuses(price, tick):
    assert host_round(price, tick, True) is None


def test_only_tiny_grid_noise_is_absorbed_not_a_policy_epsilon():
    grid, tick = 1890.40, .01
    for up in (False, True):
        outward = 1 if up else -1
        noisy = grid + outward * tick * 1e-7  # ten times existing tolerance
        assert host_round(noisy, tick, up) == pytest.approx(grid + outward*tick)
        # A representationally noisy grid point must NOT jump an entire tick.
        tiny = grid + outward * tick * 1e-9
        assert host_round(tiny, tick, up) == pytest.approx(grid, abs=tick*1e-8)


@pytest.mark.parametrize('raw,side,entry,sl,tp', [
    (1890.396152428405, 1, 1890.40, 1881.49, 1900.40),
    (1768.5238475715951, -1, 1768.52, 1777.43, 1758.52),
])
def test_known_geometry(raw, side, entry, sl, tp):
    e = host_round(raw, .01, side > 0)
    s = host_round(e-side*8.9032, .01, side < 0)
    assert (e, s, e+side*10) == pytest.approx((entry, sl, tp))
    assert side*(e-s) == pytest.approx(8.91)
    assert 50/(side*(e-s)) < 50/8.9032  # never size on the shorter raw stop


@pytest.mark.parametrize('raw,final,allowed', [(2.999, 3, False), (20.001, 20, False),
                                             (20, 20.01, False), (3, 3, True), (20, 20, True)])
def test_both_distance_guards(raw, final, allowed):
    assert (3 <= raw <= 20 and 3 <= final <= 20) is allowed


def test_frozen_artifacts_and_unchanged_core():
    assert hashlib.sha256(OLD.read_bytes()).hexdigest() == (
        'd3a728d014b8ddc2c02ab2a814fe25378dc37e18ddcc20ca50684d0bfdd75f40')
    old, new = OLD.read_text(), NEW.read_text()
    # All management, recovery, cache initialization and indicator guards unchanged.
    assert old[old.index('input long'):old.index('bool OnGrid')] == new[
        new.index('input long'):new.index('bool OnGrid')]
    loop = '   for(int side = 0; side < 2; side++)\n     {\n      const int direction'
    tail = '      const ENUM_TRADE_PENDING_STATUS state = Trade_OwnStopStatus(g_ctx, Intent(bar'
    assert old[old.index('bool CacheLive'):old.index(loop, old.index('double entry[2]'))] == new[
        new.index('bool CacheLive'):new.index(loop, new.index('double entry[2]'))]
    assert old[old.index(tail):] == new[new.index(tail):]


def test_actual_typed_registration_static_and_declaration_coherence():
    data, old = json.loads(DECL.read_text()), json.loads(OLD_DECL.read_text())
    assert data['strategy_id'] == '20261015-xauusd-h1-bb-atr-r2-001'
    changed = {key for key in old if old[key] != data[key]}
    assert changed == {'strategy_id', 'behavior', 'signals', 'assumptions', 'acceptance_examples'}
    for before, after in zip(old['acceptance_examples'], data['acceptance_examples'], strict=False):
        for key in ('conditions', 'condition_tolerances', 'condition_scales'):
            assert before.get(key) == after.get(key)
    design = StrategyDesign.model_validate_json(DECL.read_text())
    validate_strategy_design_for_registration(design)
    report = run_static_checks(NEW.read_text(), design, require_dependency_declarations=True)
    assert not report.findings
    assert 'final executable entry-to-SL' in data['signals']['entry_description']
    assert 'must already fit current native tick grid' not in data['signals']['entry_description']
    case = data['acceptance_examples'][-1]['conditions']
    # Decimal fixture, independent of parameter echoes and source host mirror.
    buy, sell = Decimal('1890.396152428405'), Decimal('1768.5238475715951')
    op = (buy + sell) / 2
    band = (buy - op) / Decimal('1.5')
    assert case['entry_ratio'] == pytest.approx(float((Decimal('1890.40')-op)/band))
    expected_sl_ratio = Decimal('8.91') * Decimal('3.1') / Decimal('8.9032')
    assert case['sl_ratio'] == pytest.approx(float(expected_sl_ratio))


def test_kernel_minimum_risk_is_not_upsized_source_contract_only():
    risk = (ROOT / 'backend/mql5/kernel/RiskSizing.mqh').read_text()
    trade = (ROOT / 'backend/mql5/kernel/TradeManagement.mqh').read_text()
    assert 'if(volume < effective_min)\n      return 0.0;' in risk
    assert 'Risk_LotForCashRisk(ctx, request.cash_risk, protection / point)' in trade
    assert 'request.volume > budget_lot) return false;' in trade
