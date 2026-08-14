"""Windows Job Object ownership for sanctioned operator subprocesses.

The payload is created suspended, assigned to a kill-on-close Job Object, and
only then resumed.  No operation in this module accepts a discovered PID.
"""

from __future__ import annotations

import os
import subprocess
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from rtb.process_inventory import ProcessInfo, process_fingerprint

# Pipe creation and process creation remain serialized so a future change cannot
# accidentally expose an inheritable writer before the explicit handle list is
# installed.  The STARTUPINFOEX handle list below is the actual security
# boundary: the child receives only its stdout and stderr writers.
_CREATE_PROCESS_LOCK = threading.Lock()


@dataclass(frozen=True, slots=True)
class OwnedProcessMetadata:
    pid: int
    started_at_utc: str
    executable_path: str
    command_line: str

    @property
    def fingerprint(self) -> str:
        return process_fingerprint(
            ProcessInfo(self.pid, self.executable_path, self.command_line, self.started_at_utc)
        )


class Win32Adapter(Protocol):
    def create_job(self, name: str) -> Any: ...
    def create_suspended(self, argv: tuple[str, ...]) -> tuple[Any, Any, int, Any, Any]: ...
    def assign(self, job: Any, process: Any) -> None: ...
    def resume(self, thread: Any) -> None: ...
    def wait_process(self, process: Any, timeout: float | None = None) -> int | None: ...
    def wait_job_empty(self, job: Any, timeout: float) -> None: ...
    def terminate_job(self, job: Any, exit_code: int) -> None: ...
    def terminate_process(self, process: Any, exit_code: int) -> None: ...
    def close_handle(self, handle: Any) -> None: ...
    def owner_exists(self, name: str) -> bool: ...


class _PyWin32Adapter:
    def __init__(self) -> None:
        import pywintypes
        import win32api
        import win32con
        import win32event
        import win32file
        import win32job
        import win32pipe
        import win32process

        self.api = win32api
        self.con = win32con
        self.event = win32event
        self.job = win32job
        self.file = win32file
        self.pipe = win32pipe
        self.process = win32process
        self.types = pywintypes

    def create_job(self, name: str) -> Any:
        handle = self.job.CreateJobObject(None, name)
        if self.api.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            self.api.CloseHandle(handle)
            raise RuntimeError(f"operator owner name collision: {name}")
        info = self.job.QueryInformationJobObject(
            handle, self.job.JobObjectExtendedLimitInformation
        )
        info["BasicLimitInformation"]["LimitFlags"] |= self.job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        self.job.SetInformationJobObject(handle, self.job.JobObjectExtendedLimitInformation, info)
        return handle

    def create_suspended(self, argv: tuple[str, ...]) -> tuple[Any, Any, int, Any, Any]:
        with _CREATE_PROCESS_LOCK:
            return self._create_suspended_locked(argv)

    def _create_suspended_locked(self, argv: tuple[str, ...]) -> tuple[Any, Any, int, Any, Any]:
        import _winapi

        security = self.types.SECURITY_ATTRIBUTES()
        security.bInheritHandle = True
        stdout_read, stdout_write = self.pipe.CreatePipe(security, 0)
        stderr_read, stderr_write = self.pipe.CreatePipe(security, 0)
        self.api.SetHandleInformation(stdout_read, self.con.HANDLE_FLAG_INHERIT, 0)
        self.api.SetHandleInformation(stderr_read, self.con.HANDLE_FLAG_INHERIT, 0)
        stdout_capture = _PipeCapture(stdout_read, self.api, self.file)
        stderr_capture = _PipeCapture(stderr_read, self.api, self.file)
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= self.con.STARTF_USESTDHANDLES
        startup.hStdInput = 0
        startup.hStdOutput = int(stdout_write)
        startup.hStdError = int(stderr_write)
        startup.lpAttributeList = {
            "handle_list": [int(stdout_write), int(stderr_write)],
        }
        flags = self.process.CREATE_SUSPENDED | self.process.CREATE_NO_WINDOW
        try:
            # CPython's Win32 binding constructs STARTUPINFOEX and
            # PROC_THREAD_ATTRIBUTE_HANDLE_LIST from lpAttributeList.  Passing
            # bInheritHandles=True is required by Windows for the allowlist,
            # but it does not broaden inheritance beyond these two handles.
            process, thread, pid, _tid = _winapi.CreateProcess(
                argv[0],
                subprocess.list2cmdline(argv),
                None,
                None,
                True,
                flags,
                None,
                None,
                startup,
            )
        except Exception:
            stdout_capture.close()
            stderr_capture.close()
            raise
        finally:
            self.api.CloseHandle(stdout_write)
            self.api.CloseHandle(stderr_write)
        return process, thread, int(pid), stdout_capture, stderr_capture

    def assign(self, job: Any, process: Any) -> None:
        self.job.AssignProcessToJobObject(job, process)

    def resume(self, thread: Any) -> None:
        if self.process.ResumeThread(thread) == -1:
            raise RuntimeError("ResumeThread failed")

    def wait_process(self, process: Any, timeout: float | None = None) -> int | None:
        milliseconds = self.event.INFINITE if timeout is None else max(0, int(timeout * 1000))
        result = self.event.WaitForSingleObject(process, milliseconds)
        if result == self.event.WAIT_TIMEOUT:
            return None
        if result != self.event.WAIT_OBJECT_0:
            raise RuntimeError(f"process wait failed: {result}")
        return int(self.process.GetExitCodeProcess(process))

    def wait_job_empty(self, job: Any, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        while True:
            info = self.job.QueryInformationJobObject(
                job, self.job.JobObjectBasicAccountingInformation
            )
            if int(info["ActiveProcesses"]) == 0:
                return
            if time.monotonic() >= deadline:
                raise TimeoutError("owned process tree did not become empty")
            time.sleep(0.02)

    def terminate_job(self, job: Any, exit_code: int) -> None:
        self.job.TerminateJobObject(job, exit_code)

    def terminate_process(self, process: Any, exit_code: int) -> None:
        self.process.TerminateProcess(process, exit_code)
        self.event.WaitForSingleObject(process, self.event.INFINITE)

    def close_handle(self, handle: Any) -> None:
        self.api.CloseHandle(handle)

    def owner_exists(self, name: str) -> bool:
        try:
            handle = self.job.OpenJobObject(self.job.JOB_OBJECT_QUERY, False, name)
        except Exception as error:
            if getattr(error, "winerror", None) == 2:
                return False
            raise RuntimeError(f"owned Job presence could not be verified: {error}") from error
        self.api.CloseHandle(handle)
        return True


class OwnedProcess:
    def __init__(
        self,
        *,
        adapter: Win32Adapter,
        owner_name: str,
        job: Any,
        process: Any,
        thread: Any,
        metadata: OwnedProcessMetadata,
        stdout_file: Any,
        stderr_file: Any,
    ) -> None:
        self.adapter = adapter
        self.owner_name = owner_name
        self.job = job
        self.process = process
        self.thread = thread
        self.metadata = metadata
        self.stdout_file = stdout_file
        self.stderr_file = stderr_file
        self._resumed = False
        self._terminated = False
        self._closed = False
        self._completed = False
        self._termination_requested = threading.Event()
        self._operation_lock = threading.RLock()
        self._state_lock = threading.Lock()

    def resume(self) -> None:
        with self._operation_lock:
            if self._resumed:
                raise RuntimeError("owned process already resumed")
            for stream in (self.stdout_file, self.stderr_file):
                start = getattr(stream, "start", None)
                if start is not None:
                    start()
            self.adapter.resume(self.thread)
            self._resumed = True

    def request_termination(self) -> None:
        """Ask the worker that owns the handles to terminate its own tree."""
        with self._state_lock:
            if not self._completed:
                self._termination_requested.set()

    @property
    def termination_requested(self) -> bool:
        return self._termination_requested.is_set()

    def communicate_tree(self, *, tree_timeout: float = 30.0) -> tuple[int, str, str]:
        with self._operation_lock:
            if not self._resumed and not self._terminated:
                raise RuntimeError("owned process has not been resumed")
            while True:
                if self._termination_requested.is_set() and not self._terminated:
                    self.adapter.terminate_job(self.job, 1)
                    self._terminated = True
                exit_code = self.adapter.wait_process(self.process, 0.05)
                if exit_code is not None:
                    break
            self.adapter.wait_job_empty(self.job, tree_timeout)
            result = (exit_code, self._read(self.stdout_file), self._read(self.stderr_file))
            with self._state_lock:
                self._completed = True
            return result

    def terminate_tree(self, *, tree_timeout: float = 30.0) -> None:
        with self._operation_lock:
            self.adapter.terminate_job(self.job, 1)
            self._terminated = True
            self.adapter.wait_job_empty(self.job, tree_timeout)

    @staticmethod
    def _read(stream: Any) -> str:
        text = getattr(stream, "text", None)
        if text is not None:
            return str(text())
        stream.flush()
        stream.seek(0)
        return stream.read().decode("utf-8", errors="replace")

    def close(self) -> None:
        with self._operation_lock:
            if self._closed:
                return
            self._closed = True
            for handle in (self.thread, self.process, self.job):
                self.adapter.close_handle(handle)
            self.stdout_file.close()
            self.stderr_file.close()


class _PipeCapture:
    """Drain one inherited pipe concurrently so a verbose child cannot deadlock."""

    def __init__(self, handle: Any, api: Any, file_api: Any) -> None:
        self.handle = handle
        self.api = api
        self.file_api = file_api
        self.data = bytearray()
        self.thread: threading.Thread | None = None
        self.error: Exception | None = None

    def start(self) -> None:
        if self.thread is not None:
            return

        def drain() -> None:
            while True:
                try:
                    _code, chunk = self.file_api.ReadFile(self.handle, 65_536)
                except Exception as error:
                    if getattr(error, "winerror", None) in {38, 109}:
                        return
                    self.error = error
                    return
                if not chunk:
                    return
                self.data.extend(chunk)

        self.thread = threading.Thread(target=drain, name="operator-job-pipe", daemon=True)
        self.thread.start()

    def text(self) -> str:
        if self.thread is not None:
            self.thread.join(timeout=5)
            if self.thread.is_alive():
                raise TimeoutError("owned process output pipe did not close")
        if self.error is not None:
            raise RuntimeError(f"owned process output pipe failed: {self.error}") from self.error
        return bytes(self.data).decode("utf-8", errors="replace")

    def close(self) -> None:
        if self.handle is None:
            return
        self.api.CloseHandle(self.handle)
        self.handle = None


class OwnedProcessLauncher:
    def __init__(self, adapter: Win32Adapter | None = None) -> None:
        self.adapter = adapter or _PyWin32Adapter()

    def start(self, owner_name: str, argv: tuple[str, ...]) -> OwnedProcess:
        job = self.adapter.create_job(owner_name)
        process = thread = stdout_file = stderr_file = None
        assigned = False
        try:
            process, thread, pid, stdout_file, stderr_file = self.adapter.create_suspended(argv)
            self.adapter.assign(job, process)
            assigned = True
            metadata = OwnedProcessMetadata(
                pid=pid,
                started_at_utc=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                executable_path=os.path.realpath(argv[0]),
                command_line=subprocess.list2cmdline(argv),
            )
            return OwnedProcess(
                adapter=self.adapter,
                owner_name=owner_name,
                job=job,
                process=process,
                thread=thread,
                metadata=metadata,
                stdout_file=stdout_file,
                stderr_file=stderr_file,
            )
        except Exception:
            if process is not None and not assigned:
                self.adapter.terminate_process(process, 1)
            for handle in (thread, process, job):
                if handle is not None:
                    self.adapter.close_handle(handle)
            for stream in (stdout_file, stderr_file):
                if stream is not None:
                    stream.close()
            raise

    def owner_exists(self, owner_name: str) -> bool:
        return self.adapter.owner_exists(owner_name)


__all__ = [
    "OwnedProcess",
    "OwnedProcessLauncher",
    "OwnedProcessMetadata",
    "Win32Adapter",
]
