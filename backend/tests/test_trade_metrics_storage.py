from __future__ import annotations

import sqlite3

import pytest

from rtb.storage.db import connect

_COLUMNS = "backtest_id,formula_version,input_fingerprint,metrics_json,computed_at_utc"


def test_trade_metrics_rows_are_write_once() -> None:
    conn = connect(":memory:")
    try:
        conn.execute("PRAGMA foreign_keys=OFF")
        values = (1, "trade-metrics-v2", "a" * 64, "{}", "2026-01-01T00:00:00Z")
        conn.execute(f"INSERT INTO backtest_trade_metrics ({_COLUMNS}) VALUES (?,?,?,?,?)", values)
        for statement in (
            "UPDATE backtest_trade_metrics SET metrics_json='{}'",
            "DELETE FROM backtest_trade_metrics",
            f"INSERT OR REPLACE INTO backtest_trade_metrics ({_COLUMNS}) "
            "VALUES (1,'trade-metrics-v2','b','{}','now')",
            f"INSERT OR REPLACE INTO backtest_trade_metrics (id,{_COLUMNS}) "
            "VALUES (1,2,'v2','b','{}','now')",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(statement)
        assert conn.execute(f"SELECT {_COLUMNS} FROM backtest_trade_metrics").fetchall() == [values]
    finally:
        conn.close()


def test_repository_is_idempotent_and_rejects_conflicting_fingerprint() -> None:
    from rtb.storage.trade_metrics import TradeMetricsConflictError, TradeMetricsRepository

    conn = connect(":memory:")
    try:
        conn.execute("PRAGMA foreign_keys=OFF")
        repo = TradeMetricsRepository(conn)
        assert repo.insert_if_absent(1, "v2", "abc", "{}", "now") is True
        assert repo.insert_if_absent(1, "v2", "abc", '{"changed":true}', "later") is False
        assert repo.get(1, "v2") == (1, "v2", "abc", "{}", "now")
        assert repo.get(1, "v1") is None
        with pytest.raises(TradeMetricsConflictError):
            repo.insert_if_absent(1, "v2", "different", "{}", "later")
        assert repo.get(1, "v2") == (1, "v2", "abc", "{}", "now")
    finally:
        conn.close()


def test_trade_metrics_references_backtest() -> None:
    conn = connect(":memory:")
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                f"INSERT INTO backtest_trade_metrics ({_COLUMNS}) VALUES (?,?,?,?,?)",
                (999, "trade-metrics-v2", "a" * 64, "{}", "2026-01-01T00:00:00Z"),
            )
    finally:
        conn.close()
