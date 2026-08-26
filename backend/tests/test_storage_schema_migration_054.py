"""Migration 054 closes the implicit-rowid drive-recovery replace bypass."""

from __future__ import annotations

import sqlite3

import pytest

from rtb.storage import schema


def _isolated_drive_recovery_guard(version: int) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn, target_version=version)
    for trigger in (
        "drive_recoveries_valid_predecessor",
        "drive_recoveries_valid_chain",
        "drive_recoveries_valid_successor",
    ):
        conn.execute(f"DROP TRIGGER {trigger}")
    conn.execute(
        "INSERT INTO drive_recoveries VALUES (?,?,?,?,?,?)",
        ("root-a", "predecessor-a", "successor-a", 1, "key-a", "before"),
    )
    conn.commit()
    return conn


def _replace_occupied_rowid(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO drive_recoveries "
        "(rowid,root_job_id,predecessor_job_id,successor_job_id,ordinal,"
        "replacement_idempotency_key,created_at_utc) VALUES (1,?,?,?,?,?,?)",
        ("root-b", "predecessor-b", "successor-b", 1, "key-b", "after"),
    )


def test_v54_rejects_replace_that_v53_silently_applies() -> None:
    vulnerable = _isolated_drive_recovery_guard(53)
    _replace_occupied_rowid(vulnerable)
    assert vulnerable.execute(
        "SELECT root_job_id,created_at_utc FROM drive_recoveries"
    ).fetchall() == [("root-b", "after")]

    protected = _isolated_drive_recovery_guard(53)
    schema.apply_migrations(protected, target_version=54)
    with pytest.raises(sqlite3.IntegrityError, match="write-once"):
        _replace_occupied_rowid(protected)
    assert protected.execute(
        "SELECT root_job_id,created_at_utc FROM drive_recoveries"
    ).fetchall() == [("root-a", "before")]


def test_v54_is_the_only_schema_tail_pin() -> None:
    versions = [version for version, _ in schema.MIGRATIONS]
    assert versions == list(range(1, max(versions) + 1))
    assert schema.MIGRATIONS[-1] == (
        54,
        schema._MIGRATION_054_DRIVE_RECOVERY_ROWID_GUARD,
    )
