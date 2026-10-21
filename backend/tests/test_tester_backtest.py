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

import hashlib
import json
import os
import subprocess
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pytest

from rtb.registry.loader import TerminalRegistry
from rtb.registry.models import Mode, TerminalConfig
from rtb.tester import backtest as tester_backtest
from rtb.tester import config_gen, process
from rtb.tester.attestation import (
    DependencyObservation,
    MarketDivergenceEvidence,
    TickAttestationError,
    TickStreamEvidence,
    ValidMarketDivergence,
)
from rtb.tester.errors import (
    BacktestError,
    BacktestLaunchError,
    ForeignTerminalRunningError,
    GuardRefusal,
)
from rtb.tester.guard import ApprovedTarget, approve
from rtb.tester.profile import TesterExecutionProfile as ExecutionProfile
from rtb.tester.receipt import (
    EffectiveRunInputs,
    EffectiveTesterConfiguration,
    ReservationIdentity,
)
from rtb.tester.tickdata import TickDatasetSnapshot


class TestClosedBarEarlyMarketDivergence:
    @staticmethod
    def _profile() -> ExecutionProfile:
        snapshot = '{"entries":[],"snapshot_version":1,"symbol":"eurusd"}'
        return ExecutionProfile(
            schema_version=1, model=4, deposit=10_000.0, currency="USD", leverage=100,
            terminal_id="research_01", terminal_build=6000, tester_agent="local",
            broker="Broker", data_server="Broker-Demo", account_mode="hedging",
            symbol="EURUSD", symbol_suffix="", symbol_digits=5, point=0.00001,
            contract_size=100_000.0, volume_min=0.01, volume_max=100.0,
            volume_step=0.01, stops_level_points=0, freeze_level_points=0,
            spread_points=10.0, commission_per_lot=7.0, swap_long=-1.0,
            swap_short=0.5, slippage_points=2.0, sessions=("00:00-23:59",),
            timezone="UTC", dataset_snapshot_json=snapshot,
            dataset_sha256=hashlib.sha256(snapshot.encode()).hexdigest(),
        )

    @classmethod
    def _reservation(cls, ex5: Path) -> ReservationIdentity:
        profile = cls._profile()
        return ReservationIdentity(
            candidate_id="cand-1", campaign_id="campaign-1", design_sha256="c" * 64,
            code_sha256=hashlib.sha256(b"compiled").hexdigest(),
            campaign_profile_sha256="d" * 64,
            requested_profile_sha256=profile.canonical_sha256(),
            causal_authority_sha256="e" * 64, terminal_id="research_01",
            terminal_build=6000, dataset_sha256=profile.dataset_sha256, model=4,
            requested_period="H1", requested_parameters_json="{}",
            requested_window_from_utc="2026-01-01T00:00:00Z",
            requested_window_to_utc="2026-01-02T00:00:00Z", attempt_nonce="1" * 32,
        )

    @staticmethod
    def _frames(reservation: ReservationIdentity) -> tuple[str, str]:
        def frame(event: str) -> str:
            payload = {
                "actual": {"model": 4, "slippage": 5.0}, "attempt_id": "attempt-1",
                "domain": "rtb.tester.attestation", "event": event,
                "reservation_sha256": reservation.canonical_sha256(), "schema_version": 2,
            }
            if event == "END":
                payload.update(count=1, digest="d" * 64, observations=[])
            return "RTB_ATTEST|" + json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return frame("START"), frame("END")

    def _execute(self, tmp_path: Path, observer: object, *, evaluation_mode: str):
        report, ex5 = tmp_path / "report.htm", tmp_path / "candidate.ex5"
        report.write_text("report", encoding="utf-8")
        ex5.write_bytes(b"compiled")
        profile, reservation = self._profile(), self._reservation(ex5)
        frames = self._frames(reservation)
        logs = iter((b"", ("\n".join(frames) + "\n").encode()))
        return tester_backtest.execute_attested_diagnostic_backtest(
            object(), ex5, profile=profile, period="H1", from_date=date(2026, 1, 1),
            to_date=date(2026, 1, 2),
            dataset_probe=lambda _stage: TickDatasetSnapshot(1, "eurusd", ()),
            reservation_identity=reservation, tester_runner=lambda *_a, **_k: report,
            attestation_attempt_id="attempt-1", log_probe=lambda: next(logs),
            independent_observer=observer, evaluation_mode=evaluation_mode,
        )

    def test_closed_bar_retains_early_divergence_without_a_second_verify(
        self, tmp_path: Path
    ) -> None:
        expected = EffectiveRunInputs(
            "H1", "{}", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
        )
        divergence = MarketDivergenceEvidence(
            TickStreamEvidence(b"source", 1, "a" * 64),
            TickStreamEvidence(b"independent", 1, "b" * 64),
            (),
        )
        observation = DependencyObservation(
            "EMA", "H1", "2026-01-01T00:00:00", "2026-01-01T01:00:00",
            True, "2026-01-01T01:00:00", 20,
        )
        frames = self._frames(self._reservation(tmp_path / "candidate.ex5"))

        class Observer:
            journal_mode = "append"
            verify_calls = 0

            def begin(self, _baseline: bytes) -> None:
                pass

            def effective_configuration(self):
                return EffectiveTesterConfiguration.from_profile(
                    TestClosedBarEarlyMarketDivergence._profile()
                )

            def effective_inputs(self):
                self.verify()
                return expected

            def frames(self):
                return frames

            def verify(self):
                self.verify_calls += 1
                raise ValidMarketDivergence(divergence, (observation,))
        observer = Observer()
        result = self._execute(tmp_path, observer, evaluation_mode="closed_bar")
        assert result.market_divergence is divergence
        assert result.observations == (observation,)
        assert result.receipt.post_run_evidence.delivered_stream_sha256 == "b" * 64
        assert observer.verify_calls == 1

    def test_tick_mode_and_other_attestation_errors_propagate(self, tmp_path: Path) -> None:
        divergence = ValidMarketDivergence(MarketDivergenceEvidence(
            TickStreamEvidence(b"s", 1, "a" * 64), TickStreamEvidence(b"i", 1, "b" * 64), (),
        ))
        class DivergentObserver:
            journal_mode = "append"

            def begin(self, _baseline: bytes) -> None:
                pass

            def effective_configuration(self):
                return EffectiveTesterConfiguration.from_profile(
                    TestClosedBarEarlyMarketDivergence._profile()
                )

            def effective_inputs(self):
                raise divergence
        with pytest.raises(ValidMarketDivergence):
            self._execute(tmp_path, DivergentObserver(), evaluation_mode="tick")
        class ErrorObserver(DivergentObserver):
            def effective_inputs(self):
                raise TickAttestationError("independent input evidence failed")
        with pytest.raises(TickAttestationError, match="input evidence failed"):
            self._execute(tmp_path, ErrorObserver(), evaluation_mode="closed_bar")

    def test_matching_evidence_is_unchanged(self, tmp_path: Path) -> None:
        expected = EffectiveRunInputs(
            "H1", "{}", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
        )
        frames = self._frames(self._reservation(tmp_path / "candidate.ex5"))

        class Observer:
            journal_mode = "append"
            verify_calls = 0

            def begin(self, _baseline: bytes) -> None:
                pass

            def effective_configuration(self):
                return EffectiveTesterConfiguration.from_profile(
                    TestClosedBarEarlyMarketDivergence._profile()
                )

            def effective_inputs(self):
                self.verify()
                return expected

            def frames(self):
                return frames

            def verify(self):
                self.verify_calls += 1
                return TickStreamEvidence(b"stream", 1, "d" * 64), ()
        observer = Observer()
        result = self._execute(tmp_path, observer, evaluation_mode="closed_bar")
        assert result.market_divergence is None
        assert observer.verify_calls == 2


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


@pytest.fixture(autouse=True)
def _no_real_process_inventory(monkeypatch: pytest.MonkeyPatch) -> None:
    """Autouse isolation for EVERY test in this file: replaces ONLY the
    production `PowerShellProcessLister.list_processes` OBSERVATION with a
    deterministic synthetic inventory (nothing is reported running).

    Every test below is a FAKE-RUNNER unit test — it injects a
    `ProcessRunner` double and never spawns a real terminal — yet
    `run_backtest()` still reaches `process.launch()`, whose
    already-running-terminal preflight constructs
    `PowerShellProcessLister()` whenever no `process_lister` is injected.
    Left real, that shells out to a live PowerShell `Get-CimInstance`
    query against the ACTUAL machine on every call, so a genuine
    `terminal64.exe` running for any unrelated reason — or a fail-closed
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
    (`fake_runner.calls == []` for a launch refused BEFORE the terminal
    is spawned) keeps its full meaning rather than being satisfied by
    an inert `launch()`."""

    def _no_processes(self: object, image_name: str) -> list[tuple[int, str]]:
        return []

    monkeypatch.setattr(process.PowerShellProcessLister, "list_processes", _no_processes)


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

        # Strip the leading UTF-16LE BOM MT5's `.set` parser requires
        # (F1 real-terminal fix) before parsing the input lines.
        content = process.read_utf16le_log(set_path).lstrip("﻿")
        lines = [line for line in content.splitlines() if line]
        parsed = dict(line.split("=", 1) for line in lines)

        assert parsed == {
            "StopLossPips": "50",
            "TakeProfitPips": "100",
            # lowercase, MT5's own `.set` boolean convention (fix
            # `phase-2-tester-hardening`, F9) — never Python's
            # `str(True)` == `"True"`.
            "UseTrailingStop": "true",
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
                # This fake NEVER writes a report, so the whole point of
                # the run is the expiry path. `0` restores the original
                # one-shot check instead of burning
                # `DEFAULT_REPORT_WAIT_SECONDS` proving what this fake
                # already guarantees.
                report_wait_seconds=0,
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
        # F1: the `.set` MT5 actually reads is written under the
        # terminal's own `MQL5\Profiles\Tester\` directory, referenced
        # from the `.ini` via `ExpertParameters=` — the job dir no
        # longer gets a (dead, never-read) `tester.set` at all.
        assert not (job_dir / "tester.set").exists()
        ini_content = process.read_utf16le_log(job_dir / "tester.ini")
        ini_lines = ini_content.splitlines()
        expert_parameters_line = next(
            line for line in ini_lines if line.startswith("ExpertParameters=")
        )
        set_basename = expert_parameters_line.split("=", 1)[1]
        assert set_basename.endswith(".set")
        terminal_dir = experts_dir.parent.parent
        assert (terminal_dir / "MQL5" / "Profiles" / "Tester" / set_basename).exists() is False, (
            "the Profiles\\Tester .set file is best-effort cleaned up "
            "after a successful run"
        )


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
                # See the sibling expiry test: `0` is the original
                # one-shot check. The scenario this pins -- "exit 0 but
                # missing report is a failure" -- must stay true at
                # EVERY bound, which the dedicated wait tests below
                # assert separately for a non-zero one.
                report_wait_seconds=0,
            )


class _FakeClock:
    """Fake `time` for the report wait (change
    `backtest-restart-safe-report`), mirroring `test_tester_process.py`'s
    own `_FakeClock`.

    BOTH `sleep` and `monotonic` must be faked together: the wait is
    bounded on `time.monotonic()`, so faking `sleep` alone would leave
    `monotonic()` reading the real clock and turn every "fast" test into
    a real multi-second wait."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class TestReportWaitSurvivesATerminalRestart:
    """The report wait (change `backtest-restart-safe-report`).

    `process.launch()` returning means the process we spawned exited —
    NOT that the tester ran. With an MT5 LiveUpdate pending the terminal
    hands off to an updater and exits 0 without testing, and a restarted
    build writes the report seconds later. These tests pin that the wait
    recovers that case, that it still fails when nothing ever arrives,
    and that it never hands a half-written report to the parser."""

    def _run(self, tmp_path: Path, fake_runner: object, **kwargs: object) -> Path:
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        return tester_backtest.run_backtest(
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
            **kwargs,
        )

    def _terminal_dir(self, tmp_path: Path) -> Path:
        approved, _ = _research_terminal_under(tmp_path)
        return Path(approved.path).parent

    def test_report_written_after_the_process_exited_is_still_picked_up(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The restart case: nothing at exit, a report appears during
        the wait, and the run succeeds instead of failing falsely."""
        clock = _FakeClock()
        monkeypatch.setattr(tester_backtest.time, "sleep", clock.sleep)
        monkeypatch.setattr(tester_backtest.time, "monotonic", clock.monotonic)

        terminal_dir = self._terminal_dir(tmp_path)
        job_dir = tmp_path / "job"
        fake_runner = FakeBacktestRunner(write_report=False)

        original_sleep = clock.sleep

        def sleep_then_maybe_write(seconds: float) -> None:
            original_sleep(seconds)
            # The restarted terminal finishes and writes the report
            # while we are waiting -- two samples in, so the wait is
            # genuinely exercised rather than short-circuited.
            if len(clock.sleeps) == 2:
                report_name = _extract_report_name(job_dir / "tester.ini")
                (terminal_dir / f"{report_name}.htm").write_text(
                    "<html><body>late</body></html>", encoding="utf-16-le"
                )

        monkeypatch.setattr(tester_backtest.time, "sleep", sleep_then_maybe_write)

        report_path = self._run(tmp_path, fake_runner, report_wait_seconds=30)

        assert report_path.exists()
        assert report_path.name == "report.htm"
        # It genuinely waited rather than finding it on the fast path.
        assert clock.sleeps

    def test_report_that_never_arrives_still_fails_after_the_bound(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The wait DELAYS a failure, it never removes one -- the spec
        scenario "exit 0 but missing report is a failure" holds at a
        non-zero bound too, not only at the `0` the sibling tests use."""
        clock = _FakeClock()
        monkeypatch.setattr(tester_backtest.time, "sleep", clock.sleep)
        monkeypatch.setattr(tester_backtest.time, "monotonic", clock.monotonic)

        fake_runner = FakeBacktestRunner(write_report=False, exit_code=0)

        with pytest.raises(BacktestError, match="no report"):
            self._run(tmp_path, fake_runner, report_wait_seconds=30)

        # Bounded: it stopped, and it did not spin unbounded getting there.
        assert clock.now >= 30
        assert len(clock.sleeps) <= 30 / tester_backtest.REPORT_WAIT_POLL_SECONDS + 1

    def test_a_report_still_being_written_is_not_copied_early(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A file that exists is not a file that is finished. During the
        wait the writer is a process we never spawned, so appearance
        alone must not satisfy the check -- otherwise a truncated `.htm`
        reaches `parse_report`.

        The growth spans THREE samples on purpose. With growth over only
        two, the file is already complete by the time a second non-`None`
        sample is taken, so a weaker implementation that returned on
        "seen twice" regardless of size EQUALITY would still copy the
        finished file and pass -- the test would assert nothing. Growing
        at samples 2, 3 and 4 and settling at 5 means such an
        implementation returns at sample 3, while the file still holds
        the 150-char prefix, and the final assertion fails."""
        clock = _FakeClock()
        monkeypatch.setattr(tester_backtest.time, "sleep", clock.sleep)
        monkeypatch.setattr(tester_backtest.time, "monotonic", clock.monotonic)

        terminal_dir = self._terminal_dir(tmp_path)
        job_dir = tmp_path / "job"
        fake_runner = FakeBacktestRunner(write_report=False)
        full = "<html><body>" + ("x" * 400) + "</body></html>"
        growth = {2: full[:50], 3: full[:150], 4: full}

        original_sleep = clock.sleep

        def sleep_then_grow(seconds: float) -> None:
            original_sleep(seconds)
            chunk = growth.get(len(clock.sleeps))
            if chunk is None:
                return
            report_name = _extract_report_name(job_dir / "tester.ini")
            (terminal_dir / f"{report_name}.htm").write_text(chunk, encoding="utf-16-le")

        monkeypatch.setattr(tester_backtest.time, "sleep", sleep_then_grow)

        report_path = self._run(tmp_path, fake_runner, report_wait_seconds=30)

        # The copy observed the SETTLED file, never an intermediate prefix.
        assert report_path.read_text(encoding="utf-16-le") == full

    def test_an_empty_report_never_satisfies_the_wait(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A zero-byte report is stable across samples but is not a
        report. Without the non-zero clause the wait would return on the
        second empty sample and copy an empty `.htm` to the parser."""
        clock = _FakeClock()
        monkeypatch.setattr(tester_backtest.time, "sleep", clock.sleep)
        monkeypatch.setattr(tester_backtest.time, "monotonic", clock.monotonic)

        terminal_dir = self._terminal_dir(tmp_path)
        job_dir = tmp_path / "job"
        fake_runner = FakeBacktestRunner(write_report=False)
        full = "<html><body>settled</body></html>"

        original_sleep = clock.sleep

        def sleep_then_touch_then_fill(seconds: float) -> None:
            original_sleep(seconds)
            n = len(clock.sleeps)
            report_name = _extract_report_name(job_dir / "tester.ini")
            produced = terminal_dir / f"{report_name}.htm"
            if n == 2:
                # Created, still empty -- and it STAYS empty across the
                # next sample too, so size-equality alone is satisfied.
                produced.write_bytes(b"")
            elif n == 4:
                produced.write_text(full, encoding="utf-16-le")

        monkeypatch.setattr(tester_backtest.time, "sleep", sleep_then_touch_then_fill)

        report_path = self._run(tmp_path, fake_runner, report_wait_seconds=30)

        assert report_path.read_text(encoding="utf-16-le") == full

    @pytest.mark.parametrize("bound", [float("inf"), float("nan"), -1.0, 0.0])
    def test_a_non_positive_or_non_finite_bound_never_waits(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bound: float
    ) -> None:
        """A bounded wait must be bounded. `inf` would loop forever, and
        `nan` compares False against everything -- both are refused into
        the one-shot check rather than honoured, alongside the ordinary
        non-positive values."""
        clock = _FakeClock()
        monkeypatch.setattr(tester_backtest.time, "sleep", clock.sleep)
        monkeypatch.setattr(tester_backtest.time, "monotonic", clock.monotonic)

        fake_runner = FakeBacktestRunner(write_report=False, exit_code=0)

        with pytest.raises(BacktestError, match="no report"):
            self._run(tmp_path, fake_runner, report_wait_seconds=bound)

        assert clock.sleeps == []

    def test_report_present_at_exit_costs_no_wait_at_all(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The overwhelmingly common case pays nothing: the process we
        waited on already exited, so a report present now was fully
        written and closed before that exit."""
        clock = _FakeClock()
        monkeypatch.setattr(tester_backtest.time, "sleep", clock.sleep)
        monkeypatch.setattr(tester_backtest.time, "monotonic", clock.monotonic)

        fake_runner = FakeBacktestRunner(write_report=True)

        report_path = self._run(tmp_path, fake_runner)

        assert report_path.exists()
        assert clock.sleeps == []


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
        assert sorted(path.suffix for path in attempted) == [".htm", ".png", ".png", ".set"]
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
        # Report, PNGs and the namespace .set are independently cleaned up.
        assert sorted(path.suffix for path in attempted) == [".htm", ".png", ".png", ".set"]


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


class TestExpertParametersWiring:
    """MANDATORY RED tests (fix `phase-2-tester-hardening`, F1): EA
    `inputs` are actually WIRED into the launch, not merely written to
    a `.set` MT5 never reads. `config_gen._build_tester_ini_lines()`
    must emit `ExpertParameters=<name>.set` referencing a `.set` file
    genuinely written under the terminal's own
    `MQL5\\Profiles\\Tester\\` directory — the ONLY place MT5 resolves
    that key from. Input-less runs also carry the program-owned pending
    namespace through that same channel."""

    def test_with_inputs_ini_has_expert_parameters_line_referencing_a_profiles_tester_set(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        job_dir = tmp_path / "job"
        terminal_dir = experts_dir.parent.parent
        fake_runner = FakeBacktestRunner(write_report=True)

        real_write_ea_set_file = tester_backtest.write_ea_set_file
        recorded_set_paths: list[Path] = []

        def _spy_write_ea_set_file(inputs: object, path: object) -> Path:
            written = real_write_ea_set_file(inputs, path)
            # Captured DURING the call — i.e. BEFORE the post-run
            # best-effort cleanup unlinks it — so this proves the file
            # genuinely existed on disk at the right location, not just
            # that the .ini referenced a plausible-looking name.
            recorded_set_paths.append(Path(path))
            assert Path(path).exists()
            return written

        monkeypatch.setattr(tester_backtest, "write_ea_set_file", _spy_write_ea_set_file)

        report_path = tester_backtest.run_backtest(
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

        assert report_path.exists()
        assert len(recorded_set_paths) == 1
        set_path = recorded_set_paths[0]
        assert set_path.parent == terminal_dir / "MQL5" / "Profiles" / "Tester"
        assert set_path.suffix == ".set"

        ini_content = process.read_utf16le_log(job_dir / "tester.ini")
        # `line for line if line` filters the platform-line-ending
        # artifact `write_text()`'s default universal-newline
        # translation introduces on Windows (pre-existing codebase
        # quirk, same filtering every other test in this file already
        # applies — not something this fix changes).
        lines = [line for line in ini_content.splitlines() if line]
        assert lines[0] == "[Tester]"
        assert lines[1] == "Expert=MyEA.ex5"
        assert lines[2] == f"ExpertParameters={set_path.name}"

        # Best-effort cleanup (F1) — the Profiles\Tester .set is gone
        # once run_backtest() has returned successfully.
        assert not set_path.exists()

    def test_no_inputs_still_writes_namespace_set_and_cleans_it(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        job_dir = tmp_path / "job"
        terminal_dir = experts_dir.parent.parent
        fake_runner = FakeBacktestRunner(write_report=True)

        calls: list[Path] = []
        original_writer = tester_backtest.write_ea_set_file

        def record(inputs, path):
            calls.append(Path(path))
            return original_writer(inputs, path)

        monkeypatch.setattr(tester_backtest, "write_ea_set_file", record)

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

        assert len(calls) == 1
        assert not calls[0].exists()

        ini_content = process.read_utf16le_log(job_dir / "tester.ini")
        assert f"ExpertParameters={calls[0].name}" in ini_content

        profiles_tester_dir = terminal_dir / "MQL5" / "Profiles" / "Tester"
        assert not profiles_tester_dir.exists() or list(profiles_tester_dir.glob("*.set")) == []


class TestSetFileOSErrorSurfacesAsBacktestError:
    """MANDATORY RED tests (fix `phase-2-tester-hardening`, R2-F1): an
    `OSError` raised while creating the `Profiles\\Tester` directory or
    writing the `.set` file (permission denied, disk full, an AV/
    indexer lock) must surface as this module's own typed
    `BacktestError` — previously untyped and able to escape past a
    caller that only catches `BacktestError`, breaking the very
    contract F5 already tightened for every other IO operation in this
    function. A partially-written `.set` file must still be cleaned up
    best-effort by the same `finally` that handles the successful-run
    case."""

    def test_write_ea_set_file_oserror_surfaces_as_backtest_error_and_cleans_up(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        fake_runner = FakeBacktestRunner(write_report=True)

        recorded_set_paths: list[Path] = []

        def _failing_write_ea_set_file(inputs: object, path: object) -> Path:
            # Simulate a genuinely PARTIAL write (as a real disk-full/
            # AV-lock failure could leave behind) before failing, so
            # this test also proves the `finally` cleanup removes it.
            Path(path).write_bytes(b"partial")
            recorded_set_paths.append(Path(path))
            raise OSError("simulated disk full")

        monkeypatch.setattr(tester_backtest, "write_ea_set_file", _failing_write_ea_set_file)

        with pytest.raises(BacktestError, match=r"\.set"):
            tester_backtest.run_backtest(
                approved,
                ex5_path,
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                inputs={"StopLossPips": 50},
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
            )

        assert fake_runner.calls == [], "must fail BEFORE the terminal is ever launched"
        assert len(recorded_set_paths) == 1
        assert not recorded_set_paths[0].exists(), (
            "a partially-written .set file must be cleaned up best-effort "
            "even when the write itself failed"
        )

    def test_profiles_tester_mkdir_oserror_surfaces_as_backtest_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        fake_runner = FakeBacktestRunner(write_report=True)

        real_mkdir = Path.mkdir

        def _failing_mkdir(self: Path, *args: object, **kwargs: object) -> None:
            if self.name == "Tester":
                raise OSError("simulated permission denied")
            return real_mkdir(self, *args, **kwargs)

        monkeypatch.setattr(Path, "mkdir", _failing_mkdir)

        with pytest.raises(BacktestError, match=r"\.set"):
            tester_backtest.run_backtest(
                approved,
                ex5_path,
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                inputs={"StopLossPips": 50},
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
            )

        assert fake_runner.calls == [], "must fail BEFORE the terminal is ever launched"


class TestIniFileOSErrorSurfacesAsBacktestError:
    """MANDATORY RED test (fix `phase-2-tester-hardening`, P1): an
    `OSError` raised by `write_tester_ini()` must surface as a
    `BacktestError` naming the `.ini` file that actually failed to
    write — previously misattributed to the `.set` file (with a
    misleading `at None` on a no-inputs run, since `profile_set_path`
    is only ever set when `inputs` is non-empty)."""

    def test_write_tester_ini_oserror_on_no_inputs_run_names_ini_not_set(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        fake_runner = FakeBacktestRunner(write_report=True)

        def _failing_write_tester_ini(config: object, path: object) -> Path:
            raise OSError("simulated disk full")

        monkeypatch.setattr(tester_backtest, "write_tester_ini", _failing_write_tester_ini)

        with pytest.raises(BacktestError) as exc_info:
            tester_backtest.run_backtest(
                approved,
                ex5_path,
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                # No `inputs` -> `profile_set_path` stays `None`; the
                # bug this test guards against formatted the message as
                # "...at None" instead of naming the .ini.
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
            )

        message = str(exc_info.value)
        assert ".ini" in message, f"expected the .ini path named in the error, got: {message!r}"
        assert "at None" not in message, (
            f"must never misattribute an .ini write failure to the (unset) "
            f".set path: {message!r}"
        )
        assert fake_runner.calls == [], "must fail BEFORE the terminal is ever launched"


class TestBooleanInputsRenderLowercase:
    """MANDATORY RED test (fix `phase-2-tester-hardening`, F9): a
    Python `bool` EA input must render as MT5's own lowercase
    `true`/`false` `.set` convention, never Python's `str(True)` ==
    `"True"`."""

    def test_true_and_false_inputs_render_lowercase(self, tmp_path: Path) -> None:
        set_path = tmp_path / "tester.set"

        config_gen.write_ea_set_file(
            {"UseTrailingStop": True, "UseHedging": False}, set_path
        )

        content = process.read_utf16le_log(set_path).lstrip("﻿")
        parsed = dict(line.split("=", 1) for line in content.splitlines() if line)
        assert parsed == {"UseTrailingStop": "true", "UseHedging": "false"}


class TestConfigErrorAndValueErrorSurfaceAsBacktestError:
    """MANDATORY RED test (fix `phase-2-tester-hardening`, F5): a
    `ConfigError` (or bare `ValueError`) raised while building the
    `BacktestConfig`/writing the `.ini`/`.set` must surface as this
    module's own typed `BacktestError` — never leak past `run_backtest()`
    untyped, where a caller that only catches `BacktestError` would
    otherwise miss it entirely."""

    def test_control_character_in_symbol_surfaces_as_backtest_error(
        self, tmp_path: Path
    ) -> None:
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        fake_runner = FakeBacktestRunner(write_report=True)

        with pytest.raises(BacktestError):
            tester_backtest.run_backtest(
                approved,
                ex5_path,
                symbol="EURUSD\r\n[Common]\r\nLogin=5",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
            )

        assert fake_runner.calls == [], "must fail BEFORE the terminal is ever launched"

    def test_invalid_deposit_surfaces_as_backtest_error_not_bare_config_error(
        self, tmp_path: Path
    ) -> None:
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        fake_runner = FakeBacktestRunner(write_report=True)

        with pytest.raises(BacktestError):
            tester_backtest.run_backtest(
                approved,
                ex5_path,
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                deposit=-1.0,
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=30,
            )

        assert fake_runner.calls == [], "must fail BEFORE the terminal is ever launched"

    def test_type_error_for_non_approved_target_still_propagates_unwrapped(
        self, tmp_path: Path
    ) -> None:
        """Guards against an over-broad `except` in the F5 fix: the
        `TypeError` raised for a non-`ApprovedTarget` caller must NEVER
        be caught/rewrapped as `BacktestError`."""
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


class TestLaunchFaultsAreDistinguishableFromGenuineFailures:
    """`BacktestLaunchError` gives the backtest side the environment/
    genuine split `CompileLaunchError` has always given the compile side.
    Before it existed, `rtb.tester.errors` had no backtest-side transient
    subtype, so a caller could not tell "the terminal never launched
    cleanly" from "this candidate is broken" -- and `rtb.flow.generation`
    aborted its whole bounded loop on either. (Precisely: it does wrap the
    loop body, but only in a `BaseException` quarantine handler that
    re-raises, so neither `smoke_fn` nor `diagnostic_backtest_fn` has a
    handler that HANDLES its failure.)

    The boundary these tests pin is "did the process ever START". Only
    never-started conditions are narrowed; everything that RAN (a timeout,
    a non-zero exit) and the no-report case all stay on the base class,
    because a candidate EA can cause each of those. Both directions are
    pinned, so neither a blanket-narrowing nor a narrow-nothing
    implementation passes."""

    def test_a_timeout_is_NOT_typed_as_an_environment_fault(self, tmp_path: Path) -> None:
        """Took a third review round to get right. `timeout` here bounds
        the ENTIRE tester run, not the spawn, so a candidate EA with a
        non-terminating loop exhausts it -- a timeout is therefore as
        plausibly the candidate's fault as the host's, exactly like a
        non-zero exit. An earlier draft narrowed it and asserted "never a
        candidate defect", which was the same unproven guarantee this
        change had already removed one condition over.

        The compile side is genuinely different and stays narrowed: its
        timeout bounds a COMPILE, not the execution of candidate logic."""
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        fake_runner = FakeBacktestRunner(write_report=False, timed_out=True)

        with pytest.raises(BacktestError) as caught:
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
        assert not isinstance(caught.value, BacktestLaunchError)
        assert "timed out" in str(caught.value)

    def test_a_non_zero_exit_is_NOT_typed_as_an_environment_fault(self, tmp_path: Path) -> None:
        """The boundary that review moved. A non-zero exit reaches the
        same `except ProcessLaunchError` neighbourhood as a launch fault,
        but it means the tester RAN and reported failure -- which a
        candidate EA that crashes the tester produces. `run_backtest()`
        keeps `check_exit_code=True` exactly because that code carries
        signal here, so labelling it an environment fault would send an
        operator to retry infrastructure while the candidate is what
        broke. It stays on the base class, via `ProcessExitCodeError`.

        Note the compile side cannot even reach this question:
        `compile_ea()` launches with `check_exit_code=False`."""
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        fake_runner = FakeBacktestRunner(write_report=True, exit_code=1)

        with pytest.raises(BacktestError) as caught:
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
        assert not isinstance(caught.value, BacktestLaunchError)
        assert "exited with code 1" in str(caught.value)

    def test_a_clean_exit_with_no_report_is_NOT_narrowed(self, tmp_path: Path) -> None:
        """The deliberate omission, pinned so it cannot be "completed" by
        accident. A process that exits ZERO and then produces no report
        within the bounded poll is the MT5-LiveUpdate signature -- and it
        is also exactly what a genuinely broken EA looks like. Nothing
        available distinguishes them: enumerating processes was refused
        because the updater's image name is unestablished, and a
        wall-clock threshold is the same unverified inference wearing a
        number. So this stays on the BASE class, honestly."""
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        fake_runner = FakeBacktestRunner(write_report=False, exit_code=0)

        with pytest.raises(BacktestError) as caught:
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
                report_wait_seconds=0.0,
            )
        assert not isinstance(caught.value, BacktestLaunchError)
        assert "produced no report" in str(caught.value)

    def test_a_never_started_launch_IS_typed_as_an_environment_fault(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The positive direction, and what the type is actually FOR. A
        foreign terminal already holding the target means nothing of the
        candidate ever executed, so this is unambiguously the
        environment's fault. Without this test the class would only pin
        exclusions and a blanket "never narrow anything" implementation
        would pass."""
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")

        def _refuse_foreign(*args, **kwargs):
            raise ForeignTerminalRunningError("a foreign terminal is already running")

        monkeypatch.setattr(tester_backtest.process, "launch", _refuse_foreign)

        with pytest.raises(BacktestLaunchError):
            tester_backtest.run_backtest(
                approved,
                ex5_path,
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                cwd=tmp_path / "job",
                research_prefix=str(tmp_path),
                timeout=1,
            )

    def test_the_narrowed_type_stays_catchable_as_the_base_type(self) -> None:
        """Subclassing is what keeps this change behaviour-preserving for
        every existing caller -- including `orchestrator/models.py`'s
        RETRYABLE tuple, which lists `BacktestError` and therefore already
        covers the narrower type with no edit."""
        assert issubclass(BacktestLaunchError, BacktestError)

    def test_journal_seal_miss_is_BacktestJournalSealError_not_LaunchError_or_base_BacktestError(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The expanded mapping pin keeps journal sealing distinct from launch faults."""
        from rtb.tester.errors import BacktestJournalSealError, OwnedJournalSealError

        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        monkeypatch.setattr(
            tester_backtest.process,
            "launch",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(
                OwnedJournalSealError("owned journal did not expose required sealed evidence")
            ),
        )

        with pytest.raises(BacktestJournalSealError) as caught:
            tester_backtest.run_backtest(
                approved, ex5_path, symbol="EURUSD", period="M15",
                from_date=date(2024, 1, 1), to_date=date(2024, 6, 1),
                cwd=tmp_path / "job", research_prefix=str(tmp_path), timeout=1,
            )

        assert not isinstance(caught.value, BacktestLaunchError)
        assert type(caught.value) is BacktestJournalSealError


class TestWriteContainmentPrecedesTheSpawnGuard:
    """Change `tester-write-containment`.

    `guard.approve()` validates LEXICALLY only, by design. The one
    filesystem-resolving boundary check lived in `process.launch()`, at
    SPAWN time. But `run_backtest()` writes the per-run `.set` file into
    the terminal's own `MQL5/Profiles/Tester/` BEFORE it ever calls
    `launch()` -- so a target whose realpath escapes the research prefix
    had its spawn correctly refused while the WRITES had already landed
    in a tree that is not the research one.

    The comment above the `terminal_dir` computation said it performs
    "the same computation `process.launch()` performs internally". That
    was true, and is exactly how the gap survived review: it copied the
    computation and not the REFUSAL that follows it.

    These tests use a real directory junction, because that is the only
    way to produce the actual condition -- a path that passes the lexical
    check and resolves elsewhere. Passing a mismatched `research_prefix`
    argument would NOT reproduce it: the check reads the boundary the
    TOKEN was approved against, which is the correct source and cannot be
    contradicted by a caller's argument.
    """

    @staticmethod
    def _junction(link: Path, target: Path) -> bool:
        """Create a Windows directory junction, or return False if this
        platform/user cannot. Junctions need no elevation on Windows."""
        if os.name != "nt":
            return False
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            check=False,
        )
        return result.returncode == 0 and link.exists()

    def test_a_terminal_resolving_outside_the_prefix_is_refused(
        self, tmp_path: Path
    ) -> None:
        research_root = tmp_path / "research"
        research_root.mkdir()
        # The tree the junction really points at -- stands in for a demo
        # or live terminal install.
        elsewhere = tmp_path / "Darwinex-Demo"
        (elsewhere / "MQL5" / "Experts").mkdir(parents=True)

        link = research_root / "Research-01"
        if not self._junction(link, elsewhere):
            pytest.skip("directory junctions unavailable on this platform/user")

        exe_path = link / "terminal64.exe"
        terminal = TerminalConfig(
            id="research_01", path=str(exe_path), mode=Mode.RESEARCH, installed=True
        )
        # Passes `approve()`'s LEXICAL check: the path string really is
        # under the research prefix.
        approved = ApprovedTarget(terminal, research_prefix=str(research_root))

        ex5_path = link / "MQL5" / "Experts" / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        fake_runner = FakeBacktestRunner(write_report=True, exit_code=0)

        with pytest.raises(GuardRefusal, match="NOT under the research prefix"):
            tester_backtest.run_backtest(
                approved,
                ex5_path,
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                inputs={"StopLossPips": 50},
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(research_root),
                timeout=30,
            )

        # The point of the change: refused BEFORE any write reached the
        # tree the junction actually points at, not merely before the
        # spawn.
        assert fake_runner.calls == []
        assert not (elsewhere / "MQL5" / "Profiles").exists(), (
            "run_backtest created files inside the tree the junction resolves to -- "
            "the refusal must precede the first write, or a rejected target still "
            "leaves artefacts in a demo or live terminal's directory"
        )

    def test_a_junction_ONE_LEVEL_DOWN_is_also_refused(self, tmp_path: Path) -> None:
        """The case the FIRST version of this guard missed, and the
        reason it now resolves the DESTINATION rather than the terminal
        root.

        Here the terminal executable is genuinely inside the research
        prefix -- its own realpath never leaves. Only `MQL5/` is a
        junction into a demo tree. A root-based check passes, and so does
        `process.launch()`'s spawn-time check, for exactly the same
        reason: neither of them ever looks at where the write is
        actually going. Both blind judges caught this; it is the whole
        point of the rework.
        """
        research_root = tmp_path / "research"
        terminal_root = research_root / "Research-01"
        terminal_root.mkdir(parents=True)

        elsewhere = tmp_path / "Darwinex-Demo"
        (elsewhere / "Experts").mkdir(parents=True)
        (elsewhere / "Profiles" / "Tester").mkdir(parents=True)

        # ONLY `MQL5` is redirected. `terminal64.exe` itself stays put.
        if not self._junction(terminal_root / "MQL5", elsewhere):
            pytest.skip("directory junctions unavailable on this platform/user")

        exe_path = terminal_root / "terminal64.exe"
        terminal = TerminalConfig(
            id="research_01", path=str(exe_path), mode=Mode.RESEARCH, installed=True
        )
        approved = ApprovedTarget(terminal, research_prefix=str(research_root))
        # The executable really does resolve inside the prefix -- this is
        # what made the root-based check useless here.
        assert os.path.realpath(str(exe_path)).lower().startswith(
            str(research_root).lower()
        )

        ex5_path = terminal_root / "MQL5" / "Experts" / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        fake_runner = FakeBacktestRunner(write_report=True, exit_code=0)

        with pytest.raises(GuardRefusal, match="refusing to write at"):
            tester_backtest.run_backtest(
                approved,
                ex5_path,
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                inputs={"StopLossPips": 50},
                runner=fake_runner,
                cwd=tmp_path / "job",
                research_prefix=str(research_root),
                timeout=30,
            )

        assert fake_runner.calls == []
        set_files = list((elsewhere / "Profiles" / "Tester").glob("*.set"))
        assert set_files == [], (
            f"a .set file reached the demo tree through a junction at MQL5/: {set_files}"
        )

    def test_a_terminal_inside_the_prefix_still_writes_and_runs(
        self, tmp_path: Path
    ) -> None:
        """The discrimination half. A guard that refused every target
        would pass the test above while being a total outage."""
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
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
            cwd=tmp_path / "job",
            research_prefix=str(tmp_path),
            timeout=30,
        )

        assert len(fake_runner.calls) == 1


class TestOneResearchBoundaryPerToken:
    """Change `tester-single-research-boundary`.

    `run_backtest()` validated the `.set` destination against
    `approved.research_prefix` (the TOKEN's boundary) and then handed
    `process.launch()` the `research_prefix` PARAMETER, which is what the
    spawned executable's realpath was re-checked against. A caller
    passing a different value for the parameter than the one its token
    was approved with therefore ran the two halves of the same
    confinement against two different trees.

    Nothing in this codebase ever did that -- which is exactly why these
    tests exist: an invariant that holds only because every caller
    behaves is not an invariant. The refusal now lands BEFORE the `.set`
    write, on the same fail-closed-before-mutation discipline as the
    junction tests above.
    """

    def test_a_mismatched_prefix_is_refused_before_any_write_or_spawn(
        self, tmp_path: Path
    ) -> None:
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        fake_runner = FakeBacktestRunner(write_report=True, exit_code=0)

        with pytest.raises(GuardRefusal, match="two disagreeing research boundaries"):
            tester_backtest.run_backtest(
                approved,
                ex5_path,
                symbol="EURUSD",
                period="M15",
                from_date=date(2024, 1, 1),
                to_date=date(2024, 6, 1),
                inputs={"StopLossPips": 50},
                runner=fake_runner,
                cwd=tmp_path / "job",
                # Wider than the boundary `approved` was minted against
                # (`tmp_path`): the spawn-time re-check would have been
                # told this, while the `.set` containment check kept
                # reading the token's own.
                research_prefix=str(tmp_path.parent),
                timeout=30,
            )

        assert fake_runner.calls == []
        profiles_dir = Path(approved.path).parent / "MQL5" / "Profiles"
        assert not profiles_dir.exists(), (
            "run_backtest wrote the per-run .set file before refusing the mismatched "
            "research_prefix -- the refusal must precede the first write"
        )

    def test_a_separator_variant_of_the_same_boundary_still_runs(
        self, tmp_path: Path
    ) -> None:
        """The discrimination half. The check is semantic, so the SAME
        boundary spelled differently is not refused -- a guard that fired
        here would be an outage, not caution.

        The variant is a TRAILING SEPARATOR (plus the other separator
        flavour), because `os.path.normpath` strips it on every platform.
        A backslash-to-slash swap alone would be a no-op on POSIX, where
        `str(tmp_path)` carries no backslash to swap."""
        approved, experts_dir = _research_terminal_under(tmp_path)
        ex5_path = experts_dir / "MyEA.ex5"
        ex5_path.write_bytes(b"\x00")
        fake_runner = FakeBacktestRunner(write_report=True, exit_code=0)

        report = tester_backtest.run_backtest(
            approved,
            ex5_path,
            symbol="EURUSD",
            period="M15",
            from_date=date(2024, 1, 1),
            to_date=date(2024, 6, 1),
            inputs={"StopLossPips": 50},
            runner=fake_runner,
            cwd=tmp_path / "job",
            research_prefix=str(tmp_path).replace("\\", "/") + "/",
            timeout=30,
        )

        assert report.exists()
        assert len(fake_runner.calls) == 1
