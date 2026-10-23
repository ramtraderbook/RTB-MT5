"""Acceptance coverage for unattended-mission migrations 070--081."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.rowid_audit import audit_non_positive_rowids
from rtb.storage.schema import (
    _canonical_schema_sha256,
    apply_migrations,
    current_version,
    latest_version,
    mission_write_authority,
)


@pytest.mark.parametrize("starting_version", range(69, 81))
def test_every_historical_unattended_mission_boundary_upgrades_cleanly(
    tmp_path: Path, starting_version: int
) -> None:
    conn = sqlite3.connect(tmp_path / f"v{starting_version}.db")
    try:
        apply_migrations(conn, target_version=starting_version)
        apply_migrations(conn)

        assert current_version(conn) == latest_version()
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert verify_migration_attestation(conn).verdict == "verified"
        assert audit_non_positive_rowids(conn).verdict == "clean"
    finally:
        conn.close()


def test_fresh_latest_and_069_upgrade_are_canonically_equivalent(tmp_path: Path) -> None:
    fresh = sqlite3.connect(tmp_path / "fresh.db")
    upgraded = sqlite3.connect(tmp_path / "upgraded.db")
    try:
        apply_migrations(fresh)
        apply_migrations(upgraded, target_version=69)
        apply_migrations(upgraded)

        assert _canonical_schema_sha256(fresh) == _canonical_schema_sha256(upgraded)
        objects = {
            row[0]
            for row in fresh.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'trigger')"
            )
        }
        assert {
            "unattended_missions",
            "unattended_mission_transitions",
            "unattended_mission_effects",
            "unattended_mission_budget_reservations",
            "unattended_missions_insert_requires_write_authority",
            "unattended_mission_transitions_insert_requires_write_authority",
            "unattended_mission_effects_insert_requires_write_authority",
            "unattended_mission_effects_update_requires_write_authority",
        } <= objects
    finally:
        fresh.close()
        upgraded.close()


def test_080_upgrade_preserves_whole_seconds_and_admits_microseconds() -> None:
    conn = sqlite3.connect(":memory:")
    try:
        apply_migrations(conn, target_version=79)
        with mission_write_authority(conn):
            conn.execute(
                "INSERT INTO unattended_missions("
                "mission_id,digest,state,readiness,authorization_json,expires_at_utc"
                ") VALUES(?,?,?,?,?,?)",
                (
                    "mission-080", "d" * 64, "AUTHORIZED", "ready_to_author", "{}",
                    "2030-01-01T00:00:00Z",
                ),
            )
            conn.execute(
                "INSERT INTO unattended_mission_budget_reservations("
                "mission_id,reservation_id,kind,logical_subject,intent_sha256,reserved_at_utc"
                ") VALUES(?,?,?,?,?,?)",
                (
                    "mission-080", "whole-second", "MODEL1", "subject", "a" * 64,
                    "2026-01-01T00:00:00Z",
                ),
            )
        # Compare the entire original schema projection, not fields added by later migrations.
        columns = ["rowid", *(row[1] for row in conn.execute(
            "PRAGMA table_info(unattended_mission_budget_reservations)"
        ))]
        original_fields = ",".join(f'"{column}"' for column in columns)
        preserved_row = f"SELECT {original_fields} FROM unattended_mission_budget_reservations"
        before = conn.execute(preserved_row).fetchone()
        conn.commit()

        apply_migrations(conn)

        assert current_version(conn) == latest_version()
        assert verify_migration_attestation(conn).verdict == "verified"
        assert conn.execute(preserved_row).fetchone() == before
        assert conn.execute(
            "SELECT subject_layout_version FROM unattended_mission_budget_reservations"
        ).fetchone() == (0,)
        with mission_write_authority(conn):
            conn.execute(
                "INSERT INTO unattended_mission_budget_reservations("
                "mission_id,reservation_id,kind,logical_subject,intent_sha256,reserved_at_utc"
                ") VALUES(?,?,?,?,?,?)",
                (
                    "mission-080", "microseconds", "MODEL1", "subject", "b" * 64,
                    "2026-01-01T00:00:00.500000Z",
                ),
            )
        assert conn.execute(
            "SELECT reserved_at_utc FROM unattended_mission_budget_reservations "
            "WHERE reservation_id='microseconds'"
        ).fetchone() == ("2026-01-01T00:00:00.500000Z",)
    finally:
        conn.close()


class _FailDuringMigration075(sqlite3.Connection):
    """Test-only partial script execution to prove the migration transaction rolls back."""

    def executescript(self, script: str):  # type: ignore[override]
        marker = "CREATE TRIGGER unattended_mission_effects_insert_requires_write_authority"
        if marker not in script:
            return super().executescript(script)
        super().executescript(script.split(marker, maxsplit=1)[0])
        raise sqlite3.OperationalError("injected migration 075 failure")


def test_075_mid_script_failure_leaves_no_partial_schema_or_ledger_then_retries(
    tmp_path: Path,
) -> None:
    path = tmp_path / "v74.db"
    setup = sqlite3.connect(path)
    try:
        apply_migrations(setup, target_version=74)
        before_hash = _canonical_schema_sha256(setup)
        before_objects = setup.execute(
            "SELECT type,name,tbl_name,COALESCE(sql,'') FROM sqlite_master "
            "WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name"
        ).fetchall()
    finally:
        setup.close()

    failing = sqlite3.connect(path, factory=_FailDuringMigration075)
    try:
        with pytest.raises(sqlite3.OperationalError, match="injected migration 075 failure"):
            apply_migrations(failing)
        assert current_version(failing) == 74
        assert _canonical_schema_sha256(failing) == before_hash
        assert failing.execute(
            "SELECT type,name,tbl_name,COALESCE(sql,'') FROM sqlite_master "
            "WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name"
        ).fetchall() == before_objects
        assert failing.execute(
            "SELECT count(*) FROM schema_migrations WHERE version=75"
        ).fetchone() == (0,)
    finally:
        failing.close()

    retry = sqlite3.connect(path)
    try:
        apply_migrations(retry)
        assert current_version(retry) == latest_version()
        assert verify_migration_attestation(retry).verdict == "verified"
        assert _canonical_schema_sha256(retry) != before_hash
    finally:
        retry.close()


class TestMigration081BindingReinsertGuards:
    @pytest.fixture()
    def conn(self, tmp_path: Path) -> sqlite3.Connection:
        connection = sqlite3.connect(tmp_path / "v81.db")
        apply_migrations(connection)
        for trigger in (
            "unattended_mission_campaign_bindings_requires_write_authority",
            "unattended_mission_campaign_bindings_subjects",
            "unattended_mission_drive_bindings_requires_write_authority",
            "unattended_mission_drive_bindings_subjects",
            "unattended_mission_drive_bindings_final_oos_subject",
        ):
            connection.execute(f"DROP TRIGGER {trigger}")
        yield connection
        connection.close()

    @pytest.mark.parametrize(
        ("table", "columns", "seed", "domain_replaces", "rowid_replace"),
        (
            (
                "unattended_mission_campaign_bindings",
                "mission_id,campaign_id,request_id",
                "'mission-a',1,1",
                ("'mission-a',2,2", "'mission-b',1,1"),
                "'mission-b',2,2",
            ),
            (
                "unattended_mission_drive_bindings",
                "mission_id,candidate_id,operator_job_id,final_oos_effect_id",
                "'mission-a',1,'job-a','effect-a'",
                (
                    "'mission-a',2,'job-b','effect-b'",
                    "'mission-b',1,'job-b','effect-b'",
                    "'mission-b',2,'job-a','effect-b'",
                    "'mission-b',2,'job-b','effect-a'",
                ),
                "'mission-b',2,'job-b','effect-b'",
            ),
        ),
    )
    def test_replace_is_refused_by_domain_and_rowid_guards(
        self,
        conn: sqlite3.Connection,
        table: str,
        columns: str,
        seed: str,
        domain_replaces: tuple[str, ...],
        rowid_replace: str,
    ) -> None:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute(f"INSERT INTO {table} ({columns}) VALUES ({seed})")
        conn.commit()

        for domain_replace in domain_replaces:
            with pytest.raises(sqlite3.IntegrityError, match="binding is immutable"):
                conn.execute(
                    f"INSERT OR REPLACE INTO {table} ({columns}) VALUES ({domain_replace})"
                )
            conn.rollback()

        with pytest.raises(sqlite3.IntegrityError, match="binding is immutable"):
            conn.execute(
                f"INSERT OR REPLACE INTO {table} (rowid,{columns}) VALUES (1,{rowid_replace})"
            )
        conn.rollback()

        assert conn.execute(f"SELECT count(*) FROM {table}").fetchone() == (1,)

    @pytest.mark.parametrize(
        ("table", "columns", "first", "second"),
        (
            (
                "unattended_mission_campaign_bindings",
                "mission_id,campaign_id,request_id",
                "'mission-a',1,1",
                "'mission-b',2,2",
            ),
            (
                "unattended_mission_drive_bindings",
                "mission_id,candidate_id,operator_job_id,final_oos_effect_id",
                "'mission-a',1,'job-a',NULL",
                "'mission-b',2,'job-b',NULL",
            ),
        ),
    )
    def test_ordinary_append_without_explicit_rowid_remains_allowed(
        self,
        conn: sqlite3.Connection,
        table: str,
        columns: str,
        first: str,
        second: str,
    ) -> None:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute(f"INSERT INTO {table} ({columns}) VALUES ({first})")
        conn.execute(f"INSERT INTO {table} ({columns}) VALUES ({second})")
        assert conn.execute(f"SELECT count(*) FROM {table}").fetchone() == (2,)
