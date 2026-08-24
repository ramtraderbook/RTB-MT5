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
        config="C:/repo/config/pipeline.json", symbol=symbol, period="H1",
        tick_pin_terminal_dir="C:/MT5/Research-01", strategy_version=1,
        wall_clock_seconds=60.0, workspace_root=None, idempotency_key=None,
    )


@pytest.mark.parametrize("symbol", ["EURUSD", "USDJPY"])
def test_supervisor_accepts_only_closed_staged_worker_grammar(symbol: str) -> None:
    arguments = staged_execution._worker_arguments(_args(symbol))
    supervisor._validate(arguments)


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


def test_deadline_watch_heartbeats_then_terminates_only_owned_tree(tmp_path) -> None:
    path = tmp_path / "jobs.db"
    conn = sqlite3.connect(path)
    schema.apply_migrations(conn)
    repository = OperatorJobRepository(conn)
    future = repository.create(
        kind="staged_execution", candidate_public_id="candidate",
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
    args = _args()
    arguments = staged_execution._worker_arguments(args)
    deadline = (datetime.now(UTC) + timedelta(seconds=0.1)).isoformat()
    deadline = deadline.replace("+00:00", "Z")
    terminated = threading.Event()
    class Owned:
        metadata = OwnedProcessMetadata(77, "2026-08-24T00:00:00Z", sys.executable,
                                        subprocess.list2cmdline(arguments))
        def request_termination(self):
            terminated.set()
        def close(self):
            pass


@pytest.mark.parametrize(("mode", "expected_state"), [
    ("absent", "lost"), ("nonexpired", "running"), ("vanished", "lost"),
    ("expired", "failed"), ("foreign", "running"),
])
def test_restart_reconciliation_authenticates_expired_owned_tree_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, expected_state: str,
) -> None:
    path = tmp_path / f"restart-{mode}.db"
    conn = sqlite3.connect(path)
    schema.apply_migrations(conn)
    arguments = (sys.executable, "-m", "worker", "--symbol", "USDJPY")
    repository = OperatorJobRepository(conn)
    job = repository.create(
        kind="staged_execution", candidate_public_id="candidate",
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
    assert bool(terminated) is (mode == "expired")
    if mode == "foreign":
        assert persisted.error and "could not be authenticated" in persisted.error
