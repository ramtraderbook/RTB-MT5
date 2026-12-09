"""Windows Job Object ownership for sanctioned operator subprocesses.

The payload is created suspended and assigned only after an IO completion port
is associated with its kill-on-close Job Object.  Termination is classified
from the entire observed process tree; no operation signals a discovered PID.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import dataclasses
import hashlib
import json
import os
import secrets
import subprocess
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal, Protocol

from rtb.process_inventory import ProcessInfo, process_fingerprint, process_info, same_executable

_CREATE_PROCESS_LOCK = threading.Lock()
_POLL_SECONDS = 0.05


class TerminationEvidence(StrEnum):
    """Tree-level evidence for an attempted Job Object termination."""

    NOT_INVOKED_NATURAL = "not_invoked_natural"
    INVOKED_AFFECTED = "invoked_affected"
    INVOKED_NO_EFFECT = "invoked_no_effect"
    INDETERMINATE = "indeterminate"


@dataclass(frozen=True, slots=True)
class JobMessage:
    kind: Literal["new", "exit", "abnormal_exit", "empty"]
    pid: int | None


@dataclass(frozen=True, slots=True)
class JobAccounting:
    total_processes: int
    active_processes: int
    total_user_time_100ns: int = 0
    total_kernel_time_100ns: int = 0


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


@dataclass(frozen=True, slots=True)
class SpawnOriginIdentity:
    """Facts available from the process owner at spawn, never post-run facts."""

    owner_name: str
    pid: int
    process_created_at_utc: str
    executable_path: str
    terminal_data_dir: str
    lease_sha256: str
    journal_path: str
    journal_before_sha256: str
    journal_before_size: int
    report_path: str
    journal_mode: str = "append"

    def canonical_json(self) -> str:
        if self.pid <= 0 or self.journal_before_size < 0:
            raise ValueError("spawn origin PID/size is invalid")
        if self.journal_mode not in {"append", "replace"}:
            raise ValueError("spawn origin journal mode is invalid")
        for value in (self.lease_sha256, self.journal_before_sha256):
            if len(value) != 64 or any(ch not in "0123456789abcdef" for ch in value):
                raise ValueError("spawn origin digest is invalid")
        payload = dataclasses.asdict(self)
        if self.journal_mode == "append":
            payload.pop("journal_mode")  # preserve schema-v1 canonical identities
        return json.dumps(payload, sort_keys=True, separators=(",", ":"))

    def canonical_sha256(self) -> str:
        return hashlib.sha256(self.canonical_json().encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class PostRunArtifactEvidence:
    origin_sha256: str
    journal_append_sha256: str
    journal_after_sha256: str
    journal_after_size: int
    report_sha256: str

    def canonical_json(self) -> str:
        for value in (
            self.origin_sha256,
            self.journal_append_sha256,
            self.journal_after_sha256,
            self.report_sha256,
        ):
            if len(value) != 64 or any(ch not in "0123456789abcdef" for ch in value):
                raise ValueError("post-run artifact digest is invalid")
        return json.dumps(dataclasses.asdict(self), sort_keys=True, separators=(",", ":"))

    def canonical_sha256(self) -> str:
        return hashlib.sha256(self.canonical_json().encode()).hexdigest()


def snapshot_spawn_origin(
    *,
    owner_name: str,
    metadata: OwnedProcessMetadata,
    terminal_data_dir: str | Path,
    lease_sha256: str,
    journal_path: str | Path,
    report_path: str | Path,
    journal_mode: str = "append",
) -> SpawnOriginIdentity:
    journal = Path(journal_path)
    before = journal.read_bytes() if journal.exists() else b""
    return SpawnOriginIdentity(
        owner_name,
        metadata.pid,
        metadata.started_at_utc,
        metadata.executable_path,
        str(Path(terminal_data_dir).absolute()),
        lease_sha256,
        str(journal.absolute()),
        hashlib.sha256(before).hexdigest(),
        len(before),
        str(Path(report_path).absolute()),
        journal_mode,
    )


def seal_post_run_artifacts(
    origin: SpawnOriginIdentity,
    *,
    owner_name: str,
    journal_path: str | Path,
    report_path: str | Path,
    logical_journal_append: bytes | None = None,
) -> PostRunArtifactEvidence:
    if owner_name != origin.owner_name or str(Path(journal_path).absolute()) != origin.journal_path:
        raise ValueError("post-run artifacts do not belong to spawn owner")
    if str(Path(report_path).absolute()) != origin.report_path:
        raise ValueError("post-run report does not belong to spawn origin")
    journal = Path(journal_path).read_bytes()
    if origin.journal_mode == "replace":
        before = b""
    else:
        if len(journal) < origin.journal_before_size:
            raise ValueError("owned journal was truncated")
        before = journal[: origin.journal_before_size]
        if hashlib.sha256(before).hexdigest() != origin.journal_before_sha256:
            raise ValueError("owned journal prefix was rewritten")
    if logical_journal_append is not None:
        if not isinstance(logical_journal_append, bytes):
            raise ValueError("logical journal append is invalid")
        journal = before + logical_journal_append
    report = Path(report_path).read_bytes()
    if not report:
        raise ValueError("owned process report is absent")
    return PostRunArtifactEvidence(
        origin.canonical_sha256(),
        hashlib.sha256(journal[len(before) :]).hexdigest(),
        hashlib.sha256(journal).hexdigest(),
        len(journal),
        hashlib.sha256(report).hexdigest(),
    )


def owned_artifact_composite_sha256(
    origin: SpawnOriginIdentity, evidence: PostRunArtifactEvidence
) -> str:
    if evidence.origin_sha256 != origin.canonical_sha256():
        raise ValueError("post-run evidence references a foreign spawn origin")
    return hashlib.sha256(
        json.dumps(
            {
                "origin": json.loads(origin.canonical_json()),
                "post_run": json.loads(evidence.canonical_json()),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


class Win32Adapter(Protocol):
    def create_job(self, name: str) -> Any: ...
    def create_completion_port(self) -> Any: ...
    def associate_completion_port(self, job: Any, port: Any, key: int) -> None: ...
    def create_suspended(
        self, argv: tuple[str, ...], *, environment: Mapping[str, str] | None = None,
    ) -> tuple[Any, Any, int, Any, Any]: ...
    def assign(self, job: Any, process: Any) -> None: ...
    def resume(self, thread: Any) -> None: ...
    def next_job_message(self, port: Any, key: int, timeout: float) -> JobMessage | None: ...
    def open_observation_process(self, pid: int, job: Any) -> Any | None: ...
    def process_exit_code(self, process: Any) -> int | None: ...
    def wait_for_input_idle(self, process: Any, timeout_ms: int) -> bool: ...
    def job_accounting(self, job: Any) -> JobAccounting: ...
    def terminate_job(self, job: Any, exit_code: int) -> None: ...
    def terminate_process(self, process: Any, exit_code: int) -> None: ...
    def close_handle(self, handle: Any) -> None: ...
    def owner_exists(self, name: str) -> bool: ...
    def terminate_named_job(self, name: str, pid: int, exit_code: int) -> bool: ...


class _PyWin32Adapter:
    """pywin32 adapter with a minimal ctypes shim for Job IOCP messages.

    pywin32 311 currently raises ``NotImplementedError`` for
    ``JobObjectAssociateCompletionPortInformation``.  Its completion wrapper
    also interprets ``lpOverlapped`` as an OVERLAPPED object, while Job Objects
    place a PID in that field.  The two affected calls therefore use their
    exact Win32 signatures here; process and Job handles remain pywin32-owned.
    """

    _ASSOCIATE_COMPLETION_PORT_INFORMATION = 7
    _WAIT_TIMEOUT = 258
    _WAIT_FAILED = 0xFFFFFFFF

    class _Association(ctypes.Structure):
        _fields_ = [
            ("CompletionKey", wintypes.LPVOID),
            ("CompletionPort", wintypes.HANDLE),
        ]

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
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._set_job_information = self._kernel32.SetInformationJobObject
        self._set_job_information.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            wintypes.LPVOID,
            wintypes.DWORD,
        ]
        self._set_job_information.restype = wintypes.BOOL
        self._get_completion = self._kernel32.GetQueuedCompletionStatus
        self._get_completion.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(ctypes.c_size_t),
            ctypes.POINTER(wintypes.LPVOID),
            wintypes.DWORD,
        ]
        self._get_completion.restype = wintypes.BOOL
        self._wait_for_input_idle = ctypes.WinDLL("user32", use_last_error=True).WaitForInputIdle
        self._wait_for_input_idle.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self._wait_for_input_idle.restype = wintypes.DWORD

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

    def create_completion_port(self) -> Any:
        return self.file.CreateIoCompletionPort(-1, None, 0, 1)

    def associate_completion_port(self, job: Any, port: Any, key: int) -> None:
        association = self._Association(ctypes.c_void_p(key), ctypes.c_void_p(int(port)))
        if not self._set_job_information(
            int(job),
            self._ASSOCIATE_COMPLETION_PORT_INFORMATION,
            ctypes.byref(association),
            ctypes.sizeof(association),
        ):
            error = ctypes.get_last_error()
            raise OSError(error, "SetInformationJobObject completion-port association failed")

    def create_suspended(
        self, argv: tuple[str, ...], *, environment: Mapping[str, str] | None = None,
        stdin_pipe: bool = False,
    ) -> tuple[Any, Any, int, Any, Any]:
        with _CREATE_PROCESS_LOCK:
            options = {"stdin_pipe": True} if stdin_pipe else {}
            return self._create_suspended_locked(argv, environment=environment, **options)

    def _create_suspended_locked(
        self, argv: tuple[str, ...], *, environment: Mapping[str, str] | None = None,
        stdin_pipe: bool = False,
    ) -> tuple[Any, Any, int, Any, Any]:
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
        stdin_read = stdin_write = None
        if stdin_pipe:
            stdin_read, stdin_write = self.pipe.CreatePipe(security, 0)
            self.api.SetHandleInformation(stdin_write, self.con.HANDLE_FLAG_INHERIT, 0)
        startup.hStdInput = int(stdin_read) if stdin_read is not None else 0
        startup.hStdOutput = int(stdout_write)
        startup.hStdError = int(stderr_write)
        handles = [int(stdout_write), int(stderr_write)]
        if stdin_read is not None:
            handles.append(int(stdin_read))
        startup.lpAttributeList = {"handle_list": handles}
        flags = self.process.CREATE_SUSPENDED | self.process.CREATE_NO_WINDOW
        try:
            process, thread, pid, _tid = _winapi.CreateProcess(
                argv[0],
                subprocess.list2cmdline(argv),
                None,
                None,
                True,
                flags,
                None if environment is None else dict(environment),
                None,
                startup,
            )
        except Exception:
            stdout_capture.close()
            stderr_capture.close()
            if stdin_write is not None:
                self.api.CloseHandle(stdin_write)
            raise
        finally:
            self.api.CloseHandle(stdout_write)
            self.api.CloseHandle(stderr_write)
            if stdin_read is not None:
                self.api.CloseHandle(stdin_read)
        if stdin_write is not None:
            stdout_capture.stdin_write = stdin_write
        return process, thread, int(pid), stdout_capture, stderr_capture

    def assign(self, job: Any, process: Any) -> None:
        self.job.AssignProcessToJobObject(job, process)

    def resume(self, thread: Any) -> None:
        if self.process.ResumeThread(thread) == -1:
            raise RuntimeError("ResumeThread failed")

    def next_job_message(self, port: Any, key: int, timeout: float) -> JobMessage | None:
        kinds = {
            self.job.JOB_OBJECT_MSG_NEW_PROCESS: "new",
            self.job.JOB_OBJECT_MSG_EXIT_PROCESS: "exit",
            self.job.JOB_OBJECT_MSG_ABNORMAL_EXIT_PROCESS: "abnormal_exit",
            self.job.JOB_OBJECT_MSG_ACTIVE_PROCESS_ZERO: "empty",
        }
        deadline = time.monotonic() + timeout
        while True:
            message = wintypes.DWORD()
            actual_key = ctypes.c_size_t()
            pid_pointer = wintypes.LPVOID()
            remaining = max(0.0, deadline - time.monotonic())
            milliseconds = max(0, int(remaining * 1000))
            ctypes.set_last_error(0)
            ok = self._get_completion(
                int(port),
                ctypes.byref(message),
                ctypes.byref(actual_key),
                ctypes.byref(pid_pointer),
                milliseconds,
            )
            if not ok:
                error = ctypes.get_last_error()
                if error == self._WAIT_TIMEOUT:
                    return None
                raise OSError(error, "GetQueuedCompletionStatus failed")
            if actual_key.value != key:
                raise RuntimeError("owned Job completion key mismatch")
            kind = kinds.get(int(message.value))
            if kind is not None:
                return JobMessage(kind, None if kind == "empty" else int(pid_pointer.value or 0))
            if time.monotonic() >= deadline:
                return None

    def open_observation_process(self, pid: int, job: Any) -> Any | None:
        access = self.con.SYNCHRONIZE | self.con.PROCESS_QUERY_LIMITED_INFORMATION
        try:
            handle = self.api.OpenProcess(access, False, pid)
        except Exception:
            return None
        try:
            valid = int(self.process.GetProcessId(handle)) == pid and bool(
                self.job.IsProcessInJob(handle, job)
            )
        except Exception:
            valid = False
        if valid:
            return handle
        self.api.CloseHandle(handle)
        return None

    def process_exit_code(self, process: Any) -> int | None:
        code = int(self.process.GetExitCodeProcess(process))
        return None if code == self.con.STILL_ACTIVE else code

    def wait_for_input_idle(self, process: Any, timeout_ms: int) -> bool:
        """Wait for initial input idle; non-GUI processes return immediately."""
        ctypes.set_last_error(0)
        result = int(self._wait_for_input_idle(int(process), timeout_ms))
        if result == 0:
            return True
        if result == self._WAIT_TIMEOUT:
            return False
        if result == self._WAIT_FAILED:
            raise OSError(ctypes.get_last_error(), "WaitForInputIdle failed")
        raise OSError(result, "WaitForInputIdle returned an unknown status")

    def job_accounting(self, job: Any) -> JobAccounting:
        info = self.job.QueryInformationJobObject(job, self.job.JobObjectBasicAccountingInformation)
        return JobAccounting(
            int(info["TotalProcesses"]),
            int(info["ActiveProcesses"]),
            int(info["TotalUserTime"]),
            int(info["TotalKernelTime"]),
        )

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

    def terminate_named_job(self, name: str, pid: int, exit_code: int) -> bool:
        access = self.job.JOB_OBJECT_QUERY | self.job.JOB_OBJECT_TERMINATE
        try:
            job = self.job.OpenJobObject(access, False, name)
        except Exception as error:
            if getattr(error, "winerror", None) == 2:
                return False
            raise RuntimeError(f"owned Job could not be reopened: {error}") from error
        process = None
        try:
            process = self.open_observation_process(pid, job)
            if process is None:
                raise RuntimeError("persisted root PID is not in the named owned Job")
            self.terminate_job(job, exit_code)
            return True
        finally:
            if process is not None:
                self.close_handle(process)
            self.close_handle(job)


@dataclass(slots=True)
class _Observation:
    handle: Any | None
    owned: bool
    saw_new: bool = False
    saw_exit: bool = False


class OwnedProcess:
    def __init__(
        self,
        *,
        adapter: Win32Adapter,
        owner_name: str,
        job: Any,
        completion_port: Any,
        completion_key: int,
        process: Any,
        thread: Any,
        metadata: OwnedProcessMetadata,
        stdout_file: Any,
        stderr_file: Any,
        termination_token: int,
    ) -> None:
        self.adapter = adapter
        self.owner_name = owner_name
        self.job = job
        self.completion_port = completion_port
        self.completion_key = completion_key
        self.process = process
        self.thread = thread
        self.metadata = metadata
        self.stdout_file = stdout_file
        self.stderr_file = stderr_file
        self.termination_token = termination_token
        self._observations: dict[int, _Observation] = {
            metadata.pid: _Observation(process, owned=False)
        }
        self._new_message_count = 0
        self._observation_gaps: list[str] = []
        self._resumed = False
        self._termination_invoked = False
        self._termination_evidence: TerminationEvidence | None = None
        self._final_accounting: JobAccounting | None = None
        self._closed = False
        self._completed = False
        self._termination_requested = threading.Event()
        self._communication_lock = threading.Lock()
        self._operation_lock = threading.RLock()
        self._state_lock = threading.Lock()

    def send_stdin(self, payload: bytes) -> None:
        """Send one bounded payload to the explicitly requested inherited pipe."""
        if not isinstance(payload, bytes) or len(payload) > 2 * 1024 * 1024:
            raise ValueError("owned process stdin payload is invalid")
        handle = getattr(self.stdout_file, "stdin_write", None)
        if handle is None or not self._resumed:
            raise RuntimeError("owned process stdin is unavailable")
        self.stdout_file.stdin_write = None
        try:
            for offset in range(0, len(payload), 65536):
                self.adapter.file.WriteFile(handle, payload[offset:offset + 65536])
        finally:
            self.adapter.api.CloseHandle(handle)

    @property
    def termination_requested(self) -> bool:
        return self._termination_requested.is_set()

    def seal_artifacts(
        self,
        origin: SpawnOriginIdentity,
        *,
        journal_path: str | Path,
        report_path: str | Path,
        logical_journal_append: bytes | None = None,
    ) -> PostRunArtifactEvidence:
        """Seal only after this exact Job-owned process tree completed."""
        with self._state_lock:
            if not self._completed or self._observation_gaps:
                raise RuntimeError("owned process evidence is not completed and gap-free")
        return seal_post_run_artifacts(
            origin,
            owner_name=self.owner_name,
            journal_path=journal_path,
            report_path=report_path,
            logical_journal_append=logical_journal_append,
        )

    @property
    def termination_evidence(self) -> TerminationEvidence | None:
        with self._state_lock:
            return self._termination_evidence

    @property
    def termination_applied(self) -> bool:
        return self.termination_evidence is TerminationEvidence.INVOKED_AFFECTED

    @property
    def ownership_verified(self) -> bool:
        with self._state_lock:
            return self._completed and not self._observation_gaps

    def authenticates_pid(self, pid: int) -> bool:
        """Return whether the PID is rooted in this exact Job observation stream."""
        with self._state_lock:
            if pid == self.metadata.pid:
                return True
            observation = self._observations.get(pid)
            return bool(observation and observation.owned and observation.saw_new)

    def accounting(self) -> JobAccounting:
        """Snapshot aggregate CPU/process facts for this exact owned Job."""
        with self._operation_lock:
            self._drain_ready_messages()
            return self.adapter.job_accounting(self.job)

    def wait_for_input_idle(self, pid: int, timeout_ms: int) -> bool:
        """Wait only on a retained handle already authenticated to this Job."""
        if isinstance(timeout_ms, bool) or not isinstance(timeout_ms, int) or timeout_ms < 0:
            raise ValueError("input-idle timeout must be non-negative milliseconds")
        with self._operation_lock:
            self._drain_ready_messages()
            with self._state_lock:
                observation = self._observations.get(pid)
                authenticated = pid == self.metadata.pid or bool(
                    observation and observation.owned and observation.saw_new
                )
                handle = observation.handle if observation is not None else None
            if not authenticated or handle is None:
                raise RuntimeError("input-idle process is not authenticated by the owned Job")
            if self.adapter.process_exit_code(handle) is not None:
                raise RuntimeError("input-idle process already exited")
            return self.adapter.wait_for_input_idle(handle, timeout_ms)

    @property
    def termination_forces_lost(self) -> bool:
        return self.termination_evidence in {
            TerminationEvidence.INVOKED_AFFECTED,
            TerminationEvidence.INDETERMINATE,
        }

    @property
    def termination_diagnostic(self) -> str | None:
        if self.termination_evidence is not TerminationEvidence.INDETERMINATE:
            return None
        gaps = "; ".join(self._observation_gaps) or "tree evidence was incomplete"
        return f"owned tree termination was indeterminate: {gaps}"

    @property
    def ownership_diagnostic(self) -> str | None:
        with self._state_lock:
            return "; ".join(self._observation_gaps) or None

    @property
    def final_accounting(self) -> JobAccounting | None:
        """Read-only final Job accounting, available only after tree completion."""
        with self._state_lock:
            return self._final_accounting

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
        with self._state_lock:
            if self._completed:
                return
            self._termination_requested.set()

    def poll_tree(self) -> None:
        """Drain ready Job messages while a caller performs live observation."""
        with self._operation_lock:
            if not self._resumed:
                raise RuntimeError("owned process has not been resumed")
            self._drain_ready_messages()

    def stdout_snapshot(self) -> str:
        """Return currently captured stdout without waiting for the process tree to exit."""
        snapshot = getattr(self.stdout_file, "snapshot_text", None)
        if snapshot is None:
            raise RuntimeError("owned process stdout does not support live snapshots")
        return str(snapshot())

    def _observe(self, message: JobMessage) -> None:
        if message.kind == "empty":
            return
        pid = message.pid
        if not pid:
            self._observation_gaps.append(f"{message.kind} message had no PID")
            return
        if message.kind == "new":
            self._new_message_count += 1
            existing = self._observations.get(pid)
            if existing is not None:
                if pid != self.metadata.pid or existing.saw_new:
                    self._observation_gaps.append(f"duplicate NEW_PROCESS for PID {pid}")
                    return
                existing.saw_new = True
                return
            handle = self.adapter.open_observation_process(pid, self.job)
            if handle is None:
                # A very short-lived child can exit between delivery of the
                # exact Job's NEW_PROCESS packet and OpenProcess. Retain the
                # packet identity: a matching EXIT_PROCESS plus Job accounting
                # is authoritative membership evidence even though no handle
                # survived long enough to expose an exit code.
                observation = _Observation(None, owned=True)
                observation.saw_new = True
                self._observations[pid] = observation
                return
            observation = _Observation(handle, owned=True)
            observation.saw_new = True
            self._observations[pid] = observation
            return
        observation = self._observations.get(pid)
        if observation is None:
            self._observation_gaps.append(f"{message.kind} for unobserved PID {pid}")
        elif observation.saw_exit:
            self._observation_gaps.append(f"duplicate exit for PID {pid}")
        else:
            observation.saw_exit = True

    def _drain_ready_messages(self) -> bool:
        saw_empty = False
        while True:
            message = self.adapter.next_job_message(self.completion_port, self.completion_key, 0.0)
            if message is None:
                return saw_empty
            self._observe(message)
            if message.kind == "empty":
                saw_empty = True

    def _finish_evidence(self, accounting: JobAccounting) -> int:
        root_exit = self.adapter.process_exit_code(self.process)
        if root_exit is None:
            self._observation_gaps.append("root exit code unavailable after ACTIVE_PROCESS_ZERO")
            root_exit = self.termination_token if self._termination_invoked else 1
        codes: list[int] = []
        for pid, observation in self._observations.items():
            if observation.handle is None:
                if not observation.saw_exit:
                    self._observation_gaps.append(
                        f"packet-only PID {pid} lacked its EXIT_PROCESS observation"
                    )
                elif self._termination_invoked:
                    self._observation_gaps.append(
                        f"packet-only PID {pid} had no verified exit code after termination"
                    )
                continue
            code = self.adapter.process_exit_code(observation.handle)
            if code is None:
                self._observation_gaps.append(f"exit code unavailable for PID {pid}")
            else:
                codes.append(code)
            # EXIT_PROCESS completion packets are delivery telemetry, just like
            # ACTIVE_PROCESS_ZERO: TerminateJobObject can make accounting reach
            # zero and every verified process handle expose its final exit code
            # without Windows ever delivering every per-PID EXIT packet. The
            # ownership authority is the earlier NEW_PROCESS packet, a handle
            # opened for that exact PID and verified inside this Job, matching
            # total-process accounting, zero active processes, and a readable
            # final code for every retained handle. Never invent an exit code;
            # an unavailable handle result still records a hard gap above.
        coverage = (
            accounting.active_processes == 0
            and len(self._observations) == accounting.total_processes
            and all(
                pid == self.metadata.pid or observation.saw_new
                for pid, observation in self._observations.items()
            )
            and not self._observation_gaps
        )
        if not self._termination_invoked:
            evidence = TerminationEvidence.NOT_INVOKED_NATURAL
        elif not coverage:
            if not all(
                pid == self.metadata.pid or observation.saw_new
                for pid, observation in self._observations.items()
            ):
                self._observation_gaps.append(
                    "a descendant lacked its required NEW_PROCESS observation"
                )
            if len(self._observations) != accounting.total_processes:
                self._observation_gaps.append(
                    "observation/accounting mismatch "
                    f"({len(self._observations)} != {accounting.total_processes})"
                )
            evidence = TerminationEvidence.INDETERMINATE
        elif self.termination_token in codes:
            evidence = TerminationEvidence.INVOKED_AFFECTED
        else:
            evidence = TerminationEvidence.INVOKED_NO_EFFECT
        with self._state_lock:
            self._termination_evidence = evidence
            self._final_accounting = accounting
            self._completed = True
        return root_exit

    def communicate_tree(
        self,
        *,
        tree_timeout: float = 30.0,
        kill_after_root: bool = False,
        root_exit_grace: float = 0.0,
        runtime_deadline: float | None = None,
        on_poll: Callable[[], None] | None = None,
    ) -> tuple[int, str, str]:
        with self._communication_lock:
            if root_exit_grace < 0:
                raise ValueError("root_exit_grace must be non-negative")
            if not self._resumed and not self._termination_requested.is_set():
                raise RuntimeError("owned process has not been resumed")
            deadline: float | None = None
            root_exit_observed_at: float | None = None
            accounting: JobAccounting | None = None
            next_poll = 0.0
            while True:
                if runtime_deadline is not None and time.monotonic() >= runtime_deadline:
                    raise TimeoutError("owned process runtime deadline expired")
                if on_poll is not None and time.monotonic() >= next_poll:
                    on_poll()
                    next_poll = time.monotonic() + 1.0
                    if runtime_deadline is not None and time.monotonic() >= runtime_deadline:
                        raise TimeoutError("owned process runtime deadline expired")
                if self._termination_requested.is_set() and deadline is None:
                    deadline = time.monotonic() + tree_timeout
                if deadline is not None and time.monotonic() >= deadline:
                    raise TimeoutError("owned process tree did not become empty")
                poll_seconds = _POLL_SECONDS
                if runtime_deadline is not None:
                    poll_seconds = min(poll_seconds, max(0.0, runtime_deadline - time.monotonic()))
                if deadline is not None:
                    poll_seconds = min(poll_seconds, max(0.0, deadline - time.monotonic()))
                finished = False
                with self._operation_lock:
                    message = self.adapter.next_job_message(
                        self.completion_port, self.completion_key, poll_seconds
                    )
                    if message is not None:
                        self._observe(message)

                    # Keep message consumption and accounting synchronized, but
                    # release this lock between polls so the watchdog can sample.
                    accounting = self.adapter.job_accounting(self.job)
                    if (
                        kill_after_root
                        and accounting.active_processes > 0
                        and self.adapter.process_exit_code(self.process) is not None
                    ):
                        if root_exit_observed_at is None:
                            root_exit_observed_at = time.monotonic()
                        if time.monotonic() - root_exit_observed_at >= root_exit_grace:
                            self.request_termination()
                    if accounting.active_processes == 0:
                        self._drain_ready_messages()
                        accounting = self.adapter.job_accounting(self.job)
                        if accounting.active_processes == 0:
                            # ACTIVE_PROCESS_ZERO is queue-delivery telemetry,
                            # not ownership authority. Exact verified process
                            # handles and zero Job accounting are sufficient.
                            finished = True
                    if (
                        not finished
                        and self._termination_requested.is_set()
                        and not self._termination_invoked
                    ):
                        self._drain_ready_messages()
                        accounting = self.adapter.job_accounting(self.job)
                        if accounting.active_processes > 0:
                            self.adapter.terminate_job(self.job, self.termination_token)
                            self._termination_invoked = True
                if finished:
                    break
                # Yield to accounting observers waiting for the operation lock
                # before beginning the next bounded completion-port poll.
                time.sleep(0)
            assert accounting is not None
            with self._operation_lock:
                root_exit = self._finish_evidence(accounting)
            return root_exit, self._read(self.stdout_file), self._read(self.stderr_file)

    def terminate_tree(self, *, tree_timeout: float = 30.0) -> None:
        del tree_timeout
        self.request_termination()

    @staticmethod
    def _read(stream: Any) -> str:
        text = getattr(stream, "text", None)
        if text is not None:
            return str(text())
        stream.flush()
        stream.seek(0)
        return stream.read().decode("utf-8", errors="replace")

    def close(self) -> None:
        with self._communication_lock, self._operation_lock:
            if self._closed:
                return
            self._closed = True
            for observation in self._observations.values():
                if observation.owned and observation.handle is not None:
                    self.adapter.close_handle(observation.handle)
            for handle in (self.thread, self.process, self.completion_port, self.job):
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

    def snapshot_text(self) -> str:
        """Copy bytes drained so far; bytearray snapshotting is atomic under the GIL."""
        if self.error is not None:
            raise RuntimeError(f"owned process output pipe failed: {self.error}") from self.error
        return bytes(self.data).decode("utf-8", errors="replace")

    def close(self) -> None:
        stdin_write = getattr(self, "stdin_write", None)
        if stdin_write is not None:
            self.stdin_write = None
            self.api.CloseHandle(stdin_write)
        if self.handle is None:
            return
        self.api.CloseHandle(self.handle)
        self.handle = None


class OwnedProcessLauncher:
    def __init__(
        self,
        adapter: Win32Adapter | None = None,
        *,
        identity_lookup: Callable[[int], ProcessInfo | None] = process_info,
    ) -> None:
        self.adapter = adapter or _PyWin32Adapter()
        self.identity_lookup = identity_lookup

    def start(
        self,
        owner_name: str,
        argv: tuple[str, ...],
        *,
        environment: Mapping[str, str] | None = None,
        stdin_pipe: bool = False,
    ) -> OwnedProcess:
        job = self.adapter.create_job(owner_name)
        completion_port = process = thread = stdout_file = stderr_file = None
        assigned = False
        completion_key = secrets.randbits(63) | 1
        termination_token = secrets.randbits(30) | 0x40000000
        try:
            completion_port = self.adapter.create_completion_port()
            self.adapter.associate_completion_port(job, completion_port, completion_key)
            options = {"stdin_pipe": True} if stdin_pipe else {}
            process, thread, pid, stdout_file, stderr_file = self.adapter.create_suspended(
                argv, environment=environment, **options
            )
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
                completion_port=completion_port,
                completion_key=completion_key,
                process=process,
                thread=thread,
                metadata=metadata,
                stdout_file=stdout_file,
                stderr_file=stderr_file,
                termination_token=termination_token,
            )
        except Exception:
            if process is not None and not assigned:
                self.adapter.terminate_process(process, 1)
            for handle in (thread, process, completion_port, job):
                if handle is not None:
                    self.adapter.close_handle(handle)
            for stream in (stdout_file, stderr_file):
                if stream is not None:
                    stream.close()
            raise

    def start_attested(
        self,
        owner_name: str,
        argv: tuple[str, ...],
        *,
        terminal_data_dir: str | Path,
        lease_sha256: str,
        journal_path: str | Path,
        report_path: str | Path,
        journal_mode: str = "append",
        environment: Mapping[str, str] | None = None,
    ) -> tuple[OwnedProcess, SpawnOriginIdentity]:
        """Start one owned tree and snapshot only facts known at that spawn."""
        process = self.start(owner_name, argv, environment=environment)
        try:
            origin = snapshot_spawn_origin(
                owner_name=owner_name,
                metadata=process.metadata,
                terminal_data_dir=terminal_data_dir,
                lease_sha256=lease_sha256,
                journal_path=journal_path,
                report_path=report_path,
                journal_mode=journal_mode,
            )
        except Exception:
            process.request_termination()
            process.resume()
            process.communicate_tree()
            process.close()
            raise
        return process, origin

    def owner_exists(self, owner_name: str) -> bool:
        return self.adapter.owner_exists(owner_name)

    def terminate_authenticated_owner(
        self,
        owner_name: str,
        *,
        expected: ProcessInfo,
        expected_fingerprint: str,
        exit_code: int,
    ) -> bool:
        """Terminate only when the persisted root still owns the named Job."""
        actual = self.identity_lookup(expected.pid)
        if actual is None:
            raise RuntimeError("persisted root PID identity is unavailable")
        rebound = ProcessInfo(
            actual.pid, actual.executable_path, actual.command_line,
            expected.started_at_utc, actual.parent_pid,
        )
        if (
            actual.pid != expected.pid
            or not same_executable(actual.executable_path, expected.executable_path)
            or actual.command_line != expected.command_line
            or process_fingerprint(rebound) != expected_fingerprint
        ):
            raise RuntimeError("persisted root PID identity is foreign")
        return self.adapter.terminate_named_job(owner_name, expected.pid, exit_code)


__all__ = [
    "JobAccounting",
    "JobMessage",
    "OwnedProcess",
    "OwnedProcessLauncher",
    "OwnedProcessMetadata",
    "PostRunArtifactEvidence",
    "SpawnOriginIdentity",
    "TerminationEvidence",
    "Win32Adapter",
    "owned_artifact_composite_sha256",
    "seal_post_run_artifacts",
    "snapshot_spawn_origin",
]
