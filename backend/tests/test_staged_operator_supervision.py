from __future__ import annotations

import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from rtb.operator_jobs import supervisor
from rtb.process_inventory import ProcessInfo, process_fingerprint
from rtb.storage import schema
from rtb.storage.operator_jobs import OperatorJobRepository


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
