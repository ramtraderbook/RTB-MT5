"""Acceptance coverage for exact refused mission-continuation recovery."""
from __future__ import annotations

import sqlite3

import pytest

from rtb.storage.schema import apply_migrations, current_version, latest_version


def test_084_replaces_only_the_drive_recovery_predecessor_guard() -> None:
    conn = sqlite3.connect(":memory:")
    try:
        apply_migrations(conn, target_version=84)

        assert current_version(conn) == 84
        assert latest_version() == 85
        trigger = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' "
            "AND name='drive_recoveries_valid_predecessor'"
        ).fetchone()
        assert trigger is not None
        assert "exact pre-dispatch mission-authentication predecessor" in trigger[0]
        assert "mission/job/candidate/campaign binding is not authenticated" in trigger[0]
        assert "json_type(p.stdout,'$.attempts')='null'" in trigger[0]
        assert "json_type(p.stdout,'$.oos_backtest_id')='null'" in trigger[0]
        assert "json_type(p.stdout,'$.final_state')='null'" in trigger[0]
        assert "json_type(p.stdout,'$.stopped_at')='null'" in trigger[0]
    finally:
        conn.close()


def test_084_upgrade_attests_the_replaced_guard() -> None:
    conn = sqlite3.connect(":memory:")
    try:
        apply_migrations(conn, target_version=83)
        assert current_version(conn) == 83
        assert apply_migrations(conn, target_version=84) == 84
        with pytest.raises(sqlite3.IntegrityError, match="exact pre-dispatch"):
            conn.execute(
                "INSERT INTO drive_recoveries(root_job_id,predecessor_job_id,successor_job_id,"
                "ordinal,replacement_idempotency_key,created_at_utc) "
                "VALUES('missing','missing','missing-successor',1,'missing-key','2026-01-01T00:00:00Z')"
            )
    finally:
        conn.close()
