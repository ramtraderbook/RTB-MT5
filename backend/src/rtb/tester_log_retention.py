"""Deterministic retention for a research terminal's MT5 tester journals.

MT5 writes one journal per host-local day under ``Tester/logs`` and under each
local agent's ``Tester/Agent-*/logs`` (plus that agent's ``archive``), and never
removes them. With diagnostic EAs a single day reaches gigabytes, so an
unattended factory fills the disk. An active rotating journal can reread every
file since its attempt began, so the orchestrator does not invoke retention
without terminal-wide exclusivity.

The rule is fixed and has no configuration: a file is deleted only when it is
a regular file (never a link or reparse point) directly inside one of those
three directories, its name is ``YYYYMMDD.log`` or ``YYYYMMDD-<label>.log``
with a real calendar date, and that date is strictly earlier than
``local_today - KEEP_DAYS``. In each directory the most recently modified
``*.log`` is always kept, because the watchdog selects its diagnostic tail by
modification time (following links), not by name; when any mtime in a directory
is unreadable, nothing in that directory is deleted. Every directory on the way from the terminal
directory down must be a plain directory whose resolved path is itself, so a
junction or link anywhere redirects nothing. On Windows deletion is performed
through a handle whose final path is checked against the scanned directory.
On other platforms ancestor revalidation is best-effort and is not atomic with
unlink. Filesystem errors are recorded, never raised.

MetaTester also replaces the CURRENT day's agent journal with a new file once it
nears ~1 GiB (observed repeatedly on this broker build, not documented). A
replacement during a diagnostic capture makes the capture refuse "log identity
changed". So ``rotate_oversized_current_logs`` renames today's ``YYYYMMDD.log`` in
``Tester/logs`` and ``Tester/Agent-*/logs`` (never ``archive``) to
``YYYYMMDD-rtb-rotated-<time>.log`` in the same directory once it reaches
``ROTATE_AT_BYTES``; MT5 then starts a fresh file. The renamed file keeps its date
name, so the deletion rule above removes it after ``KEEP_DAYS``. Nothing is
deleted by rotation; callers must hold the same quiet-terminal guard as pruning.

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
ROTATE_AT_BYTES = 512 * 1024 * 1024

_NAME = re.compile(r"^(\d{8})(?:-[A-Za-z0-9._-]+)?\.log$")
_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


@dataclass(frozen=True)
class RetentionResult:
    deleted: tuple[Path, ...]
    bytes_freed: int
    failures: tuple[tuple[Path, str], ...]


@dataclass(frozen=True)
class RotationResult:
    rotated: tuple[tuple[Path, Path], ...]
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


def _delete_candidate(path: Path, expected_directory: str) -> int:
    """Delete the opened object only if its final path matches the scanned directory."""
    if os.name != "nt":
        st = os.lstat(path)
        if not _is_plain(st, stat.S_IFREG):
            raise OSError("candidate is not a plain file")
        path.unlink()
        return st.st_size

    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                   ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                                   wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR,
                                                 wintypes.DWORD, wintypes.DWORD]
    kernel.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    kernel.GetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    kernel.GetFileInformationByHandle.restype = wintypes.BOOL
    kernel.SetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                                  ctypes.c_void_p, wintypes.DWORD]
    kernel.SetFileInformationByHandle.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]

    class FileInfo(ctypes.Structure):
        _fields_ = [("attributes", wintypes.DWORD), ("creation", wintypes.FILETIME),
                    ("access", wintypes.FILETIME), ("write", wintypes.FILETIME),
                    ("volume", wintypes.DWORD), ("size_high", wintypes.DWORD),
                    ("size_low", wintypes.DWORD), ("links", wintypes.DWORD),
                    ("index_high", wintypes.DWORD), ("index_low", wintypes.DWORD)]

    handle = kernel.CreateFileW(str(path), 0x10000 | 0x80, 7, None, 3,
                                0x00200000 | 0x02000000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        info = FileInfo()
        if not kernel.GetFileInformationByHandle(handle, ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        if info.attributes & (_REPARSE_POINT | 0x10):
            raise OSError("candidate is not a plain file")
        buffer = ctypes.create_unicode_buffer(32768)
        length = kernel.GetFinalPathNameByHandleW(handle, buffer, len(buffer), 0)
        if not length or length >= len(buffer):
            raise OSError("cannot resolve candidate handle")
        actual = buffer.value
        if actual.startswith("\\\\?\\UNC\\"):
            actual = "\\\\" + actual[8:]
        elif actual.startswith("\\\\?\\"):
            actual = actual[4:]
        expected = os.path.join(expected_directory, path.name)
        if os.path.normcase(os.path.normpath(actual)) != os.path.normcase(
            os.path.normpath(expected)
        ):
            raise OSError("candidate escaped scanned directory")
        disposition = wintypes.BOOL(True)
        if not kernel.SetFileInformationByHandle(handle, 4, ctypes.byref(disposition),
                                                 ctypes.sizeof(disposition)):
            raise ctypes.WinError(ctypes.get_last_error())
        return (info.size_high << 32) | info.size_low
    finally:
        kernel.CloseHandle(handle)


def newest_journal_mtime_ns(terminal_dir: Path) -> int | None:
    """Latest modification time of any ``*.log`` in the journal directories, or
    ``None`` when there is none. Raises ``OSError`` when anything is unreadable, so
    a caller deciding whether the terminal is quiet fails closed."""
    failures: list[tuple[Path, str]] = []
    root = Path(os.path.abspath(terminal_dir))
    newest: int | None = None
    for directory in _journal_directories(root, failures):
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.name.endswith(".log"):
                    stamp = entry.stat().st_mtime_ns
                    newest = stamp if newest is None else max(newest, stamp)
    if failures:
        path, error = failures[0]
        raise OSError(f"{path}: {error}")
    return newest


def prune_tester_logs(terminal_dir: Path, *, local_today: date) -> RetentionResult:
    """Delete journals older than ``local_today - KEEP_DAYS``; see the module rule."""
    cutoff = local_today - timedelta(days=KEEP_DAYS)
    candidates: list[tuple[Path, str]] = []
    root = Path(os.path.abspath(terminal_dir))
    expected_root = os.path.join(os.path.realpath(root.parent), root.name)
    failures: list[tuple[Path, str]] = []
    for directory in _journal_directories(root, failures):
        expected_directory = os.path.join(expected_root, *directory.relative_to(root).parts)
        if os.path.normcase(os.path.realpath(directory)) != os.path.normcase(expected_directory):
            failures.append((directory, "directory escaped before scan"))
            continue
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
                candidates.append((Path(entry.path), expected_directory))

    deleted: list[Path] = []
    freed = 0
    for path, expected_directory in sorted(candidates):
        try:
            chain = [root]
            for part in path.parent.relative_to(root).parts:
                chain.append(chain[-1] / part)
            if not all(_plain_directory(part, failures) for part in chain):
                raise OSError("candidate directory changed after scan")
            if os.path.normcase(os.path.realpath(path.parent)) != os.path.normcase(
                expected_directory
            ):
                raise OSError("candidate directory escaped after scan")
            if not _is_plain(os.lstat(path), stat.S_IFREG):
                continue
            freed_bytes = _delete_candidate(path, expected_directory)
        except OSError as exc:
            failures.append((path, f"{type(exc).__name__}: {exc}"))
            continue
        deleted.append(path)
        freed += freed_bytes
    return RetentionResult(tuple(deleted), freed, tuple(failures))


def rotate_oversized_current_logs(
    terminal_dir: Path, *, local_today: date, limit_bytes: int = ROTATE_AT_BYTES
) -> RotationResult:
    """Rename today's oversized live journals aside; see the module rule."""
    root = Path(os.path.abspath(terminal_dir))
    failures: list[tuple[Path, str]] = []
    name = f"{local_today:%Y%m%d}.log"
    rotated: list[tuple[Path, Path]] = []
    for directory in _journal_directories(root, failures):
        if directory.name == "archive":
            continue
        source = directory / name
        try:
            info = os.lstat(source)
        except FileNotFoundError:
            continue
        except OSError as exc:
            failures.append((source, f"{type(exc).__name__}: {exc}"))
            continue
        if not _is_plain(info, stat.S_IFREG) or info.st_size < limit_bytes:
            continue
        stamp = datetime.now().strftime("%H%M%S%f")
        target = directory / f"{local_today:%Y%m%d}-rtb-rotated-{stamp}.log"
        try:
            chain = [root]
            for part in directory.relative_to(root).parts:
                chain.append(chain[-1] / part)
            if not all(_plain_directory(part, failures) for part in chain):
                raise OSError("journal directory changed before rotation")
            if os.path.lexists(target):
                raise OSError("rotation target already exists")
            os.rename(source, target)
        except OSError as exc:
            failures.append((source, f"{type(exc).__name__}: {exc}"))
            continue
        rotated.append((source, target))
    return RotationResult(tuple(sorted(rotated)), tuple(failures))
