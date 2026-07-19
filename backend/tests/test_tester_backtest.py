"""Tests for single strategy-tester backtest runs (PR4, Phase 2).

Covers spec `backtest-single-run` scenarios: generated config is
tester-section only, backtest passes through the guard, successful run
verifies the report was produced, a missing report is a failure, and
`.set` reflects only the requested EA inputs — plus the
orchestrator-mandated RED tests for this PR: the generated `.ini`
contains NO credential/live-trading keys, a successful run returns the
report path, a missing report after a run is a backtest failure (not
silent success), a timeout/non-zero exit surface as `BacktestError`,
and a backtest against a non-research terminal fails closed before
`terminal64.exe` is ever launched.

`FakeBacktestRunner` here is a real, standalone `ProcessRunner` double
(not a mock) — same shape as PR3's `FakeCompileRunner`: it simulates
`terminal64.exe`'s real behavior by writing the report file (or not)
as a FILESYSTEM SIDE EFFECT, never stdout, so every test below
exercises `run_backtest()` completely without spawning any real
terminal.

These are the MANDATORY RED tests: written before
`rtb.tester.config_gen`/`rtb.tester.backtest` existed, they fail at
collection/import time (`ModuleNotFoundError`) until those modules are
implemented (task 4.6).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pytest

from rtb.registry.loader import TerminalRegistry
from rtb.registry.models import Mode, TerminalConfig
from rtb.tester import backtest as tester_backtest
from rtb.tester import config_gen, process
from rtb.tester.errors import BacktestError, GuardRefusal
from rtb.tester.guard import ApprovedTarget, approve

_RESEARCH_PREFIX = "C:/MT5/Research-"

# Live/credential-shaped keys that MUST NEVER appear in a generated
# tester .ini — this is a TESTER-ONLY config; it must never be able to
# log in to a real/demo account or enable auto-trading (SAFETY
# requirement for this PR).
_FORBIDDEN_INI_KEYWORDS = (
    "Login",
    "Password",
    "Server",
    "AutoTrading",
    "EnableAutoTrading",
    "TradeAllowed",
    "ProxyEnable",
)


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


class FakeBacktestRunner:
    """`ProcessRunner` double simulating `terminal64.exe`'s tester-mode
    behavior: on success it writes `report.xml` into the job directory
    (`cwd`) as a filesystem side effect, mirroring how a real terminal
    writes its report — never via stdout."""

    def __init__(
        self,
        *,
        write_report: bool,
        exit_code: int = 0,
        timed_out: bool = False,
        report_content: str = "<report/>",
    ) -> None:
        self.write_report = write_report
        self.exit_code = exit_code
        self.timed_out = timed_out
        self.report_content = report_content
        self.calls: list[RecordedCall] = []

    def run(self, command, *, cwd: Path, timeout: float) -> process.ProcessResult:
        self.calls.append(RecordedCall(command=list(command), cwd=Path(cwd), timeout=timeout))

        if self.write_report:
            (Path(cwd) / "report.xml").write_text(self.report_content, encoding="utf-16-le")

        return process.ProcessResult(
            exit_code=None if self.timed_out else self.exit_code,
            stdout="",
            stderr="",
            timed_out=self.timed_out,
        )


def _identity_realpath(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make `os.path.realpath` a no-op inside `process.py` — mirrors
    `test_tester_compile.py`'s helper of the same name."""
    monkeypatch.setattr(process.os.path, "realpath", lambda path: path)


class TestGeneratedIniIsTesterSectionOnly:
    """MANDATORY RED test: the generated `.ini` is `[Tester]`-section
    only and contains NO live-account/credential/live-trading keys
    (spec `backtest-single-run`, requirement "Generated config is
    tester-section only", task 4.1)."""

    def test_ini_has_tester_section_only_no_credential_or_live_keys(
        self, tmp_path: Path
    ) -> None:
        config = config_gen.BacktestConfig(
            expert="MyEA",
            symbol="EURUSD",
            period="M15",
            from_date=date(2024, 1, 1),
            to_date=date(2024, 6, 1),
            report=str(tmp_path / "report.xml"),
        )
        ini_path = tmp_path / "tester.ini"

        config_gen.write_tester_ini(config, ini_path)

        content = process.read_utf16le_log(ini_path)
        lines = [line for line in content.splitlines() if line]

        assert lines[0] == "[Tester]"
        assert lines.count("[Tester]") == 1

        for keyword in _FORBIDDEN_INI_KEYWORDS:
            assert keyword not in content, f"forbidden key {keyword!r} found in generated .ini"

        parsed_keys = {line.split("=", 1)[0] for line in lines[1:]}
        assert parsed_keys == {
            "Expert",
            "Symbol",
            "Period",
            "Model",
            "FromDate",
            "ToDate",
            "Deposit",
            "Currency",
            "Leverage",
            "Report",
            "ReplaceReport",
            "ShutdownTerminal",
        }
        assert "ReplaceReport=1" in lines
        assert "ShutdownTerminal=1" in lines

    def test_symbol_is_suffix_aware(self, tmp_path: Path) -> None:
        config = config_gen.BacktestConfig(
            expert="MyEA",
            symbol="EURUSD",
            symbol_suffix=".m",
            period="M15",
            from_date=date(2024, 1, 1),
            to_date=date(2024, 6, 1),
            report=str(tmp_path / "report.xml"),
        )
        ini_path = tmp_path / "tester.ini"

        config_gen.write_tester_ini(config, ini_path)

        content = process.read_utf16le_log(ini_path)
        assert "Symbol=EURUSD.m" in content.splitlines()

    def test_unknown_ini_key_is_rejected_defense_in_depth(self) -> None:
        """A key outside the fixed tester allowlist must never be
        writable — defense in depth so this generator can never grow a
        stray credential-shaped key by accident."""
        with pytest.raises(ValueError, match="Login"):
            config_gen._assert_tester_only_keys(["[Tester]", "Login=someone"])


class TestSetFileContainsExactlyRequestedInputs:
    """Spec scenario: `.set` reflects only the requested EA input
    keys/values (task 4.2)."""

    def test_set_file_contains_exactly_the_requested_keys_and_values(
        self, tmp_path: Path
    ) -> None:
        inputs = {"StopLossPips": 50, "TakeProfitPips": 100, "UseTrailingStop": True}
        set_path = tmp_path / "tester.set"

        config_gen.write_ea_set_file(inputs, set_path)

        content = process.read_utf16le_log(set_path)
        lines = [line for line in content.splitlines() if line]
        parsed = dict(line.split("=", 1) for line in lines)

        assert parsed == {
            "StopLossPips": "50",
            "TakeProfitPips": "100",
            "UseTrailingStop": "True",
        }

    def test_empty_inputs_produce_empty_set_file(self, tmp_path: Path) -> None:
        set_path = tmp_path / "tester.set"

        config_gen.write_ea_set_file({}, set_path)

        content = process.read_utf16le_log(set_path)
        assert content == ""


class TestBacktestRequiresGuardApproval:
    """MANDATORY RED test: backtest against a non-research terminal
    fails closed — the guard refuses before `terminal64.exe` is ever
    launched (spec `backtest-single-run`, requirement "Backtest passes
    through the guard", task 4.3)."""

    def test_backtest_targeting_audit_readonly_never_reaches_run_backtest(
        self, tmp_path: Path
    ) -> None:
        darwinex_demo = _terminal(
            "darwinex_demo",
            mode=Mode.AUDIT_READONLY,
            path="C:/MT5/darwinex_demo/terminal64.exe",
        )
        registry = _registry(darwinex_demo)
        fake_runner = FakeBacktestRunner(write_report=True)

        with pytest.raises(GuardRefusal, match="darwinex_demo"):
            approved = approve(registry, "darwinex_demo")
            tester_backtest.run_backtest(
                approved,
                tmp_path / "MyEA.ex5",
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=_RESEARCH_PREFIX,
            )

        assert fake_runner.calls == []

    def test_run_backtest_requires_an_approved_target_not_a_raw_string(
        self, tmp_path: Path
    ) -> None:
        fake_runner = FakeBacktestRunner(write_report=True)

        with pytest.raises(TypeError, match="ApprovedTarget"):
            tester_backtest.run_backtest(
                "C:/MT5/Research-01/terminal64.exe",  # type: ignore[arg-type]
                tmp_path / "MyEA.ex5",
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                runner=fake_runner,
            )

        assert fake_runner.calls == []


class TestSuccessfulBacktestReturnsReportPath:
    """MANDATORY RED test: a successful run (fake runner writes a
    report file) returns the report path — success only after
    confirming the report exists (spec `backtest-single-run`,
    requirement "Successful run verifies report produced", task 4.4)."""

    def test_report_written_returns_its_path(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        job_dir = tmp_path / "job"
        fake_runner = FakeBacktestRunner(write_report=True, exit_code=0)

        report_path = tester_backtest.run_backtest(
            approved,
            tmp_path / "MyEA.ex5",
            symbol="EURUSD",
            period="M15",
            from_date=date(2024, 1, 1),
            to_date=date(2024, 6, 1),
            runner=fake_runner,
            cwd=job_dir,
            research_prefix=_RESEARCH_PREFIX,
            timeout=30,
        )

        assert report_path == job_dir / "report.xml"
        assert report_path.exists()
        assert len(fake_runner.calls) == 1

    def test_launch_uses_config_flag_against_generated_ini(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        job_dir = tmp_path / "job"
        fake_runner = FakeBacktestRunner(write_report=True, exit_code=0)

        tester_backtest.run_backtest(
            approved,
            tmp_path / "MyEA.ex5",
            symbol="EURUSD",
            period="M15",
            from_date=date(2024, 1, 1),
            to_date=date(2024, 6, 1),
            inputs={"StopLossPips": 50},
            runner=fake_runner,
            cwd=job_dir,
            research_prefix=_RESEARCH_PREFIX,
            timeout=30,
        )

        assert len(fake_runner.calls) == 1
        call = fake_runner.calls[0]
        assert call.command[0] == approved.path
        assert call.command[1] == f"/config:{job_dir / 'tester.ini'}"
        assert call.cwd == job_dir
        assert call.timeout == 30
        assert (job_dir / "tester.set").exists()


class TestMissingReportIsBacktestFailure:
    """MANDATORY RED test: missing report after a run is a backtest
    failure, never silent success (spec `backtest-single-run`,
    requirement "Successful run verifies report produced", task 4.5)."""

    def test_no_report_written_raises_backtest_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        fake_runner = FakeBacktestRunner(write_report=False, exit_code=0)

        with pytest.raises(BacktestError, match="no report"):
            tester_backtest.run_backtest(
                approved,
                tmp_path / "MyEA.ex5",
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=_RESEARCH_PREFIX,
                timeout=30,
            )


class TestTimeoutAndNonZeroExitSurfaceAsBacktestError:
    """MANDATORY RED test: timeout / non-zero exit surface as the
    backtest error type (`BacktestError`), never a raw
    `ProcessLaunchError` leaking past this module's boundary."""

    def test_timeout_surfaces_as_backtest_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        fake_runner = FakeBacktestRunner(write_report=False, timed_out=True)

        with pytest.raises(BacktestError, match="timed out"):
            tester_backtest.run_backtest(
                approved,
                tmp_path / "MyEA.ex5",
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=_RESEARCH_PREFIX,
                timeout=1,
            )

    def test_non_zero_exit_surfaces_as_backtest_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        # Even though the fake also writes a report, a non-zero exit
        # (default check_exit_code=True — terminal64.exe's exit code IS
        # meaningful, unlike PR3's MetaEditor) must still surface as a
        # failure, never silently overridden by report presence.
        fake_runner = FakeBacktestRunner(write_report=True, exit_code=1)

        with pytest.raises(BacktestError):
            tester_backtest.run_backtest(
                approved,
                tmp_path / "MyEA.ex5",
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=_RESEARCH_PREFIX,
                timeout=30,
            )
