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
``local_today - KEEP_DAYS``. Everything else is left untouched. Filesystem
errors are recorded, never raised.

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


def _plain_directory(path: Path) -> bool:
    try:
        return _is_plain(os.lstat(path), stat.S_IFDIR)
    except OSError:
        return False


def _journal_directories(terminal_dir: Path) -> list[Path]:
    tester = terminal_dir / "Tester"
    directories = [tester / "logs"]
    if _plain_directory(tester):
        try:
            agents = sorted(
                Path(entry.path)
                for entry in os.scandir(tester)
                if entry.name.startswith("Agent-")
            )
        except OSError:
            agents = []
        for agent in agents:
            if _plain_directory(agent):
                directories += [agent / "logs", agent / "logs" / "archive"]
    return [directory for directory in directories if _plain_directory(directory)]


def prune_tester_logs(terminal_dir: Path, *, local_today: date) -> RetentionResult:
    """Delete journals older than ``local_today - KEEP_DAYS``; see the module rule."""
    cutoff = local_today - timedelta(days=KEEP_DAYS)
    candidates: list[Path] = []
    failures: list[tuple[Path, str]] = []
    for directory in _journal_directories(Path(terminal_dir)):
        try:
            entries = list(os.scandir(directory))
        except OSError as exc:
            failures.append((directory, f"{type(exc).__name__}: {exc}"))
            continue
        for entry in entries:
            named = _name_date(entry.name)
            if named is not None and named < cutoff:
                candidates.append(Path(entry.path))

    deleted: list[Path] = []
    freed = 0
    for path in sorted(candidates):
        try:
            st = os.lstat(path)
            if not _is_plain(st, stat.S_IFREG):
                continue
            path.unlink()
        except OSError as exc:
            failures.append((path, f"{type(exc).__name__}: {exc}"))
            continue
        deleted.append(path)
        freed += st.st_size
    return RetentionResult(tuple(deleted), freed, tuple(failures))
