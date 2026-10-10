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
from rtb.tester.errors import CompileError, CompileLaunchError, GuardRefusal
from rtb.tester.guard import ApprovedTarget, approve

_RESEARCH_PREFIX = "C:/MT5/Research-"

# R2-1 (apply `phase-2-concurrency-hardening`, round 2): the REAL
# MetaEditor `/log:<file>` compile-SUMMARY line shape, confirmed
# against genuine captured artifacts
# (`backend/var/tester_jobs/<job-id>/compile.log`) — `Result: 0 errors,
# N warnings, ... elapsed` at the START of its own line. Success
# detection is anchored to this exact shape, not a free '0 errors'
# substring anywhere in the log. Factored out to a module constant
# purely to keep call sites under the line-length limit.
_CLEAN_COMPILE_LOG = "Result: 0 errors, 0 warnings, 268 ms elapsed, cpu='X64 Regular'\n"


def _terminal(
    terminal_id: str = "research_01",
    *,
    path: str = "C:/MT5/Research-01/terminal64.exe",
    mode: Mode = Mode.RESEARCH,
) -> TerminalConfig:
    return TerminalConfig(id=terminal_id, path=path, mode=mode, installed=True)


def _approved(*, research_prefix: str = _RESEARCH_PREFIX, **kwargs: object) -> ApprovedTarget:
    return ApprovedTarget(_terminal(**kwargs), research_prefix=research_prefix)


def _registry(*terminals: TerminalConfig) -> TerminalRegistry:
    return TerminalRegistry(list(terminals))


def _research_tree(tmp_path: Path) -> tuple[ApprovedTarget, Path]:
    """A shared, IN-TREE research terminal + `.mq5` source directory,
    anchored under `tmp_path` (Judgment Day Phase-9 audit round 2, item
    RC6): `approved.path` and every `mq5_path` a test constructs from
    the returned directory share the SAME `tmp_path`-rooted tree, so
    `compile_ea()`'s own research-tree confinement check (item RC6)
    sees them as genuinely in-tree -- mirroring how a REAL research
    terminal's `.mq5` sources live somewhere under that SAME terminal's
    own directory (e.g. `MQL5/Experts/`). Callers MUST also pass
    `research_prefix=str(tmp_path)` to `compile_ea()` (never the fixed
    `_RESEARCH_PREFIX` literal), so `ApprovedTarget.__init__`'s own
    prefix check and `_derive_metaeditor_target()`'s own re-check both
    still pass against this `tmp_path`-rooted terminal path."""
    terminal_dir = tmp_path / "terminal"
    approved = _approved(
        path=str(terminal_dir / "terminal64.exe"), research_prefix=str(tmp_path)
    )
    experts_dir = terminal_dir / "MQL5" / "Experts"
    experts_dir.mkdir(parents=True, exist_ok=True)
    return approved, experts_dir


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


@pytest.fixture(autouse=True)
def _no_real_process_inventory(monkeypatch: pytest.MonkeyPatch) -> None:
    """Autouse isolation for EVERY test in this file: replaces ONLY the
    production `PowerShellProcessLister.list_processes` OBSERVATION with a
    deterministic synthetic inventory (nothing is reported running).

    Every test below is a FAKE-RUNNER unit test — it injects a
    `ProcessRunner` double and never launches a real MetaEditor — yet
    `compile_ea()` still reaches `process.launch()`, whose
    already-running-terminal preflight constructs
    `PowerShellProcessLister()` whenever no `process_lister` is injected.
    That preflight enumerates THIS target's own image name
    (`metaeditor64.exe`, not `terminal64.exe`), confirming the dependency
    is on the lister seam itself rather than on any one executable. Left
    real, it shells out to a live PowerShell `Get-CimInstance` query
    against the ACTUAL machine on every call, so a genuine MetaEditor or
    terminal running for any unrelated reason — or a fail-closed
    enumeration error/timeout — makes these unit tests fail
    non-deterministically. This is the same hazard
    `test_tester_process.py`'s own `_no_real_process_enumeration`
    fixture closes for that file.

    Deliberately narrow, and that is the point: it patches the METHOD on
    the real production class instead of replacing the class or
    monkeypatching `process.launch()` itself. `launch()` still
    constructs the genuine `PowerShellProcessLister`, and the
    preflight's match classification, foreign-refusal path and own-pid
    bounded wait all still run unchanged. Only the inventory
    observation is synthetic, so every negative/refusal assertion below
    (`fake_runner.calls == []` for a launch refused BEFORE the compile is
    spawned) keeps its full meaning rather than being satisfied by an
    inert `launch()`."""

    def _no_processes(self: object, image_name: str) -> list[tuple[int, str]]:
        return []

    monkeypatch.setattr(process.PowerShellProcessLister, "list_processes", _no_processes)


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
        fake_runner = FakeCompileRunner(log_content=_CLEAN_COMPILE_LOG, write_ex5=True)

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
        fake_runner = FakeCompileRunner(log_content=_CLEAN_COMPILE_LOG, write_ex5=True)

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
        fake_runner = FakeCompileRunner(log_content=_CLEAN_COMPILE_LOG, write_ex5=True)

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
        # In-tree relative to `approved.path` (item RC6's own new
        # confinement check must NOT fire here -- this test targets the
        # SEPARATE, derived-MetaEditor-path traversal check below, so
        # `mq5_path` stays lexically under `Research-01`, never touching
        # real disk (this test never reaches the launch/artifact stage).
        mq5_path = Path("C:/MT5/Research-01/MQL5/Experts/MyEA.mq5")
        monkeypatch.setattr(
            tester_compile.os.path,
            "realpath",
            lambda path: path.replace("Research-01", "..\\Darwinex-Real"),
        )
        fake_runner = FakeCompileRunner(log_content=_CLEAN_COMPILE_LOG, write_ex5=True)

        with pytest.raises(GuardRefusal, match="prefix"):
            tester_compile.compile_ea(
                approved,
                mq5_path,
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
        approved, mq5_dir = _research_tree(tmp_path)
        mq5_path = mq5_dir / "MyEA.mq5"
        fake_runner = FakeCompileRunner(
            log_content=_CLEAN_COMPILE_LOG, write_ex5=True, exit_code=0
        )

        ex5_path = tester_compile.compile_ea(
            approved,
            mq5_path,
            runner=fake_runner,
            cwd=tmp_path / "job",
            research_prefix=str(tmp_path),
            timeout=30,
        )

        assert ex5_path == mq5_path.with_suffix(".ex5")
        assert ex5_path.exists()
        assert len(fake_runner.calls) == 1

    def test_zero_exit_but_no_ex5_produced_is_a_failure(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved, mq5_dir = _research_tree(tmp_path)
        mq5_path = mq5_dir / "MyEA.mq5"
        fake_runner = FakeCompileRunner(
            log_content=_CLEAN_COMPILE_LOG, write_ex5=False, exit_code=0
        )

        with pytest.raises(CompileError, match="output verification failed"):
            tester_compile.compile_ea(
                approved,
                mq5_path,
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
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
        approved, mq5_dir = _research_tree(tmp_path)
        mq5_path = mq5_dir / "MyEA.mq5"
        # exit_code=5 here stands in for "5 files compiled" (MetaEditor's
        # real exit-code semantics), never "failure".
        fake_runner = FakeCompileRunner(
            log_content=_CLEAN_COMPILE_LOG, write_ex5=True, exit_code=5
        )

        ex5_path = tester_compile.compile_ea(
            approved,
            mq5_path,
            runner=fake_runner,
            cwd=tmp_path / "job",
            research_prefix=str(tmp_path),
            timeout=30,
        )

        assert ex5_path == mq5_path.with_suffix(".ex5")

    def test_zero_exit_code_with_errors_in_log_still_fails(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved, mq5_dir = _research_tree(tmp_path)
        mq5_path = mq5_dir / "MyEA.mq5"
        fake_runner = FakeCompileRunner(
            log_content=(
                "MyEA.mq5(10,5) : error 123: 'x' - undeclared identifier\n"
                "Result: 1 errors, 0 warnings, 120 ms elapsed, cpu='X64 Regular'\n"
            ),
            write_ex5=False,
            exit_code=0,
        )

        with pytest.raises(CompileError) as exc_info:
            tester_compile.compile_ea(
                approved,
                mq5_path,
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
            )

        # Item RC1t (round 2, SHOULD): explicit discrimination, not just
        # the base-class assertion `CompileLaunchError` also satisfies.
        assert not isinstance(exc_info.value, CompileLaunchError)


class TestCompileErrorsSurfacedFromLogs:
    """Spec scenario: MetaEditor log with an error line -> `CompileError`
    includes the extracted error message(s), never a silent success
    (task 3.4)."""

    def test_error_line_in_log_is_extracted_into_compile_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved, mq5_dir = _research_tree(tmp_path)
        mq5_path = mq5_dir / "MyEA.mq5"
        error_line = "MyEA.mq5(10,5) : error 123: 'x' - undeclared identifier"
        fake_runner = FakeCompileRunner(
            log_content=(
                f"{error_line}\nResult: 1 errors, 0 warnings, 120 ms elapsed, "
                "cpu='X64 Regular'\n"
            ),
            write_ex5=False,
        )

        with pytest.raises(CompileError) as exc_info:
            tester_compile.compile_ea(
                approved,
                mq5_path,
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
            )

        # Item RC1t (round 2, SHOULD): explicit discrimination.
        assert not isinstance(exc_info.value, CompileLaunchError)
        assert error_line in str(exc_info.value)

    def test_error_log_never_reports_silent_success(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Even if the (misbehaving) runner also wrote an `.ex5`
        alongside an errored log, a log without "0 errors" MUST still
        raise -- artifact presence never overrides a log reporting
        errors."""
        _identity_realpath(monkeypatch)
        approved, mq5_dir = _research_tree(tmp_path)
        mq5_path = mq5_dir / "MyEA.mq5"
        fake_runner = FakeCompileRunner(
            log_content=(
                "MyEA.mq5(3,1) : error 456: stray artifact case\n"
                "Result: 1 errors, 0 warnings, 120 ms elapsed, cpu='X64 Regular'\n"
            ),
            write_ex5=True,
        )

        with pytest.raises(CompileError, match="error 456"):
            tester_compile.compile_ea(
                approved,
                mq5_path,
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
            )

    def test_incomplete_log_with_no_summary_and_no_error_lines_is_launch_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Judgment Day Phase-9 consolidated audit, item 4: a readable
        log lacking BOTH the "0 errors" summary line AND any extracted
        error line (an empty/truncated/mid-write-crashed log) is an
        ENVIRONMENT fault, not a genuine candidate defect -- a
        malformed strategy's own source always yields a log WITH error
        lines. Must raise `CompileLaunchError` (transient, retryable),
        never the terminal base `CompileError`."""
        _identity_realpath(monkeypatch)
        approved, mq5_dir = _research_tree(tmp_path)
        mq5_path = mq5_dir / "MyEA.mq5"
        fake_runner = FakeCompileRunner(
            log_content="MetaEditor started...\n",  # neither summary nor error line
            write_ex5=False,
        )

        with pytest.raises(CompileLaunchError):
            tester_compile.compile_ea(
                approved,
                mq5_path,
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
            )

    def test_summary_only_positive_error_count_is_terminal_compile_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Judgment Day Phase-9 audit round 2, item CF1(a) (MEDIUM,
        reverse regression the item-4 fix introduced): a log whose ONLY
        signal is a POSITIVE-error-count `Result:` summary line, with
        NO itemized per-line detail above it, must still raise the
        terminal `CompileError` -- never the transient `CompileLaunchError`
        the item-4 empty-extraction branch would otherwise wrongly
        select (the old `\\berror\\b` pattern never matched the plural
        "errors" this summary line always uses)."""
        _identity_realpath(monkeypatch)
        approved, mq5_dir = _research_tree(tmp_path)
        mq5_path = mq5_dir / "MyEA.mq5"
        fake_runner = FakeCompileRunner(
            log_content="Result: 3 errors, 0 warnings, 120 ms elapsed, cpu='X64 Regular'\n",
            write_ex5=False,
        )

        with pytest.raises(CompileError) as exc_info:
            tester_compile.compile_ea(
                approved,
                mq5_path,
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
            )

        # Judgment Day Phase-9 audit round 2, item RC1t (SHOULD):
        # `CompileLaunchError` subclasses `CompileError`, so a bare
        # `pytest.raises(CompileError)` alone passes on BOTH the pre-fix
        # (transient) and post-fix (terminal) behavior -- it does not
        # prove this fix. Assert the EXACT type to genuinely discriminate.
        assert not isinstance(exc_info.value, CompileLaunchError)

    def test_bom_prefixed_clean_log_still_succeeds(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Judgment Day Phase-9 audit round 2, item CF1: a leading
        UTF-16 BOM (`U+FEFF`) on the decoded log content must not defeat
        the `^Result:` `MULTILINE` anchor -- a genuine clean "0 errors"
        summary as the log's very first line still succeeds."""
        _identity_realpath(monkeypatch)
        approved, mq5_dir = _research_tree(tmp_path)
        mq5_path = mq5_dir / "MyEA.mq5"
        fake_runner = FakeCompileRunner(
            log_content="\ufeff" + _CLEAN_COMPILE_LOG, write_ex5=True
        )

        ex5_path = tester_compile.compile_ea(
            approved,
            mq5_path,
            runner=fake_runner,
            cwd=tmp_path / "job",
            research_prefix=str(tmp_path),
            timeout=30,
        )

        assert ex5_path == mq5_path.with_suffix(".ex5")


class TestSuccessDetectionRequiresGenuineSummaryLine:
    """M1 (apply `phase-2-concurrency-hardening`), re-anchored in R2-1
    (round 2, CRITICAL fix): `_ZERO_ERRORS_PATTERN` previously matched
    ANY '0 errors' substring anywhere in the whole log — a candidate
    whose source/log contains that text inside an error/message line
    (e.g. via a #pragma message), alongside a genuinely FAILED compile,
    would be misclassified as clean. Success detection is now anchored
    to the REAL MetaEditor `/log:` compile-SUMMARY line shape,
    confirmed against genuine captured artifacts: 'Result: 0 errors, N
    warnings, ... elapsed', at the START of its own line."""

    def test_0_errors_substring_only_inside_a_message_line_is_not_success(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved, mq5_dir = _research_tree(tmp_path)
        mq5_path = mq5_dir / "MyEA.mq5"
        # A genuine compile FAILURE (a real error line, "1 errors"
        # summary) whose log ALSO happens to contain the literal text
        # "0 errors" inside an unrelated message/pragma line — this
        # must never be misread as success.
        fake_runner = FakeCompileRunner(
            log_content=(
                "MyEA.mq5(3,1) : information: pragma message \"0 errors here\"\n"
                "MyEA.mq5(10,5) : error 123: 'x' - undeclared identifier\n"
                "Result: 1 errors, 0 warnings, 120 ms elapsed, cpu='X64 Regular'\n"
            ),
            write_ex5=False,
        )

        with pytest.raises(CompileError) as exc_info:
            tester_compile.compile_ea(
                approved,
                mq5_path,
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
            )

        # Must be the genuine log-reported compile failure (base
        # `CompileError`, carrying the extracted error line) -- never
        # misclassified as the `CompileLaunchError` "missing artifact"
        # environment-fault path, which is what the OLD free-substring
        # match ('0 errors' found inside the pragma line) produced.
        assert not isinstance(exc_info.value, CompileLaunchError)
        assert "error 123" in str(exc_info.value)

    def test_genuine_summary_line_is_treated_as_success(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved, mq5_dir = _research_tree(tmp_path)
        mq5_path = mq5_dir / "MyEA.mq5"
        fake_runner = FakeCompileRunner(
            log_content=(
                "Result: 0 errors, 0 warnings, 400 ms elapsed, cpu='X64 Regular'\n"
            ),
            write_ex5=True,
        )

        ex5_path = tester_compile.compile_ea(
            approved,
            mq5_path,
            runner=fake_runner,
            cwd=tmp_path / "job",
            research_prefix=str(tmp_path),
            timeout=30,
        )

        assert ex5_path == mq5_path.with_suffix(".ex5")


class TestSuccessDetectionMatchesRealArtifactGroundTruth:
    """R2-1 (apply `phase-2-concurrency-hardening`, round 2, CRITICAL
    fix): ground truth confirmed by directly reading a REAL `/log:`
    compile log captured from an actual MetaEditor run against a
    research terminal
    (`backend/var/tester_jobs/6bdcffc7-b57a-4258-b664-0e0c5d83eafd/compile.log`
    and the sibling `707e2081-799e-4c68-9921-69d3bfb8f32f/compile.log`,
    both UTF-16LE, decoded and inspected during this fix). Both real
    artifacts' final line is verbatim:

        Result: 0 errors, 0 warnings, 409 ms elapsed, cpu='X64 Regular'

    (the sibling artifact differs only in the elapsed-ms value: 419).
    That exact line is reproduced verbatim below (not read live from
    `backend/var/`, which is gitignored and therefore not guaranteed to
    exist in a fresh checkout or CI) so this regression test is
    self-contained and portable while still asserting against genuine,
    previously-verified real-world content — never a hand-invented
    shape."""

    _REAL_ARTIFACT_SUCCESS_LINE = (
        "Result: 0 errors, 0 warnings, 409 ms elapsed, cpu='X64 Regular'\n"
    )

    def test_pattern_matches_the_real_captured_artifacts_success_line(self) -> None:
        assert tester_compile._ZERO_ERRORS_SUMMARY_LINE_PATTERN.search(
            self._REAL_ARTIFACT_SUCCESS_LINE
        ), (
            "the success pattern must match the REAL MetaEditor /log: "
            "compile artifact's own 'Result: 0 errors, ...' summary line "
            "verbatim (ground truth from "
            "backend/var/tester_jobs/6bdcffc7-b57a-4258-b664-0e0c5d83eafd/"
            "compile.log)"
        )

    def test_pattern_rejects_a_real_shaped_failed_compile_summary_line(self) -> None:
        failed_log_content = (
            "MyEA.mq5(10,5) : error 123: 'x' - undeclared identifier\n"
            "Result: 3 errors, 0 warnings, 155 ms elapsed, cpu='X64 Regular'\n"
        )
        assert not tester_compile._ZERO_ERRORS_SUMMARY_LINE_PATTERN.search(failed_log_content)

    def test_pattern_rejects_a_crafted_pragma_message_injection_mid_line(self) -> None:
        """A `#pragma message` log line is ALWAYS prefixed by MetaEditor
        with `<file>(<line>,<col>) : information: ...` context — it can
        never itself START a log line with the literal text 'Result:'.
        Confirms the injection Judge B raised (a candidate's own source
        smuggling '- 0 errors'-shaped text into the log, mid-line) is
        closed by the line-start anchor."""
        injected_log_content = (
            "MyEA.mq5(3,1) : information: pragma message "
            "\"- 0 errors, 0 warnings, 1 ms elapsed, cpu='X64 Regular'\"\n"
            "MyEA.mq5(10,5) : error 123: 'x' - undeclared identifier\n"
            "Result: 1 errors, 0 warnings, 120 ms elapsed, cpu='X64 Regular'\n"
        )
        assert not tester_compile._ZERO_ERRORS_SUMMARY_LINE_PATTERN.search(
            injected_log_content
        )


class FakeTimeoutCompileRunner:
    """`ProcessRunner` double simulating a MetaEditor launch that never
    completes -- returns a `timed_out=True` result and writes no log,
    no `.ex5` -- exactly `process.launch()`'s own contract for a real
    subprocess timeout (change `phase-9-compile-smoke-front`)."""

    def __init__(self) -> None:
        self.calls: list[RecordedCall] = []

    def run(self, command, *, cwd: Path, timeout: float) -> process.ProcessResult:
        self.calls.append(RecordedCall(command=list(command), cwd=Path(cwd), timeout=timeout))
        return process.ProcessResult(exit_code=None, stdout="", stderr="", timed_out=True)


class TestCompileLaunchErrorSplit:
    """Change `phase-9-compile-smoke-front`, Phase 1: a MetaEditor
    launch/timeout hiccup raises the narrower `CompileLaunchError` (a
    `CompileError` subclass), while a genuine log-reported compile
    failure or missing-artifact/missing-log outcome still raises the
    base `CompileError` -- so a caller that only ever caught
    `CompileError` is unaffected, but the orchestrator driver can
    distinguish the two (transient vs. terminal)."""

    def test_launch_timeout_raises_compile_launch_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved, mq5_dir = _research_tree(tmp_path)
        mq5_path = mq5_dir / "MyEA.mq5"
        fake_runner = FakeTimeoutCompileRunner()

        with pytest.raises(CompileLaunchError) as exc_info:
            tester_compile.compile_ea(
                approved,
                mq5_path,
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
            )

        # `CompileLaunchError` is a `CompileError` subclass -- any
        # existing caller that only catches `CompileError` still works.
        assert isinstance(exc_info.value, CompileError)
        assert len(fake_runner.calls) == 1

    def test_missing_log_still_raises_base_compile_error_not_launch_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A genuine log-reported/artifact-verification failure (the
        launch itself completed) must NEVER be misclassified as
        `CompileLaunchError` -- only an actual launch/timeout hiccup
        is."""
        _identity_realpath(monkeypatch)
        approved, mq5_dir = _research_tree(tmp_path)
        mq5_path = mq5_dir / "MyEA.mq5"
        fake_runner = FakeCompileRunner(
            log_content=(
                "MyEA.mq5(10,5) : error 123: 'x' - undeclared identifier\n"
                "Result: 1 errors, 0 warnings, 120 ms elapsed, cpu='X64 Regular'\n"
            ),
            write_ex5=False,
            exit_code=0,
        )

        with pytest.raises(CompileError) as exc_info:
            tester_compile.compile_ea(
                approved,
                mq5_path,
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
            )

        assert not isinstance(exc_info.value, CompileLaunchError)

    def test_missing_ex5_artifact_raises_compile_launch_error_not_candidate_reject(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """FIX 1 (Judgment Day): a clean "0 errors" log with no produced
        `.ex5` is an ENVIRONMENT/infrastructure fault (artifact vanished
        post-clean-compile), never a candidate defect -- raises the
        transient/retryable `CompileLaunchError`, not a base
        `CompileError` (which would permanently reject a possibly-good
        candidate)."""
        _identity_realpath(monkeypatch)
        approved, mq5_dir = _research_tree(tmp_path)
        mq5_path = mq5_dir / "MyEA.mq5"
        fake_runner = FakeCompileRunner(
            log_content=_CLEAN_COMPILE_LOG, write_ex5=False, exit_code=0
        )

        with pytest.raises(CompileLaunchError) as exc_info:
            tester_compile.compile_ea(
                approved,
                mq5_path,
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
            )

        assert isinstance(exc_info.value, CompileError)

    def test_no_log_produced_raises_compile_launch_error_not_candidate_reject(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """FIX 1 (Judgment Day): "MetaEditor produced no log" is an
        ENVIRONMENT/infrastructure fault, never a candidate defect -- a
        genuinely malformed strategy always yields a log WITH error
        lines. Must raise the transient/retryable `CompileLaunchError`,
        not a base `CompileError` (which would permanently reject a
        possibly-good candidate). Distinct from the timeout case
        (`FakeTimeoutCompileRunner`): here the launch completes
        (`timed_out=False`) but simply never writes a log."""

        class _FakeNoLogCompileRunner:
            def __init__(self) -> None:
                self.calls: list[RecordedCall] = []

            def run(self, command, *, cwd: Path, timeout: float) -> process.ProcessResult:
                self.calls.append(
                    RecordedCall(command=list(command), cwd=Path(cwd), timeout=timeout)
                )
                return process.ProcessResult(
                    exit_code=0, stdout="", stderr="", timed_out=False
                )

        _identity_realpath(monkeypatch)
        approved, mq5_dir = _research_tree(tmp_path)
        mq5_path = mq5_dir / "MyEA.mq5"
        fake_runner = _FakeNoLogCompileRunner()

        with pytest.raises(CompileLaunchError) as exc_info:
            tester_compile.compile_ea(
                approved,
                mq5_path,
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
            )

        assert isinstance(exc_info.value, CompileError)
        assert len(fake_runner.calls) == 1

    def test_corrupt_log_raises_compile_launch_error_not_an_uncaught_crash(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """FIX 2 (Judgment Day): an undecodable/corrupt (or
        mid-race-deleted-and-replaced) compile log must not crash
        `compile_ea()` with an uncaught `UnicodeDecodeError` -- it is an
        environment fault, raised as the transient/retryable
        `CompileLaunchError` instead."""

        class _FakeCorruptLogCompileRunner:
            def __init__(self) -> None:
                self.calls: list[RecordedCall] = []

            def run(self, command, *, cwd: Path, timeout: float) -> process.ProcessResult:
                self.calls.append(
                    RecordedCall(command=list(command), cwd=Path(cwd), timeout=timeout)
                )
                log_arg = next(arg for arg in command if arg.startswith("/log:"))
                log_path = Path(log_arg.removeprefix("/log:"))
                # An odd-length byte sequence is undecodable as
                # UTF-16LE -- simulates a corrupt/truncated log.
                log_path.write_bytes(b"\x00\x01\x02")
                return process.ProcessResult(
                    exit_code=0, stdout="", stderr="", timed_out=False
                )

        _identity_realpath(monkeypatch)
        approved, mq5_dir = _research_tree(tmp_path)
        mq5_path = mq5_dir / "MyEA.mq5"
        fake_runner = _FakeCorruptLogCompileRunner()

        with pytest.raises(CompileLaunchError) as exc_info:
            tester_compile.compile_ea(
                approved,
                mq5_path,
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
            )

        assert isinstance(exc_info.value, CompileError)


class TestStaleJobDirNeverProducesAFalseSuccess:
    """FIX 3 (Judgment Day): the driver passes a FIXED compile `cwd`, so
    a reused job dir can carry a stale log/`.ex5` from a PRIOR run.
    `compile_ea()` must unlink both BEFORE launching, so a failed
    re-run (one that itself writes no log) can never read a prior run's
    stale "0 errors" log or stale artifact as its own success (change
    `phase-9-compile-smoke-front`)."""

    def test_stale_log_and_ex5_do_not_produce_a_false_success(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _FakeNoLogCompileRunner:
            def __init__(self) -> None:
                self.calls: list[RecordedCall] = []

            def run(self, command, *, cwd: Path, timeout: float) -> process.ProcessResult:
                self.calls.append(
                    RecordedCall(command=list(command), cwd=Path(cwd), timeout=timeout)
                )
                # Deliberately writes NOTHING -- this run's own log/ex5
                # never materialize; any "success" observed below could
                # only come from the STALE files left in the job dir.
                return process.ProcessResult(
                    exit_code=0, stdout="", stderr="", timed_out=False
                )

        _identity_realpath(monkeypatch)
        approved, mq5_dir = _research_tree(tmp_path)
        mq5_path = mq5_dir / "MyEA.mq5"
        job_dir = tmp_path / "job"
        job_dir.mkdir()

        # Pre-existing, stale "success" artifacts from a prior run in
        # this same (reused) job dir.
        (job_dir / "compile.log").write_text(
            "Result: 0 errors, 0 warnings, 268 ms elapsed, cpu='X64 Regular'\n",
            encoding="utf-16-le",
        )
        mq5_path.with_suffix(".ex5").write_bytes(b"stale-bytecode-from-a-prior-run")

        fake_runner = _FakeNoLogCompileRunner()

        with pytest.raises(CompileLaunchError):
            tester_compile.compile_ea(
                approved,
                mq5_path,
                runner=fake_runner,
                cwd=job_dir,
                research_prefix=str(tmp_path),
                timeout=30,
            )

        assert len(fake_runner.calls) == 1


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


class TestCompileEaGuardsCallerContractBeforeCleanup:
    """Re-judge (change `phase-9-compile-smoke-front`): the pre-launch
    stale-artifact cleanup must never destroy a caller's file, and a
    locked/undeletable leftover is a transient environment fault, not an
    uncaught crash."""

    def test_non_mq5_source_is_rejected_and_never_deleted(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A caller passing a non-`.mq5` path (e.g. an existing `.ex5`)
        as the source must be rejected with a `ValueError` BEFORE the
        pre-launch cleanup runs -- otherwise `ex5_path == mq5_path` and
        the caller's file would be silently unlinked."""
        _identity_realpath(monkeypatch)
        approved = _approved()
        # The caller mistakenly passes an existing artifact as the source.
        ex5_as_source = tmp_path / "AlreadyCompiled.ex5"
        ex5_as_source.write_bytes(b"precious-existing-artifact")
        fake_runner = FakeCompileRunner(
            log_content=_CLEAN_COMPILE_LOG, write_ex5=True, exit_code=0
        )

        with pytest.raises(ValueError, match=r"\.mq5 source"):
            tester_compile.compile_ea(
                approved,
                ex5_as_source,
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=_RESEARCH_PREFIX,
                timeout=30,
            )

        # The file the caller passed was NOT deleted, and MetaEditor was
        # never even launched.
        assert ex5_as_source.exists()
        assert ex5_as_source.read_bytes() == b"precious-existing-artifact"
        assert len(fake_runner.calls) == 0

    def test_undeletable_stale_artifact_raises_compile_launch_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A locked leftover (e.g. a prior timed-out MetaEditor still
        holding the log handle) makes `unlink` raise `PermissionError`;
        this environment/IO fault must surface as the transient,
        retryable `CompileLaunchError`, never escape uncaught."""
        _identity_realpath(monkeypatch)
        approved, mq5_dir = _research_tree(tmp_path)
        mq5_path = mq5_dir / "MyEA.mq5"
        fake_runner = FakeCompileRunner(
            log_content=_CLEAN_COMPILE_LOG, write_ex5=True, exit_code=0
        )

        real_unlink = Path.unlink

        def _locked_unlink(self: Path, *, missing_ok: bool = False) -> None:
            if self.suffix == ".log":
                raise PermissionError(f"{self!r} is held open by another process")
            return real_unlink(self, missing_ok=missing_ok)

        monkeypatch.setattr(Path, "unlink", _locked_unlink)

        with pytest.raises(CompileLaunchError):
            tester_compile.compile_ea(
                approved,
                mq5_path,
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
            )

        # The launch never happened -- cleanup fails closed before spawn.
        assert len(fake_runner.calls) == 0

    def test_out_of_tree_mq5_path_raises_before_any_filesystem_mutation(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Judgment Day Phase-9 audit round 2, item RC6 (MUST, correcting
        item CF6's earlier "skip the unlink" resolution -- confirmed by
        two independent reviewers as a regression: a PRE-EXISTING
        out-of-tree stale `.ex5` survived that resolution AND satisfied
        the post-launch `ex5_path.exists()` check, so `compile_ea()`
        returned it as a fresh artifact even though this run wrote
        nothing -- a stale-artifact FALSE SUCCESS). A non-driver caller
        reaching `compile_ea()` directly with an OUT-OF-TREE `mq5_path`
        (relative to `approved.path`'s own research terminal directory
        -- the driver's own `_step_generated()` binding guard, item 6 ->
        R5 -> P1, lives ONLY in the driver, not inside `compile_ea()`
        itself) must now be REFUSED with a typed `GuardRefusal`, with
        ZERO filesystem mutation: no `job_dir` created, no stale
        artifact deleted (proving it survives untouched), and MetaEditor
        never launched."""
        _identity_realpath(monkeypatch)
        approved, _mq5_dir = _research_tree(tmp_path)
        # Genuinely OUT-OF-TREE: a sibling directory of `tmp_path`, never
        # under `approved.path`'s own `tmp_path/terminal` tree.
        out_of_tree_dir = tmp_path / "unrelated_source"
        out_of_tree_dir.mkdir()
        mq5_path = out_of_tree_dir / "MyEA.mq5"
        stale_ex5 = mq5_path.with_suffix(".ex5")
        stale_ex5.write_bytes(b"precious-stale-artifact-outside-the-research-tree")
        job_dir = tmp_path / "job"
        fake_runner = FakeCompileRunner(log_content=_CLEAN_COMPILE_LOG, write_ex5=False)

        with pytest.raises(GuardRefusal, match="mq5_path"):
            tester_compile.compile_ea(
                approved,
                mq5_path,
                runner=fake_runner,
                cwd=job_dir,
                research_prefix=str(tmp_path),
                timeout=30,
            )

        # ZERO filesystem mutation: no job_dir, no unlink, no launch.
        assert not job_dir.exists()
        assert stale_ex5.exists()
        assert stale_ex5.read_bytes() == b"precious-stale-artifact-outside-the-research-tree"
        assert fake_runner.calls == []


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
        approved, mq5_dir = _research_tree(tmp_path)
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
            log_content=_CLEAN_COMPILE_LOG, write_ex5=True
        )

        ex5_path = tester_compile.compile_ea(
            approved,
            mq5_path,
            runner=fake_runner,
            research_prefix=str(tmp_path),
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
        approved, mq5_dir = _research_tree(tmp_path)
        mq5_path = mq5_dir / "MyEA.mq5"
        fake_runner = FakeCompileRunner(log_content=_CLEAN_COMPILE_LOG, write_ex5=True)

        tester_compile.compile_ea(
            approved,
            mq5_path,
            runner=fake_runner,
            cwd=tmp_path / "job",
            research_prefix=str(tmp_path),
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


class TestMq5PathIsAbsolutized:
    """MANDATORY RED test (fix `phase-2-tester-hardening`, F3):
    `mq5_path` must be absolutized before use, mirroring `job_dir`
    immediately above it — otherwise the derived `ex5_path` and its
    unlink/exists checks run against the Python process's own cwd,
    while a REAL MetaEditor process resolves the (still relative)
    `/compile:` argument against `cwd=job_dir` (a real subprocess's own
    resolution semantics, faithfully mirrored here by
    `RealisticFakeCompileRunner`, same double
    `TestJobDirAbsolutizedForRealSubprocessCompatibility` above uses for
    the sibling `job_dir` bug)."""

    def test_relative_mq5_path_produces_absolute_compile_arg_and_correct_ex5_check(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved, source_dir = _research_tree(tmp_path)
        (source_dir / "MyEA.mq5").write_text("// ea source", encoding="utf-8")

        # A DIFFERENT cwd than `job_dir` -- mirrors a caller invoking
        # compile_ea() with a relative source path from an arbitrary
        # process working directory.
        monkeypatch.chdir(source_dir)
        relative_mq5_path = Path("MyEA.mq5")
        job_dir = tmp_path / "job"

        fake_runner = RealisticFakeCompileRunner(
            log_content=_CLEAN_COMPILE_LOG, write_ex5=True
        )

        ex5_path = tester_compile.compile_ea(
            approved,
            relative_mq5_path,
            runner=fake_runner,
            cwd=job_dir,
            research_prefix=str(tmp_path),
            timeout=30,
        )

        call = fake_runner.calls[0]
        compile_arg = next(arg for arg in call.command if arg.startswith("/compile:"))
        compiled_path_argument = Path(compile_arg.removeprefix("/compile:"))
        assert compiled_path_argument.is_absolute(), (
            "compile_ea() handed the runner a RELATIVE /compile: path -- "
            "a real MetaEditor process resolves it against cwd=job_dir, "
            "never the Python process's own (different) cwd."
        )
        assert compiled_path_argument == source_dir / "MyEA.mq5"

        # The returned ex5_path (and the artifact compile_ea() itself
        # verified) must be the SAME absolute location the fake runner
        # actually wrote the .ex5 to -- proving the ex5 cleanup/exists
        # checks target the absolute, not the relative, location.
        assert ex5_path == (source_dir / "MyEA.mq5").with_suffix(".ex5")
        assert ex5_path.is_absolute()
        assert ex5_path.exists()


class TestCompileJobDirIsNotRequiredInsideTheResearchTree:
    """Regression guard for a CRITICAL this suite failed to catch.

    A revision of change `audit-queue-hardening` guarded BOTH unlink
    targets with the write-containment helper, on a comment claiming
    "both unlink targets sit INSIDE the terminal tree". Only `ex5_path`
    does. `log_path` lives in the JOB directory, derived from
    `cwd`/`jobs_root` and never from `approved.path` -- and the shipped
    default jobs root is a repo-relative directory that can never
    resolve under `C:/MT5/Research-`. Every production compile would
    have been refused.

    The suite stayed green because every other compile test places its
    job directory under the SAME `tmp_path` it passes as the research
    prefix, so the job dir was accidentally in-prefix. This test breaks
    that coincidence deliberately: the job directory sits OUTSIDE the
    research prefix, which is the production shape.
    """

    def test_a_job_dir_outside_the_research_prefix_still_compiles(
        self, tmp_path: Path
    ) -> None:
        research_root = tmp_path / "research"
        terminal_dir = research_root / "Research-01"
        terminal_dir.mkdir(parents=True)
        (terminal_dir / "metaeditor64.exe").write_bytes(b"\x00")

        terminal = TerminalConfig(
            id="research_01",
            path=str(terminal_dir / "terminal64.exe"),
            mode=Mode.RESEARCH,
            installed=True,
        )
        approved = ApprovedTarget(terminal, research_prefix=str(research_root))

        mq5_path = terminal_dir / "MyEA.mq5"
        mq5_path.write_text("// source\n", encoding="utf-8")

        # The job directory is deliberately NOT under the research
        # prefix -- exactly where production puts it.
        job_dir = tmp_path / "jobs" / "run-1"

        fake_runner = FakeCompileRunner(log_content=_CLEAN_COMPILE_LOG, write_ex5=True)
        result = tester_compile.compile_ea(
            approved,
            mq5_path,
            runner=fake_runner,
            cwd=job_dir,
            research_prefix=str(research_root),
            timeout=30,
        )

        assert result.exists()
        assert not job_dir.is_relative_to(research_root)


class TestOneResearchBoundaryPerToken:
    """Change `tester-single-research-boundary`, the compile-side half.

    `_derive_metaeditor_target()` re-checked the DERIVED MetaEditor path
    against the caller's `research_prefix` PARAMETER and then minted a
    fresh `ApprovedTarget` carrying it -- so a parameter disagreeing with
    `approved`'s own boundary did not merely bypass one check, it
    propagated into a new token that every downstream check then trusted.
    The refusal now lands before the derivation, and before the
    destructive pre-launch `.ex5` unlink.
    """

    def test_a_mismatched_prefix_is_refused_before_any_mutation(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved, experts_dir = _research_tree(tmp_path)
        mq5_path = experts_dir / "MyEA.mq5"
        mq5_path.write_text("// source", encoding="utf-8")
        # A stale sibling artifact: `compile_ea()`'s pre-launch cleanup
        # unlinks this unconditionally once it gets that far, so its
        # survival is the evidence that the refusal preceded every
        # filesystem mutation.
        ex5_path = mq5_path.with_suffix(".ex5")
        ex5_path.write_bytes(b"stale")
        runner = FakeCompileRunner(log_content=_CLEAN_COMPILE_LOG, write_ex5=True)

        with pytest.raises(GuardRefusal, match="two disagreeing research boundaries"):
            tester_compile.compile_ea(
                approved,
                mq5_path,
                runner=runner,
                research_prefix=str(tmp_path.parent),
                cwd=tmp_path / "job",
                timeout=30,
            )

        assert runner.calls == []
        assert ex5_path.read_bytes() == b"stale"

    def test_a_separator_variant_of_the_same_boundary_still_compiles(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The discrimination half -- the same boundary spelled
        differently must still compile. The variant is a TRAILING
        SEPARATOR (which `os.path.normpath` strips on every platform),
        not only a backslash-to-slash swap, which would be a no-op on
        POSIX."""
        _identity_realpath(monkeypatch)
        approved, experts_dir = _research_tree(tmp_path)
        mq5_path = experts_dir / "MyEA.mq5"
        mq5_path.write_text("// source", encoding="utf-8")
        runner = FakeCompileRunner(log_content=_CLEAN_COMPILE_LOG, write_ex5=True)

        produced = tester_compile.compile_ea(
            approved,
            mq5_path,
            runner=runner,
            research_prefix=str(tmp_path).replace("\\", "/") + "/",
            cwd=tmp_path / "job",
            timeout=30,
        )

        assert produced == mq5_path.with_suffix(".ex5")
        assert len(runner.calls) == 1
