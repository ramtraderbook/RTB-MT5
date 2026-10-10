"""End-to-end integration tests for `rtb.orchestrator`
(PR2, change `phase-9a-orchestrator-driver`).

Mirrors `test_campaign_integration.py`'s own established convention:
tester fakes and campaign/candidate setup helpers are DUPLICATED
locally rather than imported across test files, entirely against the
fake-tester DI seam (`TesterDeps`) -- no real MT5 terminal.

Covers the full `SMOKE_TEST_PASSED -> APPROVED_FOR_DEMO` chain driven
ENTIRELY by `run_candidate_pipeline()` (never hand-sequenced calls, the
way `test_campaign_integration.py::test_full_happy_path` drives it),
asserting the persisted evidence traces to REAL runner output and REAL
ingested deals, never fabricated inputs -- the load-bearing correctness
contribution spec `research-orchestrator-driver` exists to prove:
- `oos_results.backtest_id` / `monte_carlo_results.backtest_id` are
  non-null and equal to the SAME ingested OOS report's id.
- The persisted Monte-Carlo evidence's PnL series traces to
  `DealRepository.list_for_backtest(oos.backtest_id)` -- the
  candidate's own real ingested OOS deals.
- All 10 real-evidence transitions appear in the audit log, in order,
  produced entirely by the driver loop.
- A gate FAIL rejects the campaign/candidate without retry or override.
- A retryable tester-execution failure retries the SAME step and can
  still succeed; an exhausted retry returns `INCONCLUSIVE` with the
  candidate's persisted state UNCHANGED.
- Resuming a candidate already parked mid-chain (a process restart) is
  idempotent: the OOS report is not re-ingested (a re-`ingest_report()`
  call for the SAME report returns `created=False` with the SAME
  `backtest_id`), and the driver proceeds from where it left off.

Unprofiled funnel execution is intentionally unsupported: these legacy setup
scenarios assert its pre-dispatch compatibility refusal. Profile-bound
end-to-end execution belongs to `test_production_path_integration.py`.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from rtb.campaign import machine
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.optimization_gate import evaluate_optimization_gate
from rtb.campaign.robustness_config_store import canonical_config_json, canonical_monte_carlo_json
from rtb.campaign.sensitivity_gate import (
    persist_sensitivity_aggregate,
    sensitivity_criterion_from_config,
)
from rtb.campaign.states import CandidateState
from rtb.fidelity import ExecutionFidelityPolicy
from rtb.native_report import parse_report_bytes
from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.optimization.grid import generate_optimization_grid
from rtb.optimization.models import OptimizationPointResult, build_optimization_result
from rtb.optimization.objective import objective_from_config
from rtb.orchestrator.driver import (
    _emit_candidate_tracking,
    _TrackingAnomaly,
    run_candidate_pipeline,
)
from rtb.orchestrator.errors import InputBindingError, UnsupportedEntryStateError
from rtb.orchestrator.models import (
    CandidateArtifacts,
    OutcomeKind,
    PipelineConfigs,
    RetryPolicy,
    SmokeConfig,
    TrackingConfig,
)
from rtb.orchestrator.models import (
    TesterDeps as _TesterDeps,
)
from rtb.registry.loader import TerminalRegistry
from rtb.registry.models import Mode, TerminalConfig
from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.engine import run_monte_carlo
from rtb.robustness.input import derive_seed, extract_pnl_series
from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
from rtb.sensitivity.grid import generate_perturbation_grid
from rtb.sensitivity.models import (
    GridPointResult,
    build_sensitivity_result,
    canonical_point_inputs_json,
    sensitivity_stage,
)
from rtb.storage import db
from rtb.storage.campaigns import (
    ApprovedPackageRepository,
    Campaign,
    CampaignRepository,
    CampaignRobustnessConfigRepository,
    Candidate,
    CandidateBacktestRepository,
    CandidateRepository,
    MonteCarloResultRepository,
    OOSResultRepository,
    SensitivityResultRepository,
    TransitionLogRepository,
    WalkForwardResultRepository,
)
from rtb.storage.ingest import CandidateStageBinding, StrategyBinding, ingest_report, run_hash
from rtb.storage.oos_promotion import OOSPromotionPolicy
from rtb.storage.repositories import (
    BacktestRepository,
    DealRepository,
    Strategy,
    StrategyRepository,
)
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.tester.errors import BacktestError
from rtb.tester.guard import approve
from rtb.tester.professional_profile import symbol_contract_sha256
from rtb.tester.profile import TesterExecutionProfile
from rtb.tester.report import BacktestMetrics, BacktestReport
from rtb.tester.report import TesterDeal as _TesterDeal
from rtb.tester.tickdata import (
    CoverageChunk,
    CoverageWindow,
    DatasetWindow,
    EvaluationDatasetManifestV3,
    RealTickCoverage,
    canonical_evaluation_manifest_json,
)
from rtb.walkforward.config import WalkForwardConfig
from rtb.walkforward.professional import ProfessionalWalkForwardConfig, WalkForwardMode
from tests.funnel_test_support import (
    SyntheticFunnel,
    bind_profile,
    seed_causal_authority,
    synthetic_design_json,
)
from tests.test_backtest_snapshot import write_native_report

_DECLARED_TICK_SOURCE = Path(__file__).parent / "fixtures" / "tick_terminal"

_GENEROUS_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 10_000_000,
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

_PARAMS: dict[str, object] = {"period": 14}
_PARAMS_JSON = '{"period": 14}'
_CODE_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(
    conn: sqlite3.Connection,
    *,
    campaign_id: str,
    oos_promotion_policy: OOSPromotionPolicy | None = None,
) -> Campaign:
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
        execution_fidelity=ExecutionFidelityPolicy(),
        oos_promotion_policy=oos_promotion_policy,
    )


def _register_strategy(conn: sqlite3.Connection, *, strategy_id: str, magic: int) -> Strategy:
    return StrategyRepository(conn).register(
        strategy_id=strategy_id,
        version=1,
        magic_number=magic,
        symbol="EURUSD",
        timeframe="M15",
        created_at_utc="2020-01-01T00:00:00Z",
    )


def _make_candidate_at_smoke_test_passed(
    conn: sqlite3.Connection, *, campaign: Campaign, candidate_id: str, strategy: Strategy
) -> Candidate:
    from rtb.campaign.pipeline import generate_candidate

    candidate = generate_candidate(
        conn,
        campaign=campaign,
        usage=_SAFE_USAGE,
        candidate_id=candidate_id,
        params_json=_PARAMS_JSON,
        generation=1,
        parameter_count=1,
        complexity_score=1.0,
        created_at_utc="2020-01-02T00:00:00Z",
        lineage_strategy_id=strategy.strategy_id,
    )
    candidate = machine.transition(
        conn, campaign=campaign, candidate=candidate, target_state=CandidateState.GENERATED,
        now_utc="2020-01-03T00:00:00Z", usage=_SAFE_USAGE,
    )
    design_id = f"funnel-{candidate.id}"
    designs = StrategyDesignRepository(conn)
    designs.draft(
        campaign_id=campaign.id, design_id=design_id,
        design_json=synthetic_design_json(strategy_id=strategy.strategy_id),
        created_at_utc="2020-01-02T00:00:00Z", fingerprint=f"funnel-{candidate.id}",
    )
    designs.finalize_generated(
        design_id=design_id, candidate_id=candidate.id, code_sha256=_CODE_SHA256,
        finalized_at_utc="2020-01-02T00:00:00Z",
    )
    for target_state in (CandidateState.COMPILED, CandidateState.SMOKE_TEST_PASSED):
        candidate = machine.transition(
            conn, campaign=campaign, candidate=candidate, target_state=target_state,
            now_utc="2020-01-03T00:00:00Z", usage=_SAFE_USAGE,
        )
    return candidate


def _now_fn_factory(start: str = "2020-03-01T00:00:00Z"):
    base = datetime.fromisoformat(start.replace("Z", "+00:00"))
    counter = {"n": 0}

    def _now() -> str:
        counter["n"] += 1
        return (base + timedelta(seconds=counter["n"])).strftime("%Y-%m-%dT%H:%M:%SZ")

    return _now


def _approved_target():
    terminal = TerminalConfig(
        id="research_01", path="C:/MT5/Research-01/terminal64.exe", mode=Mode.RESEARCH,
        installed=True,
    )
    registry = TerminalRegistry([terminal])
    return approve(registry, "research_01")


def _artifacts() -> CandidateArtifacts:
    return CandidateArtifacts(
        ex5_path=Path(__file__), symbol="EURUSD", period="M15", code_sha256=_CODE_SHA256
    )


def _configs(*, walk_forward: WalkForwardConfig | None = None) -> PipelineConfigs:
    return PipelineConfigs(
        walk_forward=walk_forward or WalkForwardConfig(),
        sensitivity=SensitivityConfig(
            perturbations=(ParameterPerturbation(name="period", step=1, n_steps=2),)
        ),
        monte_carlo=MonteCarloConfig(n_simulations=100, seed=None),
        optimization=OptimizationConfig(
            axes=(OptimizationAxis(name="period", step=1, n_steps=1),),
            promotion_shortlist_k=2,
        ),
        smoke=SmokeConfig(window_days=30),
        true_walk_forward=ProfessionalWalkForwardConfig(
            WalkForwardMode.ANCHORED, 1, 20, 5, 5, max_fold_profit_share=1.0
        ),
        execution_fidelity=ExecutionFidelityPolicy(),
    )


_OPTIMIZATION_GRID_SIZE = 3
"""The number of grid points `_configs()`'s own `optimization` axis
generates (`2*n_steps+1 = 3`, change `phase-9b-candidate-
optimization`)."""


def _optimization_probe_report(n_trades: int = 40) -> BacktestReport:
    """A profitable report with a small POSITIVE drawdown -- used ONLY
    for the optimization grid's own per-point dispatch (change
    `phase-9b-candidate-optimization`): the default MAR-like objective
    is non-selectable for `max_drawdown <= 0`, and a positive drawdown
    here would otherwise false-reject the downstream Monte-Carlo gate's
    `real_max_drawdown <= dd_p90` check (every deal here is profitable,
    so the simulated `dd_p90` is always 0) -- kept SEPARATE from
    `_make_profitable_report()` for exactly that reason."""
    return _make_profitable_report(n_trades=n_trades, max_drawdown=10.0)


def _make_economic_report(
    trade_nets: tuple[float, ...],
    *,
    max_drawdown: float = 10.0,
    headline_net_profit: float | None = None,
) -> BacktestReport:
    """Build controlled paired-deal evidence with an optional headline override.

    The override exists only for the defensive classification regression: it
    proves that a signed, selectable Model4 headline cannot bypass the stricter
    paired-trade expectancy check when those two evidence views disagree.
    """
    deals: list[_TesterDeal] = []
    balance = 10_000.0
    base_time = datetime(2020, 1, 1)
    for index, net in enumerate(trade_nets):
        entry_ticket = 2 * index + 1
        exit_ticket = entry_ticket + 1
        deals.append(_TesterDeal(
            time=base_time + timedelta(hours=2 * index), deal=entry_ticket, symbol="EURUSD",
            type="buy", direction="in", volume=1.0, price=1.1000, order=entry_ticket,
            commission=0.0, swap=0.0, profit=0.0, balance=balance, comment="",
        ))
        balance += net
        deals.append(_TesterDeal(
            time=base_time + timedelta(hours=2 * index + 1), deal=exit_ticket, symbol="EURUSD",
            type="sell", direction="out", volume=1.0, price=1.1025, order=exit_ticket,
            commission=0.0, swap=0.0, profit=net, balance=balance, comment="",
        ))
    paired_net_profit = sum(trade_nets)
    net_profit = paired_net_profit if headline_net_profit is None else headline_net_profit
    gross_profit = sum(net for net in trade_nets if net > 0)
    gross_loss = sum(net for net in trade_nets if net < 0)
    if headline_net_profit is not None:
        gross_profit = max(headline_net_profit, 1.0)
        gross_loss = 0.0
    return BacktestReport(
        metrics=BacktestMetrics(
            total_net_profit=net_profit, gross_profit=gross_profit, gross_loss=gross_loss,
            profit_factor=gross_profit / abs(gross_loss) if gross_loss else 999.0,
            expected_payoff=net_profit / len(trade_nets), total_trades=len(trade_nets),
            max_drawdown=max_drawdown, max_drawdown_percent=0.1,
        ),
        deals=tuple(deals),
    )


def _make_profitable_report(n_trades: int = 40, max_drawdown: float = 0.0) -> BacktestReport:
    """40 round-turn trades, +25.0 net profit each, zero drawdown by
    default -- passes every default robustness criterion deterministically."""
    deals: list[_TesterDeal] = []
    ticket = 1
    base_time = datetime(2020, 1, 1)
    for i in range(n_trades):
        deals.append(
            _TesterDeal(
                time=base_time + timedelta(hours=2 * i), deal=ticket, symbol="EURUSD",
                type="buy", direction="in", volume=1.0, price=1.1000, order=ticket,
                commission=0.0, swap=0.0, profit=0.0, balance=10000.0, comment="",
            )
        )
        ticket += 1
        deals.append(
            _TesterDeal(
                time=base_time + timedelta(hours=2 * i + 1), deal=ticket, symbol="EURUSD",
                type="sell", direction="out", volume=1.0, price=1.1025, order=ticket,
                commission=0.0, swap=0.0, profit=25.0, balance=10000.0 + 25.0 * (i + 1),
                comment="",
            )
        )
        ticket += 1
    metrics = BacktestMetrics(
        total_net_profit=25.0 * n_trades, gross_profit=25.0 * n_trades, gross_loss=0.0,
        profit_factor=999.0, expected_payoff=25.0, total_trades=n_trades,
        max_drawdown=max_drawdown, max_drawdown_percent=0.1 if max_drawdown else 0.0,
    )
    return BacktestReport(metrics=metrics, deals=tuple(deals))


class FakeTester:
    """Fakes `run_backtest_fn`/`parse_report_fn` at the `TesterDeps`
    seam -- the SAME fake-tester DI contract every real runner
    (`run_walk_forward`/`run_sensitivity`) already accepts. `script` is
    consumed one entry per call, in order; once exhausted, the LAST
    entry repeats forever."""

    def __init__(self, script: list[BacktestReport | BaseException]) -> None:
        self._script = list(script)
        self.calls: list[SimpleNamespace] = []

    def _entry_for(self, call_number: int) -> BacktestReport | BaseException:
        return self._script[min(call_number, len(self._script) - 1)]

    def run_backtest_fn(
        self, approved, ex5_path, *, symbol, period, from_date, to_date, inputs=None, cwd=None,
        **kwargs,
    ) -> Path:
        call_number = len(self.calls)
        self.calls.append(
            SimpleNamespace(
                symbol=symbol, period=period, from_date=from_date, to_date=to_date,
                inputs=dict(inputs or {}), cwd=cwd,
            )
        )
        entry = self._entry_for(call_number)
        if isinstance(entry, BaseException):
            raise entry
        # A REAL file with a FAITHFUL rendering of the scripted report: the retained
        # extension refuses a run whose bytes do not parse to the report ingested.
        return write_native_report(entry, f"fake-report-{call_number}.htm")

    def parse_report_fn(self, path: Path) -> BacktestReport:
        return parse_report_bytes(Path(path).read_bytes())

    def deps(self) -> _TesterDeps:
        return _TesterDeps(
            run_backtest_fn=self.run_backtest_fn, parse_report_fn=self.parse_report_fn
        )


def _run(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    strategy: Strategy,
    deps: _TesterDeps,
    artifacts: CandidateArtifacts | None = None,
    configs: PipelineConfigs | None = None,
    retry_policy: RetryPolicy | None = None,
    tracking: TrackingConfig | None = None,
    oos_spend_confirmed: bool = True,
):
    return run_candidate_pipeline(
        conn,
        approved=_approved_target(),
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        artifacts=artifacts or _artifacts(),
        configs=configs or _configs(),
        usage=_SAFE_USAGE,
        now_fn=_now_fn_factory(),
        tick_pin_terminal_dir=_DECLARED_TICK_SOURCE,
        deps=deps,
        retry_policy=retry_policy or RetryPolicy(),
        tracking=tracking,
        oos_spend_confirmed=oos_spend_confirmed,
    )


def _bind_professional_profile(
    conn: sqlite3.Connection, campaign: Campaign, configs: PipelineConfigs
) -> TesterExecutionProfile:
    from rtb.orchestrator.driver import required_evaluation_windows

    windows = required_evaluation_windows(campaign, configs)
    contract_sha256 = symbol_contract_sha256(
        name="EURUSD", digits=5, point=0.00001, trade_contract_size=100_000.0,
        volume_min=0.01, volume_max=100.0, volume_step=0.01, trade_stops_level=0,
        trade_freeze_level=0,
    )
    manifest = EvaluationDatasetManifestV3(
        3, "research_01", 5370, 4, "eurusd", contract_sha256, "M15",
        tuple(DatasetWindow(start, end, 1, "a" * 64) for start, end in windows),
        RealTickCoverage(1, tuple(
            CoverageWindow(start, end, 1, 1, (), (
                CoverageChunk(start, end, 1, 1, 1, "a" * 64),
            )) for start, end in windows
        )),
    )
    snapshot = canonical_evaluation_manifest_json(manifest)
    profile = TesterExecutionProfile(
        1, 4, 10_000.0, "USD", 100, "research_01", 5370, "local", "Broker", "Demo",
        "hedging", "EURUSD", "", 5, 0.00001, 100_000.0, 0.01, 100.0, 0.01, 0, 0,
        10.0, 0.0, 0.0, 0.0, 0.0, ("mon-fri:00:00-23:59",), "UTC", snapshot,
        hashlib.sha256(snapshot.encode()).hexdigest(),
    )
    bind_profile(conn, campaign_id=campaign.id, profile=profile)
    return profile


def _authenticated_deps(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    artifacts: CandidateArtifacts,
    configs: PipelineConfigs,
    base: _TesterDeps,
    report: BacktestReport,
) -> tuple[_TesterDeps, SyntheticFunnel]:
    profile = _bind_professional_profile(conn, campaign, configs)
    assert configs.execution_fidelity is not None
    from rtb.storage.funnel import ExecutionFidelityRepository
    from rtb.storage.generation_attempts import GenerationAttemptRepository

    ExecutionFidelityRepository(conn).pin(
        campaign_id=campaign.id, policy=configs.execution_fidelity,
        recorded_at_utc="2020-01-04T00:00:00Z",
    )
    seed_causal_authority(
        conn, campaign_id=campaign.id, candidate=candidate, artifacts=artifacts, profile=profile
    )
    design_id = f"funnel-{candidate.id}"
    generations = GenerationAttemptRepository(conn)
    attempt = generations.allocate(
        design_id=design_id, candidate_key=candidate.candidate_id,
        generation_input_sha256="d" * 64, recorded_at_utc="2020-01-04T00:00:00Z",
    )
    seed = generations.append_seed(
        attempt_id=attempt.attempt_id, source_text="synthetic source", plan_json="{}",
        recorded_at_utc="2020-01-04T00:00:00Z",
    )
    generations.append_code_authority(
        attempt_id=attempt.attempt_id, seed_sha256=seed.seed_sha256,
        ex5_sha256=artifacts.code_sha256, recorded_at_utc="2020-01-04T00:00:00Z",
    )
    generations.finish_success(
        attempt_id=attempt.attempt_id, ex5_path=artifacts.ex5_path,
        recorded_at_utc="2020-01-04T00:00:00Z",
    )
    generations.select_success(
        candidate_key=candidate.candidate_id, attempt_id=attempt.attempt_id,
        recorded_at_utc="2020-01-04T00:00:00Z",
    )
    funnel = SyntheticFunnel(profile, report)
    return funnel.deps(base), funnel


def _authenticated_run(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    strategy: Strategy,
    fake: FakeTester,
    report: BacktestReport | None = None,
    retry_policy: RetryPolicy | None = None,
    tracking: TrackingConfig | None = None,
    oos_spend_confirmed: bool = True,
    configs: PipelineConfigs | None = None,
) -> tuple[object, SyntheticFunnel]:
    configs = configs or _configs()
    artifacts = dataclasses.replace(_artifacts(), design_id=f"funnel-{candidate.id}")
    deps, funnel = _authenticated_deps(
        conn, campaign=campaign, candidate=candidate, artifacts=artifacts, configs=configs,
        base=fake.deps(), report=report or _optimization_probe_report(),
    )
    return (
        _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=deps,
            artifacts=artifacts, configs=configs, retry_policy=retry_policy, tracking=tracking,
            oos_spend_confirmed=oos_spend_confirmed,
        ),
        funnel,
    )


def _assert_unprofiled_funnel_refused(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    strategy: Strategy,
    fake: FakeTester,
    **kwargs: object,
) -> None:
    """The profile gate rejects before any legacy fake-tester dispatch."""
    before_candidate = CandidateRepository(conn).get(candidate.candidate_id)
    before_oos = OOSResultRepository(conn).get(campaign.id)
    before_transitions = TransitionLogRepository(conn).list_for_campaign(campaign.id)

    with pytest.raises(
        InputBindingError,
        match="professional campaign profile before tester dispatch",
    ):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            deps=fake.deps(),
            **kwargs,
        )

    assert fake.calls == []
    assert CandidateRepository(conn).get(candidate.candidate_id) == before_candidate
    assert OOSResultRepository(conn).get(campaign.id) == before_oos
    assert TransitionLogRepository(conn).list_for_campaign(campaign.id) == before_transitions


class _RecordingLogger:
    """A fake `log_candidate_run_fn` (feat: orchestrator-tracking-wiring)
    -- records every keyword payload the driver hands it, with ZERO
    `mlflow` dependency, so a test can assert exactly which persisted
    records the driver passed. Optionally raises to exercise the
    fail-open guard (decision D1)."""

    def __init__(self, *, raises: BaseException | None = None) -> None:
        self.calls: list[dict[str, object]] = []
        self._raises = raises

    def __call__(self, **kwargs: object) -> str:
        self.calls.append(dict(kwargs))
        if self._raises is not None:
            raise self._raises
        return "fake-run-id"


def _happy_fake() -> FakeTester:
    """The SAME happy-path tester script the full-chain test uses -- IS
    report, the 3-point optimization grid, then the DISTINGUISHABLE OOS
    report repeated forever -- drives a candidate to APPROVED_FOR_DEMO."""
    return FakeTester(
        [_make_profitable_report(n_trades=40)]
        + [_optimization_probe_report()] * _OPTIMIZATION_GRID_SIZE
        + [_make_profitable_report(n_trades=55)]
    )


class TestAuthenticatedSuccessfulFlows:
    """Successful funnel coverage uses real persisted Model1/Model4 contracts."""

    def test_full_chain_persists_evidence_and_dispatches_models(  # noqa: E501
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_authenticated_happy")
        strategy = _register_strategy(conn, strategy_id="strat_authenticated_happy", magic=930101)
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign, candidate_id="cand_authenticated_happy", strategy=strategy
        )
        is_report = _make_profitable_report(n_trades=40)
        oos_report = _make_profitable_report(n_trades=55, max_drawdown=10.0)
        # Named so the ACTUAL dispatch record stays inspectable below: the persisted
        # initial-IS context is checked against what this fake was really asked to run.
        is_tester = FakeTester([is_report])
        outcome, funnel = _authenticated_run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy,
            fake=is_tester, report=oos_report,
        )

        assert outcome.kind is OutcomeKind.APPROVED
        assert outcome.final_state == CandidateState.APPROVED_FOR_DEMO.value
        selected_id = CandidateBacktestRepository(conn).get(candidate.id, "winner-revalidation")
        assert selected_id is not None, "selected evidence must survive disabled promotion"
        from rtb.storage.final_results_report import get_report_detail, list_report_catalogue
        projected = get_report_detail(conn, candidate.candidate_id)
        assert projected is not None
        assert projected["selected_model4_is"]["backtest_id"] == selected_id
        assert (projected["selected_model4_is"]["metrics"]["total_trades"]
                == oos_report.metrics.total_trades)
        assert projected["selected_model4_is"]["balance"]["available"] is True
        catalogue = list_report_catalogue(
            conn, verdict=None, symbol=None, timeframe=None, campaign_id=None,
            search=None, limit=25, offset=0,
        )
        assert candidate.candidate_id in {row["candidate_id"] for row in catalogue["items"]}
        from fastapi.testclient import TestClient

        from rtb.api.app import create_app
        from rtb.api.deps import ApiSettings
        database = tmp_path / "native-retention.db"
        with sqlite3.connect(database) as snapshot:
            conn.backup(snapshot)
        app = create_app(ApiSettings(db_path=database, registry_path=tmp_path / "terminals.yaml"))
        client = TestClient(app, base_url="http://127.0.0.1")
        items = client.get("/final-results-report").json()["items"]
        item = next(row for row in items if row["candidate_id"] == candidate.candidate_id)
        source_id = item["source"]["id"]
        response = client.get(f"/final-results-report/sources/{source_id}/{candidate.candidate_id}")
        assert response.status_code == 200
        assert response.json()["selected_model4_is"]["backtest_id"] == selected_id
        assert [call.model for call in funnel.calls].count(1) == _OPTIMIZATION_GRID_SIZE
        assert [call.model for call in funnel.calls].count(4) == 2
        assert {call.stage for call in funnel.calls if call.model == 4} == {
            "winner-revalidation", "final-oos"
        }

        oos = OOSResultRepository(conn).get(campaign.id)
        mc = MonteCarloResultRepository(conn).get(candidate.id)
        assert oos is not None and mc is not None
        assert oos.backtest_id is not None
        assert mc.backtest_id is not None
        assert oos.backtest_id == outcome.oos_backtest_id
        assert mc.backtest_id == CandidateBacktestRepository(conn).get(
            candidate.id, sensitivity_stage(0)
        )
        binding = StrategyBinding(
            strategy_id=strategy.strategy_id, version=strategy.version,
            magic_number=strategy.magic_number, symbol="EURUSD", timeframe="M15",
        )
        from rtb.orchestrator.driver import _selected_revalidation_backtest_id
        selected_parameters = conn.execute(
            "SELECT selected_parameters_json FROM funnel_calibration_results WHERE candidate_id=?",
            (candidate.id,),
        ).fetchone()[0]
        replay = _selected_revalidation_backtest_id(
            conn, candidate=candidate, binding=binding,
            selected_parameters_json=selected_parameters,
            now_fn=lambda: "2024-03-01T00:00:00Z", require_report=False,
        )
        assert replay[0] == selected_id
        assert conn.execute(
            "SELECT COUNT(*) FROM candidate_backtests WHERE candidate_id=? "
            "AND stage='winner-revalidation'", (candidate.id,),
        ).fetchone()[0] == 1
        # THE INITIAL IN-SAMPLE RUN IS RE-READ FROM ITS COMMITTED CANDIDATE STAGE,
        # never re-derived from a bare `run_hash(report, binding)`. The drive binds this
        # stage with its effective inputs and evaluation window, and `run_hash` folds
        # exactly that context into the identity (`ingest.py` execution_context), so a
        # bare hash is the digest of a DIFFERENT document -- a key that never existed.
        # The retained candidate-stage row is the oracle for the canonical contextual
        # identity, and its distinctness from the selected revalidation and the OOS
        # look is what the assertions below protect.
        committed_initial_is = conn.execute(
            "SELECT backtest_id, recorded_at_utc, inputs_json, evaluation_from_utc, "
            "evaluation_to_utc FROM candidate_backtests "
            "WHERE candidate_id = ? AND stage = 'in-sample'",
            (candidate.id,),
        ).fetchone()
        assert committed_initial_is is not None, (
            "the initial in-sample run was never bound to its candidate stage"
        )
        # INDEPENDENT CONTEXT CHECK, ahead of the identity check below. The persisted
        # context is compared against what the tester was ACTUALLY asked to run
        # (`fake.calls[0]` is this drive's full in-sample dispatch) and against the
        # canonical window derivation -- never against itself, or the row would simply
        # certify whatever it happens to hold. `candidate.params_json` is deliberately
        # not consulted: after optimization it holds the SELECTED cell, not the inputs
        # this in-sample dispatch was made with.
        from rtb.orchestrator.driver import _in_sample_upper_bound

        initial_is_call = is_tester.calls[0]
        assert json.loads(committed_initial_is[2]) == initial_is_call.inputs == _PARAMS
        assert committed_initial_is[3] == campaign.train_start_utc
        assert committed_initial_is[4] == initial_is_call.to_date.isoformat()
        assert committed_initial_is[4] == _in_sample_upper_bound(campaign).isoformat()
        assert initial_is_call.from_date.isoformat() == campaign.train_start_utc[:10]
        is_backtest = BacktestRepository(conn).get(committed_initial_is[0])
        assert is_backtest is not None
        # The identity is re-derived from those INDEPENDENT values, not read back from
        # the row under test: effective inputs + window actually dispatched must
        # reproduce the retained run hash.
        independently_derived_stage = CandidateStageBinding(
            candidate_id=candidate.id,
            stage="in-sample",
            recorded_at_utc=committed_initial_is[1],
            inputs_json=json.dumps(
                initial_is_call.inputs, sort_keys=True, separators=(",", ":")
            ),
            evaluation_from_utc=campaign.train_start_utc,
            evaluation_to_utc=_in_sample_upper_bound(campaign).isoformat(),
        )
        assert run_hash(is_report, binding, independently_derived_stage) == is_backtest.run_hash, (
            "the dispatched inputs and window must reproduce the retained identity"
        )
        initial_is_stage = CandidateStageBinding(
            candidate_id=candidate.id,
            stage="in-sample",
            recorded_at_utc=committed_initial_is[1],
            inputs_json=committed_initial_is[2],
            evaluation_from_utc=committed_initial_is[3],
            evaluation_to_utc=committed_initial_is[4],
        )
        assert is_backtest.run_hash == run_hash(is_report, binding, initial_is_stage), (
            "the retained initial-IS row must restate its canonical contextual identity"
        )
        assert is_backtest.run_hash != run_hash(is_report, binding), (
            "the context-free hash is not this run's identity"
        )
        assert oos.backtest_id != is_backtest.id
        real_deals = DealRepository(conn).list_for_backtest(mc.backtest_id)
        assert len(real_deals) == 80
        mc_config = MonteCarloConfig(
            n_simulations=100, seed=derive_seed(campaign.campaign_id, candidate.candidate_id)
        )
        recomputed = run_monte_carlo(extract_pnl_series(real_deals, mc_config), mc_config)
        assert recomputed.to_json() == mc.result_json
        assert ApprovedPackageRepository(conn).get(candidate.id) is not None
        transitions = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert [row.to_state for row in transitions] == [
            "GENERATED", "COMPILED", "SMOKE_TEST_PASSED", "BACKTESTED", "OPTIMIZED",
            "OUT_OF_SAMPLE_PASSED", "WALK_FORWARD_PASSED", "SENSITIVITY_PASSED",
            "MONTE_CARLO_PASSED", "APPROVED_FOR_DEMO",
        ]

    def test_non_positive_selected_model4_report_is_economic_rejection(
        self, conn: sqlite3.Connection
    ) -> None:
        policy = OOSPromotionPolicy.calibrated_defaults()
        campaign = _make_campaign(
            conn,
            campaign_id="camp_authenticated_selected_negative",
            oos_promotion_policy=policy,
        )
        strategy = _register_strategy(
            conn, strategy_id="strat_authenticated_selected_negative", magic=930109
        )
        candidate = _make_candidate_at_smoke_test_passed(
            conn,
            campaign=campaign,
            candidate_id="cand_authenticated_selected_negative",
            strategy=strategy,
        )
        outcome, funnel = _authenticated_run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            fake=FakeTester([_make_profitable_report()]),
            report=_make_economic_report(
                (-1.0,) * 40, headline_net_profit=20.0
            ),
            configs=dataclasses.replace(
                _configs(), oos_promotion_policy=policy
            ),
        )

        assert outcome.kind is OutcomeKind.REJECTED_BY_GATE
        assert outcome.final_state == CandidateState.CANDIDATE_REJECTED.value
        assert [call.model for call in funnel.calls] == [1, 1, 1, 4]
        assert {call.stage for call in funnel.calls if call.model == 4} == {
            "winner-revalidation"
        }
        assert OOSResultRepository(conn).get(campaign.id) is None
        assert conn.execute("SELECT COUNT(*) FROM final_oos_owners").fetchone()[0] == 0
        selected_backtest_id = CandidateBacktestRepository(conn).get(
            candidate.id, "winner-revalidation"
        )
        assert selected_backtest_id is not None
        paired = DealRepository(conn).list_for_backtest(selected_backtest_id)
        assert sum(deal.profit + deal.commission + deal.swap for deal in paired) == -40.0

    def test_tracking_is_persisted_and_fail_open(
        self, conn: sqlite3.Connection, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_authenticated_tracking")
        strategy = _register_strategy(
            conn, strategy_id="strat_authenticated_tracking", magic=930102
        )
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign, candidate_id="cand_authenticated_tracking", strategy=strategy
        )
        logger = _RecordingLogger()
        outcome, _ = _authenticated_run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy,
            fake=FakeTester([_make_profitable_report()]),
            tracking=TrackingConfig(
                tracking_root=tmp_path, log_candidate_run_fn=logger
            ),
        )
        assert outcome.kind is OutcomeKind.APPROVED
        assert len(logger.calls) == 1
        call = logger.calls[0]
        oos = OOSResultRepository(conn).get(campaign.id)
        assert oos is not None
        assert call["backtest_run_hash"] == BacktestRepository(conn).get(oos.backtest_id).run_hash
        assert call["walk_forward"] == WalkForwardResultRepository(conn).get(candidate.id)
        assert call["sensitivity"] == SensitivityResultRepository(conn).get(candidate.id)
        assert call["monte_carlo"] == MonteCarloResultRepository(conn).get(candidate.id)

    def test_tracking_failure_is_fail_open(
        self, conn: sqlite3.Connection, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_authenticated_tracking_fail_open")
        strategy = _register_strategy(
            conn, strategy_id="strat_authenticated_tracking_fail_open", magic=930103
        )
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign,
            candidate_id="cand_authenticated_tracking_fail_open", strategy=strategy
        )
        failing_logger = _RecordingLogger(raises=RuntimeError("mlflow store exploded"))
        with caplog.at_level(logging.WARNING, logger="rtb.orchestrator.driver"):
            outcome, _ = _authenticated_run(
                conn, campaign=campaign, candidate=candidate, strategy=strategy,
                fake=FakeTester([_make_profitable_report()]),
                tracking=TrackingConfig(
                    tracking_root=tmp_path, log_candidate_run_fn=failing_logger
                ),
            )
        assert len(failing_logger.calls) == 1
        assert outcome.kind is OutcomeKind.APPROVED
        assert CandidateRepository(conn).get(candidate.candidate_id).state == (
            CandidateState.APPROVED_FOR_DEMO.value
        )
        assert ApprovedPackageRepository(conn).get(candidate.id) is not None
        assert any("tracking failed" in record.getMessage() for record in caplog.records)

    def test_transient_in_sample_retry_reuses_native_bounded_policy(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_authenticated_retry")
        strategy = _register_strategy(
            conn, strategy_id="strat_authenticated_retry", magic=930106
        )
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign, candidate_id="cand_authenticated_retry", strategy=strategy
        )
        fake = FakeTester([BacktestError("transient tester failure"), _make_profitable_report()])
        outcome, funnel = _authenticated_run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, fake=fake,
            retry_policy=RetryPolicy(max_attempts=2),
        )
        assert outcome.kind is OutcomeKind.APPROVED
        assert len(fake.calls) == 12
        assert fake.calls[0].inputs == _PARAMS
        assert fake.calls[1].inputs == _PARAMS
        assert [call.model for call in funnel.calls] == [1, 1, 1, 4, 4]
        assert OOSResultRepository(conn).get(campaign.id) is not None

    def test_persisted_oos_resume_does_not_repeat_model4_oos(
        self, conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import rtb.orchestrator.driver as driver

        campaign = _make_campaign(conn, campaign_id="camp_authenticated_resume")
        strategy = _register_strategy(
            conn, strategy_id="strat_authenticated_resume", magic=930107
        )
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign, candidate_id="cand_authenticated_resume", strategy=strategy
        )
        configs = _configs()
        artifacts = dataclasses.replace(_artifacts(), design_id=f"funnel-{candidate.id}")
        deps, funnel = _authenticated_deps(
            conn, campaign=campaign, candidate=candidate, artifacts=artifacts, configs=configs,
            base=FakeTester([_make_profitable_report()]).deps(),
            report=_optimization_probe_report(),
        )
        original = driver._step_out_of_sample_passed
        calls = {"count": 0}

        def stop_after_committed_oos(*args: object, **kwargs: object) -> object:
            calls["count"] += 1
            if calls["count"] == 1:
                raise BacktestError("controlled resume boundary")
            return original(*args, **kwargs)

        monkeypatch.setattr(driver, "_step_out_of_sample_passed", stop_after_committed_oos)
        stopped = _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=deps,
            artifacts=artifacts, configs=configs, retry_policy=RetryPolicy(max_attempts=1),
        )
        assert stopped.kind is OutcomeKind.INCONCLUSIVE
        assert stopped.attempts == 1
        assert CandidateRepository(conn).get(candidate.candidate_id).state == (
            CandidateState.OUT_OF_SAMPLE_PASSED.value
        )
        oos = OOSResultRepository(conn).get(campaign.id)
        assert oos is not None
        first_oos_id = oos.backtest_id
        assert [call.model for call in funnel.calls] == [1, 1, 1, 4, 4]

        resumed = _run(
            conn, campaign=campaign,
            candidate=CandidateRepository(conn).get(candidate.candidate_id), strategy=strategy,
            deps=deps, artifacts=artifacts, configs=configs,
        )
        assert resumed.kind is OutcomeKind.APPROVED
        assert OOSResultRepository(conn).get(campaign.id).backtest_id == first_oos_id
        assert [call.model for call in funnel.calls] == [1, 1, 1, 4, 4]
        assert conn.execute(
            "SELECT COUNT(*) FROM candidate_backtests "
            "WHERE candidate_id=? AND stage='out-of-sample'",
            (candidate.id,),
        ).fetchone()[0] == 1

    def test_terminal_replay_is_idempotent_without_dispatch(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_authenticated_idempotent")
        strategy = _register_strategy(
            conn, strategy_id="strat_authenticated_idempotent", magic=930104
        )
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign, candidate_id="cand_authenticated_idempotent", strategy=strategy
        )
        outcome, _ = _authenticated_run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy,
            fake=FakeTester([_make_profitable_report()]),
        )
        assert outcome.kind is OutcomeKind.APPROVED
        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        fake = FakeTester([_make_profitable_report()])
        with pytest.raises(UnsupportedEntryStateError):
            _run(
                conn, campaign=campaign, candidate=reloaded, strategy=strategy, deps=fake.deps(),
                configs=_configs(),
            )
        assert fake.calls == []

    def test_model1_selection_failure_rejects_before_model4(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_authenticated_gate_failure")
        strategy = _register_strategy(
            conn, strategy_id="strat_authenticated_gate_failure", magic=930105
        )
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign,
            candidate_id="cand_authenticated_gate_failure", strategy=strategy
        )
        loss_report = BacktestReport(
            metrics=BacktestMetrics(
                total_net_profit=-100.0, gross_profit=0.0, gross_loss=-100.0, profit_factor=0.0,
                expected_payoff=-10.0, total_trades=15, max_drawdown=100.0,
                max_drawdown_percent=1.0,
            ),
            deals=(),
        )
        outcome, funnel = _authenticated_run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy,
            fake=FakeTester([_make_profitable_report()]), report=loss_report,
        )
        assert outcome.kind is OutcomeKind.REJECTED_BY_GATE
        assert outcome.final_state == CandidateState.CANDIDATE_REJECTED.value
        assert [call.model for call in funnel.calls].count(1) == _OPTIMIZATION_GRID_SIZE
        assert [call.model for call in funnel.calls].count(4) == 2
        assert OOSResultRepository(conn).get(campaign.id) is None


class TestUnprofiledTrackingScenarios:
    """Legacy tracking setups must stop at the profile compatibility gate."""

    def test_tracking_configured_is_refused_before_dispatch(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_track_on")
        strategy = _register_strategy(conn, strategy_id="strat_track_on", magic=940001)
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign, candidate_id="cand_track_on", strategy=strategy
        )
        logger = _RecordingLogger()
        fake = _happy_fake()

        _assert_unprofiled_funnel_refused(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, fake=fake,
            tracking=TrackingConfig(tracking_root=tmp_path, log_candidate_run_fn=logger),
        )
        assert logger.calls == []
    def test_logger_that_raises_is_never_called_before_profile_refusal(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_track_boom")
        strategy = _register_strategy(conn, strategy_id="strat_track_boom", magic=940002)
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign, candidate_id="cand_track_boom", strategy=strategy
        )
        logger = _RecordingLogger(raises=RuntimeError("mlflow store exploded"))
        fake = _happy_fake()

        _assert_unprofiled_funnel_refused(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, fake=fake,
            tracking=TrackingConfig(tracking_root=tmp_path, log_candidate_run_fn=logger),
        )
        assert logger.calls == []
    def test_tracking_off_is_refused_before_dispatch(
        self, conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import rtb.tracking.logger as tracking_logger

        def _boom(**_kwargs: object) -> str:
            raise AssertionError("the real log_candidate_run must not be called")

        monkeypatch.setattr(tracking_logger, "log_candidate_run", _boom)
        campaign = _make_campaign(conn, campaign_id="camp_track_off")
        strategy = _register_strategy(conn, strategy_id="strat_track_off", magic=940003)
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign, candidate_id="cand_track_off", strategy=strategy
        )

        _assert_unprofiled_funnel_refused(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, fake=_happy_fake()
        )
    def test_dangling_tracking_observer_keeps_its_lower_level_assertion(
        self, conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_track_dangle")
        strategy = _register_strategy(conn, strategy_id="strat_track_dangle", magic=940004)
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign, candidate_id="cand_track_dangle", strategy=strategy
        )
        _assert_unprofiled_funnel_refused(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, fake=_happy_fake()
        )

        # This lower-level observer does not cross the execution barrier.
        monkeypatch.setattr(
            OOSResultRepository,
            "get",
            lambda _self, _campaign_id: SimpleNamespace(candidate_id=candidate.id, backtest_id=1),
        )

        def _raise_key_error(self: BacktestRepository, backtest_id: int) -> object:
            raise KeyError(backtest_id)

        monkeypatch.setattr(BacktestRepository, "get", _raise_key_error)
        with pytest.raises(_TrackingAnomaly, match="resolves to no backtests row"):
            _emit_candidate_tracking(
                conn,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                code_sha256="b" * 64,
                tracking=TrackingConfig(
                    tracking_root=tmp_path, log_candidate_run_fn=_RecordingLogger()
                ),
            )

class TestUnprofiledFunnelCompatibility:
    """Legacy funnel scenarios fail before dispatch without a profile."""

    def test_happy_path_setup_is_refused_before_dispatch(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_e2e_happy")
        strategy = _register_strategy(conn, strategy_id="strat_e2e_happy", magic=930001)
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign, candidate_id="cand_e2e_happy", strategy=strategy
        )
        fake = _happy_fake()

        _assert_unprofiled_funnel_refused(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, fake=fake
        )

class TestUnprofiledGateFailureCompatibility:
    """A gate-failure setup cannot reach a gate without a profile."""

    def test_gate_failure_setup_is_refused_before_dispatch(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_e2e_gatefail")
        strategy = _register_strategy(conn, strategy_id="strat_e2e_gatefail", magic=930002)
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign, candidate_id="cand_e2e_gatefail", strategy=strategy
        )
        fake = FakeTester([_make_profitable_report(), _make_profitable_report(n_trades=15)])

        _assert_unprofiled_funnel_refused(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, fake=fake
        )

class TestUnprofiledRetryCompatibility:
    """Retry setups cannot dispatch before the profile compatibility gate."""

    def test_retryable_setup_is_refused_before_dispatch(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_e2e_retry_ok")
        strategy = _register_strategy(conn, strategy_id="strat_e2e_retry_ok", magic=930003)
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign, candidate_id="cand_e2e_retry_ok", strategy=strategy
        )
        fake = FakeTester([BacktestError("transient tester failure")])

        _assert_unprofiled_funnel_refused(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, fake=fake,
            retry_policy=RetryPolicy(max_attempts=2),
        )
    def test_exhausted_retry_setup_is_refused_before_dispatch(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_e2e_retry_exhausted")
        strategy = _register_strategy(conn, strategy_id="strat_e2e_retry_exhausted", magic=930004)
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign, candidate_id="cand_e2e_retry_exhausted", strategy=strategy
        )
        fake = FakeTester([BacktestError("persistent tester failure")])

        _assert_unprofiled_funnel_refused(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, fake=fake,
            retry_policy=RetryPolicy(max_attempts=2),
        )

class TestUnprofiledResumeCompatibility:
    """A legacy mid-chain candidate cannot resume its funnel unprofiled."""

    def test_resume_setup_is_refused_before_dispatch(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_e2e_resume")
        strategy = _register_strategy(conn, strategy_id="strat_e2e_resume", magic=930005)
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign, candidate_id="cand_e2e_resume", strategy=strategy
        )

        # Hand-sequence up to OUT_OF_SAMPLE_PASSED -- the candidate is
        # left parked there, simulating a process restart before the
        # driver ever ran (never via a hidden stop-early flag on the
        # driver itself).
        oos_report = _make_profitable_report()
        binding = StrategyBinding(
            strategy_id=strategy.strategy_id, version=strategy.version,
            magic_number=strategy.magic_number, symbol="EURUSD", timeframe="M15",
        )
        from rtb.campaign.pipeline import record_backtest_result
        from rtb.campaign.service import record_oos_result

        is_report = _make_profitable_report()
        candidate = record_backtest_result(
            conn, campaign=campaign, candidate=candidate, usage=_SAFE_USAGE, report=is_report,
            now_utc="2020-04-01T00:00:00Z",
        )
        # Change `phase-9b-candidate-optimization`: `OPTIMIZED` is
        # reachable ONLY via `evaluate_optimization_gate()` --
        # `machine.transition()` refuses it unconditionally (guard 2.9).
        opt_config = OptimizationConfig(
            axes=(OptimizationAxis(name="period", step=1, n_steps=1),)
        )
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
            conn, campaign=campaign, candidate=candidate, result=opt_result, config=opt_config,
            evaluation_from_utc=campaign.train_start_utc[:10],
            evaluation_to_utc=campaign.train_end_utc[:10],
            usage=_SAFE_USAGE, now_utc="2020-04-02T00:00:00Z", reason="optimize pass 1",
        )
        configs = _configs()
        sens_config = configs.sensitivity
        base_params = json.loads(candidate.params_json)
        sensitivity_to_utc = (
            datetime.fromisoformat(campaign.oos_start_utc.replace("Z", "+00:00"))
            - timedelta(days=1)
        ).strftime("%Y-%m-%d")
        CampaignRobustnessConfigRepository(conn).put_once(
            campaign.id,
            walk_forward_json=canonical_config_json(configs.walk_forward),
            sensitivity_json=canonical_config_json(sens_config),
            monte_carlo_json=canonical_monte_carlo_json(configs.monte_carlo),
            optimization_json=canonical_config_json(configs.optimization),
            recorded_at_utc="2020-04-02T00:00:01Z",
        )
        sensitivity_grid = generate_perturbation_grid(base_params, sens_config)
        sensitivity_points = []
        for point in sensitivity_grid:
            recorded_at_utc = f"2020-04-02T00:00:{point.index + 2:02d}Z"
            report = _make_profitable_report()
            ingest = ingest_report(
                conn,
                report,
                binding,
                ingested_at_utc=recorded_at_utc,
                candidate_stage=CandidateStageBinding(
                    candidate_id=candidate.id,
                    stage=sensitivity_stage(point.index),
                    recorded_at_utc=recorded_at_utc,
                    inputs_json=canonical_point_inputs_json(point),
                    evaluation_from_utc=campaign.train_start_utc[:10],
                    evaluation_to_utc=sensitivity_to_utc,
                ),
            )
            sensitivity_points.append(
                GridPointResult(
                    index=point.index,
                    param_name=point.param_name,
                    offset=point.offset,
                    net_profit=report.metrics.total_net_profit,
                    profit_factor=report.metrics.profit_factor,
                    expected_payoff=report.metrics.expected_payoff,
                    total_trades=report.metrics.total_trades,
                    max_drawdown=report.metrics.max_drawdown,
                    max_drawdown_percent=report.metrics.max_drawdown_percent,
                    backtest_id=ingest.backtest_id,
                )
            )
        persist_sensitivity_aggregate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=build_sensitivity_result(
                base_params,
                sensitivity_grid,
                tuple(sensitivity_points),
                max_neighbor_profit_degradation=sens_config.max_neighbor_profit_degradation,
            ),
            config=sens_config,
            evaluation_from_utc=campaign.train_start_utc[:10],
            evaluation_to_utc=sensitivity_to_utc,
            max_neighbor_profit_degradation=sens_config.max_neighbor_profit_degradation,
            now_utc="2020-04-02T00:00:07Z",
            criterion=sensitivity_criterion_from_config(sens_config),
        )
        assert SensitivityResultRepository(conn).get(candidate.id) is not None
        first_ingest = ingest_report(
            conn, oos_report, binding, ingested_at_utc="2020-04-03T00:00:00Z"
        )
        candidate, _oos = record_oos_result(
            conn, campaign=campaign, candidate=candidate, usage=_SAFE_USAGE, passed=True,
            backtest_id=first_ingest.backtest_id, metrics_json="{}", now_utc="2020-04-03T00:00:01Z",
        )
        assert candidate.state == CandidateState.OUT_OF_SAMPLE_PASSED.value

        # Directly prove ingest_report()'s own idempotency guarantee for
        # the SAME OOS report: re-ingesting is a zero-write no-op,
        # returning the SAME backtest_id with created=False -- this is
        # exactly what makes a crash between ingest and record_oos_result
        # safely retryable in production.
        re_ingest = ingest_report(conn, oos_report, binding, ingested_at_utc="2020-04-03T00:00:02Z")
        assert re_ingest.created is False
        assert re_ingest.backtest_id == first_ingest.backtest_id

        backtests_before = BacktestRepository(conn).get(first_ingest.backtest_id)
        assert backtests_before is not None

        # Even a persisted mid-chain candidate cannot resume its funnel
        # without the campaign's professional profile.
        fake = FakeTester([_make_profitable_report()])
        _assert_unprofiled_funnel_refused(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, fake=fake
        )

        assert CandidateRepository(conn).get(candidate.candidate_id).state == (
            CandidateState.OUT_OF_SAMPLE_PASSED.value
        )
        # Only walk-forward calls happened in THIS invocation: the
        # canonical pre-OOS sensitivity aggregate was reused, and the
        # OOS backtest was never re-run.
        assert fake.calls == []

        oos = OOSResultRepository(conn).get(campaign.id)
        assert oos.backtest_id == first_ingest.backtest_id
        # Still exactly one backtests row for the OOS report -- resuming
        # never re-ingested it a second time via the driver either.
        assert conn.execute(
            "SELECT COUNT(*) FROM backtests WHERE run_hash = ?",
            (BacktestRepository(conn).get(first_ingest.backtest_id).run_hash,),
        ).fetchone()[0] == 1
