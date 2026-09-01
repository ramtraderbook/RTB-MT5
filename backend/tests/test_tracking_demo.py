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

import dataclasses
import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from mlflow.tracking import MlflowClient

from rtb.campaign import machine
from rtb.campaign.approval_gate import freeze_approved_package
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.montecarlo_gate import evaluate_monte_carlo_gate
from rtb.campaign.optimization_gate import evaluate_optimization_gate
from rtb.campaign.pipeline import generate_candidate, record_backtest_result
from rtb.campaign.robustness_config_store import canonical_config_json, canonical_monte_carlo_json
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
from rtb.robustness.input import PnLSeries, extract_pnl_series
from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
from rtb.sensitivity.grid import generate_perturbation_grid
from rtb.sensitivity.models import GridPointResult, build_sensitivity_result, sensitivity_stage
from rtb.storage import db
from rtb.storage.campaigns import (
    Campaign,
    CampaignRepository,
    CampaignRobustnessConfigRepository,
    Candidate,
    CandidateBacktestRepository,
    MonteCarloResultRepository,
    SensitivityResultRepository,
    WalkForwardResultRepository,
)
from rtb.storage.ingest import CandidateStageBinding, StrategyBinding, ingest_report, run_hash
from rtb.storage.repositories import BacktestRepository, DealRepository, StrategyRepository
from rtb.tester import compile as tester_compile
from rtb.tester import pipeline as tester_pipeline
from rtb.tester import process
from rtb.tester.report import BacktestMetrics, BacktestReport
from rtb.tester.report import TesterDeal as _TesterDeal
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

_WALK_FORWARD_PROVENANCE_JSON = '{"test":"walk-forward"}'
_WALK_FORWARD_PROVENANCE_SHA256 = "a1d9bcf08edf4a76518f228b987fe8ad0893a064e70ae372acecb8d053779575"

_SAFE_USAGE = CampaignUsage(
    candidate_count=1,
    generation=1,
    optimization_passes=1,
    elapsed_runtime_seconds=1.0,
    parameter_count=1,
    complexity_score=1.0,
)


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str) -> Campaign:
    campaign = CampaignRepository(conn).create(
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
    _seed_robustness_config(conn, campaign)
    return campaign


def _seed_robustness_config(conn: sqlite3.Connection, campaign: Campaign) -> None:
    """Seeds `campaign`'s canonical robustness config row (Judgment Day
    round-1 "Residual A" closure) -- see `test_campaign_integration.py`'s
    helper of the same name for the full rationale (duplicated here per
    this file's own stated convention of not importing test-only helpers
    across test files)."""
    wf_config = WalkForwardConfig(n_folds=5, min_fold_days=1)
    sens_config = SensitivityConfig(
        perturbations=(ParameterPerturbation(name="period", step=1, n_steps=2),)
    )
    _, mc_config = _monte_carlo_series_and_config()
    opt_config = OptimizationConfig(axes=(OptimizationAxis(name="period", step=1, n_steps=1),))
    CampaignRobustnessConfigRepository(conn).put_once(
        campaign.id,
        walk_forward_json=canonical_config_json(wf_config),
        sensitivity_json=canonical_config_json(sens_config),
        monte_carlo_json=canonical_monte_carlo_json(mc_config),
        optimization_json=canonical_config_json(opt_config),
        recorded_at_utc="2020-01-01T00:00:00Z",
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
            max_drawdown=0.0,
            max_drawdown_percent=0.0,
        )
        for point, profit in zip(grid, profits, strict=True)
    )
    return build_sensitivity_result(
        candidate_params, grid, point_results, max_neighbor_profit_degradation=0.5
    ), 0.5, config


def _persist_sensitivity_evidence(
    conn: sqlite3.Connection,
    campaign: Campaign,
    candidate: Candidate,
    binding: StrategyBinding,
    result,
    baseline_deals: tuple[_TesterDeal, ...],
):
    point_results = []
    for point, point_result in zip(result.grid_points, result.point_results, strict=True):
        report = BacktestReport(
            metrics=BacktestMetrics(
                total_net_profit=point_result.net_profit,
                gross_profit=max(point_result.net_profit, 0.0),
                gross_loss=min(point_result.net_profit, 0.0),
                profit_factor=point_result.profit_factor,
                expected_payoff=point_result.expected_payoff,
                total_trades=point_result.total_trades,
                max_drawdown=point_result.max_drawdown,
                max_drawdown_percent=point_result.max_drawdown_percent,
            ),
            deals=baseline_deals if point.index == 0 else (),
        )
        ingest = ingest_report(
            conn,
            report,
            binding,
            ingested_at_utc="2020-02-07T00:00:01Z",
            candidate_stage=CandidateStageBinding(
                candidate_id=candidate.id,
                stage=sensitivity_stage(point.index),
                recorded_at_utc="2020-02-07T00:00:01Z",
                inputs_json=json.dumps(dict(point.params), sort_keys=True, separators=(",", ":")),
                evaluation_from_utc=campaign.train_start_utc[:10],
                evaluation_to_utc=campaign.train_end_utc[:10],
            ),
        )
        point_results.append(dataclasses.replace(point_result, backtest_id=ingest.backtest_id))
    return dataclasses.replace(result, point_results=tuple(point_results))


def _monte_carlo_series_and_config() -> tuple[PnLSeries, MonteCarloConfig]:
    series = PnLSeries(net_pnl=tuple([-100.0] * 15 + [90.0] * 15), starting_balance=10000.0)
    config = MonteCarloConfig(n_simulations=500, seed=20260720, ruin_threshold_pct=90.0)
    return series, config


def _oos_report_for_mc_series() -> BacktestReport:
    """A real `BacktestReport` whose 30 round-trip deals pair into
    EXACTLY `_monte_carlo_series_and_config()`'s own `net_pnl` sequence
    (FIX 1, Judgment Day round-1: `evaluate_monte_carlo_gate()`'s
    evidence-binding guard requires `series` to be re-derivable from the
    candidate's own persisted OOS backtest deals). `max_drawdown=0.0`
    -- always `<=` any non-negative `dd_p90`."""
    deals: list[_TesterDeal] = []
    ticket = 1
    base_time = datetime(2021, 6, 1)
    for i, profit in enumerate([-100.0] * 15 + [90.0] * 15):
        deals.append(
            _TesterDeal(
                time=base_time + timedelta(hours=2 * i), deal=ticket, symbol="EURUSD",
                type="buy", direction="in", volume=1.0, price=1.1000, order=ticket,
                commission=0.0, swap=0.0, profit=0.0, balance=None, comment="",  # type: ignore[arg-type]
            )
        )
        ticket += 1
        deals.append(
            _TesterDeal(
                time=base_time + timedelta(hours=2 * i + 1), deal=ticket, symbol="EURUSD",
                type="sell", direction="out", volume=1.0, price=1.1000, order=ticket,
                commission=0.0, swap=0.0, profit=profit, balance=None, comment="",  # type: ignore[arg-type]
            )
        )
        ticket += 1
    metrics = BacktestMetrics(
        total_net_profit=-100.0 * 15 + 90.0 * 15,
        gross_profit=90.0 * 15,
        gross_loss=-100.0 * 15,
        profit_factor=1.0,
        expected_payoff=(-100.0 * 15 + 90.0 * 15) / 30,
        total_trades=30,
        max_drawdown=0.0,
        max_drawdown_percent=0.0,
    )
    return BacktestReport(metrics=metrics, deals=tuple(deals))


@dataclass
class RecordedCall:
    command: list[str]
    cwd: Path
    timeout: float


@dataclass(frozen=True)
class DemoRun:
    """Everything the demo's assertions need about the run
    `drive_candidate_to_approved()` just logged, WITHOUT re-deriving any
    of it independently.

    `phase-8-round2` (R2-A3): the driver used to return a bare
    `(run_id, backtest_run_hash)` tuple whose hash it had computed
    itself, from the IN-SAMPLE report -- a report that is never ingested.
    The test then asserted the MLflow tag against that same wrong source
    and stayed green while `rtb.run_hash` pointed at no `backtests` row
    at all. Carrying the live `conn` (plus the in-sample hash, as the
    negative control) lets the test assert what actually matters: the
    tagged identity RESOLVES to a real persisted row.

    `log_kwargs` is the exact keyword payload handed to
    `logger.log_candidate_run()` (minus `tracking_root`), so a test can
    replay the same real records with one field perturbed -- see the
    rejected-call test for `phase-8-round2` R2-E4.
    """

    run_id: str
    backtest_run_hash: str
    in_sample_run_hash: str
    oos_backtest_id: int
    conn: sqlite3.Connection
    log_kwargs: dict[str, object]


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


def drive_candidate_to_approved(root: Path, monkeypatch: pytest.MonkeyPatch) -> DemoRun:
    """Chains the real gates from a fresh candidate to
    `APPROVED_FOR_DEMO`, then logs the full evidence chain and returns
    the resulting `DemoRun`. `root` doubles as both the fake terminal/
    jobs filesystem root AND the MLflow `tracking_root` -- one
    self-contained directory for the whole demo run.

    `phase-8-round2` (R2-A3): `backtest_run_hash` is now READ from the
    candidate's own persisted `oos_results.backtest_id ->
    backtests.run_hash`, which is verbatim the recipe
    `translate.run_tags()`'s own rejection message hands to callers. It
    used to be re-hashed here, by this driver, from the IN-SAMPLE
    `BacktestReport` returned by `_advance_to_optimized()` -- a report
    that is never ingested, while the report actually ingested for this
    candidate is `_oos_report_for_mc_series()`. So the only end-to-end
    caller of `log_candidate_run()` violated the very recipe the FIX-E1
    guard documents, and tagged `rtb.run_hash` with an identity that
    resolved to no `backtests` row. `in_sample_run_hash` is kept purely
    as the negative control for that regression (see
    `test_demo_driver_tags_a_resolvable_run_identity`)."""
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
    # `phase-8-round2` (R2-A3): the NEGATIVE control only -- the identity
    # this driver would get by hashing the in-sample report it holds but
    # never ingests. It is deliberately NOT what gets tagged.
    in_sample_run_hash = run_hash(
        backtest_report,
        StrategyBinding(
            strategy_id=strategy.strategy_id,
            version=strategy.version,
            magic_number=strategy.magic_number,
            symbol=strategy.symbol,
            timeframe=strategy.timeframe,
        ),
    )

    # FIX 1 (Judgment Day round-1): the OOS look is now bound to a REAL
    # ingested backtest -- `evaluate_monte_carlo_gate()`'s evidence-
    # binding guard requires a same-candidate `oos_results` row with a
    # non-null `backtest_id`, and the Monte-Carlo `series` to be
    # re-derivable from that backtest's own persisted deals.
    binding = StrategyBinding(
        strategy_id=strategy.strategy_id,
        version=strategy.version,
        magic_number=strategy.magic_number,
        symbol=strategy.symbol,
        timeframe=strategy.timeframe,
    )
    oos_report = _oos_report_for_mc_series()
    oos_ingest = ingest_report(
        conn, oos_report, binding, ingested_at_utc="2020-02-05T12:00:00Z"
    )
    candidate, oos_result = record_oos_result(
        conn,
        campaign=campaign,
        candidate=candidate,
        usage=_SAFE_USAGE,
        passed=True,
        backtest_id=oos_ingest.backtest_id,
        metrics_json="{}",
        now_utc="2020-02-06T00:00:00Z",
    )
    # `phase-8-round2` (R2-A3): the ONE repository read `translate.
    # run_tags()` tells every caller to make -- the candidate's own
    # `oos_results.backtest_id` resolved to its `backtests` row, whose
    # `run_hash` column is `NOT NULL UNIQUE`. `rtb.tracking` never
    # computes a run identity; neither does this driver any more.
    oos_backtest = BacktestRepository(conn).get(oos_result.backtest_id)
    backtest_run_hash = oos_backtest.run_hash

    candidate = evaluate_walk_forward_gate(
        conn,
        campaign=campaign,
        candidate=candidate,
        result=_walk_forward_result(campaign),
        config=WalkForwardConfig(n_folds=5, min_fold_days=1),
        usage=_SAFE_USAGE,
        now_utc="2020-02-07T00:00:01Z",
        provenance_json=_WALK_FORWARD_PROVENANCE_JSON,
        provenance_sha256=_WALK_FORWARD_PROVENANCE_SHA256,
    )
    # Change `phase-9b-candidate-optimization`: bind to the candidate's
    # CURRENT params_json -- `evaluate_optimization_gate()` updates it to
    # the selected best point.
    sensitivity_result, max_degradation, sensitivity_config = _sensitivity_result(
        json.loads(candidate.params_json)
    )
    sensitivity_result = _persist_sensitivity_evidence(
        conn, campaign, candidate, binding, sensitivity_result, oos_report.deals
    )
    candidate = evaluate_sensitivity_gate(
        conn,
        campaign=campaign,
        candidate=candidate,
        result=sensitivity_result,
        config=sensitivity_config,
        evaluation_from_utc=campaign.train_start_utc[:10],
        evaluation_to_utc=campaign.train_end_utc[:10],
        max_neighbor_profit_degradation=max_degradation,
        usage=_SAFE_USAGE,
        now_utc="2020-02-07T00:00:02Z",
    )
    # FIX 1: `series`/`real_max_drawdown` are re-derived from the
    # candidate's canonical sensitivity baseline.
    _fixture_series, mc_config = _monte_carlo_series_and_config()
    baseline_backtest_id = CandidateBacktestRepository(conn).get(
        candidate.id, sensitivity_stage(0)
    )
    assert baseline_backtest_id is not None
    baseline_deals = DealRepository(conn).list_for_backtest(baseline_backtest_id)
    series = extract_pnl_series(baseline_deals, mc_config)
    assert series == _fixture_series
    real_backtest = BacktestRepository(conn).get(baseline_backtest_id)
    mc_result = run_monte_carlo(series, mc_config)
    candidate = evaluate_monte_carlo_gate(
        conn,
        campaign=campaign,
        candidate=candidate,
        result=mc_result,
        real_max_drawdown=real_backtest.max_drawdown,
        series=series,
        config=mc_config,
        usage=_SAFE_USAGE,
        now_utc="2020-02-07T00:00:03Z",
        backtest_id=baseline_backtest_id,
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

    log_kwargs: dict[str, object] = {
        "strategy": strategy,
        "campaign": campaign,
        "candidate": candidate,
        "oos": oos_result,
        "walk_forward": walk_forward,
        "sensitivity": sensitivity,
        "monte_carlo": monte_carlo,
        "code_sha256": package.code_sha256,
        "backtest_run_hash": backtest_run_hash,
    }
    run_id = logger.log_candidate_run(**log_kwargs, tracking_root=root)  # type: ignore[arg-type]
    return DemoRun(
        run_id=run_id,
        backtest_run_hash=backtest_run_hash,
        in_sample_run_hash=in_sample_run_hash,
        oos_backtest_id=oos_backtest.id,
        conn=conn,
        log_kwargs=log_kwargs,
    )


def test_demo_driver_logs_full_chain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    demo = drive_candidate_to_approved(tmp_path, monkeypatch)

    client = MlflowClient(tracking_uri=tracking_uri(tmp_path))
    experiment = client.get_experiment_by_name("camp_tracking_demo")
    assert experiment is not None

    run = client.get_run(demo.run_id)
    assert run.info.run_name == "cand_tracking_demo"
    assert run.data.tags["rtb.strategy_id"] == "strat_tracking_demo"
    assert run.data.tags["rtb.code_sha256"] == "d" * 64
    assert run.data.tags["rtb.run_hash"] == demo.backtest_run_hash
    assert run.data.params["candidate_id"] == "cand_tracking_demo"
    for key in ("oos.passed", "wf.passed", "sens.passed", "mc.passed"):
        assert run.data.metrics[key] == 1.0

    artifacts = {artifact.path for artifact in client.list_artifacts(demo.run_id)}
    assert "manifest.json" in artifacts
    assert "evidence" in artifacts


def test_demo_driver_tags_a_resolvable_run_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`phase-8-round2` (R2-A3) regression lock: the `rtb.run_hash` tag
    the ONLY end-to-end caller emits must resolve to a REAL persisted
    `backtests` row -- specifically the one the candidate's own
    `oos_results.backtest_id` points at.

    The negative half is what makes this non-vacuous: hashing the
    in-sample report the driver merely holds (what the driver used to
    tag) yields a DIFFERENT identity, and that identity resolves to
    nothing. Reverting to it fails both halves."""
    demo = drive_candidate_to_approved(tmp_path, monkeypatch)

    client = MlflowClient(tracking_uri=tracking_uri(tmp_path))
    tagged = client.get_run(demo.run_id).data.tags["rtb.run_hash"]

    backtests = BacktestRepository(demo.conn)
    resolved = backtests.get_by_run_hash(tagged)
    assert resolved is not None
    assert resolved.id == demo.oos_backtest_id

    assert demo.in_sample_run_hash != tagged
    assert backtests.get_by_run_hash(demo.in_sample_run_hash) is None


def test_rejected_run_hash_leaves_no_experiment_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`phase-8-round2` (R2-E4): a call the required-run-hash guard
    rejects must leave NOTHING behind -- not a run, and not the
    campaign's MLflow experiment either.

    `_resolve_experiment_id()` used to run BEFORE `translate.run_tags()`
    validated the hash, so a rejected call still created an empty
    experiment in the store. Asserted against a pristine tracking root,
    replaying the demo's OWN real records with only
    `backtest_run_hash` blanked -- so the only difference between this
    call and the green one above is the rejected field."""
    demo = drive_candidate_to_approved(tmp_path, monkeypatch)
    rejected_root = tmp_path / "rejected-call-store"

    kwargs = dict(demo.log_kwargs)
    kwargs["backtest_run_hash"] = "   "
    with pytest.raises(ValueError, match="backtest_run_hash"):
        logger.log_candidate_run(**kwargs, tracking_root=rejected_root)  # type: ignore[arg-type]

    client = MlflowClient(tracking_uri=tracking_uri(rejected_root))
    assert client.get_experiment_by_name("camp_tracking_demo") is None


if __name__ == "__main__":
    # Manual demo entry -- never collected/executed by pytest's default
    # discovery (guarded by `__name__ == "__main__"`). Run directly:
    #   ./.venv/Scripts/python.exe backend/tests/test_tracking_demo.py
    # then inspect with:
    #   mlflow ui --backend-store-uri file:backend/var/mlruns
    _mp = pytest.MonkeyPatch()
    try:
        _demo = drive_candidate_to_approved(Path("backend/var/mlruns"), _mp)
    finally:
        _mp.undo()
    print(f"Logged demo candidate run: {_demo.run_id} (rtb.run_hash={_demo.backtest_run_hash})")
    print("Inspect via: mlflow ui --backend-store-uri file:backend/var/mlruns")
