"""Offline preparation checks; native strategy execution is a separate gate."""
import json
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
SOURCE = ROOT / 'mql5/strategies/ea31337_dema/ea31337_dema.mq5'
DESIGN = SOURCE.with_name('design.example.json')
PIPELINE = ROOT / 'var/missions/20261204-eurusd-m15-ea31337-dema-001/config/pipeline.json'


def test_h1_library_preflight_matches_m15_policy():
    m15 = PIPELINE.parents[1]
    h1 = m15.parent / '20261204-eurusd-h1-ea31337-dema-001'
    required = (PIPELINE, h1 / 'config/pipeline.json', h1 / 'profile-preparation.json',
                m15 / 'profile-preparation.json', h1 / 'runner-prepare.json',
                h1 / 'preparation/validate_costs.py')
    missing = [str(path.relative_to(ROOT)) for path in required if not path.is_file()]
    if missing:
        pytest.skip(f'Ignored mission artifacts absent: {", ".join(missing)}')
    assert json.loads((h1 / 'config/pipeline.json').read_text()) == json.loads(PIPELINE.read_text())
    prep = json.loads((h1 / 'profile-preparation.json').read_text())
    original = json.loads((m15 / 'profile-preparation.json').read_text())
    original['campaign_id'] = h1.name
    original['period'] = original['spec']['timeframe'] = 'H1'
    assert prep == original
    runner = json.loads((h1 / 'runner-prepare.json').read_text())['prepare']
    declaration = runner['library_declaration']
    assert runner['source_mode'] == 'library'
    assert runner['candidate_id'] == '20261204-eurusd-h1-ea31337-dema-c001'
    if declaration['version_id'] is None:
        version_id, manifest, profile_id, windows = None, None, None, []
        assert not (h1 / 'research.db').exists()
    else:
        version_id = 'v-ed89eea6f049255695535ce41b86fde2'
        manifest = '3c3aa762a416b2596b26f3010ac4a99765a2ec0c16bdd89888f414b721b320d6'
        profile_id = declaration['profile_id']
        windows = declaration['evaluation_windows']
        assert type(profile_id) is int
        assert isinstance(windows, list) and windows
    assert declaration == {
        'version_id': version_id, 'expected_manifest_sha256': manifest, 'symbol': 'EURUSD',
        'timeframe': 'H1', 'direction': 'LONG', 'profile_id': profile_id,
        'requested_capital': 10000, 'requested_inputs': {
            'DemaPeriod': 25, 'OpenLevel': 0.07, 'CloseLossPips': 80, 'CloseTimeBars': 30,
        }, 'evaluation_windows': windows,
    }
    costs = (h1 / 'preparation/validate_costs.py').read_text()
    assert '20261202-eurusd-m15-ea31337-rsi-003' in costs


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
    expected = {'DemaPeriod': {20, 25, 30}, 'OpenLevel': {0.05, 0.07, 0.09},
                'CloseLossPips': {40, 80, 120}, 'CloseTimeBars': {20, 30, 40}}
    for name, values in expected.items():
        assert {round(p.params[name], 4) for p in points} == values
    bounds = {p.name: (p.minimum, p.maximum) for p in design.parameters}
    for point in points:
        neighbors = generate_perturbation_grid(point.params, configs.sensitivity)
        assert len(neighbors) == 9
        for neighbor in neighbors:
            assert all(bounds[n][0] <= neighbor.params[n] <= bounds[n][1] for n in expected)


def test_diagnostic_reserved_keys_and_entry_close_contract():
    source = SOURCE.read_text(encoding='utf-8')
    match = re.search(r'Signal_Log\(g_ctx,"SIGNAL_EVAL",StringFormat\("([^"]+)"', source)
    assert match
    assert set(_RESERVED_SIGNAL_EVAL_KEYS) <= set(re.findall(r'(?:^|;)(\w+)=', match.group(1)))
    for fragment in ('iDEMA(_Symbol,PERIOD_CURRENT,DemaPeriod,0,PRICE_TYPICAL)',
                     'CopyBuffer(g_dema,0,1,4,dema)', 'dema[0]>dema[1] && change>OpenLevel',
                     'dema[0]<dema[1] && change< -OpenLevel',
                     'dema[0]<dema[1] && change< -CloseLevel',
                     'dema[0]>dema[1] && change>CloseLevel',
                     'Trade_CloseAllOwn', 'Trade_OpenLongChecked', 'Trade_OpenShortChecked',
                     'held>=CloseTimeBars', 'g_entry_bar==0'):
        assert fragment in source


def test_reserved_diagnostics_and_acceptance_examples():
    design = StrategyDesign.model_validate_json(DESIGN.read_text(encoding='utf-8'))
    samples = [('long', 0, 0.1, 1, 0, 1, 1), ('short', 0, 0.1, 0, 1, 1, 1),
               ('none', 1, 0, 1, 0, 0, 0), ('none', 0, 0, 0, 0, 1, 0)]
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
