"""Tests for the Strategy Tester process-control launcher (PR2, Phase 2).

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
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from rtb.registry.models import Mode, TerminalConfig
from rtb.tester import process
from rtb.tester.errors import GuardRefusal, ProcessLaunchError
from rtb.tester.guard import ApprovedTarget

_RESEARCH_PREFIX = "C:/MT5/Research-"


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
        assert call.command[1:] == ["/config:job.ini"]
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
