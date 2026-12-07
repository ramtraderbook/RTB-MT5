"""Read-only Windows process inventory shared by API projections and guards."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

_TRANSIENT_POWERSHELL_ATTEMPTS = 3
_TRANSIENT_POWERSHELL_BASE_DELAY_SECONDS = 0.25
_TRANSIENT_POWERSHELL_STDERR = "Thread failed to start."


def _is_transient_powershell_startup_failure(
    completed: subprocess.CompletedProcess[str],
) -> bool:
    return (
        completed.returncode == 1
        and completed.stderr.strip() == _TRANSIENT_POWERSHELL_STDERR
    )


def _run_powershell(script: str) -> subprocess.CompletedProcess[str]:
    command = ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]
    for attempt in range(1, _TRANSIENT_POWERSHELL_ATTEMPTS + 1):
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
            shell=False,
        )
        if not _is_transient_powershell_startup_failure(completed):
            return completed
        if attempt < _TRANSIENT_POWERSHELL_ATTEMPTS:
            time.sleep(_TRANSIENT_POWERSHELL_BASE_DELAY_SECONDS * attempt)
    return completed


@dataclass(frozen=True, slots=True)
class ProcessInfo:
    pid: int
    executable_path: str
    command_line: str
    started_at_utc: str = ""
    parent_pid: int = 0


class ProcessInventoryError(RuntimeError):
    """The read-only inventory could not prove whether a terminal is running."""


def canonical_command_line(arguments: Sequence[str]) -> str:
    """Render argv exactly as Windows process identity evidence records it."""
    return subprocess.list2cmdline(arguments)


def canonical_executable(path: str | Path) -> str:
    """Canonical comparison key shared by readiness and the tester guard."""
    text = os.fspath(path)
    normalized = os.path.realpath(text) if os.path.exists(text) else os.path.normpath(text)
    return os.path.normcase(normalized).replace("\\", "/").casefold()


def same_executable(left: str | Path, right: str | Path) -> bool:
    return canonical_executable(left) == canonical_executable(right)


def list_terminal_processes() -> tuple[ProcessInfo, ...]:
    """Enumerate terminal64 processes without exposing a termination capability."""
    script = (
        "Get-CimInstance Win32_Process -Filter \"Name='terminal64.exe'\" | "
        "Select-Object ProcessId, ParentProcessId, ExecutablePath, CommandLine, CreationDate | "
        "ConvertTo-Json -Compress"
    )
    try:
        completed = _run_powershell(script)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ProcessInventoryError(f"process inventory failed: {error}") from error
    if completed.returncode != 0:
        raise ProcessInventoryError(
            f"process inventory exited {completed.returncode}: {completed.stderr.strip()}"
        )
    if not completed.stdout.strip():
        return ()
    try:
        return _parse_process_rows(json.loads(completed.stdout), require_positive_pid=True)
    except (json.JSONDecodeError, ProcessInventoryError) as error:
        raise ProcessInventoryError("process inventory returned malformed JSON") from error


def process_info(pid: int) -> ProcessInfo | None:
    """Return one PID's verifiable identity, without signalling it."""
    script = (
        '$p=Get-CimInstance Win32_Process -Filter "ProcessId=' + str(pid) + '"; '
        "$p | Select-Object ProcessId, ParentProcessId, ExecutablePath, "
        "CommandLine, CreationDate | "
        "ConvertTo-Json -Compress"
    )
    completed = _run_powershell(script)
    if completed.returncode != 0 or not completed.stdout.strip():
        return None
    try:
        row = json.loads(completed.stdout)
        return ProcessInfo(
            pid=int(row["ProcessId"]),
            executable_path=str(row.get("ExecutablePath") or ""),
            command_line=str(row.get("CommandLine") or ""),
            started_at_utc=str(row.get("CreationDate") or ""),
            parent_pid=int(row.get("ParentProcessId") or 0),
        )
    except json.JSONDecodeError, KeyError, TypeError, ValueError:
        return None


def process_tree_info(root_pid: int) -> tuple[ProcessInfo, ...]:
    """Snapshot the root and every current descendant using parent links."""
    processes = list_processes()
    selected = {root_pid}
    while True:
        additions = {item.pid for item in processes if item.parent_pid in selected}
        if additions <= selected:
            break
        selected.update(additions)
    return tuple(item for item in processes if item.pid in selected)


def list_processes() -> tuple[ProcessInfo, ...]:
    """Return one complete, read-only process snapshot for offline proofs."""
    script = (
        "Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, "
        "ExecutablePath, CommandLine, CreationDate | ConvertTo-Json -Compress"
    )
    try:
        completed = _run_powershell(script)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ProcessInventoryError(f"complete process inventory failed: {error}") from error
    if completed.returncode != 0 or not completed.stdout.strip():
        raise ProcessInventoryError("complete process inventory could not be verified")
    try:
        return _parse_process_rows(json.loads(completed.stdout), require_positive_pid=False)
    except (json.JSONDecodeError, ProcessInventoryError) as error:
        raise ProcessInventoryError("complete process inventory returned malformed JSON") from error


def list_process_names() -> dict[int, str]:
    """Return ``{pid: image name}`` for every process, read-only.

    Windows discloses the image name even where it withholds the executable path
    and command line (protected or inaccessible processes), so callers can still
    tell what a process is. Any failure raises rather than returning a partial map.
    """
    script = (
        "@(Get-CimInstance Win32_Process | Select-Object ProcessId, Name) | "
        "ConvertTo-Json -Compress"
    )
    try:
        completed = _run_powershell(script)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ProcessInventoryError(f"process name inventory failed: {error}") from error
    if completed.returncode != 0 or not completed.stdout.strip():
        raise ProcessInventoryError("process name inventory could not be verified")
    try:
        raw = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise ProcessInventoryError("process name inventory returned malformed JSON") from error
    rows = (raw,) if isinstance(raw, Mapping) else raw
    if not isinstance(rows, list | tuple):
        raise ProcessInventoryError("process name inventory must be an object or array")
    names: dict[int, str] = {}
    for row in rows:
        if not isinstance(row, Mapping):
            raise ProcessInventoryError("process name inventory rows must be objects")
        pid = _inventory_pid(row.get("ProcessId"), field="ProcessId")
        names[pid] = str(row.get("Name") or "")
    return names


def _parse_process_rows(
    raw: object, *, require_positive_pid: bool
) -> tuple[ProcessInfo, ...]:
    """Validate PowerShell's object-or-array JSON inventory shape exactly."""
    if isinstance(raw, Mapping):
        rows = (raw,)
    elif isinstance(raw, list):
        rows = raw
    else:
        raise ProcessInventoryError("inventory must be an object or array")

    processes: list[ProcessInfo] = []
    for row in rows:
        if not isinstance(row, Mapping):
            raise ProcessInventoryError("inventory rows must be objects")
        pid = _inventory_pid(
            row.get("ProcessId"), field="ProcessId", positive=require_positive_pid
        )
        parent_pid = _inventory_pid(row.get("ParentProcessId", 0), field="ParentProcessId")
        processes.append(
            ProcessInfo(
                pid=pid,
                executable_path=str(row.get("ExecutablePath") or ""),
                command_line=str(row.get("CommandLine") or ""),
                started_at_utc=str(row.get("CreationDate") or ""),
                parent_pid=parent_pid,
            )
        )
    return tuple(processes)


def _inventory_pid(value: object, *, field: str, positive: bool = False) -> int:
    invalid = (
        isinstance(value, bool)
        or not isinstance(value, int)
        or (positive and value <= 0)
        or value < 0
    )
    if invalid:
        raise ProcessInventoryError(f"inventory {field} is invalid")
    return value


def process_executable(pid: int) -> str | None:
    """Compatibility projection for callers needing only the executable."""
    found = process_info(pid)
    return found.executable_path if found else None


def process_fingerprint(process: ProcessInfo) -> str:
    """Hash all immutable identity evidence used during reconciliation."""
    material = "\x00".join(
        (
            str(process.pid),
            os.path.realpath(process.executable_path),
            process.command_line,
            process.started_at_utc,
        )
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


__all__ = [
    "ProcessInfo",
    "ProcessInventoryError",
    "canonical_executable",
    "list_terminal_processes",
    "list_processes",
    "process_executable",
    "process_fingerprint",
    "process_info",
    "process_tree_info",
    "same_executable",
]
