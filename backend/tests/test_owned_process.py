from __future__ import annotations

import io
import json
import sys
import threading
import time
from collections import deque
from uuid import uuid4

import pytest

from rtb.owned_process import (
    JobAccounting,
    JobMessage,
    OwnedProcess,
    OwnedProcessLauncher,
    OwnedProcessMetadata,
    TerminationEvidence,
    _PyWin32Adapter,
    snapshot_spawn_origin,
)
from rtb.process_inventory import ProcessInfo, process_fingerprint


class Adapter:
    def __init__(
        self,
        *,
        messages: list[JobMessage] | None = None,
        codes: dict[str, int | None] | None = None,
        accounting: JobAccounting | None = None,
        terminate_effect: str | None = None,
        open_failure: bool = False,
    ) -> None:
        self.messages = deque(
            messages
            if messages is not None
            else [JobMessage("new", 1), JobMessage("exit", 1), JobMessage("empty", None)]
        )
        self.codes = codes or {"process": 0}
        self.accounting = accounting or JobAccounting(1, 0)
        self.terminate_effect = terminate_effect
        self.open_failure = open_failure
        self.events: list[str] = []
        self.environment = None
        self.waiting = threading.Event()

    def create_job(self, _name):
        self.events.append("create-job")
        return "job"

    def create_completion_port(self):
        self.events.append("create-port")
        return "port"

    def associate_completion_port(self, _job, _port, _key):
        self.events.append("associate")

    def create_suspended(self, _argv, *, environment=None):
        self.environment = environment
        self.events.append("create-suspended")
        return "process", "thread", 1, io.BytesIO(b"out"), io.BytesIO(b"err")

    def assign(self, _job, _process):
        self.events.append("assign")

    def resume(self, _thread):
        self.events.append("resume")

    def next_job_message(self, _port, _key, _timeout):
        self.events.append("message")
        if self.messages:
            return self.messages.popleft()
        self.waiting.set()
        time.sleep(0.001)
        return None

    def open_observation_process(self, pid, _job):
        self.events.append(f"open-{pid}")
        return None if self.open_failure else f"child-{pid}"

    def process_exit_code(self, handle):
        self.events.append(f"code-{handle}")
        return self.codes.get(handle)

    def wait_for_input_idle(self, handle, timeout_ms):
        self.events.append(f"input-idle-{handle}-{timeout_ms}")
        return True

    def job_accounting(self, _job):
        self.events.append("accounting")
        if self.terminate_effect is not None and "terminate" not in self.events:
            return JobAccounting(self.accounting.total_processes, 1)
        return self.accounting

    def terminate_job(self, _job, exit_code):
        self.events.append("terminate")
        if self.terminate_effect == "root":
            self.codes["process"] = exit_code
            self.messages.extend([JobMessage("exit", 1), JobMessage("empty", None)])
        elif self.terminate_effect == "root-no-empty":
            self.codes["process"] = exit_code
            self.messages.append(JobMessage("exit", 1))
        elif self.terminate_effect == "child":
            self.codes["child-2"] = exit_code
            self.messages.extend([JobMessage("exit", 2), JobMessage("empty", None)])
        elif self.terminate_effect == "none":
            self.messages.append(JobMessage("empty", None))

    def terminate_process(self, _process, _exit_code):
        self.events.append("terminate-process")

    def close_handle(self, handle):
        self.events.append(f"close-{handle}")

    def owner_exists(self, _name):
        return False

    def terminate_named_job(self, name, pid, exit_code):
        self.events.append(f"terminate-named:{name}:{pid}:{exit_code}")
        return True


def _owned(adapter: Adapter) -> OwnedProcess:
    return OwnedProcess(
        adapter=adapter,
        owner_name="Global\\owner",
        job="job",
        completion_port="port",
        completion_key=7,
        process="process",
        thread="thread",
        metadata=OwnedProcessMetadata(1, "now", "python", "command"),
        stdout_file=io.BytesIO(b"out"),
        stderr_file=io.BytesIO(b"err"),
        termination_token=0x40001234,
    )


def test_authenticated_pid_membership_comes_only_from_the_owned_job_stream() -> None:
    owned = _owned(Adapter(messages=[JobMessage("new", 1), JobMessage("new", 2)]))

    assert owned.authenticates_pid(1)
    assert not owned.authenticates_pid(2)
    owned.resume()
    owned.poll_tree()

    assert owned.authenticates_pid(2)
    assert not owned.authenticates_pid(9999)


def test_input_idle_wait_uses_only_authenticated_retained_process_handle() -> None:
    adapter = Adapter(messages=[JobMessage("new", 1), JobMessage("new", 2)],
                      codes={"process": None, "child-2": None})
    owned = _owned(adapter)
    owned.resume()
    owned.poll_tree()
    assert owned.wait_for_input_idle(2, 250)
    assert "input-idle-child-2-250" in adapter.events
    with pytest.raises(RuntimeError, match="not authenticated"):
        owned.wait_for_input_idle(9999, 250)


def test_win32_input_idle_classifies_timeout_and_failure() -> None:
    adapter = object.__new__(_PyWin32Adapter)
    adapter._wait_for_input_idle = lambda _handle, _timeout: 258
    assert not adapter.wait_for_input_idle(1, 250)
    adapter._wait_for_input_idle = lambda _handle, _timeout: 0xFFFFFFFF
    with pytest.raises(OSError, match="WaitForInputIdle failed"):
        adapter.wait_for_input_idle(1, 250)


def test_only_completed_process_owner_can_seal_its_spawn_artifacts(tmp_path) -> None:
    journal, report = tmp_path / "journal.log", tmp_path / "report.htm"
    journal.write_bytes(b"before")
    report.write_bytes(b"report")
    owned = _owned(Adapter())
    origin = snapshot_spawn_origin(
        owner_name=owned.owner_name, metadata=owned.metadata,
        terminal_data_dir=tmp_path, lease_sha256="a" * 64,
        journal_path=journal, report_path=report,
    )
    journal.write_bytes(b"before\nafter")
    with pytest.raises(RuntimeError, match="completed"):
        owned.seal_artifacts(origin, journal_path=journal, report_path=report)
    owned._completed = True
    evidence = owned.seal_artifacts(origin, journal_path=journal, report_path=report)
    assert evidence.origin_sha256 == origin.canonical_sha256()


def test_owner_seal_rejects_foreign_origin_and_journal_rewrite(tmp_path) -> None:
    journal, report = tmp_path / "journal.log", tmp_path / "report.htm"
    journal.write_bytes(b"before")
    report.write_bytes(b"report")
    owned = _owned(Adapter())
    owned._completed = True
    origin = snapshot_spawn_origin(
        owner_name="Global\\foreign", metadata=owned.metadata,
        terminal_data_dir=tmp_path, lease_sha256="a" * 64,
        journal_path=journal, report_path=report,
    )
    with pytest.raises(ValueError, match="owner"):
        owned.seal_artifacts(origin, journal_path=journal, report_path=report)
    own_origin = snapshot_spawn_origin(
        owner_name=owned.owner_name, metadata=owned.metadata,
        terminal_data_dir=tmp_path, lease_sha256="a" * 64,
        journal_path=journal, report_path=report,
    )
    journal.write_bytes(b"rewrite")
    with pytest.raises(ValueError, match="rewritten"):
        owned.seal_artifacts(own_origin, journal_path=journal, report_path=report)


def test_empty_before_shutdown_preserves_natural_outcome() -> None:
    adapter = Adapter(messages=[JobMessage("new", 1), JobMessage("empty", None)])
    owned = _owned(adapter)
    owned._resumed = True
    owned.request_termination()

    assert owned.communicate_tree() == (0, "out", "err")
    assert owned.termination_evidence is TerminationEvidence.NOT_INVOKED_NATURAL
    assert "terminate" not in adapter.events


def test_normal_execution_is_not_bounded_by_tree_timeout() -> None:
    adapter = Adapter(messages=[])
    owned = _owned(adapter)
    owned._resumed = True
    result: list[tuple[int, str, str]] = []
    worker = threading.Thread(
        target=lambda: result.append(owned.communicate_tree(tree_timeout=0.01))
    )
    worker.start()

    assert adapter.waiting.wait(5)
    time.sleep(0.05)
    adapter.messages.extend(
        [JobMessage("new", 1), JobMessage("exit", 1), JobMessage("empty", None)]
    )
    worker.join(5)

    assert not worker.is_alive()
    assert result == [(0, "out", "err")]
    assert owned.termination_evidence is TerminationEvidence.NOT_INVOKED_NATURAL


def test_owned_tester_runtime_timeout_terminates_only_its_job_without_sealing(tmp_path) -> None:
    from rtb.tester.process import OwnedProcessRunner

    adapter = Adapter(messages=[JobMessage("new", 1)], codes={"process": None},
                      terminate_effect="root")
    owned = _owned(adapter)
    journal, report = tmp_path / "journal", tmp_path / "report.htm"
    journal.write_bytes(b"before")
    report.write_bytes(b"partial")
    origin = snapshot_spawn_origin(
        owner_name=owned.owner_name, metadata=owned.metadata,
        terminal_data_dir=tmp_path, lease_sha256="a" * 64,
        journal_path=journal, report_path=report,
    )

    class Launcher:
        def start_attested(self, *_args, **_kwargs):
            return owned, origin

    runner = OwnedProcessRunner(
        owner_name=owned.owner_name, terminal_data_dir=tmp_path, lease_sha256="a" * 64,
        journal_path=journal, report_path=report, launcher=Launcher(),
        runtime_timeout_seconds=0.02,
    )
    results = []
    worker = threading.Thread(
        target=lambda: results.append(runner.run(("fake",), cwd=tmp_path, timeout=0.02)),
        daemon=True,
    )
    worker.start()
    worker.join(0.5)
    if worker.is_alive():
        owned.request_termination()  # Release the fake on the unfixed implementation.
        worker.join(1)
        pytest.fail("normal owned execution did not time out")
    assert len(results) == 1 and results[0].timed_out and results[0].exit_code is None
    assert adapter.events.count("terminate") == 1
    assert owned.termination_evidence is TerminationEvidence.INVOKED_AFFECTED
    assert runner.origin is None and runner.artifact_evidence is None
    assert runner.owned_composite_sha256 is None


@pytest.mark.parametrize(
    ("phase", "growth", "expected"),
    [("unknown", False, "authorized_total_deadline"),
     ("exception", False, "authorized_total_deadline"),
     ("lost_authority", False, "authorized_total_deadline"),
     ("calculation", True, "authorized_total_deadline"),
     ("finalization", False, "possible_report_finalization_stall"),
     ("finalization", True, "authorized_total_deadline")],
)
def test_progress_policy_drives_real_owned_loop(tmp_path, monkeypatch, phase, growth, expected):
    from types import SimpleNamespace

    from rtb.tester.process import OwnedProcessRunner

    clock = [0.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)
    adapter = Adapter(messages=[JobMessage("new", 1)], codes={"process": None},
                      terminate_effect="root")
    original_poll = adapter.next_job_message

    def poll(port, key, timeout):
        clock[0] += 100 if timeout and not owned.termination_requested else 0
        return original_poll(port, key, timeout)

    adapter.next_job_message = poll
    owned = _owned(adapter)
    journal, report = tmp_path / "journal", tmp_path / "report.htm"
    journal.write_bytes(b"old")
    report.write_bytes(b"partial")
    origin = snapshot_spawn_origin(owner_name=owned.owner_name, metadata=owned.metadata,
                                  terminal_data_dir=tmp_path, lease_sha256="a" * 64,
                                  journal_path=journal, report_path=report)

    class Launcher:
        def start_attested(self, *_args, **_kwargs):
            assert observer.begun
            return owned, origin

    class Observer:
        begun = False
        count = 0

        def begin(self):
            self.begun = True

        def sample(self):
            self.count += 1
            if phase == "exception":
                raise OSError("unreadable")
            actual = 'finalization' if phase == 'lost_authority' and self.count == 1 else phase
            return SimpleNamespace(phase=actual, token=self.count if growth else 0,
                                   inactivity_authority=actual == "finalization")

    observer = Observer()
    runner = OwnedProcessRunner(owner_name=owned.owner_name, terminal_data_dir=tmp_path,
        lease_sha256="a" * 64, journal_path=journal, report_path=report,
        launcher=Launcher(), progress_observer=observer, inactivity_timeout_seconds=900,
        runtime_deadline=2000)
    result = runner.run(("fake",), cwd=tmp_path, timeout=30)
    assert result.timed_out and result.exit_code is None
    assert runner.stop_reason == expected
    assert clock[0] >= 900
    assert adapter.events.count("terminate") == 1
    assert owned.termination_evidence is TerminationEvidence.INVOKED_AFFECTED
    assert runner.artifact_evidence is None and runner.origin is None


def test_actual_utf16_observer_stops_frozen_report_in_owned_loop(tmp_path, monkeypatch):
    from rtb.tester.process import OwnedProcessRunner
    from rtb.tester.progress import ProgressObserver

    clock = [0.0]
    monkeypatch.setattr(time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(time, 'sleep', lambda _seconds: None)
    adapter = Adapter(messages=[JobMessage('new', 1)], codes={'process': None},
                      terminate_effect='root')
    owned = _owned(adapter)
    journal, report = tmp_path / 'agent.log', tmp_path / 'report.htm'
    origin = snapshot_spawn_origin(owner_name=owned.owner_name, metadata=owned.metadata,
        terminal_data_dir=tmp_path, lease_sha256='a' * 64, journal_path=journal,
        report_path=report)
    expert = chr(92).join(('Experts', 'run.ex5'))
    start = (f'CS\t0\t13:41:26.554\tTester\tXAUUSD,M15: testing of {expert} '
             'from 2022.01.01 00:00 to 2023.01.01 00:00 started with inputs:\n')
    finish = f'CS\t0\t18:56:02.640\tTester\ttest {expert} on XAUUSD,M15 thread finished\n'
    observer = ProgressObserver(journal, report, expert=expert, symbol='XAUUSD',
        timeframe='M15', start='2022.01.01 00:00', end='2023.01.01 00:00')
    original_resume, original_poll = adapter.resume, adapter.next_job_message

    def resume(thread):
        original_resume(thread)
        journal.write_bytes(bytes((255, 254)) + (start + finish).encode('utf-16-le'))
        report.write_bytes(b'partial')

    def poll(port, key, timeout):
        if timeout and not owned.termination_requested:
            clock[0] += 100
        return original_poll(port, key, timeout)

    adapter.resume, adapter.next_job_message = resume, poll

    class Launcher:
        def start_attested(self, *_args, **_kwargs):
            return owned, origin

    runner = OwnedProcessRunner(owner_name=owned.owner_name, terminal_data_dir=tmp_path,
        lease_sha256='a' * 64, journal_path=journal, report_path=report, launcher=Launcher(),
        progress_observer=observer, inactivity_timeout_seconds=900, runtime_deadline=2200)
    result = runner.run(('fake',), cwd=tmp_path, timeout=30)
    assert result.timed_out
    assert runner.stop_reason == 'possible_report_finalization_stall'
    assert 900 <= clock[0] <= 1100
    assert adapter.events.count('terminate') == 1
    assert owned.termination_evidence is TerminationEvidence.INVOKED_AFFECTED
    assert runner.artifact_evidence is None and runner.origin is None


def test_actual_observer_forged_finish_without_report_reaches_total(tmp_path, monkeypatch):
    from rtb.tester.process import OwnedProcessRunner
    from rtb.tester.progress import ProgressObserver

    clock = [0.0]
    monkeypatch.setattr(time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(time, 'sleep', lambda _seconds: None)
    adapter = Adapter(messages=[JobMessage('new', 1)], codes={'process': None},
                      terminate_effect='root')
    owned = _owned(adapter)
    journal, report = tmp_path / 'agent.log', tmp_path / 'report.htm'
    origin = snapshot_spawn_origin(owner_name=owned.owner_name, metadata=owned.metadata,
        terminal_data_dir=tmp_path, lease_sha256='a' * 64, journal_path=journal,
        report_path=report)
    expert = r'Experts\run.ex5'
    observer = ProgressObserver(journal, report, expert=expert, symbol='XAUUSD',
        timeframe='M15', start='2022.01.01 00:00', end='2023.01.01 00:00')
    resume_original, poll_original = adapter.resume, adapter.next_job_message

    def resume(thread):
        resume_original(thread)
        journal.write_text(
            f'CS\t0\t13:00\tTester\tXAUUSD,M15: testing of {expert} '
            'from 2022.01.01 00:00 to 2023.01.01 00:00 started with inputs:\n'
            f'CS\t0\t13:01\tTester\ttest {expert} on XAUUSD,M15 thread finished\n')

    def poll(port, key, timeout):
        if timeout and not owned.termination_requested:
            clock[0] += 100
        return poll_original(port, key, timeout)

    adapter.resume, adapter.next_job_message = resume, poll

    class Launcher:
        def start_attested(self, *_args, **_kwargs):
            return owned, origin

    runner = OwnedProcessRunner(owner_name=owned.owner_name, terminal_data_dir=tmp_path,
        lease_sha256='a' * 64, journal_path=journal, report_path=report, launcher=Launcher(),
        progress_observer=observer, inactivity_timeout_seconds=900, runtime_deadline=2200)
    result = runner.run(('fake',), cwd=tmp_path, timeout=30)
    assert result.timed_out and runner.stop_reason == 'authorized_total_deadline'
    assert clock[0] >= 2200 and adapter.events.count('terminate') == 1
    assert owned.termination_evidence is TerminationEvidence.INVOKED_AFFECTED
    assert runner.artifact_evidence is None and runner.origin is None


def test_absolute_deadline_expired_during_spawn_never_resumes(tmp_path, monkeypatch):
    from rtb.tester.process import OwnedProcessRunner

    clock = [1.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    adapter = Adapter(messages=[JobMessage("new", 1)], codes={"process": None},
                      terminate_effect="root")
    owned = _owned(adapter)
    journal, report = tmp_path / "journal", tmp_path / "report"
    origin = snapshot_spawn_origin(owner_name=owned.owner_name, metadata=owned.metadata,
        terminal_data_dir=tmp_path, lease_sha256="a" * 64, journal_path=journal,
        report_path=report)

    class Launcher:
        def start_attested(self, *_args, **_kwargs):
            clock[0] = 20.0
            return owned, origin

    runner = OwnedProcessRunner(owner_name=owned.owner_name, terminal_data_dir=tmp_path,
        lease_sha256="a" * 64, journal_path=journal, report_path=report,
        launcher=Launcher(), runtime_deadline=10.0)
    assert runner.run(("fake",), cwd=tmp_path, timeout=30).timed_out
    assert "resume" not in adapter.events
    assert adapter.events.count("terminate") == 1
    assert runner.stop_reason == "authorized_total_deadline"
    assert runner.artifact_evidence is None


@pytest.mark.parametrize("deadline", [0, -1, True, float("nan"), float("inf"), "10"])
def test_absolute_deadline_invalid_before_spawn(tmp_path, deadline):
    from rtb.tester.errors import ProcessLaunchError
    from rtb.tester.process import OwnedProcessRunner

    class Launcher:
        def start_attested(self, *_args, **_kwargs):
            pytest.fail("invalid deadline spawned")

    runner = OwnedProcessRunner(owner_name="owner", terminal_data_dir=tmp_path,
        lease_sha256="a" * 64, journal_path=tmp_path / "j", report_path=tmp_path / "r",
        launcher=Launcher(), runtime_deadline=deadline)
    with pytest.raises(ProcessLaunchError):
        runner.run(("fake",), cwd=tmp_path, timeout=30)


def test_progress_observer_uses_actual_tester_config(tmp_path):
    from rtb.tester.process import OwnedProcessRunner

    config = tmp_path / 'tester.ini'
    config.write_text('[Tester]\nExpert=folder\\run.ex5\nSymbol=XAUUSD\nPeriod=M15\n'
                      'FromDate=2022.01.01\nToDate=2023.01.01\nReport=result\n')
    runner = OwnedProcessRunner(owner_name='owner', terminal_data_dir=tmp_path,
        lease_sha256='a' * 64, journal_path=tmp_path / 'j', progress_supervision=True)
    command = ('fake', f'/config:{config}')
    report = runner._report_path_from_command(command)
    observer = runner._progress_observer_from_command(command, report)
    assert observer.expert == r'Experts\folder\run.ex5'
    assert (observer.symbol, observer.timeframe, observer.start, observer.end) == (
        'XAUUSD', 'M15', '2022.01.01 00:00', '2023.01.01 00:00')
    assert observer.report == tmp_path / 'result.htm'
    config.write_text(config.read_text().replace('folder\\run.ex5', '..\\run.ex5'))
    assert runner._progress_observer_from_command(command, report) is None


def test_owned_tester_legacy_timeout_does_not_bound_normal_execution(tmp_path) -> None:
    from rtb.tester.process import OwnedProcessRunner

    adapter = Adapter(messages=[JobMessage("new", 1)], codes={"process": None},
                      terminate_effect="root")
    owned = _owned(adapter)
    journal, report = tmp_path / "journal", tmp_path / "report"
    journal.write_bytes(b"before")
    report.write_bytes(b"report")
    origin = snapshot_spawn_origin(
        owner_name=owned.owner_name, metadata=owned.metadata, terminal_data_dir=tmp_path,
        lease_sha256="a" * 64, journal_path=journal, report_path=report,
    )

    class Launcher:
        def start_attested(self, *_args, **_kwargs):
            return owned, origin

    runner = OwnedProcessRunner(
        owner_name=owned.owner_name, terminal_data_dir=tmp_path, lease_sha256="a" * 64,
        journal_path=journal, report_path=report, launcher=Launcher(),
    )
    results = []
    worker = threading.Thread(
        target=lambda: results.append(runner.run(("fake",), cwd=tmp_path, timeout=0.02)),
        daemon=True,
    )
    worker.start()
    assert adapter.waiting.wait(1)
    time.sleep(0.06)
    was_running = worker.is_alive()
    adapter.codes["process"] = 0
    adapter.terminate_effect = None
    adapter.messages.extend([JobMessage("exit", 1), JobMessage("empty", None)])
    worker.join(1)
    assert was_running and not worker.is_alive()
    assert results[0].timed_out is False
    assert "terminate" not in adapter.events
    assert runner.artifact_evidence is not None


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf"), True, "1"])
def test_owned_tester_rejects_invalid_timeout_before_spawn(tmp_path, timeout) -> None:
    from rtb.tester.errors import ProcessLaunchError
    from rtb.tester.process import OwnedProcessRunner

    class Launcher:
        def start_attested(self, *_args, **_kwargs):
            pytest.fail("invalid timeout spawned")

    runner = OwnedProcessRunner(
        owner_name="owner", terminal_data_dir=tmp_path, lease_sha256="a" * 64,
        journal_path=tmp_path / "journal", report_path=tmp_path / "report", launcher=Launcher(),
    )
    with pytest.raises(ProcessLaunchError, match="finite positive"):
        runner.run(("fake",), cwd=tmp_path, timeout=timeout)


def test_requested_active_tree_remains_bounded() -> None:
    adapter = Adapter(messages=[], accounting=JobAccounting(1, 1))
    owned = _owned(adapter)
    owned._resumed = True
    owned.request_termination()

    with pytest.raises(TimeoutError, match="did not become empty"):
        owned.communicate_tree(tree_timeout=0.01)

    assert "terminate" in adapter.events


def test_accounting_zero_is_authoritative_when_empty_notification_is_missing() -> None:
    adapter = Adapter(
        messages=[JobMessage("new", 1), JobMessage("exit", 1)],
        codes={"process": 0},
        accounting=JobAccounting(1, 0),
    )
    owned = _owned(adapter)
    owned._resumed = True

    assert owned.communicate_tree() == (0, "out", "err")
    assert owned.termination_evidence is TerminationEvidence.NOT_INVOKED_NATURAL
    assert owned.ownership_verified is True


def test_assigned_root_handle_survives_all_completion_packets_being_dropped() -> None:
    adapter = Adapter(
        messages=[],
        codes={"process": 0},
        accounting=JobAccounting(1, 0),
    )
    owned = _owned(adapter)
    owned._resumed = True

    assert owned.communicate_tree() == (0, "out", "err")
    assert owned.ownership_verified is True


def test_verified_exit_code_survives_missing_empty_notification_after_termination() -> None:
    adapter = Adapter(
        messages=[JobMessage("new", 1)],
        codes={"process": None},
        accounting=JobAccounting(1, 0),
        terminate_effect="root-no-empty",
    )
    owned = _owned(adapter)
    owned._resumed = True
    owned.request_termination()

    assert owned.communicate_tree(tree_timeout=0.01)[0] == owned.termination_token
    assert owned.termination_evidence is TerminationEvidence.INVOKED_AFFECTED
    assert owned.ownership_verified is True
    assert owned.termination_forces_lost is True


def test_empty_notification_does_not_override_active_accounting() -> None:
    adapter = Adapter(
        messages=[JobMessage("empty", None)],
        codes={"process": None},
        accounting=JobAccounting(1, 1),
    )
    owned = _owned(adapter)
    owned._resumed = True
    owned.request_termination()

    with pytest.raises(TimeoutError, match="did not become empty"):
        owned.communicate_tree(tree_timeout=0.01)

    assert "terminate" in adapter.events


def test_active_root_killed_by_owner_has_tree_level_evidence() -> None:
    adapter = Adapter(
        messages=[JobMessage("new", 1)],
        codes={"process": None},
        terminate_effect="root",
    )
    owned = _owned(adapter)
    owned._resumed = True
    owned.request_termination()

    exit_code, _stdout, _stderr = owned.communicate_tree()

    assert exit_code == owned.termination_token
    assert owned.termination_evidence is TerminationEvidence.INVOKED_AFFECTED
    assert owned.termination_forces_lost is True


def test_natural_root_and_killed_child_is_applied_not_success() -> None:
    adapter = Adapter(
        messages=[
            JobMessage("new", 1),
            JobMessage("new", 2),
            JobMessage("exit", 1),
        ],
        codes={"process": 0, "child-2": None},
        accounting=JobAccounting(2, 0),
        terminate_effect="child",
    )
    owned = _owned(adapter)
    owned._resumed = True
    owned.request_termination()

    assert owned.communicate_tree()[0] == 0
    assert owned.termination_evidence is TerminationEvidence.INVOKED_AFFECTED


def test_root_exit_grace_allows_owned_terminal_child_to_shutdown_naturally() -> None:
    class GracefulChildAdapter(Adapter):
        def __init__(self) -> None:
            super().__init__(
                messages=[
                    JobMessage("new", 1),
                    JobMessage("new", 2),
                    JobMessage("exit", 1),
                ],
                codes={"process": 0, "child-2": None},
                accounting=JobAccounting(2, 1),
            )
            self.delay = 2

        def next_job_message(self, port, key, timeout):
            if self.messages:
                return super().next_job_message(port, key, timeout)
            if self.delay:
                self.delay -= 1
                self.events.append("child-shutdown-pending")
                return None
            if self.codes["child-2"] is None:
                self.codes["child-2"] = 0
                self.messages.extend([JobMessage("exit", 2), JobMessage("empty", None)])
            return super().next_job_message(port, key, timeout)

        def job_accounting(self, _job):
            return JobAccounting(2, 1 if self.codes["child-2"] is None else 0)

    adapter = GracefulChildAdapter()
    owned = _owned(adapter)
    owned._resumed = True

    assert owned.communicate_tree(
        tree_timeout=0.1, kill_after_root=True, root_exit_grace=0.1
    )[0] == 0
    assert owned.ownership_verified is True
    assert owned.termination_evidence is TerminationEvidence.NOT_INVOKED_NATURAL
    assert "terminate" not in adapter.events


def test_job_accounting_and_verified_handles_survive_dropped_exit_packet() -> None:
    adapter = Adapter(
        messages=[
            JobMessage("new", 1),
            JobMessage("new", 2),
            JobMessage("exit", 1),
            JobMessage("empty", None),
        ],
        codes={"process": 0, "child-2": 0x40001234},
        accounting=JobAccounting(2, 0),
    )
    owned = _owned(adapter)
    owned._resumed = True
    owned._termination_invoked = True
    owned.request_termination()

    assert owned.communicate_tree(tree_timeout=0.1)[0] == 0
    assert owned.ownership_verified is True
    assert owned.termination_evidence is TerminationEvidence.INVOKED_AFFECTED


def test_fully_observed_natural_race_is_invoked_no_effect() -> None:
    adapter = Adapter(
        messages=[
            JobMessage("new", 1),
            JobMessage("new", 2),
            JobMessage("exit", 1),
            JobMessage("exit", 2),
        ],
        codes={"process": 0, "child-2": 0},
        accounting=JobAccounting(2, 0),
        terminate_effect="none",
    )
    owned = _owned(adapter)
    owned._resumed = True
    owned.request_termination()

    assert owned.communicate_tree()[0] == 0
    assert owned.termination_evidence is TerminationEvidence.INVOKED_NO_EFFECT
    assert owned.termination_forces_lost is False


@pytest.mark.parametrize(
    ("open_failure", "accounting"),
    [(False, JobAccounting(3, 0))],
)
def test_observation_gap_or_accounting_mismatch_is_indeterminate(
    open_failure: bool, accounting: JobAccounting
) -> None:
    adapter = Adapter(
        messages=[
            JobMessage("new", 1),
            JobMessage("new", 2),
            JobMessage("exit", 1),
            JobMessage("exit", 2),
        ],
        codes={"process": 0, "child-2": 0},
        accounting=accounting,
        terminate_effect="none",
        open_failure=open_failure,
    )
    owned = _owned(adapter)
    owned._resumed = True
    owned.request_termination()

    owned.communicate_tree(tree_timeout=0.01)

    assert owned.termination_evidence is TerminationEvidence.INDETERMINATE
    assert owned.termination_forces_lost is True
    assert owned.termination_diagnostic is not None


def test_packet_only_descendant_after_termination_is_indeterminate() -> None:
    adapter = Adapter(
        messages=[
            JobMessage("new", 1),
            JobMessage("new", 2),
            JobMessage("exit", 2),
            JobMessage("exit", 1),
            JobMessage("empty", None),
        ],
        codes={"process": 0},
        accounting=JobAccounting(2, 0),
        open_failure=True,
    )
    owned = _owned(adapter)
    owned._resumed = True
    owned._termination_invoked = True

    assert owned.communicate_tree()[0] == 0
    assert owned.termination_evidence is TerminationEvidence.INDETERMINATE
    assert owned.termination_forces_lost is True
    assert "packet-only PID 2 had no verified exit code" in owned.termination_diagnostic


def test_short_lived_descendant_is_covered_by_exact_job_packet_pair() -> None:
    adapter = Adapter(
        messages=[
            JobMessage("new", 1),
            JobMessage("new", 2),
            JobMessage("exit", 2),
            JobMessage("exit", 1),
            JobMessage("empty", None),
        ],
        codes={"process": 0},
        accounting=JobAccounting(2, 0),
        open_failure=True,
    )
    owned = _owned(adapter)
    owned._resumed = True

    assert owned.communicate_tree()[0] == 0
    assert owned.ownership_verified is True
    assert owned.ownership_diagnostic is None


def test_close_is_idempotent_and_closes_observation_and_completion_handles() -> None:
    adapter = Adapter(
        messages=[
            JobMessage("new", 1),
            JobMessage("new", 2),
            JobMessage("exit", 1),
            JobMessage("exit", 2),
            JobMessage("empty", None),
        ],
        codes={"process": 0, "child-2": 0},
        accounting=JobAccounting(2, 0),
    )
    owned = _owned(adapter)
    owned._resumed = True
    owned.communicate_tree()

    owned.close()
    owned.close()

    for handle in ("child-2", "thread", "process", "port", "job"):
        assert adapter.events.count(f"close-{handle}") == 1


def test_launcher_associates_completion_port_before_assign_and_resume() -> None:
    adapter = Adapter()
    environment = {"RTB_TEST_SENTINEL": "preserved"}
    owned = OwnedProcessLauncher(adapter).start(
        "Global\\owner", (sys.executable, "-V"), environment=environment
    )

    assert adapter.events == [
        "create-job",
        "create-port",
        "associate",
        "create-suspended",
        "assign",
    ]
    assert adapter.environment == environment
    owned.resume()
    assert adapter.events[-1] == "resume"


@pytest.mark.parametrize(("reported_pid", "in_job"), [(99, True), (42, False)])
def test_observation_handle_rejects_pid_reuse_or_wrong_job_membership(
    reported_pid: int, in_job: bool
) -> None:
    closed: list[str] = []
    adapter = _PyWin32Adapter.__new__(_PyWin32Adapter)
    adapter.con = type(
        "Constants",
        (),
        {"SYNCHRONIZE": 0x100000, "PROCESS_QUERY_LIMITED_INFORMATION": 0x1000},
    )()
    adapter.api = type(
        "Api",
        (),
        {
            "OpenProcess": lambda _self, _access, _inherit, _pid: "observed",
            "CloseHandle": lambda _self, handle: closed.append(handle),
        },
    )()
    adapter.process = type(
        "ProcessApi", (), {"GetProcessId": lambda _self, _handle: reported_pid}
    )()
    adapter.job = type(
        "JobApi", (), {"IsProcessInJob": lambda _self, _handle, _job: in_job}
    )()

    assert adapter.open_observation_process(42, "job") is None
    assert closed == ["observed"]


@pytest.mark.skipif(sys.platform != "win32", reason="requires Windows Job Objects")
def test_windows_owned_stdin_transfers_bounded_payload() -> None:
    import hashlib

    payload = b"evidence" * 20000
    owned = OwnedProcessLauncher().start(
        f"Global\\RTB-MT5-stdin-{uuid4().hex}",
        (sys.executable, "-c",
         "import hashlib,sys; print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())"),
        stdin_pipe=True,
    )
    try:
        owned.resume()
        owned.send_stdin(payload)
        code, stdout, stderr = owned.communicate_tree()
        assert (code, stdout.strip(), stderr) == (0, hashlib.sha256(payload).hexdigest(), "")
        assert owned.ownership_verified
    finally:
        owned.close()


@pytest.mark.skipif(sys.platform != "win32", reason="requires Windows Job Objects")
def test_windows_adapter_contains_fast_verbose_child_and_drains_both_pipes() -> None:
    owned = OwnedProcessLauncher().start(
        f"Global\\RTB-MT5-test-{uuid4().hex}",
        (
            sys.executable,
            "-c",
            'import sys; sys.stdout.write("x"*100000); sys.stderr.write("y"*100000)',
        ),
    )
    try:
        owned.resume()
        exit_code, stdout, stderr = owned.communicate_tree()
    finally:
        owned.close()

    assert (exit_code, len(stdout), len(stderr)) == (0, 100_000, 100_000)
    assert owned.termination_evidence is TerminationEvidence.NOT_INVOKED_NATURAL


@pytest.mark.skipif(sys.platform != "win32", reason="requires Windows Job Objects")
def test_windows_active_root_is_killed_with_tree_evidence() -> None:
    owned = OwnedProcessLauncher().start(
        f"Global\\RTB-MT5-active-shutdown-{uuid4().hex}",
        (sys.executable, "-c", "import time; time.sleep(30)"),
    )
    try:
        owned.resume()
        owned.request_termination()
        exit_code, _stdout, _stderr = owned.communicate_tree()
    finally:
        owned.close()

    assert exit_code == owned.termination_token
    assert owned.termination_evidence in {
        TerminationEvidence.INVOKED_AFFECTED,
        TerminationEvidence.INDETERMINATE,
    }
    assert owned.termination_forces_lost is True


@pytest.mark.skipif(sys.platform != "win32", reason="requires Windows Job Objects")
def test_windows_natural_root_with_live_child_records_descendant_termination() -> None:
    script = (
        "import subprocess,sys; "
        "subprocess.Popen([sys.executable,'-c','import time; time.sleep(30)'], "
        "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); print('spawned',flush=True)"
    )
    owned = OwnedProcessLauncher().start(
        f"Global\\RTB-MT5-child-shutdown-{uuid4().hex}",
        (sys.executable, "-c", script),
    )
    try:
        owned.resume()
        deadline = time.monotonic() + 5
        while owned.adapter.process_exit_code(owned.process) is None:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        owned.request_termination()
        exit_code, stdout, stderr = owned.communicate_tree()
    finally:
        owned.close()

    assert (exit_code, stdout.strip(), stderr) == (0, "spawned", "")
    assert owned.termination_evidence in {
        TerminationEvidence.INVOKED_AFFECTED,
        TerminationEvidence.INDETERMINATE,
    }
    assert owned.termination_forces_lost is True


@pytest.mark.skipif(sys.platform != "win32", reason="requires Windows Job Objects")
def test_windows_full_process_tree_can_finish_naturally() -> None:
    script = (
        "import subprocess,sys; "
        "child=subprocess.Popen([sys.executable,'-c','print(42)'], "
        "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
        "raise SystemExit(child.wait())"
    )
    owned = OwnedProcessLauncher().start(
        f"Global\\RTB-MT5-natural-tree-{uuid4().hex}",
        (sys.executable, "-c", script),
    )
    try:
        owned.resume()
        exit_code, stdout, stderr = owned.communicate_tree()
    finally:
        owned.close()

    assert (exit_code, stdout, stderr) == (0, "", "")
    assert owned.termination_evidence is TerminationEvidence.NOT_INVOKED_NATURAL


@pytest.mark.skipif(sys.platform != "win32", reason="requires Windows Job Objects")
def test_windows_normal_execution_outlives_short_tree_timeout() -> None:
    owned = OwnedProcessLauncher().start(
        f"Global\\RTB-MT5-unbounded-normal-{uuid4().hex}",
        (sys.executable, "-c", "import time; time.sleep(0.2)"),
    )
    try:
        owned.resume()
        exit_code, stdout, stderr = owned.communicate_tree(tree_timeout=0.01)
    finally:
        owned.close()

    assert (exit_code, stdout, stderr) == (0, "", "")
    assert owned.termination_evidence is TerminationEvidence.NOT_INVOKED_NATURAL


@pytest.mark.skipif(sys.platform != "win32", reason="requires Windows handle inheritance")
def test_windows_adapter_allowlists_only_output_handles_under_concurrent_launches() -> None:
    import pywintypes
    import win32api
    import win32event

    security = pywintypes.SECURITY_ATTRIBUTES()
    security.bInheritHandle = True
    names = [f"Global\\RTB-MT5-foreign-{uuid4().hex}" for _ in range(2)]
    sentinels = [win32event.CreateEvent(security, True, True, name) for name in names]
    script = """
import ctypes
import json
import sys
k = ctypes.WinDLL("kernel32", use_last_error=True)
kb = ctypes.WinDLL("kernelbase", use_last_error=True)
k.OpenEventW.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_wchar_p]
k.OpenEventW.restype = ctypes.c_void_p
kb.CompareObjectHandles.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
kb.CompareObjectHandles.restype = ctypes.c_int
k.CloseHandle.argtypes = [ctypes.c_void_p]
matches = []
for raw_handle, name in zip(sys.argv[1:3], sys.argv[3:5], strict=True):
    known = k.OpenEventW(0x00100000, False, name)
    matches.append(bool(known and kb.CompareObjectHandles(int(raw_handle), known)))
    if known:
        k.CloseHandle(known)
print(json.dumps(matches))
sys.stderr.write("e" * 100000)
sys.stdout.write("o" * 100000)
"""
    results: list[tuple[int, str, str]] = []
    errors: list[BaseException] = []

    def launch() -> None:
        try:
            owned = OwnedProcessLauncher().start(
                f"Global\\RTB-MT5-allowlist-{uuid4().hex}",
                (sys.executable, "-c", script,
                 *(str(int(handle)) for handle in sentinels), *names),
            )
            try:
                owned.resume()
                results.append(owned.communicate_tree())
            finally:
                owned.close()
        except BaseException as error:
            errors.append(error)

    workers = [threading.Thread(target=launch) for _ in range(2)]
    try:
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(15)
    finally:
        for handle in sentinels:
            win32api.CloseHandle(handle)

    assert not errors
    assert all(not worker.is_alive() for worker in workers)
    assert len(results) == 2
    for exit_code, stdout, stderr in results:
        first_line, separator, verbose = stdout.partition("\n")
        assert separator == "\n"
        assert (exit_code, json.loads(first_line.rstrip("\r")), len(verbose), len(stderr)) == (
            0, [False, False], 100_000, 100_000,
        )


@pytest.mark.skipif(sys.platform != "win32", reason="requires Windows Job Objects")
def test_windows_adapter_queries_real_owner_presence_with_job_access_constant() -> None:
    adapter = _PyWin32Adapter()
    name = f"Global\\RTB-MT5-presence-{uuid4().hex}"
    handle = adapter.create_job(name)
    try:
        assert adapter.owner_exists(name) is True
    finally:
        adapter.close_handle(handle)
    assert adapter.owner_exists(name) is False


def test_launcher_reopens_and_terminates_only_authenticated_named_owner() -> None:
    adapter = Adapter()
    expected = ProcessInfo(41, sys.executable, "python -m worker", "started")
    launcher = OwnedProcessLauncher(adapter, identity_lookup=lambda _pid: expected)

    assert launcher.terminate_authenticated_owner(
        "Global\\owned", expected=expected,
        expected_fingerprint=process_fingerprint(expected), exit_code=7,
    ) is True

    assert adapter.events == ["terminate-named:Global\\owned:41:7"]


@pytest.mark.parametrize("foreign", ["pid", "executable", "command", "fingerprint"])
def test_launcher_refuses_foreign_root_before_named_job_termination(foreign: str) -> None:
    adapter = Adapter()
    expected = ProcessInfo(41, sys.executable, "python -m worker", "started")
    actual = {
        "pid": ProcessInfo(42, sys.executable, expected.command_line, "other"),
        "executable": ProcessInfo(41, "C:/foreign/python.exe", expected.command_line, "other"),
        "command": ProcessInfo(41, sys.executable, "python -m foreign", "other"),
        "fingerprint": ProcessInfo(41, sys.executable, expected.command_line, "other"),
    }[foreign]
    fingerprint = process_fingerprint(expected)
    if foreign == "fingerprint":
        fingerprint = "0" * 64
    launcher = OwnedProcessLauncher(adapter, identity_lookup=lambda _pid: actual)

    with pytest.raises(RuntimeError, match="foreign"):
        launcher.terminate_authenticated_owner(
            "Global\\owned", expected=expected,
            expected_fingerprint=fingerprint, exit_code=7,
        )

    assert not any(event.startswith("terminate-named") for event in adapter.events)


def test_launcher_reports_named_owner_disappearing_without_touching_another_pid() -> None:
    adapter = Adapter()
    adapter.terminate_named_job = lambda _name, _pid, _code: False
    expected = ProcessInfo(41, sys.executable, "python -m worker", "started")
    unrelated = ProcessInfo(9656, "C:/Darwinex/terminal64.exe", "terminal", "other")
    launcher = OwnedProcessLauncher(
        adapter, identity_lookup=lambda pid: expected if pid == 41 else unrelated,
    )

    assert launcher.terminate_authenticated_owner(
        "Global\\owned", expected=expected,
        expected_fingerprint=process_fingerprint(expected), exit_code=7,
    ) is False
    assert unrelated.pid == 9656


def test_inheritable_pipe_creation_window_is_serialized_between_launches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    active = 0
    maximum = 0
    first_entered = threading.Event()
    allow_first_to_leave = threading.Event()
    state_lock = threading.Lock()

    def fake_create(_self, argv, *, environment=None):
        del environment
        nonlocal active, maximum
        with state_lock:
            active += 1
            maximum = max(maximum, active)
        if argv == ("first",):
            first_entered.set()
            assert allow_first_to_leave.wait(5)
        with state_lock:
            active -= 1
        return "process", "thread", 1, io.BytesIO(), io.BytesIO()

    monkeypatch.setattr(_PyWin32Adapter, "_create_suspended_locked", fake_create)
    adapter = _PyWin32Adapter.__new__(_PyWin32Adapter)
    first = threading.Thread(target=adapter.create_suspended, args=(("first",),))
    second = threading.Thread(target=adapter.create_suspended, args=(("second",),))
    first.start()
    assert first_entered.wait(5)
    second.start()
    time.sleep(0.05)
    assert maximum == 1
    allow_first_to_leave.set()
    first.join(5)
    second.join(5)
    assert not first.is_alive() and not second.is_alive()
    assert maximum == 1
