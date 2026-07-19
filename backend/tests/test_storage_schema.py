"""Tests for the `rtb.storage` migration runner (PR1, Phase 1).

Covers spec `strategy-persistence` scenarios: schema created on first
use with `schema_version` tracked, repeated init is a no-op, and a
downgrade attempt is rejected without mutating the database.

Mandatory RED tests (task 1.2-1.4): written before `rtb.storage.db`
and `rtb.storage.schema` existed and failed at collection time
(`ModuleNotFoundError`). They now pass against `db.py`/`schema.py`
(tasks 1.5-1.6).
"""

from __future__ import annotations

import sqlite3

import pytest

from rtb.storage import db, schema
from rtb.storage.errors import SchemaDowngradeError


def _table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return {row[0] for row in rows}


class TestFreshInitCreatesSchema:
    """Spec scenario: first run creates schema + schema_version recorded."""

    def test_fresh_connect_creates_expected_tables(self) -> None:
        conn = db.connect(":memory:")

        assert _table_names(conn) >= {"strategies", "backtests", "deals", "baselines"}

    def test_fresh_connect_records_current_user_version(self) -> None:
        conn = db.connect(":memory:")

        version = conn.execute("PRAGMA user_version").fetchone()[0]
        assert version == schema.latest_version()
        assert version > 0

    def test_fresh_connect_enables_wal_and_foreign_keys(self, tmp_path) -> None:
        conn = db.connect(tmp_path / "wal_check.sqlite3")

        journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        foreign_keys = conn.execute("PRAGMA foreign_keys").fetchone()[0]
        assert journal_mode.lower() == "wal"
        assert foreign_keys == 1


class TestRepeatedInitIsNoOp:
    """Spec scenario: repeated init at current schema_version leaves data
    unchanged."""

    def test_reapplying_migrations_on_open_connection_is_noop(self) -> None:
        conn = db.connect(":memory:")
        conn.execute(
            "INSERT INTO strategies (strategy_id, version, magic_number, symbol, "
            "timeframe, created_at_utc) VALUES (?, ?, ?, ?, ?, ?)",
            ("ea_alpha", 1, 100001, "EURUSD", "H1", "2026-01-01T00:00:00Z"),
        )
        conn.commit()
        version_before = conn.execute("PRAGMA user_version").fetchone()[0]

        result = schema.apply_migrations(conn)

        version_after = conn.execute("PRAGMA user_version").fetchone()[0]
        rows = conn.execute("SELECT strategy_id FROM strategies").fetchall()
        assert result == version_before
        assert version_after == version_before
        assert rows == [("ea_alpha",)]

    def test_reconnecting_to_same_file_preserves_data(self, tmp_path) -> None:
        db_path = tmp_path / "repeat_init.sqlite3"
        conn1 = db.connect(db_path)
        conn1.execute(
            "INSERT INTO strategies (strategy_id, version, magic_number, symbol, "
            "timeframe, created_at_utc) VALUES (?, ?, ?, ?, ?, ?)",
            ("ea_beta", 1, 100002, "GBPUSD", "M15", "2026-01-01T00:00:00Z"),
        )
        conn1.commit()
        conn1.close()

        conn2 = db.connect(db_path)

        rows = conn2.execute("SELECT strategy_id FROM strategies").fetchall()
        assert rows == [("ea_beta",)]
        assert conn2.execute("PRAGMA user_version").fetchone()[0] == schema.latest_version()


class TestDowngradeRejected:
    """Spec scenario: downgrade attempt raises explicit error, no
    mutation."""

    def test_downgrade_target_raises_without_mutating_version(self) -> None:
        conn = db.connect(":memory:")
        version_before = conn.execute("PRAGMA user_version").fetchone()[0]

        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=version_before - 1)

        version_after = conn.execute("PRAGMA user_version").fetchone()[0]
        assert version_after == version_before

    def test_downgrade_target_raises_without_dropping_tables(self) -> None:
        conn = db.connect(":memory:")
        tables_before = _table_names(conn)

        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=0)

        assert _table_names(conn) == tables_before
