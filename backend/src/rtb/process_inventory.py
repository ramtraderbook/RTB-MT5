"""Read-only Windows process inventory shared by API projections and guards."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path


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
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
            shell=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ProcessInventoryError(f"process inventory failed: {error}") from error
    if completed.returncode != 0:
        raise ProcessInventoryError(
            f"process inventory exited {completed.returncode}: {completed.stderr.strip()}"
        )
    if not completed.stdout.strip():
        return ()
    try:
        rows = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise ProcessInventoryError("process inventory returned malformed JSON") from error
    if isinstance(rows, dict):
        rows = [rows]
    return tuple(
        ProcessInfo(
            pid=int(row.get("ProcessId", 0)),
            executable_path=str(row.get("ExecutablePath") or ""),
            command_line=str(row.get("CommandLine") or ""),
            started_at_utc=str(row.get("CreationDate") or ""),
            parent_pid=int(row.get("ParentProcessId") or 0),
        )
        for row in rows
        if int(row.get("ProcessId", 0)) > 0
    )


def process_info(pid: int) -> ProcessInfo | None:
    """Return one PID's verifiable identity, without signalling it."""
    completed = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            '$p=Get-CimInstance Win32_Process -Filter "ProcessId=' + str(pid) + '"; '
            "$p | Select-Object ProcessId, ParentProcessId, ExecutablePath, "
            "CommandLine, CreationDate | "
            "ConvertTo-Json -Compress",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
        shell=False,
    )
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
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, check=False, timeout=15, shell=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ProcessInventoryError(f"complete process inventory failed: {error}") from error
    if completed.returncode != 0 or not completed.stdout.strip():
        raise ProcessInventoryError("complete process inventory could not be verified")
    try:
        raw = json.loads(completed.stdout)
        rows = raw if isinstance(raw, list) else [raw]
        return tuple(
            ProcessInfo(
                int(row["ProcessId"]), str(row.get("ExecutablePath") or ""),
                str(row.get("CommandLine") or ""), str(row.get("CreationDate") or ""),
                int(row.get("ParentProcessId") or 0),
            )
            for row in rows
        )
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        raise ProcessInventoryError("complete process inventory returned malformed JSON") from error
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
