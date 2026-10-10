from __future__ import annotations

import io
import json
import sqlite3
import threading
import time
from collections import deque
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from rtb.operator_jobs import watchdog
from rtb.owned_process import (
    JobAccounting,
    JobMessage,
    OwnedProcess,
    OwnedProcessMetadata,
)
from rtb.process_inventory import ProcessInfo
from rtb.storage.operator_jobs import (
    OperatorJobProgress,
    OperatorJobProgressRepository,
    OperatorJobRepository,
)
from rtb.storage.operator_watchdog import OperatorWatchdogPolicy, OperatorWatchdogRepository
from rtb.storage.schema import apply_migrations


def _policy() -> OperatorWatchdogPolicy:
    return OperatorWatchdogPolicy(
        "job", 21_600, 300, 30, "environment", "2026-08-26T10:00:00Z"
    )


def test_mt5_progress_is_coarse_only_and_never_uses_an_unsafe_short_stall() -> None:
    """MT5 activity is not progress; its watchdog threshold derives from the deadline."""
    now = datetime(2026, 8, 26, 12, 30, tzinfo=UTC)
    policy = OperatorWatchdogPolicy(
        "job", 60, 300, 30, "admission", "2026-08-26T10:00:00Z",
        capability="coarse_only", deadline_at_utc="2026-08-26T18:00:00Z",
    )
    progress = OperatorJobProgress(
        "job", 1, "attempt:mt5", "MT5_EXECUTION", 0, None, "tester_runs",
        "2026-08-26T12:29:00Z",
    )

    assert watchdog.is_stalled(progress, policy, now=now)


def test_incident_mt5_idle_while_python_progresses_would_not_be_terminated() -> None:
    now = datetime(2026, 8, 26, 12, 30, tzinfo=UTC)
    completed_mt5 = OperatorJobProgress(
        "job", 2, "attempt:mt5", "MT5_EXECUTION", 1, 1, "tester_runs",
        (now - timedelta(hours=2)).isoformat().replace("+00:00", "Z"),
    )
    assert not watchdog.is_stalled(completed_mt5, _policy(), now=now)
    python_started = now - timedelta(hours=2)
    for sequence, elapsed in enumerate(range(0, 2 * 60 * 60, 11), start=3):
        checkpoint = python_started + timedelta(seconds=elapsed)
        latest_python_block = OperatorJobProgress(
            "job", sequence, "attempt:attestation", "INDEPENDENT_TICK_EVIDENCE",
            (sequence - 2) * 500_000, None, "canonical_ticks",
            checkpoint.isoformat().replace("+00:00", "Z"),
        )
        assert not watchdog.is_stalled(
            latest_python_block, _policy(),
            now=checkpoint + timedelta(seconds=22.97),
        )
    assert not watchdog.is_stalled(None, _policy(), now=now)
    assert not watchdog.is_stalled(
        OperatorJobProgress(
            "job", 712, "attempt:unknown", "UNKNOWN", 0, None, "units",
            "2026-08-26T10:00:00Z",
        ),
        _policy(), now=now,
    )
    assert watchdog.is_stalled(
        OperatorJobProgress(
            "job", 713, "attempt:stalled", "INDEPENDENT_TICK_EVIDENCE",
            500_000, None, "canonical_ticks",
            (now - timedelta(seconds=300)).isoformat().replace("+00:00", "Z"),
        ),
        _policy(), now=now,
    )


def _running_job(conn: sqlite3.Connection, root: Path):
    jobs = OperatorJobRepository(conn)
    job = jobs.create(
        kind="drive", candidate_public_id="candidate", campaign_public_id="campaign",
        terminal_id="terminal",
        arguments=("python", "--tick-pin-terminal-dir", str(root)),
        deadline_at_utc="2099-01-01T00:00:00Z",
    )
    jobs.mark_running(
        job.id, pid=123, process_started_at_utc="2026-08-26T10:00:00Z",
        executable="python.exe", fingerprint="f" * 64,
    )
    progress = OperatorJobProgressRepository(conn)
    progress.append(
        job.id, activity_id="attempt:read", phase="INDEPENDENT_TICK_EVIDENCE",
        completed_units=0, total_units=None, unit="canonical_ticks",
        at_utc="2026-08-26T09:59:00Z",
    )
    current = progress.append(
        job.id, activity_id="attempt:read", phase="INDEPENDENT_TICK_EVIDENCE",
        completed_units=500_000, total_units=None, unit="canonical_ticks",
        at_utc="2026-08-26T10:00:00Z",
    )
    return jobs.get(job.id), current, progress


_FAKE_ROOT_PROCESS = ProcessInfo(
    pid=123, executable_path="python.exe", command_line="owned-process-root",
    started_at_utc="2026-08-26T10:00:00Z", parent_pid=0,
)
_FAKE_PROCESS_TREE_EVIDENCE = [{
    "pid": 123, "parent_pid": 0, "executable": "python.exe",
    "started_at_utc": "2026-08-26T10:00:00Z",
}]


@pytest.fixture
def process_tree_seam(monkeypatch) -> list[int]:
    """Supply deterministic process-tree evidence instead of live OS inventory.

    `capture_stall_decision` reads the module-global `process_tree_info(job.pid)`,
    which shells out to a `Get-CimInstance Win32_Process` snapshot of the WHOLE
    machine — measured at ~0.8 s per call here, against a 1 s join budget in the
    concurrency test. That function returns only the requested root PID and its
    current descendants, so what the unit test paid for was the machine-wide
    INVENTORY CALL and what the persisted evidence held was the selected rows
    only (empty, for this absent fake PID). Patching the module-global the caller
    resolves replaces that live call with rows the decision evidence must then
    contain.
    """
    calls: list[int] = []

    def _tree(root_pid: int) -> tuple[ProcessInfo, ...]:
        calls.append(root_pid)
        return (_FAKE_ROOT_PROCESS,) if root_pid == _FAKE_ROOT_PROCESS.pid else ()

    monkeypatch.setattr(watchdog, "process_tree_info", _tree)
    return calls


def test_stall_evidence_is_persisted_and_read_back_before_kill_authority(
    tmp_path: Path, process_tree_seam: list[int],
) -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    job, current, progress = _running_job(conn, tmp_path)
    repository = OperatorWatchdogRepository(conn)
    policy = repository.ensure_policy(
        job.id, mt5_stall_seconds=3600, tick_stall_seconds=60, sample_seconds=0.01,
    )

    class Owned:
        calls = 0

        def accounting(self):
            self.calls += 1
            return JobAccounting(2, 2, self.calls * 10, self.calls * 5)

    may_kill = watchdog.capture_stall_decision(
        job=job, owned=Owned(), progress=current, policy=policy,
        progress_repository=progress, watchdog_repository=repository,
        wait=lambda _seconds: False,
    )

    event = repository.latest_event(job.id)
    assert may_kill is True
    assert event is not None and event.decision == "TERMINATE_REQUESTED"
    assert '"capability":"segmented_independent_ticks"' in event.evidence_json
    assert "cpu_samples" in event.evidence_json
    assert "process_tree" in event.evidence_json
    assert "log_tails" in event.evidence_json
    assert process_tree_seam == [123]
    assert json.loads(event.evidence_json)["process_tree"] == _FAKE_PROCESS_TREE_EVIDENCE


def test_watchdog_can_sample_while_communicate_tree_waits(
    tmp_path: Path, process_tree_seam: list[int],
) -> None:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    apply_migrations(conn)
    job, current, progress = _running_job(conn, tmp_path)
    repository = OperatorWatchdogRepository(conn)
    policy = repository.ensure_policy(
        job.id, mt5_stall_seconds=3600, tick_stall_seconds=60, sample_seconds=0.01,
    )

    class WaitingAdapter:
        def __init__(self) -> None:
            self.messages = deque([JobMessage("new", 123)])
            self.polling = threading.Event()
            self.allow_exit = threading.Event()
            self.concurrent_adapter_calls: list[str] = []
            self._adapter_call = threading.Lock()

        def next_job_message(self, _port, _key, _timeout):
            if not self._adapter_call.acquire(blocking=False):
                self.concurrent_adapter_calls.append("message")
                return None
            try:
                if self.messages:
                    return self.messages.popleft()
                self.polling.set()
                time.sleep(0.002)
                return None
            finally:
                self._adapter_call.release()

        def job_accounting(self, _job):
            if not self._adapter_call.acquire(blocking=False):
                self.concurrent_adapter_calls.append("accounting")
                return JobAccounting(1, 1)
            try:
                active = 0 if self.allow_exit.is_set() else 1
                return JobAccounting(1, active, 10, 5)
            finally:
                self._adapter_call.release()

        def process_exit_code(self, _process):
            return 0 if self.allow_exit.is_set() else None

    adapter = WaitingAdapter()
    owned = OwnedProcess(
        adapter=adapter, owner_name="Global\\owner", job="job", completion_port="port",
        completion_key=7, process="process", thread="thread",
        metadata=OwnedProcessMetadata(123, "now", "python", "command"),
        stdout_file=io.BytesIO(), stderr_file=io.BytesIO(), termination_token=0x40001234,
    )
    owned._resumed = True
    communication = threading.Thread(target=owned.communicate_tree, daemon=True)
    communication.start()
    assert adapter.polling.wait(1)

    sampled: list[bool] = []
    sampler = threading.Thread(
        target=lambda: sampled.append(watchdog.capture_stall_decision(
            job=job, owned=owned, progress=current, policy=policy,
            progress_repository=progress, watchdog_repository=repository,
            wait=lambda _seconds: False,
        )),
        daemon=True,
    )
    sampler.start()
    try:
        sampler.join(1)
        assert not sampler.is_alive()
        assert sampled == [True]
        assert adapter.concurrent_adapter_calls == []
        assert process_tree_seam == [123]
        event = repository.latest_event(job.id)
        assert event is not None and event.decision == "TERMINATE_REQUESTED"
        assert json.loads(event.evidence_json)["process_tree"] == _FAKE_PROCESS_TREE_EVIDENCE
    finally:
        adapter.allow_exit.set()
        communication.join(1)
        sampler.join(1)
    assert not communication.is_alive()


def test_progress_during_evidence_sampling_disarms_termination(
    tmp_path: Path, process_tree_seam: list[int],
) -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    job, current, progress = _running_job(conn, tmp_path)
    repository = OperatorWatchdogRepository(conn)
    policy = repository.ensure_policy(
        job.id, mt5_stall_seconds=3600, tick_stall_seconds=60, sample_seconds=0.01,
    )

    def wait(_seconds: float) -> bool:
        progress.append(
            job.id, activity_id=current.activity_id, phase=current.phase,
            completed_units=1_000_000, total_units=None, unit=current.unit,
        )
        return False

    class Owned:
        def accounting(self):
            return JobAccounting(2, 2, 10, 5)

    assert not watchdog.capture_stall_decision(
        job=job, owned=Owned(), progress=current, policy=policy,
        progress_repository=progress, watchdog_repository=repository, wait=wait,
    )
    assert process_tree_seam == [123]
    assert repository.latest_event(job.id).decision == "DISARMED_PROGRESS_RESUMED"
