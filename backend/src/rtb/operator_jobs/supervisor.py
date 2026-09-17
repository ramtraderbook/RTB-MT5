"""Closed dispatcher and handle-owned supervision for operator jobs."""

from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from rtb.operator_jobs.diagnostics import record_event, record_exception
from rtb.operator_jobs.mutex import database_identity
from rtb.operator_jobs.progress import JOB_ID_ENV, JOB_OWNER_ENV
from rtb.operator_jobs.watchdog import (
    capture_stall_decision,
    ensure_environment_policy,
    is_stalled,
)
from rtb.owned_process import JobAccounting, OwnedProcess, OwnedProcessLauncher, TerminationEvidence
from rtb.storage.db import connect
from rtb.storage.evidence import (
    PROFESSIONAL_EVIDENCE_KEY_ENV,
    load_professional_evidence_authority,
)
from rtb.storage.operator_jobs import (
    OperatorJob,
    OperatorJobProgressRepository,
    OperatorJobRepository,
    TreeEndAuthoritySource,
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
    "--profile-sha256",
    "--symbol",
    "--period",
    "--tick-pin-terminal-dir",
    "--oos-spend-confirmed",
)
_DRIVE_GRAMMARS = (
    _DRIVE_FLAGS,
    (*_DRIVE_FLAGS, "--workspace-root"),
    (*_DRIVE_FLAGS, "--mission-id"),
    (*_DRIVE_FLAGS, "--workspace-root", "--mission-id"),
)
_EXPORT_FLAGS = ("--candidate-id", "--db", "--dest", "--generation-root")
_STAGED_FLAGS = (
    "--candidate-id", "--dispatch-id", "--db", "--registry", "--terminal-id",
    "--config", "--profile-sha256", "--symbol", "--period", "--tick-pin-terminal-dir",
    "--workspace-root", "--strategy-version", "--wall-clock-seconds",
)
_STAGED_TAIL = ("--authorize-execution", "--json", "--owned-worker")
_REGISTRY_LOCK = threading.RLock()
_REGISTRY_CHANGED = threading.Condition(_REGISTRY_LOCK)
_OWNED: dict[tuple[str, str], OwnedProcess] = {}
_LOCAL_ACTIVE: set[tuple[str, str]] = set()
_CLOSING_DATABASES: set[str] = set()
# A compact operator-facing summary: enough for a qualified exception and useful
# context, while keeping the existing stdout/stderr capture budget unchanged.
_OPERATOR_JOB_ERROR_MAX_CODEPOINTS = 512
_PYTHON_EXCEPTION_LINE = re.compile(
    r"^(?:[A-Za-z_]\w*\.)*(?:[A-Za-z_]\w*(?:Error|Exception|Warning)|"
    r"AssertionError|KeyboardInterrupt|SystemExit|StopIteration|GeneratorExit|"
    r"BaseException(?:Group)?|ExceptionGroup)(?:\s*\([^)]*\))?(?::\s*.*)?$"
)


def _error_from_stderr(stderr: str | None) -> str | None:
    """Return the final Python exception line, capped at 512 Unicode code points.

    The 512-code-point cap keeps the existing operator-job error projection
    concise while retaining an exception type and useful message context.
    Truncation happens before a whitespace-delimited word and uses Python
    ``str`` indexing, so it neither splits a Unicode code point nor a word.
    """
    if not isinstance(stderr, str):
        return None
    recognized = [line.strip() for line in stderr.splitlines()
                  if _PYTHON_EXCEPTION_LINE.fullmatch(line.strip())]
    if not recognized:
        return None
    error = recognized[-1]
    if len(error) <= _OPERATOR_JOB_ERROR_MAX_CODEPOINTS:
        return error
    prefix = error[:_OPERATOR_JOB_ERROR_MAX_CODEPOINTS - 1]
    boundary = max((index for index, char in enumerate(prefix) if char.isspace()), default=-1)
    if boundary <= 0:
        return "…"
    return f"{prefix[:boundary].rstrip()}…"


class DetachedOwnerLauncher:
    """Start an independent owner and wait only for durable admission."""
    poll_interval = 0.05
    handoff_timeout = 5.0

    def __init__(self, *, popen=None, monotonic=time.monotonic, sleep=time.sleep) -> None:
        self._popen = popen or subprocess.Popen
        self._monotonic, self._sleep = monotonic, sleep

    def handoff(self, db_path: Path, job_id: str, handoff_token: str) -> None:
        database = str(Path(db_path).resolve())
        flags = 0 if os.name != "nt" else (
                subprocess.DETACHED_PROCESS
                | subprocess.CREATE_NEW_PROCESS_GROUP
                | subprocess.CREATE_BREAKAWAY_FROM_JOB
            )
        child = self._popen(
                [
                    sys.executable, "-m", "rtb.api", "--own-operator-job", job_id,
                    "--owner-handoff-token", handoff_token, "--db", database,
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                shell=False,
                creationflags=flags,
            )
        deadline = self._monotonic() + self.handoff_timeout
        while self._monotonic() < deadline:
            conn = connect(db_path)
            try:
                repository = OperatorJobRepository(conn)
                state = repository.get(job_id).state
                handed_off = repository.has_owner_handoff(job_id)
            finally:
                conn.close()
            if handed_off or state == "running" or state in {
                "succeeded", "refused", "failed", "lost",
            }:
                return
            if child.poll() is not None:
                self._fail_queued(
                    db_path,
                    job_id,
                    child.returncode,
                    "detached owner exited before admission",
                )
                raise RuntimeError("detached owner exited before acknowledging job admission")
            self._sleep(self.poll_interval)
        if self._fail_queued(
            db_path, job_id, None, "detached owner handoff timed out before admission"
        ):
            raise RuntimeError("detached owner handoff timed out before admission")
        # The owner can admit exactly as the requester reaches its deadline.
        # Re-read after the conditional terminal transition: running and every
        # terminal state prove that this requester did not fail queued authority.
        conn = connect(db_path)
        try:
            repository = OperatorJobRepository(conn)
            state = repository.get(job_id).state
            handed_off = repository.has_owner_handoff(job_id)
        finally:
            conn.close()
        if handed_off or state == "running" or state in {
            "succeeded", "refused", "failed", "lost",
        }:
            return
        raise RuntimeError("detached owner handoff timed out before admission")

    @staticmethod
    def _fail_queued(db_path: Path, job_id: str, exit_code: int | None, error: str) -> bool:
        """Fail only an exactly queued row and report whether this call did so."""
        conn = connect(db_path)
        try:
            repository = OperatorJobRepository(conn)
            cursor = conn.execute(
                "UPDATE operator_jobs SET state='failed',exit_code=?,stdout='',stderr='',error=?,"
                "finished_at_utc=? WHERE id=? AND state='queued' AND NOT EXISTS "
                "(SELECT 1 FROM operator_job_owner_handoffs h "
                "WHERE h.operator_job_id=operator_jobs.id)",
                (exit_code, error, datetime.now(UTC).isoformat().replace("+00:00", "Z"), job_id),
            )
            if cursor.rowcount != 1:
                conn.rollback()
                return False
            conn.commit()
            repository.emit_terminal_notification(job_id)
            return True
        finally:
            conn.close()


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
    drive_flags = next(
        (
            flags
            for flags in _DRIVE_GRAMMARS
            if len(arguments) == 3 + len(flags) * 2
            and all(arguments[3 + offset * 2] == flag for offset, flag in enumerate(flags))
        ),
        None,
    )
    flags = (drive_flags if module == "rtb.orchestrator" else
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
    if getattr(owned, "termination_forces_lost", False):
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
        error=_error_from_stderr(stderr) if state == "failed" else None,
        result_path=result_path,
    )


def _persist_controlled_termination(
    repository: OperatorJobRepository, watchdog_repository: OperatorWatchdogRepository,
    progress_repository: OperatorJobProgressRepository, job: OperatorJob, owned: OwnedProcess,
    *, cause: str, initiated_at_utc: str,
) -> None:
    """Write immutable causality evidence before the terminal job transition."""
    accounting = getattr(owned, "final_accounting", None)
    if accounting is None:
        accounting = owned.accounting() if hasattr(owned, "accounting") else JobAccounting(0, 0)
    evidence = getattr(owned, "termination_evidence", None) or TerminationEvidence.INDETERMINATE
    progress = progress_repository.latest(job.id)
    event = watchdog_repository.latest_event(job.id) if cause == "watchdog" else None
    watchdog_repository.append_termination(
        job_id=job.id, cause=cause, owner_name=getattr(owned, "owner_name", job.owner_name),
        root_pid=owned.metadata.pid,
        termination_evidence=evidence.value, total_processes=accounting.total_processes,
        active_processes=accounting.active_processes,
        observation_diagnostic=getattr(owned, "ownership_diagnostic", None),
        initiated_at_utc=initiated_at_utc,
        progress_sequence=progress.sequence if progress else None,
        activity_id=progress.activity_id if progress else None,
        phase=progress.phase if progress else None,
        watchdog_event=event,
    )


def _key(db_path: Path, job_id: str) -> tuple[str, str]:
    return database_identity(db_path), job_id


@dataclass(slots=True)
class _TerminationRequest:
    cause: str | None = None
    initiated_at_utc: str | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def record(self, cause: str, initiated_at_utc: str) -> None:
        with self._lock:
            if self.cause is None:
                self.cause, self.initiated_at_utc = cause, initiated_at_utc

    def snapshot(self) -> tuple[str | None, str | None]:
        with self._lock:
            return self.cause, self.initiated_at_utc


def _deadline_watch(
    db_path: Path, job_id: str, owned: OwnedProcess, stop: threading.Event,
    expired: threading.Event, stalled: threading.Event | None = None,
    termination: _TerminationRequest | None = None, *, interval: float = 1.0,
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
                if termination is not None:
                    termination.record(
                        "absolute_deadline", now.isoformat().replace("+00:00", "Z")
                    )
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
                        if termination is not None:
                            termination.record(
                                "watchdog", datetime.now(UTC).isoformat().replace("+00:00", "Z")
                            )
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


def run_owned_job(
    db_path: Path, job_id: str, handoff_token: str, arguments: tuple[str, ...] | None = None,
) -> None:
    """Synchronously own a persisted job in the detached owner process."""
    key = _key(db_path, job_id)
    timer = MonotonicTimer()
    conn = None
    repository: OperatorJobRepository | None = None
    owned: OwnedProcess | None = None
    registered = False
    try:
        conn = connect(db_path)
        repository = OperatorJobRepository(conn)
        job = repository.get(job_id)
        persisted_arguments = tuple(job.arguments)
        _validate(persisted_arguments)
        if arguments is not None and tuple(arguments) != persisted_arguments:
            raise ValueError("operator job arguments differ from persisted authority")
        arguments = persisted_arguments
        # This short, committed acknowledgement is the owner admission point.
        # A late owner that loses to the requester's queued failure creates no
        # Windows Job Object or suspended payload.
        if not repository.acknowledge_owner_handoff(job_id, handoff_token):
            return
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
        watchdog_policy = ensure_environment_policy(
            OperatorWatchdogRepository(conn), job_id
        )
        # A requester-side handoff timeout can terminalize the queued row while
        # this detached owner is starting.  Do not create a suspended payload
        # for anything but the still-queued durable authority.
        if repository.get(job_id).state != "queued":
            raise RuntimeError(f"operator job {job_id!r} is no longer queued")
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
        termination = _TerminationRequest()
        watch = None
        if job.deadline_at_utc is not None or (
            watchdog_policy is not None and arguments[2] != "rtb.approved"
        ):
            watch = threading.Thread(
                target=lambda: _deadline_watch(
                    db_path, job_id, owned, stop_watch, expired, stalled, termination,
                ),
                name=f"operator-job-deadline-{job_id}",
            )
        with _REGISTRY_CHANGED:
            _OWNED[key] = owned
            registered = True
            _REGISTRY_CHANGED.notify_all()
        owned.resume()
        if watch is not None:
            watch.start()
        try:
            exit_code, stdout, stderr = owned.communicate_tree()
        finally:
            stop_watch.set()
            if watch is not None and watch.ident is not None:
                watch.join()
        if (expired.is_set() or stalled.is_set()) and not getattr(
                owned, "termination_forces_lost", False,
            ):
            repository.finish(
                job_id, state="failed", exit_code=exit_code, stdout=stdout, stderr=stderr,
                error=(
                    "durable operator-job wall-clock deadline expired"
                    if expired.is_set()
                    else "operator-job completed-work watchdog terminated a stalled tree"
                ),
            )
        elif expired.is_set() or stalled.is_set():
            cause, initiated_at_utc = termination.snapshot()
            cause = cause or ("absolute_deadline" if expired.is_set() else "watchdog")
            initiated_at_utc = initiated_at_utc or (
                datetime.now(UTC).isoformat().replace("+00:00", "Z")
            )
            _persist_controlled_termination(
                repository, OperatorWatchdogRepository(conn), OperatorJobProgressRepository(conn),
                job, owned, cause=cause, initiated_at_utc=initiated_at_utc,
            )
            _finish_communicated(
                repository, job_id, arguments, owned, exit_code=exit_code,
                stdout=stdout, stderr=stderr,
                lost_default=(
                    "absolute-deadline controlled termination affected the owned tree"
                    if cause == "absolute_deadline" else
                    "watchdog controlled termination affected the owned tree"
                ),
            )
        else:
            _finish_communicated(
                repository, job_id, arguments, owned, exit_code=exit_code,
                stdout=stdout, stderr=stderr,
                lost_default="owned process termination affected the tree",
            )
    except Exception as error:
        record_exception(db_path, job_id, "owner_exception", error)
        if repository is None:
            return
        if repository.get(job_id).state not in {"queued", "running"}:
            return
        if owned is None:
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
                owner_failure_initiated_at = datetime.now(UTC).isoformat().replace("+00:00", "Z")
                owned.terminate_tree()
                exit_code, stdout, stderr = owned.communicate_tree()
            except Exception as termination_error:
                repository.record_active_error(
                    job_id,
                    error=f"{error}; owned tree remains locked: {termination_error}",
                )
            else:
                _persist_controlled_termination(
                    repository, OperatorWatchdogRepository(conn),
                    OperatorJobProgressRepository(conn), job, owned,
                        cause="owner_failure", initiated_at_utc=owner_failure_initiated_at,
                )
                _finish_communicated(
                    repository,
                    job_id,
                    arguments,
                    owned,
                    exit_code=exit_code,
                    stdout=stdout,
                    stderr=stderr,
                    original_error=error,
                    lost_default="owned tree cleanup affected the process tree",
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

def launch_job(db_path: Path, job_id: str, arguments: tuple[str, ...]) -> None:
    """Validate and hand a queued job to an independent owner process."""
    _validate(arguments)
    key = _key(db_path, job_id)
    with _REGISTRY_CHANGED:
        if key[0] in _CLOSING_DATABASES:
            raise RuntimeError("operator supervisor is closing this database")
        _LOCAL_ACTIVE.add(key)
        _REGISTRY_CHANGED.notify_all()
    try:
        DetachedOwnerLauncher().handoff(db_path, job_id, secrets.token_hex(32))
    finally:
        with _REGISTRY_CHANGED:
            _LOCAL_ACTIVE.discard(key)
            _REGISTRY_CHANGED.notify_all()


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
                authority_source=TreeEndAuthoritySource.RESTART_RECONCILE,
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
            authority_source=TreeEndAuthoritySource.RECONCILE,
    )


def _reconcile_owned_job(
    repository: OperatorJobRepository,
    job: OperatorJob,
    launcher: OwnedProcessLauncher,
    *,
    absent_error: str,
        authority_source: TreeEndAuthoritySource,
) -> None:
    """Reconciliation observes the named Job only; it never signals a PID."""
    if not job.owner_name or not launcher.owner_exists(job.owner_name):
        row = repository.conn.execute("PRAGMA database_list").fetchone()
        record_event(Path(str(row[2])) if row and row[2] else Path(":memory:"), job.id,
                     "owner_absent_on_reconcile")
        if job.kind == "drive":
            repository.mark_lost_with_tree_end_authority(job.id, source=authority_source)
        else:
            repository.mark_lost(job.id, error=absent_error)
        return
    repository.record_active_error(
        job.id, error="persisted owner is still active; exclusivity remains locked"
    )


def shutdown_owned_jobs(db_path: Path) -> None:
    """Close requester admission and wait only for in-progress handoffs."""
    prefix = database_identity(db_path)
    with _REGISTRY_CHANGED:
        _CLOSING_DATABASES.add(prefix)
        while any(key[0] == prefix for key in _LOCAL_ACTIVE):
            _REGISTRY_CHANGED.wait(timeout=0.05)


__all__ = [
    "_terminal_outcome",
    "_validate",
    "DetachedOwnerLauncher",
    "launch_job",
    "run_owned_job",
    "reconcile_job",
    "reconcile_running_jobs",
    "shutdown_owned_jobs",
    "start_accepting_jobs",
]
