from __future__ import annotations

import io
import json
import sys
import threading
import time
from uuid import uuid4

import pytest

from rtb.owned_process import (
    OwnedProcess,
    OwnedProcessLauncher,
    OwnedProcessMetadata,
    _PyWin32Adapter,
)


class Adapter:
    def __init__(self) -> None:
        self.events: list[str] = []

    def terminate_job(self, _job, _exit_code):
        self.events.append("terminate")

    def wait_job_empty(self, _job, _timeout):
        self.events.append("empty")

    def wait_process(self, _process, _timeout=None):
        self.events.append("wait")
        return 1

    def close_handle(self, handle):
        self.events.append(f"close-{handle}")


class PollingAdapter(Adapter):
    def __init__(self) -> None:
        super().__init__()
        self.terminated = threading.Event()
        self.waiting = threading.Event()

    def wait_process(self, _process, _timeout=None):
        self.events.append("wait")
        self.waiting.set()
        return 1 if self.terminated.is_set() else None

    def terminate_job(self, _job, _exit_code):
        self.events.append("terminate")
        self.terminated.set()


def _owned(adapter: Adapter) -> OwnedProcess:
    return OwnedProcess(
        adapter=adapter,
        owner_name="Global\\owner",
        job="job",
        process="process",
        thread="thread",
        metadata=OwnedProcessMetadata(1, "now", "python", "command"),
        stdout_file=io.BytesIO(b"out"),
        stderr_file=io.BytesIO(b"err"),
    )


def test_terminate_before_resume_remains_observable_from_handle() -> None:
    adapter = Adapter()
    owned = _owned(adapter)

    owned.terminate_tree()
    result = owned.communicate_tree()

    assert result == (1, "out", "err")
    assert adapter.events == ["terminate", "empty", "wait", "empty"]


def test_close_is_idempotent_and_releases_job_handle() -> None:
    adapter = Adapter()
    owned = _owned(adapter)

    owned.close()
    owned.close()

    assert adapter.events == ["close-thread", "close-process", "close-job"]


def test_shutdown_request_is_executed_by_the_waiting_handle_owner() -> None:
    adapter = PollingAdapter()
    owned = _owned(adapter)
    owned._resumed = True
    result: list[tuple[int, str, str]] = []
    worker = threading.Thread(target=lambda: result.append(owned.communicate_tree()))
    worker.start()
    assert adapter.waiting.wait(5)

    owned.request_termination()
    worker.join(5)

    assert not worker.is_alive()
    assert result == [(1, "out", "err")]
    assert "terminate" in adapter.events
    assert owned.termination_requested is True


def test_shutdown_request_after_observed_completion_preserves_outcome() -> None:
    adapter = Adapter()
    owned = _owned(adapter)
    owned._resumed = True

    assert owned.communicate_tree() == (1, "out", "err")
    owned.request_termination()

    assert owned.termination_requested is False
    assert "terminate" not in adapter.events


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


@pytest.mark.skipif(sys.platform != "win32", reason="requires Windows handle inheritance")
def test_windows_adapter_allowlists_only_output_handles_under_concurrent_launches() -> None:
    import pywintypes
    import win32api
    import win32con
    import win32event
    import win32file

    security = pywintypes.SECURITY_ATTRIBUTES()
    security.bInheritHandle = True
    event = win32event.CreateEvent(security, True, True, None)
    inherited_file = win32file.CreateFile(
        "NUL",
        win32con.GENERIC_READ,
        win32con.FILE_SHARE_READ,
        security,
        win32con.OPEN_EXISTING,
        0,
        None,
    )
    script = (
        "import ctypes,json,sys; k=ctypes.WinDLL('kernel32',use_last_error=True); "
        "f=lambda h: bool(k.GetHandleInformation(h,ctypes.byref(ctypes.c_ulong()))); "
        "print(json.dumps([f(int(sys.argv[1])),f(int(sys.argv[2]))])); "
        "sys.stderr.write('e'*100000); sys.stdout.write('o'*100000)"
    )
    results: list[tuple[int, str, str]] = []
    errors: list[BaseException] = []

    def launch() -> None:
        try:
            owned = OwnedProcessLauncher().start(
                f"Global\\RTB-MT5-allowlist-{uuid4().hex}",
                (sys.executable, "-c", script, str(int(event)), str(int(inherited_file))),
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
        win32api.CloseHandle(event)
        win32api.CloseHandle(inherited_file)

    assert not errors
    assert all(not worker.is_alive() for worker in workers)
    assert len(results) == 2
    for exit_code, stdout, stderr in results:
        first_line, verbose = stdout.split("\r\n", 1)
        assert (exit_code, json.loads(first_line), len(verbose), len(stderr)) == (
            0,
            [False, False],
            100_000,
            100_000,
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


def test_inheritable_pipe_creation_window_is_serialized_between_launches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    active = 0
    maximum = 0
    first_entered = threading.Event()
    allow_first_to_leave = threading.Event()
    state_lock = threading.Lock()

    def fake_create(_self, argv):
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
