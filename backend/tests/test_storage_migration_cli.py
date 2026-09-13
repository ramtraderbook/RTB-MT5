from __future__ import annotations

import hashlib
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

import rtb.storage.migration_cli as migration_cli
from rtb.storage.errors import MigrationLedgerMismatchError
from rtb.storage.migration_cli import (
    MigrationSafetyError,
    migrate_database,
    restore_database,
    verify_database,
)
from rtb.storage.schema import apply_migrations, latest_version, register_sqlite_functions


def _schema_26(path: Path) -> bytes:
    conn = sqlite3.connect(path, isolation_level=None)
    apply_migrations(conn, target_version=26)
    conn.close()
    return path.read_bytes()


def _latest_database_requiring_rtb_sha256(path: Path) -> None:
    conn = sqlite3.connect(path, isolation_level=None)
    try:
        apply_migrations(conn)
        conn.execute(
            "INSERT INTO operator_jobs "
            "(id,kind,state,candidate_public_id,arguments_json,created_at_utc,deadline_at_utc) "
            "VALUES ('job-1','drive','succeeded','candidate-1','{}','2026-01-01T00:00:00Z',"
            "'2026-01-02T00:00:00Z')"
        )
        proof_json = '{"tree":"ended"}'
        conn.execute(
            "INSERT INTO operator_job_tree_end_authorities "
            "(authority_id,operator_job_id,owner_name,proof_kind,source,proof_json,"
            "proof_sha256,observed_at_utc) VALUES (?,?,?,?,?,?,?,?)",
            (
                "a" * 64,
                "job-1",
                "owner-1",
                "windows_job_owner_absent_kill_on_close",
                "reconcile",
                proof_json,
                hashlib.sha256(proof_json.encode()).hexdigest(),
                "2026-01-01T00:00:00Z",
            ),
        )
    finally:
        conn.close()


def test_shared_registrar_prepares_raw_stdlib_backup_connections_for_schema_function_use(
    tmp_path: Path,
) -> None:
    database = tmp_path / "backup-source.db"
    _latest_database_requiring_rtb_sha256(database)
    source = sqlite3.connect(database)
    destination = sqlite3.connect(":memory:")
    try:
        source.backup(destination)
        for conn in (source, destination):
            with pytest.raises(sqlite3.OperationalError, match="no such function: rtb_sha256"):
                conn.execute("SELECT rtb_sha256('verified')")
        for conn in (source, destination):
            register_sqlite_functions(conn)
            assert conn.execute("SELECT rtb_sha256('verified')").fetchone() == (
                hashlib.sha256(b"verified").hexdigest(),
            )
    finally:
        destination.close()
        source.close()


def test_verify_refuses_unattested_schema_inconsistency_via_attestation(
    tmp_path: Path,
) -> None:
    database = tmp_path / "unattested-schema.db"
    _latest_database_requiring_rtb_sha256(database)
    conn = sqlite3.connect(database, isolation_level=None)
    try:
        conn.execute("CREATE TABLE untracked_integrity_probe (id INTEGER PRIMARY KEY)")
    finally:
        conn.close()

    with pytest.raises(MigrationLedgerMismatchError, match="live schema canonical hash"):
        verify_database(database)


def test_verify_latest_hash_bound_database_registers_functions_and_preserves_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "latest.db"
    _latest_database_requiring_rtb_sha256(database)
    before = sqlite3.connect(database)
    try:
        expected_row = before.execute(
            "SELECT authority_id,proof_sha256 FROM operator_job_tree_end_authorities"
        ).fetchone()
        expected_version = before.execute("PRAGMA user_version").fetchone()[0]
    finally:
        before.close()

    registered: list[str] = []
    real_register = migration_cli.register_sqlite_functions

    def register_then_prove_available(conn: sqlite3.Connection) -> None:
        real_register(conn)
        registered.append(conn.execute("SELECT rtb_sha256('verified')").fetchone()[0])

    monkeypatch.setattr(migration_cli, "register_sqlite_functions", register_then_prove_available)

    assert verify_database(database) == {
        "version": latest_version(),
        "integrity": "ok",
        "attestation": "verified",
        "migration_063_provenance": "canonical",
        "rowids": "clean",
    }
    assert registered == [hashlib.sha256(b"verified").hexdigest()]

    after = sqlite3.connect(database)
    try:
        assert after.execute(
            "SELECT authority_id,proof_sha256 FROM operator_job_tree_end_authorities"
        ).fetchone() == expected_row
        assert after.execute("PRAGMA user_version").fetchone()[0] == expected_version
    finally:
        after.close()


def test_migrate_26_to_latest_and_restore_exact_bytes(tmp_path: Path) -> None:
    database = tmp_path / "research.db"
    original = _schema_26(database)

    backup, report = migrate_database(database)

    assert report == {
        "version": latest_version(),
        "integrity": "ok",
        "attestation": "verified",
        "migration_063_provenance": "canonical",
        "rowids": "clean",
    }
    assert verify_database(database)["version"] == latest_version()
    restore_database(database, backup)
    assert database.read_bytes() == original


def test_refuses_wal_or_shm_sidecar(tmp_path: Path) -> None:
    database = tmp_path / "busy.db"
    _schema_26(database)
    Path(f"{database}-wal").write_bytes(b"busy")
    with pytest.raises(MigrationSafetyError, match="not offline"):
        migrate_database(database)


def test_refuses_symlink(tmp_path: Path) -> None:
    target = tmp_path / "real.db"
    _schema_26(target)
    link = tmp_path / "link.db"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("symlinks are unavailable on this host")
    with pytest.raises(MigrationSafetyError, match="non-symlink"):
        migrate_database(link)


def test_restore_refuses_live_destination_sidecar(tmp_path: Path) -> None:
    database = tmp_path / "research.db"
    _schema_26(database)
    backup, _ = migrate_database(database)
    Path(f"{database}-wal").write_bytes(b"live")

    with pytest.raises(MigrationSafetyError, match="not offline"):
        restore_database(database, backup)


def test_restore_refuses_symlink_destination(tmp_path: Path) -> None:
    real = tmp_path / "real.db"
    _schema_26(real)
    backup, _ = migrate_database(real)
    link = tmp_path / "link.db"
    try:
        link.symlink_to(real)
    except OSError:
        pytest.skip("symlinks are unavailable on this host")

    with pytest.raises(MigrationSafetyError, match="non-symlink"):
        restore_database(link, backup)


def test_injected_verification_failure_keeps_original_and_failed_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "failure.db"
    original = _schema_26(database)

    def fail(_path: str | Path):
        raise MigrationSafetyError("injected verification failure")

    monkeypatch.setattr(migration_cli, "verify_database", fail)
    with pytest.raises(MigrationSafetyError, match="injected"):
        migrate_database(database)

    assert database.read_bytes() == original
    assert len(list(tmp_path.glob("failure.db.failed-*"))) == 1


def test_post_swap_verification_failure_restores_original_and_retains_migrated_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "post-swap.db"
    original = _schema_26(database)
    real_verify = migration_cli.verify_database
    calls = 0

    def fail_second(path: str | Path):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise MigrationSafetyError("injected post-swap verification failure")
        return real_verify(path)

    monkeypatch.setattr(migration_cli, "verify_database", fail_second)
    with pytest.raises(MigrationSafetyError, match="post-swap"):
        migrate_database(database)

    assert database.read_bytes() == original
    failed = list(tmp_path.glob("post-swap.db.failed-*"))
    assert len(failed) == 1
    conn = sqlite3.connect(failed[0])
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == latest_version()
    finally:
        conn.close()


def test_same_second_repeated_failures_never_overwrite_backup_or_failed_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "repeated.db"
    original = _schema_26(database)
    fixed = datetime(2026, 8, 11, 12, 0, tzinfo=UTC)
    real_verify = migration_cli.verify_database
    calls = 0

    class FixedDatetime:
        @staticmethod
        def now(_timezone):
            return fixed

    def fail_each_post_swap(path: str | Path):
        nonlocal calls
        calls += 1
        if calls % 2 == 0:
            raise MigrationSafetyError("injected repeated post-swap failure")
        return real_verify(path)

    monkeypatch.setattr(migration_cli, "datetime", FixedDatetime)
    monkeypatch.setattr(migration_cli, "verify_database", fail_each_post_swap)

    for _ in range(2):
        with pytest.raises(MigrationSafetyError, match="repeated post-swap"):
            migrate_database(database)
        assert database.read_bytes() == original

    backups = sorted(tmp_path.glob("repeated.db.backup-*"))
    backups = [path for path in backups if not path.name.endswith(".sha256")]
    failed = sorted(tmp_path.glob("repeated.db.failed-*"))
    assert len(backups) == 2
    assert len(failed) == 2
    assert all(path.read_bytes() == original for path in backups)
    for artifact in failed:
        conn = sqlite3.connect(artifact)
        try:
            assert conn.execute("PRAGMA user_version").fetchone()[0] == latest_version()
        finally:
            conn.close()


def test_post_swap_keyboard_interrupt_restores_original_retains_failed_and_reraises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "interrupted.db"
    original = _schema_26(database)
    real_verify = migration_cli.verify_database
    calls = 0

    def interrupt_second(path: str | Path):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise KeyboardInterrupt
        return real_verify(path)

    monkeypatch.setattr(migration_cli, "verify_database", interrupt_second)
    with pytest.raises(KeyboardInterrupt):
        migrate_database(database)

    assert database.read_bytes() == original
    failed = list(tmp_path.glob("interrupted.db.failed-*"))
    assert len(failed) == 1
    conn = sqlite3.connect(failed[0])
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == latest_version()
    finally:
        conn.close()


def test_checkpoint_keyboard_interrupt_closes_open_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "checkpoint-interrupted.db"
    original = _schema_26(database)
    real_connect = migration_cli.db.connect
    closed = False

    class InterruptingConnection:
        def __init__(self, connection: sqlite3.Connection) -> None:
            self.connection = connection

        def execute(self, _sql: str):
            raise KeyboardInterrupt

        def close(self) -> None:
            nonlocal closed
            self.connection.close()
            closed = True

    def connect(path: str | Path):
        return InterruptingConnection(real_connect(path))

    monkeypatch.setattr(migration_cli.db, "connect", connect)
    with pytest.raises(KeyboardInterrupt):
        migrate_database(database)

    assert closed is True
    assert database.read_bytes() == original
