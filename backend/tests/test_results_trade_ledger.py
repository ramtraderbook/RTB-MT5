from __future__ import annotations

# ruff: noqa: E501
import sqlite3
from pathlib import Path

import pytest

from tests.test_api_final_results import _seed_catalog
from tests.test_api_final_results_report import _client


def test_tester_clock_provenance_in_public_report(tmp_path: Path) -> None:
    database = tmp_path / "clock.db"
    _seed_catalog(database)
    with sqlite3.connect(database) as conn:
        run = conn.execute("SELECT backtest_id FROM oos_results WHERE candidate_id=(SELECT id FROM candidates WHERE candidate_id='cand_approved')").fetchone()[0]
        conn.executemany("INSERT INTO deals (backtest_id,seq,time_utc,deal_ticket,symbol,type,direction,volume,price,commission,swap,profit,balance) VALUES (?,?,?,?,'EURUSD',?,?,1,1,0,0,0,100)", [(run, 1, '2024-01-01T23:00:00', 1, 'buy', 'in'), (run, 2, '2024-01-02T00:00:00', 2, 'sell', 'out')])
    before = database.read_bytes()
    response = _client(database, tmp_path).get("/final-results-report/cand_approved")
    assert response.status_code == 200
    run = response.json()["final_oos"]
    assert run["balance"]["clock"] == "broker_server_naive_unknown_offset"
    assert run["capital"]["clock"] == "broker_server_naive_unknown_offset"
    assert run["trade_ledger"]["clock"] == "broker_server_naive_unknown_offset"
    assert run["trade_ledger"]["trades"][0]["close_time"] == "2024-01-02T00:00:00"
    assert database.read_bytes() == before


def test_catalogues_do_not_construct_ledgers_but_detail_does(tmp_path: Path, monkeypatch) -> None:
    from rtb.storage import final_results_report as storage

    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    calls = []
    original = storage.trade_ledger

    def counted(conn, backtest_id):
        calls.append(backtest_id)
        return original(conn, backtest_id)

    monkeypatch.setattr(storage, "trade_ledger", counted)
    client = _client(database, tmp_path)
    response = client.get("/final-results-report")
    assert response.status_code == 200
    assert "trade_ledger" not in response.text
    with sqlite3.connect(database) as conn:
        assert "trade_ledger" not in str(storage.list_report_catalogue(conn, verdict=None, symbol=None, timeframe=None, campaign_id=None, search=None, limit=100, offset=0))
    assert calls == []
    response = client.get("/final-results-report/sources/operational/cand_approved")
    assert response.status_code == 200
    assert "trade_ledger" in response.json()["final_oos"]
    assert len(calls) == 1


def test_ledger_projects_fifo_closes_and_preserves_read_only_endpoint(tmp_path: Path) -> None:
    database = tmp_path / "ledger.db"
    _seed_catalog(database)
    with sqlite3.connect(database) as conn:
        candidate = conn.execute("SELECT id FROM candidates WHERE candidate_id='cand_approved'").fetchone()[0]
        run = conn.execute("SELECT backtest_id FROM oos_results WHERE candidate_id=?", (candidate,)).fetchone()[0]
        conn.execute("INSERT INTO candidate_backtests (candidate_id,stage,backtest_id,recorded_at_utc) VALUES (?, 'winner-revalidation', ?, '2024-02-02T00:00:00Z')", (candidate, run))
        conn.execute("INSERT INTO backtest_openings (backtest_id,opening_balance,opening_balance_at_utc) VALUES (?,1000,'2024-01-01T00:00:00Z')", (run,))
        rows = [
            (1, 11, "buy", "in", 1, 10, -2, 0, 0, 998, "open A"),
            (2, 12, "buy", "in", 1, 20, -2, 0, 0, 996, "open B"),
            (3, 13, "sell", "out", 1.5, 30, -3, -1, 30, 1022, "partial"),
            (4, 14, "sell", "out", .5, 25, -1, 0, 5, 1026, "finish"),
            (5, 15, "sell", "in", 1, 20, -1, 0, 0, 1025, "short"),
            (6, 16, "buy", "out", 1, 18, -1, -.5, 4, 1027.5, "short close"),
        ]
        conn.executemany("INSERT INTO deals (backtest_id,seq,time_utc,deal_ticket,symbol,type,direction,volume,price,commission,swap,profit,balance,comment) VALUES (?,?,?,?,'EURUSD',?,?,?,?,?,?,?, ?,?)", [(run, seq, f"2024-01-0{seq}T00:00:00Z", ticket, typ, direction, volume, price, commission, swap, profit, balance, comment) for seq, ticket, typ, direction, volume, price, commission, swap, profit, balance, comment in rows])
    before = database.read_bytes()
    response = _client(database, tmp_path).get("/final-results-report/sources/operational/cand_approved")
    assert response.status_code == 200
    payload = response.json()
    ledger = payload["final_oos"]["trade_ledger"]
    selected_ledger = payload["selected_model4_is"]["trade_ledger"]
    assert selected_ledger["status"] == "unavailable"
    assert "binding" in selected_ledger["reason"]
    assert selected_ledger["trades"] == []
    assert ledger["status"] == "available"
    assert ledger["reason"] is None
    assert ledger["pairing"] == "fifo"
    assert ledger["initial_balance"] == 1000
    assert len(ledger["trades"]) == 3
    first, second, short = ledger["trades"]
    assert first == {"sequence": 1, "ticket": 13, "symbol": "EURUSD", "direction": "long", "open_time": "2024-01-01T00:00:00Z", "open_price": pytest.approx(40 / 3), "volume": 1.5, "close_time": "2024-01-03T00:00:00Z", "close_price": 30, "profit": 30, "commission": -6, "swap": -1, "net": 23, "balance_after": 1022, "close_comment": "partial", "duration_seconds": pytest.approx(144000), "fifo_assumed": True}
    assert second["volume"] == .5 and second["fifo_assumed"] is True
    assert short["direction"] == "short" and short["fifo_assumed"] is False
    assert short["net"] == pytest.approx(1.5)
    assert database.read_bytes() == before


def test_ledger_keeps_unevidenced_initial_balance_null(tmp_path: Path) -> None:
    database = tmp_path / "no-opening.db"
    _seed_catalog(database)
    with sqlite3.connect(database) as conn:
        run = conn.execute("SELECT backtest_id FROM oos_results WHERE candidate_id=(SELECT id FROM candidates WHERE candidate_id='cand_approved')").fetchone()[0]
        conn.executemany("INSERT INTO deals (backtest_id,seq,time_utc,deal_ticket,symbol,type,direction,volume,price,commission,swap,profit,balance) VALUES (?,?,?,?,'EURUSD',?,?,1,1,0,0,0,100)", [(run, 1, '2024-01-01T00:00:00Z', 1, 'buy', 'in'), (run, 2, '2024-01-02T00:00:00Z', 2, 'sell', 'out')])
    ledger = _client(database, tmp_path).get("/final-results-report/cand_approved").json()["final_oos"]["trade_ledger"]
    assert ledger["status"] == "available"
    assert ledger["initial_balance"] is None
    assert ledger["trades"][0]["fifo_assumed"] is False


def test_missing_deals_and_absent_selected_run_are_explicit(tmp_path: Path) -> None:
    database = tmp_path / "missing.db"
    _seed_catalog(database)
    before = database.read_bytes()
    response = _client(database, tmp_path).get("/final-results-report/sources/operational/candidate-rejected")
    assert response.status_code == 200
    payload = response.json()
    assert payload["recorded_summary"]["verdict"] == "rejected"
    assert payload["selected_model4_is"]["available"] is False
    for run in (payload["selected_model4_is"], payload["final_oos"]):
        ledger = run["trade_ledger"]
        assert ledger["status"] == "unavailable"
        assert ledger["reason"]
        assert ledger["initial_balance"] is None
        assert ledger["trades"] == []
    assert database.read_bytes() == before
