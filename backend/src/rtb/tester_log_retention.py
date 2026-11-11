"""Deterministic retention for a research terminal's MT5 tester journals.

MT5 writes one journal per host-local day under ``Tester/logs`` and under each
local agent's ``Tester/Agent-*/logs`` (plus that agent's ``archive``), and never
removes them. With diagnostic EAs a single day reaches gigabytes, so an
unattended factory fills the disk with journals nothing reads again: the
program reads only today's journal and its immediate neighbours
(``rtb.flow.adapters._smoke_log_snapshot``,
``rtb.orchestrator.producers._professional_journal_path`` and
``rtb.operator_jobs.watchdog._log_tails``).

The rule is fixed and has no configuration: a file is deleted only when it is
a regular file (never a link or reparse point) directly inside one of those
three directories, its name is ``YYYYMMDD.log`` or ``YYYYMMDD-<label>.log``
with a real calendar date, and that date is strictly earlier than
``local_today - KEEP_DAYS``. In each directory the most recently modified
``*.log`` is always kept, because the watchdog selects its diagnostic tail by
modification time (following links), not by name; when any mtime in a directory
is unreadable, nothing in that directory is deleted. Every directory on the way from the terminal
directory down must be a plain directory whose resolved path is itself, so a
junction or link anywhere redirects nothing. Everything else is left untouched.
Filesystem errors are recorded, never raised.

A leaf: stdlib only, imports nothing from ``rtb``.
"""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

KEEP_DAYS = 2

_NAME = re.compile(r"^(\d{8})(?:-[A-Za-z0-9._-]+)?\.log$")
_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


@dataclass(frozen=True)
class RetentionResult:
    deleted: tuple[Path, ...]
    bytes_freed: int
    failures: tuple[tuple[Path, str], ...]


def _is_plain(st: os.stat_result, kind: int) -> bool:
    if stat.S_IFMT(st.st_mode) != kind:
        return False
    return not getattr(st, "st_file_attributes", 0) & _REPARSE_POINT


def _name_date(name: str) -> date | None:
    match = _NAME.match(name)
    if match is None:
        return None
    digits = match.group(1)
    try:
        parsed = datetime.strptime(digits, "%Y%m%d").date()
    except ValueError:
        return None
    return parsed if f"{parsed:%Y%m%d}" == digits else None


def _resolves_in_place(path: Path) -> bool:
    """The real path is the real parent plus this very name: no link redirects it."""
    expected = os.path.join(os.path.realpath(path.parent), path.name)
    actual = os.path.realpath(path)
    return os.path.normcase(os.path.normpath(actual)) == os.path.normcase(
        os.path.normpath(expected)
    )


def _plain_directory(path: Path, failures: list[tuple[Path, str]]) -> bool:
    """True only for an existing non-link directory whose real path is itself."""
    try:
        if not _is_plain(os.lstat(path), stat.S_IFDIR):
            return False
        return _resolves_in_place(path)
    except FileNotFoundError:
        return False
    except OSError as exc:
        failures.append((path, f"{type(exc).__name__}: {exc}"))
        return False


def _journal_directories(terminal_dir: Path, failures: list[tuple[Path, str]]) -> list[Path]:
    if not _plain_directory(terminal_dir, failures):
        return []
    tester = terminal_dir / "Tester"
    if not _plain_directory(tester, failures):
        return []
    directories = [tester / "logs"]
    try:
        agents = sorted(
            Path(entry.path) for entry in os.scandir(tester) if entry.name.startswith("Agent-")
        )
    except OSError as exc:
        failures.append((tester, f"{type(exc).__name__}: {exc}"))
        agents = []
    for agent in agents:
        if _plain_directory(agent, failures):
            logs = agent / "logs"
            directories.append(logs)
            if _plain_directory(logs, failures):
                directories.append(logs / "archive")
    return [directory for directory in directories if _plain_directory(directory, failures)]


def _newest_logs(
    entries: list[os.DirEntry], failures: list[tuple[Path, str]]
) -> set[str] | None:
    """Names of the most recently modified ``*.log`` entries (ties all kept), with
    the watchdog's own follow-links ``stat``. ``None`` when any mtime is unreadable:
    the newest cannot be known, so nothing in that directory may be deleted."""
    stamps: dict[str, int] = {}
    readable = True
    for entry in entries:
        if entry.name.endswith(".log"):
            try:
                stamps[entry.name] = entry.stat().st_mtime_ns
            except OSError as exc:
                failures.append((Path(entry.path), f"{type(exc).__name__}: {exc}"))
                readable = False
    if not readable:
        return None
    if not stamps:
        return set()
    newest = max(stamps.values())
    return {name for name, stamp in stamps.items() if stamp == newest}


def prune_tester_logs(terminal_dir: Path, *, local_today: date) -> RetentionResult:
    """Delete journals older than ``local_today - KEEP_DAYS``; see the module rule."""
    cutoff = local_today - timedelta(days=KEEP_DAYS)
    candidates: list[Path] = []
    failures: list[tuple[Path, str]] = []
    for directory in _journal_directories(Path(os.path.abspath(terminal_dir)), failures):
        try:
            entries = list(os.scandir(directory))
        except OSError as exc:
            failures.append((directory, f"{type(exc).__name__}: {exc}"))
            continue
        keep = _newest_logs(entries, failures)
        if keep is None:
            continue
        for entry in entries:
            named = _name_date(entry.name)
            if named is not None and named < cutoff and entry.name not in keep:
                candidates.append(Path(entry.path))

    deleted: list[Path] = []
    freed = 0
    for path in sorted(candidates):
        try:
            st = os.lstat(path)
            if not _is_plain(st, stat.S_IFREG):
                continue
            if not _resolves_in_place(path):
                continue
            path.unlink()
        except OSError as exc:
            failures.append((path, f"{type(exc).__name__}: {exc}"))
            continue
        deleted.append(path)
        freed += st.st_size
    return RetentionResult(tuple(deleted), freed, tuple(failures))
