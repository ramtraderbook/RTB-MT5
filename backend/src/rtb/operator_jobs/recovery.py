"""Fail-closed, evidence-preserving recovery of legacy v31 operator jobs."""

from __future__ import annotations

import json
import os
import re
import shlex
import sqlite3
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

from rtb.operator_jobs.mutex import ApiDatabaseMutex, database_identity
from rtb.process_inventory import ProcessInfo, list_processes, process_fingerprint, same_executable
from rtb.storage.errors import OperatorJobRecoveryError
from rtb.storage.operator_jobs import OperatorJob, OperatorJobRepository
from rtb.storage.schema import _canonical_schema_sha256, _prepared_migration_statements


def _terminal_directory(job: OperatorJob) -> Path | None:
    if "--tick-pin-terminal-dir" not in job.arguments:
        return None
    return Path(job.arguments[job.arguments.index("--tick-pin-terminal-dir") + 1]).resolve()


def _blocker(
    job: OperatorJob,
    processes: tuple[ProcessInfo, ...],
    db_path: Path,
    booted_at_utc: str,
) -> str | None:
    if job.state == "queued":
        return "queued work has no historical process identity"
    if (
        job.pid is None
        or not job.process_started_at_utc
        or not job.executable_path
        or not job.command_fingerprint
    ):
        return "running work has incomplete identity evidence"
    # Offline recovery never relaunches legacy roots. Their exact argv is
    # evidence only, and v31/v32 predate the current closed grammar (including
    # profile SHA), so validating it against today's launcher would reinterpret
    # history rather than preserve it.
    expected_module = "rtb.orchestrator" if job.kind == "drive" else "rtb.approved"
    if job.arguments[2] != expected_module:
        return "stored command module does not match the operator-job kind"
    if not job.arguments or not same_executable(job.executable_path, job.arguments[0]):
        return "stored executable does not match the closed root command"
    expected_identity = ProcessInfo(
        job.pid,
        job.executable_path,
        subprocess.list2cmdline(job.arguments),
        job.process_started_at_utc,
    )
    if process_fingerprint(expected_identity) != job.command_fingerprint:
        return "stored fingerprint is inconsistent with argv/PID/start/executable evidence"
    if not reboot_proves_tree_dead(booted_at_utc, job.process_started_at_utc):
        return "no reboot boundary proves the complete legacy process tree dead"
    if job.arguments[job.arguments.index("--candidate-id") + 1] != job.candidate_public_id:
        return "stored command candidate does not match the operator-job row"
    claimed_db = Path(job.arguments[job.arguments.index("--db") + 1])
    if database_identity(claimed_db) != database_identity(db_path):
        return "stored command database does not match the recovered database"
    if job.kind == "drive":
        command_terminal = job.arguments[job.arguments.index("--terminal-id") + 1]
        if command_terminal != job.terminal_id:
            return "stored command terminal does not match the operator-job row"
    by_pid = {item.pid: item for item in processes}
    current = by_pid.get(job.pid)
    if current is not None:
        if process_fingerprint(current) == job.command_fingerprint:
            return "recorded root is still live"
        return "recorded PID is now foreign or ambiguous"
    # Parent links alone cannot find an orphaned grandchild after its immediate
    # parent exits.  The reboot boundary above is the stronger proof: no
    # process from the recorded pre-boot tree can still exist.
    terminal_dir = _terminal_directory(job)
    if terminal_dir is not None:
        for process in processes:
            if Path(process.executable_path).name.casefold() != "terminal64.exe":
                continue
            try:
                Path(process.executable_path).resolve().relative_to(terminal_dir)
            except ValueError:
                continue
            return f"drive terminal remains live at PID {process.pid}"
    return None


def _could_own_database(process: ProcessInfo, db_path: Path) -> bool:
    """Identify an exact API peer; relative/malformed DB arguments are ambiguous."""
    try:
        argv = [part.strip('"') for part in shlex.split(process.command_line, posix=False)]
        module = argv.index("-m")
    except ValueError, IndexError:
        return False
    if module + 1 >= len(argv) or argv[module + 1] != "rtb.api":
        return False
    try:
        claimed = Path(argv[argv.index("--db") + 1])
    except ValueError, IndexError:
        return True
    if not claimed.is_absolute():
        return True
    return database_identity(claimed) == database_identity(db_path)


def _instant_epoch(value: str) -> float:
    """Normalize ISO, DMTF/CIM, and Windows PowerShell Date JSON evidence."""
    dotnet = re.fullmatch(r"/?Date\(([-+]?\d+)(?:[-+]\d+)?\)/?", value.strip())
    if dotnet:
        return int(dotnet.group(1)) / 1000
    dmtf = re.fullmatch(r"(\d{14})(?:\.(\d{1,6}))?([+-])(\d{3})", value.strip())
    if dmtf:
        instant = datetime.strptime(dmtf.group(1), "%Y%m%d%H%M%S").replace(tzinfo=UTC)
        instant += timedelta(microseconds=int((dmtf.group(2) or "0").ljust(6, "0")))
        offset = timedelta(minutes=int(dmtf.group(4)))
        instant = instant - offset if dmtf.group(3) == "+" else instant + offset
        return instant.timestamp()
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "+00:00")).timestamp()
    except ValueError as error:
        raise OperatorJobRecoveryError(
            f"offline recovery cannot compare timestamp evidence {value!r}"
        ) from error


def reboot_proves_tree_dead(booted_at_utc: str, *observed_at_utc: str) -> bool:
    """Return whether one verified reboot occurred after every observation."""
    return bool(observed_at_utc) and _instant_epoch(booted_at_utc) > max(
        _instant_epoch(value) for value in observed_at_utc
    )


def system_boot_time_utc() -> str:
    completed = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "(Get-CimInstance Win32_OperatingSystem).LastBootUpTime."
            "ToUniversalTime().ToString('o')",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
        shell=False,
    )
    if completed.returncode != 0 or not completed.stdout.strip():
        raise OperatorJobRecoveryError("offline recovery could not verify system boot time")
    return completed.stdout.strip()


def _active_legacy_jobs(conn: sqlite3.Connection) -> tuple[OperatorJob, ...]:
    version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    if version not in {31, 32}:
        raise OperatorJobRecoveryError(
            f"offline recovery requires schema 31 or 32, found {version}"
        )
    base_columns = (
        "id,kind,state,candidate_public_id,campaign_public_id,terminal_id,"
        "arguments_json,pid,process_started_at_utc,executable_path,command_fingerprint,"
        "created_at_utc,started_at_utc,finished_at_utc,exit_code,stdout,stderr,error,"
        "result_path"
    )
    owner_columns = ",owner_kind,owner_name" if version >= 32 else ""
    rows = conn.execute(
        f"SELECT {base_columns}{owner_columns} FROM operator_jobs "
        "WHERE state IN ('queued','running')"
    ).fetchall()
    jobs: list[OperatorJob] = []
    for raw in rows:
        values = list(raw)
        values[6] = tuple(json.loads(values[6]))
        if version == 31:
            values.extend(("legacy-unowned", None))
        job = OperatorJob(*values)
        if job.owner_kind == "legacy-unowned":
            jobs.append(job)
    return tuple(jobs)


def _read_active_legacy_jobs(db_path: Path) -> tuple[OperatorJob, ...]:
    """Read v31/v32 candidates without invoking migration-capable connect()."""
    uri = f"file:{quote(str(db_path.resolve()).replace('\\\\', '/'), safe='/:')}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        return _active_legacy_jobs(conn)
    finally:
        conn.close()


def _refuse_hardlinked_database(db_path: Path) -> None:
    """Refuse an observed multi-link SQLite identity at the current boundary."""
    try:
        links = db_path.stat().st_nlink
    except OSError as error:
        raise OperatorJobRecoveryError(
            f"offline recovery cannot inspect database identity: {error}"
        ) from error
    if links > 1:
        raise OperatorJobRecoveryError(
            "offline recovery refuses databases with hard links; use the canonical "
            "single-link database path after removing aliases"
        )


def recover_legacy_jobs(
    db_path: Path,
    *,
    inventory: Callable[[], tuple[ProcessInfo, ...]] = list_processes,
    boot_time: Callable[[], str] = system_boot_time_utc,
) -> tuple[str, ...]:
    """Recover only with complete tree proof and an unchanged locked schema.

    Link count is checked at every controllable boundary, including inside the
    exclusive transaction before DDL. A filesystem race can still introduce an
    alias after a check, so a sidecar-absence claim is limited to aliases
    observed by those checks. Migration preparation is bound to the version and
    canonical schema observed again under the exclusive transaction.
    """
    # The mutex intentionally still derives its name from physical file identity,
    # but opening SQLite through a hard-link alias is unsafe: WAL/SHM sidecars are
    # path-derived. Refuse pre-existing aliases before sqlite3.connect(), then
    # repeat the check at each controllable boundary to narrow the filesystem
    # race rather than claiming the filesystem makes aliases impossible.
    _refuse_hardlinked_database(db_path)
    with ApiDatabaseMutex(db_path):
        # The link count can change while the process waits for the mutex.
        _refuse_hardlinked_database(db_path)
        # Every refusal occurs before the first migration-capable connection.
        # In particular a v31 file stays byte-identical when proof is weak.
        processes = inventory()
        booted_at_utc = boot_time()
        # Inventory is injected and may take arbitrarily long.  Revalidate at
        # the last possible point before the read-only SQLite preflight opens
        # path-derived WAL/SHM names.
        _refuse_hardlinked_database(db_path)
        api_peers = [
            item
            for item in processes
            if item.pid != os.getpid() and _could_own_database(item, db_path)
        ]
        if api_peers:
            raise OperatorJobRecoveryError(
                "offline recovery refused: another exact rtb.api command is live"
            )
        legacy_preflight = _read_active_legacy_jobs(db_path)
        blockers = [
            f"{job.id}: {reason}"
            for job in legacy_preflight
            if (reason := _blocker(job, processes, db_path, booted_at_utc)) is not None
        ]
        if blockers:
            raise OperatorJobRecoveryError(
                "offline recovery refused without mutation: " + "; ".join(blockers)
            )

        # Prepare the attested v32 statements before taking the transaction:
        # schema-hash preparation uses SQLite backup and therefore cannot run
        # while this connection owns a transaction.  No statement is executed
        # yet, so every refusal above remains byte-identical.
        _refuse_hardlinked_database(db_path)
        conn = sqlite3.connect(db_path, isolation_level=None)
        try:
            conn.execute("PRAGMA busy_timeout = 5000")
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA recursive_triggers = ON")
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            prepared_snapshot = (version, _canonical_schema_sha256(conn))
            migration = _prepared_migration_statements(conn, 32) if version == 31 else ()

            # The EXCLUSIVE lock is the atomic boundary.  A legacy v31 peer
            # that starts after the process-inventory preflight cannot mutate
            # the snapshot while evidence, DDL, and recovery are revalidated
            # and committed.  A current peer is additionally excluded by the
            # machine-wide mutex above.
            conn.execute("BEGIN EXCLUSIVE")
            locked_snapshot = (
                int(conn.execute("PRAGMA user_version").fetchone()[0]),
                _canonical_schema_sha256(conn),
            )
            if locked_snapshot != prepared_snapshot:
                raise OperatorJobRecoveryError(
                    "offline recovery schema changed before mutation"
                )
            locked_processes = inventory()
            locked_peers = [
                item
                for item in locked_processes
                if item.pid != os.getpid() and _could_own_database(item, db_path)
            ]
            if locked_peers:
                raise OperatorJobRecoveryError(
                    "offline recovery refused: another exact rtb.api command appeared "
                    "before the atomic migration boundary"
                )
            locked_legacy = _active_legacy_jobs(conn)
            if locked_legacy != legacy_preflight:
                raise OperatorJobRecoveryError("offline recovery snapshot changed before mutation")
            locked_blockers = [
                f"{job.id}: {reason}"
                for job in locked_legacy
                if (reason := _blocker(job, locked_processes, db_path, booted_at_utc)) is not None
            ]
            if locked_blockers:
                raise OperatorJobRecoveryError(
                    "offline recovery proof changed before mutation: " + "; ".join(locked_blockers)
                )
            # A hard-link alias can appear after every earlier filesystem
            # check.  Revalidate under the exclusive transaction immediately
            # before the first migration DDL or job transition; refusal rolls
            # the transaction back without applying either mutation.
            _refuse_hardlinked_database(db_path)
            for statement in migration:
                conn.execute(statement)
            repository = OperatorJobRepository(conn)
            legacy = tuple(job for job in repository.active() if job.owner_kind == "legacy-unowned")
            if legacy != locked_legacy:
                raise OperatorJobRecoveryError("offline recovery snapshot changed before mutation")
            for job in legacy:
                repository.recover_lost(
                    job.id,
                    error="offline recovery proved the legacy root and terminal tree absent",
                )
            conn.commit()
            for job in legacy:
                repository.emit_terminal_notification(job.id)
            return tuple(job.id for job in legacy)
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()


__all__ = ["recover_legacy_jobs", "system_boot_time_utc"]
