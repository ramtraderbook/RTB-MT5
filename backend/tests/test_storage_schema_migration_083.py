"""Acceptance coverage for post-screening final-OOS grants."""
from __future__ import annotations

import sqlite3

import pytest

from rtb.storage.schema import (
    apply_migrations,
    current_version,
    latest_version,
    mission_write_authority,
)


def test_083_adds_append_only_post_screening_final_oos_grants() -> None:
    conn = sqlite3.connect(":memory:")
    try:
        apply_migrations(conn, target_version=83)

        assert current_version(conn) == 83
        assert latest_version() == 85
        assert conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name='unattended_mission_post_screening_final_oos_grants'"
        ).fetchone() == ("unattended_mission_post_screening_final_oos_grants",)
    finally:
        conn.close()


def test_083_grant_guards_refuse_unauthorized_and_non_append_only_writes() -> None:
    conn = sqlite3.connect(":memory:")
    try:
        apply_migrations(conn)
        values = (
            "mission-083", 1, 2, "job-083", "grant-083", "operator",
            "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z",
        )
        statement = (
            "INSERT INTO unattended_mission_post_screening_final_oos_grants("
            "mission_id,campaign_id,candidate_id,predecessor_operator_job_id,grant_id,actor,"
            "screening_decision_recorded_at_utc,granted_at_utc) VALUES(?,?,?,?,?,?,?,?)"
        )
        conn.execute("PRAGMA foreign_keys=OFF")
        with mission_write_authority(conn), pytest.raises(
            sqlite3.IntegrityError, match="subjects are invalid"
        ):
            conn.execute(statement, values)
        conn.rollback()
        conn.execute("DROP TRIGGER unattended_mission_post_screening_final_oos_grants_subjects")
        with pytest.raises(sqlite3.IntegrityError, match="write authority"):
            conn.execute(statement, values)
        conn.rollback()
        with mission_write_authority(conn):
            conn.execute(statement, values)
        conn.commit()

        for sql, parameters, message in (
            (
                "UPDATE unattended_mission_post_screening_final_oos_grants SET actor='other'",
                (), "immutable",
            ),
            ("DELETE FROM unattended_mission_post_screening_final_oos_grants", (), "immutable"),
            ("INSERT OR REPLACE INTO unattended_mission_post_screening_final_oos_grants("
             "mission_id,campaign_id,candidate_id,predecessor_operator_job_id,grant_id,actor,"
             "screening_decision_recorded_at_utc,granted_at_utc) VALUES(?,?,?,?,?,?,?,?)",
             values, "immutable"),
            ("INSERT OR REPLACE INTO unattended_mission_post_screening_final_oos_grants("
             "rowid,mission_id,campaign_id,candidate_id,predecessor_operator_job_id,grant_id,actor,"
             "screening_decision_recorded_at_utc,granted_at_utc) VALUES(?,?,?,?,?,?,?,?,?)",
             (1, *values), "immutable"),
        ):
            with pytest.raises(sqlite3.IntegrityError, match=message):
                with mission_write_authority(conn):
                    conn.execute(sql, parameters)
            conn.rollback()
        assert conn.execute(
            "SELECT mission_id,campaign_id,candidate_id,predecessor_operator_job_id,"
            "grant_id,actor FROM unattended_mission_post_screening_final_oos_grants"
        ).fetchone() == ("mission-083", 1, 2, "job-083", "grant-083", "operator")
    finally:
        conn.close()
