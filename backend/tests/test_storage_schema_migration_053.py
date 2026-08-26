"""Migration 053 pins new capture deadlines without inventing historical authority."""

from __future__ import annotations

import sqlite3

import pytest

from rtb.storage import schema


def test_v53_preserves_populated_operation_history_and_pins_new_authority() -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys=ON")
    schema.apply_migrations(conn, target_version=52)
    conn.execute(
        "INSERT INTO terminal_profile_operations VALUES (?,?,?,?,?,?,?)",
        ("legacy", "research_01", "failed", "owner", "before", "before", "old"),
    )
    conn.commit()

    assert schema.apply_migrations(conn) == schema.latest_version()
    assert conn.execute(
        "SELECT a.operation_id FROM terminal_profile_operations o LEFT JOIN "
        "terminal_profile_capture_authorities a ON a.operation_id=o.id WHERE o.id='legacy'"
    ).fetchone() == (None,)
    conn.execute(
        "INSERT INTO terminal_profile_operations VALUES (?,?,?,?,?,?,?)",
        ("new", "research_01", "active", "owner-2", "start", None, None),
    )
    conn.execute(
        "INSERT INTO terminal_profile_capture_authorities VALUES (?,?,?)",
        ("new", 1_500_000, "deadline"),
    )
    with pytest.raises(sqlite3.IntegrityError, match="write-once"):
        conn.execute("UPDATE terminal_profile_capture_authorities SET budget_microseconds=2000000")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        conn.execute("DELETE FROM terminal_profile_capture_authorities")
