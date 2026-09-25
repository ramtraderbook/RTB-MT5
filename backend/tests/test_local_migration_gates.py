from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from rtb.storage import db
from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.rowid_audit import audit_non_positive_rowids
from rtb.storage.schema import (
    _canonical_schema_sha256,
    apply_migrations,
    current_version,
    latest_version,
)

_SUPPORTED_STARTING_VERSIONS = tuple(
    dict.fromkeys((0, 30, 32, latest_version() - 1))
)


@pytest.mark.parametrize("starting_version", _SUPPORTED_STARTING_VERSIONS)
def test_supported_schema_migrates_to_attested_latest(starting_version: int) -> None:
    conn = sqlite3.connect(":memory:")
    if starting_version:
        apply_migrations(conn, target_version=starting_version)

    apply_migrations(conn)

    assert current_version(conn) == latest_version()
    assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert verify_migration_attestation(conn).verdict == "verified"
    assert audit_non_positive_rowids(conn).verdict == "clean"


def _initialize_with_cli(path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    environment = os.environ | {
        "PYTHONPATH": os.pathsep.join((str(root / "backend" / "src"), str(root / "backend")))
    }
    result = subprocess.run(
        [sys.executable, "-m", "rtb.api", "--db", str(path), "--init-db"],
        cwd=root,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def _attested_schema_hash(path: Path) -> str:
    conn = db.connect(path)
    try:
        assert current_version(conn) == latest_version()
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert verify_migration_attestation(conn).verdict == "verified"
        assert audit_non_positive_rowids(conn).verdict == "clean"
        return _canonical_schema_sha256(conn)
    finally:
        conn.close()


def test_migration_081_upgrade_attests_mission_binding_reinsert_guards() -> None:
    conn = sqlite3.connect(":memory:")
    try:
        apply_migrations(conn, target_version=80)
        apply_migrations(conn)
        assert current_version(conn) == 90
        assert verify_migration_attestation(conn).verdict == "verified"
        assert {
            row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger' "
                "AND name IN ('unattended_mission_campaign_bindings_no_reinsert', "
                "'unattended_mission_drive_bindings_no_reinsert')"
            )
        } == {
            "unattended_mission_campaign_bindings_no_reinsert",
            "unattended_mission_drive_bindings_no_reinsert",
        }
        assert conn.execute(
            "SELECT source FROM schema_migrations WHERE version=81"
        ).fetchone() == ("executed",)
        assert conn.execute(
            "SELECT source FROM schema_migrations WHERE version=82"
        ).fetchone() == ("executed",)
        assert conn.execute(
            "SELECT source FROM schema_migrations WHERE version=84"
        ).fetchone() == ("executed",)
        assert conn.execute(
            "SELECT source FROM schema_migrations WHERE version=85"
        ).fetchone() == ("executed",)
        assert conn.execute(
            "SELECT source FROM schema_migrations WHERE version=86"
        ).fetchone() == ("executed",)
        assert conn.execute(
            "SELECT source FROM schema_migrations WHERE version=87"
        ).fetchone() == ("executed",)
        assert conn.execute(
            "SELECT source FROM schema_migrations WHERE version=88"
        ).fetchone() == ("executed",)
        assert conn.execute(
            "SELECT source FROM schema_migrations WHERE version=90"
        ).fetchone() == ("executed",)
    finally:
        conn.close()


def test_clean_database_matches_previous_version_upgrade(tmp_path: Path) -> None:
    """Every new migration must prove both bootstrap and upgrade replay."""
    fresh_path = tmp_path / "fresh.db"
    previous_path = tmp_path / "previous.db"

    previous = sqlite3.connect(previous_path)
    try:
        apply_migrations(previous, target_version=latest_version() - 1)
    finally:
        previous.close()

    _initialize_with_cli(fresh_path)
    _initialize_with_cli(previous_path)

    assert _attested_schema_hash(fresh_path) == _attested_schema_hash(previous_path)
