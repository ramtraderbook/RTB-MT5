from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from rtb.operator_jobs import supervisor
from rtb.orchestrator import staged_execution
from rtb.owned_process import OwnedProcessMetadata
from rtb.process_inventory import ProcessInfo, process_fingerprint
from rtb.storage import schema
from rtb.storage.operator_jobs import OperatorJobRepository


def _args(symbol: str = "EURUSD") -> SimpleNamespace:
    return SimpleNamespace(
        candidate_id="candidate", dispatch_id="d" * 64, db="C:/repo/research.db",
        registry="C:/repo/config/terminals.yaml", terminal_id="research_01",
        config="C:/repo/config/pipeline.json", profile_sha256="a" * 64,
        symbol=symbol, period="H1",
        tick_pin_terminal_dir="C:/MT5/Research-01", strategy_version=1,
        wall_clock_seconds=60.0, workspace_root=None, idempotency_key=None,
    )


@pytest.mark.parametrize("symbol", ["EURUSD", "USDJPY"])
def test_supervisor_accepts_only_closed_staged_worker_grammar(symbol: str) -> None:
    arguments = staged_execution._worker_arguments(_args(symbol))
    supervisor._validate(arguments)
    with pytest.raises(ValueError, match="closed grammar"):
        supervisor._validate((*arguments[:-1], "--foreign"))


def test_supervised_worker_requires_exact_persisted_process_identity(monkeypatch) -> None:
    args = _args()
    arguments = staged_execution._worker_arguments(args)
    started = "2026-08-24T00:00:00Z"
    fingerprint = process_fingerprint(ProcessInfo(
        os.getpid(), os.path.realpath(sys.executable),
        subprocess.list2cmdline(arguments), started,
    ))
    job = SimpleNamespace(
        id="job", kind="staged_execution", state="running", owner_name="Global\\job",
        pid=os.getpid(), executable_path=sys.executable, command_fingerprint=fingerprint,
        process_started_at_utc=started, arguments=arguments,
    )
    monkeypatch.setenv(supervisor.JOB_ID_ENV, "job")
    monkeypatch.setenv(supervisor.JOB_OWNER_ENV, "Global\\job")
    monkeypatch.setattr(
        "rtb.operator_jobs.staged.OperatorJobRepository",
        lambda _conn: SimpleNamespace(get=lambda _job_id: job),
    )
    assert staged_execution._require_supervised_binding(object(), args) == "job"
    job.pid += 1
    with pytest.raises(staged_execution.StagedExecutionRefusal, match="foreign"):
        staged_execution._require_supervised_binding(object(), args)


def test_divergence_pause_and_operator_rejection_have_stable_supervisor_outcomes() -> None:
    arguments = (sys.executable, "-m", "rtb.orchestrator")
    pause = '{"kind":"OPERATOR_DECISION_REQUIRED","exit_code":0,"divergence_incident_id":17}'
    rejected = '{"kind":"REJECTED_BY_OPERATOR","exit_code":3,"divergence_incident_id":17}'

    assert supervisor._terminal_outcome(arguments, 0, pause) == ("succeeded", None)
    assert supervisor._terminal_outcome(arguments, 3, rejected) == ("refused", None)


def test_error_from_stderr_preserves_the_final_python_exception_line() -> None:
    stderr = """Traceback (most recent call last):
  File \"worker.py\", line 7, in <module>
    raise ValueError(\"first\")
ValueError: first
Traceback (most recent call last):
  File \"worker.py\", line 11, in <module>
    raise RuntimeError(\"final failure\")
RuntimeError: final failure
"""

    assert supervisor._error_from_stderr(stderr) == "RuntimeError: final failure"


@pytest.mark.parametrize("stderr", ["ordinary diagnostic output\n", None])
def test_error_from_stderr_returns_none_without_a_python_exception(stderr: str | None) -> None:
    assert supervisor._error_from_stderr(stderr) is None


def test_error_from_stderr_limits_multibyte_messages_at_a_word_boundary() -> None:
    stderr = "ValueError: " + "mañana " * 200

    error = supervisor._error_from_stderr(stderr)

    assert error is not None
    assert len(error) <= supervisor._OPERATOR_JOB_ERROR_MAX_CODEPOINTS
    assert error.endswith("…")
    assert error.removesuffix("…").endswith("mañana")


@pytest.mark.parametrize(("exit_code", "stderr", "expected_error"), [
    (
        1, "Traceback (most recent call last):\nRuntimeError: worker failed\n",
        "RuntimeError: worker failed",
    ),
    (1, "ordinary diagnostic output\n", None),
    (1, "", None),
    (0, "Traceback (most recent call last):\nRuntimeError: worker failed\n", None),
])
def test_finish_communicated_persists_error_only_for_failed_jobs(
    tmp_path: Path, exit_code: int, stderr: str, expected_error: str | None,
) -> None:
    conn = sqlite3.connect(tmp_path / "jobs.db")
    schema.apply_migrations(conn)
    repository = OperatorJobRepository(conn)
    job = repository.create(
        kind="drive", candidate_public_id="candidate", campaign_public_id="campaign",
        terminal_id="research_01", arguments=(sys.executable, "-m", "rtb.orchestrator"),
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    repository.mark_running(
        job.id, pid=1, process_started_at_utc="2026-01-01T00:00:00Z",
        executable=sys.executable, fingerprint="f" * 64,
    )

    supervisor._finish_communicated(
        repository, job.id, (sys.executable, "-m", "rtb.orchestrator"),
        SimpleNamespace(termination_forces_lost=False), exit_code=exit_code,
        stdout="", stderr=stderr,
    )

    persisted = repository.get(job.id)
    conn.close()
    assert persisted.state == ("failed" if exit_code else "succeeded")
    assert persisted.error == expected_error


@pytest.mark.parametrize("kind", ["drive", "staged_execution"])
def test_deadline_watch_heartbeats_then_terminates_only_owned_tree(tmp_path, kind: str) -> None:
    path = tmp_path / "jobs.db"
    conn = sqlite3.connect(path)
    schema.apply_migrations(conn)
    repository = OperatorJobRepository(conn)
    future = repository.create(
        kind=kind, candidate_public_id="candidate",
        campaign_public_id="campaign", terminal_id="research_01", arguments=("worker",),
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    repository.mark_running(
        future.id, pid=9, process_started_at_utc="2026-01-01T00:00:00Z",
        executable="python.exe", fingerprint="f" * 64,
    )
    conn.close()
    unrelated = {"alive": True}

    class Owned:
        terminated = False

        def request_termination(self):
            self.terminated = True

    owned = Owned()
    stop = threading.Event()
    expired = threading.Event()
    thread = threading.Thread(
        target=supervisor._deadline_watch,
        args=(path, future.id, owned, stop, expired), kwargs={"interval": 0.01},
    )
    thread.start()
    time.sleep(0.04)
    stop.set()
    thread.join(1)
    check = sqlite3.connect(path)
    heartbeat = OperatorJobRepository(check).get(future.id).heartbeat_at_utc
    check.close()
    assert heartbeat is not None and owned.terminated is False

    conn = sqlite3.connect(path)
    conn.execute("DROP TRIGGER operator_jobs_deadline_immutable")
    conn.execute(
        "UPDATE operator_jobs SET deadline_at_utc='2000-01-01T00:00:00Z' WHERE id=?",
        (future.id,),
    )
    conn.commit()
    conn.close()
    supervisor._deadline_watch(path, future.id, owned, threading.Event(), expired, interval=0)
    assert expired.is_set() and owned.terminated is True
    assert unrelated == {"alive": True}


def test_launch_persists_binding_before_resume_and_deadline_finishes_failed(
    tmp_path, monkeypatch,
) -> None:
    path = tmp_path / "supervised.db"
    conn = sqlite3.connect(path)
    schema.apply_migrations(conn)
    args = _args()
    args.db = str(path.resolve())
    arguments = staged_execution._worker_arguments(args)
    deadline = (datetime.now(UTC) + timedelta(seconds=0.1)).isoformat()
    deadline = deadline.replace("+00:00", "Z")
    repository = OperatorJobRepository(conn)
    job = repository.create(
        kind="staged_execution", candidate_public_id="candidate",
        campaign_public_id="campaign", terminal_id="research_01", arguments=arguments,
        deadline_at_utc=deadline,
    )
    conn.close()
    terminated = threading.Event()
    closed = threading.Event()

    class Owned:
        metadata = OwnedProcessMetadata(77, "2026-08-24T00:00:00Z", sys.executable,
                                        subprocess.list2cmdline(arguments))

        def resume(self):
            check = sqlite3.connect(path)
            persisted = OperatorJobRepository(check).get(job.id)
            check.close()
            assert persisted.state == "running" and persisted.pid == 77
            assert persisted.heartbeat_at_utc is not None

        def request_termination(self):
            terminated.set()

        def communicate_tree(self, **_kwargs):
            assert terminated.wait(2)
            return 0x525442, "", ""

        def close(self):
            closed.set()

    class Launcher:
        def start(self, owner, argv, *, environment):
            assert owner == job.owner_name and argv == arguments
            assert environment[supervisor.JOB_ID_ENV] == job.id
            assert environment[supervisor.JOB_OWNER_ENV] == job.owner_name
            return Owned()

    class DetachedLauncher:
        def handoff(self, db_path, job_id, handoff_token):
            supervisor.run_owned_job(db_path, job_id, handoff_token)

    monkeypatch.setattr(supervisor, "DetachedOwnerLauncher", DetachedLauncher)
    monkeypatch.setattr(supervisor, "OwnedProcessLauncher", Launcher)
    monkeypatch.setattr(
        supervisor, "_deadline_watch",
        lambda _db, _job, value, _stop, expired, *_args, **_kwargs: (
            value.request_termination(), expired.set()
        ),
    )
    monkeypatch.delenv("RTB_PROFESSIONAL_EVIDENCE_KEY", raising=False)

    supervisor.launch_job(Path(path), job.id, arguments)
    assert closed.wait(3)
    check = sqlite3.connect(path)
    finished = OperatorJobRepository(check).get(job.id)
    check.close()
    assert finished.state == "failed"
    assert finished.error == "durable operator-job wall-clock deadline expired"


@pytest.mark.parametrize("kind", ["drive", "staged_execution"])
@pytest.mark.parametrize(("mode", "expected_state"), [
    ("absent", "lost"), ("nonexpired", "running"), ("vanished", "running"),
    ("expired", "running"), ("foreign", "running"),
])
def test_restart_reconciliation_authenticates_expired_owned_tree_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, mode: str, expected_state: str,
) -> None:
    path = tmp_path / f"restart-{mode}.db"
    conn = sqlite3.connect(path)
    schema.apply_migrations(conn)
    arguments = (sys.executable, "-m", "worker", "--symbol", "USDJPY")
    repository = OperatorJobRepository(conn)
    job = repository.create(
        kind=kind, candidate_public_id="candidate",
        campaign_public_id="campaign", terminal_id="research_01",
        arguments=arguments, deadline_at_utc="2099-01-01T00:00:00Z",
    )
    started = "2026-08-24T00:00:00Z"
    identity = ProcessInfo(
        77, sys.executable, subprocess.list2cmdline(arguments), started,
    )
    repository.mark_running(
        job.id, pid=identity.pid, process_started_at_utc=started,
        executable=identity.executable_path,
        fingerprint=process_fingerprint(identity),
    )
    if mode in {"expired", "foreign", "vanished"}:
        conn.execute("DROP TRIGGER operator_jobs_deadline_immutable")
        conn.execute(
            "UPDATE operator_jobs SET deadline_at_utc='2000-01-01T00:00:00Z' WHERE id=?",
            (job.id,),
        )
        conn.commit()
    conn.close()
    terminated: list[tuple[str, int]] = []

    class Launcher:
        def owner_exists(self, _owner):
            return mode != "absent"

        def terminate_authenticated_owner(
            self, owner, *, expected, expected_fingerprint, exit_code,
        ):
            assert (expected, expected_fingerprint) == (identity, process_fingerprint(identity))
            if mode == "foreign":
                raise RuntimeError("persisted root PID identity is foreign")
            if mode == "vanished":
                return False
            terminated.append((owner, exit_code))
            return True

    monkeypatch.setattr(supervisor, "OwnedProcessLauncher", Launcher)

    supervisor.reconcile_running_jobs(path)

    check = sqlite3.connect(path)
    persisted = OperatorJobRepository(check).get(job.id)
    check.close()
    assert persisted.state == expected_state
    assert not terminated
    if mode == "foreign":
        assert persisted.error and "still active" in persisted.error


def test_detached_owner_launcher_uses_hidden_api_root_and_waits_for_running(tmp_path: Path) -> None:
    path = tmp_path / "handoff.db"
    conn = sqlite3.connect(path)
    schema.apply_migrations(conn)
    job = OperatorJobRepository(conn).create(
        kind="drive", candidate_public_id="candidate", campaign_public_id="campaign",
        terminal_id="research_01", arguments=(sys.executable, "-m", "rtb.orchestrator"),
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    conn.close()
    calls: list[tuple[list[str], dict]] = []

    class Child:
        returncode = None

        def poll(self):
            return None

    def popen(command, **kwargs):
        calls.append((command, kwargs))
        return Child()

    def admit(_seconds):
        check = sqlite3.connect(path)
        try:
            OperatorJobRepository(check).mark_running(
                job.id, pid=1, process_started_at_utc="2026-01-01T00:00:00Z",
                executable=sys.executable, fingerprint="f" * 64,
            )
        finally:
            check.close()

    launcher = supervisor.DetachedOwnerLauncher(
        popen=popen,
        monotonic=iter((0, 0, 1)).__next__,
        sleep=admit,
    )
    launcher.handoff(path, job.id, "a" * 64)

    command, kwargs = calls[0]
    assert command == [
        sys.executable, "-m", "rtb.api", "--own-operator-job", job.id,
        "--owner-handoff-token", "a" * 64, "--db", str(path.resolve()),
    ]
    assert kwargs == {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True, "shell": False,
        "creationflags": (
            subprocess.DETACHED_PROCESS
            | subprocess.CREATE_NEW_PROCESS_GROUP
            | subprocess.CREATE_BREAKAWAY_FROM_JOB
        ),
    }


def test_detached_handoff_returns_when_owner_admits_at_deadline_boundary(tmp_path: Path) -> None:
    path = tmp_path / "handoff-boundary.db"
    conn = sqlite3.connect(path)
    schema.apply_migrations(conn)
    job = OperatorJobRepository(conn).create(
        kind="drive", candidate_public_id="candidate", campaign_public_id="campaign",
        terminal_id="research_01", arguments=(sys.executable, "-m", "rtb.orchestrator"),
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    conn.close()

    class Child:
        def poll(self):
            return None

    def admit_at_boundary(_seconds: float) -> None:
        check = sqlite3.connect(path)
        try:
            OperatorJobRepository(check).mark_running(
                job.id, pid=1, process_started_at_utc="2026-01-01T00:00:00Z",
                executable=sys.executable, fingerprint="f" * 64,
            )
        finally:
            check.close()

    launcher = supervisor.DetachedOwnerLauncher(
        popen=lambda *_args, **_kwargs: Child(),
        monotonic=iter((0, 4.9, 5)).__next__,
        sleep=admit_at_boundary,
    )

    launcher.handoff(path, job.id, "a" * 64)

    check = sqlite3.connect(path)
    try:
        assert OperatorJobRepository(check).get(job.id).state == "running"
    finally:
        check.close()


def test_handoff_authority_wins_requester_timeout_without_starting_payload(tmp_path: Path) -> None:
    path = tmp_path / "handoff-authority.db"
    conn = sqlite3.connect(path)
    schema.apply_migrations(conn)
    job = OperatorJobRepository(conn).create(
        kind="drive", candidate_public_id="candidate", campaign_public_id="campaign",
        terminal_id="research_01", arguments=(sys.executable, "-m", "rtb.orchestrator"),
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    repository = OperatorJobRepository(conn)
    assert repository.acknowledge_owner_handoff(job.id, "a" * 64)
    assert not supervisor.DetachedOwnerLauncher._fail_queued(path, job.id, None, "timeout")
    assert repository.get(job.id).state == "queued"
    assert repository.has_owner_handoff(job.id)
    conn.close()


def test_late_owner_loses_timeout_before_payload_creation(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "handoff-timeout.db"
    conn = sqlite3.connect(path)
    schema.apply_migrations(conn)
    job = OperatorJobRepository(conn).create(
        kind="drive", candidate_public_id="candidate", campaign_public_id="campaign",
        terminal_id="research_01", arguments=(sys.executable, "-m", "rtb.orchestrator"),
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    conn.close()
    assert supervisor.DetachedOwnerLauncher._fail_queued(path, job.id, None, "timeout")
    started: list[bool] = []
    monkeypatch.setattr(
        supervisor, "OwnedProcessLauncher", lambda: type(
            "Launcher", (), {"start": lambda *_args, **_kwargs: started.append(True)}
        )(),
    )
    supervisor.run_owned_job(path, job.id, "a" * 64)
    assert started == []
