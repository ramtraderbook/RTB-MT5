from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

import rtb.storage.migration_cli as migration_cli
from rtb.storage.migration_cli import (
    MigrationSafetyError,
    migrate_database,
    restore_database,
    verify_database,
)
from rtb.storage.schema import apply_migrations, latest_version


def _schema_26(path: Path) -> bytes:
    conn = sqlite3.connect(path, isolation_level=None)
    apply_migrations(conn, target_version=26)
    conn.close()
    return path.read_bytes()


def test_migrate_26_to_latest_and_restore_exact_bytes(tmp_path: Path) -> None:
    database = tmp_path / "research.db"
    original = _schema_26(database)

    backup, report = migrate_database(database)

    assert report == {
        "version": latest_version(),
        "integrity": "ok",
        "attestation": "verified",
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
