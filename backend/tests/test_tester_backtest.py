"""Tests for single strategy-tester backtest runs (PR4, Phase 2;
runner fixes, PR2, Phase 4c `phase-4c-real-terminal-compat`).

Covers spec `backtest-single-run` scenarios: generated config is
tester-section only, backtest passes through the guard, successful run
verifies the report was produced, a missing report is a failure, and
`.set` reflects only the requested EA inputs — plus the
orchestrator-mandated RED tests for PR4: the generated `.ini` contains
NO credential/live-trading keys, a successful run returns the report
path, a missing report after a run is a backtest failure (not silent
success), a timeout/non-zero exit surface as `BacktestError`, and a
backtest against a non-research terminal fails closed before
`terminal64.exe` is ever launched.

PR2 (real-terminal compatibility fixes, traced to incident Engram
`rtb-mt5/terminal-isolation-process-kill`) adds the MANDATORY RED tests
for: `Expert=` relativized to the terminal's own `MQL5\\Experts`
directory (never absolute), job/`/config:` paths handed to the runner
being absolute, and report resolution against the terminal's own data
directory (`<name>.htm`, plus sibling PNG chart artifacts) rather than
the job's working directory — this REPLACES the pre-PR2 behavior of a
`report.xml` written directly into the job `cwd`.

`FakeBacktestRunner` here is a real, standalone `ProcessRunner` double
(not a mock) — same shape as PR3's `FakeCompileRunner`: it simulates
`terminal64.exe`'s REAL `--portable` tester-mode behavior by writing
`<report_name>.htm` (parsed out of the generated `.ini`'s `Report=`
line) into the TERMINAL'S OWN DIRECTORY (`Path(command[0]).parent` —
the same directory `os.path.realpath(approved.path)` resolves to, and
the same directory `run_backtest()` itself derives as `terminal_dir`),
never into the job `cwd` — mirroring the real, incident-confirmed
behavior, as a FILESYSTEM SIDE EFFECT, never stdout, so every test
below exercises `run_backtest()` completely without spawning any real
terminal.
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


def _research_terminal_under(
    tmp_path: Path, *, terminal_id: str = "research_01"
) -> tuple[ApprovedTarget, Path]:
    """Build an `ApprovedTarget` for a research terminal rooted at
    `tmp_path` (never the fixed `C:/MT5/Research-*` prefix) with a real
    `MQL5\\Experts` directory on disk, so tests can exercise the REAL
    `os.path.realpath()`-derived terminal/data directory (`Expert=`
    relativization, report-location resolution) without touching the
    filesystem outside `tmp_path`. Returns `(approved, experts_dir)` —
    `experts_dir` already created on disk."""
    terminal_root = tmp_path / "Research-01"
    exe_path = terminal_root / "terminal64.exe"
    experts_dir = terminal_root / "MQL5" / "Experts"
    experts_dir.mkdir(parents=True, exist_ok=True)

    terminal = TerminalConfig(
        id=terminal_id, path=str(exe_path), mode=Mode.RESEARCH, installed=True
    )
    approved = ApprovedTarget(terminal, research_prefix=str(tmp_path))
    return approved, experts_dir


@dataclass
class RecordedCall:
    command: list[str]
    cwd: Path
    timeout: float


def _extract_report_name(ini_path: Path) -> str:
    content = process.read_utf16le_log(ini_path)
    for line in content.splitlines():
        if line.startswith("Report="):
            return line.split("=", 1)[1]
    raise AssertionError(f"no Report= line found in {ini_path}")


class FakeBacktestRunner:
    """`ProcessRunner` double simulating `terminal64.exe`'s REAL
    `--portable` tester-mode behavior: on success it writes
    `<report_name>.htm` (and, if configured, sibling
    `<report_name><suffix>` PNG chart files) into the directory that
    `command[0]` (the spawned executable) lives in — i.e. the
    terminal's own data directory for a portable install — never into
    the job `cwd`. `report_name` is read back out of the `.ini` this
    module itself generated (`Report=` line), exactly mirroring how a
    real terminal resolves a bare `Report=` value."""

    def __init__(
        self,
        *,
        write_report: bool,
        exit_code: int = 0,
        timed_out: bool = False,
        report_content: str = "<html><body>report</body></html>",
        png_suffixes: tuple[str, ...] = (),
    ) -> None:
        self.write_report = write_report
        self.exit_code = exit_code
        self.timed_out = timed_out
        self.report_content = report_content
        self.png_suffixes = png_suffixes
        self.calls: list[RecordedCall] = []

    def run(self, command, *, cwd: Path, timeout: float) -> process.ProcessResult:
        self.calls.append(RecordedCall(command=list(command), cwd=Path(cwd), timeout=timeout))

        if self.write_report:
            data_dir = Path(command[0]).parent
            data_dir.mkdir(parents=True, exist_ok=True)
            report_name = _extract_report_name(Path(cwd) / "tester.ini")
            (data_dir / f"{report_name}.htm").write_text(
                self.report_content, encoding="utf-16-le"
            )
            for suffix in self.png_suffixes:
                (data_dir / f"{report_name}{suffix}").write_bytes(b"\x89PNG\r\n")

        return process.ProcessResult(
            exit_code=None if self.timed_out else self.exit_code,
            stdout="",
            stderr="",
            timed_out=self.timed_out,
        )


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


class TestExpertIsRelativeToExpertsDirectory:
    """MANDATORY RED test (PR2, task 2.1/2.5): `Expert=` is written as
    a path RELATIVE to the terminal's own `MQL5\\Experts` directory —
    MT5 prepends `Experts\\` itself, so an absolute (or
    differently-rooted) `Expert=` value double-prefixes and the EA is
    never found (confirmed real-terminal bug, incident Engram
    `rtb-mt5/terminal-isolation-process-kill`)."""

    def test_ex5_directly_under_experts_dir_becomes_bare_relative_expert_value(
        self, tmp_path: Path
    ) -> None:
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        job_dir = tmp_path / "job"
        fake_runner = FakeBacktestRunner(write_report=True)

        tester_backtest.run_backtest(
            approved,
            ex5_path,
            symbol="EURUSD",
            period="M15",
            from_date=date(2024, 1, 1),
            to_date=date(2024, 6, 1),
            runner=fake_runner,
            cwd=job_dir,
            research_prefix=str(tmp_path),
            timeout=30,
        )

        ini_content = process.read_utf16le_log(job_dir / "tester.ini")
        assert "Expert=MyEA.ex5" in ini_content.splitlines()

    def test_ea_in_experts_subfolder_relativizes_with_subfolder(self, tmp_path: Path) -> None:
        approved, experts_dir = _research_terminal_under(tmp_path)
        nested_dir = experts_dir / "RTB"
        nested_dir.mkdir()
        ex5_path = nested_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        job_dir = tmp_path / "job"
        fake_runner = FakeBacktestRunner(write_report=True)

        tester_backtest.run_backtest(
            approved,
            ex5_path,
            symbol="EURUSD",
            period="M15",
            from_date=date(2024, 1, 1),
            to_date=date(2024, 6, 1),
            runner=fake_runner,
            cwd=job_dir,
            research_prefix=str(tmp_path),
            timeout=30,
        )

        ini_content = process.read_utf16le_log(job_dir / "tester.ini")
        expected = f"Expert={Path('RTB') / 'MyEA.ex5'}"
        assert expected in ini_content.splitlines()

    def test_ex5_outside_experts_dir_raises_backtest_error_before_launch(
        self, tmp_path: Path
    ) -> None:
        approved, _experts_dir = _research_terminal_under(tmp_path)
        outside_ex5 = tmp_path / "MyEA.ex5"  # NOT under MQL5/Experts
        outside_ex5.write_bytes(b"\x00")
        fake_runner = FakeBacktestRunner(write_report=True)

        with pytest.raises(BacktestError, match="Experts"):
            tester_backtest.run_backtest(
                approved,
                outside_ex5,
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
            )

        assert fake_runner.calls == [], "must fail BEFORE the terminal is ever launched"


class TestLaunchCommandIncludesPortableFlag:
    """MANDATORY RED test (PR2, task 2.2): every backtest launch
    command includes `/portable` — required for a portable-install
    terminal to write `Report=<bare name>` relative to its own
    directory rather than the shared per-user MT5 data folder."""

    def test_portable_flag_present_on_backtest_launch_command(self, tmp_path: Path) -> None:
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        fake_runner = FakeBacktestRunner(write_report=True)

        tester_backtest.run_backtest(
            approved,
            ex5_path,
            symbol="EURUSD",
            period="M15",
            from_date=date(2024, 1, 1),
            to_date=date(2024, 6, 1),
            runner=fake_runner,
            cwd=tmp_path / "job",
            research_prefix=str(tmp_path),
            timeout=30,
        )

        assert "/portable" in fake_runner.calls[0].command


class TestPathsHandedToTheTerminalAreAbsolute:
    """MANDATORY RED test (PR2, task 2.3): the job directory, the
    `/config:` ini path, and the returned report path are all
    absolute — a `terminal64.exe` launched with a relative `cwd`/
    `/config:` resolves a relative path against ITS OWN interpretation
    of "relative", not necessarily the caller's (confirmed real-
    terminal bug class, incident Engram
    `rtb-mt5/terminal-isolation-process-kill`)."""

    def test_job_config_and_report_paths_are_absolute_even_with_relative_cwd(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        fake_runner = FakeBacktestRunner(write_report=True)

        report_path = tester_backtest.run_backtest(
            approved,
            ex5_path,
            symbol="EURUSD",
            period="M15",
            from_date=date(2024, 1, 1),
            to_date=date(2024, 6, 1),
            runner=fake_runner,
            cwd=Path("relative_job_dir"),  # relative on purpose
            research_prefix=str(tmp_path),
            timeout=30,
        )

        call = fake_runner.calls[0]
        assert call.cwd.is_absolute()
        config_arg = next(arg for arg in call.command if arg.startswith("/config:"))
        assert Path(config_arg.removeprefix("/config:")).is_absolute()
        assert report_path.is_absolute()


class TestReportResolvedFromTerminalDataDirectory:
    """MANDATORY RED test (PR2, task 2.4/2.7): the produced report is a
    bare `Report=<name>` value MT5 writes as `<name>.htm` relative to
    the portable terminal's OWN data directory (== install dir for a
    portable launch), never the job's working directory — confirmed
    real-terminal behavior, incident Engram
    `rtb-mt5/terminal-isolation-process-kill`. `run_backtest()` must
    find it there, copy it (plus sibling PNG chart artifacts) into the
    job dir as `report.htm`, and fail closed with `BacktestError` if it
    is never produced."""

    def test_report_htm_found_in_data_dir_and_copied_to_job_dir_with_pngs(
        self, tmp_path: Path
    ) -> None:
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        job_dir = tmp_path / "job"
        fake_runner = FakeBacktestRunner(
            write_report=True, png_suffixes=("-hst.png", "-mfemae.png")
        )

        report_path = tester_backtest.run_backtest(
            approved,
            ex5_path,
            symbol="EURUSD",
            period="M15",
            from_date=date(2024, 1, 1),
            to_date=date(2024, 6, 1),
            runner=fake_runner,
            cwd=job_dir,
            research_prefix=str(tmp_path),
            timeout=30,
        )

        assert report_path == job_dir / "report.htm"
        assert report_path.exists()
        assert report_path.read_text(encoding="utf-16-le") == fake_runner.report_content

        ini_content = process.read_utf16le_log(job_dir / "tester.ini")
        report_name = next(
            line.split("=", 1)[1]
            for line in ini_content.splitlines()
            if line.startswith("Report=")
        )
        # Produced by the terminal in ITS OWN directory, then DELETED
        # there once safely copied into the job dir (phase-4c review
        # backlog, WARNING fix — artifact cleanup): the terminal
        # install directory must not accumulate a report/PNG set per
        # backtest run.
        assert not (experts_dir.parent.parent / f"{report_name}.htm").exists()
        for suffix in fake_runner.png_suffixes:
            assert (job_dir / f"{report_name}{suffix}").exists()
            assert not (experts_dir.parent.parent / f"{report_name}{suffix}").exists()

    def test_no_report_produced_raises_backtest_error(self, tmp_path: Path) -> None:
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        fake_runner = FakeBacktestRunner(write_report=False)

        with pytest.raises(BacktestError, match="report"):
            tester_backtest.run_backtest(
                approved,
                ex5_path,
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
            )


class TestSuccessfulBacktestReturnsReportPath:
    """MANDATORY RED test: a successful run (fake runner writes a
    report file) returns the report path — success only after
    confirming the report exists (spec `backtest-single-run`,
    requirement "Successful run verifies report produced", task 4.4)."""

    def test_report_written_returns_its_path(self, tmp_path: Path) -> None:
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        job_dir = tmp_path / "job"
        fake_runner = FakeBacktestRunner(write_report=True, exit_code=0)

        report_path = tester_backtest.run_backtest(
            approved,
            ex5_path,
            symbol="EURUSD",
            period="M15",
            from_date=date(2024, 1, 1),
            to_date=date(2024, 6, 1),
            runner=fake_runner,
            cwd=job_dir,
            research_prefix=str(tmp_path),
            timeout=30,
        )

        assert report_path == job_dir / "report.htm"
        assert report_path.exists()
        assert len(fake_runner.calls) == 1

    def test_launch_uses_config_flag_against_generated_ini(self, tmp_path: Path) -> None:
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        job_dir = tmp_path / "job"
        fake_runner = FakeBacktestRunner(write_report=True, exit_code=0)

        tester_backtest.run_backtest(
            approved,
            ex5_path,
            symbol="EURUSD",
            period="M15",
            from_date=date(2024, 1, 1),
            to_date=date(2024, 6, 1),
            inputs={"StopLossPips": 50},
            runner=fake_runner,
            cwd=job_dir,
            research_prefix=str(tmp_path),
            timeout=30,
        )

        assert len(fake_runner.calls) == 1
        call = fake_runner.calls[0]
        # Not a strict `== approved.path` equality here (unlike
        # `test_tester_process.py`'s own launch tests, which
        # identity-patch `realpath`): this test exercises the REAL,
        # unpatched `os.path.realpath()`, which may legitimately
        # rewrite the string form of an already-canonical path (e.g.
        # short/long name normalization) without changing what it
        # points at on disk.
        assert Path(call.command[0]).name == "terminal64.exe"
        assert call.command[1] == f"/config:{job_dir / 'tester.ini'}"
        assert call.cwd == job_dir
        assert call.timeout == 30
        assert (job_dir / "tester.set").exists()


class TestMissingReportIsBacktestFailure:
    """MANDATORY RED test: missing report after a run is a backtest
    failure, never silent success (spec `backtest-single-run`,
    requirement "Successful run verifies report produced", task 4.5)."""

    def test_no_report_written_raises_backtest_error(self, tmp_path: Path) -> None:
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        fake_runner = FakeBacktestRunner(write_report=False, exit_code=0)

        with pytest.raises(BacktestError, match="no report"):
            tester_backtest.run_backtest(
                approved,
                ex5_path,
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
            )


class TestTimeoutAndNonZeroExitSurfaceAsBacktestError:
    """MANDATORY RED test: timeout / non-zero exit surface as the
    backtest error type (`BacktestError`), never a raw
    `ProcessLaunchError` leaking past this module's boundary."""

    def test_timeout_surfaces_as_backtest_error(self, tmp_path: Path) -> None:
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        fake_runner = FakeBacktestRunner(write_report=False, timed_out=True)

        with pytest.raises(BacktestError, match="timed out"):
            tester_backtest.run_backtest(
                approved,
                ex5_path,
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=1,
            )

    def test_non_zero_exit_surfaces_as_backtest_error(self, tmp_path: Path) -> None:
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        # Even though the fake also writes a report, a non-zero exit
        # (default check_exit_code=True — terminal64.exe's exit code IS
        # meaningful, unlike PR3's MetaEditor) must still surface as a
        # failure, never silently overridden by report presence.
        fake_runner = FakeBacktestRunner(write_report=True, exit_code=1)

        with pytest.raises(BacktestError):
            tester_backtest.run_backtest(
                approved,
                ex5_path,
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
            )


class TestNonPortableTerminalReportResolutionFailsClosed:
    """MANDATORY RED test (phase-4c review backlog, CONFIRMED-SEVERE
    fix #1): `run_backtest()` only knows how to resolve the produced
    report for a portable-install terminal (`portable=True`, the
    default) — `Report=<bare name>` is only guaranteed to land under
    the terminal's own directory in that mode. A caller explicitly
    opting out via `portable=False` must get a clear, typed
    `BacktestError` explaining why report resolution is unsupported,
    BEFORE the terminal is ever launched — never a confusing "report
    not found" that hides the real reason, and never a silent false
    success."""

    def test_portable_false_raises_clear_backtest_error_before_launch(
        self, tmp_path: Path
    ) -> None:
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        fake_runner = FakeBacktestRunner(write_report=True)

        with pytest.raises(BacktestError, match="portable"):
            tester_backtest.run_backtest(
                approved,
                ex5_path,
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
                portable=False,
            )

        assert fake_runner.calls == [], "must fail BEFORE the terminal is ever launched"


class TestArtifactsCleanedUpFromTerminalDirAfterCopy:
    """MANDATORY RED test (phase-4c review backlog, WARNING fix #6):
    after copying the produced `.htm` + sibling PNGs out of
    `terminal_dir`, `run_backtest()` must DELETE the originals from
    `terminal_dir` — otherwise the terminal install directory
    accumulates an unbounded report/PNG set for every backtest ever run
    against it."""

    def test_terminal_dir_originals_are_gone_only_job_dir_copies_remain(
        self, tmp_path: Path
    ) -> None:
        approved, experts_dir = _research_terminal_under(tmp_path)
        terminal_dir = experts_dir.parent.parent
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        job_dir = tmp_path / "job"
        fake_runner = FakeBacktestRunner(
            write_report=True, png_suffixes=("-hst.png", "-mfemae.png")
        )

        report_path = tester_backtest.run_backtest(
            approved,
            ex5_path,
            symbol="EURUSD",
            period="M15",
            from_date=date(2024, 1, 1),
            to_date=date(2024, 6, 1),
            runner=fake_runner,
            cwd=job_dir,
            research_prefix=str(tmp_path),
            timeout=30,
        )

        # No `.htm`/`.png` artifact from this run remains in the
        # terminal's own directory — only the job dir has copies.
        remaining_htm = list(terminal_dir.glob("report_*.htm"))
        remaining_png = list(terminal_dir.glob("report_*.png"))
        assert remaining_htm == [], f"terminal dir still has .htm artifacts: {remaining_htm}"
        assert remaining_png == [], f"terminal dir still has .png artifacts: {remaining_png}"

        assert report_path.exists()
        job_pngs = list(job_dir.glob("report_*.png"))
        assert len(job_pngs) == 2


class TestOriginalCleanupIsBestEffortNeverFailsARun:
    """MANDATORY RED test (phase-4c softening-pass fix, item B): the
    terminal_dir original-cleanup unlink (report + every PNG) is a NEW
    failure path added AFTER the report is already safely copied to
    the job dir. A transient failure to remove an ORIGINAL (e.g. a
    Windows AV/indexer file lock) must NEVER turn an otherwise
    -successful backtest into a reported `BacktestError` — `run_backtest()`
    MUST still return `report_path` even if cleanup partially (or
    entirely) fails, and every original must still be ATTEMPTED."""

    def test_unlink_oserror_does_not_fail_the_run_report_path_still_returned(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        job_dir = tmp_path / "job"
        fake_runner = FakeBacktestRunner(
            write_report=True, png_suffixes=("-hst.png", "-mfemae.png")
        )

        attempted: list[Path] = []
        real_unlink = Path.unlink

        def _flaky_unlink(self: Path, *args: object, **kwargs: object) -> None:
            attempted.append(self)
            raise OSError("file in use by another process (simulated AV lock)")

        monkeypatch.setattr(Path, "unlink", _flaky_unlink)

        report_path = tester_backtest.run_backtest(
            approved,
            ex5_path,
            symbol="EURUSD",
            period="M15",
            from_date=date(2024, 1, 1),
            to_date=date(2024, 6, 1),
            runner=fake_runner,
            cwd=job_dir,
            research_prefix=str(tmp_path),
            timeout=30,
        )

        # No exception raised despite every unlink failing — a
        # successful run is still reported as successful.
        assert report_path == job_dir / "report.htm"
        assert report_path.exists()

        # Every original (report + both PNGs) was still ATTEMPTED,
        # never skipped just because an earlier one failed.
        assert len(attempted) == 3
        assert real_unlink is not None  # sanity: original captured, unused directly

    def test_only_the_report_unlink_fails_pngs_still_attempted(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The report unlink failing FIRST must not short-circuit PNG
        cleanup — every original is still attempted independently."""
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        job_dir = tmp_path / "job"
        fake_runner = FakeBacktestRunner(
            write_report=True, png_suffixes=("-hst.png", "-mfemae.png")
        )

        real_unlink = Path.unlink
        attempted: list[Path] = []

        def _selective_unlink(self: Path, *args: object, **kwargs: object) -> None:
            attempted.append(self)
            if self.suffix == ".htm":
                raise OSError("simulated lock on the report file only")
            real_unlink(self, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", _selective_unlink)

        report_path = tester_backtest.run_backtest(
            approved,
            ex5_path,
            symbol="EURUSD",
            period="M15",
            from_date=date(2024, 1, 1),
            to_date=date(2024, 6, 1),
            runner=fake_runner,
            cwd=job_dir,
            research_prefix=str(tmp_path),
            timeout=30,
        )

        assert report_path.exists()
        # 1 report + 2 PNGs were all attempted, even though the report
        # unlink raised first.
        assert len(attempted) == 3


class TestCopyFailureSurfacesAsBacktestError:
    """MANDATORY RED test (phase-4c review backlog, WARNING fix #8):
    an `OSError` raised while copying the produced report (or a sibling
    PNG) out of `terminal_dir` must surface as a typed `BacktestError`
    with context, never a raw, unannotated `OSError`."""

    def test_report_copy_oserror_surfaces_as_backtest_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        fake_runner = FakeBacktestRunner(write_report=True)

        def _boom(*_args: object, **_kwargs: object) -> None:
            raise OSError("disk full (simulated)")

        monkeypatch.setattr(tester_backtest.shutil, "copyfile", _boom)

        with pytest.raises(BacktestError) as exc_info:
            tester_backtest.run_backtest(
                approved,
                ex5_path,
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
            )

        assert "disk full" in str(exc_info.value)
