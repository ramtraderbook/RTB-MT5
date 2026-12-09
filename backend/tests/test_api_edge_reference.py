import hashlib

from tests.test_api_final_results import _client, _seed_catalog
from tests.test_edge_monte_carlo_loader import evidence as mc_evidence  # noqa: F401


def test_reference_missing_evidence_and_read_only(tmp_path):
    path = tmp_path / 'catalog.db'
    _seed_catalog(path)
    before = hashlib.sha256(path.read_bytes()).digest()
    client = _client(path, tmp_path)
    response = client.get(
        '/final-results-report/sources/operational/candidate-rejected/edge-reference'
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload['candidate_id'] == 'candidate-rejected'
    assert payload['source']['id'] == 'operational'
    for key in ('sensitivity', 'monte_carlo'):
        assert payload[key]['available'] is False
        assert payload[key]['reason']
        assert payload[key]['provenance'] is None
    assert hashlib.sha256(path.read_bytes()).digest() == before


def test_reference_with_persisted_evidence(mc_evidence, tmp_path):  # noqa: F811
    conn, campaign, candidate, result = mc_evidence
    import sqlite3

    conn.setconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_TRIGGER, False)
    conn.execute("UPDATE candidates SET state='CANDIDATE_REJECTED' WHERE id=?", (candidate.id,))
    conn.execute("UPDATE oos_results SET passed=0, metrics_json=? WHERE candidate_id=?",
                 ('{\"total_net_profit\":-150}', candidate.id))
    conn.commit()
    path = tmp_path / 'campaign.db'
    before = hashlib.sha256(path.read_bytes()).digest()
    client = _client(path, tmp_path)
    response = client.get('/final-results-report/sources/operational/cand_reference/edge-reference')
    assert response.status_code == 200
    payload = response.json()
    assert payload['sensitivity']['available'] is True
    assert payload['monte_carlo']['available'] is True
    assert payload['monte_carlo']['rows'][1]['net_profit'] == result.profit_p50
    assert payload['monte_carlo']['bands']
    from rtb.storage.campaigns import CandidateBacktestRepository, SensitivityResultRepository
    from rtb.storage.repositories import BacktestRepository

    baseline = CandidateBacktestRepository(conn).get_evidence(candidate.id, 'sensitivity:0')
    backtest = BacktestRepository(conn).get(baseline.backtest_id)
    sensitivity = SensitivityResultRepository(conn).get(candidate.id)
    assert payload['monte_carlo']['provenance'] == {
        'backtest_id': baseline.backtest_id, 'stage': 'sensitivity:0', 'model': None,
        'from_utc': baseline.evaluation_from_utc, 'to_utc': baseline.evaluation_to_utc,
        'trade_count': backtest.total_trades, 'deal_count': None,
    }
    import json
    assert payload['sensitivity']['provenance'] == {
        'model': None, 'from_utc': sensitivity.evaluation_from_utc,
        'to_utc': sensitivity.evaluation_to_utc,
        'grid_points': len(json.loads(sensitivity.grid_points_json)),
    }
    assert hashlib.sha256(path.read_bytes()).digest() == before


def test_reference_projects_model_from_bound_snapshot(mc_evidence, tmp_path):  # noqa: F811
    from datetime import UTC, datetime

    from rtb.backtest_snapshot_contract import (
        Availability,
        EvidenceFact,
        RunContext,
        RunRole,
        SnapshotIdentity,
    )
    from rtb.native_report import parse_report_bytes
    from rtb.reporting.models import RunIdentity
    from rtb.storage.backtest_snapshot_service import build_snapshot_write
    from rtb.storage.backtest_snapshots import record_snapshot
    from rtb.storage.campaigns import CandidateBacktestRepository
    from rtb.storage.repositories import BacktestRepository
    from tests.test_backtest_snapshot_storage import TWO_DEALS

    conn, _, candidate, _ = mc_evidence
    baseline = CandidateBacktestRepository(conn).get(candidate.id, 'sensitivity:0')
    backtest = BacktestRepository(conn).get(baseline)
    conn.setconfig(__import__('sqlite3').SQLITE_DBCONFIG_ENABLE_TRIGGER, False)
    conn.execute("UPDATE candidates SET state='CANDIDATE_REJECTED' WHERE id=?", (candidate.id,))
    conn.execute("UPDATE oos_results SET passed=0, metrics_json=? WHERE candidate_id=?",
                 ('{\"total_net_profit\":-150}', candidate.id))
    raw = TWO_DEALS
    write = build_snapshot_write(
        raw, parse_report_bytes(raw),
        identity=SnapshotIdentity(candidate_id=candidate.candidate_id,
            run_identity=backtest.run_hash, stage='sensitivity:0', role=RunRole.INITIAL_IS),
        run_identity=RunIdentity(symbol=backtest.symbol, period=backtest.timeframe,
            candidate_id=candidate.candidate_id, stage='sensitivity:0',
            window_from='2020-01-01', window_to='2021-01-01'),
        created_at=datetime(2026, 1, 1, tzinfo=UTC), evidence_locator='fixture:model',
        context=RunContext(model=EvidenceFact(value=1, status=Availability.AVAILABLE,
                           reason='recorded', source_ref='fixture:receipt')),
    )
    record_snapshot(conn, backtest_id=baseline, candidate_db_id=candidate.id,
                    recorded_at_utc='2026-01-01T00:00:00Z', write=write,
                    expected_stage='sensitivity:0')
    conn.commit()
    payload = _client(tmp_path / 'campaign.db', tmp_path).get(
        '/final-results-report/sources/operational/cand_reference/edge-reference'
    ).json()
    assert payload['monte_carlo']['provenance']['model'] == 1
    assert payload['sensitivity']['provenance']['model'] == 1


def test_reference_not_found_matches_detail(tmp_path):
    path = tmp_path / 'catalog.db'
    _seed_catalog(path)
    client = _client(path, tmp_path)
    for source, candidate in [('missing', 'candidate-rejected'), ('operational', 'missing'),
                              ('operational', 'invalid!')]:
        detail = f'/final-results-report/sources/{source}/{candidate}'
        expected = client.get(detail)
        actual = client.get(detail + '/edge-reference')
        assert expected.status_code == actual.status_code == 404
        assert expected.json() == actual.json()
