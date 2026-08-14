from __future__ import annotations

import sqlite3

import pytest

from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.rowid_audit import audit_non_positive_rowids
from rtb.storage.schema import apply_migrations, current_version, latest_version


@pytest.mark.parametrize("starting_version", [0, 30, 32])
def test_supported_schema_migrates_to_attested_latest(starting_version: int) -> None:
    conn = sqlite3.connect(":memory:")
    if starting_version:
        apply_migrations(conn, target_version=starting_version)

    apply_migrations(conn)

    assert current_version(conn) == latest_version()
    assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert verify_migration_attestation(conn).verdict == "verified"
    assert audit_non_positive_rowids(conn).verdict == "clean"
