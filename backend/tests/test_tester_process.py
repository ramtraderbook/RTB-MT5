"""Tests for the Strategy Tester process-control launcher (PR2, Phase 2;
PR5/WU-2, Phase 4 — process-tree kill + terminal isolation).

Covers spec `tester-process-control` scenarios: dependency-injected
launch (`FakeRunner` only, zero real terminals), timeout enforcement,
per-job isolated working directories, and non-zero exit surfaced (not
swallowed). Also covers the PR2 FORWARD CONSTRAINT recorded in Engram
`rtb-mt5/phase2-guard-hardening` (adversarial-review finding #3,
before this launcher was built): `launch()` requires an
`ApprovedTarget` — never a raw string — and independently re-verifies
`os.path.realpath(approved.path)` against the research prefix AT SPAWN
TIME, never trusting that a token's path is still valid.

`FakeRunner` here is a real, standalone `ProcessRunner` double (not a
mock) — it implements the same `run()` signature production code uses,
so every test below exercises `launch()` completely without spawning
any real terminal. `TestSubprocessRunner` is the sole exception: it
directly unit-tests the production `ProcessRunner` using a trivial
Python subprocess (never `terminal64.exe`/`metaeditor64.exe`) so the
real `subprocess.run` wiring itself is proven correct once, in
isolation.

These are the MANDATORY RED tests (tasks 2.7-2.10 plus this PR's
explicit type/spawn-time-reverification/timeout/non-zero-exit
requirements): written before `rtb.tester.process` existed, they fail
at collection/import time (`ModuleNotFoundError`) until `process.py` is
implemented (task 2.11).

`TestProcessTreeKillOnTimeout`, `TestBoundedDrainNeverHangs`,
`TestForeignProcessNeverTargeted`, and `TestRefuseForeignPidGuard`
(PR5/WU-2, Phase 4, tasks 4.1-4.2) are the MANDATORY RED tests for the
CRITICAL terminal-isolation incident (Engram
`rtb-mt5/terminal-isolation-process-kill`): a prior real-terminal
validation killed the user's OTHER, unrelated MT5 terminal (a
live-strategy terminal) by using `taskkill /IM terminal64.exe` — an
image-name kill that terminates EVERY installation, not just the one
this system spawned. These tests use only dummy Python child processes
spawned by the test itself — never a real MT5 terminal — and prove:
(1) our own spawned process TREE is fully terminated on timeout via a
PID-scoped `taskkill /T /F /PID <our pid>`, with no orphaned
descendants; (2) the post-kill drain is time-bounded so the timeout
path itself can never hang, even if the tree-kill fails to reach a
descendant; (3) a process this system did NOT spawn is never touched,
even while a same-process-run timeout/kill is in flight; (4) the
internal kill-target guard clause refuses (raises) rather than ever
invoking `kill_tree` on a PID that does not match the one this system
itself spawned.

`TestForeignTerminalPreflightRefusesAndNeverKills`,
`TestOwnTrackedPidPreflightBoundedWaitThenRefuse`,
`TestNoRunningTerminalPreflightProceeds`, and
`TestPreflightEnumerationIsReadOnly` (Phase 4c
`phase-4c-real-terminal-compat`, PR4, tasks 4.1-4.2) are the MANDATORY
RED tests for the isolation-safe already-running-terminal preflight —
the SAME incident's forward-looking safeguard: enumeration feeds ONLY
a refusal decision, never a kill/wait-then-kill decision. Every test
below injects a fake `ProcessLister` (`_FakeProcessLister`) — NO real
MT5 terminal is enumerated or spawned by any of these. The autouse
`_no_real_process_enumeration` and `_reset_spawned_pids_registry`
fixtures below also protect every PRE-EXISTING test in this file: they
call `process.launch()` without injecting a `process_lister` at all,
which (by design) now falls back to the production
`PowerShellProcessLister` — and `_approved()`'s literal path
(`C:/MT5/Research-01/terminal64.exe`) is not a made-up placeholder, it
is the ACTUAL install path of the real research terminal from the
incident, so a real, unpatched default here would make this entire
file's outcome depend on whether that real terminal happens to be
running on this machine at test time.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import pytest

from rtb.registry.models import Mode, TerminalConfig
from rtb.tester import process
from rtb.tester.errors import (
    ForeignTerminalRunningError,
    GuardRefusal,
    ProcessEnumerationError,
    ProcessLaunchError,
)
from rtb.tester.guard import ApprovedTarget

_RESEARCH_PREFIX = "C:/MT5/Research-"

# Captured at import time, BEFORE this file's own autouse
# `_no_real_process_enumeration` fixture (below) ever patches
# `process.PowerShellProcessLister` to a fake double — `TestPowerShellProcessLister`
# needs the REAL production class, not whatever the autouse safety net
# has swapped the module attribute to for a given test.
_REAL_POWERSHELL_PROCESS_LISTER = process.PowerShellProcessLister


class _FakeClock:
    """Deterministic, test-only stand-in for both `time.monotonic` and
    `time.sleep` (phase-4c review backlog, CONFIRMED-SEVERE fix #2:
    `_wait_for_own_pid_to_free` now tracks genuine wall-clock elapsed
    time via `time.monotonic()`, so a test proving the bound terminates
    without waiting real wall-clock time must fake BOTH functions
    consistently — faking `sleep` alone, as before this fix, would
    leave `monotonic()` reading the REAL system clock, turning every
    "fast" test into a real ~30s wait). `sleep()` advances the fake
    clock by exactly the requested duration; `monotonic()` reads it
    back — together they let a test simulate an arbitrary amount of
    "wall-clock time", including time attributed to a slow
    `lister.list_processes()` call, without ever actually waiting."""

    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _patch_fake_clock(monkeypatch: pytest.MonkeyPatch) -> _FakeClock:
    clock = _FakeClock()
    monkeypatch.setattr(process.time, "sleep", clock.sleep)
    monkeypatch.setattr(process.time, "monotonic", clock.monotonic)
    return clock


def _terminal(
    terminal_id: str = "research_01",
    *,
    path: str = "C:/MT5/Research-01/terminal64.exe",
    mode: Mode = Mode.RESEARCH,
) -> TerminalConfig:
    return TerminalConfig(id=terminal_id, path=path, mode=mode, installed=True)


def _approved(**kwargs: object) -> ApprovedTarget:
    return ApprovedTarget(_terminal(**kwargs), research_prefix=_RESEARCH_PREFIX)


@dataclass
class RecordedCall:
    command: list[str]
    cwd: Path
    timeout: float


class FakeRunner:
    """Records every `run()` call and returns a caller-configured
    canned `ProcessResult` (spec requirement "Launch is
    dependency-injected"). No real subprocess is ever spawned by this
    class."""

    def __init__(self, result: process.ProcessResult) -> None:
        self.result = result
        self.calls: list[RecordedCall] = []

    def run(self, command, *, cwd: Path, timeout: float) -> process.ProcessResult:
        self.calls.append(RecordedCall(command=list(command), cwd=Path(cwd), timeout=timeout))
        return self.result


def _identity_realpath(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make `os.path.realpath` inside `process.py` a no-op — the
    approved path is already lexically canonical and inside the
    prefix, so realpath resolution should not change the outcome for
    tests that are not specifically about the traversal/realpath
    check itself."""
    monkeypatch.setattr(process.os.path, "realpath", lambda path: path)


class _FakeProcessLister:
    """Real, standalone `ProcessLister` double (not a mock) — records
    every `list_processes()` call and returns a caller-configured
    canned list of `(pid, exe_path)` pairs. Deliberately has NO other
    method: `ProcessLister` exposes exactly one capability
    (`list_processes`), so a fake implementing nothing else structurally
    proves production code never reaches for anything beyond read-only
    enumeration on it (MANDATORY RED test: "Enumeration is read-only";
    calling anything else on this double would raise `AttributeError`)."""

    def __init__(self, processes: Sequence[tuple[int, str]] = ()) -> None:
        self._processes = list(processes)
        self.calls: list[str] = []

    def list_processes(self, image_name: str) -> list[tuple[int, str]]:
        self.calls.append(image_name)
        return list(self._processes)


@pytest.fixture(autouse=True)
def _no_real_process_enumeration(monkeypatch: pytest.MonkeyPatch) -> None:
    """Autouse safety net for EVERY test in this file: replaces the
    production `PowerShellProcessLister` `process.launch()` falls back
    to when no `process_lister` is injected with a harmless
    empty-result double.

    Without this, every pre-existing test below (calling
    `process.launch()` without injecting a `process_lister`) would shell
    out to a REAL PowerShell `Get-CimInstance` query against the real
    machine on every call — and `_approved()`'s literal test path
    (`C:/MT5/Research-01/terminal64.exe`) is the ACTUAL install path of
    the real research terminal documented in incident Engram
    `rtb-mt5/terminal-isolation-process-kill`, not a made-up
    placeholder. If that real terminal happens to be running on this
    machine while this suite executes, every one of those tests would
    non-deterministically raise `ForeignTerminalRunningError` instead of
    exercising what they actually test. Tests that specifically exercise
    the preflight below inject their OWN explicit `process_lister` (a
    `_FakeProcessLister`), which takes priority over this default."""
    monkeypatch.setattr(process, "PowerShellProcessLister", lambda: _FakeProcessLister())


@pytest.fixture(autouse=True)
def _reset_spawned_pids_registry():
    """Autouse: `_SPAWNED_PIDS` is process-wide, append-only module
    state (see its own docstring in `process.py`) — reset it before AND
    after every test in this file so a PID registered by one test can
    never leak into another test's own-vs-foreign preflight
    determination."""
    process._SPAWNED_PIDS.clear()
    yield
    process._SPAWNED_PIDS.clear()


class TestLaunchRequiresApprovedTarget:
    """Mandatory RED test: `launch()` cannot be called with a raw
    string/path — only an `ApprovedTarget` — type/contract enforced."""

    def test_raw_string_path_rejected(self) -> None:
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        with pytest.raises(TypeError, match="ApprovedTarget"):
            process.launch(
                "C:/MT5/Research-01/terminal64.exe",  # type: ignore[arg-type]
                runner=fake_runner,
                timeout=5,
            )

        assert fake_runner.calls == []

    def test_none_rejected(self) -> None:
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        with pytest.raises(TypeError, match="ApprovedTarget"):
            process.launch(None, runner=fake_runner, timeout=5)  # type: ignore[arg-type]

        assert fake_runner.calls == []


class TestSpawnTimeRealpathReVerification:
    """Mandatory RED test: independent of whatever `guard.approve()`
    already checked, `launch()` re-verifies
    `os.path.realpath(approved.path)` against the research prefix AT
    SPAWN TIME and fails closed if it no longer matches — the FORWARD
    CONSTRAINT from `rtb-mt5/phase2-guard-hardening`."""

    def test_realpath_outside_prefix_refuses_and_never_invokes_runner(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved = _approved()
        monkeypatch.setattr(
            process.os.path,
            "realpath",
            lambda path: "C:/MT5/Darwinex-Real/terminal64.exe",
        )
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        with pytest.raises(GuardRefusal, match="prefix"):
            process.launch(
                approved, runner=fake_runner, timeout=5, research_prefix=_RESEARCH_PREFIX
            )

        assert fake_runner.calls == []

    def test_realpath_traversal_out_of_prefix_refuses(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Same shape, but the mismatch simulates a resolved
        symlink/junction landing outside the prefix rather than a
        hand-picked constant — the check must not depend on WHY
        realpath differs from the approved path."""
        approved = _approved()
        monkeypatch.setattr(
            process.os.path,
            "realpath",
            lambda path: path.replace("Research-01", "..\\Darwinex-Real"),
        )
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        with pytest.raises(GuardRefusal, match="prefix"):
            process.launch(
                approved, runner=fake_runner, timeout=5, research_prefix=_RESEARCH_PREFIX
            )

        assert fake_runner.calls == []


class TestValidLaunchInvokesRunner:
    """Mandatory RED test: with the injected fake runner, a valid
    launch invokes the runner with the realpath'd executable and
    honors timeout — no real terminal needed."""

    def test_valid_launch_invokes_runner_with_realpath_executable_and_timeout(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="ok", stderr="", timed_out=False)
        )

        result = process.launch(
            approved,
            runner=fake_runner,
            args=["/config:job.ini"],
            cwd=tmp_path,
            timeout=42,
            research_prefix=_RESEARCH_PREFIX,
        )

        assert result.exit_code == 0
        assert len(fake_runner.calls) == 1
        call = fake_runner.calls[0]
        assert call.command[0] == approved.path
        # `/portable` is appended by default (PR2, Phase 4c
        # `phase-4c-real-terminal-compat`) — see
        # `TestPortableFlagOnLaunchCommand` below for the dedicated
        # RED test.
        assert call.command[1:] == ["/config:job.ini", "/portable"]
        assert call.timeout == 42
        assert call.cwd == tmp_path

    def test_default_runner_is_subprocess_runner_when_not_injected(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Proves the production wiring (`launch()` defaults to
        `SubprocessRunner` when no `runner` is injected) without ever
        touching a real subprocess: `SubprocessRunner` itself is
        replaced with a spy double for this one test."""
        _identity_realpath(monkeypatch)
        constructed: list[str] = []
        invoked: list[tuple[object, Path, float]] = []

        class _SpySubprocessRunner:
            def __init__(self) -> None:
                constructed.append("constructed")

            def run(self, command, *, cwd: Path, timeout: float) -> process.ProcessResult:
                invoked.append((command, cwd, timeout))
                return process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)

        monkeypatch.setattr(process, "SubprocessRunner", _SpySubprocessRunner)
        approved = _approved()

        process.launch(approved, cwd=tmp_path, timeout=5, research_prefix=_RESEARCH_PREFIX)

        assert constructed == ["constructed"]
        assert len(invoked) == 1


class TestPortableFlagOnLaunchCommand:
    """MANDATORY RED test (PR2, Phase 4c `phase-4c-real-terminal-compat`,
    task 2.2/2.6): `/portable` is present on every launch command by
    default — required for a portable-install research terminal to
    actually run in portable mode (real-terminal-confirmed fix,
    incident Engram `rtb-mt5/terminal-isolation-process-kill`)."""

    def test_portable_flag_present_by_default(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        process.launch(
            approved,
            runner=fake_runner,
            args=["/config:job.ini"],
            cwd=tmp_path,
            timeout=5,
            research_prefix=_RESEARCH_PREFIX,
        )

        assert "/portable" in fake_runner.calls[0].command
        assert fake_runner.calls[0].command[-1] == "/portable"

    def test_portable_flag_can_be_disabled(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        process.launch(
            approved,
            runner=fake_runner,
            cwd=tmp_path,
            timeout=5,
            research_prefix=_RESEARCH_PREFIX,
            portable=False,
        )

        assert "/portable" not in fake_runner.calls[0].command


class TestJobDirectoryIsAlwaysAbsolute:
    """MANDATORY RED test (PR2, task 2.3/2.6): the per-job working
    directory handed to `runner.run()` is always absolute, even when
    built from the (relative-by-default) `DEFAULT_JOBS_ROOT` or an
    explicit relative `cwd` — a relative `cwd` resolves against
    whatever the SPAWNED process's own notion of "relative" is, not
    necessarily this codebase's (real-terminal bug class, incident
    Engram `rtb-mt5/terminal-isolation-process-kill`)."""

    def test_relative_explicit_cwd_is_made_absolute(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        monkeypatch.chdir(tmp_path)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            cwd=Path("relative_job_dir"),
            research_prefix=_RESEARCH_PREFIX,
        )

        assert fake_runner.calls[0].cwd.is_absolute()

    def test_default_jobs_root_derived_dir_is_absolute(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        monkeypatch.chdir(tmp_path)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            jobs_root=Path("relative_jobs_root"),
            research_prefix=_RESEARCH_PREFIX,
        )

        assert fake_runner.calls[0].cwd.is_absolute()


class TestIsolatedJobDirectories:
    """RED test (task 2.9): two jobs on the same terminal get distinct
    directories under `backend/var/tester_jobs/{uuid}/` when the
    caller does not supply an explicit `cwd`."""

    def test_two_jobs_get_distinct_dirs_under_jobs_root(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )
        jobs_root = tmp_path / "tester_jobs"

        process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            research_prefix=_RESEARCH_PREFIX,
            jobs_root=jobs_root,
        )
        process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            research_prefix=_RESEARCH_PREFIX,
            jobs_root=jobs_root,
        )

        assert len(fake_runner.calls) == 2
        first_dir, second_dir = (call.cwd for call in fake_runner.calls)
        assert first_dir != second_dir
        assert first_dir.parent == jobs_root
        assert second_dir.parent == jobs_root
        assert first_dir.is_dir()
        assert second_dir.is_dir()

    def test_explicit_cwd_is_honored_verbatim(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )
        explicit_dir = tmp_path / "caller_chosen_dir"

        process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            cwd=explicit_dir,
            research_prefix=_RESEARCH_PREFIX,
        )

        assert fake_runner.calls[0].cwd == explicit_dir
        assert explicit_dir.is_dir()


class TestTimeoutSurfacedAsError:
    """RED test (task 2.8 + this PR's mandatory timeout requirement):
    a `FakeRunner` reporting `timed_out=True` is surfaced as a clear
    `ProcessLaunchError`, never silently swallowed or returned as a
    normal result."""

    def test_timeout_raises_process_launch_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=None, stdout="", stderr="", timed_out=True)
        )

        with pytest.raises(ProcessLaunchError, match="timed out"):
            process.launch(
                approved,
                runner=fake_runner,
                timeout=1,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
            )

    def test_timeout_raises_even_with_check_exit_code_false(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A timeout is unambiguous failure for every tool this
        launcher spawns — unlike a non-zero exit code (whose meaning
        is tool-specific, e.g. MetaEditor's compiled-file count),
        `check_exit_code=False` never suppresses a timeout."""
        _identity_realpath(monkeypatch)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=None, stdout="", stderr="", timed_out=True)
        )

        with pytest.raises(ProcessLaunchError, match="timed out"):
            process.launch(
                approved,
                runner=fake_runner,
                timeout=1,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
                check_exit_code=False,
            )


class TestNonZeroExitSurfacedAsError:
    """RED test (task 2.10 + this PR's mandatory non-zero-exit
    requirement): a `FakeRunner` returning exit code 1 is surfaced as
    a clear `ProcessLaunchError` carrying the exit code and captured
    logs — never swallowed."""

    def test_non_zero_exit_raises_process_launch_error_with_logs(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(
                exit_code=1, stdout="compiling...", stderr="boom", timed_out=False
            )
        )

        with pytest.raises(ProcessLaunchError, match="1") as exc_info:
            process.launch(
                approved,
                runner=fake_runner,
                timeout=5,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
            )

        assert "boom" in str(exc_info.value)

    def test_check_exit_code_false_returns_result_without_raising(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Documented escape hatch for a later PR (EA compilation):
        MetaEditor's exit code is a compiled-file COUNT, not a
        success/failure flag (design's "Success detection" decision) —
        a caller that knows this may opt out of the default strict
        check and inspect `ProcessResult` itself."""
        _identity_realpath(monkeypatch)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=1, stdout="", stderr="", timed_out=False)
        )

        result = process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            cwd=tmp_path,
            research_prefix=_RESEARCH_PREFIX,
            check_exit_code=False,
        )

        assert result.exit_code == 1
        assert result.timed_out is False


class TestSubprocessRunner:
    """Direct unit tests of the production `ProcessRunner`, using a
    trivial Python subprocess — never `terminal64.exe`/
    `metaeditor64.exe` — to prove the real `subprocess.run` wiring
    itself works. This is the runtime harness boundary for this work
    unit; every other test in this file goes through `FakeRunner`."""

    def test_captures_exit_code_and_stdout(self, tmp_path: Path) -> None:
        runner = process.SubprocessRunner()
        command = [sys.executable, "-c", "print('hello'); raise SystemExit(3)"]

        result = runner.run(command, cwd=tmp_path, timeout=10)

        assert result.exit_code == 3
        assert "hello" in result.stdout
        assert result.timed_out is False

    def test_zero_exit_captured(self, tmp_path: Path) -> None:
        runner = process.SubprocessRunner()
        command = [sys.executable, "-c", "print('done')"]

        result = runner.run(command, cwd=tmp_path, timeout=10)

        assert result.exit_code == 0
        assert "done" in result.stdout
        assert result.timed_out is False

    def test_timeout_is_reported_not_raised(self, tmp_path: Path) -> None:
        runner = process.SubprocessRunner()
        command = [sys.executable, "-c", "import time; time.sleep(5)"]

        result = runner.run(command, cwd=tmp_path, timeout=0.2)

        assert result.timed_out is True
        assert result.exit_code is None


class TestMissingExecutableSurfacesAsProcessLaunchError:
    """MANDATORY RED test (fix `phase-2-tester-hardening`, F4): the
    `subprocess.Popen(...)` call previously sat OUTSIDE any `try:` in
    `SubprocessRunner.run()`, so a non-existent executable (or another
    OS-level spawn fault) raised a raw `FileNotFoundError`/`OSError`
    that escaped the `ProcessLaunchError`/`CompileLaunchError` typed-
    error contract `compile_ea()`/`run_backtest()` callers depend on.
    Uses the REAL `SubprocessRunner` against a genuinely non-existent
    path — no fake, no mock — to prove the actual `Popen` wiring is
    fixed, not just a mocked substitute."""

    def test_nonexistent_executable_raises_process_launch_error_not_raw_oserror(
        self, tmp_path: Path
    ) -> None:
        runner = process.SubprocessRunner()
        command = [
            str(tmp_path / "this_executable_definitely_does_not_exist_rtb.exe"),
            "/some:arg",
        ]

        with pytest.raises(ProcessLaunchError, match="this_executable_definitely_does_not_exist"):
            runner.run(command, cwd=tmp_path, timeout=5)

    def test_pid_is_never_registered_when_popen_itself_fails(self, tmp_path: Path) -> None:
        """Guards the `_register_spawned_pid` ordering: a failed spawn
        must never leave a phantom entry in `_SPAWNED_PIDS` — there is
        no PID to register at all."""
        process._SPAWNED_PIDS.clear()
        runner = process.SubprocessRunner()
        command = [str(tmp_path / "still_does_not_exist_rtb.exe")]

        with pytest.raises(ProcessLaunchError):
            runner.run(command, cwd=tmp_path, timeout=5)

        assert process._SPAWNED_PIDS == {} or all(
            not pids for pids in process._SPAWNED_PIDS.values()
        )


def _pid_is_running(pid: int) -> bool:
    """Test-only helper: is `pid` still a live process, per `tasklist`?

    Deliberately does NOT use `taskkill`/`psutil`/`ctypes` — a plain,
    read-only `tasklist /FI "PID eq <pid>"` query, parsed for the pid
    appearing in its output. Used only to assert outcomes in these
    tests; production code never enumerates or queries processes this
    way."""
    result = subprocess.run(
        ["tasklist", "/FI", f"PID eq {pid}"],
        capture_output=True,
        text=True,
        check=False,
    )
    return str(pid) in result.stdout


class TestProcessTreeKillOnTimeout:
    """MANDATORY RED test (task 4.1): a dummy process TREE — a parent
    Python process that itself spawns a child — is terminated in full
    on timeout via a PID-scoped `taskkill /T /F /PID <our own pid>`.
    No real MT5 terminal is spawned anywhere in this test. Uses the
    REAL (non-injected) production `kill_tree`, so this proves the
    actual Windows `taskkill /T /F` wiring, not just a fake double."""

    def test_parent_and_child_both_terminated_no_orphans(self, tmp_path: Path) -> None:
        parent_pid_file = tmp_path / "parent.pid"
        child_pid_file = tmp_path / "child.pid"
        script = tmp_path / "tree_spawner.py"
        script.write_text(
            "import os, subprocess, sys, time\n"
            f"open(r'{parent_pid_file}', 'w').write(str(os.getpid()))\n"
            "child = subprocess.Popen([sys.executable, '-c', "
            "'import time; time.sleep(120)'])\n"
            f"open(r'{child_pid_file}', 'w').write(str(child.pid))\n"
            "time.sleep(120)\n",
            encoding="utf-8",
        )

        runner = process.SubprocessRunner()
        started = time.monotonic()
        result = runner.run([sys.executable, str(script)], cwd=tmp_path, timeout=1.5)
        elapsed = time.monotonic() - started

        assert result.timed_out is True
        assert result.exit_code is None
        # Bounded: real timeout(1.5) + real drain(<=10.0) + generous margin —
        # never anywhere close to the dummy children's own 120s sleep.
        assert elapsed < 20.0

        parent_pid = int(parent_pid_file.read_text())
        child_pid = int(child_pid_file.read_text())
        assert not _pid_is_running(parent_pid), "parent (our own spawned PID) still alive"
        assert not _pid_is_running(child_pid), "child (orphaned descendant) still alive"


class TestBoundedDrainNeverHangs:
    """MANDATORY RED test (task 4.2): even when the injected `kill_tree`
    fails to actually terminate anything (simulating a `taskkill`
    failure or a descendant a real kill could not reach), the post-kill
    drain still returns within a bounded time — the timeout path itself
    can never hang. Uses a short injected `drain_timeout` so the test
    itself stays fast while still proving boundedness, not just
    production's 10.0s default."""

    def test_drain_returns_within_bound_even_when_kill_tree_is_a_noop(
        self, tmp_path: Path
    ) -> None:
        recorded_pids: list[int] = []

        def _noop_kill_tree(pid: int) -> None:
            # Simulates a `taskkill` that silently failed to reach the
            # process tree — production must still bound the drain.
            recorded_pids.append(pid)

        runner = process.SubprocessRunner(kill_tree=_noop_kill_tree, drain_timeout=0.3)
        long_sleep = [sys.executable, "-c", "import time; time.sleep(120)"]

        try:
            started = time.monotonic()
            result = runner.run(long_sleep, cwd=tmp_path, timeout=0.2)
            elapsed = time.monotonic() - started

            assert result.timed_out is True
            assert elapsed < 5.0, "drain must be bounded even when kill_tree is a no-op"
            assert len(recorded_pids) == 1
        finally:
            # Test-only cleanup: our injected kill_tree deliberately did
            # nothing, so the dummy process is still alive — kill it for
            # real here so the test does not leak a lingering process.
            for pid in recorded_pids:
                subprocess.run(
                    ["taskkill", "/T", "/F", "/PID", str(pid)],
                    capture_output=True,
                    text=True,
                    check=False,
                )


class TestForeignProcessNeverTargeted:
    """MANDATORY RED test: a process this system did NOT spawn (a
    stand-in for the user's OTHER, unrelated MT5 terminal from the
    incident) is never touched, even while a DIFFERENT, our-own-spawned
    process is independently timed out and its tree killed. Proves the
    isolation invariant empirically, not just by code inspection."""

    def test_foreign_process_survives_our_own_timeout_kill(self, tmp_path: Path) -> None:
        foreign = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            cwd=str(tmp_path),
        )
        try:
            runner = process.SubprocessRunner()
            ours = [sys.executable, "-c", "import time; time.sleep(120)"]

            result = runner.run(ours, cwd=tmp_path, timeout=1.0)

            assert result.timed_out is True
            assert foreign.poll() is None, (
                "a process this system did not spawn was touched by our "
                "own timeout/kill handling — this is exactly the "
                "terminal-isolation violation from the incident"
            )
            assert _pid_is_running(foreign.pid), "foreign process must remain alive"
        finally:
            foreign.kill()
            foreign.wait(timeout=10)


class TestRefuseForeignPidGuard:
    """MANDATORY RED test: the internal guard clause that gates every
    `kill_tree` call site refuses (raises `ProcessLaunchError`) rather
    than ever invoking `kill_tree` on a PID that does not match the
    exact PID this system itself spawned. This is a structural
    belt-and-braces check — in production the two values are always
    equal by construction — but it must fail loudly, not silently
    proceed, if a future refactor ever breaks that invariant."""

    def test_mismatched_pid_raises_and_never_calls_kill_tree(self) -> None:
        with pytest.raises(ProcessLaunchError, match="refus"):
            process._refuse_if_not_own_spawn(999999, spawned_pid=1)

    def test_matching_pid_does_not_raise(self) -> None:
        process._refuse_if_not_own_spawn(4242, spawned_pid=4242)


class TestForeignTerminalPreflightRefusesAndNeverKills:
    """MANDATORY RED test (task 4.1, PR4, Phase 4c
    `phase-4c-real-terminal-compat`): a FOREIGN, untracked terminal64.exe
    already running against our target executable causes an immediate
    refusal — `ForeignTerminalRunningError` — and a kill-spy proves the
    foreign process is NEVER touched: this is detect-and-refuse ONLY,
    never detect-and-kill (CRITICAL isolation invariant, incident Engram
    `rtb-mt5/terminal-isolation-process-kill`)."""

    def test_foreign_running_terminal_raises_and_kill_is_never_invoked(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        foreign_lister = _FakeProcessLister(processes=[(9999, approved.path)])
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )
        kill_spy_calls: list[int] = []
        monkeypatch.setattr(process, "kill_tree", lambda pid: kill_spy_calls.append(pid))

        with pytest.raises(ForeignTerminalRunningError):
            process.launch(
                approved,
                runner=fake_runner,
                timeout=5,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
                process_lister=foreign_lister,
            )

        assert kill_spy_calls == [], "the foreign process must NEVER be killed"
        assert fake_runner.calls == [], "nothing must be spawned once a foreign conflict is found"
        assert foreign_lister.calls == ["terminal64.exe"]

    def test_foreign_terminal_error_is_a_process_launch_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`ForeignTerminalRunningError` is a `ProcessLaunchError`
        subtype — a caller that already handles the general launch
        failure family catches this too, without needing to know the
        specific subtype up front."""
        _identity_realpath(monkeypatch)
        approved = _approved()
        foreign_lister = _FakeProcessLister(processes=[(9999, approved.path)])
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        with pytest.raises(ProcessLaunchError):
            process.launch(
                approved,
                runner=fake_runner,
                timeout=5,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
                process_lister=foreign_lister,
            )

    def test_running_process_for_a_different_install_is_ignored(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A running terminal64.exe that exists but whose executable
        path does NOT match our own target (a different install
        entirely — e.g. the user's separate `C:\\Program Files`
        live-strategy terminal from the incident) is not a conflict at
        all: it never matches, is never even considered foreign, and is
        simply ignored."""
        _identity_realpath(monkeypatch)
        approved = _approved()
        other_install_lister = _FakeProcessLister(
            processes=[(1234, "C:/Program Files/MetaTrader 5/terminal64.exe")]
        )
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        result = process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            cwd=tmp_path,
            research_prefix=_RESEARCH_PREFIX,
            process_lister=other_install_lister,
        )

        assert result.exit_code == 0
        assert len(fake_runner.calls) == 1


class TestOwnTrackedPidPreflightBoundedWaitThenRefuse:
    """MANDATORY RED test (task 4.2, PR4): when the already-running
    process IS a PID this system itself previously spawned and tracks
    (an in-flight prior job against the SAME executable), the preflight
    MAY wait for it rather than refusing outright — but the wait is
    BOUNDED: if the tracked PID is still busy once the bound expires,
    the launch is refused. `time.sleep`/`time.monotonic` are both
    monkeypatched to a deterministic `_FakeClock` so these tests prove
    the bound genuinely terminates (does not hang) without actually
    waiting real wall-clock time."""

    def test_bounded_wait_then_refuse_when_still_busy(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        _patch_fake_clock(monkeypatch)
        approved = _approved()
        process._register_spawned_pid(approved.path, 4242)
        still_busy_lister = _FakeProcessLister(processes=[(4242, approved.path)])
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        with pytest.raises(ProcessLaunchError, match="4242"):
            process.launch(
                approved,
                runner=fake_runner,
                timeout=5,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
                process_lister=still_busy_lister,
            )

        assert fake_runner.calls == []
        # A genuine bounded WAIT (multiple re-polls), not a single
        # immediate check-and-refuse.
        assert still_busy_lister.calls.count("terminal64.exe") > 1

    def test_own_tracked_pid_is_not_the_foreign_error_subtype(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A busy-own-PID refusal is a plain `ProcessLaunchError` — NOT
        `ForeignTerminalRunningError` — the two situations are distinct
        and callers may want to tell them apart."""
        _identity_realpath(monkeypatch)
        _patch_fake_clock(monkeypatch)
        approved = _approved()
        process._register_spawned_pid(approved.path, 7777)
        still_busy_lister = _FakeProcessLister(processes=[(7777, approved.path)])
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        with pytest.raises(ProcessLaunchError) as exc_info:
            process.launch(
                approved,
                runner=fake_runner,
                timeout=5,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
                process_lister=still_busy_lister,
            )

        assert not isinstance(exc_info.value, ForeignTerminalRunningError)

    def test_bounded_wait_proceeds_once_pid_frees_up(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Mirror-image happy path: our own tracked PID frees up
        partway through the bounded wait, and the launch proceeds
        normally instead of refusing."""
        _identity_realpath(monkeypatch)
        _patch_fake_clock(monkeypatch)
        approved = _approved()
        process._register_spawned_pid(approved.path, 5151)
        poll_count = {"n": 0}

        class _FreesUpAfterTwoPollsLister:
            def list_processes(self, image_name: str) -> list[tuple[int, str]]:
                poll_count["n"] += 1
                if poll_count["n"] <= 2:
                    return [(5151, approved.path)]
                return []

        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        result = process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            cwd=tmp_path,
            research_prefix=_RESEARCH_PREFIX,
            process_lister=_FreesUpAfterTwoPollsLister(),
        )

        assert result.exit_code == 0
        assert len(fake_runner.calls) == 1
        assert poll_count["n"] > 2


class TestNoRunningTerminalPreflightProceeds:
    """MANDATORY RED test (PR4 happy path): when the injected
    `ProcessLister` reports no matching running process at all, the
    preflight is a no-op and `launch()` proceeds exactly as it did
    before this PR — proves the preflight doesn't accidentally block
    the normal, no-conflict case."""

    def test_empty_process_list_launch_proceeds_normally(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        empty_lister = _FakeProcessLister(processes=[])
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="ok", stderr="", timed_out=False)
        )

        result = process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            cwd=tmp_path,
            research_prefix=_RESEARCH_PREFIX,
            process_lister=empty_lister,
        )

        assert result.exit_code == 0
        assert len(fake_runner.calls) == 1
        assert empty_lister.calls == ["terminal64.exe"]

    def test_default_process_lister_is_powershell_process_lister_when_not_injected(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Proves the production wiring (`launch()` defaults to
        `PowerShellProcessLister` when no `process_lister` is injected)
        without ever shelling out for real: `PowerShellProcessLister`
        itself is replaced with a spy double for this one test only,
        overriding this file's own autouse safety-net fixture."""
        _identity_realpath(monkeypatch)
        constructed: list[str] = []
        queried: list[str] = []

        class _SpyPowerShellProcessLister:
            def __init__(self) -> None:
                constructed.append("constructed")

            def list_processes(self, image_name: str) -> list[tuple[int, str]]:
                queried.append(image_name)
                return []

        monkeypatch.setattr(process, "PowerShellProcessLister", _SpyPowerShellProcessLister)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            cwd=tmp_path,
            research_prefix=_RESEARCH_PREFIX,
        )

        assert constructed == ["constructed"]
        assert queried == ["terminal64.exe"]


class TestPreflightEnumerationIsReadOnly:
    """MANDATORY RED test: the `ProcessLister` protocol exposes ONLY
    `list_processes` — the preflight has no way to ask an injected
    lister to terminate anything, structurally, not just by
    convention."""

    def test_process_lister_protocol_has_no_termination_method(self) -> None:
        protocol_members = {name for name in dir(process.ProcessLister) if not name.startswith("_")}
        assert "list_processes" in protocol_members
        forbidden_substrings = ("kill", "terminate", "stop", "signal", "close")
        assert not any(
            substring in member.lower()
            for member in protocol_members
            for substring in forbidden_substrings
        ), protocol_members

    def test_only_list_processes_is_ever_called_on_the_injected_lister(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        lister = _FakeProcessLister(processes=[(9999, approved.path)])
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        with pytest.raises(ForeignTerminalRunningError):
            process.launch(
                approved,
                runner=fake_runner,
                timeout=5,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
                process_lister=lister,
            )

        # `_FakeProcessLister` defines no method other than
        # `list_processes` — calling anything else on it would have
        # raised `AttributeError` before this point; `.calls` records
        # exactly what WAS invoked.
        assert lister.calls == ["terminal64.exe"]


class TestPowerShellProcessLister:
    """Runtime-harness test (Work Unit Evidence): the production
    `PowerShellProcessLister` genuinely shells out to a REAL
    `Get-CimInstance Win32_Process` query — never a fake here — but only
    ever asked about either a distinctive, essentially guaranteed-absent
    image name, or the CURRENT Python interpreter's own image name (a
    real, known-running process this test itself IS), so this proves
    the real read-only wiring parses cleanly without depending on any
    actual MT5 process, real or otherwise, being installed or running."""

    def test_no_matching_process_returns_empty_list(self) -> None:
        # Deliberately `_REAL_POWERSHELL_PROCESS_LISTER`, NOT
        # `process.PowerShellProcessLister` — this file's own autouse
        # `_no_real_process_enumeration` fixture patches the latter to a
        # fake double for every test in this file; this class is the
        # one deliberate exception that needs the REAL production class.
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        result = lister.list_processes(
            "rtb_mt5_pr4_preflight_test_sentinel_does_not_exist.exe"
        )

        assert result == []

    def test_result_shape_is_pid_exe_path_pairs_for_a_real_running_process(self) -> None:
        """Queries for the CURRENT interpreter's own image name — a
        real, known-running process with a real, known PID — proving
        `PowerShellProcessLister` correctly turns `Get-CimInstance`'s
        real output into `(int pid, str exe_path)` pairs, with zero MT5
        dependency."""
        own_image_name = Path(sys.executable).name

        lister = _REAL_POWERSHELL_PROCESS_LISTER()
        result = lister.list_processes(own_image_name)

        assert all(isinstance(pid, int) and isinstance(exe_path, str) for pid, exe_path in result)
        assert any(pid == os.getpid() for pid, _exe_path in result), (
            f"expected our own PID {os.getpid()} among processes matching "
            f"{own_image_name!r}, got {result}"
        )


class TestPowerShellEnumerationTimeoutSurfacesTypedError:
    """MANDATORY RED test (phase-4c review backlog, CONFIRMED-SEVERE
    fix #2): the underlying `Get-CimInstance` subprocess call
    previously had NO timeout at all — a hung WMI/CIM query would hang
    the entire preflight (and therefore `launch()`) indefinitely before
    the runner ever ran. A `subprocess.TimeoutExpired` now surfaces as
    a typed `ProcessEnumerationError`, never a raw `TimeoutExpired`
    leaking past this module's boundary, and never a hang."""

    def test_timeout_expired_surfaces_as_process_enumeration_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _hangs(command, **kwargs):
            raise subprocess.TimeoutExpired(cmd=command, timeout=kwargs.get("timeout", 15))

        monkeypatch.setattr(process.subprocess, "run", _hangs)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        with pytest.raises(ProcessEnumerationError, match="timed out"):
            lister.list_processes("terminal64.exe")

    def test_timeout_bound_is_passed_to_subprocess_run(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        captured: dict[str, object] = {}

        def _record(command, **kwargs):
            captured.update(kwargs)
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

        monkeypatch.setattr(process.subprocess, "run", _record)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        lister.list_processes("terminal64.exe")

        assert captured.get("timeout") == process.PROCESS_ENUMERATION_TIMEOUT_SECONDS


class TestPowerShellEnumerationFailsClosedOnFailure:
    """MANDATORY RED test (phase-4c review backlog, CONFIRMED-SEVERE
    fix #3): the preflight previously failed OPEN on an enumeration
    failure (`check=False`, return code/stderr ignored) — a non-zero
    PowerShell exit or a missing `powershell.exe` was silently treated
    as an empty (falsely "nothing running") process list. Enumeration
    failure must now raise `ProcessEnumerationError` instead — fail
    CLOSED, never silently proceed as if no conflicting process
    exists."""

    def test_non_zero_exit_raises_process_enumeration_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _failing(command, **_kwargs):
            return subprocess.CompletedProcess(command, 1, stdout="", stderr="access denied")

        monkeypatch.setattr(process.subprocess, "run", _failing)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        with pytest.raises(ProcessEnumerationError, match="access denied"):
            lister.list_processes("terminal64.exe")

    def test_missing_powershell_executable_raises_process_enumeration_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _missing(*_args, **_kwargs):
            raise FileNotFoundError("powershell not found")

        monkeypatch.setattr(process.subprocess, "run", _missing)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        with pytest.raises(ProcessEnumerationError, match="powershell"):
            lister.list_processes("terminal64.exe")


class TestMalformedEnumerationRowFailsClosed:
    """MANDATORY RED test (fix `phase-2-tester-hardening`, F6; hardened
    R2-F6 after a confirmed availability regression). The prior
    row-parsing loop silently `continue`d past a row lacking `"|"`, an
    empty executable path, or a non-int PID. But the CIM query is
    already filtered by `Name='<image_name>'`, so ANY non-empty row it
    returns PROVES a matching image IS running — silently dropping a
    STRUCTURALLY unparseable row (no `"|"` at all, a non-integer PID)
    makes an unverifiable-but-non-empty result read as "nothing
    running", the exact fail-OPEN class `ProcessEnumerationError`
    exists elsewhere in this class to prevent. An EMPTY/whitespace
    `ExecutablePath`, however, is NORMAL documented WMI behavior (a
    process running as a different user, elevated, or exiting mid-scan)
    — R2-F6 SKIPS such a row instead of raising, since a path-less row
    can never be path-matched to our own target and the F6 fix's
    original blanket raise instead hard-blocked every `launch()`
    system-wide whenever an unrelated terminal64.exe install merely
    happened to be running. Only a genuinely EMPTY `stdout` is the
    OTHER legitimate "no processes" outcome."""

    def test_row_missing_pipe_separator_raises_process_enumeration_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _malformed(command, **_kwargs):
            return subprocess.CompletedProcess(
                command, 0, stdout="this is not a valid row at all\n", stderr=""
            )

        monkeypatch.setattr(process.subprocess, "run", _malformed)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        with pytest.raises(ProcessEnumerationError):
            lister.list_processes("terminal64.exe")

    def test_row_with_empty_executable_path_is_skipped_not_raised(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """R2-F6: an empty `ExecutablePath` is normal WMI behavior for a
        path-less row (different user/elevated/exiting) — SKIPPED, never
        raised, since it can never be path-matched to our own target."""

        def _empty_path_row(command, **_kwargs):
            return subprocess.CompletedProcess(command, 0, stdout="4242|\n", stderr="")

        monkeypatch.setattr(process.subprocess, "run", _empty_path_row)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        assert lister.list_processes("terminal64.exe") == []

    def test_empty_executable_path_row_excluded_among_well_formed_rows(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A path-less row must be dropped WITHOUT poisoning the rest of
        an otherwise well-formed result."""

        def _mixed(command, **_kwargs):
            return subprocess.CompletedProcess(
                command,
                0,
                stdout="4242|\n7777|C:/MT5/Research-02/terminal64.exe\n",
                stderr="",
            )

        monkeypatch.setattr(process.subprocess, "run", _mixed)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        assert lister.list_processes("terminal64.exe") == [
            (7777, "C:/MT5/Research-02/terminal64.exe")
        ]

    def test_row_with_non_integer_pid_raises_process_enumeration_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _malformed(command, **_kwargs):
            return subprocess.CompletedProcess(
                command, 0, stdout="not-a-pid|C:/MT5/Research-01/terminal64.exe\n", stderr=""
            )

        monkeypatch.setattr(process.subprocess, "run", _malformed)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        with pytest.raises(ProcessEnumerationError):
            lister.list_processes("terminal64.exe")

    def test_one_malformed_row_among_well_formed_ones_still_fails_closed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A single unparseable row must poison the whole result — a
        partial parse that silently drops just the bad row would still
        under-report what is genuinely running."""

        def _mixed(command, **_kwargs):
            return subprocess.CompletedProcess(
                command,
                0,
                stdout="4242|C:/MT5/Research-01/terminal64.exe\nmalformed-row-no-pipe\n",
                stderr="",
            )

        monkeypatch.setattr(process.subprocess, "run", _mixed)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        with pytest.raises(ProcessEnumerationError):
            lister.list_processes("terminal64.exe")

    def test_genuinely_empty_stdout_returns_empty_list_not_an_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The legitimate "nothing running" outcome — a truly empty
        query result — must still return `[]`, never raise."""

        def _empty(command, **_kwargs):
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

        monkeypatch.setattr(process.subprocess, "run", _empty)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        assert lister.list_processes("terminal64.exe") == []

    def test_blank_lines_alone_return_empty_list_not_an_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Whitespace-only output (e.g. the query's own trailing
        newline(s)) is not a row at all — still a legitimate empty
        result, not a parse failure."""

        def _blank(command, **_kwargs):
            return subprocess.CompletedProcess(command, 0, stdout="\n\n  \n", stderr="")

        monkeypatch.setattr(process.subprocess, "run", _blank)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        assert lister.list_processes("terminal64.exe") == []

    def test_well_formed_rows_still_parse_unchanged(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _well_formed(command, **_kwargs):
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=(
                    "4242|C:/MT5/Research-01/terminal64.exe\n"
                    "7777|C:/MT5/Research-02/terminal64.exe\n"
                ),
                stderr="",
            )

        monkeypatch.setattr(process.subprocess, "run", _well_formed)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        result = lister.list_processes("terminal64.exe")

        assert result == [
            (4242, "C:/MT5/Research-01/terminal64.exe"),
            (7777, "C:/MT5/Research-02/terminal64.exe"),
        ]

    def test_unrelated_null_path_terminal64_row_does_not_block_launch(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Regression test (R2-F6): an UNRELATED `terminal64.exe`
        install sharing the same bare image name but reporting a NULL/
        empty `ExecutablePath` (different user, elevated, or exiting
        mid-scan) must never hard-block `launch()` against OUR OWN,
        genuinely clear target — this is the exact cross-install
        scenario the over-broad F6 `raise` regressed on: pre-F6 it was
        `continue`d with zero effect, and the preflight only ever
        matches conflicts by realpath-casefolded PATH (see
        `_preflight_refuse_if_already_running`), so a path-less row can
        never be attributed to our target in the first place."""
        _identity_realpath(monkeypatch)
        approved = _approved()

        def _null_path_row(command, **_kwargs):
            return subprocess.CompletedProcess(command, 0, stdout="9999|\n", stderr="")

        monkeypatch.setattr(process.subprocess, "run", _null_path_row)
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="ok", stderr="", timed_out=False)
        )

        result = process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            cwd=tmp_path,
            research_prefix=_RESEARCH_PREFIX,
            process_lister=_REAL_POWERSHELL_PROCESS_LISTER(),
        )

        assert result.exit_code == 0
        assert len(fake_runner.calls) == 1


class TestImageNameValidationRejectsInjectionAttempts:
    """MANDATORY RED test (phase-4c review backlog, CONFIRMED-SEVERE
    fix #4): `image_name` was interpolated directly into the
    PowerShell `-Command` string with NO validation — a hostile
    registry/executable-path filename containing a quote/`$`/backtick
    could inject PowerShell, the ONE runtime path that could have
    defeated the never-kill terminal-isolation invariant. Every such
    value must be rejected with a typed error BEFORE it is ever
    interpolated — `subprocess.run` must never even be called."""

    @pytest.mark.parametrize(
        "hostile_image_name",
        [
            "evil.exe'; Remove-Item C:\\ -Recurse -Force #",
            'evil"; Stop-Process -Name terminal64 #',
            "evil$($env:COMPUTERNAME).exe",
            "evil`whoami`.exe",
            "../terminal64.exe",
            "sub/dir/terminal64.exe",
            "sub\\dir\\terminal64.exe",
        ],
    )
    def test_hostile_image_name_rejected_before_subprocess_run(
        self, hostile_image_name: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[object] = []
        monkeypatch.setattr(process.subprocess, "run", lambda *a, **k: calls.append((a, k)))
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        with pytest.raises(ProcessEnumerationError):
            lister.list_processes(hostile_image_name)

        assert calls == [], "a hostile image_name must never reach subprocess.run"

    def test_plain_image_names_are_accepted(self) -> None:
        # Validation alone — never actually enumerates — just proves
        # legitimate plain filenames still pass.
        process._validate_image_name("terminal64.exe")
        process._validate_image_name("metaeditor64.exe")
        process._validate_image_name("python.exe")

    def test_trailing_newline_is_rejected(self) -> None:
        """MANDATORY RED test (phase-4c softening-pass fix, item D): a
        trailing `$` anchor (used with `re.match`) still permits
        exactly one trailing `\\n` before the match position — so
        `"terminal64.exe\\n"` previously passed validation. Switched to
        `fullmatch()`, which requires the entire string to be
        consumed."""
        with pytest.raises(ProcessEnumerationError):
            process._validate_image_name("terminal64.exe\n")


class TestWaitForOwnPidAccountsForListerCallDuration:
    """MANDATORY RED test (phase-4c review backlog, CONFIRMED-SEVERE
    fix #2, second bullet): `_wait_for_own_pid_to_free` must be bounded
    in GENUINE wall-clock time — a slow `lister.list_processes()` call
    itself (e.g. a real enumeration taking several seconds) must count
    toward `OWN_TERMINAL_WAIT_BOUND_SECONDS`, not just an
    assumed-instant `OWN_TERMINAL_WAIT_POLL_SECONDS` constant per
    iteration regardless of how long the call actually took."""

    def test_slow_enumeration_calls_count_toward_the_wait_bound(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        clock = _patch_fake_clock(monkeypatch)

        class _SlowLister:
            def __init__(self) -> None:
                self.calls = 0

            def list_processes(self, image_name: str) -> list[tuple[int, str]]:
                self.calls += 1
                # Each enumeration call itself "takes" 20s of wall-clock
                # time — a genuinely slow real PowerShell call, well
                # under its own `PROCESS_ENUMERATION_TIMEOUT_SECONDS`
                # bound but still substantial.
                clock.now += 20.0
                return [(4242, "x")]

        slow_lister = _SlowLister()

        result = process._wait_for_own_pid_to_free(
            4242, lister=slow_lister, image_name="terminal64.exe"
        )

        assert result is False
        # With `OWN_TERMINAL_WAIT_BOUND_SECONDS` == 30 and each call
        # consuming 20s of real wall-clock time (plus the 1s poll
        # sleep), only 1-2 calls can ever fit inside the bound once the
        # call's own duration is genuinely accounted for — a bug that
        # ignored call duration would have allowed up to 30 calls
        # (bound / poll-interval), regardless of how slow each one was.
        assert slow_lister.calls <= 2


class TestSpawnedPidsRegistryIsPrunedOnExit:
    """MANDATORY RED test (phase-4c review backlog, WARNING fix #5):
    `_SPAWNED_PIDS` was append-only for the lifetime of the Python
    process — a PID that has since exited stayed recorded as "ours"
    forever, so if the OS later reused that exact PID for an unrelated
    FOREIGN process, the preflight would misclassify it as our own
    prior spawn. `SubprocessRunner.run()` must prune its own PID out of
    the registry once the process it spawned has genuinely exited."""

    def test_pid_is_unregistered_after_process_exits_normally(self, tmp_path: Path) -> None:
        runner = process.SubprocessRunner()
        command = [sys.executable, "-c", "print('done')"]

        runner.run(command, cwd=tmp_path, timeout=10)

        tracked = process._SPAWNED_PIDS.get(process._casefold_normalized_path(command[0]), set())
        assert tracked == set(), f"PID should have been pruned after exit, still tracked: {tracked}"

    def test_pid_is_unregistered_after_timeout_kill(self, tmp_path: Path) -> None:
        runner = process.SubprocessRunner()
        command = [sys.executable, "-c", "import time; time.sleep(120)"]

        result = runner.run(command, cwd=tmp_path, timeout=0.5)

        assert result.timed_out is True
        tracked = process._SPAWNED_PIDS.get(process._casefold_normalized_path(command[0]), set())
        assert tracked == set(), (
            f"PID should have been pruned after timeout-kill, still tracked: {tracked}"
        )

    def test_stale_unregistered_pid_is_treated_as_foreign_not_own(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Directly exercises the preflight-level consequence of
        pruning: a PID this system spawned and tracked, but that has
        SINCE exited (simulated here via the same
        `_unregister_spawned_pid` `SubprocessRunner.run()` itself
        calls), must be classified as FOREIGN — not our own — if the OS
        later reuses that PID for an unrelated process."""
        _identity_realpath(monkeypatch)
        approved = _approved()
        process._register_spawned_pid(approved.path, 4242)
        process._unregister_spawned_pid(approved.path, 4242)  # simulates the process exiting
        reused_pid_lister = _FakeProcessLister(processes=[(4242, approved.path)])
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )
        kill_spy_calls: list[int] = []
        monkeypatch.setattr(process, "kill_tree", lambda pid: kill_spy_calls.append(pid))

        with pytest.raises(ForeignTerminalRunningError):
            process.launch(
                approved,
                runner=fake_runner,
                timeout=5,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
                process_lister=reused_pid_lister,
            )

        assert kill_spy_calls == [], "a reused/foreign PID must never be killed either"
        assert fake_runner.calls == []


class TestReadUtf16LeLog:
    """`read_utf16le_log()` is exported for later PRs (EA compilation,
    backtest) — MT5 always writes logs/`.ini`/`.set` files as
    UTF-16LE, never UTF-8 (design's "Encodings" decision). Exercised
    directly here against a fixture file since no real MetaEditor/
    tester log exists yet in this PR2 slice."""

    def test_decodes_utf16le_content(self, tmp_path: Path) -> None:
        log_path = tmp_path / "compile.log"
        log_path.write_text("0 errors, 0 warnings\n", encoding="utf-16-le")

        content = process.read_utf16le_log(log_path)

        assert content == "0 errors, 0 warnings\n"

    def test_utf8_content_does_not_round_trip_as_utf16le(self, tmp_path: Path) -> None:
        """Documents WHY the encoding matters: reading a UTF-16LE file
        as anything else (or vice versa) produces garbage/mojibake,
        not a clean error — this is exactly the MT5 hard requirement
        `read_utf16le_log` exists to honor consistently."""
        log_path = tmp_path / "compile.log"
        log_path.write_text("0 errors, 0 warnings\n", encoding="utf-8")

        content = process.read_utf16le_log(log_path)

        assert content != "0 errors, 0 warnings\n"


class TestLaunchLockSerializesPreflightAndSpawn:
    """MANDATORY tests (fix `phase-2-tester-hardening`, F8): a
    module-level lock now serializes the already-running-terminal
    preflight check against the spawn (`Popen`) + PID-registration step
    that follows it, hardening the check-then-act sequence against a
    future concurrent caller (the current design is single-caller in
    production, so this is defense in depth, not a reachable production
    race today — see `process._LAUNCH_LOCK`'s own docstring). A fully
    deterministic PROOF of cross-thread mutual exclusion IS feasible
    here (unlike some other concurrency concerns in this module) because
    `SubprocessRunner.run()`'s spawn+registration critical section can
    be genuinely blocked by holding the SAME real `threading.Lock` from
    another thread — no timing-dependent sleep/poll race needed."""

    def test_lock_object_exists_and_is_a_real_threading_lock(self) -> None:
        assert isinstance(process._LAUNCH_LOCK, type(threading.Lock()))

    def test_subprocess_runner_spawn_blocks_while_lock_is_externally_held(
        self, tmp_path: Path
    ) -> None:
        runner = process.SubprocessRunner()
        worker_started = threading.Event()
        worker_finished = threading.Event()
        results: dict[str, process.ProcessResult] = {}

        def _worker() -> None:
            worker_started.set()
            # Blocks here until the main thread below releases
            # `_LAUNCH_LOCK` — proving `SubprocessRunner.run()` really
            # does acquire the SAME module-level lock around its own
            # spawn+registration step.
            results["result"] = runner.run(
                [sys.executable, "-c", "print('ok')"], cwd=tmp_path, timeout=10
            )
            worker_finished.set()

        process._LAUNCH_LOCK.acquire()
        try:
            thread = threading.Thread(target=_worker)
            thread.start()
            assert worker_started.wait(timeout=5), "worker thread never started"
            # The worker must NOT have completed (spawned+registered)
            # while this thread still holds the lock.
            assert not worker_finished.wait(timeout=0.5), (
                "SubprocessRunner.run() spawned while _LAUNCH_LOCK was "
                "externally held — the spawn+registration critical "
                "section is not actually serialized by the lock."
            )
        finally:
            process._LAUNCH_LOCK.release()

        thread.join(timeout=5)
        assert worker_finished.is_set()
        assert results["result"].exit_code == 0

    def test_launch_holds_the_lock_across_the_preflight_check(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`launch()` itself must hold `_LAUNCH_LOCK` while running the
        already-running-terminal preflight — proven by having the
        injected `ProcessLister` assert the lock is already held (i.e.
        NOT acquirable non-blocking) at the moment it is called."""
        _identity_realpath(monkeypatch)
        approved = _approved()
        lock_was_held_during_preflight: list[bool] = []

        class _AssertingLister:
            def list_processes(self, image_name: str) -> list[tuple[int, str]]:
                # `Lock.acquire(blocking=False)` returns `False`
                # immediately if the lock is already held elsewhere —
                # here, by `launch()` itself, on this SAME thread. A
                # plain `threading.Lock` is non-reentrant, so this
                # would deadlock if `launch()` were NOT already holding
                # it when this callback runs; `acquire(blocking=False)`
                # avoids that risk while still proving the lock state.
                acquired = process._LAUNCH_LOCK.acquire(blocking=False)
                if acquired:
                    process._LAUNCH_LOCK.release()
                lock_was_held_during_preflight.append(not acquired)
                return []

        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        process.launch(
            approved,
            runner=fake_runner,
            cwd=tmp_path,
            timeout=5,
            research_prefix=_RESEARCH_PREFIX,
            process_lister=_AssertingLister(),
        )

        assert lock_was_held_during_preflight == [True]

    def test_lock_is_released_before_the_bounded_own_pid_wait_begins(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """MANDATORY regression test (fix `phase-2-tester-hardening`,
        R2-F8, both judges CONFIRMED — one CRITICAL): `_LAUNCH_LOCK`
        must NOT be held across the bounded (up to ~30s) own-pid wait
        that `_preflight_refuse_if_already_running` may trigger —
        proven by a SECOND thread genuinely acquiring the lock while
        the FIRST thread's `launch()` call is blocked inside that
        wait's `lister.list_processes()` callback. Uses a real
        `threading.Event` for deterministic synchronization — no
        sleep-polling, and `time.sleep`/`time.monotonic` are faked so
        the wait's own internal bookkeeping never actually waits real
        wall-clock time; only the lister callback itself blocks."""
        _identity_realpath(monkeypatch)
        _patch_fake_clock(monkeypatch)
        approved = _approved()
        process._register_spawned_pid(approved.path, 6161)

        entered_wait_poll = threading.Event()
        release_wait_poll = threading.Event()
        call_count = {"n": 0}

        class _BlockingDuringWaitLister:
            def list_processes(self, image_name: str) -> list[tuple[int, str]]:
                call_count["n"] += 1
                if call_count["n"] == 1:
                    # The FAST enumerate-and-classify preflight check —
                    # still under `_LAUNCH_LOCK` at this point.
                    return [(6161, approved.path)]
                # Every subsequent call comes from
                # `_wait_for_own_pid_to_free`'s bounded poll, which must
                # run OUTSIDE the lock (R2-F8).
                entered_wait_poll.set()
                assert release_wait_poll.wait(timeout=5), "test deadlocked"
                return []

        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )
        results: dict[str, process.ProcessResult] = {}

        def _worker() -> None:
            results["result"] = process.launch(
                approved,
                runner=fake_runner,
                timeout=5,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
                process_lister=_BlockingDuringWaitLister(),
            )

        thread = threading.Thread(target=_worker)
        thread.start()

        assert entered_wait_poll.wait(timeout=5), "worker never reached the own-pid wait"

        # The lock must be acquirable HERE, from the MAIN thread, while
        # the worker thread is still blocked inside the own-pid wait —
        # proving `launch()` already released `_LAUNCH_LOCK` before/for
        # that wait, rather than holding it across the whole ~30s bound.
        acquired = process._LAUNCH_LOCK.acquire(blocking=False)
        try:
            assert acquired, (
                "_LAUNCH_LOCK was still held while the worker thread was "
                "blocked inside the bounded own-pid wait — the wait must "
                "run OUTSIDE the lock (R2-F8)."
            )
        finally:
            if acquired:
                process._LAUNCH_LOCK.release()

        release_wait_poll.set()
        thread.join(timeout=5)
        assert not thread.is_alive(), "worker thread never completed"
        assert results["result"].exit_code == 0
