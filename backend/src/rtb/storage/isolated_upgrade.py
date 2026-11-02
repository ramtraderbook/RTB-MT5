"""Upgrade isolated mission/pilot databases to the latest schema, safely.

The final-results page reads a source only when its ``user_version`` equals
``latest_version()``, so every migration used to hide every older isolated
database until someone migrated it by hand. This module is that hand step,
made explicit and repeatable: ``python -m rtb.api --upgrade-isolated-databases``
runs it, and ``scripts/dev.py`` runs that command before (re)starting the API.

It enumerates EXACTLY the sources the page reads (the caller passes
``load_final_results_sources()``), never the operational database, and for each
database below the latest schema it:

1. refuses to touch anything that is missing, not SQLite, not an RTB database,
   newer than this build, or carrying an active (``queued``/``running``)
   operator job;
2. writes a backup through the SQLite backup API and checks its integrity;
3. migrates through the sanctioned ``rtb.storage.db.connect()`` path;
4. verifies integrity, migration attestation and that every pre-existing table
   still holds the same rows over its pre-existing columns;
5. restores the backup on any failure.

A database already at the latest schema is not opened for writing and gets no
backup. Stored results are never edited: a migration that changed existing rows
is treated as a failure and rolled back.
"""

from __future__ import annotations

import shutil
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.db import connect as db_connect
from rtb.storage.schema import latest_version, register_sqlite_functions

_SQLITE_HEADER = b"SQLite format 3\x00"
_ACTIVE_JOB_STATES = ("queued", "running")
_LEDGER_TABLES = frozenset({"schema_migrations", "sqlite_sequence"})


@dataclass(frozen=True, slots=True)
class IsolatedUpgradeEntry:
    """What happened to one isolated database."""

    label: str
    path: str
    outcome: str
    """``upgraded``, ``current``, ``in_use``, ``newer``, ``unavailable`` or ``restored``."""
    from_version: int | None = None
    to_version: int | None = None
    backup: str | None = None
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class IsolatedUpgradeReport:
    entries: tuple[IsolatedUpgradeEntry, ...]

    def count(self, outcome: str) -> int:
        return sum(entry.outcome == outcome for entry in self.entries)

    @property
    def ok(self) -> bool:
        return self.count("restored") == 0

    @property
    def exit_code(self) -> int:
        return 0 if self.ok else 1

    def summary_lines(self) -> list[str]:
        lines = [
            f"isolated databases: {len(self.entries)} checked, {self.count('upgraded')} upgraded, "
            f"{self.count('current')} current, {self.count('in_use')} in use, "
            f"{self.count('newer')} newer, {self.count('unavailable')} unavailable, "
            f"{self.count('restored')} failed and restored"
        ]
        for entry in self.entries:
            if entry.outcome == "current":
                continue
            line = f"  {entry.outcome}: {entry.label} ({entry.path})"
            if entry.from_version is not None and entry.to_version is not None:
                line += f" schema {entry.from_version} -> {entry.to_version}"
            if entry.backup:
                line += f"; backup {entry.backup}"
            if entry.detail:
                line += f"; {entry.detail}"
            lines.append(line)
        return lines


class _Refused(Exception):
    def __init__(self, outcome: str, detail: str, version: int | None = None) -> None:
        super().__init__(detail)
        self.outcome = outcome
        self.detail = detail
        self.version = version


def upgrade_isolated_databases(
    sources: Iterable[object],
    *,
    repo_root: Path,
    api_db_path: str | Path,
    now_utc: str,
) -> IsolatedUpgradeReport:
    """Upgrade every isolated source database below the latest schema."""
    root = Path(repo_root).resolve()
    operational = Path(api_db_path).resolve()
    stamp = now_utc.replace("-", "").replace(":", "").replace(".", "")
    backup_root = root / "backend" / "var" / "db-backups" / f"isolated-upgrade-{stamp}"
    seen: set[Path] = set()
    entries: list[IsolatedUpgradeEntry] = []
    for source in sources:
        path = Path(source.path).resolve()
        if path == operational or path in seen:
            continue
        seen.add(path)
        entries.append(_upgrade_one(source.label, path, root=root, backup_root=backup_root))
    return IsolatedUpgradeReport(tuple(entries))


def _upgrade_one(
    label: str, path: Path, *, root: Path, backup_root: Path
) -> IsolatedUpgradeEntry:
    shown = _display(path, root)
    try:
        version = _inspect(path)
    except _Refused as refused:
        return IsolatedUpgradeEntry(
            label, shown, refused.outcome, refused.version, None, None, refused.detail
        )
    target = latest_version()
    if version == target:
        return IsolatedUpgradeEntry(label, shown, "current", version, version)
    if version > target:
        return IsolatedUpgradeEntry(
            label, shown, "newer", version, None, None,
            f"schema newer than this build ({target}); not changed",
        )
    backup = backup_root / path.relative_to(root)
    try:
        _backup(path, backup)
    except (OSError, sqlite3.Error, _Refused) as exc:
        return IsolatedUpgradeEntry(
            label, shown, "unavailable", version, None, None, f"backup failed: {exc}"
        )
    backup_shown = _display(backup, root)
    try:
        conn = db_connect(path)
        try:
            _verify(conn, backup)
            reached = int(conn.execute("PRAGMA user_version").fetchone()[0])
        finally:
            conn.close()
    except Exception as exc:  # restore on ANY failure, then report it
        detail = f"{type(exc).__name__}: {exc}"
        try:
            _restore(backup, path)
        except OSError as restore_exc:
            detail += f"; RESTORE FAILED ({restore_exc}); recover from the backup by hand"
        return IsolatedUpgradeEntry(
            label, shown, "restored", version, None, backup_shown,
            f"upgrade failed and the backup was restored: {detail}",
        )
    return IsolatedUpgradeEntry(label, shown, "upgraded", version, reached, backup_shown)


def _open(path: Path, *, readonly: bool) -> sqlite3.Connection:
    """A plain connection with RTB's SQL functions, which its schema references."""
    conn = (
        sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True) if readonly else sqlite3.connect(path)
    )
    register_sqlite_functions(conn)
    return conn


def _inspect(path: Path) -> int:
    if not path.is_file():
        raise _Refused("unavailable", "database file is missing")
    with path.open("rb") as handle:
        if handle.read(16) != _SQLITE_HEADER:
            raise _Refused("unavailable", "not a SQLite database; not changed")
    conn = _open(path, readonly=True)
    try:
        conn.execute("PRAGMA query_only=ON")
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if "campaigns" not in tables or "schema_migrations" not in tables:
            raise _Refused("unavailable", "not an RTB research database; not changed", version)
        if "operator_jobs" in tables:
            active = conn.execute(
                "SELECT COUNT(*) FROM operator_jobs WHERE state IN (?,?)", _ACTIVE_JOB_STATES
            ).fetchone()[0]
            if active:
                raise _Refused(
                    "in_use",
                    f"{active} active operator job(s); upgraded on a later restart",
                    version,
                )
        return version
    finally:
        conn.close()


def _backup(path: Path, backup: Path) -> None:
    if backup.exists():
        raise _Refused("unavailable", f"backup already exists at {backup}")
    backup.parent.mkdir(parents=True, exist_ok=True)
    source = _open(path, readonly=True)
    try:
        target = _open(backup, readonly=False)
        try:
            source.backup(target)
            target.execute("PRAGMA journal_mode=DELETE")
            if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise _Refused("unavailable", "backup failed its integrity check")
        finally:
            target.close()
    finally:
        source.close()


def _verify(conn: sqlite3.Connection, backup: Path) -> None:
    if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise RuntimeError("integrity check failed after migration")
    report = verify_migration_attestation(conn)
    if getattr(report, "verdict", None) != "verified":
        raise RuntimeError(f"migration attestation is {getattr(report, 'verdict', None)!r}")
    reference = _open(backup, readonly=True)
    try:
        for table in _tables(reference):
            if table in _LEDGER_TABLES:
                continue
            columns = [row[1] for row in reference.execute(f'PRAGMA table_info("{table}")')]
            selected = ",".join(f'"{name}"' for name in columns)
            order = ",".join(str(index + 1) for index in range(len(columns)))
            before = reference.execute(
                f'SELECT {selected} FROM "{table}" ORDER BY {order}'
            ).fetchall()
            try:
                after = conn.execute(
                    f'SELECT {selected} FROM "{table}" ORDER BY {order}'
                ).fetchall()
            except sqlite3.Error as exc:
                raise RuntimeError(f"table {table} is no longer readable: {exc}") from exc
            if before != after:
                raise RuntimeError(f"stored rows in table {table} changed during migration")
    finally:
        reference.close()


def _tables(conn: sqlite3.Connection) -> list[str]:
    return [
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
            "ORDER BY name"
        )
    ]


def _restore(backup: Path, path: Path) -> None:
    for suffix in ("-wal", "-shm"):
        sidecar = path.with_name(path.name + suffix)
        if sidecar.exists():
            sidecar.unlink()
    shutil.copyfile(backup, path)


def _display(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)
