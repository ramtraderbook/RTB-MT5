"""Demonstration driver for `rtb.tracking` (Phase 8c, change
`phase-8c-mlflow-tracking`), spec `experiment-tracking` requirement
"Demonstration Driver Proves End-to-End Logging".

`drive_candidate_to_approved()` chains the REAL gates (`rtb.campaign`,
`rtb.robustness`, `rtb.walkforward`, `rtb.sensitivity`) from a fresh
candidate all the way to `APPROVED_FOR_DEMO`, then logs the resulting
evidence chain via `rtb.tracking.logger.log_candidate_run()`. It is NOT
live-pipeline auto-instrumentation -- no orchestrator calls this
automatically; it exists to prove the logging library actually works
against genuine gate output, and to give a human a `mlflow ui`-inspectable
demo store.

The fake-runner/gate-fixture helpers below are duplicated from
`test_campaign_integration.py`'s own happy-path scenario, per that
file's stated convention of not importing test-only helpers across test
files -- no cross-import, deliberately."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pytest
from mlflow.tracking import MlflowClient

from rtb.campaign import machine
from rtb.campaign.approval_gate import freeze_approved_package
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.montecarlo_gate import evaluate_monte_carlo_gate
from rtb.campaign.optimization_gate import evaluate_optimization_gate
from rtb.campaign.pipeline import generate_candidate, record_backtest_result
from rtb.campaign.sensitivity_gate import evaluate_sensitivity_gate
from rtb.campaign.service import record_oos_result
from rtb.campaign.states import CandidateState
from rtb.campaign.walk_forward_gate import evaluate_walk_forward_gate
from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.optimization.grid import generate_optimization_grid
from rtb.optimization.models import OptimizationPointResult, build_optimization_result
from rtb.optimization.objective import objective_from_config
from rtb.registry.loader import TerminalRegistry
from rtb.registry.models import Mode, TerminalConfig
from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.engine import run_monte_carlo
from rtb.robustness.input import PnLSeries
from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
from rtb.sensitivity.grid import generate_perturbation_grid
from rtb.sensitivity.models import GridPointResult, build_sensitivity_result
from rtb.storage import db
from rtb.storage.campaigns import (
    Campaign,
    CampaignRepository,
    Candidate,
    MonteCarloResultRepository,
    SensitivityResultRepository,
    WalkForwardResultRepository,
)
from rtb.storage.ingest import StrategyBinding, run_hash
from rtb.storage.repositories import StrategyRepository
from rtb.tester import compile as tester_compile
from rtb.tester import pipeline as tester_pipeline
from rtb.tester import process
from rtb.tester.report import BacktestReport
from rtb.tracking import logger
from rtb.tracking.store import tracking_uri
from rtb.walkforward.config import WalkForwardConfig
from rtb.walkforward.folds import generate_fold_windows
from rtb.walkforward.models import FoldResult, WalkForwardResult, build_walk_forward_result

_FIXTURE_REPORT = (
    Path(__file__).parent / "fixtures" / "tester_reports" / "real_backtest_report.htm"
)

_GENEROUS_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}

_SAFE_USAGE = CampaignUsage(
    candidate_count=1,
    generation=1,
    optimization_passes=1,
    elapsed_runtime_seconds=1.0,
    parameter_count=1,
    complexity_score=1.0,
)


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str) -> Campaign:
    return CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json="{}",
        limits=_GENEROUS_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )


def _walk_forward_result(campaign: Campaign) -> WalkForwardResult:
    config = WalkForwardConfig(n_folds=5, min_fold_days=1)
    windows = generate_fold_windows(campaign.train_start_utc, campaign.oos_start_utc, config)
    fold_results = tuple(
        FoldResult(
            index=window.index,
            from_date=window.from_date,
            to_date=window.to_date,
            net_profit=100.0,
            profit_factor=1.5,
            expected_payoff=10.0,
            total_trades=15,
            max_drawdown=50.0,
            max_drawdown_percent=5.0,
        )
        for window in windows
    )
    return build_walk_forward_result(windows, fold_results)


def _sensitivity_result(candidate_params: dict[str, object]) -> tuple:
    config = SensitivityConfig(
        perturbations=(ParameterPerturbation(name="period", step=1, n_steps=2),)
    )
    grid = generate_perturbation_grid(candidate_params, config)
    profits = [100.0, 90.0, 95.0, 110.0, 120.0]
    point_results = tuple(
        GridPointResult(
            index=point.index,
            param_name=point.param_name,
            offset=point.offset,
            net_profit=profit,
            profit_factor=1.5,
            expected_payoff=10.0,
            total_trades=15,
            max_drawdown=100.0,
            max_drawdown_percent=5.0,
        )
        for point, profit in zip(grid, profits, strict=True)
    )
    return build_sensitivity_result(
        candidate_params, grid, point_results, max_neighbor_profit_degradation=0.5
    ), 0.5


def _monte_carlo_series_and_config() -> tuple[PnLSeries, MonteCarloConfig]:
    series = PnLSeries(net_pnl=tuple([-100.0] * 15 + [90.0] * 15), starting_balance=10000.0)
    config = MonteCarloConfig(n_simulations=500, seed=20260720, ruin_threshold_pct=90.0)
    return series, config


@dataclass
class RecordedCall:
    command: list[str]
    cwd: Path
    timeout: float


class FakeCompileRunner:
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


def _identity_realpath(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(process.os.path, "realpath", lambda path, **_kwargs: path)
    monkeypatch.setattr(tester_compile.os.path, "realpath", lambda path, **_kwargs: path)


def _run_fake_backtest(root: Path, monkeypatch: pytest.MonkeyPatch):
    _identity_realpath(monkeypatch)
    terminal_root = root / "Research-01"
    experts_dir = terminal_root / "MQL5" / "Experts"
    experts_dir.mkdir(parents=True, exist_ok=True)
    terminal = TerminalConfig(
        id="research_01",
        path=str(terminal_root / "terminal64.exe"),
        mode=Mode.RESEARCH,
        installed=True,
    )
    registry = TerminalRegistry([terminal])
    compile_runner = FakeCompileRunner(
        log_content="Result: 0 errors, 0 warnings, 268 ms elapsed, cpu='X64 Regular'\n",
        write_ex5=True,
    )
    backtest_runner = FakeBacktestRunner(write_report=True)

    return tester_pipeline.run_research_pipeline(
        registry,
        "research_01",
        experts_dir / "MyEA.mq5",
        symbol="EURUSD",
        period="M15",
        from_date=date(2024, 1, 1),
        to_date=date(2024, 6, 1),
        compile_runner=compile_runner,
        backtest_runner=backtest_runner,
        research_prefix=str(root),
        jobs_root=root / "jobs",
    )


def _advance_to_optimized(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Candidate, BacktestReport]:
    for target in (
        CandidateState.GENERATED,
        CandidateState.COMPILED,
        CandidateState.SMOKE_TEST_PASSED,
    ):
        candidate = machine.transition(
            conn,
            campaign=campaign,
            candidate=candidate,
            target_state=target,
            now_utc="2020-02-01T00:00:00Z",
            usage=_SAFE_USAGE,
            reason=f"advanced to {target.value}",
        )

    report = _run_fake_backtest(root, monkeypatch)
    candidate = record_backtest_result(
        conn,
        campaign=campaign,
        candidate=candidate,
        usage=_SAFE_USAGE,
        report=report,
        now_utc="2020-02-04T00:00:00Z",
    )
    # Change `phase-9b-candidate-optimization`: `OPTIMIZED` is reachable
    # ONLY via `evaluate_optimization_gate()` -- `machine.transition()`
    # refuses it unconditionally (guard 2.9).
    opt_config = OptimizationConfig(axes=(OptimizationAxis(name="period", step=1, n_steps=1),))
    base_params = json.loads(candidate.params_json)
    opt_grid = generate_optimization_grid(base_params, opt_config)
    opt_point_results = tuple(
        OptimizationPointResult(
            index=p.index, offsets=p.offsets, net_profit=1000.0, max_drawdown=10.0,
            total_trades=40,
        )
        for p in opt_grid
    )
    opt_result = build_optimization_result(
        base_params, opt_grid, opt_point_results, objective=objective_from_config(opt_config),
        objective_name="net_profit_over_max_drawdown",
    )
    candidate = evaluate_optimization_gate(
        conn,
        campaign=campaign,
        candidate=candidate,
        result=opt_result,
        config=opt_config,
        evaluation_from_utc=campaign.train_start_utc[:10],
        evaluation_to_utc=campaign.train_end_utc[:10],
        usage=_SAFE_USAGE,
        now_utc="2020-02-05T00:00:00Z",
        reason="optimization pass 1",
    )
    return candidate, report


def drive_candidate_to_approved(root: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[str, str]:
    """Chains the real gates from a fresh candidate to
    `APPROVED_FOR_DEMO`, then logs the full evidence chain and returns
    the resulting MLflow `(run_id, backtest_run_hash)`. `root` doubles
    as both the fake terminal/jobs filesystem root AND the MLflow
    `tracking_root` -- one self-contained directory for the whole demo
    run.

    `backtest_run_hash` is a REAL `rtb.storage.ingest.run_hash()`
    computed from the actual `BacktestReport` the fake backtest runner
    produced (paired with a `StrategyBinding` built from the registered
    `strategy`) -- so the run-identity (`rtb.run_hash`) path gets
    genuine-data coverage here, complementing the fabricated `'b' * 64`
    used by the plain unit test in `test_tracking.py`."""
    conn = db.connect(":memory:")
    campaign = _make_campaign(conn, campaign_id="camp_tracking_demo")
    strategy = StrategyRepository(conn).register(
        strategy_id="strat_tracking_demo",
        version=1,
        magic_number=920001,
        symbol="EURUSD",
        timeframe="M15",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    candidate = generate_candidate(
        conn,
        campaign=campaign,
        usage=_SAFE_USAGE,
        candidate_id="cand_tracking_demo",
        params_json='{"period": 14}',
        generation=1,
        parameter_count=5,
        complexity_score=1.0,
        created_at_utc="2020-01-02T00:00:00Z",
        lineage_strategy_id=strategy.strategy_id,
    )
    candidate, backtest_report = _advance_to_optimized(
        conn, campaign=campaign, candidate=candidate, root=root, monkeypatch=monkeypatch
    )
    backtest_run_hash = run_hash(
        backtest_report,
        StrategyBinding(
            strategy_id=strategy.strategy_id,
            version=strategy.version,
            magic_number=strategy.magic_number,
            symbol=strategy.symbol,
            timeframe=strategy.timeframe,
        ),
    )

    candidate, oos_result = record_oos_result(
        conn,
        campaign=campaign,
        candidate=candidate,
        usage=_SAFE_USAGE,
        passed=True,
        backtest_id=None,
        metrics_json="{}",
        now_utc="2020-02-06T00:00:00Z",
    )
    candidate = evaluate_walk_forward_gate(
        conn,
        campaign=campaign,
        candidate=candidate,
        result=_walk_forward_result(campaign),
        usage=_SAFE_USAGE,
        now_utc="2020-02-07T00:00:01Z",
    )
    # Change `phase-9b-candidate-optimization`: bind to the candidate's
    # CURRENT params_json -- `evaluate_optimization_gate()` updates it to
    # the selected best point.
    sensitivity_result, max_degradation = _sensitivity_result(json.loads(candidate.params_json))
    candidate = evaluate_sensitivity_gate(
        conn,
        campaign=campaign,
        candidate=candidate,
        result=sensitivity_result,
        evaluation_from_utc="2020-01-01",
        evaluation_to_utc="2020-05-31",
        max_neighbor_profit_degradation=max_degradation,
        usage=_SAFE_USAGE,
        now_utc="2020-02-07T00:00:02Z",
    )
    series, mc_config = _monte_carlo_series_and_config()
    mc_result = run_monte_carlo(series, mc_config)
    candidate = evaluate_monte_carlo_gate(
        conn,
        campaign=campaign,
        candidate=candidate,
        result=mc_result,
        real_max_drawdown=mc_result.dd_p90 - 1.0,
        series=series,
        config=mc_config,
        usage=_SAFE_USAGE,
        now_utc="2020-02-07T00:00:03Z",
    )
    candidate, package = freeze_approved_package(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        code_sha256="d" * 64,
        usage=_SAFE_USAGE,
        now_utc="2020-02-07T00:00:04Z",
        reason=f"advanced to {CandidateState.APPROVED_FOR_DEMO.value}",
    )
    assert candidate.state == CandidateState.APPROVED_FOR_DEMO.value

    walk_forward = WalkForwardResultRepository(conn).get(candidate.id)
    sensitivity = SensitivityResultRepository(conn).get(candidate.id)
    monte_carlo = MonteCarloResultRepository(conn).get(candidate.id)

    run_id = logger.log_candidate_run(
        strategy=strategy,
        campaign=campaign,
        candidate=candidate,
        oos=oos_result,
        walk_forward=walk_forward,
        sensitivity=sensitivity,
        monte_carlo=monte_carlo,
        code_sha256=package.code_sha256,
        backtest_run_hash=backtest_run_hash,
        tracking_root=root,
    )
    return run_id, backtest_run_hash


def test_demo_driver_logs_full_chain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run_id, backtest_run_hash = drive_candidate_to_approved(tmp_path, monkeypatch)

    client = MlflowClient(tracking_uri=tracking_uri(tmp_path))
    experiment = client.get_experiment_by_name("camp_tracking_demo")
    assert experiment is not None

    run = client.get_run(run_id)
    assert run.info.run_name == "cand_tracking_demo"
    assert run.data.tags["rtb.strategy_id"] == "strat_tracking_demo"
    assert run.data.tags["rtb.code_sha256"] == "d" * 64
    assert run.data.tags["rtb.run_hash"] == backtest_run_hash
    assert run.data.params["candidate_id"] == "cand_tracking_demo"
    for key in ("oos.passed", "wf.passed", "sens.passed", "mc.passed"):
        assert run.data.metrics[key] == 1.0

    artifacts = {artifact.path for artifact in client.list_artifacts(run_id)}
    assert "manifest.json" in artifacts
    assert "evidence" in artifacts


if __name__ == "__main__":
    # Manual demo entry -- never collected/executed by pytest's default
    # discovery (guarded by `__name__ == "__main__"`). Run directly:
    #   ./.venv/Scripts/python.exe backend/tests/test_tracking_demo.py
    # then inspect with:
    #   mlflow ui --backend-store-uri file:backend/var/mlruns
    _mp = pytest.MonkeyPatch()
    try:
        _run_id, _run_hash = drive_candidate_to_approved(Path("backend/var/mlruns"), _mp)
    finally:
        _mp.undo()
    print(f"Logged demo candidate run: {_run_id} (rtb.run_hash={_run_hash})")
    print("Inspect via: mlflow ui --backend-store-uri file:backend/var/mlruns")
