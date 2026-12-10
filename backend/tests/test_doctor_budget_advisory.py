import json
import sqlite3
import sys
from types import SimpleNamespace

from rtb.doctor import __main__ as doctor


def test_cli_advisory_does_not_change_readiness_or_pipeline(monkeypatch, tmp_path, capsys):
    pipeline = tmp_path / 'pipeline.json'
    optimization = {
        'mode': 'automatic-profile-v1',
        'axes': [{'name': f'p{i}', 'step': 1, 'n_steps': 2} for i in range(5)],
        'eligible_parameters': [
            {'name': f'p{i}', 'numeric_type': 'int', 'baseline': 2,
             'min_value': 0, 'max_value': 4} for i in range(5)
        ],
        'strategy_id': 's', 'strategy_revision': 'r', 'max_grid_points': 25,
    }
    pipeline.write_text(json.dumps({'optimization': optimization}), encoding='utf-8')
    before = pipeline.read_bytes()
    monkeypatch.setattr(
        doctor, 'diagnose', lambda **kwargs: {'ready': False, 'blockers': ['example']}
    )
    outputs = []
    for extra in ([], ['--seconds-per-pass', '116']):
        monkeypatch.setattr(sys, 'argv', ['doctor', '--pipeline', str(pipeline), *extra])
        assert doctor.main() == 1
        outputs.append(capsys.readouterr().out)
        assert pipeline.read_bytes() == before
    assert '25 of 3,125' in outputs[0]
    assert '48 min' in outputs[1]
    assert outputs[0].startswith('BLOCKED: example')


def test_cli_without_profile(monkeypatch, tmp_path, capsys):
    pipeline = tmp_path / 'pipeline.json'
    pipeline.write_text('{}', encoding='utf-8')
    monkeypatch.setattr(doctor, 'diagnose', lambda **kwargs: {'ready': True, 'blockers': []})
    monkeypatch.setattr(sys, 'argv', ['doctor', '--pipeline', str(pipeline)])
    assert doctor.main() == 0
    assert capsys.readouterr().out == 'READY\n'


def test_profile_preparation_artifacts_and_verdict_are_advisory_independent(
    monkeypatch, tmp_path, capsys
):
    # profile-preparation.json is a CLI input, not a file produced by doctor.
    # Substitute terminal capture only: this exercises main's preparation path
    # and writes a deterministic stand-in database without starting MT5.
    monkeypatch.setattr(doctor, 'load_registry', lambda path: SimpleNamespace(get=lambda _: None))
    monkeypatch.setattr(doctor, 'resolve_pipeline_jobs_root', lambda path: None)
    from rtb.walkforward.config import WalkForwardConfig

    monkeypatch.setattr(doctor, 'load_pipeline_config_file',
                        lambda path: SimpleNamespace(walk_forward=WalkForwardConfig()))
    monkeypatch.setattr(doctor.db, 'connect', sqlite3.connect)
    monkeypatch.setattr(doctor, 'diagnose', lambda **kw: {'ready': False, 'blockers': ['example']})

    def prepare(conn, terminal, request, declarations, configs, *, launcher):
        conn.execute('CREATE TABLE profile (data TEXT)')
        conn.execute('INSERT INTO profile VALUES (?)', (json.dumps(declarations),))
        conn.commit()
        return SimpleNamespace(profile_id=1, real_tick_admission_policy='legacy-unspecified',
                               real_tick_coverage=())

    monkeypatch.setattr(doctor, 'prepare_professional_profile', prepare)
    original_advisory = doctor._budget_advisory
    snapshots = []
    for variant in ('disabled', 'normal', 'timed'):
        folder = tmp_path / variant
        folder.mkdir()
        pipeline = folder / 'pipeline.json'
        pipeline.write_text(json.dumps({'optimization': {
            'mode': 'automatic-profile-v1',
            'axes': [{'name': 'p', 'step': 1, 'n_steps': 2}],
            'eligible_parameters': [{'name': 'p', 'numeric_type': 'int', 'baseline': 2,
                                     'min_value': 0, 'max_value': 4}],
            'strategy_id': 's', 'strategy_revision': 'r', 'max_grid_points': 3,
        }}), encoding='utf-8')
        preparation = folder / 'profile-preparation.json'
        preparation.write_text(json.dumps({
            'campaign_id': 'test', 'spec': {}, 'limits': {},
            'train_start_utc': '2020-01-01', 'train_end_utc': '2021-01-01',
            'validation_start_utc': '2021-01-01', 'validation_end_utc': '2022-01-01',
            'oos_start_utc': '2022-01-01', 'oos_end_utc': '2023-01-01',
            'symbol': 'EURUSD', 'period': 'H1',
        }), encoding='utf-8')
        capture = folder / 'capture.json'
        capture.write_text('{"model": 4}', encoding='utf-8')
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        monkeypatch.setattr(doctor, '_budget_advisory',
                            (lambda *args: None) if variant == 'disabled' else original_advisory)
        argv = ['doctor', '--pipeline', str(pipeline), '--database', str(folder / 'profile.db'),
                '--capture', str(capture), '--prepare-professional-profile', str(preparation),
                '--terminal-id', 'test']
        if variant == 'timed':
            argv += ['--seconds-per-pass', '116']
        monkeypatch.setattr(sys, 'argv', argv)
        exit_code = doctor.main()
        output = capsys.readouterr().out
        assert output.splitlines()[0] == 'PROFILE PREPARED; CAMPAIGN READINESS BLOCKED: example'
        assert ('Optimization budget advisory' in output) == (variant != 'disabled')
        after = {p.name: p.read_bytes() for p in folder.iterdir()}
        assert all(after[name] == data for name, data in before.items())
        assert set(after) - set(before) == {'profile.db'}
        snapshots.append((exit_code, after))
    assert snapshots[0] == snapshots[1] == snapshots[2]
