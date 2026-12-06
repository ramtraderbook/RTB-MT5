"""Operator-safe offline SQLite migration, verification, and restore."""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

from rtb.storage import db
from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.rowid_audit import audit_non_positive_rowids
from rtb.storage.schema import latest_version, register_sqlite_functions


class MigrationSafetyError(RuntimeError):
    pass


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _require_offline_regular(path: Path) -> Path:
    absolute = path.absolute()
    if path.is_symlink() or not absolute.is_file():
        raise MigrationSafetyError(f"database must be a regular non-symlink file: {absolute}")
    sidecars = [Path(f"{absolute}{suffix}") for suffix in ("-wal", "-shm", "-journal")]
    present = [str(sidecar) for sidecar in sidecars if sidecar.exists()]
    if present:
        raise MigrationSafetyError(f"database is not offline; sidecars exist: {present}")
    return absolute


def _require_restore_destination(path: Path, *, allow_missing: bool) -> Path:
    absolute = path.absolute()
    if path.is_symlink():
        raise MigrationSafetyError(f"database must be a regular non-symlink file: {absolute}")
    sidecars = [Path(f"{absolute}{suffix}") for suffix in ("-wal", "-shm", "-journal")]
    present = [str(sidecar) for sidecar in sidecars if sidecar.exists()]
    if present:
        raise MigrationSafetyError(f"database is not offline; sidecars exist: {present}")
    if absolute.exists():
        if not absolute.is_file():
            raise MigrationSafetyError(
                f"database must be a regular non-symlink file: {absolute}"
            )
    elif not allow_missing:
        raise MigrationSafetyError(f"database must be a regular non-symlink file: {absolute}")
    return absolute


def _reserve_artifact(database: Path, role: str, stamp: str) -> Path:
    """Reserve a unique sibling without ever overwriting an old artifact."""
    base = database.with_name(f"{database.name}.{role}-{stamp}")
    for counter in range(10_000):
        candidate = base if counter == 0 else base.with_name(f"{base.name}-{counter}")
        try:
            descriptor = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            continue
        os.close(descriptor)
        return candidate
    raise MigrationSafetyError(f"could not reserve unique {role} artifact for {database}")


def verify_database(path: str | Path) -> dict[str, object]:
    database = _require_offline_regular(Path(path))
    conn = sqlite3.connect(f"file:{database.as_posix()}?mode=ro&immutable=1", uri=True)
    try:
        register_sqlite_functions(conn)
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if version != latest_version():
            raise MigrationSafetyError(
                f"schema version {version} is not latest {latest_version()}"
            )
        integrity = str(conn.execute("PRAGMA integrity_check").fetchone()[0])
        if integrity != "ok":
            raise MigrationSafetyError(f"integrity_check failed: {integrity}")
        attestation = verify_migration_attestation(conn)
        rowids = audit_non_positive_rowids(conn)
        if rowids.verdict != "clean":
            raise MigrationSafetyError(f"rowid audit is {rowids.verdict}")
        return {
            "version": version,
            "integrity": integrity,
            "attestation": attestation.verdict,
            "migration_063_provenance": attestation.migration_063_provenance,
            "rowids": rowids.verdict,
        }
    finally:
        conn.close()


def _copy_verified(source: Path, destination: Path) -> str:
    shutil.copy2(source, destination)
    source_hash = _sha256(source)
    if _sha256(destination) != source_hash:
        destination.unlink(missing_ok=True)
        raise MigrationSafetyError("byte copy failed SHA-256 verification")
    return source_hash


def migrate_database(path: str | Path) -> tuple[Path, dict[str, object]]:
    database = _require_offline_regular(Path(path))
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    backup = _reserve_artifact(database, "backup", stamp)
    working = _reserve_artifact(database, "migrating", stamp)
    original_hash = _copy_verified(database, backup)
    backup.with_name(f"{backup.name}.sha256").write_text(original_hash + "\n", encoding="ascii")
    _copy_verified(backup, working)
    try:
        conn: sqlite3.Connection | None = None
        try:
            conn = db.connect(working)
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            if conn is not None:
                conn.close()
        # The working copy is exclusively owned and fully closed. SQLite may
        # leave empty WAL/SHM files behind after a successful checkpoint;
        # remove only these known siblings before the offline verifier runs.
        Path(f"{working}-wal").unlink(missing_ok=True)
        Path(f"{working}-shm").unlink(missing_ok=True)
        result = verify_database(working)
        os.replace(working, database)
        try:
            result = verify_database(database)
        except BaseException:
            failed = _reserve_artifact(database, "failed", stamp)
            os.replace(database, failed)
            _restore_verified_backup(database, backup, allow_missing_destination=True)
            raise
    except BaseException:
        if working.exists():
            failed = _reserve_artifact(database, "failed", stamp)
            os.replace(working, failed)
        if not database.exists() or _sha256(database) != original_hash:
            _restore_verified_backup(database, backup, allow_missing_destination=True)
        raise
    return backup, result


def restore_database(path: str | Path, backup_path: str | Path) -> str:
    return _restore_verified_backup(
        Path(path), Path(backup_path), allow_missing_destination=False
    )


def _restore_verified_backup(
    path: str | Path, backup_path: str | Path, *, allow_missing_destination: bool
) -> str:
    database = _require_restore_destination(
        Path(path), allow_missing=allow_missing_destination
    )
    backup = _require_offline_regular(Path(backup_path))
    digest_path = backup.with_name(f"{backup.name}.sha256")
    if not digest_path.is_file():
        raise MigrationSafetyError(f"backup digest is missing: {digest_path}")
    expected = digest_path.read_text(encoding="ascii").strip()
    if _sha256(backup) != expected:
        raise MigrationSafetyError("backup SHA-256 does not match its digest")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    temp = _reserve_artifact(database, "restore-tmp", stamp)
    try:
        _copy_verified(backup, temp)
        os.replace(temp, database)
    finally:
        temp.unlink(missing_ok=True)
    if _sha256(database) != expected:
        raise MigrationSafetyError("restored database bytes do not match backup")
    return expected


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m rtb.storage.migration_cli")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("migrate", "verify"):
        command = sub.add_parser(name)
        command.add_argument("--db", required=True)
    restore = sub.add_parser("restore")
    restore.add_argument("--db", required=True)
    restore.add_argument("--backup", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "migrate":
            backup, report = migrate_database(args.db)
            print(f"migrated: {report}; backup={backup}")
        elif args.command == "verify":
            print(f"verified: {verify_database(args.db)}")
        else:
            print(f"restored sha256={restore_database(args.db, args.backup)}")
    except (MigrationSafetyError, sqlite3.Error, OSError) as exc:
        print(f"migration refused: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
