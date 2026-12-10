import hashlib
from contextlib import contextmanager
from datetime import date

import pytest

from rtb.owned_process import (
    PostRunArtifactEvidence,
    SpawnOriginIdentity,
    owned_artifact_composite_sha256,
)
from rtb.tester.config_gen import BacktestConfig, write_tester_ini
from rtb.tester.diagnostic_runner import DiagnosticOwnedProcessRunner
from rtb.tester.process import OwnedProcessRunner, ProcessResult


def test_owned_launch_binds_config_to_origin(tmp_path, monkeypatch):
    ini = tmp_path / "tester.ini"
    write_tester_ini(BacktestConfig(expert="diag.ex5", symbol="EURUSD", period="H1",
                     from_date=date(2024, 1, 1), to_date=date(2024, 1, 3),
                     report="report", model=4), ini)
    locks = []

    @contextmanager
    def lock(path):
        locks.append(path)
        yield hashlib.sha256(path.read_bytes()).hexdigest()

    def run(runner, command, *, cwd, timeout):
        assert locks == [ini]
        runner.origin = SpawnOriginIdentity("owner", 1, "2024-01-01T00:00:00Z", "terminal",
            str(tmp_path), "a" * 64, str(tmp_path / "log"), "b" * 64, 0, str(tmp_path / "r"))
        runner.artifact_evidence = PostRunArtifactEvidence(
            runner.origin.canonical_sha256(), "c" * 64, "d" * 64, 0, "e" * 64)
        runner.owned_composite_sha256 = owned_artifact_composite_sha256(
            runner.origin, runner.artifact_evidence)
        return ProcessResult(0, "", "", False)

    monkeypatch.setattr("rtb.tester.backtest._locked_ex5", lock)
    monkeypatch.setattr(OwnedProcessRunner, "run", run)
    runner = DiagnosticOwnedProcessRunner(owner_name="owner", terminal_data_dir=tmp_path,
        lease_sha256="a" * 64, journal_path=tmp_path / "log",
        diagnostic_scope=dict(symbol="EURUSD", timeframe="H1", start=date(2024, 1, 1),
                              end=date(2024, 1, 3)))
    runner.run(("terminal", f"/config:{ini}"), cwd=tmp_path, timeout=1)
    assert runner.diagnostic_config_evidence["origin_sha256"] == runner.origin.canonical_sha256()
    assert runner.diagnostic_config_evidence["config_sha256"] == hashlib.sha256(
        ini.read_bytes()).hexdigest()
    assert (runner.diagnostic_config_evidence["owned_composite_sha256"]
            == runner.owned_composite_sha256)
    with pytest.raises(ValueError):
        runner.run(("terminal", f"/config:{ini}", f"/config:{ini}"), cwd=tmp_path, timeout=1)
    assert runner.diagnostic_config_evidence is None


def test_owned_launch_refuses_wrong_model_before_spawn(tmp_path, monkeypatch):
    ini = tmp_path / "tester.ini"
    write_tester_ini(BacktestConfig(expert="diag.ex5", symbol="EURUSD", period="H1",
                     from_date=date(2024, 1, 1), to_date=date(2024, 1, 3),
                     report="report", model=1), ini)

    @contextmanager
    def lock(path):
        yield hashlib.sha256(path.read_bytes()).hexdigest()

    def forbidden(*args, **kwargs):
        pytest.fail("invalid config reached process launch")

    monkeypatch.setattr("rtb.tester.backtest._locked_ex5", lock)
    monkeypatch.setattr(OwnedProcessRunner, "run", forbidden)
    runner = DiagnosticOwnedProcessRunner(owner_name="owner", terminal_data_dir=tmp_path,
        lease_sha256="a" * 64, journal_path=tmp_path / "log",
        diagnostic_scope=dict(symbol="EURUSD", timeframe="H1", start=date(2024, 1, 1),
                              end=date(2024, 1, 3)))
    with pytest.raises(ValueError, match="scope"):
        runner.run(("terminal", f"/config:{ini}"), cwd=tmp_path, timeout=1)
    assert runner.diagnostic_config_evidence is None
