"""Closed dispatcher and handle-owned supervision for operator jobs."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path

from rtb.operator_jobs.mutex import database_identity
from rtb.operator_jobs.progress import JOB_ID_ENV, JOB_OWNER_ENV
from rtb.operator_jobs.watchdog import (
    capture_stall_decision,
    ensure_environment_policy,
    is_stalled,
)
from rtb.owned_process import OwnedProcess, OwnedProcessLauncher
from rtb.process_inventory import ProcessInfo
from rtb.storage.db import connect
from rtb.storage.evidence import (
    PROFESSIONAL_EVIDENCE_KEY_ENV,
    load_professional_evidence_authority,
)
from rtb.storage.operator_jobs import (
    OperatorJob,
    OperatorJobProgressRepository,
    OperatorJobRepository,
)
from rtb.storage.operator_watchdog import OperatorWatchdogRepository
from rtb.telemetry import (
    DEFAULT_TELEMETRY_SINK,
    EventOutcome,
    MonotonicTimer,
    PipelineEvent,
    TelemetryReason,
    emit_safely,
)

_DRIVE_FLAGS = (
    "--candidate-id",
    "--db",
    "--registry",
    "--terminal-id",
    "--config",
    "--symbol",
    "--period",
    "--tick-pin-terminal-dir",
    "--oos-spend-confirmed",
)
_EXPORT_FLAGS = ("--candidate-id", "--db", "--dest", "--generation-root")
_STAGED_FLAGS = (
    "--candidate-id", "--dispatch-id", "--db", "--registry", "--terminal-id",
    "--config", "--symbol", "--period", "--tick-pin-terminal-dir",
    "--workspace-root", "--strategy-version", "--wall-clock-seconds",
)
_STAGED_TAIL = ("--authorize-execution", "--json", "--owned-worker")
_REGISTRY_LOCK = threading.RLock()
_REGISTRY_CHANGED = threading.Condition(_REGISTRY_LOCK)
_OWNED: dict[tuple[str, str], OwnedProcess] = {}
_LOCAL_ACTIVE: set[tuple[str, str]] = set()
_CLOSING_DATABASES: set[str] = set()


def _terminal_job_event(job: OperatorJob, duration_ms: int) -> PipelineEvent | None:
    outcomes = {
        "succeeded": (EventOutcome.COMPLETED, None),
        "refused": (EventOutcome.REFUSED, TelemetryReason.JOB_REFUSED),
        "failed": (EventOutcome.FAILED, TelemetryReason.JOB_FAILED),
        "lost": (EventOutcome.LOST, TelemetryReason.JOB_LOST),
    }
    classified = outcomes.get(job.state)
    if classified is None:
        return None
    outcome, reason = classified
    return PipelineEvent(
        campaign_id=job.campaign_public_id,
        candidate_id=job.candidate_public_id,
        job_id=job.id,
        stage=f"operator_job:{job.kind}",
        attempt=1,
        duration_ms=duration_ms,
        outcome=outcome,
        reason=reason,
    )


def _validate(arguments: tuple[str, ...]) -> None:
    if (
        len(arguments) < 3
        or not os.path.isabs(arguments[0])
        or os.path.normcase(arguments[0]) != os.path.normcase(os.path.realpath(arguments[0]))
        or os.path.normcase(arguments[0]) != os.path.normcase(os.path.realpath(sys.executable))
    ):
        raise ValueError("operator job must use the current Python executable")
    if arguments[1] != "-m":
        raise ValueError("operator job must launch a sanctioned module")
    module = arguments[2]
    flags = (_DRIVE_FLAGS if module == "rtb.orchestrator" else
             _EXPORT_FLAGS if module == "rtb.approved" else
             _STAGED_FLAGS if module == "rtb.orchestrator.staged_execution" else None)
    tail = _STAGED_TAIL if module == "rtb.orchestrator.staged_execution" else ()
    if flags is None or len(arguments) != 3 + len(flags) * 2 + len(tail):
        raise ValueError("operator job arguments do not match a sanctioned root")
    for offset, flag in enumerate(flags, start=0):
        index = 3 + offset * 2
        value = arguments[index + 1]
        if arguments[index] != flag or not value:
            raise ValueError("operator job arguments do not match the closed grammar")
        if "\x00" in value:
            raise ValueError("operator job argument contains NUL")
        if value.startswith("-"):
            raise ValueError("operator job values cannot look like options")
        if flag == "--oos-spend-confirmed" and value not in {"true", "false"}:
            raise ValueError("operator job confirmation must be canonical true or false")
        if flag == "--candidate-id" and (
            value in {".", ".."} or "/" in value or "\\" in value or ".." in value
        ):
            raise ValueError("candidate id is not a path")
        path_flags = {
            "--db",
            "--registry",
            "--config",
            "--tick-pin-terminal-dir",
            "--workspace-root",
            "--dest",
            "--generation-root",
        }
        if flag in path_flags and not Path(value).is_absolute():
            raise ValueError(f"{flag} requires an absolute path")
    if tail and arguments[-len(tail):] != tail:
        raise ValueError("operator job arguments do not match the closed grammar")


def _terminal_outcome(
    arguments: tuple[str, ...], exit_code: int | None, stdout: str = ""
) -> tuple[str, str | None]:
    module = arguments[2]
    if module == "rtb.orchestrator" and isinstance(stdout, str):
        # The launcher prints one JSON object.  Incidental process output must
        # retain the established exit-code classification.
        encoded = stdout.strip()
        try:
            document = (
                json.loads(encoded)
                if encoded.startswith("{") and encoded.endswith("}")
                else None
            )
        except (TypeError, ValueError):
            document = None
        if isinstance(document, dict) and document.get("exit_code") == exit_code:
            incident_id = document.get("divergence_incident_id")
            if (
                document.get("kind") == "OPERATOR_DECISION_REQUIRED"
                and exit_code == 0
                and isinstance(incident_id, int)
                and not isinstance(incident_id, bool)
                and incident_id > 0
            ):
                # The child is already complete.  Persist success for this owned
                # process while its candidate remains resumably paused.
                return "succeeded", None
            if (
                document.get("kind") == "REJECTED_BY_OPERATOR"
                and exit_code == 3
                and isinstance(incident_id, int)
                and not isinstance(incident_id, bool)
                and incident_id > 0
            ):
                return "refused", None
    refused_code = 5 if module in {
        "rtb.orchestrator", "rtb.orchestrator.staged_execution",
    } else 3
    state = "succeeded" if exit_code == 0 else "refused" if exit_code == refused_code else "failed"
    result_path = None
    if state == "succeeded" and module == "rtb.approved":
        result_path = str(
            Path(arguments[arguments.index("--dest") + 1])
            / arguments[arguments.index("--candidate-id") + 1]
        )
    return state, result_path


def _finish_communicated(
    repository: OperatorJobRepository,
    job_id: str,
    arguments: tuple[str, ...],
    owned: OwnedProcess,
    *,
    exit_code: int | None,
    stdout: str,
    stderr: str,
    original_error: Exception | None = None,
    lost_default: str = "owned Windows Job termination affected the process tree",
) -> None:
    if owned.termination_forces_lost:
        termination_error = owned.termination_diagnostic or lost_default
        error = f"{original_error}; {termination_error}" if original_error else termination_error
        repository.finish(
            job_id,
            state="lost",
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            error=error,
        )
        return
    if original_error is not None:
        repository.finish(
            job_id,
            state="failed",
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            error=str(original_error),
        )
        return
    state, result_path = _terminal_outcome(arguments, exit_code, stdout)
    repository.finish(
        job_id,
        state=state,
        exit_code=exit_code,
        stdout=stdout,
        stderr=stderr,
        result_path=result_path,
    )


def _key(db_path: Path, job_id: str) -> tuple[str, str]:
    return database_identity(db_path), job_id


def _deadline_watch(
    db_path: Path, job_id: str, owned: OwnedProcess, stop: threading.Event,
    expired: threading.Event, stalled: threading.Event | None = None, *, interval: float = 1.0,
) -> None:
    conn = connect(db_path)
    try:
        repository = OperatorJobRepository(conn)
        progress_repository = OperatorJobProgressRepository(conn)
        watchdog_repository = OperatorWatchdogRepository(conn)
        policy = watchdog_repository.policy(job_id)
        while not stop.wait(interval):
            job = repository.get(job_id)
            if job.state != "running":
                return
            now = datetime.now(UTC)
            if job.deadline_at_utc is not None and now >= datetime.fromisoformat(
                job.deadline_at_utc[:-1] + "+00:00"
            ):
                expired.set()
                owned.request_termination()
                return
            progress = progress_repository.latest(job_id)
            if is_stalled(progress, policy, now=now):
                try:
                    assert progress is not None and policy is not None
                    terminate = capture_stall_decision(
                        job=job, owned=owned, progress=progress, policy=policy,
                        progress_repository=progress_repository,
                        watchdog_repository=watchdog_repository, wait=stop.wait,
                    )
                except Exception as error:
                    repository.record_active_error(
                        job_id, error=f"progress watchdog disarmed: {error}"
                    )
                    policy = None
                else:
                    if terminate:
                        if stalled is not None:
                            stalled.set()
                        owned.request_termination()
                        return
            try:
                repository.heartbeat(job_id)
            except sqlite3.Error:
                continue
    finally:
        conn.close()


def start_accepting_jobs(db_path: Path) -> None:
    """Open one database lifecycle after its API mutex has been acquired."""
    prefix = database_identity(db_path)
    with _REGISTRY_CHANGED:
        if any(key[0] == prefix for key in _LOCAL_ACTIVE) or any(
            key[0] == prefix for key in _OWNED
        ):
            raise RuntimeError("operator supervisor still owns work for this database")
        _CLOSING_DATABASES.discard(prefix)
        _REGISTRY_CHANGED.notify_all()


def launch_job(db_path: Path, job_id: str, arguments: tuple[str, ...]) -> None:
    """Launch asynchronously after validating the exact composition-root grammar."""
    _validate(arguments)
    if (
        arguments[2] in {"rtb.orchestrator", "rtb.orchestrator.staged_execution"}
        and os.environ.get(PROFESSIONAL_EVIDENCE_KEY_ENV) is not None
    ):
        load_professional_evidence_authority(required=True)
        child_environment = dict(os.environ)
    else:
        authority_name = PROFESSIONAL_EVIDENCE_KEY_ENV.casefold()
        child_environment = {
            name: value
            for name, value in os.environ.items()
            if name.casefold() != authority_name
        }
    key = _key(db_path, job_id)
    with _REGISTRY_CHANGED:
        if key[0] in _CLOSING_DATABASES:
            raise RuntimeError("operator supervisor is closing this database")
        _LOCAL_ACTIVE.add(key)
        _REGISTRY_CHANGED.notify_all()

    def run() -> None:
        timer = MonotonicTimer()
        conn = None
        repository: OperatorJobRepository | None = None
        owned: OwnedProcess | None = None
        registered = False
        try:
            conn = connect(db_path)
            repository = OperatorJobRepository(conn)
            job = repository.get(job_id)
            watchdog_policy = ensure_environment_policy(
                OperatorWatchdogRepository(conn), job_id
            )
            if job.owner_kind != "windows-job" or not job.owner_name:
                raise RuntimeError("queued operator job has no Windows ownership identity")
            environment = dict(child_environment)
            environment[JOB_ID_ENV] = job.id
            environment[JOB_OWNER_ENV] = job.owner_name
            owned = OwnedProcessLauncher().start(
                job.owner_name, arguments, environment=environment
            )
            metadata = owned.metadata
            repository.mark_running(
                job_id,
                pid=metadata.pid,
                process_started_at_utc=metadata.started_at_utc,
                executable=metadata.executable_path,
                fingerprint=metadata.fingerprint,
            )
            stop_watch = threading.Event()
            expired = threading.Event()
            stalled = threading.Event()
            watch = None
            if job.deadline_at_utc is not None or (
                watchdog_policy is not None and arguments[2] != "rtb.approved"
            ):
                watch = threading.Thread(
                    target=lambda: _deadline_watch(
                        db_path, job_id, owned, stop_watch, expired, stalled,
                    ),
                    name=f"operator-job-deadline-{job_id}",
                )
            with _REGISTRY_CHANGED:
                _OWNED[key] = owned
                registered = True
                _REGISTRY_CHANGED.notify_all()
                closing = key[0] in _CLOSING_DATABASES
                if not closing:
                    # Resume and the closing transition share the lifecycle
                    # lock: shutdown can never overtake this admission point.
                    owned.resume()
                    if watch is not None:
                        watch.start()
            if closing:
                owned.terminate_tree()
                exit_code, stdout, stderr = owned.communicate_tree()
                _finish_communicated(
                    repository,
                    job_id,
                    arguments,
                    owned,
                    exit_code=exit_code,
                    stdout=stdout,
                    stderr=stderr,
                    lost_default="API shutdown closed the owned Windows Job",
                )
                return
            try:
                exit_code, stdout, stderr = owned.communicate_tree()
            finally:
                stop_watch.set()
                if watch is not None and watch.ident is not None:
                    watch.join()
            if expired.is_set() or stalled.is_set():
                repository.finish(
                    job_id, state="failed", exit_code=exit_code, stdout=stdout,
                    stderr=stderr, error=(
                        "durable operator-job wall-clock deadline expired"
                        if expired.is_set()
                        else "operator-job completed-work watchdog terminated a stalled tree"
                    ),
                )
            else:
                _finish_communicated(
                    repository, job_id, arguments, owned, exit_code=exit_code,
                    stdout=stdout, stderr=stderr,
                    lost_default="API shutdown closed the owned Windows Job",
                )
        except Exception as error:
            if repository is None:
                return
            if repository.get(job_id).state not in {"queued", "running"}:
                return
            with _REGISTRY_CHANGED:
                closing = key[0] in _CLOSING_DATABASES
            if owned is None:
                if closing:
                    repository.mark_lost(
                        job_id, error="API shutdown closed admission before ownership"
                    )
                else:
                    repository.finish(
                        job_id,
                        state="failed",
                        exit_code=None,
                        stdout="",
                        stderr="",
                        error=str(error),
                    )
            else:
                try:
                    owned.terminate_tree()
                    exit_code, stdout, stderr = owned.communicate_tree()
                except Exception as termination_error:
                    repository.record_active_error(
                        job_id,
                        error=f"{error}; owned tree remains locked: {termination_error}",
                    )
                else:
                    _finish_communicated(
                        repository,
                        job_id,
                        arguments,
                        owned,
                        exit_code=exit_code,
                        stdout=stdout,
                        stderr=stderr,
                        original_error=error,
                        lost_default=(
                            "API shutdown closed the owned Windows Job"
                            if closing
                            else "owned tree cleanup affected the process tree"
                        ),
                    )
        finally:
            with _REGISTRY_CHANGED:
                _LOCAL_ACTIVE.discard(key)
                if registered:
                    _OWNED.pop(key, None)
                _REGISTRY_CHANGED.notify_all()
            try:
                if owned is not None:
                    owned.close()
            finally:
                if conn is not None:
                    if repository is not None:
                        try:
                            event = _terminal_job_event(
                                repository.get(job_id), timer.elapsed_ms()
                            )
                        except Exception:  # noqa: BLE001 - telemetry cannot affect cleanup
                            event = None
                        if event is not None:
                            emit_safely(DEFAULT_TELEMETRY_SINK, event)
                    conn.close()

    try:
        threading.Thread(target=run, name=f"operator-job-{job_id}", daemon=True).start()
    except Exception:
        with _REGISTRY_CHANGED:
            _LOCAL_ACTIVE.discard(key)
            _REGISTRY_CHANGED.notify_all()
        raise


def reconcile_running_jobs(db_path: Path) -> None:
    """Reconcile persisted owner names without discovering or signalling a PID."""
    conn = connect(db_path)
    try:
        repository = OperatorJobRepository(conn)
        launcher: OwnedProcessLauncher | None = None
        for job in repository.active():
            if job.owner_kind == "legacy-unowned":
                repository.record_active_error(
                    job.id, error="legacy job requires explicit offline recovery"
                )
                continue
            if not job.owner_name:
                repository.record_active_error(job.id, error="active job has no owner name")
                continue
            launcher = launcher or OwnedProcessLauncher()
            _reconcile_owned_job(
                repository, job, launcher,
                absent_error=(
                    "persisted owner is absent after restart; kill-on-close ended its tree"
                ),
            )
    finally:
        conn.close()


def reconcile_job(repository: OperatorJobRepository, job_id: str) -> None:
    """Compatibility helper used by GET: owner absence is the only restart proof."""
    job = repository.get(job_id)
    if job.state not in {"queued", "running"}:
        return
    if job.owner_kind != "windows-job" or not job.owner_name:
        repository.record_active_error(job.id, error="job has no verifiable owned process tree")
        return
    row = repository.conn.execute("PRAGMA database_list").fetchone()
    database = Path(str(row[2])).resolve() if row and row[2] else Path(":memory:")
    with _REGISTRY_CHANGED:
        if _key(database, job.id) in _LOCAL_ACTIVE:
            return
    _reconcile_owned_job(
        repository, job, OwnedProcessLauncher(),
        absent_error="persisted owner is absent; kill-on-close ended its tree",
    )


def _reconcile_owned_job(
    repository: OperatorJobRepository,
    job: OperatorJob,
    launcher: OwnedProcessLauncher,
    *,
    absent_error: str,
) -> None:
    if not job.owner_name or not launcher.owner_exists(job.owner_name):
        repository.mark_lost(job.id, error=absent_error)
        return
    expired = job.deadline_at_utc is not None and datetime.now(UTC) >= datetime.fromisoformat(
        job.deadline_at_utc[:-1] + "+00:00"
    )
    if not expired:
        repository.record_active_error(
            job.id, error="persisted owner is still active; exclusivity remains locked"
        )
        return
    if (
        job.pid is None or not job.executable_path or not job.process_started_at_utc
        or not job.command_fingerprint
    ):
        repository.record_active_error(
            job.id, error="expired owner lacks authenticated root process identity"
        )
        return
    expected = ProcessInfo(
        job.pid, job.executable_path, subprocess.list2cmdline(job.arguments),
        job.process_started_at_utc,
    )
    try:
        terminated = launcher.terminate_authenticated_owner(
            job.owner_name, expected=expected,
            expected_fingerprint=job.command_fingerprint, exit_code=0x40000001,
        )
    except RuntimeError as error:
        repository.record_active_error(
            job.id, error=f"expired owner could not be authenticated: {error}"
        )
        return
    if not terminated:
        repository.mark_lost(job.id, error=absent_error)
        return
    repository.finish(
        job.id, state="failed", exit_code=0x40000001, stdout="", stderr="",
        error="durable operator-job wall-clock deadline expired after restart",
    )


def shutdown_owned_jobs(db_path: Path) -> None:
    """Close admission and wait until no local launch can register or resume."""
    prefix = database_identity(db_path)
    signalled: set[tuple[str, str]] = set()
    with _REGISTRY_CHANGED:
        _CLOSING_DATABASES.add(prefix)
        _REGISTRY_CHANGED.notify_all()
    while True:
        with _REGISTRY_CHANGED:
            local = {key for key in _LOCAL_ACTIVE if key[0] == prefix}
            selected = [
                (key, owned)
                for key, owned in _OWNED.items()
                if key[0] == prefix and key not in signalled
            ]
            if not local and not selected:
                return
        for key, owned in selected:
            owned.request_termination()
            signalled.add(key)
            if key not in local:
                # Compatibility for an owner registered without a worker (and
                # a useful crash-test seam): shutdown owns terminalization.
                try:
                    exit_code, stdout, stderr = owned.communicate_tree()
                except Exception as error:
                    conn = connect(db_path)
                    try:
                        OperatorJobRepository(conn).record_active_error(
                            key[1], error=f"shutdown could not verify owned termination: {error}"
                        )
                    finally:
                        conn.close()
                    continue
                conn = connect(db_path)
                try:
                    repository = OperatorJobRepository(conn)
                    job = repository.get(key[1])
                    if job.state in {"queued", "running"}:
                        _finish_communicated(
                            repository,
                            job.id,
                            job.arguments,
                            owned,
                            exit_code=exit_code,
                            stdout=stdout,
                            stderr=stderr,
                            lost_default="API shutdown closed the owned Windows Job",
                        )
                finally:
                    conn.close()
                owned.close()
                with _REGISTRY_CHANGED:
                    _OWNED.pop(key, None)
                    _REGISTRY_CHANGED.notify_all()
        with _REGISTRY_CHANGED:
            if any(key[0] == prefix for key in _LOCAL_ACTIVE) or any(
                key[0] == prefix for key in _OWNED
            ):
                _REGISTRY_CHANGED.wait(timeout=0.05)


__all__ = [
    "_terminal_outcome",
    "_validate",
    "launch_job",
    "reconcile_job",
    "reconcile_running_jobs",
    "shutdown_owned_jobs",
    "start_accepting_jobs",
]
