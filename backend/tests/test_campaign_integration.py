"""End-to-end integration tests for `rtb.campaign` (task 6.2, change
`phase-4-campaign-state-machine`, PR4 -- the final integration slice).

Standard mode (strict TDD disabled, per `sdd/rtb-mt5/testing-capabilities`
#2833), but written to genuinely exercise the full chain rather than
stub any layer: candidate generation goes through PR4's
`rtb.campaign.pipeline.generate_candidate()` (PR3's
`guard_candidate_generation_allowed()` + PR2's `enforce_campaign_limits()`
+ PR1's `CandidateRepository.create()`); the `BACKTESTED` transition goes
through PR4's `rtb.campaign.pipeline.record_backtest_result()`, driven by
a REAL `rtb.tester.report.BacktestReport` produced by
`rtb.tester.pipeline.run_research_pipeline()` running against injected
`FakeCompileRunner`/`FakeBacktestRunner` doubles (no real MT5 terminal,
same fakes-via-filesystem-side-effects contract as
`test_tester_pipeline.py`, duplicated locally per that file's own stated
convention of not importing test-only helpers across test files); every
other transition goes through PR2's `rtb.campaign.machine.transition()`
unmodified; the locked-OOS look goes through PR3's
`rtb.campaign.service.record_oos_result()` unmodified.

Covers:
- spec `campaign-state-machine`: full `IDEA` -> ... -> `APPROVED_FOR_DEMO`
  happy path, and "Pre-OOS Failures Are Per-Candidate; Post-OOS-Touch
  Failures Reject the Campaign" (OOS failure branch).
- spec `campaign-limits`: a limit hit deterministically rejects the
  campaign in the same transaction as the audit row.
- spec `oos-write-once-lock`: no path reaches `OUT_OF_SAMPLE_PASSED`
  except via `record_oos_result()`; no candidate generation is possible
  after the campaign's OOS is touched, whether by pass or fail.
- task 6.1: `BACKTESTED` can only be reached via a real, `isinstance()`-
  checked `BacktestReport` -- never an arbitrary caller flag.
"""

from __future__ import annotations

import dataclasses
import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from rtb.campaign import machine
from rtb.campaign.approval_gate import freeze_approved_package
from rtb.campaign.errors import (
    CampaignClosedError,
    CampaignLimitExceededError,
    OOSWriteOnceViolationError,
)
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
    ApprovedPackageRepository,
    Campaign,
    CampaignRepository,
    CampaignRobustnessConfigRepository,
    Candidate,
    CandidateRepository,
    TransitionLogRepository,
)
from rtb.storage.ingest import CandidateStageBinding, StrategyBinding, ingest_report
from rtb.storage.repositories import BacktestRepository, DealRepository, StrategyRepository
from rtb.tester import compile as tester_compile
from rtb.tester import pipeline as tester_pipeline
from rtb.tester import process
from rtb.tester.report import BacktestMetrics, BacktestReport
from rtb.tester.report import TesterDeal as _TesterDeal
from rtb.walkforward.config import WalkForwardConfig
from rtb.walkforward.folds import generate_fold_windows
from rtb.walkforward.models import FoldResult, WalkForwardResult, build_walk_forward_result

_RESEARCH_PREFIX = "C:/MT5/Research-"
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

_ONE_CANDIDATE_LIMIT = {**_GENEROUS_LIMITS, "max_candidates": 1}

_WALK_FORWARD_PROVENANCE_JSON = '{"test":"walk-forward"}'
_WALK_FORWARD_PROVENANCE_SHA256 = "a1d9bcf08edf4a76518f228b987fe8ad0893a064e70ae372acecb8d053779575"

# Usage well within every limit above -- the limits guard never fires
# unless a test deliberately constructs a violating CampaignUsage.
_SAFE_USAGE = CampaignUsage(
    candidate_count=1,
    generation=1,
    optimization_passes=1,
    elapsed_runtime_seconds=1.0,
    parameter_count=1,
    complexity_score=1.0,
)


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(
    conn: sqlite3.Connection, *, campaign_id: str, limits: dict[str, float] = _GENEROUS_LIMITS
) -> Campaign:
    campaign = CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json="{}",
        limits=limits,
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
    round-1 "Residual A" closure) with the SAME `WalkForwardConfig`/
    `SensitivityConfig`/`MonteCarloConfig` this file's own
    `_walk_forward_result()`/`_sensitivity_result()`/
    `_monte_carlo_series_and_config()` fixtures build below -- the three
    robustness gates' config-binding guards would otherwise reject every
    honest evaluation in this file for lacking a persisted canonical
    config to bind against. `optimization_json` uses an arbitrary but
    fixed `OptimizationConfig` -- no test in this file exercises the
    optimization gate's own (separate) config-binding surface, so its
    exact value is inert here beyond satisfying the NOT NULL column."""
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


# --- Real robustness-gate result builders (change
# `state-machine-structural-hardening`, E2E rewrite -- duplicated
# fixture shapes from test_walk_forward_gate.py/test_sensitivity_gate.py/
# test_montecarlo_gate.py, per this file's own stated convention of not
# importing test-only helpers across test files). Drives the three
# robustness hops via the REAL `evaluate_walk_forward_gate()`/
# `evaluate_sensitivity_gate()`/`evaluate_monte_carlo_gate()`, never raw
# `machine.transition()` + evidence backfill (migration 008's
# INSERT-origin/evidence-required triggers make that raw shape
# unconstructible now anyway). --------------------------------------


def _walk_forward_result(campaign: Campaign) -> WalkForwardResult:
    """5 folds, all profitable, confined within `campaign`'s own
    `[train_start_utc, oos_start_utc)` bounds -- passes the default
    walk-forward criterion."""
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
    """A baseline plus 4 OAT-perturbed neighbors (all robust), matching
    `candidate_params` exactly -- passes the default sensitivity
    criterion. Returns `(SensitivityResult, max_neighbor_profit_
    degradation, SensitivityConfig)` -- the `SensitivityConfig` is the
    SAME trusted config the grid was generated from (FIX 2), so callers
    can forward it as `evaluate_sensitivity_gate()`'s now-required
    `config=` argument."""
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
    max_neighbor_profit_degradation = 0.5
    result = build_sensitivity_result(
        candidate_params,
        grid,
        point_results,
        max_neighbor_profit_degradation=max_neighbor_profit_degradation,
    )
    return result, max_neighbor_profit_degradation, config


def _persist_sensitivity_evidence(
    conn: sqlite3.Connection,
    candidate: Candidate,
    binding: StrategyBinding,
    result,
    *,
    evaluation_from_utc: str,
    evaluation_to_utc: str,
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
            deals=_oos_report_for_mc_series().deals if point.index == 0 else (),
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
                evaluation_from_utc=evaluation_from_utc,
                evaluation_to_utc=evaluation_to_utc,
            ),
        )
        point_results.append(dataclasses.replace(point_result, backtest_id=ingest.backtest_id))
    return dataclasses.replace(result, point_results=tuple(point_results))


def _monte_carlo_series_and_config() -> tuple[PnLSeries, MonteCarloConfig]:
    """30 paired-trade net P&L values, explicit fixed seed -- so the
    gate's own `run_monte_carlo(series, config)` re-run is
    byte-identical to this fixture's own honest computation. FIX 1
    (Judgment Day round-1): this exact series is ALSO what
    `_oos_report_for_mc_series()`'s deals reproduce when paired via
    `rtb.analytics.pairing.pair_deals()` -- the gate's evidence-binding
    guard now requires `series` to be re-derivable from the candidate's
    own persisted OOS backtest deals, not merely self-consistent with
    `config`/`result`."""
    series = PnLSeries(net_pnl=tuple([-100.0] * 15 + [90.0] * 15), starting_balance=10000.0)
    config = MonteCarloConfig(n_simulations=500, seed=20260720, ruin_threshold_pct=90.0)
    return series, config


def _oos_report_for_mc_series() -> BacktestReport:
    """A real `BacktestReport` whose 30 round-trip deals pair, via
    `rtb.analytics.pairing.pair_deals()`, into EXACTLY
    `_monte_carlo_series_and_config()`'s own `net_pnl` sequence (15
    trades of -100.0, then 15 of +90.0) -- FIX 1 (Judgment Day round-1):
    `evaluate_monte_carlo_gate()`'s evidence-binding guard now requires
    `series` to be re-derivable from the candidate's own persisted OOS
    backtest deals. `max_drawdown=0.0` -- always `<=` any non-negative
    `dd_p90`, so the honest MC re-derivation always passes the default
    criterion regardless of the genuine `dd_p90` this series produces."""
    deals: list[_TesterDeal] = []
    ticket = 1
    base_time = datetime(2021, 6, 1)
    for i, profit in enumerate([-100.0] * 15 + [90.0] * 15):
        deals.append(
            _TesterDeal(
                time=base_time + timedelta(hours=2 * i),
                deal=ticket,
                symbol="EURUSD",
                type="buy",
                direction="in",
                volume=1.0,
                price=1.1000,
                order=ticket,
                commission=0.0,
                swap=0.0,
                profit=0.0,
                balance=None,  # type: ignore[arg-type]
                comment="",
            )
        )
        ticket += 1
        deals.append(
            _TesterDeal(
                time=base_time + timedelta(hours=2 * i + 1),
                deal=ticket,
                symbol="EURUSD",
                type="sell",
                direction="out",
                volume=1.0,
                price=1.1000,
                order=ticket,
                commission=0.0,
                swap=0.0,
                profit=profit,
                balance=None,  # type: ignore[arg-type]
                comment="",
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


# --- Tester fakes (duplicated from test_tester_pipeline.py -- same
# filesystem-side-effect contract, no real MT5 terminal spawned) --------


def _registry(*terminals: TerminalConfig) -> TerminalRegistry:
    return TerminalRegistry(list(terminals))


def _research_terminal_and_experts_dir(
    tmp_path: Path, *, terminal_id: str = "research_01"
) -> tuple[TerminalConfig, Path]:
    """Build a research-mode `TerminalConfig` rooted at `tmp_path` with
    a real `MQL5\\Experts` directory on disk (PR2, Phase 4c
    `phase-4c-real-terminal-compat` -- backtest's `Expert=`
    relativization and report-location resolution are both now derived
    from the terminal's own directory). Duplicated from
    `test_tester_pipeline.py`'s helper of the same name/contract, per
    this file's own stated convention."""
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
    """Accepts (and ignores) a `strict` kwarg: `Path.resolve()` (used
    by `backtest.py`'s `Expert=` relativization, PR2) calls
    `os.path.realpath(self, strict=strict)` internally on this Python
    version -- since `process.os` IS the real `os` module, this patch
    is reached from that call too, not just `process.py`'s own direct
    `os.path.realpath(approved.path)` call."""
    monkeypatch.setattr(process.os.path, "realpath", lambda path, **_kwargs: path)
    monkeypatch.setattr(tester_compile.os.path, "realpath", lambda path, **_kwargs: path)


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
            # PR2 (Phase 4c): a portable-install terminal writes a bare
            # Report=<name> value as <name>.htm relative to ITS OWN
            # directory, never the job cwd -- see
            # test_tester_backtest.py::FakeBacktestRunner.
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


def _run_fake_backtest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> BacktestReport:
    """Runs the REAL `rtb.tester.pipeline.run_research_pipeline()` --
    approve -> compile -> backtest -> parse -- entirely against injected
    fakes, returning a genuine `BacktestReport`. No real MT5 terminal or
    MetaEditor is ever spawned."""
    _identity_realpath(monkeypatch)
    terminal, experts_dir = _research_terminal_and_experts_dir(tmp_path)
    registry = _registry(terminal)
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
        research_prefix=str(tmp_path),
        jobs_root=tmp_path / "jobs",
    )


def _advance_to_optimized(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Candidate:
    """Drive `candidate` (must be freshly-created `IDEA`) all the way to
    `OPTIMIZED`, through every intermediate legal edge -- `BACKTESTED`
    via a real fake-tester-produced `BacktestReport`, everything else via
    `machine.transition()` unmodified."""
    candidate = machine.transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target_state=CandidateState.GENERATED,
        now_utc="2020-02-01T00:00:00Z",
        usage=_SAFE_USAGE,
        reason="idea generated",
    )
    candidate = machine.transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target_state=CandidateState.COMPILED,
        now_utc="2020-02-02T00:00:00Z",
        usage=_SAFE_USAGE,
        reason="compiled",
    )
    candidate = machine.transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target_state=CandidateState.SMOKE_TEST_PASSED,
        now_utc="2020-02-03T00:00:00Z",
        usage=_SAFE_USAGE,
        reason="smoke test passed",
    )

    report = _run_fake_backtest(tmp_path, monkeypatch)
    candidate = record_backtest_result(
        conn,
        campaign=campaign,
        candidate=candidate,
        usage=_SAFE_USAGE,
        report=report,
        now_utc="2020-02-04T00:00:00Z",
    )
    assert candidate.state == CandidateState.BACKTESTED.value

    # Change `phase-9b-candidate-optimization`: `OPTIMIZED` is reachable
    # ONLY via `evaluate_optimization_gate()` -- `machine.transition()`
    # refuses it unconditionally (guard 2.9). Build a real, minimal
    # `OptimizationResult` bound to this candidate's own `params_json`
    # and gate it through.
    opt_config = OptimizationConfig(axes=(OptimizationAxis(name="period", step=1, n_steps=1),))
    base_params = json.loads(candidate.params_json)
    grid = generate_optimization_grid(base_params, opt_config)
    point_results = tuple(
        OptimizationPointResult(
            index=p.index, offsets=p.offsets, net_profit=1000.0, max_drawdown=10.0,
            total_trades=40,
        )
        for p in grid
    )
    result = build_optimization_result(
        base_params, grid, point_results, objective=objective_from_config(opt_config),
        objective_name="net_profit_over_max_drawdown",
    )
    candidate = evaluate_optimization_gate(
        conn,
        campaign=campaign,
        candidate=candidate,
        result=result,
        config=opt_config,
        evaluation_from_utc=campaign.train_start_utc[:10],
        evaluation_to_utc=campaign.train_end_utc[:10],
        usage=_SAFE_USAGE,
        now_utc="2020-02-05T00:00:00Z",
        reason="optimization pass 1",
    )
    assert candidate.state == CandidateState.OPTIMIZED.value
    return candidate


class TestFullHappyPathIdeaToApprovedForDemo:
    """Task 6.2, mandatory scenario 1: create campaign -> generate
    candidate -> compile/backtest via the tester (fakes) -> optimize ->
    record OOS pass -> proceed through the robustness gates to
    `APPROVED_FOR_DEMO`."""

    def test_full_happy_path(
        self, conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_happy")
        strategy = StrategyRepository(conn).register(
            strategy_id="strat_happy",
            version=1,
            magic_number=910001,
            symbol="EURUSD",
            timeframe="M15",
            created_at_utc="2020-01-01T00:00:00Z",
        )

        candidate = generate_candidate(
            conn,
            campaign=campaign,
            usage=_SAFE_USAGE,
            candidate_id="cand_happy",
            params_json='{"period": 14}',
            generation=1,
            parameter_count=5,
            complexity_score=1.0,
            created_at_utc="2020-01-02T00:00:00Z",
            lineage_strategy_id=strategy.strategy_id,
        )
        assert candidate.state == CandidateState.IDEA.value

        candidate = _advance_to_optimized(
            conn, campaign=campaign, candidate=candidate, tmp_path=tmp_path, monkeypatch=monkeypatch
        )

        # FIX 1 (Judgment Day round-1): the OOS look is now bound to a
        # REAL ingested backtest -- `evaluate_monte_carlo_gate()`'s
        # evidence-binding guard requires a same-candidate `oos_results`
        # row with a non-null `backtest_id`, and the Monte-Carlo `series`
        # to be re-derivable from that backtest's own persisted deals.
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
        assert candidate.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert oos_result.passed is True

        # The three robustness hops are driven via the REAL gates (change
        # `state-machine-structural-hardening`, E2E rewrite) -- never raw
        # `machine.transition()` + evidence backfill: migration 008's
        # INSERT-origin/evidence-required triggers make that raw shape
        # unconstructible now anyway, and this is what the sanctioned
        # production call path actually looks like.
        walk_forward_result = _walk_forward_result(campaign)
        candidate = evaluate_walk_forward_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=walk_forward_result,
            config=WalkForwardConfig(n_folds=5, min_fold_days=1),
            usage=_SAFE_USAGE,
            now_utc="2020-02-07T00:00:01Z",
            provenance_json=_WALK_FORWARD_PROVENANCE_JSON,
            provenance_sha256=_WALK_FORWARD_PROVENANCE_SHA256,
        )
        assert candidate.state == CandidateState.WALK_FORWARD_PASSED.value

        # Change `phase-9b-candidate-optimization`: bind the OAT grid to
        # the candidate's CURRENT params_json -- `evaluate_optimization_
        # gate()` updates it to the selected best point, so it may no
        # longer equal the original declared params by this point.
        candidate_params = json.loads(candidate.params_json)
        sensitivity_result, max_neighbor_profit_degradation, sensitivity_config = (
            _sensitivity_result(candidate_params)
        )
        sensitivity_result = _persist_sensitivity_evidence(
            conn,
            candidate,
            binding,
            sensitivity_result,
            evaluation_from_utc="2020-01-01",
            evaluation_to_utc="2021-01-01",
        )
        candidate = evaluate_sensitivity_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=sensitivity_result,
            config=sensitivity_config,
            evaluation_from_utc="2020-01-01",
            evaluation_to_utc="2021-01-01",
            max_neighbor_profit_degradation=max_neighbor_profit_degradation,
            usage=_SAFE_USAGE,
            now_utc="2020-02-07T00:00:02Z",
        )
        assert candidate.state == CandidateState.SENSITIVITY_PASSED.value

        # FIX 1: `series` is re-derived from the candidate's own
        # persisted OOS backtest deals (never the standalone fixture
        # constant directly) -- the gate's evidence-binding guard
        # requires exact equality against that re-derivation.
        _, mc_config = _monte_carlo_series_and_config()
        baseline_id = sensitivity_result.point_results[0].backtest_id
        series = extract_pnl_series(DealRepository(conn).list_for_backtest(baseline_id), mc_config)
        real_backtest = BacktestRepository(conn).get(baseline_id)
        monte_carlo_result = run_monte_carlo(series, mc_config)
        candidate = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=monte_carlo_result,
            real_max_drawdown=real_backtest.max_drawdown,
            series=series,
            config=mc_config,
            usage=_SAFE_USAGE,
            now_utc="2020-02-07T00:00:03Z",
            backtest_id=baseline_id,
        )
        assert candidate.state == CandidateState.MONTE_CARLO_PASSED.value

        # The terminal APPROVED_FOR_DEMO edge is driven ONLY by the
        # approved-package freeze gate (change
        # `phase-6-approved-package-freezing`) -- a bare machine.transition()
        # call refuses this target unconditionally (see
        # TestOOSInvariantsHoldEndToEnd's sibling coverage for the OOS
        # edge, and test_campaign_machine.py for this edge's own matrix
        # coverage). All four upstream evidence rows already exist, each
        # inserted by its own gate above (the OOS row from
        # `record_oos_result()`, the other three from the real gate calls
        # just above).
        candidate, package = freeze_approved_package(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            code_sha256="a" * 64,
            usage=_SAFE_USAGE,
            now_utc="2020-02-07T00:00:04Z",
            reason=f"advanced to {CandidateState.APPROVED_FOR_DEMO.value}",
        )

        assert candidate.state == CandidateState.APPROVED_FOR_DEMO.value
        assert ApprovedPackageRepository(conn).get(candidate.id) is not None
        assert package.candidate_id == candidate.id

        final_campaign = CampaignRepository(conn).get("camp_happy")
        assert final_campaign.state == "ACTIVE"

        log = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        # GENERATED, COMPILED, SMOKE_TEST_PASSED, BACKTESTED, OPTIMIZED,
        # OUT_OF_SAMPLE_PASSED, WALK_FORWARD_PASSED, SENSITIVITY_PASSED,
        # MONTE_CARLO_PASSED, APPROVED_FOR_DEMO == 10 audit rows. Candidate
        # creation (IDEA) itself is not a transition and logs nothing.
        assert len(log) == 10
        assert [row.to_state for row in log] == [
            "GENERATED",
            "COMPILED",
            "SMOKE_TEST_PASSED",
            "BACKTESTED",
            "OPTIMIZED",
            "OUT_OF_SAMPLE_PASSED",
            "WALK_FORWARD_PASSED",
            "SENSITIVITY_PASSED",
            "MONTE_CARLO_PASSED",
            "APPROVED_FOR_DEMO",
        ]

    def test_generation_refused_after_oos_pass_even_though_campaign_stays_active(
        self, conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Structural sanity: an OOS PASS leaves the campaign `ACTIVE`
        (no persisted `OOS_CLOSED` state), but generation must still be
        refused -- `guard_candidate_generation_allowed()`'s DERIVED
        closure check (OOS row existence), not the persisted `state`
        column alone."""
        campaign = _make_campaign(conn, campaign_id="camp_happy_locked")
        candidate = generate_candidate(
            conn,
            campaign=campaign,
            usage=_SAFE_USAGE,
            candidate_id="cand_happy_locked",
            params_json='{"period": 14}',
            generation=1,
            parameter_count=5,
            complexity_score=1.0,
            created_at_utc="2020-01-02T00:00:00Z",
        )
        candidate = _advance_to_optimized(
            conn, campaign=campaign, candidate=candidate, tmp_path=tmp_path, monkeypatch=monkeypatch
        )
        record_oos_result(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=_SAFE_USAGE,
            passed=True,
            backtest_id=None,
            metrics_json="{}",
            now_utc="2020-02-06T00:00:00Z",
        )

        reloaded_campaign = CampaignRepository(conn).get("camp_happy_locked")
        assert reloaded_campaign.state == "ACTIVE"

        with pytest.raises(CampaignClosedError, match="OOS is locked"):
            generate_candidate(
                conn,
                campaign=reloaded_campaign,
                usage=_SAFE_USAGE,
                candidate_id="cand_after_oos",
                params_json="{}",
                generation=2,
                parameter_count=5,
                complexity_score=1.0,
                created_at_utc="2020-02-07T00:00:00Z",
            )
        with pytest.raises(KeyError):
            CandidateRepository(conn).get("cand_after_oos")


class TestLimitHitRejectsCampaign:
    """Task 6.2, mandatory scenario 2: exceeding `max_candidates`
    deterministically rejects the campaign via PR4's `generate_candidate()`
    -> PR2's `enforce_campaign_limits()`, in the same transaction as the
    audit row (spec `campaign-limits`)."""

    def test_second_candidate_exceeding_max_candidates_rejects_campaign(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(
            conn, campaign_id="camp_limit", limits=_ONE_CANDIDATE_LIMIT
        )

        first_usage = CampaignUsage(
            candidate_count=1,
            generation=1,
            optimization_passes=0,
            elapsed_runtime_seconds=1.0,
            parameter_count=1,
            complexity_score=1.0,
        )
        first = generate_candidate(
            conn,
            campaign=campaign,
            usage=first_usage,
            candidate_id="cand_limit_1",
            params_json="{}",
            generation=1,
            parameter_count=5,
            complexity_score=1.0,
            created_at_utc="2020-01-02T00:00:00Z",
        )
        assert first.state == CandidateState.IDEA.value

        second_usage = CampaignUsage(
            candidate_count=2,  # exceeds max_candidates=1
            generation=1,
            optimization_passes=0,
            elapsed_runtime_seconds=1.0,
            parameter_count=1,
            complexity_score=1.0,
        )
        with pytest.raises(CampaignLimitExceededError):
            generate_candidate(
                conn,
                campaign=campaign,
                usage=second_usage,
                candidate_id="cand_limit_2",
                params_json="{}",
                generation=1,
                parameter_count=5,
                complexity_score=1.0,
                created_at_utc="2020-01-03T00:00:00Z",
            )

        with pytest.raises(KeyError):
            CandidateRepository(conn).get("cand_limit_2")

        rejected_campaign = CampaignRepository(conn).get("camp_limit")
        assert rejected_campaign.state == "CAMPAIGN_REJECTED"

        log = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert len(log) == 1
        assert log[0].to_state == "CAMPAIGN_REJECTED"
        assert log[0].reason == "limit:max_candidates"
        assert log[0].candidate_id is None

    def test_generation_refused_once_campaign_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(
            conn, campaign_id="camp_limit_closed", limits=_ONE_CANDIDATE_LIMIT
        )
        generate_candidate(
            conn,
            campaign=campaign,
            usage=CampaignUsage(
                candidate_count=1,
                generation=1,
                optimization_passes=0,
                elapsed_runtime_seconds=1.0,
                parameter_count=1,
                complexity_score=1.0,
            ),
            candidate_id="cand_a",
            params_json="{}",
            generation=1,
            parameter_count=5,
            complexity_score=1.0,
            created_at_utc="2020-01-02T00:00:00Z",
        )
        with pytest.raises(CampaignLimitExceededError):
            generate_candidate(
                conn,
                campaign=campaign,
                usage=CampaignUsage(
                    candidate_count=2,
                    generation=1,
                    optimization_passes=0,
                    elapsed_runtime_seconds=1.0,
                    parameter_count=1,
                    complexity_score=1.0,
                ),
                candidate_id="cand_b",
                params_json="{}",
                generation=1,
                parameter_count=5,
                complexity_score=1.0,
                created_at_utc="2020-01-03T00:00:00Z",
            )

        reloaded_campaign = CampaignRepository(conn).get("camp_limit_closed")
        with pytest.raises(CampaignClosedError, match="not ACTIVE"):
            generate_candidate(
                conn,
                campaign=reloaded_campaign,
                usage=_SAFE_USAGE,
                candidate_id="cand_c",
                params_json="{}",
                generation=1,
                parameter_count=5,
                complexity_score=1.0,
                created_at_utc="2020-01-04T00:00:00Z",
            )


class TestOOSFailureRejectsCampaign:
    """Task 6.2, mandatory scenario 3: a failed locked-OOS evaluation
    rejects both the candidate and the campaign in one transaction (spec
    `campaign-state-machine`, "Pre-OOS Failures Are Per-Candidate;
    Post-OOS-Touch Failures Reject the Campaign")."""

    def test_oos_failure_rejects_candidate_and_campaign(
        self, conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_oos_fail")
        candidate = generate_candidate(
            conn,
            campaign=campaign,
            usage=_SAFE_USAGE,
            candidate_id="cand_oos_fail",
            params_json='{"period": 14}',
            generation=1,
            parameter_count=5,
            complexity_score=1.0,
            created_at_utc="2020-01-02T00:00:00Z",
        )
        candidate = _advance_to_optimized(
            conn, campaign=campaign, candidate=candidate, tmp_path=tmp_path, monkeypatch=monkeypatch
        )

        candidate, oos_result = record_oos_result(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=_SAFE_USAGE,
            passed=False,
            backtest_id=None,
            metrics_json="{}",
            now_utc="2020-02-06T00:00:00Z",
            reason="oos metrics below threshold",
        )
        assert candidate.state == CandidateState.CANDIDATE_REJECTED.value
        assert oos_result.passed is False

        rejected_campaign = CampaignRepository(conn).get("camp_oos_fail")
        assert rejected_campaign.state == "CAMPAIGN_REJECTED"

        log = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        # GENERATED, COMPILED, SMOKE_TEST_PASSED, BACKTESTED, OPTIMIZED,
        # candidate->CANDIDATE_REJECTED, campaign->CAMPAIGN_REJECTED == 7.
        assert len(log) == 7
        assert log[-2].to_state == "CANDIDATE_REJECTED"
        assert log[-1].to_state == "CAMPAIGN_REJECTED"
        assert log[-1].candidate_id is None

        with pytest.raises(CampaignClosedError, match="not ACTIVE"):
            generate_candidate(
                conn,
                campaign=rejected_campaign,
                usage=_SAFE_USAGE,
                candidate_id="cand_after_oos_fail",
                params_json="{}",
                generation=1,
                parameter_count=5,
                complexity_score=1.0,
                created_at_utc="2020-02-07T00:00:00Z",
            )
        with pytest.raises(KeyError):
            CandidateRepository(conn).get("cand_after_oos_fail")


class TestBacktestedRequiresARealReport:
    """Task 6.1's core requirement: `record_backtest_result()` refuses
    anything that is not a genuine `rtb.tester.report.BacktestReport` --
    an arbitrary caller-supplied flag can never drive the `BACKTESTED`
    transition."""

    @pytest.mark.parametrize("bogus_report", [True, "backtested-ok", 1, None, {"passed": True}])
    def test_non_backtestreport_argument_raises_type_error_no_mutation(
        self, conn: sqlite3.Connection, bogus_report: object
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_bad_report")
        candidate = generate_candidate(
            conn,
            campaign=campaign,
            usage=_SAFE_USAGE,
            candidate_id="cand_bad_report",
            params_json="{}",
            generation=1,
            parameter_count=5,
            complexity_score=1.0,
            created_at_utc="2020-01-02T00:00:00Z",
        )
        candidate = machine.transition(
            conn,
            campaign=campaign,
            candidate=candidate,
            target_state=CandidateState.GENERATED,
            now_utc="2020-02-01T00:00:00Z",
            usage=_SAFE_USAGE,
        )
        candidate = machine.transition(
            conn,
            campaign=campaign,
            candidate=candidate,
            target_state=CandidateState.COMPILED,
            now_utc="2020-02-02T00:00:00Z",
            usage=_SAFE_USAGE,
        )
        candidate = machine.transition(
            conn,
            campaign=campaign,
            candidate=candidate,
            target_state=CandidateState.SMOKE_TEST_PASSED,
            now_utc="2020-02-03T00:00:00Z",
            usage=_SAFE_USAGE,
        )

        with pytest.raises(TypeError, match="BacktestReport"):
            record_backtest_result(
                conn,
                campaign=campaign,
                candidate=candidate,
                usage=_SAFE_USAGE,
                report=bogus_report,  # type: ignore[arg-type]
                now_utc="2020-02-04T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_bad_report")
        assert reloaded.state == CandidateState.SMOKE_TEST_PASSED.value

        log = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert [row.to_state for row in log] == ["GENERATED", "COMPILED", "SMOKE_TEST_PASSED"]


class TestOOSInvariantsHoldEndToEnd:
    """Final structural sanity (per apply instructions): no path reaches
    `OUT_OF_SAMPLE_PASSED` except via `rtb.campaign.service.
    record_oos_result()`, proven again here at the integration layer, on
    top of PR3's own coverage."""

    def test_direct_transition_to_out_of_sample_passed_is_refused(
        self, conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_direct_oos")
        candidate = generate_candidate(
            conn,
            campaign=campaign,
            usage=_SAFE_USAGE,
            candidate_id="cand_direct_oos",
            params_json='{"period": 14}',
            generation=1,
            parameter_count=5,
            complexity_score=1.0,
            created_at_utc="2020-01-02T00:00:00Z",
        )
        candidate = _advance_to_optimized(
            conn, campaign=campaign, candidate=candidate, tmp_path=tmp_path, monkeypatch=monkeypatch
        )

        with pytest.raises(OOSWriteOnceViolationError):
            machine.transition(
                conn,
                campaign=campaign,
                candidate=candidate,
                target_state=CandidateState.OUT_OF_SAMPLE_PASSED,
                now_utc="2020-02-06T00:00:00Z",
                usage=_SAFE_USAGE,
                reason="attempted bypass",
            )

        reloaded = CandidateRepository(conn).get("cand_direct_oos")
        assert reloaded.state == CandidateState.OPTIMIZED.value

        # The one legitimate path still works on the same untouched
        # candidate afterward -- the refused attempt above left no
        # partial state behind.
        updated, oos_result = record_oos_result(
            conn,
            campaign=campaign,
            candidate=reloaded,
            usage=_SAFE_USAGE,
            passed=True,
            backtest_id=None,
            metrics_json="{}",
            now_utc="2020-02-07T00:00:00Z",
        )
        assert updated.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert oos_result.passed is True
