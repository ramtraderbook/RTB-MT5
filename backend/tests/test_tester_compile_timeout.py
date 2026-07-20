"""RED test for the undocumented timeout path in
`rtb.tester.compile.compile_ea()` (Judgment Day Phases 1-3 audit fix
pass, Engram `rtb-mt5/phase1-3-audit`, FIX 4 — SUGGESTION, trivial).

`compile_ea()` did not wrap its `process.launch()` call: a timeout (or
a non-zero exit, when the caller has not opted out) raises
`ProcessLaunchError`, an error type undocumented for `compile_ea()`'s
own contract (which otherwise only ever raises `CompileError` or
`GuardRefusal`). This test was written BEFORE the fix and is expected
to FAIL (RED) because the raw `ProcessLaunchError` propagates
unwrapped; once `compile_ea()` catches it and re-raises as
`CompileError` with context, it PASSES.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rtb.registry.models import Mode, TerminalConfig
from rtb.tester import compile as tester_compile
from rtb.tester import process
from rtb.tester.errors import CompileError, ProcessLaunchError
from rtb.tester.guard import ApprovedTarget

_RESEARCH_PREFIX = "C:/MT5/Research-"


def _approved() -> ApprovedTarget:
    terminal = TerminalConfig(
        id="research_01",
        path="C:/MT5/Research-01/terminal64.exe",
        mode=Mode.RESEARCH,
        installed=True,
    )
    return ApprovedTarget(terminal, research_prefix=_RESEARCH_PREFIX)


def _identity_realpath(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tester_compile.os.path, "realpath", lambda path: path)


class FakeTimeoutRunner:
    """`ProcessRunner` double simulating MetaEditor hanging past its
    timeout — `process.launch()` turns this into `ProcessLaunchError`
    regardless of `check_exit_code`."""

    def run(self, command, *, cwd: Path, timeout: float) -> process.ProcessResult:
        return process.ProcessResult(exit_code=None, stdout="", stderr="", timed_out=True)


class TestCompileTimeoutSurfacesAsCompileError:
    def test_timeout_surfaces_as_compile_error_not_process_launch_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        mq5_path = tmp_path / "MyEA.mq5"
        fake_runner = FakeTimeoutRunner()

        with pytest.raises(CompileError):
            tester_compile.compile_ea(
                approved,
                mq5_path,
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=_RESEARCH_PREFIX,
                timeout=30,
            )

    def test_timeout_never_raises_the_undocumented_process_launch_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        mq5_path = tmp_path / "MyEA.mq5"
        fake_runner = FakeTimeoutRunner()

        try:
            tester_compile.compile_ea(
                approved,
                mq5_path,
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=_RESEARCH_PREFIX,
                timeout=30,
            )
        except ProcessLaunchError:
            pytest.fail(
                "compile_ea() must never leak the undocumented "
                "ProcessLaunchError from process.launch() — it must be "
                "caught and re-raised as CompileError with context."
            )
        except CompileError:
            pass
