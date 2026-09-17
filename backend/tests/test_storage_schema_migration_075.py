"""Acceptance coverage for unattended-mission migrations 070--075."""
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
)


@pytest.mark.parametrize("starting_version", range(69, 75))
def test_every_historical_unattended_mission_boundary_upgrades_cleanly(
    tmp_path: Path, starting_version: int
) -> None:
    conn = sqlite3.connect(tmp_path / f"v{starting_version}.db")
    try:
        apply_migrations(conn, target_version=starting_version)
        apply_migrations(conn)

        assert current_version(conn) == latest_version() == 75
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
            "unattended_missions_insert_requires_write_authority",
            "unattended_mission_transitions_insert_requires_write_authority",
            "unattended_mission_effects_insert_requires_write_authority",
            "unattended_mission_effects_update_requires_write_authority",
        } <= objects
    finally:
        fresh.close()
        upgraded.close()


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
        assert current_version(retry) == latest_version() == 75
        assert verify_migration_attestation(retry).verdict == "verified"
        assert _canonical_schema_sha256(retry) != before_hash
    finally:
        retry.close()
