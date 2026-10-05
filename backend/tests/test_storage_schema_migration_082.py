from __future__ import annotations

import sqlite3

import pytest

from rtb.operator_jobs.native_outcome import classify_native_operator_decision_required
from rtb.storage.schema import (
    apply_migrations,
    current_version,
    latest_version,
    mission_write_authority,
)


def test_migration_082_adds_append_only_mission_screening_continuations() -> None:
    conn = sqlite3.connect(":memory:")
    try:
        apply_migrations(conn, target_version=81)
        apply_migrations(conn, target_version=82)

        assert current_version(conn) == 82
        assert latest_version() >= 82
        assert conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name='unattended_mission_drive_continuations'"
        ).fetchone() == ("unattended_mission_drive_continuations",)
        assert {
            row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger' "
                "AND name LIKE 'unattended_mission_drive_continuations_%'"
            )
        } == {
            "unattended_mission_drive_continuations_no_update",
            "unattended_mission_drive_continuations_no_delete",
            "unattended_mission_drive_continuations_no_reinsert",
            "unattended_mission_drive_continuations_requires_write_authority",
            "unattended_mission_drive_continuations_subjects",
        }
    finally:
        conn.close()


@pytest.mark.parametrize(
    "document",
    (
        {"kind": "OPERATOR_DECISION_REQUIRED", "exit_code": 0},
        {
            "kind": "OPERATOR_DECISION_REQUIRED", "exit_code": 0,
            "retry_hint": "confirm-oos-spend", "divergence_incident_id": None,
            "final_state": "OPTIMIZED", "stopped_at": "OPTIMIZED",
        },
        {
            "kind": "OPERATOR_DECISION_REQUIRED", "exit_code": 0,
            "retry_hint": "screening-continue", "divergence_incident_id": 1,
            "final_state": "OPTIMIZED", "stopped_at": "OPTIMIZED",
        },
    ),
)
def test_screening_pause_classifier_refuses_non_screening_operator_pauses(document) -> None:
    import json

    document.update({"candidate_id": "candidate", "campaign_id": "campaign"})
    assert classify_native_operator_decision_required(
        state="succeeded", exit_code=0, stdout=json.dumps(document),
        candidate_id="candidate", campaign_id="campaign",
    ) is None


class TestMigration082ContinuationGuards:
    @pytest.fixture()
    def conn(self) -> sqlite3.Connection:
        connection = sqlite3.connect(":memory:")
        apply_migrations(connection)
        connection.execute("PRAGMA foreign_keys=OFF")
        yield connection
        connection.close()

    def test_write_authority_and_full_append_only_identity_matrix(
        self, conn: sqlite3.Connection,
    ) -> None:
        columns = (
            "mission_id,campaign_id,candidate_id,predecessor_operator_job_id,"
            "continuation_operator_job_id,final_oos_effect_id,screening_decision_recorded_at_utc"
        )
        values = "'mission-a',1,1,'predecessor-a','successor-a',NULL,'2026-01-01T00:00:00Z'"
        # Isolate authority from the independent relational subject guard.
        conn.execute("DROP TRIGGER unattended_mission_drive_continuations_subjects")
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError, match="write authority"):
            conn.execute(
                f"INSERT INTO unattended_mission_drive_continuations ({columns}) VALUES ({values})"
            )
        conn.rollback()
        conn.execute("DROP TRIGGER unattended_mission_drive_continuations_requires_write_authority")
        conn.execute(
            f"INSERT INTO unattended_mission_drive_continuations ({columns}) VALUES ({values})"
        )
        conn.commit()
        assert conn.execute(
            "SELECT rowid FROM unattended_mission_drive_continuations"
        ).fetchone() == (1,)
        with pytest.raises(sqlite3.IntegrityError, match="continuation is immutable"):
            conn.execute("UPDATE unattended_mission_drive_continuations SET campaign_id=2")
        conn.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="continuation is immutable"):
            conn.execute("DELETE FROM unattended_mission_drive_continuations")
        conn.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="continuation is immutable"):
            conn.execute(
                f"INSERT OR REPLACE INTO unattended_mission_drive_continuations ({columns}) "
                "VALUES ('mission-b',2,2,'predecessor-a','successor-b',NULL,'2026-01-02T00:00:00Z')"
            )
        conn.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="continuation is immutable"):
            conn.execute(
                f"INSERT OR REPLACE INTO unattended_mission_drive_continuations (rowid,{columns}) "
                "VALUES (1,'mission-b',2,2,'predecessor-b','successor-b',NULL,"
                "'2026-01-02T00:00:00Z')"
            )
        conn.rollback()

    @pytest.mark.parametrize(
        "columns,values",
        (
            (
                "mission_id,campaign_id,candidate_id,predecessor_operator_job_id,continuation_operator_job_id,screening_decision_recorded_at_utc",
                "'wrong-mission',1,1,'predecessor-a','successor-a','2026-01-01T00:00:00Z'",
            ),
            (
                "mission_id,campaign_id,candidate_id,predecessor_operator_job_id,continuation_operator_job_id,screening_decision_recorded_at_utc",
                "'mission-a',2,99,'predecessor-a','successor-a','2026-01-01T00:00:00Z'",
            ),
        ),
    )
    def test_subject_guard_refuses_mismatched_mission_candidate_and_jobs(
        self, conn: sqlite3.Connection, columns: str, values: str,
    ) -> None:
        with mission_write_authority(conn), pytest.raises(
            sqlite3.IntegrityError, match="continuation subjects are invalid"
        ):
            conn.execute(
                f"INSERT INTO unattended_mission_drive_continuations ({columns}) VALUES ({values})"
            )


def test_screening_pause_classifier_accepts_only_driver_marker() -> None:
    import json

    assert classify_native_operator_decision_required(
        state="succeeded", exit_code=0, stdout=json.dumps({
            "kind": "OPERATOR_DECISION_REQUIRED", "exit_code": 0,
            "candidate_id": "candidate", "campaign_id": "campaign",
            "retry_hint": "screening-continue", "divergence_incident_id": None,
            "final_state": "OPTIMIZED", "stopped_at": "OPTIMIZED",
        }), candidate_id="candidate", campaign_id="campaign",
    ) is not None
