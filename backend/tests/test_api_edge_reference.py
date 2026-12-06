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
    assert hashlib.sha256(path.read_bytes()).digest() == before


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
