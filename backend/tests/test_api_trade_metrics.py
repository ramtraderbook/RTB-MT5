from __future__ import annotations

import sqlite3
from pathlib import Path

from rtb.storage.trade_metrics import compute_and_store_trade_metrics
from tests.test_api_final_results import _client, _seed_catalog
from tests.test_api_final_results_report import _seed_authenticated_detail


def test_read_only_trade_metrics_and_report_projection(tmp_path: Path) -> None:
    path = tmp_path / "catalog.db"
    _seed_catalog(path)
    conn = sqlite3.connect(path)
    backtest_id = conn.execute(
        "SELECT backtest_id FROM oos_results WHERE backtest_id IS NOT NULL ORDER BY id LIMIT 1"
    ).fetchone()[0]
    conn.close()
    client = _client(path, tmp_path)
    response = client.get(f"/backtests/{backtest_id}/trade-metrics")
    assert response.status_code == 200
    computed = response.json()
    assert computed["origin"] == "computed_on_read"
    assert computed["formula_version"] and computed["input_fingerprint"]
    assert "provenance" in computed and "monthly_returns" in computed
    conn = sqlite3.connect(path)
    assert conn.execute("SELECT count(*) FROM backtest_trade_metrics").fetchone()[0] == 0
    compute_and_store_trade_metrics(conn, backtest_id)
    conn.close()
    stored = client.get(f"/backtests/{backtest_id}/trade-metrics").json()
    assert stored == {**computed, "origin": "stored"}
    assert client.get("/backtests/999999/trade-metrics").status_code == 404

    detail = client.get("/final-results-report/cand_approved").json()
    assert detail["final_oos"]["trade_metrics"]["origin"] == "stored"
    assert detail["selected_is"]["trade_metrics"]["status"] == "unavailable"
    typed = client.get("/final-results/cand_approved").json()["trade_metrics"]
    assert typed["final_oos"] == detail["final_oos"]["trade_metrics"]
    assert typed["selected_is"] == detail["selected_is"]["trade_metrics"]
    conn = sqlite3.connect(path)
    assert conn.execute("SELECT count(*) FROM backtest_trade_metrics").fetchone()[0] == 1
    conn.close()


def test_api_rejects_stale_context_after_new_association(tmp_path: Path) -> None:
    path = tmp_path / 'catalog.db'
    _seed_catalog(path)
    client = _client(path, tmp_path)
    detail_url = '/final-results-report/cand_approved'
    backtest_id = client.get(detail_url).json()['final_oos']['backtest_id']
    with sqlite3.connect(path) as conn:
        compute_and_store_trade_metrics(conn, backtest_id)
        conn.execute(
            "INSERT INTO candidate_backtests "
            "(candidate_id,stage,backtest_id,recorded_at_utc) VALUES (99999,'other',?,'now')",
            (backtest_id,),
        )
    direct = client.get(f'/backtests/{backtest_id}/trade-metrics').json()
    detail = client.get(detail_url).json()['final_oos']['trade_metrics']
    typed = client.get('/final-results/cand_approved').json()['trade_metrics']['final_oos']
    assert direct['origin'] == 'computed_on_read'
    assert detail == direct == typed
    for key in ('expectancy_r', 'monthly_returns', 'exposure_pct'):
        assert direct[key]['status'] == 'unavailable'
        assert direct[key]['reason']


def test_legacy_source_without_metrics_table_computes_on_read(tmp_path: Path) -> None:
    path = tmp_path / "legacy.db"
    _seed_catalog(path)
    with sqlite3.connect(path) as conn:
        backtest_id = conn.execute(
            "SELECT backtest_id FROM oos_results WHERE backtest_id IS NOT NULL LIMIT 1"
        ).fetchone()[0]
        conn.execute("DROP TABLE backtest_trade_metrics")
    with sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True) as conn:
        from rtb.storage.trade_metrics import read_trade_metrics

        assert read_trade_metrics(conn, backtest_id)["origin"] == "computed_on_read"
        assert conn.execute(
            "SELECT count(*) FROM sqlite_master WHERE name='backtest_trade_metrics'"
        ).fetchone()[0] == 0


def test_selected_and_final_metrics_from_read_only_source(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "catalog.db"
    _seed_authenticated_detail(path, monkeypatch)
    client = _client(path, tmp_path)
    url = "/final-results-report/sources/operational/cand_approved"
    computed = client.get(url).json()
    for role in ("selected_is", "final_oos"):
        assert computed[role]["trade_metrics"]["origin"] == "computed_on_read"
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT count(*) FROM backtest_trade_metrics").fetchone()[0] == 0
        backtest_id = computed["final_oos"]["backtest_id"]
        compute_and_store_trade_metrics(conn, backtest_id)
    stored = client.get(url).json()
    for role in ("selected_is", "final_oos"):
        assert stored[role]["trade_metrics"] == {
            **computed[role]["trade_metrics"], "origin": "stored"
        }
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT count(*) FROM backtest_trade_metrics").fetchone()[0] == 1
