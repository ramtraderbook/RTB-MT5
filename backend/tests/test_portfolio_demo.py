"""End-to-end demonstration driver for `rtb.portfolio` (design `Design:
Phase 8d`, spec `portfolio-selection`, requirement "Demonstration driver
with real linkage").

Drives 3 campaigns through the REAL campaign state machine/gates
(pattern: `test_campaign_integration.py::TestFullHappyPathIdeaToApprovedForDemo
.test_full_happy_path`) to `APPROVED_FOR_DEMO`, ingesting a DISTINCT
`BacktestReport` per candidate via a real `ingest_report()` call and
wiring the resulting non-`None` `IngestResult.backtest_id` through
`record_oos_result()` -- the first exercise of that wiring in this
codebase (`record_backtest_result()` does NOT call `ingest_report()`
itself; this driver calls both explicitly, on the SAME report, which IS
the wiring demonstration). Then drives
`ApprovedPackageRepository.list_approved_packages()` ->
`OOSResultRepository.get(campaign.id).backtest_id` ->
`DealRepository.list_for_backtest()` -> `build_return_series()` ->
`align_return_matrix()` -> `select_portfolio()` end-to-end.

Not a live/large-N pipeline -- 3 hand-built candidates, each with its
own DISTINCT monthly profit pattern (an identical report reused across
candidates would produce a singular covariance matrix and fail closed by
design, per `rtb.portfolio.selector`'s eigenvalue guard).

Uses direct, hand-built `BacktestReport`/`TesterDeal` objects rather than
the fake-tester-process pipeline `test_campaign_integration.py` drives
`BACKTESTED` through -- `record_backtest_result()`'s only requirement is
a genuine `isinstance(report, BacktestReport)` (see
`rtb.campaign.pipeline.record_backtest_result`'s own docstring), so no
compile/backtest subprocess simulation is needed here.

`phase-8-round2` (R2-A2): those hand-built deals are now shaped EXACTLY
as `rtb.tester.report.parse_report()` really emits them -- notably with
NO leading `type='balance'` deposit row, because `parse_report()`
validates-and-SKIPS that row (`report.py::_maybe_parse_deal_row`), so a
parsed report can never contain one. The previous fixture hand-built
one as its first deal, which meant this end-to-end demo green-lit an
input class the real pipeline cannot produce -- and that is precisely
how the `parse_report()`/`build_return_series()` seam defect shipped
behind a passing end-to-end test. The fixture stays hand-built (the one
real parsed fixture report carries 2 deals in a single month; this demo
needs 12 distinct monthly returns across 3 non-collinear assets), but
`TestDemoFixtureMatchesParserOutput` now pins its deal shape to what
`parse_report()` can actually emit, so drift fails the test instead of
hiding inside it."""

from __future__ import annotations

import dataclasses
import json
import sqlite3
import tempfile
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

import pytest

from rtb.campaign.approval_gate import freeze_approved_package
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.machine import transition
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
from rtb.portfolio import PortfolioAllocation, align_return_matrix, build_return_series
from rtb.portfolio import select_portfolio as run_selector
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
    CandidateBacktestRepository,
    OOSResultRepository,
)
from rtb.storage.ingest import CandidateStageBinding, StrategyBinding, ingest_report
from rtb.storage.repositories import BacktestRepository, DealRepository, StrategyRepository
from rtb.tester.report import BacktestMetrics, BacktestReport, parse_report
from rtb.tester.report import TesterDeal as _TesterDeal
from rtb.walkforward.config import WalkForwardConfig
from rtb.walkforward.folds import generate_fold_windows
from rtb.walkforward.models import FoldResult, build_walk_forward_result

_GENEROUS_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}

# Usage well within every limit above -- the limits guard never fires
# (duplicated from `test_campaign_integration.py`'s own convention of
# not importing test-only helpers across test files).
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

# Three DISTINCT 12-month net-profit patterns (2024-01..2024-12), one
# per candidate -- deliberately non-proportional so the 3x3 sample
# covariance matrix over their monthly returns is non-singular.
_PROFITS_A = (200.0, -80.0, 150.0, -60.0, 220.0, -100.0, 180.0, -50.0, 90.0, -70.0, 130.0, -40.0)
_PROFITS_B = (50.0, 40.0, -30.0, 60.0, 20.0, -10.0, 45.0, 35.0, -25.0, 55.0, 15.0, -5.0)
_PROFITS_C = (300.0, -200.0, 100.0, -150.0, 250.0, -180.0, 90.0, -60.0, 200.0, -140.0, 60.0, -30.0)

_DEPOSIT = 10_000.0
"""The initial deposit every hand-built candidate report starts from.
`phase-8-round2` (R2-A2): it is NOT a deal any more -- it is recoverable
only from the FIRST trading deal's running `balance` column, exactly as
it is for a genuinely parsed report."""

# Per-deal costs, mirroring the shape of the real parsed fixture (which
# charges commission on the entry deal too). Constant per month, so they
# shift each asset's monthly returns by a fixed offset and leave the
# covariance -- and therefore the minimum-variance weights -- untouched.
_ENTRY_COMMISSION = -0.28
_EXIT_COMMISSION = -1.0
_EXIT_SWAP = -0.1

_REAL_PARSED_REPORT = (
    Path(__file__).parent / "fixtures" / "tester_reports" / "real_backtest_report.htm"
)


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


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
    across test files). `mc_config` mirrors `_advance_candidate_to_
    approved()`'s own `dataclasses.replace(mc_config, min_trades=1)` --
    the ACTUAL config every real `evaluate_monte_carlo_gate()` call in
    this file forwards (`min_trades` relaxed to fit each candidate's
    12-monthly-trade OOS report); seeding with the base, un-relaxed
    `_monte_carlo_series_and_config()` config would canonically MISMATCH
    it (seed is normalized away, but `min_trades` is not)."""
    wf_config = WalkForwardConfig(n_folds=5, min_fold_days=1)
    sens_config = SensitivityConfig(
        perturbations=(ParameterPerturbation(name="period", step=1, n_steps=2),)
    )
    _, mc_config = _monte_carlo_series_and_config()
    mc_config = dataclasses.replace(mc_config, min_trades=1)
    opt_config = OptimizationConfig(axes=(OptimizationAxis(name="period", step=1, n_steps=1),))
    CampaignRobustnessConfigRepository(conn).put_once(
        campaign.id,
        walk_forward_json=canonical_config_json(wf_config),
        sensitivity_json=canonical_config_json(sens_config),
        monte_carlo_json=canonical_monte_carlo_json(mc_config),
        optimization_json=canonical_config_json(opt_config),
        recorded_at_utc="2020-01-01T00:00:00Z",
    )


def _walk_forward_result(campaign: Campaign):
    """5 folds, all profitable, confined within `campaign`'s own
    `[train_start_utc, oos_start_utc)` bounds -- passes the default
    walk-forward criterion (duplicated from
    `test_campaign_integration.py`, per that file's own convention)."""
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


def _sensitivity_result(candidate_params: dict[str, object]):
    """A baseline plus 4 OAT-perturbed neighbors (all robust) -- passes
    the default sensitivity criterion."""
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
    """30 paired-trade net P&L values, explicit fixed seed -- so the
    gate's own re-run is byte-identical to this fixture's honest
    computation."""
    series = PnLSeries(net_pnl=tuple([-100.0] * 15 + [90.0] * 15), starting_balance=10_000.0)
    config = MonteCarloConfig(n_simulations=500, seed=20260720, ruin_threshold_pct=90.0)
    return series, config


def _candidate_report(monthly_profits: Sequence[float], *, deposit: float = _DEPOSIT):
    """One `BacktestReport`: one open/close trade pair per month in
    `monthly_profits` (2024-01..2024-12), shaped exactly as
    `rtb.tester.report.parse_report()` emits deals.

    `phase-8-round2` (R2-A2): there is deliberately NO leading
    `type='balance'` deposit deal any more. `parse_report()`
    validates-then-SKIPS that row (`report.py::_maybe_parse_deal_row`,
    `is_leading=True`), so no report the real pipeline produces has one
    -- parsing this repo's own `real_backtest_report.htm` fixture yields
    2 deals of types `['buy', 'sell']` and zero `balance` deals. Hand
    -building one made this driver certify an input class that cannot
    exist, which is exactly why the `parse_report()`/
    `build_return_series()` seam defect shipped green.

    `deposit` therefore survives only where MT5 really leaves it: inside
    the FIRST deal's running `balance` column, recoverable as
    `balance - (profit + commission + swap)`. The entry deal carries a
    non-zero `commission` on purpose, so that recovery is a genuine
    subtraction rather than the degenerate `balance == deposit` case --
    matching the real fixture, whose first deal reads
    `balance=9999.72, commission=-0.28` for a 10 000.00 deposit.
    `TestDemoFixtureMatchesParserOutput` locks both facts."""
    deals: list[_TesterDeal] = []
    running_balance = deposit
    ticket = 2
    for offset, profit in enumerate(monthly_profits, start=1):
        entry_time = datetime(2024, offset, 5, 9, 0, 0)
        exit_time = datetime(2024, offset, 20, 17, 0, 0)
        running_balance += _ENTRY_COMMISSION
        deals.append(
            _TesterDeal(
                time=entry_time,
                deal=ticket,
                symbol="EURUSD",
                type="buy",
                direction="in",
                volume=0.1,
                price=1.1000,
                order=ticket + 1000,
                commission=_ENTRY_COMMISSION,
                swap=0.0,
                profit=0.0,
                balance=running_balance,
                comment="entry",
            )
        )
        ticket += 1
        running_balance += profit + _EXIT_COMMISSION + _EXIT_SWAP
        deals.append(
            _TesterDeal(
                time=exit_time,
                deal=ticket,
                symbol="EURUSD",
                type="sell",
                direction="out",
                volume=0.1,
                price=1.1010,
                order=ticket + 1000,
                commission=_EXIT_COMMISSION,
                swap=_EXIT_SWAP,
                profit=profit,
                balance=running_balance,
                comment="exit",
            )
        )
        ticket += 1

    total_net_profit = float(sum(monthly_profits))
    gross_profit = float(sum(profit for profit in monthly_profits if profit > 0))
    gross_loss = float(sum(profit for profit in monthly_profits if profit < 0))
    metrics = BacktestMetrics(
        total_net_profit=total_net_profit,
        gross_profit=gross_profit,
        gross_loss=gross_loss,
        profit_factor=(gross_profit / abs(gross_loss)) if gross_loss != 0.0 else 1.0,
        expected_payoff=total_net_profit / len(monthly_profits),
        total_trades=len(monthly_profits),
        # FIX 1 (Judgment Day round-1): 0.0 -- always `<=` any
        # non-negative Monte-Carlo `dd_p90` -- so the honest
        # real_max_drawdown (re-derived from this exact persisted value
        # below) always passes the default criterion, regardless of
        # this candidate's OWN `monthly_profits` pattern's genuine
        # drawdown.
        max_drawdown=0.0,
        max_drawdown_percent=0.0,
    )
    return BacktestReport(metrics=metrics, deals=tuple(deals))


def _advance_candidate_to_approved(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    strategy_id: str,
    magic_number: int,
    candidate_id: str,
    monthly_profits: Sequence[float],
) -> Candidate:
    """Drive one freshly-generated `IDEA` candidate all the way to
    `APPROVED_FOR_DEMO`, ingesting `monthly_profits`'s distinct
    `BacktestReport` via a real `ingest_report()` call and wiring the
    resulting `backtest_id` through `record_oos_result()`."""
    strategy = StrategyRepository(conn).register(
        strategy_id=strategy_id,
        version=1,
        magic_number=magic_number,
        symbol="EURUSD",
        timeframe="M15",
        created_at_utc="2020-01-01T00:00:00Z",
    )

    candidate = generate_candidate(
        conn,
        campaign=campaign,
        usage=_SAFE_USAGE,
        candidate_id=candidate_id,
        params_json='{"period": 14}',
        generation=1,
        parameter_count=5,
        complexity_score=1.0,
        created_at_utc="2020-01-02T00:00:00Z",
        lineage_strategy_id=strategy.strategy_id,
    )
    candidate = transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target_state=CandidateState.GENERATED,
        now_utc="2020-02-01T00:00:00Z",
        usage=_SAFE_USAGE,
        reason="idea generated",
    )
    candidate = transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target_state=CandidateState.COMPILED,
        now_utc="2020-02-02T00:00:00Z",
        usage=_SAFE_USAGE,
        reason="compiled",
    )
    candidate = transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target_state=CandidateState.SMOKE_TEST_PASSED,
        now_utc="2020-02-03T00:00:00Z",
        usage=_SAFE_USAGE,
        reason="smoke test passed",
    )

    report = _candidate_report(monthly_profits)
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
    # ONLY via `evaluate_optimization_gate()` -- `transition()` refuses
    # it unconditionally (guard 2.9).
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
    assert candidate.state == CandidateState.OPTIMIZED.value

    # The wiring this driver exists to demonstrate: `ingest_report()` is
    # called EXPLICITLY here -- `record_backtest_result()` above never
    # calls it itself -- and the resulting real, non-`None` `backtest_id`
    # is threaded through `record_oos_result()`.
    binding = StrategyBinding(
        strategy_id=strategy.strategy_id,
        version=strategy.version,
        magic_number=strategy.magic_number,
        symbol=strategy.symbol,
        timeframe=strategy.timeframe,
    )
    ingest_result = ingest_report(conn, report, binding, ingested_at_utc="2020-02-05T12:00:00Z")
    assert ingest_result.created is True
    assert ingest_result.backtest_id is not None

    candidate, oos_result = record_oos_result(
        conn,
        campaign=campaign,
        candidate=candidate,
        usage=_SAFE_USAGE,
        passed=True,
        backtest_id=ingest_result.backtest_id,
        metrics_json="{}",
        now_utc="2020-02-06T00:00:00Z",
    )
    assert candidate.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
    assert oos_result.backtest_id == ingest_result.backtest_id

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

    # Change `phase-9b-candidate-optimization`: bind to the candidate's
    # CURRENT params_json -- `evaluate_optimization_gate()` updates it to
    # the selected best point.
    sensitivity_result, max_neighbor_profit_degradation, sensitivity_config = _sensitivity_result(
        json.loads(candidate.params_json)
    )
    sensitivity_result = _persist_sensitivity_evidence(
        conn, campaign, candidate, binding, sensitivity_result, report.deals
    )
    candidate = evaluate_sensitivity_gate(
        conn,
        campaign=campaign,
        candidate=candidate,
        result=sensitivity_result,
        config=sensitivity_config,
        evaluation_from_utc=campaign.train_start_utc[:10],
        evaluation_to_utc=campaign.train_end_utc[:10],
        max_neighbor_profit_degradation=max_neighbor_profit_degradation,
        usage=_SAFE_USAGE,
        now_utc="2020-02-07T00:00:02Z",
    )
    assert candidate.state == CandidateState.SENSITIVITY_PASSED.value

    # FIX 1 (Judgment Day round-1): `series`/`real_max_drawdown` are now
    # re-derived from the candidate's canonical sensitivity baseline --
    # the gate's evidence-binding guard
    # requires exact equality against that re-derivation. `_monte_carlo_
    # series_and_config()`'s own fixed `seed`/`n_simulations` are still
    # used, with `min_trades` relaxed to fit this candidate's 12
    # monthly-trade OOS report.
    _unused_series, mc_config = _monte_carlo_series_and_config()
    mc_config = dataclasses.replace(mc_config, min_trades=1)
    baseline_backtest_id = CandidateBacktestRepository(conn).get(
        candidate.id, sensitivity_stage(0)
    )
    assert baseline_backtest_id is not None
    baseline_deals = DealRepository(conn).list_for_backtest(baseline_backtest_id)
    series = extract_pnl_series(baseline_deals, mc_config)
    real_backtest = BacktestRepository(conn).get(baseline_backtest_id)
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
        backtest_id=baseline_backtest_id,
    )
    assert candidate.state == CandidateState.MONTE_CARLO_PASSED.value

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
    assert package.candidate_id == candidate.id

    return candidate


def _run_full_demo(conn: sqlite3.Connection) -> PortfolioAllocation:
    """Build 3 approved packages end-to-end, then feed their genuinely
    ingested deals through `rtb.portfolio`'s builder/aligner/selector.
    Returns the resulting `PortfolioAllocation`."""
    campaigns_and_asset_ids = [
        ("camp_portfolio_a", "strat_portfolio_a", 920001, "cand_portfolio_a", _PROFITS_A),
        ("camp_portfolio_b", "strat_portfolio_b", 920002, "cand_portfolio_b", _PROFITS_B),
        ("camp_portfolio_c", "strat_portfolio_c", 920003, "cand_portfolio_c", _PROFITS_C),
    ]

    campaigns: list[Campaign] = []
    for campaign_id, strategy_id, magic_number, candidate_id, monthly_profits in (
        campaigns_and_asset_ids
    ):
        campaign = _make_campaign(conn, campaign_id=campaign_id)
        _advance_candidate_to_approved(
            conn,
            campaign=campaign,
            strategy_id=strategy_id,
            magic_number=magic_number,
            candidate_id=candidate_id,
            monthly_profits=monthly_profits,
        )
        campaigns.append(campaign)

    approved_packages = ApprovedPackageRepository(conn).list_approved_packages()
    assert len(approved_packages) == 3

    series = []
    for (_campaign_id, _strategy_id, _magic_number, candidate_id, _profits), campaign in zip(
        campaigns_and_asset_ids, campaigns, strict=True
    ):
        oos = OOSResultRepository(conn).get(campaign.id)
        assert oos is not None
        assert oos.backtest_id is not None
        deals = DealRepository(conn).list_for_backtest(oos.backtest_id)
        series.append(build_return_series(candidate_id, deals))

    aligned = align_return_matrix(series, min_overlap=12)
    return run_selector(aligned)


def _deal_shape(deal: object) -> tuple[str, object, bool]:
    """The structural facts the deposit recovery in
    `rtb.portfolio.returns.build_return_series()` depends on: the deal's
    `type`, its `direction`, and whether it carries a running `balance`
    at all. Works for both a `TesterDeal` and a persisted
    `rtb.storage.repositories.Deal`."""
    return (deal.type, deal.direction, deal.balance is not None)  # type: ignore[attr-defined]


def _recovered_deposit(deal: object) -> float:
    """The fixed base `build_return_series()` derives from the FIRST
    deal by `seq` when no leading `type='balance'` row exists: strip that
    deal's own realized components back out of its running balance."""
    return deal.balance - (deal.profit + deal.commission + deal.swap)  # type: ignore[attr-defined]


class TestDemoFixtureMatchesParserOutput:
    """`phase-8-round2` (R2-A2): pins this driver's hand-built fixture to
    the deal shapes `rtb.tester.report.parse_report()` can actually
    produce, so the demo can never again certify an input class the real
    pipeline is structurally incapable of emitting.

    Every assertion here is executed against the REAL parsed fixture, not
    against a restated expectation."""

    def test_parse_report_never_emits_a_leading_balance_deal(self) -> None:
        parsed = parse_report(_REAL_PARSED_REPORT)

        assert parsed.deals, "fixture must carry deals for this lock to mean anything"
        assert [deal.type for deal in parsed.deals] == ["buy", "sell"]
        assert all(deal.type != "balance" for deal in parsed.deals)

    def test_hand_built_deals_use_only_shapes_parse_report_emits(self) -> None:
        parsed_shapes = {_deal_shape(deal) for deal in parse_report(_REAL_PARSED_REPORT).deals}
        built_shapes = {_deal_shape(deal) for deal in _candidate_report(_PROFITS_A).deals}

        # Equality, not containment: the fixture must use every shape the
        # parser emits and invent none. A re-added `('balance', None,
        # True)` row fails here.
        assert built_shapes == parsed_shapes

    def test_deposit_is_recoverable_from_the_first_deal_balance(self) -> None:
        # The real parsed report: 0.1 lot opened at a 10 000.00 deposit,
        # 0.28 commission already deducted in the running balance column.
        real_first = parse_report(_REAL_PARSED_REPORT).deals[0]
        assert real_first.balance == 9999.72
        assert real_first.commission == -0.28
        assert _recovered_deposit(real_first) == pytest.approx(10_000.0)

        # The hand-built fixture: same recovery, same non-degenerate
        # subtraction (the entry commission makes `balance != deposit`).
        built_first = _candidate_report(_PROFITS_A).deals[0]
        assert built_first.balance != _DEPOSIT
        assert _recovered_deposit(built_first) == pytest.approx(_DEPOSIT)


class TestPortfolioDemoDriver:
    """Task 6, mandatory scenario: 3 approved packages, real gates, real
    `ingest_report()`/`record_oos_result()` wiring, end-to-end selection."""

    def test_end_to_end_min_variance_selection_over_approved_packages(
        self, conn: sqlite3.Connection
    ) -> None:
        allocation = _run_full_demo(conn)

        assert len(allocation.asset_ids) == 3
        assert set(allocation.asset_ids) == {
            "cand_portfolio_a",
            "cand_portfolio_b",
            "cand_portfolio_c",
        }
        assert sum(allocation.weights) == pytest.approx(1.0, abs=1e-9)
        assert all(weight >= 0.0 for weight in allocation.weights)
        assert allocation.n_observations == 12

    def test_repeat_run_produces_identical_weights(self, conn: sqlite3.Connection) -> None:
        first = _run_full_demo(conn)

        # Re-run alignment/selection against the SAME already-persisted
        # deals -- no new campaign/candidate/gate writes -- proving the
        # selector itself is deterministic end-to-end, not merely on a
        # hand-built matrix (test_selector.py already covers that in
        # isolation).
        series = []
        for campaign_id, candidate_id in (
            ("camp_portfolio_a", "cand_portfolio_a"),
            ("camp_portfolio_b", "cand_portfolio_b"),
            ("camp_portfolio_c", "cand_portfolio_c"),
        ):
            campaign = CampaignRepository(conn).get(campaign_id)
            oos = OOSResultRepository(conn).get(campaign.id)
            deals = DealRepository(conn).list_for_backtest(oos.backtest_id)
            series.append(build_return_series(candidate_id, deals))
        aligned = align_return_matrix(series, min_overlap=12)
        second = run_selector(aligned)

        assert first.weights == second.weights
        assert first.variance == second.variance


if __name__ == "__main__":
    # Manual, human-readable run of the same driver against a tmp SQLite
    # DB (task 6.5) -- `python -m backend.tests.test_portfolio_demo` or
    # `python backend/tests/test_portfolio_demo.py`.
    with tempfile.TemporaryDirectory() as tmp_dir:
        db_path = str(Path(tmp_dir) / "portfolio_demo.db")
        demo_conn = db.connect(db_path)
        try:
            demo_allocation = _run_full_demo(demo_conn)
        finally:
            # Windows holds an OS-level lock on the sqlite file for as
            # long as the connection is open -- close it explicitly
            # before `TemporaryDirectory.__exit__()` tries to delete it.
            demo_conn.close()

        print(f"Demo SQLite DB: {db_path}")
        print("Portfolio allocation (minimum-variance, skfolio MeanRisk/CLARABEL):")
        for asset_id, weight, contribution in zip(
            demo_allocation.asset_ids,
            demo_allocation.weights,
            demo_allocation.risk_contributions,
            strict=True,
        ):
            print(f"  {asset_id}: weight={weight:.4f} risk_contribution={contribution:.4f}")
        print(
            f"variance={demo_allocation.variance:.10f} "
            f"volatility={demo_allocation.volatility:.6f} "
            f"n_observations={demo_allocation.n_observations}"
        )
