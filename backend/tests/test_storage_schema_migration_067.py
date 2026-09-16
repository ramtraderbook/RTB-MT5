"""Migration 067 preserves the one known historical migration-063 lineage."""

from __future__ import annotations

import hashlib
import sqlite3

import pytest

from rtb.storage import schema
from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.errors import MigrationLedgerMismatchError

_CANONICAL_063_HASH = "d9f145d3647edfe88309f06477ac679d52c5cd5f6950a01a8b784a0ec8e0ced7"
_HISTORICAL_063_HASH = "59f907eeef6df208c7adc806ab19f681e8e54830cc2c1604835e9e7412452800"
_HISTORICAL_063_SCHEMA_HASH = "3193e0fb947edb6e2c249f5e90a10041845855a4d01f0cb603ef29ffc4c7a646"


def _sha256(script: str) -> str:
    return hashlib.sha256(script.encode()).hexdigest()


def _historical_v63() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn, target_version=62)
    conn.executescript(schema.HISTORICAL_MIGRATION_063_FUNNEL_SHORTLIST_BOUNDS)
    conn.execute("PRAGMA user_version = 63")
    conn.execute(
        "INSERT INTO schema_migrations "
        "(version,script_sha256,schema_sha256,applied_at_utc,source) VALUES (63,?,?,?,?)",
        (_HISTORICAL_063_HASH, _HISTORICAL_063_SCHEMA_HASH, "2026-01-01T00:00:00Z", "executed"),
    )
    conn.commit()
    return conn


def test_migration_063_constants_are_exact_and_historical_replay_is_pinned() -> None:
    assert _sha256(schema._MIGRATION_063_FUNNEL_SHORTLIST_BOUNDS) == _CANONICAL_063_HASH
    assert _sha256(schema.HISTORICAL_MIGRATION_063_FUNNEL_SHORTLIST_BOUNDS) == _HISTORICAL_063_HASH
    assert _sha256(schema._MIGRATION_067_CANONICALIZE_FUNNEL_CALIBRATION_TRIGGER) == (
        _CANONICAL_063_HASH
    )
    conn = _historical_v63()
    try:
        assert schema._canonical_schema_sha256(conn) == _HISTORICAL_063_SCHEMA_HASH
    finally:
        conn.close()


def test_historical_lineage_verifies_then_migrates_without_rewriting_row_63() -> None:
    conn = _historical_v63()
    try:
        schema.apply_migrations(conn, target_version=66)
        before = conn.execute(
            "SELECT script_sha256,schema_sha256,source FROM schema_migrations WHERE version=63"
        ).fetchone()
        assert verify_migration_attestation(conn).migration_063_provenance == "historical-exact"

        assert schema.apply_migrations(conn) == schema.latest_version()
        report = verify_migration_attestation(conn)

        assert report.migration_063_provenance == "historical-exact"
        assert conn.execute(
            "SELECT script_sha256,schema_sha256,source FROM schema_migrations WHERE version=63"
        ).fetchone() == before
        assert schema.apply_migrations(conn) == schema.latest_version()
    finally:
        conn.close()


def test_blessed_v66_upgrades_and_reopens_as_blessed(tmp_path) -> None:
    path = tmp_path / "blessed-067.db"
    conn = sqlite3.connect(path)
    try:
        schema.apply_migrations(conn, target_version=18)
        conn.execute("CREATE INDEX migration_067_blessed_probe ON strategies(strategy_id)")
        schema.apply_migrations(conn, adopt_mismatched_schema=True, target_version=66)
        assert schema.apply_migrations(conn) == schema.latest_version()
    finally:
        conn.close()
    reopened = sqlite3.connect(path)
    try:
        assert verify_migration_attestation(reopened).verdict == "verified-blessed-genesis"
    finally:
        reopened.close()


def test_migration_067_holds_lock_before_preflight(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "migration-067-lock.db"
    conn = sqlite3.connect(path)
    try:
        schema.apply_migrations(conn, target_version=66)
        validate = schema._validate_migration_067_preflight

        def assert_locked(locked: sqlite3.Connection) -> bool:
            other = sqlite3.connect(path, timeout=0)
            try:
                with pytest.raises(sqlite3.OperationalError, match="locked"):
                    other.execute("DROP TRIGGER funnel_calibration_requires_complete_attempts")
            finally:
                other.close()
            return validate(locked)

        monkeypatch.setattr(schema, "_validate_migration_067_preflight", assert_locked)
        assert schema.apply_migrations(conn, target_version=67) == 67
    finally:
        conn.close()


def test_migration_067_refuses_trigger_drift_without_mutation() -> None:
    conn = sqlite3.connect(":memory:")
    try:
        schema.apply_migrations(conn, target_version=66)
        conn.execute("DROP TRIGGER funnel_calibration_requires_complete_attempts")
        conn.commit()
        before = schema._canonical_schema_sha256(conn)

        with pytest.raises(MigrationLedgerMismatchError):
            schema.apply_migrations(conn)

        assert schema.current_version(conn) == 66
        assert schema._canonical_schema_sha256(conn) == before
    finally:
        conn.close()


@pytest.mark.parametrize("target_version", (66, 67))
def test_attestation_rejects_tampered_row64_schema_hash(target_version: int) -> None:
    conn = sqlite3.connect(":memory:")
    try:
        schema.apply_migrations(conn, target_version=target_version)
        conn.execute("DROP TRIGGER schema_migrations_no_update")
        conn.execute("UPDATE schema_migrations SET schema_sha256=? WHERE version=64", ("0" * 64,))
        conn.commit()
        with pytest.raises(MigrationLedgerMismatchError):
            verify_migration_attestation(conn)
    finally:
        conn.close()


def test_migration_067_refuses_near_historical_tuple_without_mutation() -> None:
    conn = _historical_v63()
    try:
        schema.apply_migrations(conn, target_version=66)
        conn.execute("DROP TRIGGER schema_migrations_no_update")
        conn.execute("UPDATE schema_migrations SET schema_sha256=? WHERE version=63", ("0" * 64,))
        conn.commit()
        row63 = "SELECT script_sha256,schema_sha256,source FROM schema_migrations WHERE version=63"
        before = (
            schema.current_version(conn),
            schema._canonical_schema_sha256(conn),
            conn.execute(row63).fetchone(),
        )

        with pytest.raises(MigrationLedgerMismatchError):
            schema.apply_migrations(conn)

        assert (
            schema.current_version(conn),
            schema._canonical_schema_sha256(conn),
            conn.execute(row63).fetchone(),
        ) == before
    finally:
        conn.close()
