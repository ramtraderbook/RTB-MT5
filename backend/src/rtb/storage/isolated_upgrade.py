"""Upgrade isolated mission/pilot databases to the latest schema, safely.

The final-results page reads a source only when its ``user_version`` equals
``latest_version()``, so every migration used to hide every older isolated
database until someone migrated it by hand. This module is that hand step,
made explicit and repeatable: ``python -m rtb.api --upgrade-isolated-databases``
runs it, and ``scripts/dev.py`` runs that command before (re)starting the API.

It enumerates EXACTLY the sources the page reads (the caller passes
``load_final_results_sources()``), never the operational database (compared by
file identity, so a hard link cannot smuggle it in), and the ORIGINAL file is
never migrated in place:

1. inspect: refuse anything missing, damaged, not SQLite, not an RTB database,
   newer than this build, or carrying an active (``queued``/``running``)
   operator job; fingerprint the original bytes (main file and ``-wal``);
2. back up: a logical snapshot through the SQLite backup API, written with an
   exclusive create into a confined, non-aliased directory under
   ``backend/var/db-backups/isolated-upgrade-<UTC>/``;
3. migrate a separate WORK COPY of that snapshot through the sanctioned
   ``rtb.storage.db.connect()`` path, verify it, backfill trade metrics on the
   copy, and verify again, preserving every pre-existing row;
4. swap: re-check jobs, move the original aside into the backup directory
   (Windows refuses while any process holds it open), require that its bytes
   still equal the fingerprint, and only then move the verified work copy into
   place. Any change or open handle puts the original back untouched and
   reports ``in_use``; it is retried on a later restart.

A failure before the swap never changes the original. A current database gets
no backup if it has no missing trade metrics; otherwise it takes the same
backup, verification and swap path. Stored results are never edited.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import sqlite3
import stat
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.db import connect as db_connect
from rtb.storage.schema import latest_version, register_sqlite_functions
from rtb.storage.trade_metrics import backfill_trade_metrics

_SQLITE_HEADER = b"SQLite format 3\x00"
_ACTIVE_JOB_STATES = ("queued", "running")
_LEDGER_TABLES = frozenset({"schema_migrations", "sqlite_sequence"})
_SIDECARS = ("-wal", "-shm")

_SANCTIONED_REWRITES: tuple[tuple[str, str, int, str, str], ...] = (
    # Migration 068 rebuilt operator_job_watchdog_policies and relabelled every
    # legacy row's configuration source ('environment', the only value schema
    # 67 allowed) to 'legacy_environment'. Operational metadata, not a result.
    ("operator_job_watchdog_policies", "source", 68, "environment", "legacy_environment"),
)
"""(table, column, migration, prior value, new value): the ONLY row rewrites a
migration may make. Each applies only to a database that crosses that
migration, only to that exact prior value, and only to that column; every
other stored value must stay identical."""


@dataclass(frozen=True, slots=True)
class IsolatedUpgradeEntry:
    """What happened to one isolated database."""

    label: str
    path: str
    outcome: str
    """``upgraded``, ``current``, ``in_use``, ``newer``, ``unavailable``,
    ``failed`` (original unchanged) or ``attention`` (needs a person)."""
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
        return self.count("failed") == 0 and self.count("attention") == 0

    @property
    def exit_code(self) -> int:
        return 0 if self.ok else 1

    def summary_lines(self) -> list[str]:
        lines = [
            f"isolated databases: {len(self.entries)} checked, {self.count('upgraded')} upgraded, "
            f"{self.count('current')} current, {self.count('in_use')} in use, "
            f"{self.count('newer')} newer, {self.count('unavailable')} unavailable, "
            f"{self.count('failed')} failed (unchanged), {self.count('attention')} need attention"
        ]
        for entry in self.entries:
            if entry.outcome == "current" and not entry.detail:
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
    stamp = now_utc.replace("-", "").replace(":", "").replace(".", "")
    run = _BackupRun(root, f"isolated-upgrade-{stamp}")
    excluded = {_identity(Path(api_db_path))} - {None}
    excluded_paths = {Path(api_db_path).resolve()}
    entries: list[IsolatedUpgradeEntry] = []
    for source in sources:
        path = Path(source.path).resolve()
        identity = _identity(path)
        if path in excluded_paths or (identity is not None and identity in excluded):
            continue
        excluded_paths.add(path)
        if identity is not None:
            excluded.add(identity)
        try:
            entries.append(_upgrade_one(source.label, path, root=root, run=run))
        except Exception as exc:  # one bad source never aborts the batch
            entries.append(IsolatedUpgradeEntry(
                source.label, _display(path, root), "unavailable",
                detail=f"not changed: {type(exc).__name__}: {exc}",
            ))
    # An interrupted swap explains a missing database: it REPLACES a plain
    # "unavailable" line for the same path (a manually registered source keeps
    # being enumerated after its file disappears) and is added otherwise.
    for interrupted in _interrupted_swaps(root):
        same = [i for i, entry in enumerate(entries) if entry.path == interrupted.path]
        if not same:
            entries.append(interrupted)
        elif entries[same[0]].outcome == "unavailable":
            entries[same[0]] = interrupted
    return IsolatedUpgradeReport(tuple(entries))


def _interrupted_swaps(root: Path) -> list[IsolatedUpgradeEntry]:
    """Originals moved aside whose live database never came back.

    A crash, kill or power loss between moving the original aside and installing
    the upgrade leaves the live path missing; the source is then no longer
    discovered, so without this scan every later run would stay silent. Each
    case is reported as `attention` (exit 1) on every run until resolved; the
    original is never moved or deleted here.
    """
    base = root / "backend" / "var" / "db-backups"
    if not base.is_dir():
        return []
    try:
        _require_confined(base, root / "backend" / "var", root)
    except _Refused:
        return []
    found: list[IsolatedUpgradeEntry] = []
    for entry in sorted(base.iterdir(), key=lambda item: item.name):
        if (
            _RUN_NAME.fullmatch(entry.name) is None
            or entry.is_symlink() or _is_junction(entry) or not entry.is_dir()
        ):
            continue
        try:
            files = list(_own_files(entry))
        except OSError:
            continue
        for aside, _size in files:
            if not aside.name.endswith(".original"):
                continue
            live = root / aside.relative_to(entry).with_name(
                aside.name.removesuffix(".original")
            )
            if os.path.lexists(live):
                continue
            found.append(IsolatedUpgradeEntry(
                "Interrupted upgrade", _display(live, root), "attention",
                backup=_display(aside, root),
                detail=(
                    "an earlier upgrade was interrupted after moving the original aside; "
                    f"the database is missing and its intact original is at "
                    f"{_display(aside, root)} (move it back to restore it)"
                ),
            ))
    return found


def _upgrade_one(label: str, path: Path, *, root: Path, run: _BackupRun) -> IsolatedUpgradeEntry:
    shown = _display(path, root)
    try:
        version = _inspect(path)
    except _Refused as refused:
        return IsolatedUpgradeEntry(
            label, shown, refused.outcome, refused.version, None, None, refused.detail
        )
    target = latest_version()
    if version > target:
        return IsolatedUpgradeEntry(
            label, shown, "newer", version, None, None,
            f"schema newer than this build ({target}); update the program; not changed",
        )
    inspection_detail = ''
    if version == target:
        try:
            missing, failures = _inspect_trade_metrics(path)
            inspection_detail = '; '.join(failures)
            if not missing:
                return IsolatedUpgradeEntry(label, shown, "current", version, version,
                                            detail=inspection_detail or None)
        except sqlite3.Error as exc:
            return IsolatedUpgradeEntry(
                label, shown, "unavailable", version, None, None,
                f"cannot inspect trade metrics; not changed: {exc}",
            )
    fingerprint = _fingerprint(path)
    try:
        directory = run.directory_for(path)
    except _Refused as refused:
        return IsolatedUpgradeEntry(label, shown, "unavailable", version, None, None,
                                    refused.detail)
    backup = directory / path.name
    try:
        _backup(path, backup)
    except (OSError, sqlite3.Error, _Refused) as exc:
        return IsolatedUpgradeEntry(
            label, shown, "unavailable", version, None, None,
            f"backup failed, not changed: {exc}",
        )
    backup_shown = _display(backup, root)
    work = directory / f"{path.name}.upgraded"
    try:
        reached, metrics_detail, inserted = _migrate_work_copy(backup, work, version)
    except Exception as exc:
        _discard(work)
        return IsolatedUpgradeEntry(
            label, shown, "failed", version, None, backup_shown,
            f"upgrade failed; the original is unchanged: {type(exc).__name__}: {exc}",
        )
    if version == target and 'failed=' in metrics_detail:
        inspection_detail = '; '.join(filter(None, (
            inspection_detail, f'backtests needing metrics: {missing}',
        )))
    if version == target and inserted == 0:
        _discard(work)
        _discard(backup)
        detail = '; '.join(filter(None, (inspection_detail, metrics_detail)))
        if work.exists() or backup.exists():
            return IsolatedUpgradeEntry(
                label, shown, 'failed', version, version,
                backup_shown if backup.exists() else None,
                f'could not discard unused work copy or backup; original unchanged; {detail}',
            )
        return IsolatedUpgradeEntry(label, shown, 'current', version, version, detail=detail)
    entry = _swap(label, shown, path, work, directory, fingerprint, version, reached, backup_shown)
    return replace(entry, detail='; '.join(filter(None, (entry.detail, inspection_detail,
                                                        metrics_detail))))


def _has_missing_trade_metrics(path: Path) -> bool:
    missing, failures = _inspect_trade_metrics(path)
    return bool(missing or failures)


def _inspect_trade_metrics(path: Path) -> tuple[list[int], list[str]]:
    from rtb.storage.trade_metrics import _matching_row, trade_metric_fingerprint

    conn = _open(path, readonly=True)
    try:
        rows = conn.execute(
            "SELECT b.id FROM backtests b WHERE b.total_trades != 0 "
            "OR EXISTS(SELECT 1 FROM deals d WHERE d.backtest_id=b.id)"
        )
        missing = []
        failures = []
        for (backtest_id,) in rows:
            try:
                fingerprint = trade_metric_fingerprint(conn, backtest_id)
                if _matching_row(conn, backtest_id, fingerprint) is None:
                    missing.append(backtest_id)
            except Exception as exc:
                failures.append(f'backtest {backtest_id}: {type(exc).__name__}: {exc}')
        return missing, failures
    finally:
        conn.close()


def _open(path: Path, *, readonly: bool, immutable: bool = False) -> sqlite3.Connection:
    """A plain connection with RTB's SQL functions, which its schema references."""
    conn = (
        sqlite3.connect(f"{path.as_uri()}?mode=ro{'&immutable=1' if immutable else ''}", uri=True)
        if readonly else sqlite3.connect(path)
    )
    register_sqlite_functions(conn)
    return conn


def _inspect(path: Path, *, immutable: bool = False) -> int:
    if not path.is_file():
        raise _Refused("unavailable", "database file is missing")
    with path.open("rb") as handle:
        if handle.read(16) != _SQLITE_HEADER:
            raise _Refused("unavailable", "not a SQLite database; not changed")
    try:
        conn = _open(path, readonly=True, immutable=immutable)
        try:
            conn.execute("PRAGMA query_only=ON")
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            tables = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if "campaigns" not in tables or "schema_migrations" not in tables:
                raise _Refused("unavailable", "not an RTB research database; not changed",
                               version)
            _refuse_active_jobs(conn, tables, version)
            return version
        finally:
            conn.close()
    except sqlite3.DatabaseError as exc:
        raise _Refused("unavailable", f"damaged or unreadable database; not changed: {exc}") \
            from exc


def _refuse_active_jobs(conn: sqlite3.Connection, tables: set[str], version: int) -> None:
    if "operator_jobs" not in tables:
        return
    active = conn.execute(
        "SELECT COUNT(*) FROM operator_jobs WHERE state IN (?,?)", _ACTIVE_JOB_STATES
    ).fetchone()[0]
    if active:
        raise _Refused(
            "in_use", f"{active} active operator job(s); upgraded on a later restart", version
        )


def _fingerprint(path: Path) -> tuple[tuple[str, int, str] | None, ...]:
    """The exact bytes of the main file and its sidecars, to detect any change."""
    result = []
    for candidate in (path, *(_sidecar(path, suffix) for suffix in _SIDECARS[:1])):
        if candidate.exists():
            data = candidate.read_bytes()
            result.append((candidate.name, len(data), hashlib.sha256(data).hexdigest()))
        else:
            result.append(None)
    return tuple(result)


class _BackupRun:
    """One confined, non-aliased backup directory per upgrade run."""

    def __init__(self, root: Path, name: str) -> None:
        self._root = root
        self._name = name
        self._directory: Path | None = None

    def directory_for(self, path: Path) -> Path:
        base = self._root / "backend" / "var" / "db-backups"
        if self._directory is None:
            self._directory = self._create_run_directory(base)
        relative = path.relative_to(self._root)
        directory = self._directory / relative.parent
        directory.mkdir(parents=True, exist_ok=True)
        _require_confined(directory, self._root / "backend" / "var", self._root)
        return directory

    def _create_run_directory(self, base: Path) -> Path:
        base.mkdir(parents=True, exist_ok=True)
        _require_confined(base, self._root / "backend" / "var", self._root)
        for index in range(1000):
            candidate = base / (self._name if index == 0 else f"{self._name}-{index}")
            try:
                candidate.mkdir()
            except FileExistsError:
                continue
            _require_confined(candidate, self._root / "backend" / "var", self._root)
            return candidate
        raise _Refused("unavailable", "no free backup directory name")


def _require_confined(directory: Path, var_root: Path, root: Path) -> None:
    """Every component from the repository down must be a real directory."""
    current = root
    for part in directory.relative_to(root).parts:
        current = current / part
        if current.is_symlink() or _is_junction(current):
            raise _Refused("unavailable", f"backup directory {current} is an alias; not changed")
    try:
        directory.resolve(strict=True).relative_to(var_root.resolve(strict=True))
    except (OSError, ValueError) as exc:
        raise _Refused("unavailable", "backup directory escapes backend/var; not changed") \
            from exc


def _is_junction(path: Path) -> bool:
    is_junction = getattr(path, "is_junction", None)
    return bool(is_junction()) if callable(is_junction) else False


def _backup(path: Path, backup: Path, *, immutable: bool = False) -> None:
    """Write a logical snapshot to `backup` with an exclusive create.

    The snapshot is built in memory and written through one exclusively
    created handle, so a file that appears at `backup` is never overwritten and
    the backup is never reopened for writing.
    """
    source = _open(path, readonly=True, immutable=immutable)
    try:
        memory = sqlite3.connect(":memory:")
        try:
            source.backup(memory)
            data = bytearray(memory.serialize())
        finally:
            memory.close()
    finally:
        source.close()
    if len(data) >= 20 and data[18:20] == b"\x02\x02":
        data[18:20] = b"\x01\x01"  # rollback journal: the copy is one self-contained file
    with backup.open("xb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    check = _open(backup, readonly=True)
    try:
        if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise _Refused("unavailable", "backup failed its integrity check")
    finally:
        check.close()


def _migrate_work_copy(backup: Path, work: Path, from_version: int) -> tuple[int, str, int]:
    with backup.open("rb") as source, work.open("xb") as target:
        shutil.copyfileobj(source, target)
    conn = db_connect(work)
    try:
        _verify(conn, backup, from_version)
        inserted = 0
        try:
            summary = backfill_trade_metrics(conn)
            inserted = summary.get('inserted', 0)
            metrics_detail = 'trade metrics: ' + ', '.join(
                f'{name}={value}' for name, value in summary.items()
            )
            failures = getattr(summary, 'failures', ())
            if failures:
                metrics_detail += '; ' + '; '.join(failures)
        except Exception as exc:
            if conn.in_transaction:
                conn.rollback()
            metrics_detail = f'trade metrics backfill failed: {type(exc).__name__}: {exc}'
        _verify(conn, backup, from_version, allow_trade_metric_inserts=True)
        reached = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if reached != latest_version():
            raise RuntimeError(f"work copy reached schema {reached}, not {latest_version()}")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute("PRAGMA journal_mode=DELETE")
    finally:
        conn.close()
    for suffix in _SIDECARS:
        if _sidecar(work, suffix).exists():
            raise RuntimeError(f"work copy kept a {suffix} file after checkpoint")
    return reached, metrics_detail, inserted


def _swap(
    label: str, shown: str, path: Path, work: Path, directory: Path,
    fingerprint: tuple, version: int, reached: int, backup_shown: str,
) -> IsolatedUpgradeEntry:
    def entry(outcome: str, detail: str | None = None, to: int | None = None):
        return IsolatedUpgradeEntry(label, shown, outcome, version, to, backup_shown, detail)

    try:
        _inspect(path)
    except _Refused as refused:
        _discard(work)
        return entry("in_use" if refused.outcome == "in_use" else "unavailable", refused.detail)
    aside = directory / f"{path.name}.original"
    moved: list[tuple[Path, Path]] = []
    try:
        os.rename(path, aside)
        moved.append((aside, path))
        for suffix in _SIDECARS:
            sidecar = _sidecar(path, suffix)
            if sidecar.exists():
                os.rename(sidecar, _sidecar(aside, suffix))
                moved.append((_sidecar(aside, suffix), sidecar))
    except Exception as exc:
        problem = _put_back(moved)
        _discard(work)
        if problem:
            return entry("attention", f"could not move the original back ({problem}); "
                                      f"it is intact at {aside}")
        return entry("in_use", f"the database is open by another process; not changed ({exc})")
    # From here on the original is OFF its path: every exception must put it
    # back, or report exactly where it is. Nothing may escape to the caller's
    # generic "not changed" handler.
    try:
        unchanged = _fingerprint_of_aside(aside) == fingerprint
    except Exception as exc:
        problem = _put_back(moved)
        _discard(work)
        if problem:
            return entry("attention", f"could not verify or move back the original "
                                      f"({type(exc).__name__}: {exc}; {problem}); it is "
                                      f"intact at {aside}")
        return entry("failed", f"could not verify the original before installing "
                               f"({type(exc).__name__}: {exc}); the original is unchanged")
    if not unchanged:
        problem = _put_back(moved)
        _discard(work)
        if problem:
            return entry("attention", f"changed during the upgrade and could not be moved back "
                                      f"({problem}); it is intact at {aside}")
        return entry("in_use", "changed during the upgrade; not changed, retried later")
    try:
        os.rename(work, path)
    except Exception as exc:
        problem = _put_back(moved)
        _discard(work)
        if problem:
            return entry("attention", f"could not install the upgrade or move the original back "
                                      f"({exc}; {problem}); it is intact at {aside}")
        return entry("failed", f"could not install the upgrade; the original is unchanged ({exc})")
    return entry("upgraded", to=reached)


def _fingerprint_of_aside(aside: Path) -> tuple:
    original_name = aside.name.removesuffix(".original")
    result = []
    for candidate, name in ((aside, original_name), (_sidecar(aside, "-wal"),
                                                     original_name + "-wal")):
        if candidate.exists():
            data = candidate.read_bytes()
            result.append((name, len(data), hashlib.sha256(data).hexdigest()))
        else:
            result.append(None)
    return tuple(result)


def _put_back(moved: list[tuple[Path, Path]]) -> str | None:
    """Undo moves in reverse order; os.rename never overwrites on Windows."""
    for source, destination in reversed(moved):
        try:
            os.rename(source, destination)
        except OSError as exc:
            return f"{source} -> {destination}: {exc}"
    return None


def _verify(
    conn: sqlite3.Connection, backup: Path, from_version: int, *,
    allow_trade_metric_inserts: bool = False,
) -> None:
    if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise RuntimeError("integrity check failed after migration")
    report = verify_migration_attestation(conn)
    if getattr(report, "verdict", None) != "verified":
        raise RuntimeError(f"migration attestation is {getattr(report, 'verdict', None)!r}")
    reference = _open(backup, readonly=True)
    try:
        _compare_rows(reference, conn, from_version, subset=False,
                      allow_trade_metric_inserts=allow_trade_metric_inserts)
    finally:
        reference.close()


def _compare_rows(
    reference: sqlite3.Connection, conn: sqlite3.Connection, from_version: int, *, subset: bool,
    allow_trade_metric_inserts: bool = False,
) -> None:
    for table in _tables(reference):
        if not subset and table in _LEDGER_TABLES:
            continue
        columns = [row[1] for row in reference.execute(f'PRAGMA table_info("{table}")')]
        present = {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}
        missing = [name for name in columns if name not in present]
        if missing:
            raise RuntimeError(f"table {table} lost column(s) {missing} during migration")
        selected = ",".join(f'"{name}"' for name in columns)
        order = ",".join(str(index + 1) for index in range(len(columns)))
        before = reference.execute(
            f'SELECT {selected} FROM "{table}" ORDER BY {order}'
        ).fetchall()
        after = conn.execute(f'SELECT {selected} FROM "{table}" ORDER BY {order}').fetchall()
        expected = _sanctioned(table, columns, before, after, from_version)
        expected_counts = Counter(map(repr, expected))
        actual_counts = Counter(map(repr, after))
        allow_subset = subset or (allow_trade_metric_inserts and table == 'backtest_trade_metrics')
        rows_changed = (expected_counts - actual_counts) if allow_subset else (
            expected_counts != actual_counts
        )
        if rows_changed:
            raise RuntimeError(f"stored rows in table {table} changed during migration")


def _sanctioned(
    table: str, columns: list[str], before: list[tuple], after: list[tuple], from_version: int
) -> list[tuple]:
    """`before` with only the declared migration rewrites applied.

    The result is what the migrated table MUST hold; `after` is accepted only
    if it equals it, so a sanctioned relabel can never hide any other change.
    """
    del after  # the caller compares; this only states the expectation
    rules = [
        (columns.index(column), prior, new)
        for rule_table, column, migration, prior, new in _SANCTIONED_REWRITES
        if rule_table == table and column in columns and from_version < migration
    ]
    if not rules:
        return before
    expected = []
    for row in before:
        values = list(row)
        for index, prior, new in rules:
            if values[index] == prior:
                values[index] = new
        expected.append(tuple(values))
    return expected


def _tables(conn: sqlite3.Connection) -> list[str]:
    return [
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
            "ORDER BY name"
        )
    ]


def _identity(path: Path) -> tuple[int, int] | None:
    try:
        status = os.stat(path)
    except OSError:
        return None
    return (status.st_dev, status.st_ino)


def _sidecar(path: Path, suffix: str) -> Path:
    return path.with_name(path.name + suffix)


def _discard(work: Path) -> None:
    for candidate in (work, *(_sidecar(work, suffix) for suffix in _SIDECARS)):
        try:
            candidate.unlink(missing_ok=True)
        except OSError:
            pass


def _display(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


_RUN_NAME = re.compile(r"isolated-upgrade-(\d{8}T\d{6}Z)(?:-\d+)?")
BACKUP_RETENTION_DAYS = 15
"""Automatic upgrade backups older than this many days are deleted."""


@dataclass(frozen=True, slots=True)
class PrunedBackupRun:
    name: str
    size_bytes: int


@dataclass(frozen=True, slots=True)
class KeptBackupRun:
    name: str
    reason: str


@dataclass(frozen=True, slots=True)
class BackupRetentionReport:
    pruned: tuple[PrunedBackupRun, ...]
    kept: tuple[KeptBackupRun, ...]
    refused: str | None = None
    keep_days: int = BACKUP_RETENTION_DAYS

    @property
    def freed_bytes(self) -> int:
        return sum(item.size_bytes for item in self.pruned)

    def summary_lines(self) -> list[str]:
        lines: list[str] = []
        if self.pruned:
            folders = "folder" if len(self.pruned) == 1 else "folders"
            lines.append(
                f"upgrade backups: {len(self.pruned)} {folders} older than {self.keep_days} "
                f"days deleted ({self.freed_bytes / (1024 * 1024):.1f} MB freed)"
            )
        for item in self.kept:
            lines.append(f"  kept {item.name}: {item.reason}")
        if self.refused:
            lines.append(f"upgrade backups: not pruned: {self.refused}")
        return lines


def prune_isolated_upgrade_backups(
    repo_root: Path, *, now_utc: str, keep_days: int = BACKUP_RETENTION_DAYS
) -> BackupRetentionReport:
    """Delete automatic upgrade backup runs older than `keep_days`.

    Only directories named ``isolated-upgrade-<UTC stamp>[-n]`` directly under
    ``backend/var/db-backups`` are candidates, and their age is read from the
    NAME, never from file times (copying a folder must not reset or fake its
    age). Nothing is followed through a symlink or junction. A run that holds
    an original without a proven row-preserving live database is kept and reported.
    """
    if isinstance(keep_days, bool) or not isinstance(keep_days, int) or keep_days <= 0:
        raise ValueError("keep_days must be a positive integer")
    root = Path(repo_root).resolve()
    var_root = root / "backend" / "var"
    base = var_root / "db-backups"
    if not base.exists() and not base.is_symlink():
        return BackupRetentionReport((), (), keep_days=keep_days)
    try:
        _require_confined(base, var_root, root)
    except _Refused as refused:
        return BackupRetentionReport((), (), refused.detail, keep_days)
    cutoff = _parse_stamp(now_utc) - timedelta(days=keep_days)
    pruned: list[PrunedBackupRun] = []
    kept: list[KeptBackupRun] = []
    for entry in sorted(base.iterdir(), key=lambda item: item.name):
        match = _RUN_NAME.fullmatch(entry.name)
        if match is None:
            continue
        if entry.is_symlink() or _is_junction(entry):
            kept.append(KeptBackupRun(entry.name, "is an alias; never followed"))
            continue
        if not entry.is_dir():
            continue
        try:
            stamp = _parse_stamp(match.group(1))
        except ValueError:
            continue
        if stamp >= cutoff:
            continue
        try:
            reason = _alias_reason(entry) or _only_copy_reason(entry, root)
        except Exception as exc:
            return BackupRetentionReport(
                tuple(pruned), tuple(kept),
                f"cannot inspect {entry.name}: {type(exc).__name__}: {exc}", keep_days,
            )
        if reason is not None:
            kept.append(KeptBackupRun(entry.name, reason))
            continue
        size = _tree_size(entry)
        try:
            shutil.rmtree(entry)
        except OSError as exc:
            # Keep going and keep the report of what was already deleted.
            kept.append(KeptBackupRun(
                entry.name,
                f"could not be deleted ({type(exc).__name__}: {exc}); retried next run",
            ))
            continue
        pruned.append(PrunedBackupRun(entry.name, size))
    return BackupRetentionReport(tuple(pruned), tuple(kept), keep_days=keep_days)


def _parse_stamp(value: str) -> datetime:
    for layout in ("%Y%m%dT%H%M%SZ", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            return datetime.strptime(value, layout).replace(tzinfo=UTC)
        except ValueError:
            continue
    raise ValueError(f"not a UTC timestamp: {value!r}")


def _own_files(top: Path):
    """Regular files physically inside `top`, never through a symlink or junction."""
    pending = [top]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.is_symlink() or entry.is_junction():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    pending.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    yield Path(entry.path), entry.stat(follow_symlinks=False).st_size


_PROOF_SIDECARS = ("-wal", "-shm", "-journal")


def _alias_reason(run: Path) -> str | None:
    """A run containing ANY symlink or junction is never pruned automatically.

    The upgrade never creates one, so an alias means someone altered the run;
    deleting it could remove data the alias stands for (e.g. a `.original` that
    is itself a link to the real copy inside the run).
    """
    pending = [run]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as entries:
            for item in entries:
                if item.is_symlink() or item.is_junction():
                    return f"contains an alias ({Path(item.path).name}); never pruned automatically"
                if item.is_dir(follow_symlinks=False):
                    pending.append(Path(item.path))
    return None


def _proof_file_problem(path: Path, aside: Path, run: Path, root: Path) -> str | None:
    """Why `path` cannot serve as independent evidence, or None when it can."""
    component = root
    for part in path.relative_to(root).parts:
        component = component / part
        if component.is_symlink() or _is_junction(component):
            return "is reached through an alias"
    status = path.lstat()
    if not stat.S_ISREG(status.st_mode):
        return "is not a regular file"
    if status.st_nlink != 1:
        return "has another name on disk (hard link)"
    if os.path.samefile(path, aside):
        return "is the same file as the original"
    if path.resolve(strict=True).is_relative_to(run.resolve(strict=True)):
        return "lies inside the backup run"
    return None


def _only_copy_reason(run: Path, root: Path) -> str | None:
    for aside, _size in _own_files(run):
        if not aside.name.endswith(".original"):
            continue
        live = root / aside.relative_to(run).with_name(aside.name.removesuffix(".original"))
        shown = live.relative_to(root).as_posix()
        try:
            if not os.path.lexists(live):
                raise FileNotFoundError(live)
            # SQLite reads the live file AND its sidecars, so every file the
            # proof could read must be an independent regular file: a sidecar
            # aliasing the run would let the run vouch for itself.
            for candidate in (live, *(_sidecar(live, suffix) for suffix in _PROOF_SIDECARS)):
                if candidate is not live and not os.path.lexists(candidate):
                    continue
                problem = _proof_file_problem(candidate, aside, run, root)
                if problem is not None:
                    return f"cannot prove live database {shown}: {candidate.name} {problem}"
            reference = _open(aside, readonly=True)
            try:
                current = _open(live, readonly=True)
                try:
                    for conn in (reference, current):
                        conn.execute("PRAGMA query_only=ON")
                        if not {"campaigns", "schema_migrations"}.issubset(_tables(conn)):
                            raise RuntimeError("not an RTB research database")
                    version = int(reference.execute("PRAGMA user_version").fetchone()[0])
                    _compare_rows(reference, current, version, subset=True)
                finally:
                    current.close()
            finally:
                reference.close()
        except FileNotFoundError:
            return f"holds the only copy of {shown}: live database is missing"
        except Exception as exc:
            return (f"cannot prove live database {shown} preserves original: "
                    f"{type(exc).__name__}: {exc}")
    return None


def _tree_size(path: Path) -> int:
    return sum(size for _path, size in _own_files(path))
