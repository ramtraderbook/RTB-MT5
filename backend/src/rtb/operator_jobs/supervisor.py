"""Background supervisor for whitelisted RTB composition roots."""

from __future__ import annotations

import subprocess
import sys
import threading
from pathlib import Path

from rtb.process_inventory import process_fingerprint, process_info, same_executable
from rtb.storage.db import connect
from rtb.storage.operator_jobs import OperatorJobRepository

_DRIVE_FLAGS = (
    "--candidate-id",
    "--db",
    "--registry",
    "--terminal-id",
    "--config",
    "--symbol",
    "--period",
    "--tick-pin-terminal-dir",
)
_EXPORT_FLAGS = ("--candidate-id", "--db", "--dest", "--generation-root")


def _validate(arguments: tuple[str, ...]) -> None:
    """Accept only the two exact argument grammars built by the API."""
    if len(arguments) < 3 or not same_executable(arguments[0], sys.executable):
        raise ValueError("job arguments must dispatch a sanctioned RTB composition root")
    if any("\x00" in item for item in arguments):
        raise ValueError("job arguments contain a NUL byte")
    module = tuple(arguments[1:3])
    expected = (
        _DRIVE_FLAGS
        if module == ("-m", "rtb.orchestrator")
        else _EXPORT_FLAGS
        if module == ("-m", "rtb.approved")
        else None
    )
    if expected is None or len(arguments) != 3 + 2 * len(expected):
        raise ValueError("job arguments must dispatch a sanctioned RTB composition root")
    flags = tuple(arguments[index] for index in range(3, len(arguments), 2))
    values = tuple(arguments[index] for index in range(4, len(arguments), 2))
    if flags != expected or any(not value or value.startswith("--") for value in values):
        raise ValueError("job arguments do not match the closed composition-root grammar")
    candidate = values[0]
    if candidate in {".", ".."} or "/" in candidate or "\\" in candidate:
        raise ValueError("candidate id must be one contained path segment")
    path_indexes = (1, 2, 4, 7) if expected is _DRIVE_FLAGS else (1, 2, 3)
    if any(not Path(values[index]).is_absolute() for index in path_indexes):
        raise ValueError("job path arguments must be absolute")


def launch_job(db_path: Path, job_id: str, arguments: tuple[str, ...]) -> None:
    """Launch with shell disabled and persist its complete terminal outcome."""
    _validate(arguments)

    def run() -> None:
        conn = connect(db_path)
        repository = OperatorJobRepository(conn)
        process: subprocess.Popen[str] | None = None
        try:
            process = subprocess.Popen(
                list(arguments),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                shell=False,
            )
            identity = process_info(process.pid)
            if identity is None:
                if process.poll() is not None:
                    stdout, stderr = process.communicate()
                    repository.finish(
                        job_id, state="failed", exit_code=process.returncode,
                        stdout=stdout, stderr=stderr,
                        error="spawned process exited before its identity could be recorded",
                    )
                    return
                raise RuntimeError("spawned process identity could not be recorded")
            repository.mark_running(
                job_id,
                pid=process.pid,
                process_started_at_utc=identity.started_at_utc,
                executable=identity.executable_path,
                fingerprint=process_fingerprint(identity),
            )
            stdout, stderr = process.communicate()
            if process.returncode == 0:
                state = "succeeded"
            elif process.returncode == 5:
                state = "refused"
            else:
                state = "failed"
            repository.finish(
                job_id,
                state=state,
                exit_code=process.returncode,
                stdout=stdout,
                stderr=stderr,
                result_path=(
                    str(
                        Path(arguments[arguments.index("--dest") + 1])
                        / arguments[arguments.index("--candidate-id") + 1]
                    )
                    if state == "succeeded" and arguments[2] == "rtb.approved"
                    else None
                ),
            )
        except Exception as error:
            stdout = stderr = ""
            exit_code = None
            if process is not None:
                if process.poll() is None:
                    process.kill()
                stdout, stderr = process.communicate()
                exit_code = process.returncode
            repository.finish(
                job_id, state="failed", exit_code=exit_code,
                stdout=stdout, stderr=stderr, error=str(error)
            )
        finally:
            conn.close()

    threading.Thread(target=run, name=f"operator-job-{job_id}", daemon=True).start()


def reconcile_running_jobs(db_path: Path) -> None:
    """Mark unverifiable inherited work lost without signalling any process."""
    conn = connect(db_path)
    try:
        repository = OperatorJobRepository(conn)
        # A queued row has no process identity at all. If it survived until a
        # new API lifespan, the prior process crashed between create() and
        # mark_running(); it cannot ever make progress and must release the
        # partial unique index without inspecting or signalling any PID.
        for job in repository.queued():
            repository.mark_lost(job.id, error="queued job was abandoned before process identity")
        for job in repository.running():
            reconcile_job(repository, job.id)
    finally:
        conn.close()


def reconcile_job(repository: OperatorJobRepository, job_id: str) -> None:
    job = repository.get(job_id)
    if job.state != "running":
        return
    identity = process_info(job.pid) if job.pid is not None else None
    matches = (
        identity is not None
        and job.executable_path is not None
        and job.process_started_at_utc == identity.started_at_utc
        and same_executable(job.executable_path, identity.executable_path)
        and job.command_fingerprint == process_fingerprint(identity)
    )
    if not matches:
        repository.mark_lost(
            job.id, error="recorded process identity cannot be verified after restart"
        )


__all__ = ["launch_job", "reconcile_job", "reconcile_running_jobs"]
