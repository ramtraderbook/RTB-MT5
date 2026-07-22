"""Tests for the end-to-end research pipeline composition (PR6, Phase 2).

Covers task 6.1/6.2's "thin end-to-end orchestration entry" requirement:
`rtb.tester.pipeline.run_research_pipeline()` composes
`guard.approve()` -> `compile.compile_ea()` -> `backtest.run_backtest()`
-> `report.parse_report()` into one call, going entirely through the
guarded choke point (no new spawn path), and fails closed at the guard
for a non-research terminal before compiling or launching anything.

`FakeCompileRunner`/`FakeBacktestRunner` here are real, standalone
`ProcessRunner` doubles (not mocks) — same shape as PR3's/PR4's own
fakes: they simulate MetaEditor/`terminal64.exe`'s real behavior via
FILESYSTEM SIDE EFFECTS (writing the compile log + `.ex5`, and the
report file), never stdout, so every test below exercises the full
composition without spawning any real terminal.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pytest

from rtb.registry.loader import TerminalRegistry
from rtb.registry.models import Mode, TerminalConfig
from rtb.tester import compile as tester_compile
from rtb.tester import pipeline as tester_pipeline
from rtb.tester import process
from rtb.tester.errors import GuardRefusal
from rtb.tester.report import BacktestMetrics

_RESEARCH_PREFIX = "C:/MT5/Research-"
# R2-1 (apply `phase-2-concurrency-hardening`, round 2): the REAL
# MetaEditor `/log:<file>` compile-SUMMARY line shape, confirmed
# against genuine captured artifacts
# (`backend/var/tester_jobs/<job-id>/compile.log`) — 'Result: 0 errors,
# N warnings, ... elapsed' — factored out to keep call sites under the
# line-length limit.
_CLEAN_COMPILE_LOG = "Result: 0 errors, 0 warnings, 268 ms elapsed, cpu='X64 Regular'\n"
_FIXTURE_REPORT = (
    Path(__file__).parent / "fixtures" / "tester_reports" / "real_backtest_report.htm"
)

# Expected values read directly off the real captured fixture's
# Results grid (Darwinex-Demo, build 5833) — see
# `test_tester_report.py::_EXPECTED_REAL_METRICS` for the same values,
# duplicated here per this file's own stated convention of not
# importing test-only helpers across test files.
_EXPECTED_METRICS = BacktestMetrics(
    total_net_profit=-5.06,
    gross_profit=0.00,
    gross_loss=-5.06,
    profit_factor=0.00,
    expected_payoff=-5.06,
    total_trades=1,
    max_drawdown=5.06,
    max_drawdown_percent=0.05,
    total_deals=2,
)


def _terminal(
    terminal_id: str = "research_01",
    *,
    path: str = "C:/MT5/Research-01/terminal64.exe",
    mode: Mode = Mode.RESEARCH,
) -> TerminalConfig:
    return TerminalConfig(id=terminal_id, path=path, mode=mode, installed=True)


def _registry(*terminals: TerminalConfig) -> TerminalRegistry:
    return TerminalRegistry(list(terminals))


def _research_terminal_and_experts_dir(
    tmp_path: Path, *, terminal_id: str = "research_01"
) -> tuple[TerminalConfig, Path]:
    """Build a research-mode `TerminalConfig` rooted at `tmp_path`
    (never the fixed `C:/MT5/Research-*` prefix) with a real
    `MQL5\\Experts` directory on disk, so pipeline tests can exercise
    the backtest stage's `Expert=` relativization and report-location
    resolution (both now derived from the terminal's own directory,
    PR2, Phase 4c `phase-4c-real-terminal-compat`) without touching
    the real filesystem outside `tmp_path`. Returns
    `(terminal, experts_dir)` — `experts_dir` already created."""
    terminal_root = tmp_path / "Research-01"
    experts_dir = terminal_root / "MQL5" / "Experts"
    experts_dir.mkdir(parents=True, exist_ok=True)
    terminal = TerminalConfig(
        id=terminal_id,
        path=str(terminal_root / "terminal64.exe"),
        mode=Mode.RESEARCH,
        installed=True,
    )
    return terminal, experts_dir


def _identity_realpath(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make `os.path.realpath` a no-op inside BOTH `process.py` (the
    spawn-time re-check inside `launch()`) and `compile.py` (the
    derived-MetaEditor-path re-check) — the approved/derived paths in
    these tests are already lexically canonical and inside the prefix.
    Mirrors the identically-named helper in `test_tester_compile.py`/
    `test_tester_backtest.py`, applied to both modules since the
    pipeline exercises both.

    Accepts (and ignores) a `strict` kwarg: `Path.resolve()` (used by
    `backtest.py`'s `Expert=` relativization, PR2) calls
    `os.path.realpath(self, strict=strict)` internally on this Python
    version — since `process.os` IS the real `os` module (not a copy),
    this patch is reached from that call too, not just `process.py`'s
    own direct `os.path.realpath(approved.path)` call."""
    monkeypatch.setattr(process.os.path, "realpath", lambda path, **_kwargs: path)
    monkeypatch.setattr(tester_compile.os.path, "realpath", lambda path, **_kwargs: path)


@dataclass
class RecordedCall:
    command: list[str]
    cwd: Path
    timeout: float


class FakeCompileRunner:
    """See `test_tester_compile.py::FakeCompileRunner` — identical
    contract, duplicated locally so this test file exercises the
    pipeline module without importing test-only helpers across files."""

    def __init__(self, *, log_content: str, write_ex5: bool, exit_code: int = 0) -> None:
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


class FakeBacktestRunner:
    """See `test_tester_backtest.py::FakeBacktestRunner` — identical
    contract, duplicated locally for the same reason as
    `FakeCompileRunner` above. Writes the COMMITTED report fixture's
    exact bytes (not a synthetic snippet) so this test also proves the
    composition's final `parse_report()` stage runs against a report
    parseable by the real fixture-validated parser.

    PR2 (Phase 4c `phase-4c-real-terminal-compat`) changed WHERE the
    report is written: a portable-install terminal writes a bare
    `Report=<name>` value as `<name>.htm` relative to ITS OWN
    directory (`Path(command[0]).parent`), never the job `cwd` — see
    `test_tester_backtest.py::FakeBacktestRunner` for the full
    rationale."""

    def __init__(self, *, write_report: bool, exit_code: int = 0) -> None:
        self.write_report = write_report
        self.exit_code = exit_code
        self.calls: list[RecordedCall] = []

    def run(self, command, *, cwd: Path, timeout: float) -> process.ProcessResult:
        self.calls.append(RecordedCall(command=list(command), cwd=Path(cwd), timeout=timeout))

        if self.write_report:
            data_dir = Path(command[0]).parent
            data_dir.mkdir(parents=True, exist_ok=True)
            ini_content = process.read_utf16le_log(Path(cwd) / "tester.ini")
            report_name = next(
                line.split("=", 1)[1]
                for line in ini_content.splitlines()
                if line.startswith("Report=")
            )
            (data_dir / f"{report_name}.htm").write_bytes(_FIXTURE_REPORT.read_bytes())

        return process.ProcessResult(
            exit_code=self.exit_code, stdout="", stderr="", timed_out=False
        )


class TestPipelineComposesApproveCompileBacktestParse:
    """MANDATORY test (task 6.1/6.2's orchestration entry requirement):
    the full pipeline, driven entirely by injected fakes, returns a
    `BacktestReport` matching the fixture's expected metrics — proving
    `run_research_pipeline()` genuinely chains all four stages rather
    than short-circuiting or stubbing any of them."""

    def test_full_pipeline_returns_parsed_report(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        terminal, experts_dir = _research_terminal_and_experts_dir(tmp_path)
        registry = _registry(terminal)
        compile_runner = FakeCompileRunner(log_content=_CLEAN_COMPILE_LOG, write_ex5=True)
        backtest_runner = FakeBacktestRunner(write_report=True)
        mq5_path = experts_dir / "MyEA.mq5"

        report = tester_pipeline.run_research_pipeline(
            registry,
            "research_01",
            mq5_path,
            symbol="EURUSD",
            period="M15",
            from_date=date(2024, 1, 1),
            to_date=date(2024, 6, 1),
            compile_runner=compile_runner,
            backtest_runner=backtest_runner,
            research_prefix=str(tmp_path),
            jobs_root=tmp_path / "jobs",
        )

        assert report.metrics == _EXPECTED_METRICS
        assert len(report.deals) == 2
        # Both stages were genuinely invoked exactly once each — the
        # composition did not skip compilation or the backtest run.
        assert len(compile_runner.calls) == 1
        assert len(backtest_runner.calls) == 1

    def test_backtest_receives_the_compiled_ex5_path(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Proves the pipeline threads compile's OUTPUT into backtest's
        INPUT — not two independently-configured stages that happen to
        both succeed. `Expert=` is asserted in its PR2-mandated form,
        relative to the terminal's own `MQL5\\Experts` directory, never
        the absolute compiled `.ex5` path."""
        _identity_realpath(monkeypatch)
        terminal, experts_dir = _research_terminal_and_experts_dir(tmp_path)
        registry = _registry(terminal)
        compile_runner = FakeCompileRunner(log_content=_CLEAN_COMPILE_LOG, write_ex5=True)
        backtest_runner = FakeBacktestRunner(write_report=True)
        mq5_path = experts_dir / "MyEA.mq5"
        expected_ex5 = mq5_path.with_suffix(".ex5")

        tester_pipeline.run_research_pipeline(
            registry,
            "research_01",
            mq5_path,
            symbol="EURUSD",
            period="M15",
            from_date=date(2024, 1, 1),
            to_date=date(2024, 6, 1),
            compile_runner=compile_runner,
            backtest_runner=backtest_runner,
            research_prefix=str(tmp_path),
            jobs_root=tmp_path / "jobs",
        )

        backtest_command = backtest_runner.calls[0].command
        ini_arg = next(arg for arg in backtest_command if arg.startswith("/config:"))
        ini_path = Path(ini_arg.removeprefix("/config:"))
        ini_content = process.read_utf16le_log(ini_path)
        expected_expert = expected_ex5.relative_to(experts_dir)
        assert f"Expert={expected_expert}" in ini_content.splitlines()


class TestPipelineFailsClosedAtGuardForNonResearchTerminal:
    """MANDATORY RED test (task 6.1/6.2): a non-research
    (`audit_readonly`) terminal is refused at the guard BEFORE
    compilation or backtesting is ever reached — neither MetaEditor nor
    the research terminal is spawned."""

    def test_audit_readonly_terminal_never_reaches_compile_or_backtest(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        darwinex_demo = _terminal(
            "darwinex_demo",
            mode=Mode.AUDIT_READONLY,
            path="C:/MT5/darwinex_demo/terminal64.exe",
        )
        registry = _registry(darwinex_demo)
        compile_runner = FakeCompileRunner(log_content=_CLEAN_COMPILE_LOG, write_ex5=True)
        backtest_runner = FakeBacktestRunner(write_report=True)

        with pytest.raises(GuardRefusal, match="darwinex_demo"):
            tester_pipeline.run_research_pipeline(
                registry,
                "darwinex_demo",
                tmp_path / "MyEA.mq5",
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                compile_runner=compile_runner,
                backtest_runner=backtest_runner,
                research_prefix=_RESEARCH_PREFIX,
                jobs_root=tmp_path / "jobs",
            )

        assert compile_runner.calls == []
        assert backtest_runner.calls == []

    def test_unknown_terminal_id_never_reaches_compile_or_backtest(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        registry = _registry(_terminal())
        compile_runner = FakeCompileRunner(log_content=_CLEAN_COMPILE_LOG, write_ex5=True)
        backtest_runner = FakeBacktestRunner(write_report=True)

        with pytest.raises(GuardRefusal, match="unknown"):
            tester_pipeline.run_research_pipeline(
                registry,
                "does_not_exist",
                tmp_path / "MyEA.mq5",
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                compile_runner=compile_runner,
                backtest_runner=backtest_runner,
                research_prefix=_RESEARCH_PREFIX,
                jobs_root=tmp_path / "jobs",
            )

        assert compile_runner.calls == []
        assert backtest_runner.calls == []
