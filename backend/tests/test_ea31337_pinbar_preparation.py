"""Offline preparation checks for EA31337 Pinbar; native execution is a separate gate."""
import re
from pathlib import Path

import pytest

from rtb.dependency_timeframes import timeframe_portable
from rtb.flow.diagnostics import (
    _RESERVED_SIGNAL_EVAL_KEYS,
    extract_signal_evals,
    parse_diagnostic_log,
)
from rtb.flow.models import StrategyDesign
from rtb.flow.semantics import ExampleVerdict, evaluate_semantics
from rtb.flow.staticcheck import run_static_checks
from rtb.flow.validator import validate_strategy_design_for_registration
from rtb.optimization.grid import generate_optimization_grid
from rtb.orchestrator.bootstrap import load_pipeline_config_file
from rtb.sensitivity.grid import generate_perturbation_grid

ROOT = Path(__file__).parents[1]
SOURCE = ROOT / 'mql5/strategies/ea31337_pinbar/ea31337_pinbar.mq5'
DESIGN = SOURCE.with_name('design.example.json')
PIPELINE = ROOT / 'var/missions/20261205-eurusd-m15-ea31337-pinbar-001/config/pipeline.json'


def test_design_and_portable_static_checks():
    design = StrategyDesign.model_validate_json(DESIGN.read_text(encoding='utf-8'))
    validate_strategy_design_for_registration(design)
    source = SOURCE.read_text(encoding='utf-8')
    assert timeframe_portable(source)
    report = run_static_checks(source, design, require_dependency_declarations=True)
    assert report.passed, report
    assert not re.search(r"EURUSD|PERIOD_(M|H|D|W)\d*\b|D'\d{4}", source)


def test_grid_and_every_sensitivity_neighbor():
    if not PIPELINE.is_file():
        pytest.skip(f'Ignored mission artifact absent: {PIPELINE.relative_to(ROOT)}')
    design = StrategyDesign.model_validate_json(DESIGN.read_text(encoding='utf-8'))
    configs = load_pipeline_config_file(PIPELINE)
    params = {p.name: p.default for p in design.parameters}
    points = generate_optimization_grid(params, configs.optimization)
    assert len(points) == 81
    expected = {
        'RsiPeriod': {16, 20, 24},
        'OpenLevel': {1.4, 1.6, 1.8},
        'CloseLossPips': {40, 80, 120},
        'CloseTimeBars': {20, 30, 40},
    }
    for name, values in expected.items():
        assert {round(p.params[name], 4) for p in points} == values
    bounds = {p.name: (p.minimum, p.maximum) for p in design.parameters}
    for point in points:
        assert point.params['RsiPeriod'] * point.params['OpenLevel'] < 50.0
        neighbors = generate_perturbation_grid(point.params, configs.sensitivity)
        assert len(neighbors) == 9
        for neighbor in neighbors:
            assert all(bounds[n][0] <= neighbor.params[n] <= bounds[n][1] for n in expected)
            assert neighbor.params['RsiPeriod'] * neighbor.params['OpenLevel'] < 50.0


def test_diagnostic_reserved_keys_and_entry_close_contract():
    source = SOURCE.read_text(encoding='utf-8')
    match = re.search(r'Signal_Log\(g_ctx,"SIGNAL_EVAL",StringFormat\("([^"]+)"', source)
    assert match
    assert set(_RESERVED_SIGNAL_EVAL_KEYS) <= set(re.findall(r'(?:^|;)(\w+)=', match.group(1)))
    for fragment in (
        'iRSI(_Symbol,PERIOD_CURRENT,RsiPeriod,PRICE_CLOSE)',
        'iCCI(_Symbol,PERIOD_CURRENT,CciPeriod,PRICE_TYPICAL)',
        'CopyBuffer(g_rsi,0,1,1,rsi)==1',
        'CopyBuffer(g_cci,0,1,1,cci)==1',
        'CopyRates(_Symbol,_Period,1+PatternShift,1,pat)==1',
        'body_pct<30.0 && wick_lw_pct>20.0 && wick_up_pct>20.0',
        'spinning_top && rsi[0]<rsi_open_thr && cci[0]<cci_open_thr',
        'spinning_top && rsi[0]>(100.0-rsi_open_thr) && cci[0]>cci_open_thr',
        'spinning_top && rsi[0]>(100.0-rsi_close_thr) && cci[0]>cci_close_thr',
        'spinning_top && rsi[0]<rsi_close_thr && cci[0]<cci_close_thr',
        'Trade_CloseAllOwn',
        'Trade_OpenLongChecked',
        'Trade_OpenShortChecked',
        'held>=CloseTimeBars',
        'g_entry_bar==0',
    ):
        assert fragment in source


def test_reserved_diagnostics_and_acceptance_examples():
    design = StrategyDesign.model_validate_json(DESIGN.read_text(encoding='utf-8'))
    samples = [
        ('long', 0, 0.1, 1, 0, 1, 1),
        ('short', 0, 0.1, 0, 1, 1, 1),
        ('none', 1, 0, 1, 0, 0, 0),
        ('none', 0, 0, 0, 0, 1, 0),
    ]
    lines = []
    for i, (signal, own, lot, buy, sell, flat, ready) in enumerate(samples, 1):
        lines.append(
            f'RTB|1.3.0|SIGNAL_EVAL|bar_time=2022.01.03 05:{i:02d}:00;shift=1;'
            f'signal={signal};own_count={own};max_positions=1;lot={lot};'
            f'raw_buy={buy};raw_sell={sell};flat={flat};entry_ready={ready};end=1'
        )
    records = extract_signal_evals(parse_diagnostic_log(
        '\n'.join(lines), expected_kernel_version='1.3.0'
    ))
    verdict = evaluate_semantics(design, records)
    assert ExampleVerdict.REFUTED not in verdict.example_verdicts.values()
    assert verdict.example_matched_sequences['eligible-long'] == (1,)
    assert verdict.example_matched_sequences['eligible-short'] == (2,)
    assert verdict.example_matched_sequences['no-raw-signal'] == (4,)
    assert verdict.example_matched_sequences['no-raw-short'] == (4,)
