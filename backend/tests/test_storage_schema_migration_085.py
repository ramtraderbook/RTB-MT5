"""Acceptance coverage for mission-aware technical recovery authority."""
from __future__ import annotations

import sqlite3

from rtb.storage.schema import apply_migrations, current_version, latest_version


def test_085_adds_immutable_incident_bound_technical_recovery_authority() -> None:
    conn = sqlite3.connect(":memory:")
    try:
        apply_migrations(conn)

        assert current_version(conn) == latest_version() == 85
        table = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' "
            "AND name='unattended_mission_technical_recovery_authorities'"
        ).fetchone()
        assert table is not None
        assert "mission_id" in table[0]
        assert "predecessor_operator_job_id" in table[0]
        assert "successor_operator_job_id" in table[0]
        assert "actor" in table[0]
        assert "idempotency_key" in table[0]
        assert "expires_at_utc" in table[0]
        trigger = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' "
            "AND name='unattended_mission_technical_recovery_authorities_subjects'"
        ).fetchone()
        assert trigger is not None
        assert "unattended_mission_drive_continuations" in trigger[0]
        assert "technical_execution_failure" in trigger[0]
        assert "DRIVE_ADMISSION" in trigger[0]
        assert "TRANSIENT_RETRY" in trigger[0]
    finally:
        conn.close()
