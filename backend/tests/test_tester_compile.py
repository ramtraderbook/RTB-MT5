"""Tests for EA compilation via MetaEditor (PR3, Phase 2).

Covers spec `ea-compilation` scenarios: compile passes through the
guard, successful compile verifies `.ex5` produced, compile errors
surfaced from logs — plus the orchestrator-mandated RED tests for this
PR: a derived MetaEditor path that resolves outside the research
prefix fails closed, success requires BOTH "0 errors" in the log AND
the `.ex5` artifact, compile errors surface as `CompileError` (never a
silent success), and the exit code is never used as the success
signal (`check_exit_code=False` path — MetaEditor's exit code is a
compiled-file COUNT, not a success/failure flag).

`FakeCompileRunner` here is a real, standalone `ProcessRunner` double
(not a mock) — like PR2's `FakeRunner`, it implements the same
`run()` signature production code uses. As a real MetaEditor would, it
produces its outcome via FILESYSTEM SIDE EFFECTS (writing the compile
log and, on success, the `.ex5`) rather than stdout, so every test
below exercises `compile_ea()` completely without spawning any real
MetaEditor/terminal.

These are the MANDATORY RED tests: written before
`rtb.tester.compile` existed, they fail at collection/import time
(`ModuleNotFoundError`) until `compile.py` is implemented (task 3.5).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from rtb.registry.loader import TerminalRegistry
from rtb.registry.models import Mode, TerminalConfig
from rtb.tester import compile as tester_compile
from rtb.tester import process
from rtb.tester.errors import CompileError, GuardRefusal
from rtb.tester.guard import ApprovedTarget, approve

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


def _registry(*terminals: TerminalConfig) -> TerminalRegistry:
    return TerminalRegistry(list(terminals))


@dataclass
class RecordedCall:
    command: list[str]
    cwd: Path
    timeout: float


class FakeCompileRunner:
    """`ProcessRunner` double simulating MetaEditor's real behavior:
    it writes the compile log (UTF-16LE, per `process.read_utf16le_log`
    conventions) and, when configured to, the `.ex5` artifact — both as
    filesystem side effects, never stdout. `command` always contains
    `/compile:<mq5>` and `/log:<logfile>` (this module's contract), so
    this double reads those exact args to know where to write."""

    def __init__(
        self,
        *,
        log_content: str,
        write_ex5: bool,
        exit_code: int = 0,
    ) -> None:
        self.log_content = log_content
        self.write_ex5 = write_ex5
        self.exit_code = exit_code
        self.calls: list[RecordedCall] = []

    def run(self, command, *, cwd: Path, timeout: float) -> process.ProcessResult:
        self.calls.append(RecordedCall(command=list(command), cwd=Path(cwd), timeout=timeout))

        compile_arg = next(arg for arg in command if arg.startswith("/compile:"))
        log_arg = next(arg for arg in command if arg.startswith("/log:"))
        mq5_path = Path(compile_arg.removeprefix("/compile:"))
        log_path = Path(log_arg.removeprefix("/log:"))

        log_path.write_text(self.log_content, encoding="utf-16-le")
        if self.write_ex5:
            mq5_path.with_suffix(".ex5").write_bytes(b"fake-compiled-bytecode")

        return process.ProcessResult(
            exit_code=self.exit_code, stdout="", stderr="", timed_out=False
        )


def _identity_realpath(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make `os.path.realpath` a no-op for both `compile.py` and
    `process.py` — the derived/approved paths in these tests are
    already lexically canonical and inside the prefix, so realpath
    resolution should not change the outcome for tests that are not
    specifically about the traversal/realpath check itself."""
    monkeypatch.setattr(tester_compile.os.path, "realpath", lambda path: path)


class TestCompileRequiresGuardApproval:
    """Spec scenario: compile targeting `audit_readonly` refused,
    MetaEditor never launched (task 3.1)."""

    def test_compile_targeting_audit_readonly_never_reaches_compile_ea(
        self, tmp_path: Path
    ) -> None:
        darwinex_demo = _terminal(
            "darwinex_demo",
            mode=Mode.AUDIT_READONLY,
            path="C:/MT5/darwinex_demo/terminal64.exe",
        )
        registry = _registry(darwinex_demo)
        fake_runner = FakeCompileRunner(log_content="0 errors, 0 warnings\n", write_ex5=True)

        with pytest.raises(GuardRefusal, match="darwinex_demo"):
            approved = approve(registry, "darwinex_demo")
            tester_compile.compile_ea(
                approved,
                tmp_path / "MyEA.mq5",
                runner=fake_runner,
                research_prefix=_RESEARCH_PREFIX,
            )

        assert fake_runner.calls == []

    def test_compile_requires_an_approved_target_not_a_raw_string(
        self, tmp_path: Path
    ) -> None:
        fake_runner = FakeCompileRunner(log_content="0 errors, 0 warnings\n", write_ex5=True)

        with pytest.raises(TypeError, match="ApprovedTarget"):
            tester_compile.compile_ea(
                "C:/MT5/Research-01/terminal64.exe",  # type: ignore[arg-type]
                tmp_path / "MyEA.mq5",
                runner=fake_runner,
            )

        assert fake_runner.calls == []


class TestDerivedMetaeditorPathFailsClosedOutsideResearchPrefix:
    """MANDATORY RED test: a derived MetaEditor path that resolves
    outside the research prefix fails closed — no spawn, no bypass,
    regardless of the fact that it was derived from an
    already-approved terminal's own directory."""

    def test_realpath_outside_prefix_refuses_and_never_invokes_runner(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved = _approved()
        monkeypatch.setattr(
            tester_compile.os.path,
            "realpath",
            lambda path: "C:/MT5/Darwinex-Real/metaeditor64.exe",
        )
        fake_runner = FakeCompileRunner(log_content="0 errors, 0 warnings\n", write_ex5=True)

        with pytest.raises(GuardRefusal, match="prefix"):
            tester_compile.compile_ea(
                approved,
                tmp_path / "MyEA.mq5",
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=_RESEARCH_PREFIX,
                timeout=30,
            )

        assert fake_runner.calls == []

    def test_realpath_traversal_out_of_prefix_refuses(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Same shape, but the mismatch simulates a resolved
        symlink/junction rather than a hand-picked constant — mirrors
        `test_tester_process.py`'s equivalent traversal-simulation
        test for `launch()` itself."""
        approved = _approved()
        monkeypatch.setattr(
            tester_compile.os.path,
            "realpath",
            lambda path: path.replace("Research-01", "..\\Darwinex-Real"),
        )
        fake_runner = FakeCompileRunner(log_content="0 errors, 0 warnings\n", write_ex5=True)

        with pytest.raises(GuardRefusal, match="prefix"):
            tester_compile.compile_ea(
                approved,
                tmp_path / "MyEA.mq5",
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=_RESEARCH_PREFIX,
                timeout=30,
            )

        assert fake_runner.calls == []


class TestSuccessfulCompileVerifiesEx5Produced:
    """Spec scenarios: successful compile verifies `.ex5` produced
    (task 3.2); exit 0 but no `.ex5` -> failure, exit code not trusted
    alone (task 3.3)."""

    def test_zero_errors_and_ex5_exists_succeeds(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        mq5_path = tmp_path / "MyEA.mq5"
        fake_runner = FakeCompileRunner(
            log_content="0 errors, 0 warnings\n", write_ex5=True, exit_code=0
        )

        ex5_path = tester_compile.compile_ea(
            approved,
            mq5_path,
            runner=fake_runner,
            cwd=tmp_path / "job",
            research_prefix=_RESEARCH_PREFIX,
            timeout=30,
        )

        assert ex5_path == mq5_path.with_suffix(".ex5")
        assert ex5_path.exists()
        assert len(fake_runner.calls) == 1

    def test_zero_exit_but_no_ex5_produced_is_a_failure(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        mq5_path = tmp_path / "MyEA.mq5"
        fake_runner = FakeCompileRunner(
            log_content="0 errors, 0 warnings\n", write_ex5=False, exit_code=0
        )

        with pytest.raises(CompileError, match="output verification failed"):
            tester_compile.compile_ea(
                approved,
                mq5_path,
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=_RESEARCH_PREFIX,
                timeout=30,
            )

        assert not mq5_path.with_suffix(".ex5").exists()


class TestExitCodeIsNeverTheSuccessSignal:
    """MANDATORY RED test: MetaEditor's exit code is a compiled-file
    COUNT, not a success/failure flag (design's "Success detection"
    decision) — `compile_ea()` always calls
    `process.launch(..., check_exit_code=False)`, so a non-zero exit
    code with a clean log and a produced `.ex5` still succeeds, and a
    zero exit code with errors in the log still fails."""

    def test_nonzero_exit_code_with_clean_log_and_ex5_still_succeeds(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        mq5_path = tmp_path / "MyEA.mq5"
        # exit_code=5 here stands in for "5 files compiled" (MetaEditor's
        # real exit-code semantics), never "failure".
        fake_runner = FakeCompileRunner(
            log_content="0 errors, 0 warnings\n", write_ex5=True, exit_code=5
        )

        ex5_path = tester_compile.compile_ea(
            approved,
            mq5_path,
            runner=fake_runner,
            cwd=tmp_path / "job",
            research_prefix=_RESEARCH_PREFIX,
            timeout=30,
        )

        assert ex5_path == mq5_path.with_suffix(".ex5")

    def test_zero_exit_code_with_errors_in_log_still_fails(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        mq5_path = tmp_path / "MyEA.mq5"
        fake_runner = FakeCompileRunner(
            log_content=(
                "MyEA.mq5(10,5) : error 123: 'x' - undeclared identifier\n"
                "1 errors, 0 warnings\n"
            ),
            write_ex5=False,
            exit_code=0,
        )

        with pytest.raises(CompileError):
            tester_compile.compile_ea(
                approved,
                mq5_path,
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=_RESEARCH_PREFIX,
                timeout=30,
            )


class TestCompileErrorsSurfacedFromLogs:
    """Spec scenario: MetaEditor log with an error line -> `CompileError`
    includes the extracted error message(s), never a silent success
    (task 3.4)."""

    def test_error_line_in_log_is_extracted_into_compile_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        mq5_path = tmp_path / "MyEA.mq5"
        error_line = "MyEA.mq5(10,5) : error 123: 'x' - undeclared identifier"
        fake_runner = FakeCompileRunner(
            log_content=f"{error_line}\n1 errors, 0 warnings\n",
            write_ex5=False,
        )

        with pytest.raises(CompileError) as exc_info:
            tester_compile.compile_ea(
                approved,
                mq5_path,
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=_RESEARCH_PREFIX,
                timeout=30,
            )

        assert error_line in str(exc_info.value)

    def test_error_log_never_reports_silent_success(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Even if the (misbehaving) runner also wrote an `.ex5`
        alongside an errored log, a log without "0 errors" MUST still
        raise -- artifact presence never overrides a log reporting
        errors."""
        _identity_realpath(monkeypatch)
        approved = _approved()
        mq5_path = tmp_path / "MyEA.mq5"
        fake_runner = FakeCompileRunner(
            log_content="MyEA.mq5(3,1) : error 456: stray artifact case\n1 errors, 0 warnings\n",
            write_ex5=True,
        )

        with pytest.raises(CompileError, match="error 456"):
            tester_compile.compile_ea(
                approved,
                mq5_path,
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=_RESEARCH_PREFIX,
                timeout=30,
            )


class RealisticFakeCompileRunner:
    """`ProcessRunner` double that faithfully replicates how a REAL
    subprocess resolves a relative path argument: relative to the
    subprocess's OWN `cwd` (the value `run()` receives), never the
    test process's own cwd -- exactly the semantics a real spawned
    MetaEditor has via the OS. The plain `FakeCompileRunner` above
    resolves path args directly against the test process's cwd, which
    happens to coincide with the subprocess cwd in every OTHER test in
    this module (all of which pass an already-absolute `cwd=`) and
    therefore cannot catch a `job_dir` that reaches the runner as a
    RELATIVE path while `compile_ea()` itself checks for the produced
    log using a DIFFERENT resolution -- the real production bug this
    class exists to expose (Engram `rtb-mt5/real-terminal-revalidation`,
    GAP 1)."""

    def __init__(
        self,
        *,
        log_content: str,
        write_ex5: bool,
        exit_code: int = 0,
    ) -> None:
        self.log_content = log_content
        self.write_ex5 = write_ex5
        self.exit_code = exit_code
        self.calls: list[RecordedCall] = []

    def run(self, command, *, cwd: Path, timeout: float) -> process.ProcessResult:
        self.calls.append(RecordedCall(command=list(command), cwd=Path(cwd), timeout=timeout))

        compile_arg = next(arg for arg in command if arg.startswith("/compile:"))
        log_arg = next(arg for arg in command if arg.startswith("/log:"))
        mq5_path_argument = Path(compile_arg.removeprefix("/compile:"))
        log_path_argument = Path(log_arg.removeprefix("/log:"))

        # Real subprocess semantics: a RELATIVE argument resolves
        # against the subprocess's OWN cwd (the `cwd` this run() was
        # called with) -- never the caller/test process's cwd.
        resolved_log_path = (
            log_path_argument
            if log_path_argument.is_absolute()
            else Path(cwd) / log_path_argument
        )
        resolved_mq5_path = (
            mq5_path_argument if mq5_path_argument.is_absolute() else Path(cwd) / mq5_path_argument
        )

        resolved_log_path.parent.mkdir(parents=True, exist_ok=True)
        resolved_log_path.write_text(self.log_content, encoding="utf-16-le")
        if self.write_ex5:
            resolved_mq5_path.with_suffix(".ex5").write_bytes(b"fake-compiled-bytecode")

        return process.ProcessResult(
            exit_code=self.exit_code, stdout="", stderr="", timed_out=False
        )


class TestJobDirAbsolutizedForRealSubprocessCompatibility:
    """MANDATORY RED test for the real production bug found during
    real-terminal re-validation (Engram
    `rtb-mt5/real-terminal-revalidation`, GAP 1): with the DEFAULT
    relative `jobs_root`, `compile_ea()` failed to absolutize its own
    `job_dir` before building the `/log:<log_path>` argument and
    checking for it afterward -- unlike `backtest.py`'s
    `run_backtest()` and `process.launch()` itself, both of which
    always call `.absolute()` on `job_dir` before use. Because
    `process.launch()` DOES absolutize the subprocess `cwd` it hands
    the runner, a REAL MetaEditor process resolves the (still
    relative) `/log:` argument against that ABSOLUTE cwd -- landing at
    a different location than the one `compile_ea()` itself checks
    for afterward (which was built from the original, un-absolutized
    `job_dir`) -- producing a FALSE `CompileError('MetaEditor produced
    no log')` even though MetaEditor compiled successfully. Confirmed
    live against a real terminal; an already-absolute `cwd=` masks the
    bug in every other test in this module, which is why a dedicated
    Fake that honors real subprocess cwd-relative resolution is needed
    to catch it here."""

    def test_default_relative_jobs_root_produces_absolute_log_path(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        mq5_dir = tmp_path / "ea_source"
        mq5_dir.mkdir()
        mq5_path = mq5_dir / "MyEA.mq5"

        # An arbitrary process cwd, deliberately DIFFERENT from where
        # the default relative `jobs_root` would land if resolved
        # against some other directory -- mirrors invoking
        # `compile_ea()` (via `run_research_pipeline`) from an
        # arbitrary working directory in production.
        arbitrary_cwd = tmp_path / "arbitrary_invocation_dir"
        arbitrary_cwd.mkdir()
        monkeypatch.chdir(arbitrary_cwd)

        fake_runner = RealisticFakeCompileRunner(
            log_content="0 errors, 0 warnings\n", write_ex5=True
        )

        ex5_path = tester_compile.compile_ea(
            approved,
            mq5_path,
            runner=fake_runner,
            research_prefix=_RESEARCH_PREFIX,
            timeout=30,
            # `cwd` intentionally omitted -- exercises the DEFAULT
            # relative `jobs_root` branch, the exact code path
            # `run_research_pipeline` uses in production.
        )

        assert len(fake_runner.calls) == 1
        call = fake_runner.calls[0]
        log_arg = next(arg for arg in call.command if arg.startswith("/log:"))
        log_path_argument = Path(log_arg.removeprefix("/log:"))

        assert log_path_argument.is_absolute(), (
            "compile_ea() handed the runner a RELATIVE /log: path even "
            "with the default relative jobs_root -- this is the "
            "production bug: a real MetaEditor process resolves a "
            "relative /log: argument against its OWN (already "
            "absolutized) subprocess cwd, landing somewhere "
            "compile_ea()'s own post-launch check never looks."
        )
        assert call.cwd.is_absolute()
        assert log_path_argument.parent == call.cwd, (
            "the /log: path handed to the runner and the subprocess "
            "cwd process.launch() actually used must be the SAME "
            "absolute location -- otherwise a real MetaEditor process "
            "and compile_ea()'s own post-launch check disagree on "
            "where the log lives."
        )

        assert ex5_path == mq5_path.with_suffix(".ex5")
        assert ex5_path.exists()


class TestCompileInvokesMetaeditorViaProcessLaunch:
    """Confirms the actual compile flags contract (design's Key
    Contracts: `/compile:<mq5>` `/log:<logfile>`) and that the derived
    MetaEditor executable — never `approved.path` (terminal64.exe)
    itself — is what gets spawned."""

    def test_command_uses_compile_and_log_flags_against_derived_metaeditor(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        mq5_path = tmp_path / "MyEA.mq5"
        fake_runner = FakeCompileRunner(log_content="0 errors, 0 warnings\n", write_ex5=True)

        tester_compile.compile_ea(
            approved,
            mq5_path,
            runner=fake_runner,
            cwd=tmp_path / "job",
            research_prefix=_RESEARCH_PREFIX,
            timeout=30,
        )

        assert len(fake_runner.calls) == 1
        call = fake_runner.calls[0]
        executable = Path(call.command[0])
        assert executable.name == process.METAEDITOR_EXECUTABLE_NAME
        assert executable.parent == Path(approved.path).parent
        assert call.command[1] == f"/compile:{mq5_path}"
        assert call.command[2] == f"/log:{tmp_path / 'job' / 'compile.log'}"
        assert call.timeout == 30
