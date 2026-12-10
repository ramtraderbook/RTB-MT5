# ruff: noqa: E501
"""Unit tests for `rtb.orchestrator.driver.run_candidate_pipeline()`
(PR1, change `phase-9a-orchestrator-driver`).

Entirely against the fake-tester DI seam (`TesterDeps`) -- no real MT5
terminal, no real file I/O, no real HTML report parsing. `FakeTester`
below fakes `run_backtest_fn`/`parse_report_fn` directly (the SAME
seam `rtb.walkforward.runner.run_walk_forward()`/`rtb.sensitivity.
runner.run_sensitivity()` already accept), returning/raising canned
values per call in order.

Setup for a candidate already parked at a mid-chain entry state
(`_advance_candidate()`) hand-sequences the SAME sanctioned writers/
gates `test_campaign_integration.py` uses -- never the driver itself --
so each test can enter the driver at the exact state its own task
targets."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest

import rtb.orchestrator.__main__ as orchestrator_main
from rtb.campaign import machine
from rtb.campaign.errors import (
    CampaignClosedError,
    CampaignLimitExceededError,
    OOSWriteOnceViolationError,
    RobustnessConfigMismatchError,
    TickDatasetMismatchError,
)
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.montecarlo_gate import evaluate_monte_carlo_gate
from rtb.campaign.optimization_gate import evaluate_optimization_gate
from rtb.campaign.pipeline import generate_candidate, record_backtest_result
from rtb.campaign.professional_gates import (
    EvidenceVerdict,
    OOSPromotionFailureCode,
    OOSPromotionPolicy,
    evaluate_oos_promotion,
)
from rtb.campaign.robustness_config_store import canonical_config_json, canonical_monte_carlo_json
from rtb.campaign.sensitivity_gate import (
    evaluate_sensitivity_gate,
    persist_sensitivity_aggregate,
    sensitivity_criterion_from_config,
)
from rtb.campaign.service import record_oos_result
from rtb.campaign.states import CandidateState
from rtb.campaign.walk_forward_gate import evaluate_walk_forward_gate
from rtb.fidelity import ExecutionFidelityPolicy, RevalidationOutcome
from rtb.native_report import parse_report_bytes
from rtb.operator_jobs.progress import JOB_ID_ENV, JOB_OWNER_ENV
from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.optimization.grid import generate_optimization_grid
from rtb.optimization.models import OptimizationPointResult, build_optimization_result
from rtb.optimization.objective import objective_from_config
from rtb.orchestrator.driver import (
    _claim_legacy_oos_step,
    _in_sample_upper_bound,
    _oos_promotion_passes,
    _oos_significance_evidence,
    _OOSPromotionPreflight,
    _preflight_oos_promotion,
    _professional_oos_result,
    _reserve_legacy_oos_dispatch,
    _resolve_effective_params,
    _run_with_retry,
    _walk_forward_provenance,
    required_evaluation_windows,
    run_candidate_pipeline,
    verify_robustness_config_usable,
)
from rtb.orchestrator.errors import (
    InputBindingError,
    OrchestratorError,
    UnsupportedEntryStateError,
    UnusableRobustnessConfigError,
)
from rtb.orchestrator.models import (
    CandidateArtifacts,
    OutcomeKind,
    PipelineConfigs,
    RetryPolicy,
    SmokeConfig,
    TerminalRetryDisposition,
)
from rtb.orchestrator.models import (
    TesterDeps as _TesterDeps,
)
from rtb.orchestrator.staged_optimization import StagedOptimizationBlocked
from rtb.registry.loader import TerminalRegistry
from rtb.registry.models import Mode, TerminalConfig
from rtb.reporting.sink import ReportWriter
from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.engine import run_monte_carlo, run_monte_carlo_with_visualization
from rtb.robustness.errors import DegradedInputError
from rtb.robustness.input import extract_pnl_series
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
    MonteCarloVisualizationArtifactRepository,
    OOSResultRepository,
    OptimizationResultRepository,
    SensitivityResultRepository,
    TransitionLogRepository,
    WalkForwardResultRepository,
)
from rtb.storage.ingest import CandidateStageBinding, StrategyBinding, ingest_report
from rtb.storage.operator_jobs import OperatorJobRepository
from rtb.storage.repositories import DealRepository, Strategy, StrategyRepository
from rtb.storage.screening import ScreeningRepository
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.tester.errors import BacktestError
from rtb.tester.guard import approve
from rtb.tester.professional_profile import symbol_contract_sha256
from rtb.tester.profile import TesterExecutionProfile as _TesterExecutionProfile
from rtb.tester.report import BacktestMetrics, BacktestReport
from rtb.tester.report import TesterDeal as _TesterDeal
from rtb.tester.tickdata import (
    DatasetWindow,
    EvaluationDatasetManifestV2,
    canonical_evaluation_manifest_json,
)
from rtb.walkforward.config import WalkForwardConfig
from rtb.walkforward.errors import FoldExecutionError, FoldWindowError
from rtb.walkforward.folds import generate_fold_windows
from rtb.walkforward.models import FoldResult, build_walk_forward_result
from rtb.walkforward.professional import (
    ForwardMetrics,
    FrozenSelection,
    ProfessionalWalkForwardConfig,
    TrueWalkForwardEvidenceRepository,
    WalkForwardMode,
    build_forward_windows,
    run_true_walk_forward,
)
from tests.test_backtest_snapshot import write_native_report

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

_ORDER = (
    CandidateState.GENERATED,
    CandidateState.COMPILED,
    CandidateState.SMOKE_TEST_PASSED,
    CandidateState.BACKTESTED,
    CandidateState.OPTIMIZED,
    CandidateState.OUT_OF_SAMPLE_PASSED,
    CandidateState.WALK_FORWARD_PASSED,
    CandidateState.SENSITIVITY_PASSED,
    CandidateState.MONTE_CARLO_PASSED,
)


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(
    conn: sqlite3.Connection,
    *,
    campaign_id: str,
    limits: dict[str, float | int] | None = None,
    screening_opt_in: bool = False,
    oos_promotion_policy: OOSPromotionPolicy | None = None,
) -> Campaign:
    return CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json="{}",
        limits=limits or _GENEROUS_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
        screening_opt_in=screening_opt_in,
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


def _make_candidate(
    conn: sqlite3.Connection, *, campaign: Campaign, candidate_id: str, strategy: Strategy
) -> Candidate:
    return generate_candidate(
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


def _stable_magic(name: str) -> int:
    """Deterministic per-`name` magic-number offset, stable across
    processes -- unlike the builtin `hash()`, which is `PYTHONHASHSEED`-
    salted and therefore NOT reproducible across processes (the exact
    gotcha `rtb.robustness.input` documents against; mirrors that
    module's own `hashlib.sha256`-based derivation)."""
    digest = hashlib.sha256(name.encode()).digest()
    return int.from_bytes(digest[:4], byteorder="big") % 90_000 + 900_000


def _now_fn_factory(start: str = "2020-03-01T00:00:00Z"):
    base = datetime.fromisoformat(start.replace("Z", "+00:00"))
    counter = {"n": 0}

    def _now() -> str:
        counter["n"] += 1
        return (base + timedelta(seconds=counter["n"])).strftime("%Y-%m-%dT%H:%M:%SZ")

    return _now


def _approved_target():
    terminal = TerminalConfig(
        id="research_01",
        path="C:/MT5/Research-01/terminal64.exe",
        mode=Mode.RESEARCH,
        installed=True,
    )
    registry = TerminalRegistry([terminal])
    return approve(registry, "research_01")


def _artifacts() -> CandidateArtifacts:
    return CandidateArtifacts(
        ex5_path=Path(__file__), symbol="EURUSD", period="M15", code_sha256="a" * 64
    )


_DECLARED_TICK_SOURCE = Path(__file__).parent / "fixtures" / "tick_terminal"


def _configs(
    *, mc_seed: int | None = None, walk_forward: WalkForwardConfig | None = None
) -> PipelineConfigs:
    return PipelineConfigs(
        walk_forward=walk_forward or WalkForwardConfig(),
        sensitivity=SensitivityConfig(
            perturbations=(ParameterPerturbation(name="period", step=1, n_steps=2),)
        ),
        monte_carlo=MonteCarloConfig(n_simulations=100, seed=mc_seed),
        optimization=OptimizationConfig(
            axes=(OptimizationAxis(name="period", step=1, n_steps=1),),
            promotion_shortlist_k=2,
        ),
        smoke=SmokeConfig(window_days=30),
        execution_fidelity=None,
    )


_OPTIMIZATION_GRID_SIZE = 3
"""The number of grid points `_configs()`'s own `optimization` axis
(`OptimizationAxis(name="period", step=1, n_steps=1)`) generates --
`2*n_steps+1 = 3`. Tests that drive the real `BACKTESTED -> OPTIMIZED`
step need a FakeTester script with this many leading entries (see
`_optimization_probe_report()`'s own docstring)."""


def _optimization_probe_report(n_trades: int = 40) -> BacktestReport:
    """A profitable report with a small POSITIVE drawdown -- used ONLY
    for the optimization grid's own per-point dispatch (change
    `phase-9b-candidate-optimization`): the default MAR-like objective
    (`net_profit / max_drawdown`) is non-selectable for `max_drawdown <=
    0`, so a genuinely zero-drawdown report (`_make_profitable_report()`,
    this fixture's realistic +25.0-per-trade flat profile) would make
    every grid point non-selectable and the optimization step always
    INCONCLUSIVE. Kept SEPARATE from `_make_profitable_report()` --
    rather than giving that one a positive drawdown -- because its
    `max_drawdown` also feeds `rtb.campaign.montecarlo_gate.
    default_monte_carlo_criterion()`'s `real_max_drawdown <= dd_p90`
    check downstream; since every deal here is profitable, the
    Monte-Carlo-simulated `dd_p90` is always 0 -- a positive
    `real_max_drawdown` would false-reject the Monte Carlo gate for
    every test in this file that reaches it."""
    return _make_profitable_report(n_trades=n_trades, max_drawdown=10.0)


def _make_significance_oos_report(n_trades: int, wins: int) -> BacktestReport:
    base = _make_profitable_report(n_trades=n_trades)
    deals = tuple(
        dataclasses.replace(deal, profit=25.0 if index // 2 < wins else -25.0)
        if index % 2 else deal
        for index, deal in enumerate(base.deals)
    )
    losses = n_trades - wins
    return dataclasses.replace(
        base,
        deals=deals,
        metrics=dataclasses.replace(
            base.metrics,
            total_net_profit=25.0 * (wins - losses),
            gross_profit=25.0 * wins,
            gross_loss=-25.0 * losses,
            profit_factor=wins / losses if losses else 999.0,
            expected_payoff=25.0 * (wins - losses) / n_trades,
        ),
    )


def _make_profitable_report(n_trades: int = 40, max_drawdown: float = 0.0) -> BacktestReport:
    """40 round-turn trades, +25.0 net profit each, zero drawdown by
    default -- passes every default robustness criterion (walk-forward,
    sensitivity, Monte Carlo) deterministically, with margin above
    every `min_trades*` floor this fixture is fed into."""
    deals: list[_TesterDeal] = []
    ticket = 1
    base_time = datetime(2020, 1, 1)
    for i in range(n_trades):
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
                balance=10000.0,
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
                price=1.1025,
                order=ticket,
                commission=0.0,
                swap=0.0,
                profit=25.0,
                balance=10000.0 + 25.0 * (i + 1),
                comment="",
            )
        )
        ticket += 1
    metrics = BacktestMetrics(
        total_net_profit=25.0 * n_trades,
        gross_profit=25.0 * n_trades,
        gross_loss=0.0,
        profit_factor=999.0,
        expected_payoff=25.0,
        total_trades=n_trades,
        max_drawdown=max_drawdown,
        max_drawdown_percent=0.1 if max_drawdown else 0.0,
    )
    return BacktestReport(metrics=metrics, deals=tuple(deals))


class FakeTester:
    """Fakes `run_backtest_fn`/`parse_report_fn` at the `TesterDeps`
    seam. `script` is consumed one entry per `run_backtest_fn()` call,
    in order; once exhausted, the LAST entry repeats forever -- a
    single-entry script therefore always succeeds/always fails the
    same way, regardless of how many calls the driver ends up making."""

    def __init__(self, script: list[BacktestReport | BaseException]) -> None:
        self._script = list(script)
        self.calls: list[SimpleNamespace] = []

    def _entry_for(self, call_number: int) -> BacktestReport | BaseException:
        return self._script[min(call_number, len(self._script) - 1)]

    def run_backtest_fn(
        self,
        approved,
        ex5_path,
        *,
        symbol,
        period,
        from_date,
        to_date,
        inputs=None,
        cwd=None,
        **kwargs,
    ) -> Path:
        call_number = len(self.calls)
        self.calls.append(
            SimpleNamespace(
                symbol=symbol,
                period=period,
                from_date=from_date,
                to_date=to_date,
                inputs=dict(inputs or {}),
                cwd=cwd,
                model=kwargs.get("model"),
            )
        )
        entry = self._entry_for(call_number)
        if isinstance(entry, BaseException):
            raise entry
        # A REAL file with a FAITHFUL rendering of the scripted report. The durable
        # extension retains this dispatch's own bytes and refuses a run whose bytes
        # do not parse to the report being ingested, so a fake that returned a path
        # to nothing could never be honest under that rule.
        return write_native_report(entry, f"fake-report-{call_number}.htm")

    def parse_report_fn(self, path: Path) -> BacktestReport:
        return parse_report_bytes(Path(path).read_bytes())

    def deps(self) -> _TesterDeps:
        return _TesterDeps(
            run_backtest_fn=self.run_backtest_fn, parse_report_fn=self.parse_report_fn
        )


def test_direct_cli_mission_binding_refuses_omission_or_mismatch_before_composition() -> None:
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute(
            "CREATE TABLE unattended_mission_campaign_bindings("
            "mission_id TEXT NOT NULL, campaign_id INTEGER NOT NULL)"
        )
        conn.execute(
            "INSERT INTO unattended_mission_campaign_bindings VALUES('mission-exact', 7)"
        )
        campaign = SimpleNamespace(id=7)

        for mission_id in (None, "mission-wrong"):
            with pytest.raises(orchestrator_main._Refusal, match="exact mission_id"):
                orchestrator_main._require_exact_mission_for_campaign_drive(
                    conn, campaign=campaign, mission_id=mission_id
                )
        orchestrator_main._require_exact_mission_for_campaign_drive(
            conn, campaign=campaign, mission_id="mission-exact"
        )
    finally:
        conn.close()


@pytest.mark.parametrize("mission_id", (None, "mission-wrong"))
def test_direct_cli_drive_refuses_bound_campaign_mission_before_pipeline_composition(
    monkeypatch: pytest.MonkeyPatch, mission_id: str | None,
) -> None:
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        "CREATE TABLE unattended_mission_campaign_bindings(mission_id TEXT, campaign_id INTEGER);"
        "CREATE TABLE operator_jobs(id TEXT);"
        "CREATE TABLE unattended_mission_budget_reservations(reservation_id TEXT);"
        "INSERT INTO unattended_mission_campaign_bindings VALUES('mission-exact', 7);"
    )
    args = SimpleNamespace(
        dry_compose=False, db="fixture.db", registry="fixture.yaml", terminal_id="research_01",
        candidate_id="candidate-001", mission_id=mission_id, workspace_root=None,
        config="fixture.json", profile_sha256=None,
    )
    candidate = SimpleNamespace(candidate_id="candidate-001", campaign_id=7)
    campaign = SimpleNamespace(
        id=7, campaign_id="campaign-001", train_start_utc="2020-01-01",
        oos_start_utc="2021-01-01",
    )
    monkeypatch.setattr(orchestrator_main, "_parse_args", lambda _argv: args)
    monkeypatch.setattr(orchestrator_main, "_preflight_db_path", lambda _path: None)
    monkeypatch.setattr(orchestrator_main, "_read_campaign_window", lambda *_args: None)
    monkeypatch.setattr(
        orchestrator_main, "_load_configs",
        lambda _path: SimpleNamespace(profile=SimpleNamespace(to_pipeline_configs=_configs)),
    )
    monkeypatch.setattr(orchestrator_main, "_load_registry", lambda _path: object())
    monkeypatch.setattr(orchestrator_main, "_approve", lambda _registry, _terminal: object())
    monkeypatch.setattr(
        orchestrator_main, "_preflight_professional_evidence_authority", lambda *_args: None
    )
    monkeypatch.setattr(orchestrator_main, "_connect_db", lambda _path: conn)
    monkeypatch.setattr(orchestrator_main, "_close_quietly", lambda _conn: None)
    monkeypatch.setattr(orchestrator_main, "_resolve_candidate", lambda _conn, _id: candidate)
    monkeypatch.setattr(orchestrator_main, "_resolve_campaign", lambda _conn, _candidate: campaign)
    monkeypatch.setattr(
        orchestrator_main, "_check_campaign_is_active",
        lambda _campaign: pytest.fail("bound omission passed direct CLI mission check"),
    )
    monkeypatch.setattr(
        orchestrator_main, "drive_candidate",
        lambda *_args, **_kwargs: pytest.fail("bound omission reached pipeline composition"),
    )

    document, exit_code = orchestrator_main._drive([])

    assert exit_code == 5
    assert document["failure"] == "mission-bound drive requires the exact mission_id"
    assert conn.execute("SELECT count(*) FROM operator_jobs").fetchone() == (0,)
    assert conn.execute(
        "SELECT count(*) FROM unattended_mission_budget_reservations"
    ).fetchone() == (0,)


def test_mission_composition_reserver_replay_refuses_before_second_tester_dispatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The composition-root callback turns a durable replay into a pre-seam refusal."""
    class _Query:
        def fetchone(self) -> tuple[int]:
            return (1,)

    class _Connection:
        def execute(self, *_args: object, **_kwargs: object) -> _Query:
            return _Query()

    outcomes = iter((SimpleNamespace(replayed=False), SimpleNamespace(replayed=True)))

    class _Coordinator:
        def __init__(self, _conn: object) -> None:
            pass

        def reserve_execution_budget(self, *_args: object, **_kwargs: object) -> SimpleNamespace:
            return next(outcomes)

    monkeypatch.setattr("rtb.mission.MissionCoordinator", _Coordinator)
    monkeypatch.setattr(
        "rtb.operator_jobs.progress.claim_attribution_from_environment",
        lambda: ("job-1", "owner-1"),
    )
    reserve = orchestrator_main._mission_execution_reserver(
        _Connection(),
        mission_id="mission-1",
        candidate=SimpleNamespace(id=7),
        campaign=SimpleNamespace(id=8),
    )
    tester_dispatches: list[str] = []

    def dispatch_tester() -> None:
        reserve("MODEL1", "smoke-attempt-1")
        tester_dispatches.append("smoke")

    dispatch_tester()
    with pytest.raises(ValueError, match="replayed"):
        dispatch_tester()

    assert tester_dispatches == ["smoke"]


def _advance_candidate(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    strategy: Strategy,
    target: CandidateState,
    oos_report: BacktestReport | None = None,
    configs: PipelineConfigs | None = None,
    monte_carlo: MonteCarloConfig | None = None,
) -> tuple[Candidate, int | None]:
    """Hand-sequence `candidate` through the SAME sanctioned writers/
    gates `test_campaign_integration.py` uses -- never the driver
    itself -- stopping once it reaches `target`. Returns
    `(candidate, oos_backtest_id)`. `oos_report` overrides the report
    ingested for the `OUT_OF_SAMPLE_PASSED` step -- defaults to
    `_make_profitable_report()` when omitted (Judgment Day FIX-8: lets a
    test advance through a degenerate/empty-deal OOS look without
    duplicating this whole helper).

    `monte_carlo` (T2 / FX4b) pins THAT write-once Monte Carlo config instead
    of the cost-free default and leaves the pre-OOS Monte Carlo measurement to
    the driver, so a test can drive a declared cost stress through the public
    pipeline. Omitted, the helper behaves exactly as before."""
    oos_backtest_id: int | None = None
    configs = configs or _configs()
    now = _now_fn_factory()
    binding = StrategyBinding(
        strategy_id=strategy.strategy_id,
        version=strategy.version,
        magic_number=strategy.magic_number,
        symbol=strategy.symbol,
        timeframe=strategy.timeframe,
    )
    target_index = _ORDER.index(target)

    for index, state in enumerate(_ORDER):
        if index > target_index:
            break
        if state in (
            CandidateState.GENERATED,
            CandidateState.COMPILED,
            CandidateState.SMOKE_TEST_PASSED,
        ):
            candidate = machine.transition(
                conn,
                campaign=campaign,
                candidate=candidate,
                target_state=state,
                now_utc=now(),
                usage=_SAFE_USAGE,
            )
        elif state is CandidateState.BACKTESTED:
            report = _make_profitable_report()
            candidate = record_backtest_result(
                conn,
                campaign=campaign,
                candidate=candidate,
                usage=_SAFE_USAGE,
                report=report,
                now_utc=now(),
            )
        elif state is CandidateState.OPTIMIZED:
            opt_config = configs.optimization
            grid = generate_optimization_grid(_PARAMS, opt_config)
            point_results = tuple(
                OptimizationPointResult(
                    index=p.index,
                    offsets=p.offsets,
                    net_profit=1000.0,
                    max_drawdown=10.0,
                    total_trades=40,
                )
                for p in grid
            )
            result = build_optimization_result(
                _PARAMS,
                grid,
                point_results,
                objective=objective_from_config(opt_config),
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
                now_utc=now(),
            )
            if target_index > index:
                sens_config = configs.sensitivity
                CampaignRobustnessConfigRepository(conn).put_once(
                    campaign.id,
                    walk_forward_json=canonical_config_json(configs.walk_forward),
                    sensitivity_json=canonical_config_json(sens_config),
                    monte_carlo_json=canonical_monte_carlo_json(
                        monte_carlo or MonteCarloConfig(n_simulations=100)
                    ),
                    optimization_json=canonical_config_json(opt_config),
                    recorded_at_utc=now(),
                )
                grid = generate_perturbation_grid(json.loads(candidate.params_json), sens_config)
                point_results = []
                for point in grid:
                    recorded_at_utc = now()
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
                            evaluation_to_utc=campaign.train_end_utc[:10],
                        ),
                    )
                    point_results.append(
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
                        json.loads(candidate.params_json),
                        grid,
                        tuple(point_results),
                        max_neighbor_profit_degradation=sens_config.max_neighbor_profit_degradation,
                    ),
                    config=sens_config,
                    evaluation_from_utc=campaign.train_start_utc[:10],
                    evaluation_to_utc=campaign.train_end_utc[:10],
                    max_neighbor_profit_degradation=sens_config.max_neighbor_profit_degradation,
                    now_utc=now(),
                    criterion=sensitivity_criterion_from_config(sens_config),
                )
                windows = generate_fold_windows(
                    campaign.train_start_utc, campaign.oos_start_utc, configs.walk_forward
                )
                folds = tuple(
                    FoldResult(
                        w.index, w.from_date, w.to_date, 1000.0, 3.0, 25.0, 40, 0.0, 0.0,
                    )
                    for w in windows
                )
                evaluate_walk_forward_gate(
                    conn,
                    campaign=campaign,
                    candidate=candidate,
                    result=build_walk_forward_result(windows, folds),
                    config=configs.walk_forward,
                    usage=_SAFE_USAGE,
                    now_utc=now(),
                    provenance_json=_walk_forward_provenance(
                        approved=_approved_target(), campaign=campaign, candidate=candidate,
                        params=json.loads(candidate.params_json), artifacts=_artifacts(),
                        configs=configs, windows=windows,
                    )[0],
                    provenance_sha256=_walk_forward_provenance(
                        approved=_approved_target(), campaign=campaign, candidate=candidate,
                        params=json.loads(candidate.params_json), artifacts=_artifacts(),
                        configs=configs, windows=windows,
                    )[1],
                )
                base_id = CandidateBacktestRepository(conn).get(candidate.id, sensitivity_stage(0))
                assert base_id is not None
                if monte_carlo is not None:
                    continue  # the driver measures this Monte Carlo itself
                mc = configs.monte_carlo
                if mc.seed is None:
                    mc = dataclasses.replace(mc, seed=12345)
                series = extract_pnl_series(DealRepository(conn).list_for_backtest(base_id), mc)
                evaluate_monte_carlo_gate(
                    conn,
                    campaign=campaign,
                    candidate=candidate,
                    result=run_monte_carlo(series, mc),
                    real_max_drawdown=0.0,
                    series=series,
                    config=mc,
                    usage=_SAFE_USAGE,
                    now_utc=now(),
                    backtest_id=base_id,
                )
        elif state is CandidateState.OUT_OF_SAMPLE_PASSED:
            report = oos_report if oos_report is not None else _make_profitable_report()
            ingest = ingest_report(conn, report, binding, ingested_at_utc=now())
            candidate, _oos = record_oos_result(
                conn,
                campaign=campaign,
                candidate=candidate,
                usage=_SAFE_USAGE,
                passed=True,
                backtest_id=ingest.backtest_id,
                metrics_json="{}",
                now_utc=now(),
            )
            oos_backtest_id = ingest.backtest_id
        elif state is CandidateState.WALK_FORWARD_PASSED:
            wf_config = configs.walk_forward
            sens_config_for_seed = configs.sensitivity
            # Judgment Day round-1 "Residual A" closure: seed this
            # campaign's canonical robustness config row ONCE, right
            # before the first of the three robustness-gate branches
            # runs (WALK_FORWARD_PASSED is first in `_ORDER`) -- using
            # the SAME literal config values `_configs()`'s own DEFAULTS
            # build (mc_seed=None normalizes away regardless), so a
            # LATER `_run()`/`run_candidate_pipeline()` call for this
            # SAME campaign, using `_configs()`'s defaults, is
            # canonically compatible with what is seeded here (put_once
            # is idempotent-by-verification, not a second insert). Tests
            # that override `_configs(walk_forward=...)` all stop
            # `_advance_candidate()` at OUT_OF_SAMPLE_PASSED or earlier
            # (never reaching this branch), so this early seed never
            # conflicts with a later, deliberately-different config.
            CampaignRobustnessConfigRepository(conn).put_once(
                campaign.id,
                walk_forward_json=canonical_config_json(wf_config),
                sensitivity_json=canonical_config_json(sens_config_for_seed),
                monte_carlo_json=canonical_monte_carlo_json(
                    monte_carlo or MonteCarloConfig(n_simulations=100)
                ),
                optimization_json=canonical_config_json(opt_config),
                recorded_at_utc=now(),
            )
            windows = generate_fold_windows(
                campaign.train_start_utc, campaign.oos_start_utc, wf_config
            )
            fold_results = tuple(
                FoldResult(
                    index=w.index,
                    from_date=w.from_date,
                    to_date=w.to_date,
                    net_profit=1000.0,
                    profit_factor=3.0,
                    expected_payoff=25.0,
                    total_trades=40,
                    max_drawdown=0.0,
                    max_drawdown_percent=0.0,
                )
                for w in windows
            )
            result = build_walk_forward_result(windows, fold_results)
            candidate = evaluate_walk_forward_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                config=wf_config,
                usage=_SAFE_USAGE,
                now_utc=now(),
                provenance_json=_walk_forward_provenance(
                    approved=_approved_target(), campaign=campaign, candidate=candidate,
                    params=json.loads(candidate.params_json), artifacts=_artifacts(),
                    configs=configs, windows=windows,
                )[0],
                provenance_sha256=_walk_forward_provenance(
                    approved=_approved_target(), campaign=campaign, candidate=candidate,
                    params=json.loads(candidate.params_json), artifacts=_artifacts(),
                    configs=configs, windows=windows,
                )[1],
            )
        elif state is CandidateState.SENSITIVITY_PASSED:
            # Change `phase-9b-candidate-optimization`: bind the OAT grid
            # to the candidate's CURRENT params_json -- `evaluate_
            # optimization_gate()` updates it to the selected best point,
            # so it may no longer equal the original `_PARAMS` by the
            # time a candidate reaches WALK_FORWARD_PASSED.
            current_params = json.loads(candidate.params_json)
            sens_config = configs.sensitivity
            grid = generate_perturbation_grid(current_params, sens_config)
            point_results = []
            for p in grid:
                recorded_at_utc = now()
                report = _make_profitable_report()
                ingest = ingest_report(
                    conn,
                    report,
                    binding,
                    ingested_at_utc=recorded_at_utc,
                    candidate_stage=CandidateStageBinding(
                        candidate_id=candidate.id,
                        stage=sensitivity_stage(p.index),
                        recorded_at_utc=recorded_at_utc,
                        inputs_json=json.dumps(
                            dict(p.params), sort_keys=True, separators=(",", ":")
                        ),
                        evaluation_from_utc=campaign.train_start_utc[:10],
                        evaluation_to_utc=campaign.train_end_utc[:10],
                    ),
                )
                point_results.append(
                    GridPointResult(
                        index=p.index,
                        param_name=p.param_name,
                        offset=p.offset,
                        net_profit=report.metrics.total_net_profit,
                        profit_factor=report.metrics.profit_factor,
                        expected_payoff=report.metrics.expected_payoff,
                        total_trades=report.metrics.total_trades,
                        max_drawdown=report.metrics.max_drawdown,
                        max_drawdown_percent=report.metrics.max_drawdown_percent,
                        backtest_id=ingest.backtest_id,
                    )
                )
            result = build_sensitivity_result(
                current_params,
                grid,
                tuple(point_results),
                max_neighbor_profit_degradation=sens_config.max_neighbor_profit_degradation,
            )
            candidate = evaluate_sensitivity_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                config=sens_config,
                evaluation_from_utc=campaign.train_start_utc[:10],
                evaluation_to_utc=campaign.train_end_utc[:10],
                max_neighbor_profit_degradation=sens_config.max_neighbor_profit_degradation,
                usage=_SAFE_USAGE,
                now_utc=SensitivityResultRepository(conn).get(candidate.id).recorded_at_utc,
            )
        elif state is CandidateState.MONTE_CARLO_PASSED:
            baseline_id = CandidateBacktestRepository(conn).get(
                candidate.id, sensitivity_stage(0)
            )
            assert baseline_id is not None
            deals = DealRepository(conn).list_for_backtest(baseline_id)
            mc_config = MonteCarloConfig(n_simulations=100, seed=12345)
            series = extract_pnl_series(deals, mc_config)
            result = run_monte_carlo(series, mc_config)
            candidate = evaluate_monte_carlo_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                real_max_drawdown=0.0,
                series=series,
                config=mc_config,
                usage=_SAFE_USAGE,
                now_utc=now(),
                backtest_id=baseline_id,
            )
    return candidate, oos_backtest_id


def _run(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    strategy: Strategy,
    deps: _TesterDeps,
    configs: PipelineConfigs | None = None,
    retry_policy: RetryPolicy | None = None,
    artifacts: CandidateArtifacts | None = None,
    now_fn=None,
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
        now_fn=now_fn or _now_fn_factory(),
        tick_pin_terminal_dir=_DECLARED_TICK_SOURCE,
        oos_spend_confirmed=oos_spend_confirmed,
        deps=deps,
        retry_policy=retry_policy or RetryPolicy(),
    )


def _supervise_oos_driver(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch, campaign: Campaign, candidate: Candidate
) -> str:
    job = OperatorJobRepository(conn).create(
        kind="drive", candidate_public_id=candidate.candidate_id, campaign_public_id=campaign.campaign_id,
        terminal_id="research_01", arguments=(), deadline_at_utc="2099-01-01T00:00:00Z",
    )
    OperatorJobRepository(conn).mark_running(
        job.id, pid=1, process_started_at_utc="2026-01-01T00:00:00Z",
        executable="python", fingerprint="a" * 64,
    )
    monkeypatch.setenv(JOB_ID_ENV, job.id)
    monkeypatch.setenv(JOB_OWNER_ENV, job.owner_name)
    return job.id


def _setup(
    conn: sqlite3.Connection,
    *,
    name: str,
    entry_state: CandidateState,
    oos_report: BacktestReport | None = None,
    configs: PipelineConfigs | None = None,
    limits: dict[str, float | int] | None = None,
) -> tuple[Campaign, Candidate, Strategy, int | None]:
    campaign = _make_campaign(conn, campaign_id=f"camp_{name}", limits=limits)
    strategy = _register_strategy(conn, strategy_id=f"strat_{name}", magic=_stable_magic(name))
    candidate = _make_candidate(
        conn, campaign=campaign, candidate_id=f"cand_{name}", strategy=strategy
    )
    candidate, oos_backtest_id = _advance_candidate(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        target=entry_state,
        oos_report=oos_report,
        configs=configs,
    )
    assert candidate.state == entry_state.value
    return campaign, candidate, strategy, oos_backtest_id


def _setup_persisted_m1_robustness_for_screening(
    conn: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
    *,
    name: str,
    screening_opt_in: bool,
    legacy_execution_fidelity: bool = False,
    profile_bound: bool = True,
    oos_promotion_policy: OOSPromotionPolicy | None = None,
    funnel_stage: bool = False,
) -> tuple[Candidate, Campaign, Strategy, PipelineConfigs]:
    """Park a profile-bound candidate after its persisted Model1 evidence."""

    class StopBeforeOos(Exception):
        pass

    configs = dataclasses.replace(
        _configs(mc_seed=12345),
        execution_fidelity=None if legacy_execution_fidelity else ExecutionFidelityPolicy(),
        true_walk_forward=ProfessionalWalkForwardConfig(
            WalkForwardMode.ANCHORED, 1, 20, 5, 5, max_fold_profit_share=1.0,
            funnel_stage=funnel_stage,
        ),
    )
    campaign = _make_campaign(
        conn,
        campaign_id=f"camp_{name}",
        screening_opt_in=screening_opt_in,
        oos_promotion_policy=oos_promotion_policy,
    )
    strategy = _register_strategy(conn, strategy_id=f"strat_{name}", magic=_stable_magic(name))
    candidate = _make_candidate(
        conn, campaign=campaign, candidate_id=f"cand_{name}", strategy=strategy
    )

    with monkeypatch.context() as setup_patch:
        setup_patch.setattr(
            f"{__name__}.record_oos_result",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(StopBeforeOos),
        )
        with pytest.raises(StopBeforeOos):
            _advance_candidate(
                conn,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                target=CandidateState.OUT_OF_SAMPLE_PASSED,
                configs=configs,
            )

    if profile_bound:
        _bind_professional_profile(conn, campaign, configs=configs)
    return CandidateRepository(conn).get(candidate.candidate_id), campaign, strategy, configs


def _bind_professional_profile(
    conn: sqlite3.Connection,
    campaign: Campaign,
    *,
    configs: PipelineConfigs | None = None,
    profile_changes: dict[str, object] | None = None,
) -> None:
    windows = (
        required_evaluation_windows(campaign, configs)
        if configs is not None
        else ((campaign.train_start_utc, campaign.train_end_utc),)
    )
    manifest = EvaluationDatasetManifestV2(
        2,
        "research_01",
        5370,
        4,
        "eurusd",
        symbol_contract_sha256(
            name="EURUSD",
            digits=5,
            point=0.00001,
            trade_contract_size=100_000.0,
            volume_min=0.01,
            volume_max=100.0,
            volume_step=0.01,
            trade_stops_level=0,
            trade_freeze_level=0,
        ),
        "M15",
        tuple(DatasetWindow(start, end, 1, "a" * 64) for start, end in windows),
    )
    snapshot = canonical_evaluation_manifest_json(manifest)
    profile = _TesterExecutionProfile(
        1,
        4,
        10_000.0,
        "USD",
        100,
        "research_01",
        5370,
        "local",
        "Broker",
        "Demo",
        "hedging",
        "EURUSD",
        "",
        5,
        0.00001,
        100_000.0,
        0.01,
        100.0,
        0.01,
        0,
        0,
        10.0,
        0.0,
        0.0,
        0.0,
        0.0,
        ("mon-fri:00:00-23:59",),
        "UTC",
        snapshot,
        hashlib.sha256(snapshot.encode("utf-8")).hexdigest(),
    )
    if profile_changes:
        profile = dataclasses.replace(profile, **profile_changes)
    canonical = profile.canonical_json()
    conn.execute(
        "INSERT INTO tester_execution_profiles "
        "(schema_version,model,profile_json,profile_sha256,recorded_at_utc) "
        "VALUES (1,4,?,?,'now')",
        (canonical, profile.canonical_sha256()),
    )
    profile_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute(
        "INSERT INTO campaign_execution_profiles(campaign_id,profile_id,recorded_at_utc) "
        "VALUES (?,?, 'now')",
        (campaign.id, profile_id),
    )


def test_technical_revalidation_seal_miss_returns_retry_authorized_result_document_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A real committed seal miss stops this drive, but authorizes a fresh one."""
    from rtb.orchestrator.bootstrap import outcome_to_document
    from rtb.orchestrator.models import WinnerRevalidationTechnicalInconclusiveError
    from rtb.tester.errors import BacktestJournalSealError
    from tests.test_professional_receipts import _causal_authority, _run_diagnostic

    conn = db.connect(tmp_path / "seal-miss.sqlite")
    campaign, candidate, strategy, _ = _setup(
        conn, name="seal_miss_result", entry_state=CandidateState.OPTIMIZED,
    )
    spawned: list[BacktestJournalSealError] = []
    authority = dataclasses.replace(
        _causal_authority(),
        campaign_id=campaign.id,
        candidate_id=candidate.id,
        candidate_key=candidate.candidate_id,
    )
    assert authority.candidate_key == candidate.candidate_id

    def spawn_seal_miss(*_args: object) -> object:
        error = BacktestJournalSealError("journal seal missing")
        spawned.append(error)
        raise error

    def seal_miss(*_args: object, **_kwargs: object) -> int:
        try:
            _run_diagnostic(
                conn,
                spawn_seal_miss,
                authority=authority,
                stage="winner-revalidation",
                shortlist_position=1,
                retry_ordinal=1,
                campaign_key=campaign.campaign_id,
                reservation_changes={
                    "campaign_id": campaign.campaign_id,
                    "candidate_id": candidate.candidate_id,
                },
            )
        except BacktestJournalSealError as error:
            raise WinnerRevalidationTechnicalInconclusiveError("technical seal miss") from error
        raise AssertionError("seal miss diagnostic unexpectedly returned")

    monkeypatch.setattr("rtb.orchestrator.driver._step_optimized", seal_miss)
    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy,
        deps=FakeTester([_make_profitable_report()]).deps(),
    )

    assert len(spawned) == 1
    assert type(spawned[0]) is BacktestJournalSealError
    attempt = conn.execute(
        "SELECT state,verdict,receipt_json,receipt_sha256,outcome_json "
        "FROM professional_stage_attempts WHERE candidate_id=? "
        "AND stage='winner-revalidation'",
        (candidate.id,),
    ).fetchone()
    assert attempt[:4] == ("COMMITTED", "INCONCLUSIVE", None, None)
    assert json.loads(attempt[4]) == {
        "error": {"message": "journal seal missing", "type": "BacktestJournalSealError"},
        "status": "execution_failed",
    }
    assert CandidateRepository(conn).get(candidate.candidate_id).state == CandidateState.OPTIMIZED.value
    assert outcome.kind is OutcomeKind.INCONCLUSIVE
    assert outcome.retry_hint == "relaunch-authorized-drive"
    document, _exit_code = outcome_to_document(
        outcome,
        candidate_id=candidate.candidate_id,
        campaign_id=campaign.campaign_id,
        strategy=strategy,
        max_attempts=2,
    )
    assert document["retry_hint"] == "relaunch-authorized-drive"


# --- Phase 1: entry-state refusal --------------------------------------


def test_unsupported_entry_state_raises_no_mutation(conn: sqlite3.Connection) -> None:
    campaign = _make_campaign(conn, campaign_id="camp_entry")
    strategy = _register_strategy(conn, strategy_id="strat_entry", magic=910001)
    candidate = _make_candidate(
        conn, campaign=campaign, candidate_id="cand_entry", strategy=strategy
    )
    assert candidate.state == CandidateState.IDEA.value

    with pytest.raises(UnsupportedEntryStateError):
        _run(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=_TesterDeps())

    reloaded = CandidateRepository(conn).get("cand_entry")
    assert reloaded.state == CandidateState.IDEA.value
    assert TransitionLogRepository(conn).list_for_campaign(campaign.id) == ()


@pytest.mark.parametrize(
    "terminal_state", [CandidateState.APPROVED_FOR_DEMO, CandidateState.CANDIDATE_REJECTED]
)
def test_terminal_entry_state_also_refused(
    conn: sqlite3.Connection, terminal_state: CandidateState
) -> None:
    """Both parametrizations genuinely construct a candidate AT
    `terminal_state` -- Judgment Day FIX-3: previously both
    parametrizations drove to `APPROVED_FOR_DEMO` regardless, so the
    `CANDIDATE_REJECTED` entry-refusal branch was never actually
    exercised."""
    name = f"terminal_{terminal_state.value.lower()}"
    if terminal_state is CandidateState.APPROVED_FOR_DEMO:
        campaign, candidate, strategy, _ = _setup(
            conn,
            name=name,
            entry_state=CandidateState.MONTE_CARLO_PASSED,
        )
        fake = FakeTester([_make_profitable_report()])
        outcome = _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps()
        )
        assert outcome.kind is OutcomeKind.APPROVED
        already_terminal = CandidateRepository(conn).get(candidate.candidate_id)
    else:
        campaign = _make_campaign(conn, campaign_id=f"camp_{name}")
        strategy = _register_strategy(conn, strategy_id=f"strat_{name}", magic=910050)
        candidate = _make_candidate(
            conn, campaign=campaign, candidate_id=f"cand_{name}", strategy=strategy
        )
        already_terminal = machine.transition(
            conn,
            campaign=campaign,
            candidate=candidate,
            target_state=CandidateState.CANDIDATE_REJECTED,
            now_utc="2020-01-04T00:00:00Z",
            usage=_SAFE_USAGE,
        )
        assert already_terminal.state == CandidateState.CANDIDATE_REJECTED.value

    with pytest.raises(UnsupportedEntryStateError):
        _run(
            conn,
            campaign=campaign,
            candidate=already_terminal,
            strategy=strategy,
            deps=FakeTester([_make_profitable_report()]).deps(),
        )


def test_profiled_driver_requires_true_wfo_before_causal_or_oos_spawn(
    conn: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn,
        name="causal_producer",
        entry_state=CandidateState.OPTIMIZED,
    )
    _bind_professional_profile(conn, campaign)
    tester = FakeTester([_make_profitable_report()])
    events: list[str] = []

    def produce(**kwargs: object) -> None:
        assert kwargs["conn"] is conn and kwargs["candidate"] == candidate
        assert tester.calls == []
        events.append("produce")

    def authenticate(*_args: object, **_kwargs: object) -> None:
        if not events or events[-1] == "produce":
            assert tester.calls == []
        events.append("authenticate")

    monkeypatch.setattr("rtb.orchestrator.driver.require_oos_causality_precondition", authenticate)
    monkeypatch.setattr("rtb.campaign.service.require_oos_causality_precondition", authenticate)
    deps = dataclasses.replace(tester.deps(), causal_producer_fn=produce)
    with pytest.raises(InputBindingError, match="requires true walk-forward"):
        _run(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=deps)

    assert events == []
    assert tester.calls == []


def test_profiled_oos_limit_crossed_during_sensitivity_blocks_final_producer(
    conn: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn,
        name="true_wfo_before_oos",
        entry_state=CandidateState.OPTIMIZED,
        limits={**_GENEROUS_LIMITS, "max_optimization_passes": 1},
    )
    config = ProfessionalWalkForwardConfig(
        WalkForwardMode.ANCHORED, 1, 20, 5, 5, max_fold_profit_share=1.0
    )
    configs = dataclasses.replace(_configs(), true_walk_forward=config)
    _bind_professional_profile(conn, campaign, configs=configs)
    tester = FakeTester([_make_profitable_report()])
    original_run = tester.run_backtest_fn
    events: list[str] = []

    def run_sensitivity_then_exhaust(*args: object, **kwargs: object) -> Path:
        path = original_run(*args, **kwargs)
        if len(tester.calls) == len(generate_perturbation_grid(_PARAMS, configs.sensitivity)):
            conn.execute("UPDATE candidates SET optimization_passes=2 WHERE id=?", (candidate.id,))
        return path

    def produce_wfo(**kwargs: object) -> None:
        events.append("wfo")
        windows = build_forward_windows("2020-01-01", "2021-06-01", config)
        result = run_true_walk_forward(
            windows,
            select_fn=lambda window: FrozenSelection(
                {"period": 10}, window.train_from, window.train_to, "a" * 64
            ),
            evaluate_fn=lambda *_: ForwardMetrics(1.0, 10),
        )
        TrueWalkForwardEvidenceRepository(conn).append(
            campaign_id=campaign.id,
            candidate_id=candidate.id,
            config=config,
            result=result,
            verdict="PASS",
            recorded_at_utc="2026-08-18T00:00:00Z",
        )

    def produce_causal(**_kwargs: object) -> None:
        assert events == ["wfo"] and len(tester.calls) == 5
        events.append("causal")

    def produce_final_oos(**_kwargs: object) -> BacktestReport:
        pytest.fail("final OOS ran after exhausted limit")

    monkeypatch.setattr(
        "rtb.orchestrator.driver.require_oos_causality_precondition", lambda *_a, **_k: None
    )
    monkeypatch.setattr(
        "rtb.campaign.service.require_oos_causality_precondition", lambda *_a, **_k: None
    )
    deps = dataclasses.replace(
        tester.deps(),
        run_backtest_fn=run_sensitivity_then_exhaust,
        true_walk_forward_fn=produce_wfo,
        causal_producer_fn=produce_causal,
        final_oos_fn=produce_final_oos,
    )
    with pytest.raises(CampaignLimitExceededError):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            deps=deps,
            configs=configs,
        )
    assert events == []
    assert len(tester.calls) == 5
    assert CandidateBacktestRepository(conn).get(candidate.id, "out-of-sample") is None
    assert OOSResultRepository(conn).get(campaign.id) is None


def test_profiled_true_wfo_fail_rejects_before_final_oos(
    conn: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn,
        name="true_wfo_rejects_before_oos",
        entry_state=CandidateState.OPTIMIZED,
    )
    config = ProfessionalWalkForwardConfig(WalkForwardMode.ANCHORED, 2, 20, 5, 5)
    configs = dataclasses.replace(_configs(), execution_fidelity=None, true_walk_forward=config)
    _bind_professional_profile(conn, campaign, configs=configs)
    tester = FakeTester([_make_profitable_report()])

    def produce_wfo(**_kwargs: object) -> None:
        windows = build_forward_windows("2020-01-01", "2021-06-01", config)
        result = run_true_walk_forward(
            windows,
            select_fn=lambda window: FrozenSelection(
                {"period": 10}, window.train_from, window.train_to, "a" * 64
            ),
            evaluate_fn=lambda window, _parameters: ForwardMetrics(
                100.0 if window.index == 0 else 1.0, 10
            ),
        )
        monkeypatch.setattr(
            "rtb.campaign.pipeline.require_authenticated_true_walk_forward_failure",
            lambda *_args, **_kwargs: result,
        )
        TrueWalkForwardEvidenceRepository(conn).append(
            campaign_id=campaign.id,
            candidate_id=candidate.id,
            config=config,
            result=result,
            verdict="FAIL",
            recorded_at_utc="2026-08-22T00:00:00Z",
        )

    deps = dataclasses.replace(
        tester.deps(),
        true_walk_forward_fn=produce_wfo,
        causal_producer_fn=lambda **_kwargs: pytest.fail("causality ran after WFO FAIL"),
        final_oos_fn=lambda **_kwargs: pytest.fail("final OOS ran after WFO FAIL"),
    )
    outcome = _run(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        deps=deps,
        configs=configs,
    )

    assert outcome.kind is OutcomeKind.REJECTED_BY_GATE
    assert CandidateRepository(conn).get(candidate.candidate_id).state == (
        CandidateState.CANDIDATE_REJECTED.value
    )
    assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone() == (0,)


def test_profile_bound_staged_optimization_emits_selected_decisive_sidecar_before_gate(
    conn: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The real legacy BACKTESTED path writes its decisive page before its gate."""
    from rtb.optimization.config import PromotionPolicyV1
    from rtb.orchestrator.staged_optimization import run_staged_optimization
    from rtb.storage.evidence import ProfessionalAttemptRepository, StagedOptimizationRepository
    from tests.test_professional_evidence import _receipt

    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)

    class StopAfterStagedOptimizationPage(Exception):
        pass

    campaign = _make_campaign(conn, campaign_id="camp_staged_report", screening_opt_in=False)
    strategy = _register_strategy(conn, strategy_id="strat_staged_report", magic=970102)
    candidate = _make_candidate(
        conn, campaign=campaign, candidate_id="cand_staged_report", strategy=strategy
    )
    configs = dataclasses.replace(
        _configs(),
        execution_fidelity=None,
        true_walk_forward=ProfessionalWalkForwardConfig(
            WalkForwardMode.ANCHORED, 1, 20, 5, 5, max_fold_profit_share=1.0
        ),
    )
    candidate, _ = _advance_candidate(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        target=CandidateState.BACKTESTED,
        configs=configs,
    )
    _bind_professional_profile(conn, campaign, configs=configs)
    reports_root = tmp_path / "reports"
    policy = PromotionPolicyV1(
        quantum="0.01",
        normalization_bounds={"period": ("10", "20")},
        plateau_radius="1",
        plateau_epsilon="100",
        minimum_neighbours=0,
        shortlist_k=2,
        minimum_k=2,
        objective_name="mar-v1",
    )

    def produce_staged(**_kwargs: object):
        def execute(stage: str, point: dict[str, object], dispatch: object):
            score, metrics = {
                10: (3, {"net_profit": 100, "max_drawdown": 50, "total_trades": 20}),
                20: (9, {"net_profit": 400, "max_drawdown": 100, "total_trades": 45}),
            }[point["period"]]
            receipt = _receipt()
            if stage == "DECISIVE_MODEL4":
                score = metrics["net_profit"] / metrics["max_drawdown"]
            if stage == "SCREENING_MODEL1_M1_OHLC":
                reservation = dataclasses.replace(
                    receipt.reservation_identity, attempt_nonce=dispatch.dispatch_id[:32]
                )
                receipt = dataclasses.replace(
                    receipt,
                    reservation_identity=reservation,
                    post_run_evidence=dataclasses.replace(
                        receipt.post_run_evidence,
                        reservation_sha256=reservation.canonical_sha256(),
                    ),
                )
                return (
                    {"objective": score, "selectable": True, "metrics": metrics},
                    json.loads(receipt.canonical_json()),
                )
            parameters_json = json.dumps(point, sort_keys=True, separators=(",", ":"))
            professional_ordinal = int(json.loads(dispatch.identity_json)["professional_ordinal"])
            reservation = dataclasses.replace(
                receipt.reservation_identity,
                candidate_id=candidate.candidate_id,
                campaign_id=campaign.campaign_id,
                requested_parameters_json=parameters_json,
                requested_window_from_utc="2025-01-01T00:00:00Z",
                requested_window_to_utc="2025-02-01T00:00:00Z",
                attempt_nonce=hashlib.sha256(
                    f"{candidate.candidate_id}:optimization:{professional_ordinal}".encode()
                ).hexdigest()[:32],
            )
            receipt = dataclasses.replace(
                receipt,
                reservation_identity=reservation,
                post_run_evidence=dataclasses.replace(
                    receipt.post_run_evidence,
                    reservation_sha256=reservation.canonical_sha256(),
                    effective_parameters_json=parameters_json,
                    actual_window_from_utc=reservation.requested_window_from_utc,
                    actual_window_to_utc=reservation.requested_window_to_utc,
                ),
            )
            attempts = ProfessionalAttemptRepository(conn)
            attempt = attempts.reserve_durable(
                candidate_id=candidate.id,
                stage="optimization",
                ordinal=professional_ordinal,
                identity=reservation,
                dispatched_at_utc="2026-08-14T00:00:00Z",
            )
            claim = hashlib.sha256(f"claim:{attempt.attempt_id}".encode()).hexdigest()
            attempts.claim_execution_durable(
                attempt.attempt_id,
                claim_token=claim,
                claimed_at_utc="2026-08-14T00:00:01Z",
            )
            attempt = attempts.commit(
                attempt.attempt_id,
                outcome_json=json.dumps(
                    {**metrics, "status": "completed"}, sort_keys=True, separators=(",", ":")
                ),
                verdict="PASS",
                receipt=receipt,
                committed_at_utc="2026-08-14T00:00:03Z",
                execution_claim_token=claim,
            )
            return (
                {
                    "attempt_id": attempt.attempt_id,
                    "attempt_outcome_sha256": hashlib.sha256(
                        (attempt.outcome_json or "").encode()
                    ).hexdigest(),
                    "metrics": metrics,
                    "objective": score,
                    "receipt_sha256": receipt.canonical_sha256(),
                    "reservation_sha256": reservation.canonical_sha256(),
                    "selectable": True,
                },
                json.loads(receipt.canonical_json()),
            )

        receipt = _receipt()
        return run_staged_optimization(
            StagedOptimizationRepository(conn),
            candidate_id=candidate.id,
            points=({"period": 10}, {"period": 20}),
            policy=policy,
            execute=execute,
            now_fn=lambda: "2026-09-01T00:00:00Z",
            decisive_context={
                "profile_sha256": receipt.requested_profile_sha256,
                "window_from_utc": "2025-01-01T00:00:00Z",
                "window_to_utc": "2025-02-01T00:00:00Z",
            },
        )

    def stop_at_gate(*_args: object, **_kwargs: object) -> None:
        pages = list((reports_root / candidate.candidate_id).glob("optimization-*.html"))
        assert len(pages) == 1
        sidecar = json.loads(pages[0].with_suffix(".metrics.json").read_text(encoding="utf-8"))
        assert sidecar["trade_count"] == 45
        assert sidecar["return_to_max_drawdown"] == 4.0
        raise StopAfterStagedOptimizationPage

    monkeypatch.setattr("rtb.orchestrator.driver.evaluate_staged_optimization_gate", stop_at_gate)
    with pytest.raises(StopAfterStagedOptimizationPage):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            configs=configs,
            deps=dataclasses.replace(
                FakeTester([]).deps(),
                optimization_fn=produce_staged,
                report_sink=ReportWriter(reports_root),
            ),
            retry_policy=RetryPolicy(max_attempts=1),
        )
    assert CandidateRepository(conn).get(candidate.candidate_id).state == (
        CandidateState.BACKTESTED.value
    )


def test_profile_bound_funnel_emits_selected_persisted_point_sidecar_before_gate(
    conn: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The real BACKTESTED funnel path writes its page before its gate."""
    from rtb.optimization.config import PromotionPolicyV1
    from rtb.orchestrator.staged_optimization import run_funnel_selection
    from rtb.storage.evidence import StagedOptimizationRepository
    from tests.test_professional_evidence import _receipt

    class StopAfterFunnelPage(Exception):
        pass

    campaign = _make_campaign(conn, campaign_id="camp_funnel_report", screening_opt_in=True)
    strategy = _register_strategy(conn, strategy_id="strat_funnel_report", magic=970101)
    candidate = _make_candidate(
        conn, campaign=campaign, candidate_id="cand_funnel_report", strategy=strategy
    )
    configs = dataclasses.replace(
        _configs(),
        execution_fidelity=ExecutionFidelityPolicy(),
        true_walk_forward=ProfessionalWalkForwardConfig(
            WalkForwardMode.ANCHORED, 1, 20, 5, 5, max_fold_profit_share=1.0
        ),
    )
    candidate, _ = _advance_candidate(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        target=CandidateState.BACKTESTED,
        configs=configs,
    )
    _bind_professional_profile(conn, campaign, configs=configs)
    reports_root = tmp_path / "reports"
    sink = ReportWriter(reports_root)
    policy = PromotionPolicyV1(
        quantum="0.01",
        normalization_bounds={"period": ("10", "30")},
        plateau_radius="1",
        plateau_epsilon="100",
        minimum_neighbours=0,
        shortlist_k=2,
        minimum_k=2,
        objective_name="mar-v1",
    )

    def produce_funnel(**_kwargs: object):
        def execute(stage: str, point: dict[str, object], _dispatch: object):
            assert stage == "SCREENING_MODEL1_M1_OHLC"
            score, metrics = {
                10: (3, {"net_profit": 100, "max_drawdown": 50, "total_trades": 20}),
                20: (9, {"net_profit": 400, "max_drawdown": 100, "total_trades": 45}),
                30: (2, {"net_profit": 50, "max_drawdown": 25, "total_trades": 10}),
            }[point["period"]]
            receipt = _receipt()
            reservation = dataclasses.replace(
                receipt.reservation_identity, attempt_nonce=_dispatch.dispatch_id[:32]
            )
            receipt = dataclasses.replace(
                receipt,
                reservation_identity=reservation,
                post_run_evidence=dataclasses.replace(
                    receipt.post_run_evidence,
                    reservation_sha256=reservation.canonical_sha256(),
                ),
            )
            return (
                {"objective": score, "selectable": True, "metrics": metrics},
                json.loads(receipt.canonical_json()),
            )

        return run_funnel_selection(
            StagedOptimizationRepository(conn),
            candidate_id=candidate.id,
            points=({"period": 10}, {"period": 20}, {"period": 30}),
            policy=policy,
            execute=execute,
            now_fn=lambda: "2026-09-01T00:00:00Z",
        )

    def stop_at_gate(*_args: object, **_kwargs: object) -> None:
        pages = list((reports_root / candidate.candidate_id).glob("optimization-*.html"))
        assert len(pages) == 1
        sidecar = json.loads(pages[0].with_suffix(".metrics.json").read_text(encoding="utf-8"))
        assert sidecar["trade_count"] == 45
        assert sidecar["return_to_max_drawdown"] == 4.0
        raise StopAfterFunnelPage

    monkeypatch.setattr("rtb.orchestrator.driver.evaluate_funnel_selection_gate", stop_at_gate)
    with pytest.raises(StopAfterFunnelPage):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            configs=configs,
            deps=dataclasses.replace(
                FakeTester([]).deps(), optimization_fn=produce_funnel, report_sink=sink
            ),
            retry_policy=RetryPolicy(max_attempts=1),
        )


def test_pre_oos_sensitivity_pass_emits_once_before_walk_forward_continuation(
    conn: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The initial pre-OOS measurement emits before later replay is reachable."""
    class StopAfterPreOosSensitivity(Exception):
        pass

    campaign, candidate, strategy, _ = _setup(
        conn, name="pre_oos_sensitivity_report", entry_state=CandidateState.OPTIMIZED
    )
    reports_root = tmp_path / "reports"

    class PreGateReportWriter:
        def __init__(self) -> None:
            self.writer = ReportWriter(reports_root)

        def emit_sensitivity(self, view: object) -> object:
            assert SensitivityResultRepository(conn).get(candidate.id) is None
            assert CandidateRepository(conn).get(candidate.candidate_id).state == "OPTIMIZED"
            return self.writer.emit_sensitivity(view)

    def stop_at_continuation(*_args: object, **_kwargs: object) -> None:
        pages = list((reports_root / candidate.candidate_id).glob("sensitivity-*.html"))
        assert len(pages) == 1
        persisted = SensitivityResultRepository(conn).get(candidate.id)
        assert persisted is not None and persisted.passed is True
        assert CandidateRepository(conn).get(candidate.candidate_id).state == "OPTIMIZED"
        raise StopAfterPreOosSensitivity

    monkeypatch.setattr("rtb.orchestrator.driver._measure_walk_forward", stop_at_continuation)
    with pytest.raises(StopAfterPreOosSensitivity):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            deps=dataclasses.replace(
                FakeTester([_make_profitable_report()]).deps(),
                report_sink=PreGateReportWriter(),
            ),
        )


def test_optimized_resume_reuses_persisted_sensitivity_page(
    conn: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """An interrupted PASS resume must not render the same evidence twice."""
    class StopAfterPreOosSensitivity(Exception):
        pass

    campaign, candidate, strategy, _ = _setup(
        conn, name="resume_pre_oos_sensitivity_report", entry_state=CandidateState.OPTIMIZED
    )
    reports_root = tmp_path / "reports"
    clock_tick = 0
    sensitivity_emissions = 0
    continuations = 0

    def report_clock() -> datetime:
        nonlocal clock_tick
        emitted_at = datetime(2026, 1, 1) + timedelta(seconds=clock_tick)
        clock_tick += 1
        return emitted_at

    class RecordingReportWriter:
        def __init__(self) -> None:
            self.writer = ReportWriter(reports_root, clock=report_clock)

        def emit_sensitivity(self, view: object) -> object:
            nonlocal sensitivity_emissions
            sensitivity_emissions += 1
            return self.writer.emit_sensitivity(view)

    def stop_at_continuation(*_args: object, **_kwargs: object) -> None:
        nonlocal continuations
        continuations += 1
        pages = list((reports_root / candidate.candidate_id).glob("sensitivity-*.html"))
        assert len(pages) == 1
        raise StopAfterPreOosSensitivity

    monkeypatch.setattr("rtb.orchestrator.driver._measure_walk_forward", stop_at_continuation)
    deps = dataclasses.replace(
        FakeTester([_make_profitable_report()]).deps(), report_sink=RecordingReportWriter()
    )
    for _ in range(2):
        with pytest.raises(StopAfterPreOosSensitivity):
            _run(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=deps)

    assert continuations == 2
    assert sensitivity_emissions == 1
    assert len(list((reports_root / candidate.candidate_id).glob("sensitivity-*.html"))) == 1


def test_profiled_sensitivity_fail_rejects_before_causality_and_final_oos(
    conn: sqlite3.Connection,
    tmp_path: Path,
) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn, name="profiled_sensitivity_rejects", entry_state=CandidateState.OPTIMIZED
    )
    config = ProfessionalWalkForwardConfig(
        WalkForwardMode.ANCHORED, 1, 20, 5, 5, max_fold_profit_share=1.0
    )
    configs = dataclasses.replace(_configs(), true_walk_forward=config)
    _bind_professional_profile(conn, campaign, configs=configs)

    def produce_wfo(**_kwargs: object) -> None:
        result = run_true_walk_forward(
            build_forward_windows("2020-01-01", "2021-06-01", config),
            select_fn=lambda w: FrozenSelection({}, w.train_from, w.train_to, "a" * 64),
            evaluate_fn=lambda *_: ForwardMetrics(1.0, 10),
        )
        TrueWalkForwardEvidenceRepository(conn).append(
            campaign_id=campaign.id,
            candidate_id=candidate.id,
            config=config,
            result=result,
            verdict="PASS",
            recorded_at_utc="2026-08-22T00:00:00Z",
        )

    tester = FakeTester([_make_losing_report()])
    deps = dataclasses.replace(
        tester.deps(),
        report_sink=ReportWriter(tmp_path),
        true_walk_forward_fn=produce_wfo,
        causal_producer_fn=lambda **_kwargs: pytest.fail("causality ran after sensitivity FAIL"),
        final_oos_fn=lambda **_kwargs: pytest.fail("final OOS ran after sensitivity FAIL"),
    )
    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=deps, configs=configs
    )

    assert outcome.kind is OutcomeKind.REJECTED_BY_GATE
    assert len(tester.calls) == 5
    assert len(list(tmp_path.rglob("sensitivity-*.html"))) == 1
    assert OOSResultRepository(conn).get(campaign.id) is None
    stored = SensitivityResultRepository(conn).get(candidate.id)
    assert stored is not None
    assert stored.passed is False


def test_profiled_true_wfo_inconclusive_is_not_redispatched_and_names_recovery(
    conn: sqlite3.Connection,
) -> None:
    """A persisted inconclusive true-WFO row is a write-once stop, not retry work."""
    campaign, candidate, strategy, _ = _setup(
        conn, name="profiled_true_wfo_inconclusive", entry_state=CandidateState.OPTIMIZED
    )
    config = ProfessionalWalkForwardConfig(
        WalkForwardMode.ANCHORED, 1, 20, 5, 5, max_fold_profit_share=1.0
    )
    configs = dataclasses.replace(_configs(), execution_fidelity=None, true_walk_forward=config)
    _bind_professional_profile(conn, campaign, configs=configs)
    result = run_true_walk_forward(
        build_forward_windows("2020-01-01", "2021-06-01", config),
        select_fn=lambda window: FrozenSelection(
            {"period": 10}, window.train_from, window.train_to, "a" * 64
        ),
        evaluate_fn=lambda *_: ForwardMetrics(1.0, 1),
    )
    TrueWalkForwardEvidenceRepository(conn).append(
        campaign_id=campaign.id,
        candidate_id=candidate.id,
        config=config,
        result=result,
        verdict="INCONCLUSIVE",
        recorded_at_utc="2026-08-22T00:00:00Z",
    )
    deps = dataclasses.replace(
        FakeTester([_make_profitable_report()]).deps(),
        true_walk_forward_fn=lambda **_kwargs: pytest.fail("re-dispatched true WFO"),
        causal_producer_fn=lambda **_kwargs: pytest.fail("causality ran after INCONCLUSIVE"),
        final_oos_fn=lambda **_kwargs: pytest.fail("final OOS ran after INCONCLUSIVE"),
    )

    outcome = _run(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        deps=deps,
        configs=configs,
    )

    assert outcome.kind is OutcomeKind.INCONCLUSIVE
    assert outcome.attempts == 1
    assert outcome.final_state == CandidateState.OPTIMIZED.value


def test_profiled_driver_refuses_missing_wfo_before_causal_producer(
    conn: sqlite3.Connection,
) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn,
        name="causal_refusal",
        entry_state=CandidateState.OPTIMIZED,
    )
    _bind_professional_profile(conn, campaign)
    tester = FakeTester([_make_profitable_report()])
    deps = dataclasses.replace(
        tester.deps(),
        causal_producer_fn=lambda **_kwargs: (_ for _ in ()).throw(
            RuntimeError("authenticated evidence drift")
        ),
    )

    with pytest.raises(InputBindingError, match="requires true walk-forward"):
        _run(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=deps)
    assert tester.calls == []
    assert CandidateRepository(conn).get(candidate.candidate_id).state == "OPTIMIZED"


def test_legacy_driver_does_not_route_through_professional_producer(
    conn: sqlite3.Connection, tmp_path: Path,
) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn,
        name="causal_legacy",
        entry_state=CandidateState.OPTIMIZED,
    )
    tester = FakeTester([_make_losing_report()])
    deps = dataclasses.replace(
        tester.deps(),
        report_sink=ReportWriter(tmp_path),
        causal_producer_fn=lambda **_kwargs: pytest.fail("legacy route used producer"),
    )

    outcome = _run(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=deps)

    assert outcome.kind is OutcomeKind.REJECTED_BY_GATE
    assert len(tester.calls) == 5
    assert len(list(tmp_path.rglob("sensitivity-*.html"))) == 1
    assert OOSResultRepository(conn).get(campaign.id) is None


def test_profiled_resume_refuses_legacy_unbound_oos_without_redispatch(
    conn: sqlite3.Connection,
) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn,
        name="legacy_unbound_profiled_oos",
        entry_state=CandidateState.OPTIMIZED,
    )
    _bind_professional_profile(conn, campaign)
    report = _make_profitable_report()
    ingest_report(
        conn,
        report,
        StrategyBinding(
            strategy.strategy_id,
            strategy.version,
            strategy.magic_number,
            "EURUSD",
            "M15",
        ),
        ingested_at_utc="2026-08-19T00:00:00Z",
        candidate_stage=CandidateStageBinding(
            candidate.id,
            "out-of-sample",
            "2026-08-19T00:00:00Z",
        ),
    )
    tester = FakeTester([report])

    with pytest.raises(InputBindingError, match="requires true walk-forward"):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            deps=tester.deps(),
        )
    assert tester.calls == []


# --- Phase 2: state-dispatch loop, happy-path steps ---------------------


def test_smoke_test_passed_step_ingests_and_records_backtest(conn: sqlite3.Connection) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn, name="smoke", entry_state=CandidateState.SMOKE_TEST_PASSED
    )
    # call 0: the smoke-test backtest itself; calls 1..3: the real
    # BACKTESTED -> OPTIMIZED grid (change `phase-9b-candidate-
    # optimization`); everything after: the normal zero-drawdown report,
    # repeated forever.
    fake = FakeTester(
        [_make_profitable_report()]
        + [_optimization_probe_report()] * _OPTIMIZATION_GRID_SIZE
        + [_make_profitable_report()]
    )

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps()
    )

    assert outcome.kind is OutcomeKind.APPROVED
    assert fake.calls[0].symbol == "EURUSD"
    assert fake.calls[0].period == "M15"
    assert fake.calls[0].from_date == date(2020, 1, 1)
    assert fake.calls[0].to_date == date(2021, 1, 1)
    assert fake.calls[0].inputs == _PARAMS
    # The full in-sample measurement is exploratory M1, never a decisive Model4 run.
    assert fake.calls[0].model is None
    assert conn.execute("SELECT COUNT(*) FROM backtests").fetchone()[0] >= 1


def test_backtested_step_runs_optimization_and_gates_optimized(conn: sqlite3.Connection) -> None:
    """Change `phase-9b-candidate-optimization`: the `BACKTESTED` step
    now runs the real in-sample optimization engine (dispatching one
    `run_backtest_fn` call per cross-product grid point over the
    TRAINING window) and gates `OPTIMIZED` through
    `evaluate_optimization_gate()` -- never a bare `transition()` stamp."""
    campaign, candidate, strategy, _ = _setup(
        conn, name="backtested", entry_state=CandidateState.BACKTESTED
    )
    before = len(TransitionLogRepository(conn).list_for_campaign(campaign.id))
    # calls 0..2: the real optimization grid; everything after: the
    # normal zero-drawdown report, repeated forever.
    fake = FakeTester(
        [_optimization_probe_report()] * _OPTIMIZATION_GRID_SIZE + [_make_profitable_report()]
    )

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps()
    )

    assert outcome.kind is OutcomeKind.APPROVED
    log = TransitionLogRepository(conn).list_for_campaign(campaign.id)
    new_entries = log[before:]
    optimized_entry = next(e for e in new_entries if e.to_state == CandidateState.OPTIMIZED.value)
    assert "optimization:pass=1" in optimized_entry.reason
    rows = OptimizationResultRepository(conn).list_for_candidate(candidate.id)
    assert len(rows) == 1
    assert rows[0].pass_number == 1
    assert rows[0].passed is True
    # EVERY grid-point dispatch (not merely the first) is over the
    # TRAINING window, never OOS -- Judgment Day FIX-3: the prior
    # `fake.calls[: len(rows)]` slice (`len(rows) == 1`, one
    # `optimization_results` row per PASS, not per grid point) only ever
    # checked the FIRST of the `_OPTIMIZATION_GRID_SIZE` grid dispatches.
    grid_calls = fake.calls[:_OPTIMIZATION_GRID_SIZE]
    assert len(grid_calls) == _OPTIMIZATION_GRID_SIZE
    assert all(call.from_date == date(2020, 1, 1) for call in grid_calls)
    assert all(call.to_date == date(2021, 1, 1) for call in grid_calls)
    assert all(call.from_date != date(2021, 6, 1) for call in grid_calls)
    assert all(call.to_date != date(2022, 1, 1) for call in grid_calls)
    # Every exploration-grid point uses the closed funnel's M1 model.
    assert all(call.model is None for call in grid_calls)


def test_backtested_through_optimized_downstream_dispatches_use_optimized_params(
    conn: sqlite3.Connection,
) -> None:
    """Judgment Day FIX-4: the prior stale-params regression test
    (`test_optimized_step_ingests_oos_and_threads_backtest_id`) entered
    the pipeline ALREADY at `OPTIMIZED` (staged externally via
    `_advance_candidate()`, which itself calls
    `evaluate_optimization_gate()` BEFORE this call ever starts) -- so
    `candidate.params_json` was ALREADY the optimized best point before
    `run_candidate_pipeline()` was even invoked, and a reverted
    driver.py:500 capture-once bug (`params = json.loads(candidate.
    params_json)`, read ONCE before the dispatch loop) would have
    captured that SAME already-optimized value and passed either way.

    THIS test instead drives a candidate from `BACKTESTED` THROUGH this
    call's OWN real optimization step (which mutates `params_json` to
    the selected best point INSIDE this call) -- so a reverted
    capture-once bug would keep dispatching the STALE pre-loop original
    `_PARAMS` to every step after it, never the freshly-recorded
    optimized best; this test would then fail on the `!= _PARAMS`
    assertions below."""
    campaign, candidate, strategy, _ = _setup(
        conn, name="downstream_optimized_params", entry_state=CandidateState.BACKTESTED
    )
    fake = FakeTester(
        [_optimization_probe_report()] * _OPTIMIZATION_GRID_SIZE + [_make_profitable_report()]
    )

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps()
    )

    assert outcome.kind is OutcomeKind.APPROVED
    latest = OptimizationResultRepository(conn).latest_passed(candidate.id)
    assert latest is not None
    best_params = json.loads(latest.best_params_json)
    assert best_params != _PARAMS

    # The OOS backtest and every walk-forward fold dispatch the SAME
    # `inputs` for every call (no per-fold parameter variation) -- these
    # must equal the OPTIMIZED best_params, never the stale original.
    sensitivity_count = len(generate_perturbation_grid(best_params, _configs().sensitivity))
    oos_index = _OPTIMIZATION_GRID_SIZE + sensitivity_count
    oos_call = fake.calls[oos_index]
    # Select WFO calls by their generated windows rather than by a brittle
    # positional slice: a prior test accidentally included a non-WFO call.
    wf_windows = generate_fold_windows(
        campaign.train_start_utc, campaign.oos_start_utc, _configs().walk_forward
    )
    wf_ranges = {
        (date.fromisoformat(window.from_date), date.fromisoformat(window.to_date))
        for window in wf_windows
    }
    wf_calls = [call for call in fake.calls if (call.from_date, call.to_date) in wf_ranges]
    assert len(wf_calls) == len(wf_windows)
    assert oos_call.inputs == best_params
    assert oos_call.inputs != _PARAMS
    assert all(call.inputs == best_params for call in wf_calls)
    assert all(call.inputs != _PARAMS for call in wf_calls)

    # The sensitivity grid's own BASELINE point (index 0, offset 0 --
    # `dict(base_params)` verbatim, per `generate_perturbation_grid()`)
    # is the call immediately after the walk-forward folds -- it must be
    # generated around the OPTIMIZED best_params, never the stale
    # original (the OTHER sensitivity points deliberately PERTURB away
    # from that base, so only the baseline point is an exact-equality
    # check here).
    sensitivity_baseline_call = fake.calls[_OPTIMIZATION_GRID_SIZE]
    assert sensitivity_baseline_call.inputs == best_params
    assert sensitivity_baseline_call.inputs != _PARAMS
    # Classic WFO and sensitivity are selection-only M1 work. Monte Carlo
    # dispatches no tester work: its evidence comes from persisted deals.
    assert [call.model for call in wf_calls] == [None] * len(wf_windows)
    sensitivity_calls = fake.calls[
        _OPTIMIZATION_GRID_SIZE : _OPTIMIZATION_GRID_SIZE + sensitivity_count
    ]
    assert len(sensitivity_calls) == sensitivity_count
    assert all(call.model is None for call in sensitivity_calls)


def test_backtested_step_point_execution_failure_is_inconclusive_no_mutation(
    conn: sqlite3.Connection,
) -> None:
    """Task 2.26: a per-point `run_backtest_fn` failure during the
    optimization step classifies as `OptimizationPointExecutionError`
    (`RETRYABLE`) -- exhausted retries return `INCONCLUSIVE`, the
    candidate stays `BACKTESTED`, no `optimization_results` row is ever
    written."""
    campaign, candidate, strategy, _ = _setup(
        conn, name="backtested_fail", entry_state=CandidateState.BACKTESTED
    )
    fake = FakeTester([BacktestError("simulated tester crash")])

    outcome = _run(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        deps=fake.deps(),
        retry_policy=RetryPolicy(max_attempts=1),
    )

    assert outcome.kind is OutcomeKind.INCONCLUSIVE
    assert outcome.stopped_at == CandidateState.BACKTESTED.value
    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.BACKTESTED.value
    assert OptimizationResultRepository(conn).list_for_candidate(candidate.id) == ()


def _make_losing_report(
    *, n_trades: int = 40, net_profit: float = -400.0, max_drawdown: float = 50.0
) -> BacktestReport:
    """A report the optimization objective can never select: a REAL
    measured loss (`net_profit < 0`) with a REAL drawdown. Only
    `report.metrics` is read by the optimization step (the per-point
    dispatch never ingests deals), so the deal list is deliberately
    empty -- keeping this fixture from being mistaken for one that can
    also feed the downstream robustness gates."""
    metrics = BacktestMetrics(
        total_net_profit=net_profit,
        gross_profit=0.0,
        gross_loss=net_profit,
        profit_factor=0.0,
        expected_payoff=net_profit / max(n_trades, 1),
        total_trades=n_trades,
        max_drawdown=max_drawdown,
        max_drawdown_percent=5.0,
    )
    return BacktestReport(metrics=metrics, deals=())


def test_backtested_step_wholly_unprofitable_grid_is_rejected_not_inconclusive(
    conn: sqlite3.Connection,
) -> None:
    """PINS the verdict half of the `NoSelectablePointError` split: when
    EVERY optimization grid point was measured (40 trades against a
    floor of 10) and every one of them lost money, the factory has a
    real answer -- the candidate is unprofitable. It must reach the
    terminal `CANDIDATE_REJECTED` state and be reported
    `REJECTED_BY_GATE`, never `INCONCLUSIVE`.

    Before the split this exact grid returned `INCONCLUSIVE` with the
    candidate parked at `BACKTESTED` forever (observed live on three
    real strategies), so unprofitable candidates accumulated instead of
    terminating. `BACKTESTED -> CANDIDATE_REJECTED` was ALREADY a
    legal edge in `CANDIDATE_TRANSITIONS`; no state and no edge was
    invented for this."""
    campaign, candidate, strategy, _ = _setup(
        conn, name="opt_all_unprofitable", entry_state=CandidateState.BACKTESTED
    )
    before = len(TransitionLogRepository(conn).list_for_campaign(campaign.id))
    fake = FakeTester([_make_losing_report()])

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps()
    )

    assert outcome.kind is OutcomeKind.REJECTED_BY_GATE
    assert outcome.final_state == CandidateState.CANDIDATE_REJECTED.value
    assert outcome.stopped_at == CandidateState.BACKTESTED.value
    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.CANDIDATE_REJECTED.value
    # No `optimization_results` row: there is no `OptimizationResult` on
    # this path at all -- the builder raised instead of returning one,
    # so the gate (the sole writer of that table) never ran.
    assert OptimizationResultRepository(conn).list_for_candidate(candidate.id) == ()
    new_entries = TransitionLogRepository(conn).list_for_campaign(campaign.id)[before:]
    rejection = next(
        e for e in new_entries if e.to_state == CandidateState.CANDIDATE_REJECTED.value
    )
    assert rejection.from_state == CandidateState.BACKTESTED.value
    assert "all_points_unprofitable" in rejection.reason
    # Exactly `_OPTIMIZATION_GRID_SIZE` dispatches: the whole grid ran,
    # then the pipeline stopped. Nothing downstream of the optimization
    # step was ever dispatched for a rejected candidate.
    assert len(fake.calls) == _OPTIMIZATION_GRID_SIZE


def test_backtested_step_unmeasured_grid_is_still_inconclusive(
    conn: sqlite3.Connection,
) -> None:
    """PINS the OTHER half: too few trades per point is an absence of
    evidence, not a verdict. The candidate keeps the safe-retry property
    `NoSelectablePointError`'s docstring has always claimed -- it stays
    `BACKTESTED`, no `optimization_results` row is written, and the
    outcome is `INCONCLUSIVE`.

    Note every point here ALSO satisfies `net_profit <= 0`: a 1-trade
    point that lost. Only the evidence floor separates this from the
    rejection case above, which is exactly why the floor is part of the
    verdict predicate."""
    campaign, candidate, strategy, _ = _setup(
        conn, name="opt_unmeasured", entry_state=CandidateState.BACKTESTED
    )
    fake = FakeTester([_make_losing_report(n_trades=1, net_profit=-10.0)])

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps()
    )

    assert outcome.kind is OutcomeKind.INCONCLUSIVE
    assert outcome.stopped_at == CandidateState.BACKTESTED.value
    assert "NoSelectablePointError" in outcome.failure
    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.BACKTESTED.value
    assert OptimizationResultRepository(conn).list_for_candidate(candidate.id) == ()


def test_backtested_step_mixed_grid_is_inconclusive_not_rejected(
    conn: sqlite3.Connection,
) -> None:
    """PINS the MIXED grid, the case the fix must fail SAFE on: one
    measured loser, one unmeasured point, one point whose drawdown is
    degenerate. Zero points are selectable either way, but the grid does
    not carry a unanimous verdict, so the driver must report
    `INCONCLUSIVE` and leave the candidate at `BACKTESTED` -- claiming a
    rejection it cannot support is the worse error."""
    campaign, candidate, strategy, _ = _setup(
        conn, name="opt_mixed", entry_state=CandidateState.BACKTESTED
    )
    fake = FakeTester(
        [
            _make_losing_report(n_trades=40),  # measured loss
            _make_losing_report(n_trades=1),  # unmeasured
            _make_losing_report(n_trades=40, max_drawdown=0.0),  # degenerate drawdown
        ]
    )

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps()
    )

    assert outcome.kind is OutcomeKind.INCONCLUSIVE
    assert outcome.stopped_at == CandidateState.BACKTESTED.value
    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.BACKTESTED.value
    assert OptimizationResultRepository(conn).list_for_candidate(candidate.id) == ()


def test_optimization_evidence_error_fails_closed_as_inconclusive_not_crash(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Judgment Day FIX-1, defense-in-depth: a GENUINELY-mismatched
    `OptimizationResult.base_params` (simulated tamper/corruption --
    distinct from the float-reconstruction bug the root-cause fix
    eliminates) raises `OptimizationEvidenceError` from
    `evaluate_optimization_gate()`'s evidence guard. Classified
    `NONRETRYABLE_INCONCLUSIVE` (`rtb.orchestrator.models`) so
    `run_candidate_pipeline()` returns a clean `INCONCLUSIVE` outcome
    -- candidate left at `BACKTESTED`, no mutation -- instead of letting
    the guard's typed error crash out of this function uncaught."""
    import dataclasses

    campaign, candidate, strategy, _ = _setup(
        conn, name="opt_evidence_corrupt", entry_state=CandidateState.BACKTESTED
    )

    import rtb.orchestrator.driver as driver_module

    real_run_optimization = driver_module.run_optimization

    def _tampered_run_optimization(*args, **kwargs):
        result = real_run_optimization(*args, **kwargs)
        return dataclasses.replace(result, base_params={"period": 999.0})

    monkeypatch.setattr(driver_module, "run_optimization", _tampered_run_optimization)

    fake = FakeTester([_optimization_probe_report()] * _OPTIMIZATION_GRID_SIZE)

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps()
    )

    assert outcome.kind is OutcomeKind.INCONCLUSIVE
    assert outcome.stopped_at == CandidateState.BACKTESTED.value
    assert "OptimizationEvidenceError" in outcome.failure
    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.BACKTESTED.value
    assert OptimizationResultRepository(conn).list_for_candidate(candidate.id) == ()


def test_legacy_driver_oos_binds_the_single_supervised_job_evidence(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn, name="legacy_oos_job_binding", entry_state=CandidateState.OPTIMIZED
    )
    job_id = _supervise_oos_driver(conn, monkeypatch, campaign, candidate)
    tester = FakeTester([_make_profitable_report()])

    outcome = _run(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=tester.deps())

    oos = OOSResultRepository(conn).get(campaign.id)
    assert outcome.oos_backtest_id == oos.backtest_id
    assert sum(
        call.from_date == date(2021, 6, 1) and call.to_date == date(2022, 1, 1)
        for call in tester.calls
    ) == 1
    assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone() == (1,)
    assert conn.execute(
        "SELECT operator_job_id,campaign_id,candidate_id,oos_result_id FROM operator_job_oos_bindings"
    ).fetchall() == [(job_id, campaign.id, candidate.id, oos.id)]


@pytest.mark.parametrize("verdict", ["PASS", "FAIL", "INCONCLUSIVE"])
def test_opt_in_true_wfo_follows_revalidation_before_oos(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch, verdict: str
) -> None:
    candidate, campaign, strategy, configs = _setup_persisted_m1_robustness_for_screening(
        conn, monkeypatch, name="true_wfo_" + verdict.lower(), screening_opt_in=False,
        funnel_stage=True,
    )
    calls: list[str] = []
    config = configs.true_walk_forward
    assert config is not None
    windows = build_forward_windows("2020-01-01", "2021-06-01", config)
    result = run_true_walk_forward(
        windows,
        select_fn=lambda window: FrozenSelection(
            {"period": 10}, window.train_from, window.train_to, "a" * 64
        ),
        evaluate_fn=lambda *_: ForwardMetrics(-1.0 if verdict == "FAIL" else 1.0,
                                              0 if verdict == "INCONCLUSIVE" else 10),
    )
    def produce(**_kwargs):
        calls.append("wfo")
        TrueWalkForwardEvidenceRepository(conn).append(
            campaign_id=campaign.id, candidate_id=candidate.id, config=config, result=result,
            verdict=verdict, recorded_at_utc="2026-08-22T00:00:00Z",
        )
    def revalidate(**_kwargs):
        calls.append("revalidation")
        return RevalidationOutcome("PASS", candidate.params_json, 1)
    def final(**_kwargs):
        calls.append("final-oos")
        raise SystemExit("final reached")
    monkeypatch.setattr("rtb.orchestrator.driver._selected_revalidation_backtest_id",
                        lambda *_a, **_k: None)
    monkeypatch.setattr("rtb.orchestrator.driver.require_oos_causality_precondition",
                        lambda *_a, **_k: None)
    monkeypatch.setattr("rtb.campaign.service.require_oos_causality_precondition",
                        lambda *_a, **_k: None)
    monkeypatch.setattr("rtb.campaign.pipeline.require_authenticated_true_walk_forward_failure",
                        lambda *_a, **_k: result)
    monkeypatch.setattr("rtb.orchestrator.driver.require_authenticated_true_walk_forward_result",
                        lambda *_a, **_k: result)
    deps = dataclasses.replace(FakeTester([]).deps(), revalidation_producer_fn=revalidate,
                               true_walk_forward_fn=produce, final_oos_fn=final)
    if verdict == "PASS":
        with pytest.raises(SystemExit, match="final reached"):
            _run(conn, campaign=campaign, candidate=candidate, strategy=strategy,
                 configs=configs, deps=deps)
        assert calls == ["revalidation", "wfo", "final-oos"]
    else:
        outcome = _run(conn, campaign=campaign, candidate=candidate, strategy=strategy,
                       configs=configs, deps=deps)
        assert calls == ["revalidation", "wfo"]
        assert outcome.kind is (OutcomeKind.REJECTED_BY_GATE if verdict == "FAIL"
                                else OutcomeKind.INCONCLUSIVE)
        assert CandidateRepository(conn).get(candidate.candidate_id).state == (
            "CANDIDATE_REJECTED" if verdict == "FAIL" else "OPTIMIZED"
        )
        assert OOSResultRepository(conn).get(campaign.id) is None
        if verdict == "INCONCLUSIVE":
            repeated = _run(
                conn, campaign=campaign, candidate=CandidateRepository(conn).get(candidate.candidate_id),
                strategy=strategy, configs=configs, deps=deps,
            )
            assert repeated.kind is OutcomeKind.INCONCLUSIVE
            assert calls == ["revalidation", "wfo", "revalidation"]
            assert OOSResultRepository(conn).get(campaign.id) is None


def test_profiled_funnel_driver_oos_binds_once_and_resume_does_not_redispatch(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    class StopAfterOos(Exception):
        pass

    candidate, campaign, strategy, configs = _setup_persisted_m1_robustness_for_screening(
        conn, monkeypatch, name="profiled_oos_job_binding", screening_opt_in=True
    )
    ScreeningRepository(conn).record(
        candidate_id=candidate.id, campaign_id=campaign.id, decision="continue",
        actor="operator", recorded_at_utc="2020-01-03T00:00:00Z",
    )
    job_id = _supervise_oos_driver(conn, monkeypatch, campaign, candidate)
    import rtb.orchestrator.driver as driver_module

    # This isolated OOS-owner test supplies a synthetic revalidation callback;
    # real selected retention is covered by the authenticated full-chain test.
    retained: list[bool] = []
    monkeypatch.setattr(driver_module, "_selected_revalidation_backtest_id",
                        lambda *_a, **kwargs: retained.append(kwargs["require_report"]))
    final_oos_calls: list[str] = []
    monkeypatch.setattr("rtb.campaign.service.require_oos_causality_precondition", lambda *_a, **_k: None)
    monkeypatch.setattr(driver_module, "require_oos_causality_precondition", lambda *_a, **_k: None)
    # The receipt double is deliberately LEGACY-SHAPED -- no reservation and no
    # post-run evidence -- and this attempt keeps no raw bytes either (no capture,
    # no retained row, no report file). That PAIR is what lets the OOS projection
    # commit extension-free instead of failing a run whose evidence predates the
    # retention contract; filling those fields in here would delete the case this
    # test exists to hold.
    monkeypatch.setattr(driver_module.FinalOosRepository, "active_attempt", lambda *_a, **_k: SimpleNamespace(attempt_id="attempt"))
    monkeypatch.setattr(driver_module.ProfessionalAttemptRepository, "require_passing_attempt", lambda *_a, **_k: SimpleNamespace(receipt_json="{}", receipt_sha256="receipt", outcome_json="{}"))
    # LEGACY SHAPE, built faithfully: `post_run_evidence` is PRESENT with value `None`,
    # which is what an extension-free receipt carries (`TesterExecutionReceipt.
    # post_run_evidence: PostRunEvidence | None = None`). Omitting the attribute entirely
    # is not a legacy receipt -- it is a different object that no production reader can
    # consume. Nothing else is filled in: no reservation, no window, no raw bytes.
    monkeypatch.setattr(driver_module.TesterExecutionReceipt, "from_json", lambda *_a: SimpleNamespace(report_sha256="report", post_run_evidence=None))
    monkeypatch.setattr(driver_module.FinalOosRepository, "append_binding", lambda *_a, **_k: None)
    monkeypatch.setattr(driver_module, "_require_profiled_final_oos_binding", lambda *_a, **_k: None)
    monkeypatch.setattr(driver_module, "_step_out_of_sample_passed", lambda *_a, **_k: (_ for _ in ()).throw(StopAfterOos))
    deps = dataclasses.replace(
        FakeTester([]).deps(),
        revalidation_producer_fn=lambda **_: RevalidationOutcome("PASS", candidate.params_json, 1),
        final_oos_fn=lambda **_: final_oos_calls.append("final-oos") or _make_profitable_report(),
    )

    with pytest.raises(StopAfterOos):
        _run(conn, campaign=campaign, candidate=candidate, strategy=strategy, configs=configs, deps=deps)
    oos = OOSResultRepository(conn).get(campaign.id)
    assert retained == [False]
    assert final_oos_calls == ["final-oos"]
    assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone() == (1,)
    assert conn.execute("SELECT operator_job_id,campaign_id,candidate_id,oos_result_id FROM operator_job_oos_bindings").fetchall() == [(job_id, campaign.id, candidate.id, oos.id)]

    with pytest.raises(StopAfterOos):
        _run(conn, campaign=campaign, candidate=CandidateRepository(conn).get(candidate.candidate_id), strategy=strategy, configs=configs, deps=deps)
    assert final_oos_calls == ["final-oos"]
    assert conn.execute("SELECT COUNT(*) FROM operator_job_oos_bindings").fetchone() == (1,)


def test_optimized_step_ingests_oos_and_threads_backtest_id(conn: sqlite3.Connection) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn, name="optimized", entry_state=CandidateState.OPTIMIZED
    )
    fake = FakeTester([_make_profitable_report()])

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps()
    )

    assert outcome.kind is OutcomeKind.APPROVED
    assert outcome.oos_backtest_id is not None
    oos = OOSResultRepository(conn).get(campaign.id)
    assert oos.backtest_id == outcome.oos_backtest_id
    assert oos.passed is True
    grid = generate_perturbation_grid(json.loads(candidate.params_json), _configs().sensitivity)
    oos_call = fake.calls[len(grid) + WalkForwardConfig().n_folds]
    assert oos_call.from_date == date(2021, 6, 1)
    assert oos_call.to_date == date(2022, 1, 1)
    # Stale-params regression (change `phase-9b-candidate-optimization`,
    # task 2.23): `_advance_candidate()`'s OPTIMIZED-staging step records
    # a real `optimization_results` row whose `best_params_json` differs
    # from `_PARAMS` (the pre-loop original) -- the OOS step's dispatched
    # `inputs` MUST reflect that OPTIMIZED best, never the stale
    # `params = json.loads(candidate.params_json)` capture the driver.py
    # bug used to reuse.
    latest = OptimizationResultRepository(conn).latest_passed(candidate.id)
    assert latest is not None
    assert oos_call.inputs == json.loads(latest.best_params_json)
    assert oos_call.inputs != _PARAMS
    assert sum(
        call.from_date == date(2020, 1, 1) and call.to_date == date(2021, 1, 1)
        for call in fake.calls
    ) == len(grid)


def test_oos_step_crash_after_ingest_resumes_from_durable_provenance_without_redispatch(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A persisted OOS run is a resume marker even if its gate write fails.

    Ingest and the candidate/stage provenance row commit atomically. A
    crash immediately afterwards leaves the candidate OPTIMIZED, but a
    retry reuses the stored metrics instead of spending the OOS again.
    """
    campaign, candidate, strategy, _ = _setup(
        conn, name="oos_crash_resume", entry_state=CandidateState.OPTIMIZED
    )

    import rtb.orchestrator.driver as driver_module

    real_record_oos_result = driver_module.record_oos_result
    call_count = {"n": 0}

    def _crash_once_then_real(*args, **kwargs):
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise RuntimeError("simulated crash after ingest, before record_oos_result")
        return real_record_oos_result(*args, **kwargs)

    monkeypatch.setattr(driver_module, "record_oos_result", _crash_once_then_real)

    fake = FakeTester([_make_profitable_report()])

    with pytest.raises(RuntimeError, match="simulated crash"):
        _run(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps())

    # The gate mutation did not happen, but the completed run is durably
    # attributable and can therefore be resumed safely.
    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.OPTIMIZED.value
    assert OOSResultRepository(conn).get(campaign.id) is None
    assert conn.execute("SELECT COUNT(*) FROM backtests").fetchone()[0] == 6
    assert CandidateBacktestRepository(conn).get(candidate.id, "out-of-sample") == 6

    # Resume: no second OOS dispatch. The later calls belong to
    # walk-forward and sensitivity after the stored OOS verdict lands.
    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps()
    )

    assert outcome.kind is OutcomeKind.APPROVED
    oos_calls = [call for call in fake.calls if call.from_date == date(2021, 6, 1)]
    assert len(oos_calls) == 1
    assert oos_calls[0].to_date == date(2022, 1, 1)
    # One OOS run plus five context-distinct sensitivity points. The
    # identical fake report content must not collapse different inputs.
    assert conn.execute("SELECT COUNT(*) FROM backtests").fetchone()[0] == 6
    oos = OOSResultRepository(conn).get(campaign.id)
    assert oos is not None
    assert oos.candidate_id == candidate.id


def test_oos_ingest_and_candidate_stage_provenance_are_atomic(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn, name="oos_provenance_atomic", entry_state=CandidateState.OPTIMIZED
    )

    real_record = CandidateBacktestRepository.record

    def _fail_record(self, **kwargs):
        if kwargs["stage"] == "out-of-sample":
            raise RuntimeError("candidate-stage write failed")
        return real_record(self, **kwargs)

    monkeypatch.setattr(CandidateBacktestRepository, "record", _fail_record)
    fake = FakeTester([_make_profitable_report()])

    with pytest.raises(RuntimeError, match="candidate-stage write failed"):
        _run(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps())

    assert conn.execute("SELECT COUNT(*) FROM backtests").fetchone()[0] == 5
    assert CandidateBacktestRepository(conn).get(candidate.id, "out-of-sample") is None


def test_oos_pre_check_refuses_second_candidate_before_any_dispatch(
    conn: sqlite3.Connection,
) -> None:
    """Judgment Day Phase-9 consolidated audit, item 5 (MED): a
    campaign whose ONE OOS look is already locked by a DIFFERENT
    candidate must be refused BEFORE `_step_optimized()` ever
    dispatches/ingests a second OOS backtest -- `record_oos_result()`'s
    own write-once guard alone only fires AFTER that dispatch/ingest
    already durably persisted a fresh backtest + deals for the second
    candidate against a look that will never count, a research-
    integrity leak. `_step_optimized()` must now pre-check the lock and
    fail closed with the SAME `OOSWriteOnceViolationError`, with ZERO
    tester calls and no candidate-state mutation."""
    campaign = _make_campaign(conn, campaign_id="camp_oos_lock")
    strategy = _register_strategy(conn, strategy_id="strat_oos_lock", magic=930010)
    candidate_a = _make_candidate(
        conn, campaign=campaign, candidate_id="cand_oos_lock_a", strategy=strategy
    )
    candidate_b = _make_candidate(
        conn, campaign=campaign, candidate_id="cand_oos_lock_b", strategy=strategy
    )
    candidate_a, _ = _advance_candidate(
        conn,
        campaign=campaign,
        candidate=candidate_a,
        strategy=strategy,
        target=CandidateState.OPTIMIZED,
    )
    candidate_b, _ = _advance_candidate(
        conn,
        campaign=campaign,
        candidate=candidate_b,
        strategy=strategy,
        target=CandidateState.OPTIMIZED,
    )

    # Lock the campaign's ONE OOS look under candidate A alone -- a
    # real, PASSED ingested backtest, so the campaign stays ACTIVE (a
    # failed look would reject the campaign, masking the guard this
    # test targets behind an unrelated CampaignClosedError).
    now = _now_fn_factory(start="2020-05-01T00:00:00Z")
    binding = StrategyBinding(
        strategy_id=strategy.strategy_id,
        version=strategy.version,
        magic_number=strategy.magic_number,
        symbol="EURUSD",
        timeframe="M15",
    )
    ingest = ingest_report(conn, _make_profitable_report(), binding, ingested_at_utc=now())
    record_oos_result(
        conn,
        campaign=campaign,
        candidate=candidate_a,
        usage=_SAFE_USAGE,
        passed=True,
        backtest_id=ingest.backtest_id,
        metrics_json="{}",
        now_utc=now(),
    )

    fake = FakeTester([_make_profitable_report()])

    with pytest.raises(OOSWriteOnceViolationError):
        _run(conn, campaign=campaign, candidate=candidate_b, strategy=strategy, deps=fake.deps())

    assert fake.calls == []
    reloaded_b = CandidateRepository(conn).get(candidate_b.candidate_id)
    assert reloaded_b.state == CandidateState.OPTIMIZED.value


def test_legacy_oos_reservation_allows_only_one_concurrent_dispatch(tmp_path: Path) -> None:
    database = tmp_path / "oos-reservation.db"
    seed = db.connect(database)
    campaign = _make_campaign(seed, campaign_id="camp_oos_reservation")
    strategy = _register_strategy(seed, strategy_id="strat_oos_reservation", magic=930011)
    candidates = [
        _make_candidate(
            seed,
            campaign=campaign,
            candidate_id=f"cand_oos_reservation_{suffix}",
            strategy=strategy,
        )
        for suffix in ("a", "b")
    ]
    candidates = [
        _advance_candidate(
            seed,
            campaign=campaign,
            candidate=item,
            strategy=strategy,
            target=CandidateState.OPTIMIZED,
        )[0]
        for item in candidates
    ]
    seed.close()

    connections = [db.connect(database, check_same_thread=False) for _ in candidates]
    barrier = Barrier(2)

    def _reach_dispatch(connection: sqlite3.Connection, item: Candidate) -> int | None:
        barrier.wait()
        try:
            _reserve_legacy_oos_dispatch(
                connection,
                campaign=campaign,
                candidate=item,
                recorded_at_utc="2020-05-01T00:00:00Z",
            )
        except OOSWriteOnceViolationError:
            return None
        return item.id

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            reached = list(pool.map(_reach_dispatch, connections, candidates))
        winners = [candidate_id for candidate_id in reached if candidate_id is not None]
        assert len(winners) == 1
        owner = connections[0].execute(
            "SELECT candidate_id FROM oos_dispatch_owners WHERE campaign_id=?",
            (campaign.id,),
        ).fetchone()
        assert owner == (winners[0],)
    finally:
        for connection in connections:
            connection.close()


def test_legacy_oos_claim_serializes_same_candidate_and_releases(tmp_path: Path) -> None:
    database = tmp_path / "same-candidate-oos-claim.db"
    first = db.connect(database)
    campaign = _make_campaign(first, campaign_id="camp_same_candidate_claim")
    strategy = _register_strategy(first, strategy_id="strat_same_candidate_claim", magic=930012)
    candidate = _make_candidate(
        first,
        campaign=campaign,
        candidate_id="cand_same_candidate_claim",
        strategy=strategy,
    )
    second = db.connect(database)
    try:
        with _claim_legacy_oos_step(first, campaign=campaign, candidate=candidate):
            with pytest.raises(
                OOSWriteOnceViolationError, match="wait for it to finish, then re-drive"
            ):
                with _claim_legacy_oos_step(second, campaign=campaign, candidate=candidate):
                    pytest.fail("second legacy drive entered the active OOS step")
        with _claim_legacy_oos_step(second, campaign=campaign, candidate=candidate):
            pass
    finally:
        first.close()
        second.close()


def test_legacy_oos_refresh_uses_persisted_usage_before_dispatch(
    conn: sqlite3.Connection,
) -> None:
    """An exhausted candidate must not spend, ingest, or write the legacy OOS look."""
    campaign, candidate, strategy, _ = _setup(
        conn,
        name="legacy_oos_fresh_usage",
        entry_state=CandidateState.OPTIMIZED,
        limits={**_GENEROUS_LIMITS, "max_optimization_passes": 1},
    )
    conn.execute("UPDATE candidates SET optimization_passes=2 WHERE id=?", (candidate.id,))
    tester = FakeTester([_make_profitable_report()])

    with pytest.raises(CampaignLimitExceededError):
        _run(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=tester.deps())

    assert len(tester.calls) == len(generate_perturbation_grid(_PARAMS, _configs().sensitivity))
    assert all(call.from_date != date(2021, 6, 1) for call in tester.calls)
    assert CandidateBacktestRepository(conn).get(candidate.id, "out-of-sample") is None
    assert OOSResultRepository(conn).get(campaign.id) is None


def test_out_of_sample_passed_replays_walk_forward_without_tester_dispatch(
    conn: sqlite3.Connection,
) -> None:
    campaign, candidate, strategy, oos_backtest_id = _setup(
        conn, name="oos", entry_state=CandidateState.OUT_OF_SAMPLE_PASSED
    )
    fake = FakeTester([_make_profitable_report()])

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps()
    )

    assert outcome.kind is OutcomeKind.APPROVED
    wf = WalkForwardResultRepository(conn).get(candidate.id)
    assert wf is not None
    assert wf.passed is True
    assert fake.calls == []


def test_walk_forward_passed_reuses_unchanged_aggregate_without_redispatch(
    conn: sqlite3.Connection,
) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn, name="sens_partial_resume", entry_state=CandidateState.WALK_FORWARD_PASSED
    )
    before = SensitivityResultRepository(conn).get(candidate.id)
    assert before is not None
    fake = FakeTester([_make_profitable_report()])

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps()
    )

    assert outcome.kind is OutcomeKind.APPROVED
    assert fake.calls == []
    assert SensitivityResultRepository(conn).get(candidate.id) == before
    entries = TransitionLogRepository(conn).list_for_candidate(candidate.id)
    assert sum(entry.to_state == CandidateState.SENSITIVITY_PASSED.value for entry in entries) == 1


def test_walk_forward_resume_keeps_evidence_time_but_logs_transition_time(
    conn: sqlite3.Connection,
) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn, name="sens_timestamp_resume", entry_state=CandidateState.WALK_FORWARD_PASSED
    )
    evidence_before = SensitivityResultRepository(conn).get(candidate.id)
    assert evidence_before is not None
    evidence_time = evidence_before.recorded_at_utc
    transition_time = "2030-01-01T00:00:00Z"
    fake = FakeTester([_make_profitable_report()])

    outcome = _run(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        deps=fake.deps(),
        now_fn=lambda: transition_time,
    )

    assert outcome.kind is OutcomeKind.APPROVED
    assert fake.calls == []
    evidence_after = SensitivityResultRepository(conn).get(candidate.id)
    assert evidence_after is not None
    assert evidence_after.recorded_at_utc == evidence_time
    assert conn.execute(
        "SELECT COUNT(*) FROM sensitivity_results WHERE candidate_id = ?", (candidate.id,)
    ).fetchone()[0] == 1
    sensitivity_entries = [
        entry
        for entry in TransitionLogRepository(conn).list_for_candidate(candidate.id)
        if entry.to_state == CandidateState.SENSITIVITY_PASSED.value
    ]
    assert len(sensitivity_entries) == 1
    assert sensitivity_entries[0].occurred_at_utc == transition_time


def test_optimized_with_all_persisted_robustness_evidence_does_not_remeasure(
    conn: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class StopAfterRobustnessEvidence(Exception):
        pass

    campaign = _make_campaign(conn, campaign_id="camp_optimized_all_robustness_resume")
    strategy = _register_strategy(
        conn,
        strategy_id="strat_optimized_all_robustness_resume",
        magic=_stable_magic("optimized_all"),
    )
    candidate = _make_candidate(
        conn,
        campaign=campaign,
        candidate_id="cand_optimized_all_robustness_resume",
        strategy=strategy,
    )

    def stop_before_oos(*_args: object, **_kwargs: object) -> None:
        raise StopAfterRobustnessEvidence

    with monkeypatch.context() as setup_patch:
        setup_patch.setattr(f"{__name__}.record_oos_result", stop_before_oos)
        with pytest.raises(StopAfterRobustnessEvidence):
            _advance_candidate(
                conn,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                target=CandidateState.OUT_OF_SAMPLE_PASSED,
                configs=_configs(mc_seed=0),
            )

    candidate = CandidateRepository(conn).get(candidate.candidate_id)
    assert candidate.state == CandidateState.OPTIMIZED.value
    assert SensitivityResultRepository(conn).get(candidate.id) is not None
    assert WalkForwardResultRepository(conn).get(candidate.id) is not None
    assert MonteCarloResultRepository(conn).get(candidate.id) is not None
    producer_calls = {"sensitivity": 0, "walk_forward": 0, "monte_carlo": 0}

    def fail_if_remeasured(producer: str):
        def producer_stub(*_args: object, **_kwargs: object) -> None:
            producer_calls[producer] += 1
            pytest.fail(f"{producer} measurement producer was re-dispatched")

        return producer_stub

    monkeypatch.setattr(
        "rtb.orchestrator.driver._measure_sensitivity", fail_if_remeasured("sensitivity")
    )
    monkeypatch.setattr(
        "rtb.orchestrator.driver._measure_walk_forward", fail_if_remeasured("walk_forward")
    )
    monkeypatch.setattr(
        "rtb.orchestrator.driver._measure_monte_carlo", fail_if_remeasured("monte_carlo")
    )
    monkeypatch.setattr(
        "rtb.orchestrator.driver.run_monte_carlo_with_visualization",
        lambda *_args, **_kwargs: pytest.fail("persisted evidence was resampled"),
    )
    monkeypatch.setattr(
        "rtb.orchestrator.driver.evaluate_monte_carlo_gate",
        lambda *_args, **_kwargs: pytest.fail("persisted evidence replayed the gate"),
    )
    monkeypatch.setattr(
        "rtb.orchestrator.driver.monte_carlo_criterion_from_config",
        lambda *_args, **_kwargs: pytest.fail("persisted verdict was recomputed"),
        raising=False,
    )

    outcome = _run(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        deps=FakeTester([_make_profitable_report()]).deps(),
        configs=_configs(mc_seed=0),
    )

    assert outcome.kind is OutcomeKind.APPROVED
    assert producer_calls == {"sensitivity": 0, "walk_forward": 0, "monte_carlo": 0}


def test_inconsistent_persisted_monte_carlo_fail_is_refused_before_model4(
    conn: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A planted FAIL row is inconsistent with atomic production semantics."""

    class StopBeforeOos(Exception):
        pass

    campaign = _make_campaign(conn, campaign_id="camp_persisted_mc_fail", screening_opt_in=True)
    strategy = _register_strategy(
        conn, strategy_id="strat_persisted_mc_fail", magic=_stable_magic("persisted_mc_fail")
    )
    candidate = _make_candidate(
        conn, campaign=campaign, candidate_id="cand_persisted_mc_fail", strategy=strategy
    )
    configs = dataclasses.replace(
        _configs(mc_seed=0),
        execution_fidelity=ExecutionFidelityPolicy(),
        true_walk_forward=ProfessionalWalkForwardConfig(
            WalkForwardMode.ANCHORED, 1, 20, 5, 5, max_fold_profit_share=1.0
        ),
    )

    def persist_then_interrupt(*_args: object, **kwargs: object) -> Candidate:
        result = dataclasses.replace(kwargs["result"], dd_p90=-1.0)
        _fresh_result, visualization = run_monte_carlo_with_visualization(
            kwargs["series"], kwargs["config"]
        )
        assert visualization is not None
        MonteCarloResultRepository(conn).insert(
            candidate_id=candidate.id,
            backtest_id=kwargs["backtest_id"],
            passed=False,
            real_max_drawdown=kwargs["real_max_drawdown"],
            result_json=result.to_json(),
            recorded_at_utc=kwargs["now_utc"],
        )
        MonteCarloVisualizationArtifactRepository(conn).insert(
            candidate_id=candidate.id,
            schema_version=visualization.schema_version,
            artifact_json=visualization.to_json(),
            artifact_sha256=visualization.sha256,
            created_at_utc=kwargs["now_utc"],
        )
        return candidate

    with monkeypatch.context() as setup_patch:
        setup_patch.setattr(f"{__name__}.evaluate_monte_carlo_gate", persist_then_interrupt)
        setup_patch.setattr(
            f"{__name__}.record_oos_result",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(StopBeforeOos),
        )
        with pytest.raises(StopBeforeOos):
            _advance_candidate(
                conn,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                target=CandidateState.OUT_OF_SAMPLE_PASSED,
                configs=configs,
                oos_report=_make_profitable_report(max_drawdown=10.0),
            )

    _bind_professional_profile(conn, campaign, configs=configs)
    candidate = CandidateRepository(conn).get(candidate.candidate_id)
    assert candidate.state == CandidateState.OPTIMIZED.value
    assert MonteCarloResultRepository(conn).get(candidate.id).passed is False
    model4_calls: list[str] = []
    monkeypatch.setattr(
        "rtb.campaign.montecarlo_gate.run_monte_carlo_with_visualization",
        lambda *_args, **_kwargs: pytest.fail("persisted evidence was resampled"),
    )

    monkeypatch.setattr(
        f"{__name__}.evaluate_monte_carlo_gate",
        lambda *_args, **_kwargs: pytest.fail("persisted evidence replayed the gate"),
    )
    with pytest.raises(InputBindingError, match="atomic gate transition is missing"):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            deps=dataclasses.replace(
                FakeTester([_make_profitable_report()]).deps(),
                revalidation_producer_fn=lambda **_kwargs: model4_calls.append("model4"),
            ),
            configs=configs,
        )

    assert (
        CandidateRepository(conn).get(candidate.candidate_id).state
        == CandidateState.OPTIMIZED.value
    )
    assert model4_calls == []


def test_inconsistent_persisted_sensitivity_fail_is_refused_before_model4(
    conn: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A persisted sensitivity FAIL requires its atomic rejection transition."""
    candidate, campaign, strategy, configs = _setup_persisted_m1_robustness_for_screening(
        conn, monkeypatch, name="persisted_sensitivity_fail", screening_opt_in=True
    )
    # Simulate an interrupted atomic gate write; normal production rows are
    # immutable, so remove only the test database's update guard.
    conn.execute("DROP TRIGGER sensitivity_results_no_update")
    conn.execute(
        "UPDATE sensitivity_results SET passed = 0 WHERE candidate_id = ?",
        (candidate.id,),
    )
    model4_calls: list[str] = []

    with pytest.raises(InputBindingError, match="atomic gate transition is missing"):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            deps=dataclasses.replace(
                FakeTester([_make_profitable_report()]).deps(),
                revalidation_producer_fn=lambda **_kwargs: model4_calls.append("model4"),
            ),
            configs=configs,
        )

    assert (
        CandidateRepository(conn).get(candidate.candidate_id).state
        == CandidateState.OPTIMIZED.value
    )
    assert model4_calls == []

def test_unprofiled_screening_continue_refuses_before_model4_or_oos(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    candidate, campaign, strategy, configs = _setup_persisted_m1_robustness_for_screening(
        conn, monkeypatch, name="unprofiled_continue", screening_opt_in=True, profile_bound=False
    )
    ScreeningRepository(conn).record(
        candidate_id=candidate.id, campaign_id=campaign.id, decision="continue",
        actor="operator", recorded_at_utc="2026-01-01T00:00:00Z",
    )
    model4_calls: list[str] = []
    with pytest.raises(InputBindingError, match="professional campaign profile before tester dispatch"):
        _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, configs=configs,
            deps=dataclasses.replace(
                FakeTester([_make_profitable_report()]).deps(),
                revalidation_producer_fn=lambda **_kwargs: model4_calls.append("model4"),
            ),
        )
    assert model4_calls == []
    assert OOSResultRepository(conn).get(campaign.id) is None


def test_screening_opt_out_reaches_existing_model4_producer(
    conn: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate, campaign, strategy, configs = _setup_persisted_m1_robustness_for_screening(
        conn, monkeypatch, name="screening_opt_out", screening_opt_in=False
    )

    class StopAfterModel4(Exception):
        pass

    model4_calls: list[str] = []

    def produce_model4(**_kwargs: object) -> RevalidationOutcome:
        model4_calls.append("revalidation")
        raise StopAfterModel4

    deps = dataclasses.replace(
        FakeTester([_make_profitable_report()]).deps(), revalidation_producer_fn=produce_model4
    )
    with pytest.raises(StopAfterModel4):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            deps=deps,
            configs=configs,
        )

    assert model4_calls == ["revalidation"]


def test_legacy_opted_in_profile_fails_before_staged_model4_optimization(
    conn: sqlite3.Connection,
) -> None:
    configs = dataclasses.replace(
        _configs(mc_seed=12345),
        execution_fidelity=None,
        true_walk_forward=ProfessionalWalkForwardConfig(
            WalkForwardMode.ANCHORED, 1, 20, 5, 5, max_fold_profit_share=1.0
        ),
    )
    campaign = _make_campaign(
        conn, campaign_id="camp_legacy_screening_optimization", screening_opt_in=True
    )
    strategy = _register_strategy(
        conn, strategy_id="strat_legacy_screening_optimization", magic=_stable_magic("legacy_opt")
    )
    candidate = _make_candidate(
        conn,
        campaign=campaign,
        candidate_id="cand_legacy_screening_optimization",
        strategy=strategy,
    )
    candidate, _ = _advance_candidate(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        target=CandidateState.BACKTESTED,
        configs=configs,
    )
    _bind_professional_profile(conn, campaign, configs=configs)
    optimization_models: list[object] = []

    def staged_optimizer(**kwargs: object) -> object:
        optimization_models.append(kwargs["execution_fidelity"])
        pytest.fail("legacy staged optimizer dispatched before screening-compatible route check")

    with pytest.raises(InputBindingError) as exc_info:
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            configs=configs,
            deps=dataclasses.replace(FakeTester([]).deps(), optimization_fn=staged_optimizer),
        )

    assert str(exc_info.value) == "screening_opt_in requires a pinned execution fidelity policy"
    assert (
        CandidateRepository(conn).get(candidate.candidate_id).state
        == CandidateState.BACKTESTED.value
    )
    assert optimization_models == []


def test_unscreened_historical_campaign_without_fidelity_refuses_before_legacy_dispatch(
    conn: sqlite3.Connection,
) -> None:
    conn.execute(
        "INSERT INTO campaigns (campaign_id,spec_json,limits_json,train_start_utc,train_end_utc,"
        "validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,state,created_at_utc,"
        "screening_opt_in) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "camp_historical_legacy_without_fidelity", "{}", json.dumps(_GENEROUS_LIMITS),
            "2020-01-01T00:00:00Z", "2021-01-01T00:00:00Z",
            "2021-01-01T00:00:00Z", "2021-06-01T00:00:00Z",
            "2021-06-01T00:00:00Z", "2022-01-01T00:00:00Z", "ACTIVE",
            "2020-01-01T00:00:00Z", 0,
        ),
    )
    campaign = CampaignRepository(conn).get("camp_historical_legacy_without_fidelity")
    strategy = _register_strategy(
        conn, strategy_id="strat_historical_legacy_without_fidelity",
        magic=_stable_magic("historical_legacy_without_fidelity"),
    )
    candidate = _make_candidate(
        conn, campaign=campaign, candidate_id="cand_historical_legacy_without_fidelity",
        strategy=strategy,
    )
    configs = _configs(mc_seed=12345)
    candidate, _ = _advance_candidate(
        conn, campaign=campaign, candidate=candidate, strategy=strategy,
        target=CandidateState.BACKTESTED, configs=configs,
    )
    dispatched: list[str] = []

    with pytest.raises(
        InputBindingError, match="campaign has no persisted execution fidelity policy"
    ):
        _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, configs=configs,
            deps=dataclasses.replace(
                FakeTester([]).deps(),
                optimization_fn=lambda **_kwargs: dispatched.append("legacy-optimization"),
            ),
        )

    assert dispatched == []
    assert CandidateRepository(conn).get(candidate.candidate_id).state == CandidateState.BACKTESTED.value


def test_unprofiled_opted_in_legacy_campaign_fails_before_optimization(
    conn: sqlite3.Connection,
) -> None:
    configs = _configs(mc_seed=12345)
    conn.execute(
        "INSERT INTO campaigns (campaign_id,spec_json,limits_json,train_start_utc,train_end_utc,"
        "validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,state,created_at_utc,"
        "screening_opt_in) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "camp_unprofiled_screening_legacy", "{}", json.dumps(_GENEROUS_LIMITS),
            "2020-01-01T00:00:00Z", "2021-01-01T00:00:00Z",
            "2021-01-01T00:00:00Z", "2021-06-01T00:00:00Z",
            "2021-06-01T00:00:00Z", "2022-01-01T00:00:00Z", "ACTIVE",
            "2020-01-01T00:00:00Z", 1,
        ),
    )
    campaign = CampaignRepository(conn).get("camp_unprofiled_screening_legacy")
    strategy = _register_strategy(
        conn, strategy_id="strat_unprofiled_screening_legacy", magic=_stable_magic("unprofiled_opt")
    )
    candidate = _make_candidate(
        conn,
        campaign=campaign,
        candidate_id="cand_unprofiled_screening_legacy",
        strategy=strategy,
    )
    candidate, _ = _advance_candidate(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        target=CandidateState.BACKTESTED,
        configs=configs,
    )
    optimization_calls: list[object] = []

    def optimizer(**_kwargs: object) -> object:
        optimization_calls.append("called")
        pytest.fail("opted-in legacy campaign dispatched optimization")

    with pytest.raises(InputBindingError, match="campaign has no persisted execution fidelity policy"):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            configs=configs,
            deps=dataclasses.replace(FakeTester([]).deps(), optimization_fn=optimizer),
        )

    assert optimization_calls == []


def test_screening_opt_in_stops_before_any_model4_producer(
    conn: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate, campaign, strategy, configs = _setup_persisted_m1_robustness_for_screening(
        conn, monkeypatch, name="screening_opt_in", screening_opt_in=True
    )
    model4_calls: list[str] = []

    def produce_model4(**_kwargs: object) -> RevalidationOutcome:
        model4_calls.append("revalidation")
        return RevalidationOutcome("PASS", candidate.params_json, 1)

    outcome = _run(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        deps=dataclasses.replace(
            FakeTester([_make_profitable_report()]).deps(), revalidation_producer_fn=produce_model4
        ),
        configs=configs,
    )

    assert (outcome.kind, model4_calls) == (OutcomeKind.OPERATOR_DECISION_REQUIRED, [])


def test_screening_checkpoint_is_reachable_without_oos_consent(conn, monkeypatch):
    candidate, campaign, strategy, configs = _setup_persisted_m1_robustness_for_screening(
        conn, monkeypatch, name="screening_no_oos_consent", screening_opt_in=True
    )
    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, configs=configs,
        deps=dataclasses.replace(
            FakeTester([]).deps(),
            revalidation_producer_fn=lambda **_: pytest.fail("Model4 before screening consent"),
            final_oos_fn=lambda **_: pytest.fail("OOS without consent"),
        ),
        oos_spend_confirmed=False,
    )
    assert outcome.kind is OutcomeKind.OPERATOR_DECISION_REQUIRED
    assert outcome.final_state == CandidateState.OPTIMIZED.value
    assert OOSResultRepository(conn).get(campaign.id) is None
    assert ScreeningRepository(conn).get(candidate.id) is None


def test_funnel_search_cost_preflight_still_refuses_before_model4(conn, monkeypatch):
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    policy = OOSPromotionPolicy.calibrated_defaults()
    candidate, campaign, strategy, configs = _setup_persisted_m1_robustness_for_screening(
        conn,
        monkeypatch,
        name="search_cost_before_model4",
        screening_opt_in=False,
        oos_promotion_policy=policy,
    )
    configs = dataclasses.replace(configs, oos_promotion_policy=policy)
    model4_calls: list[str] = []
    monkeypatch.setattr(
        "rtb.orchestrator.driver._strict_search_trial_count",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            DegradedInputError("search cost unavailable")
        ),
    )

    outcome = _run(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        configs=configs,
        deps=dataclasses.replace(
            FakeTester([]).deps(),
            revalidation_producer_fn=lambda **_kwargs: model4_calls.append("model4"),
            final_oos_fn=lambda **_: pytest.fail("OOS after failed cheap preflight"),
        ),
    )

    assert outcome.kind is OutcomeKind.INCONCLUSIVE
    assert outcome.final_state == CandidateState.OPTIMIZED.value
    assert model4_calls == []
    assert OOSResultRepository(conn).get(campaign.id) is None


def test_model4_missing_signed_payload_is_inconclusive_before_oos(conn, monkeypatch):
    policy = OOSPromotionPolicy.calibrated_defaults()
    candidate, campaign, strategy, configs = _setup_persisted_m1_robustness_for_screening(
        conn,
        monkeypatch,
        name="model4_no_oos_consent",
        screening_opt_in=True,
        oos_promotion_policy=policy,
    )
    configs = dataclasses.replace(configs, oos_promotion_policy=policy)
    ScreeningRepository(conn).record(
        candidate_id=candidate.id, campaign_id=campaign.id, decision="continue",
        actor="test-operator", recorded_at_utc="2020-01-03T00:00:00Z",
    )
    calls = []
    monkeypatch.setattr(
        "rtb.orchestrator.driver._strict_search_trial_count",
        lambda *_args, **_kwargs: 1,
    )

    def revalidate(**_):
        calls.append("model4")
        return RevalidationOutcome("PASS", candidate.params_json, 1)

    monkeypatch.setattr(
        "rtb.orchestrator.driver.require_oos_causality_precondition",
        lambda *_, **__: calls.append("causality"),
    )
    deps = dataclasses.replace(
        FakeTester([]).deps(), revalidation_producer_fn=revalidate,
        final_oos_fn=lambda **_: pytest.fail("OOS without consent"),
    )
    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, configs=configs,
        deps=deps, oos_spend_confirmed=False,
    )
    assert calls == ["model4"]
    assert outcome.kind is OutcomeKind.INCONCLUSIVE
    assert outcome.final_state == CandidateState.OPTIMIZED.value
    assert OOSResultRepository(conn).get(campaign.id) is None
    assert conn.execute("SELECT COUNT(*) FROM final_oos_owners").fetchone()[0] == 0


def test_profile_bound_legacy_fidelity_with_promotion_policy_refuses_before_oos(
    conn: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A legacy profile-bound campaign cannot substitute Model1 base evidence."""
    policy = OOSPromotionPolicy.calibrated_defaults()
    monkeypatch.setattr(
        "rtb.orchestrator.driver._strict_search_trial_count", lambda *_args, **_kwargs: 1
    )
    candidate, campaign, strategy, configs = _setup_persisted_m1_robustness_for_screening(
        conn,
        monkeypatch,
        name="legacy_promotion_without_fidelity",
        screening_opt_in=False,
        legacy_execution_fidelity=True,
        oos_promotion_policy=policy,
    )
    configs = dataclasses.replace(configs, oos_promotion_policy=policy)
    base_reads: list[tuple[int, str]] = []
    original_repository = CandidateBacktestRepository

    class NoBaseEvidenceRepository:
        def __init__(self, connection: sqlite3.Connection) -> None:
            self._delegate = original_repository(connection)

        def get(self, candidate_id: int, stage: str) -> int | None:
            if stage == "in-sample":
                base_reads.append((candidate_id, stage))
                pytest.fail("legacy promotion must not read base in-sample evidence")
            return self._delegate.get(candidate_id, stage)

    monkeypatch.setattr(
        "rtb.orchestrator.driver.CandidateBacktestRepository", NoBaseEvidenceRepository
    )
    oos_calls: list[str] = []
    outcome = _run(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        configs=configs,
        deps=dataclasses.replace(
            FakeTester([]).deps(),
            final_oos_fn=lambda **_kwargs: oos_calls.append("oos"),
        ),
    )

    assert outcome.kind is OutcomeKind.INCONCLUSIVE
    assert outcome.final_state == CandidateState.OPTIMIZED.value
    assert outcome.failure == (
        "DegradedInputError('OOS promotion requires accepted decisive revalidation evidence')"
    )
    assert base_reads == []
    assert oos_calls == []
    assert OOSResultRepository(conn).get(campaign.id) is None
    assert conn.execute("SELECT COUNT(*) FROM final_oos_owners").fetchone()[0] == 0


def test_legacy_pre_oos_pause_preserves_robustness_for_authorized_resume(conn):
    campaign, candidate, strategy, _ = _setup(
        conn, name="legacy_oos_consent", entry_state=CandidateState.OPTIMIZED,
    )
    tester = FakeTester([_make_profitable_report()])
    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy,
        deps=tester.deps(), oos_spend_confirmed=False,
    )
    assert outcome.kind is OutcomeKind.OPERATOR_DECISION_REQUIRED
    assert outcome.retry_hint == "confirm-oos-spend"
    assert outcome.final_state == CandidateState.OPTIMIZED.value
    assert OOSResultRepository(conn).get(campaign.id) is None
    assert CandidateBacktestRepository(conn).get(candidate.id, "out-of-sample") is None
    measured_calls = len(tester.calls)
    assert measured_calls > 0
    candidate = CandidateRepository(conn).get(candidate.candidate_id)
    repeated = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy,
        deps=tester.deps(), oos_spend_confirmed=False,
    )
    assert repeated.kind is OutcomeKind.OPERATOR_DECISION_REQUIRED
    assert len(tester.calls) == measured_calls
    resumed = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy,
        deps=tester.deps(), oos_spend_confirmed=True,
    )
    assert resumed.kind is OutcomeKind.APPROVED
    assert len(tester.calls) == measured_calls + 1
    assert OOSResultRepository(conn).get(campaign.id) is not None


def test_historical_legacy_opted_in_bypass_is_refused_before_continuation_or_model4(
    conn: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate, campaign, strategy, configs = _setup_persisted_m1_robustness_for_screening(
        conn,
        monkeypatch,
        name="legacy_screening_continue",
        screening_opt_in=True,
        legacy_execution_fidelity=True,
    )
    model4_calls: list[str] = []

    with pytest.raises(
        InputBindingError, match="screening_opt_in requires a pinned execution fidelity policy"
    ):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            configs=configs,
            deps=dataclasses.replace(
                FakeTester([]).deps(),
                revalidation_producer_fn=lambda **_kwargs: model4_calls.append("model4"),
            ),
        )

    assert model4_calls == []
    assert (
        CandidateRepository(conn).get(candidate.candidate_id).state
        == CandidateState.OPTIMIZED.value
    )


def test_screening_continue_resumes_without_remeasuring_and_invokes_model4(
    conn: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class StopAfterModel4(Exception):
        pass

    candidate, campaign, strategy, configs = _setup_persisted_m1_robustness_for_screening(
        conn, monkeypatch, name="screening_continue", screening_opt_in=True
    )
    ScreeningRepository(conn).record(
        candidate_id=candidate.id,
        campaign_id=campaign.id,
        decision="continue",
        actor="operator@example.test",
        recorded_at_utc="2020-01-03T00:00:00Z",
    )
    producer_calls = {"sensitivity": 0, "walk_forward": 0, "monte_carlo": 0}

    def fail_if_remeasured(producer: str):
        def producer_stub(*_args: object, **_kwargs: object) -> None:
            producer_calls[producer] += 1
            pytest.fail(f"{producer} measurement producer was re-dispatched")

        return producer_stub

    for stage in producer_calls:
        monkeypatch.setattr(f"rtb.orchestrator.driver._measure_{stage}", fail_if_remeasured(stage))

    model4_parameters: list[dict[str, object]] = []

    def produce_model4(*, parameters: dict[str, object], **_kwargs: object) -> RevalidationOutcome:
        model4_parameters.append(parameters)
        raise StopAfterModel4

    fake = FakeTester([_make_profitable_report()])
    monkeypatch.setattr(
        "rtb.campaign.montecarlo_gate.run_monte_carlo_with_visualization",
        lambda *_args, **_kwargs: pytest.fail("persisted evidence was resampled"),
    )
    # A continued screening resume consumes frozen M1 verdicts; it must not
    # rebuild criteria, replay campaign limits, or re-enter an evidence writer/gate.
    monkeypatch.setattr(
        "rtb.orchestrator.driver._refresh_oos_usage",
        lambda *_args, **_kwargs: pytest.fail("persisted evidence replayed campaign limits"),
    )
    for target in (
        "persist_sensitivity_aggregate",
        "sensitivity_criterion_from_config",
        "evaluate_walk_forward_gate",
        "walk_forward_criterion_from_config",
    ):
        monkeypatch.setattr(
            f"rtb.orchestrator.driver.{target}",
            lambda *_args, target=target, **_kwargs: pytest.fail(
                f"persisted evidence replayed {target}"
            ),
        )
    with pytest.raises(StopAfterModel4):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            deps=dataclasses.replace(fake.deps(), revalidation_producer_fn=produce_model4),
            configs=configs,
        )

    assert producer_calls == {"sensitivity": 0, "walk_forward": 0, "monte_carlo": 0}
    assert fake.calls == []
    assert model4_parameters == [json.loads(candidate.params_json)]


def test_screening_replay_refuses_substituted_ex5_before_producers_or_model4(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    artifact_path = tmp_path / "candidate.ex5"
    artifact_path.write_bytes(b"original compiled artifact")
    artifacts = dataclasses.replace(_artifacts(), ex5_path=artifact_path)
    monkeypatch.setattr(f"{__name__}._artifacts", lambda: artifacts)
    candidate, campaign, strategy, configs = _setup_persisted_m1_robustness_for_screening(
        conn, monkeypatch, name="replay_ex5", screening_opt_in=True
    )
    ScreeningRepository(conn).record(
        candidate_id=candidate.id, campaign_id=campaign.id, decision="continue",
        actor="operator@example.test", recorded_at_utc="2020-01-03T00:00:00Z",
    )
    artifact_path.write_bytes(b"substituted compiled artifact")
    for target in (
        "_measure_sensitivity", "_measure_walk_forward", "_measure_monte_carlo",
        "persist_sensitivity_aggregate", "evaluate_walk_forward_gate",
    ):
        monkeypatch.setattr(
            f"rtb.orchestrator.driver.{target}",
            lambda *_args, target=target, **_kwargs: pytest.fail(f"replayed {target}"),
        )
    with pytest.raises(InputBindingError, match="provenance does not match"):
        _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, artifacts=artifacts,
            configs=configs,
            deps=dataclasses.replace(
                FakeTester([]).deps(),
                revalidation_producer_fn=lambda **_kwargs: pytest.fail("Model4 replayed"),
            ),
        )
    assert OOSResultRepository(conn).get(campaign.id) is None


def test_screening_continue_refuses_mismatched_persisted_sensitivity_before_model4(
    conn: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate, campaign, strategy, configs = _setup_persisted_m1_robustness_for_screening(
        conn, monkeypatch, name="screening_mismatched_sensitivity", screening_opt_in=True
    )
    ScreeningRepository(conn).record(
        candidate_id=candidate.id,
        campaign_id=campaign.id,
        decision="continue",
        actor="operator@example.test",
        recorded_at_utc="2020-01-03T00:00:00Z",
    )
    # Simulate storage corruption: write-once production data cannot normally
    # take this path, so remove only the test database's update guard.
    conn.execute("DROP TRIGGER sensitivity_results_no_update")
    conn.execute(
        "UPDATE sensitivity_results SET baseline_net_profit = baseline_net_profit + 1 "
        "WHERE candidate_id = ?",
        (candidate.id,),
    )
    model4_calls: list[str] = []

    with pytest.raises(InputBindingError, match="aggregate drift"):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            deps=dataclasses.replace(
                FakeTester([_make_profitable_report()]).deps(),
                revalidation_producer_fn=lambda **_kwargs: model4_calls.append("model4"),
            ),
            configs=configs,
        )

    assert model4_calls == []


def test_screening_reject_rejects_without_model4_oos_or_calibration(
    conn: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate, campaign, strategy, configs = _setup_persisted_m1_robustness_for_screening(
        conn, monkeypatch, name="screening_reject", screening_opt_in=True
    )
    ScreeningRepository(conn).record(
        candidate_id=candidate.id,
        campaign_id=campaign.id,
        decision="reject",
        actor="operator@example.test",
        recorded_at_utc="2020-01-03T00:00:00Z",
    )
    producer_calls: list[str] = []

    def unexpected_producer(name: str):
        def producer_stub(**_kwargs: object) -> object:
            producer_calls.append(name)
            pytest.fail(f"{name} producer ran after screening rejection")

        return producer_stub

    fake = FakeTester([_make_profitable_report()])
    outcome = _run(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        deps=dataclasses.replace(
            fake.deps(),
            revalidation_producer_fn=unexpected_producer("model4"),
            final_oos_fn=unexpected_producer("oos"),
        ),
        configs=configs,
    )

    rejected = CandidateRepository(conn).get(candidate.candidate_id)
    transitions = TransitionLogRepository(conn).list_for_candidate(candidate.id)
    assert outcome.kind is OutcomeKind.REJECTED_BY_GATE
    assert rejected.state == CandidateState.CANDIDATE_REJECTED.value
    assert transitions[-1].reason == "operator:screening-rejected"
    assert producer_calls == []
    assert fake.calls == []
    assert conn.execute(
        "SELECT COUNT(*) FROM funnel_calibration_results WHERE candidate_id=?", (candidate.id,)
    ).fetchone() == (0,)


def test_unprofiled_screening_reject_blocks_oos(
    conn: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate, campaign, strategy, configs = _setup_persisted_m1_robustness_for_screening(
        conn,
        monkeypatch,
        name="unprofiled_screening_reject",
        screening_opt_in=True,
        profile_bound=False,
    )
    ScreeningRepository(conn).record(
        candidate_id=candidate.id,
        campaign_id=campaign.id,
        decision="reject",
        actor="operator@example.test",
        recorded_at_utc="2020-01-03T00:00:00Z",
    )

    with pytest.raises(
        InputBindingError, match="professional campaign profile before tester dispatch"
    ):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            configs=configs,
            deps=dataclasses.replace(
                FakeTester([_make_profitable_report()]).deps(),
                final_oos_fn=lambda **_kwargs: pytest.fail("OOS dispatched after screening rejection"),
            ),
        )

    assert CandidateRepository(conn).get(candidate.candidate_id).state == CandidateState.OPTIMIZED.value


def test_optimized_resume_with_persisted_robustness_evidence_refuses_config_mismatch(
    conn: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class StopAfterRobustnessEvidence(Exception):
        pass

    campaign = _make_campaign(conn, campaign_id="camp_optimized_robustness_mismatch_resume")
    strategy = _register_strategy(
        conn,
        strategy_id="strat_optimized_robustness_mismatch_resume",
        magic=_stable_magic("optimized_robustness_mismatch"),
    )
    candidate = _make_candidate(
        conn,
        campaign=campaign,
        candidate_id="cand_optimized_robustness_mismatch_resume",
        strategy=strategy,
    )

    def stop_before_oos(*_args: object, **_kwargs: object) -> None:
        raise StopAfterRobustnessEvidence

    with monkeypatch.context() as setup_patch:
        setup_patch.setattr(f"{__name__}.record_oos_result", stop_before_oos)
        with pytest.raises(StopAfterRobustnessEvidence):
            _advance_candidate(
                conn,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                target=CandidateState.OUT_OF_SAMPLE_PASSED,
            )

    candidate = CandidateRepository(conn).get(candidate.candidate_id)
    assert candidate.state == CandidateState.OPTIMIZED.value
    assert SensitivityResultRepository(conn).get(candidate.id) is not None
    assert WalkForwardResultRepository(conn).get(candidate.id) is not None
    assert MonteCarloResultRepository(conn).get(candidate.id) is not None
    producer_calls = {"sensitivity": 0, "walk_forward": 0, "monte_carlo": 0}

    def fail_if_remeasured(producer: str):
        def producer_stub(*_args: object, **_kwargs: object) -> None:
            producer_calls[producer] += 1
            pytest.fail(f"{producer} measurement producer was re-dispatched")

        return producer_stub

    for stage in producer_calls:
        monkeypatch.setattr(f"rtb.orchestrator.driver._measure_{stage}", fail_if_remeasured(stage))

    mismatched_configs = dataclasses.replace(
        _configs(mc_seed=12345),
        sensitivity=SensitivityConfig(
            perturbations=(ParameterPerturbation(name="period", step=1, n_steps=1),)
        ),
    )
    model4_calls: list[str] = []
    with pytest.raises(RobustnessConfigMismatchError):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            deps=dataclasses.replace(
                FakeTester([_make_profitable_report()]).deps(),
                revalidation_producer_fn=lambda **_kwargs: model4_calls.append("model4"),
            ),
            configs=mismatched_configs,
        )

    assert producer_calls == {"sensitivity": 0, "walk_forward": 0, "monte_carlo": 0}
    assert model4_calls == []


@pytest.mark.parametrize(
    ("missing_stage", "table_name"),
    (
        ("sensitivity", "sensitivity_results"),
        ("walk_forward", "walk_forward_results"),
        ("monte_carlo", "monte_carlo_results"),
    ),
)
def test_optimized_resume_remeasures_only_missing_robustness_evidence(
    conn: sqlite3.Connection,
    monkeypatch: pytest.MonkeyPatch,
    missing_stage: str,
    table_name: str,
) -> None:
    from rtb.orchestrator import driver

    class StopAfterRobustnessEvidence(Exception):
        pass

    campaign = _make_campaign(conn, campaign_id=f"camp_optimized_missing_{missing_stage}_resume")
    strategy = _register_strategy(
        conn,
        strategy_id=f"strat_optimized_missing_{missing_stage}_resume",
        magic=_stable_magic(f"optimized_missing_{missing_stage}"),
    )
    candidate = _make_candidate(
        conn,
        campaign=campaign,
        candidate_id=f"cand_optimized_missing_{missing_stage}_resume",
        strategy=strategy,
    )

    def stop_before_oos(*_args: object, **_kwargs: object) -> None:
        raise StopAfterRobustnessEvidence

    with monkeypatch.context() as setup_patch:
        setup_patch.setattr(f"{__name__}.record_oos_result", stop_before_oos)
        with pytest.raises(StopAfterRobustnessEvidence):
            _advance_candidate(
                conn,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                target=CandidateState.OUT_OF_SAMPLE_PASSED,
            )

    candidate = CandidateRepository(conn).get(candidate.candidate_id)
    assert candidate.candidate_id == f"cand_optimized_missing_{missing_stage}_resume"
    assert candidate.state == CandidateState.OPTIMIZED.value
    evidence_repositories = {
        "sensitivity": SensitivityResultRepository(conn),
        "walk_forward": WalkForwardResultRepository(conn),
        "monte_carlo": MonteCarloResultRepository(conn),
    }
    assert all(
        repository.get(candidate.id) is not None for repository in evidence_repositories.values()
    )
    if missing_stage == "monte_carlo":
        conn.execute("DROP TRIGGER monte_carlo_visualization_artifacts_no_delete")
        conn.execute(
            "DELETE FROM monte_carlo_visualization_artifacts WHERE candidate_id = ?",
            (candidate.id,),
        )
    conn.execute(f"DROP TRIGGER {table_name}_no_delete")
    conn.execute(f"DELETE FROM {table_name} WHERE candidate_id = ?", (candidate.id,))
    assert evidence_repositories[missing_stage].get(candidate.id) is None
    assert all(
        repository.get(candidate.id) is not None
        for stage, repository in evidence_repositories.items()
        if stage != missing_stage
    )

    producer_calls = {"sensitivity": 0, "walk_forward": 0, "monte_carlo": 0}
    original_missing_producer = getattr(driver, f"_measure_{missing_stage}")

    def measure_missing(*args: object, **kwargs: object) -> object:
        producer_calls[missing_stage] += 1
        return original_missing_producer(*args, **kwargs)

    def fail_if_remeasured(producer: str):
        def producer_stub(*_args: object, **_kwargs: object) -> None:
            producer_calls[producer] += 1
            pytest.fail(f"{producer} measurement producer was re-dispatched")

        return producer_stub

    for stage in producer_calls:
        monkeypatch.setattr(
            driver,
            f"_measure_{stage}",
            measure_missing if stage == missing_stage else fail_if_remeasured(stage),
        )

    outcome = _run(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        deps=FakeTester([_make_profitable_report()] * 20).deps(),
        configs=_configs(mc_seed=12345),
    )

    assert outcome.kind is OutcomeKind.APPROVED
    assert producer_calls == {stage: int(stage == missing_stage) for stage in producer_calls}


def test_optimized_sensitivity_precheck_resumes_only_missing_points(
    conn: sqlite3.Connection,
) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn, name="optimized_sens_resume", entry_state=CandidateState.OPTIMIZED
    )
    grid = generate_perturbation_grid(json.loads(candidate.params_json), _configs().sensitivity)
    report = _make_profitable_report()
    first = FakeTester([report, report, BacktestError("simulated point crash")])

    assert _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=first.deps()
    ).kind is OutcomeKind.INCONCLUSIVE
    assert len(first.calls) == 4

    retry = FakeTester([report])
    assert _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=retry.deps()
    ).kind is OutcomeKind.APPROVED
    assert [call.inputs for call in retry.calls[:3]] == [dict(point.params) for point in grid[2:]]
    assert sum(
        call.from_date == date(2020, 1, 1) and call.to_date == date(2021, 1, 1)
        for call in first.calls + retry.calls
    ) == len(grid) + 2


def test_sensitivity_passed_step_binds_monte_carlo_to_sensitivity_baseline(
    conn: sqlite3.Connection,
) -> None:
    campaign, candidate, strategy, oos_backtest_id = _setup(
        conn, name="sens", entry_state=CandidateState.SENSITIVITY_PASSED
    )
    fake = FakeTester([_make_profitable_report()])

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps()
    )

    assert outcome.kind is OutcomeKind.APPROVED
    mc = MonteCarloResultRepository(conn).get(candidate.id)
    assert mc is not None
    assert mc.backtest_id != oos_backtest_id
    assert mc.backtest_id == CandidateBacktestRepository(conn).get(candidate.id, "sensitivity:0")
    assert mc.passed is True


def test_monte_carlo_passed_step_freezes_package(conn: sqlite3.Connection) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn, name="mc", entry_state=CandidateState.MONTE_CARLO_PASSED
    )
    fake = FakeTester([_make_profitable_report()])

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps()
    )

    assert outcome.kind is OutcomeKind.APPROVED
    assert outcome.final_state == CandidateState.APPROVED_FOR_DEMO.value
    assert ApprovedPackageRepository(conn).get(candidate.id) is not None


def test_resume_from_out_of_sample_passed_reports_persisted_oos_backtest_id(
    conn: sqlite3.Connection,
) -> None:
    """Judgment Day FIX-1 (CRITICAL): a RESUMED run entering AT
    `OUT_OF_SAMPLE_PASSED` (never through this call's own OPTIMIZED
    step) must still report the candidate's real persisted
    `oos_results.backtest_id` -- never `None`."""
    campaign, candidate, strategy, _ = _setup(
        conn, name="resume_oos_id", entry_state=CandidateState.OUT_OF_SAMPLE_PASSED
    )
    fake = FakeTester([_make_profitable_report()])

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps()
    )

    assert outcome.kind is OutcomeKind.APPROVED
    assert outcome.oos_backtest_id is not None
    persisted = OOSResultRepository(conn).get(campaign.id)
    assert persisted is not None
    assert outcome.oos_backtest_id == persisted.backtest_id


def test_resume_from_monte_carlo_passed_reports_persisted_oos_backtest_id(
    conn: sqlite3.Connection,
) -> None:
    """Judgment Day FIX-1 (CRITICAL): same claim, resumed even further
    down the chain, at `MONTE_CARLO_PASSED`."""
    campaign, candidate, strategy, _ = _setup(
        conn, name="resume_mc_id", entry_state=CandidateState.MONTE_CARLO_PASSED
    )
    fake = FakeTester([_make_profitable_report()])

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps()
    )

    assert outcome.kind is OutcomeKind.APPROVED
    assert outcome.oos_backtest_id is not None
    persisted = OOSResultRepository(conn).get(campaign.id)
    assert persisted is not None
    assert outcome.oos_backtest_id == persisted.backtest_id


def test_oos_criterion_fail_rejects_at_optimized_step(conn: sqlite3.Connection) -> None:
    """Judgment Day FIX-8: an unprofitable OOS look at the OPTIMIZED
    step itself -- distinct from the walk-forward gate FAIL exercised
    by `test_gate_fail_returns_rejected_by_gate_no_override` below."""
    campaign, candidate, strategy, _ = _setup(
        conn, name="oos_criterion_fail", entry_state=CandidateState.OPTIMIZED
    )
    unprofitable = BacktestReport(
        metrics=BacktestMetrics(
            total_net_profit=-500.0,
            gross_profit=0.0,
            gross_loss=-500.0,
            profit_factor=0.0,
            expected_payoff=-10.0,
            total_trades=40,
            max_drawdown=500.0,
            max_drawdown_percent=5.0,
        ),
        deals=(),
    )
    fake = FakeTester([_make_profitable_report()] * 10 + [unprofitable])

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps()
    )

    assert outcome.kind is OutcomeKind.REJECTED_BY_GATE
    assert outcome.stopped_at == CandidateState.OPTIMIZED.value
    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.CANDIDATE_REJECTED.value
    oos = OOSResultRepository(conn).get(campaign.id)
    assert oos is not None
    assert oos.passed is False
    # `record_oos_result(passed=False)` still wrote a real oos_results
    # row (with a real ingested backtest_id) before the rejection --
    # `outcome.oos_backtest_id` must reflect it, non-null (strengthens
    # Judgment Day FIX-1 coverage for the REJECTED_BY_GATE-at-OPTIMIZED
    # case).
    assert outcome.oos_backtest_id is not None
    assert outcome.oos_backtest_id == oos.backtest_id
    assert len(fake.calls) == 11


def test_pending_divergence_pause_precedes_policy_preflight_without_campaign_authority(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from rtb.orchestrator import driver as driver_module

    incident = SimpleNamespace(id=77)
    monkeypatch.setattr(
        driver_module,
        "DivergenceDecisionRepository",
        lambda _conn: SimpleNamespace(
            pending_for_candidate=lambda candidate_id: incident,
            latest_for_candidate=lambda candidate_id: None,
        ),
    )

    outcome = driver_module.run_candidate_pipeline(
        object(),
        approved=object(),
        campaign=SimpleNamespace(screening_opt_in=False),
        candidate=SimpleNamespace(state=CandidateState.GENERATED.value, id=11),
        strategy=object(),
        artifacts=object(),
        configs=SimpleNamespace(execution_fidelity=None, stop_after_in_sample=False),
        usage=object(),
        now_fn=lambda: "2026-01-01T00:00:00Z",
        tick_pin_terminal_dir=tmp_path,
        oos_spend_confirmed=False,
    )

    assert outcome.kind is OutcomeKind.OPERATOR_DECISION_REQUIRED
    assert outcome.divergence_incident_id == incident.id



def test_rejected_divergence_policy_mismatch_refuses_before_state_transition(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    campaign, candidate, strategy, _ = _setup(
        conn, name="rejected_divergence_policy_mismatch", entry_state=CandidateState.OPTIMIZED
    )
    from rtb.storage.evidence import ProfessionalAttemptRepository
    from tests.test_professional_evidence import (
        _DEFAULT_POST_RUN_EVIDENCE,
        _DEFAULT_RESERVATION,
        _receipt,
    )

    material = {
        "source_evidence": {},
        "divergence": {},
        "exposure": [{"divergent_day": "2021-06-01", "no_exposure": False}],
    }
    reservation = dataclasses.replace(
        _DEFAULT_RESERVATION, candidate_id=candidate.candidate_id
    )
    receipt = _receipt(
        reservation_identity=reservation,
        post_run_evidence=dataclasses.replace(
            _DEFAULT_POST_RUN_EVIDENCE,
            reservation_sha256=reservation.canonical_sha256(),
        ),
    )
    attempts = ProfessionalAttemptRepository(conn)
    attempt = attempts.reserve(
        candidate_id=candidate.id,
        stage="causality",
        ordinal=1,
        identity=reservation,
        dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    attempts.claim_execution_durable(
        attempt.attempt_id,
        claim_token="d" * 64,
        claimed_at_utc="2026-08-14T00:00:01Z",
    )
    attempts.commit(
        attempt.attempt_id,
        outcome_json=json.dumps(
            {"market_divergence": material, "status": "completed"},
            sort_keys=True,
            separators=(",", ":"),
        ),
        verdict="PASS",
        receipt=receipt,
        committed_at_utc="2026-08-14T00:00:03Z",
        execution_claim_token="d" * 64,
    )
    attempt_id = attempt.attempt_id
    payload = {
        "attempt_id": attempt_id,
        "candidate_id": candidate.id,
        "divergence": material["divergence"],
        "exposure": material["exposure"],
        "source_evidence": material["source_evidence"],
        "stage": "causality",
        "ordinal": 1,
    }
    incident_id = conn.execute(
        "INSERT INTO divergence_incidents "
        "(candidate_id,professional_attempt_id,stage,ordinal,source_evidence_json,"
        "receipt_sha256,divergence_json,exposure_json,is_oos,status,"
        "payload_sha256,recorded_at_utc) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id",
        (
            candidate.id,
            attempt_id,
            "causality",
            1,
            "{}",
            receipt.canonical_sha256(),
            "{}",
            json.dumps(payload["exposure"], separators=(",", ":")),
            0,
            "pending",
            hashlib.sha256(
                json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest(),
            "2026-01-01T00:00:00Z",
        ),
    ).fetchone()[0]
    decision = {
        "incident_id": incident_id,
        "decision": "reject",
        "actor": "operator",
        "justification": "reviewed",
        "request_identity": "request",
    }
    conn.execute(
        "INSERT INTO divergence_decisions "
        "(incident_id,decision,actor,justification,request_identity,decision_sha256,"
        "recorded_at_utc) VALUES (?,?,?,?,?,?,?)",
        (
            incident_id,
            "reject",
            "operator",
            "reviewed",
            "request",
            hashlib.sha256(
                json.dumps(decision, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest(),
            "2026-01-01T00:00:00Z",
        ),
    )
    fake = FakeTester([_make_profitable_report()])
    configs = dataclasses.replace(
        _configs(), oos_promotion_policy=OOSPromotionPolicy.calibrated_defaults()
    )

    with pytest.raises(InputBindingError, match="OOS promotion policy mismatch"):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            configs=configs,
            deps=fake.deps(),
        )

    assert CandidateRepository(conn).get(candidate.candidate_id).state == CandidateState.OPTIMIZED.value
    assert fake.calls == []

    outcome = _run(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        deps=fake.deps(),
    )

    assert outcome.kind is OutcomeKind.REJECTED_BY_OPERATOR
    assert outcome.divergence_incident_id == incident_id
    assert CandidateRepository(conn).get(candidate.candidate_id).state == CandidateState.CANDIDATE_REJECTED.value
    assert fake.calls == []


def test_oos_promotion_preflight_refuses_before_backtest_dispatch(
    conn: sqlite3.Connection,
) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn, name="oos_policy_preflight", entry_state=CandidateState.OPTIMIZED
    )
    fake = FakeTester([_make_profitable_report()])
    configs = dataclasses.replace(
        _configs(), oos_promotion_policy=OOSPromotionPolicy.calibrated_defaults()
    )

    with pytest.raises(InputBindingError) as captured:
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            configs=configs,
            deps=fake.deps(),
        )

    assert "persisted none/v1" in str(captured.value)
    assert "supplied professional/v3" in str(captured.value)
    assert fake.calls == []
    assert OOSResultRepository(conn).get(campaign.id) is None


@pytest.mark.parametrize(
    ("oos_report", "expected_passed"),
    (
        pytest.param(_make_significance_oos_report(n_trades=75, wins=60), True, id="strong-75-trade-pass"),
        pytest.param(
            _make_significance_oos_report(n_trades=41, wins=36),
            True,
            id="exact-five-non-wins-boundary-pass",
        ),
        pytest.param(
            _make_significance_oos_report(n_trades=20, wins=12),
            False,
            id="healthy-20-trades-fails-when-ci-crosses-breakeven",
        ),
        pytest.param(
            _make_profitable_report(n_trades=1),
            False,
            id="one-economic-operation-degenerate-traded-window",
        ),
        pytest.param(
            dataclasses.replace(_make_profitable_report(), deals=()),
            False,
            id="positive-headline-without-oos-deals",
        ),
        pytest.param(
            dataclasses.replace(
                _make_profitable_report(),
                deals=_make_profitable_report().deals[:1],
            ),
            False,
            id="positive-headline-with-inconsistent-oos-deals",
        ),
    ),
)
@pytest.mark.parametrize("policy_version", (3, 4), ids=("v3", "v4"))
def test_oos_promotion_policy_drives_a_binary_selected_evidence_oos_verdict(
    conn: sqlite3.Connection,
    oos_report: BacktestReport,
    expected_passed: bool,
    policy_version: int,
) -> None:
    policy = (
        OOSPromotionPolicy.calibrated_defaults()
        if policy_version == 3
        else OOSPromotionPolicy.current_professional()
    )
    campaign = _make_campaign(
        conn,
        campaign_id="camp_oos_policy_pass",
        oos_promotion_policy=policy,
    )
    strategy = _register_strategy(
        conn, strategy_id="strat_oos_policy_pass", magic=_stable_magic("oos_policy_pass")
    )
    candidate = _make_candidate(
        conn,
        campaign=campaign,
        candidate_id="cand_oos_policy_pass",
        strategy=strategy,
    )
    design_id = "design-oos-policy-pass"
    designs = StrategyDesignRepository(conn)
    designs.draft(
        campaign_id=campaign.id,
        design_id=design_id,
        design_json="{}",
        created_at_utc="2020-01-01T00:00:00Z",
        fingerprint="f" * 64,
    )
    candidate, _ = _advance_candidate(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        target=CandidateState.GENERATED,
    )
    designs.finalize_generated(
        design_id=design_id,
        candidate_id=candidate.id,
        code_sha256="a" * 64,
        finalized_at_utc="2020-01-02T00:00:00Z",
    )
    now = _now_fn_factory()
    for state in (CandidateState.COMPILED, CandidateState.SMOKE_TEST_PASSED):
        candidate = machine.transition(
            conn,
            campaign=campaign,
            candidate=candidate,
            target_state=state,
            now_utc=now(),
            usage=_SAFE_USAGE,
        )
    candidate = record_backtest_result(
        conn,
        campaign=campaign,
        candidate=candidate,
        usage=_SAFE_USAGE,
        report=_make_profitable_report(),
        now_utc=now(),
    )
    optimization = _configs().optimization
    grid = generate_optimization_grid(_PARAMS, optimization)
    candidate = evaluate_optimization_gate(
        conn,
        campaign=campaign,
        candidate=candidate,
        result=build_optimization_result(
            _PARAMS,
            grid,
            tuple(
                OptimizationPointResult(p.index, p.offsets, 1000.0, 10.0, 40)
                for p in grid
            ),
            objective=objective_from_config(optimization),
            objective_name="net_profit_over_max_drawdown",
        ),
        config=optimization,
        evaluation_from_utc=campaign.train_start_utc[:10],
        evaluation_to_utc=campaign.train_end_utc[:10],
        usage=_SAFE_USAGE,
        now_utc=now(),
    )
    binding = StrategyBinding(
        strategy.strategy_id,
        strategy.version,
        strategy.magic_number,
        "EURUSD",
        "M15",
    )
    ingest_report(
        conn,
        _make_profitable_report(),
        binding,
        ingested_at_utc="2020-01-03T00:00:00Z",
        candidate_stage=CandidateStageBinding(
            candidate.id,
            "in-sample",
            "2020-01-03T00:00:00Z",
        ),
    )
    selected = ingest_report(
        conn,
        _make_profitable_report(),
        binding,
        ingested_at_utc="2020-01-04T00:00:00Z",
        candidate_stage=CandidateStageBinding(
            candidate.id,
            "winner-revalidation",
            "2020-01-04T00:00:00Z",
        ),
    )
    oos = ingest_report(
        conn,
        oos_report,
        binding,
        ingested_at_utc="2020-01-05T00:00:00Z",
        candidate_stage=CandidateStageBinding(
            candidate.id,
            "out-of-sample",
            "2020-01-05T00:00:00Z",
        ),
    )
    preflight = _preflight_oos_promotion(
        conn,
        revalidation_backtest_id=selected.backtest_id,
        search_cost=1,
    )

    result = _professional_oos_result(
        conn,
        backtest_id=oos.backtest_id,
        metrics=oos_report.metrics,
        policy=policy,
        preflight=preflight,
    )

    assert (result.verdict is EvidenceVerdict.PASS) is expected_passed
    # Only a result whose SOLE failure is a crossing interval becomes
    # POSITIVE_INCONCLUSIVE, and only under v4; any other failure stays FAIL
    # (the 20-trade fixture also fails subperiod stability, so it stays FAIL).
    sole_crossing = [str(code) for code in result.reasons] == [
        "significance_crosses_breakeven"
    ]
    if not expected_passed:
        expected = (
            EvidenceVerdict.POSITIVE_INCONCLUSIVE
            if policy_version == 4 and sole_crossing
            else EvidenceVerdict.FAIL
        )
        assert result.verdict is expected


def test_pre_oos_sample_advisory_is_logged_and_never_raises(
    conn: sqlite3.Connection, caplog: pytest.LogCaptureFixture
) -> None:
    from rtb.orchestrator.driver import _log_oos_sample_advisory

    campaign = _make_campaign(conn, campaign_id="camp_oos_advisory")
    strategy = _register_strategy(
        conn, strategy_id="strat_oos_advisory", magic=_stable_magic("oos_advisory")
    )
    candidate = _make_candidate(
        conn, campaign=campaign, candidate_id="cand_oos_advisory", strategy=strategy
    )
    # No in-sample evidence yet: silently nothing, never an exception.
    with caplog.at_level("INFO", logger="rtb.orchestrator.driver"):
        _log_oos_sample_advisory(conn, campaign=campaign, candidate=candidate)
    assert "pre-OOS sample advisory" not in caplog.text

    binding = StrategyBinding(
        strategy.strategy_id, strategy.version, strategy.magic_number, "EURUSD", "M15"
    )
    ingest_report(
        conn,
        _make_significance_oos_report(n_trades=40, wins=24),
        binding,
        ingested_at_utc="2020-01-03T00:00:00Z",
        candidate_stage=CandidateStageBinding(candidate.id, "in-sample", "2020-01-03T00:00:00Z"),
    )
    before = conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0]
    with caplog.at_level("INFO", logger="rtb.orchestrator.driver"):
        _log_oos_sample_advisory(conn, campaign=campaign, candidate=candidate)
    assert "pre-OOS sample advisory for cand_oos_advisory" in caplog.text
    assert "trades needed" in caplog.text
    # Advisory only: nothing recorded, no state change.
    assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0] == before


def test_professional_oos_policy_rejects_negative_net_profit() -> None:
    policy = OOSPromotionPolicy.calibrated_defaults()
    metrics = {
        "trades": 75,
        "net_results": (-1.0,) * 45 + (1.0,) * 30,
        "net_profit": -1.0,
        "stressed_net_expectancy": 1.0,
        "max_drawdown_pct": 1.0,
        "max_profit_concentration": 0.1,
        "profitable_subperiod_fraction": 1.0,
        "is_degradation": 0.1,
    }

    result = evaluate_oos_promotion(
        metrics, policy=policy, search_cost=1,
        significance=_oos_significance_evidence(tuple(metrics["net_results"]), policy=policy),
    )

    assert result.verdict is EvidenceVerdict.FAIL
    assert result.reasons[0].value == "net_profit_not_positive"


def test_professional_oos_negative_net_persists_only_actual_significance(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "rtb.orchestrator.driver._paired_trade_nets",
        lambda _conn, *, backtest_id: ((-2.0, datetime(2026, 1, 1)),) * 45
        + ((3.0, datetime(2026, 1, 2)),) * 30,
    )
    result = _professional_oos_result(
        conn,
        backtest_id=1,
        metrics=BacktestMetrics(-1.0, 1.0, -2.0, 0.5, -0.1, 75, 10.0, 1.0),
        policy=OOSPromotionPolicy.calibrated_defaults(),
        preflight=_OOSPromotionPreflight(search_cost=1, in_sample_expectancy=1.0),
    )
    assert result.verdict is EvidenceVerdict.FAIL
    assert result.reasons == (OOSPromotionFailureCode.NET_PROFIT,)
    assert result.significance.trade_count == 75
    assert result.significance.win_count == 30
    assert result.significance.payoff_ratio == pytest.approx(1.5)


def test_professional_oos_negative_net_marks_analytics_defect_when_nets_unavailable(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "rtb.orchestrator.driver._paired_trade_nets",
        lambda _conn, *, backtest_id: (_ for _ in ()).throw(DegradedInputError("missing")),
    )
    result = _professional_oos_result(
        conn,
        backtest_id=1,
        metrics=BacktestMetrics(-1.0, 1.0, -2.0, 0.5, -0.1, 75, 10.0, 1.0),
        policy=OOSPromotionPolicy.calibrated_defaults(),
        preflight=_OOSPromotionPreflight(search_cost=1, in_sample_expectancy=1.0),
    )
    assert result.reasons == (
        OOSPromotionFailureCode.NET_PROFIT,
        OOSPromotionFailureCode.POST_DISPATCH_ANALYTICS_DEFECT,
    )
    assert result.significance.trade_count == 0


@pytest.mark.parametrize("search_cost", [None, 0, -1])
def test_professional_oos_policy_marks_missing_or_nonpositive_search_cost_inconclusive(
    search_cost: int | None,
) -> None:
    metrics = {
        "trades": 75,
        "net_profit": 1.0,
        "stressed_net_expectancy": 1.0,
        "max_drawdown_pct": 1.0,
        "max_profit_concentration": 0.1,
        "profitable_subperiod_fraction": 1.0,
        "is_degradation": 0.1,
    }

    result = evaluate_oos_promotion(
        metrics, policy=OOSPromotionPolicy.calibrated_defaults(), search_cost=search_cost,
        significance=_oos_significance_evidence(
            tuple(metrics.get("net_results", ())), policy=OOSPromotionPolicy.calibrated_defaults()
        ),
    )

    assert result.verdict is EvidenceVerdict.INCONCLUSIVE
    assert result.reasons == (OOSPromotionFailureCode.SEARCH_COST_UNAVAILABLE,)
    # The existing driver adapter deliberately maps an inconclusive policy
    # result to its non-retryable degraded-input path; this Step 1 pins that
    # behavior rather than broadening the policy/profile change.
    with pytest.raises(DegradedInputError, match="failed to make evidence decisive"):
        _oos_promotion_passes(
            metrics,
            policy=OOSPromotionPolicy.calibrated_defaults(),
            search_cost=search_cost,  # type: ignore[arg-type]
        )


def test_walk_forward_failure_rejects_before_oos_without_rejecting_campaign(
    conn: sqlite3.Connection,
) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn, name="gatefail", entry_state=CandidateState.OPTIMIZED
    )
    unprofitable = BacktestReport(
        metrics=BacktestMetrics(
            total_net_profit=-500.0,
            gross_profit=0.0,
            gross_loss=-500.0,
            profit_factor=0.0,
            expected_payoff=-10.0,
            total_trades=20,
            max_drawdown=500.0,
            max_drawdown_percent=5.0,
        ),
        deals=(),
    )
    fake = FakeTester([unprofitable])

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps()
    )

    assert outcome.kind is OutcomeKind.REJECTED_BY_GATE
    assert outcome.final_state == CandidateState.CANDIDATE_REJECTED.value
    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.CANDIDATE_REJECTED.value
    assert CampaignRepository(conn).get(campaign.campaign_id).state == "ACTIVE"
    assert OOSResultRepository(conn).get(campaign.id) is None


# --- Phase 3: retry classification ---------------------------------------


def test_mission_retry_scopes_each_tester_reservation_to_its_attempt_and_preserves_retry_unit() -> None:
    from rtb.orchestrator.driver import _attempt_scoped_reserver

    reservations: set[tuple[str, str]] = set()
    dispatches: list[str] = []

    def reserve(kind: str, subject: str) -> None:
        identity = (kind, subject)
        if identity in reservations:
            raise ValueError("replayed")
        reservations.add(identity)

    scoped_reserve = _attempt_scoped_reserver(reserve)
    failures = iter((BacktestError("transient"), None))

    def step() -> None:
        scoped_reserve("MODEL1", "smoke")
        dispatches.append("tester")
        failure = next(failures)
        if failure is not None:
            raise failure

    _run_with_retry(
        step,
        RetryPolicy(max_attempts=2),
        before_retry=lambda _attempt: scoped_reserve("TRANSIENT_RETRY", "retry"),
    )

    assert dispatches == ["tester", "tester"]
    assert reservations == {
        ("MODEL1", "smoke;driver-attempt=1"),
        ("TRANSIENT_RETRY", "retry"),
        ("MODEL1", "smoke;driver-attempt=2"),
    }
    with pytest.raises(ValueError, match="replayed"):
        reserve("MODEL1", "smoke;driver-attempt=2")


def test_mission_retry_budget_refusal_stops_before_repeated_tester_dispatch() -> None:
    from rtb.orchestrator.driver import _attempt_scoped_reserver

    for exhausted_kind in ("TRANSIENT_RETRY", "MODEL1"):
        dispatches: list[str] = []
        calls: list[tuple[str, str]] = []
        failures = iter((BacktestError("transient"), None))

        def reserve(
            kind: str,
            subject: str,
            *,
            calls: list[tuple[str, str]] = calls,
            exhausted_kind: str = exhausted_kind,
        ) -> None:
            calls.append((kind, subject))
            if kind == exhausted_kind and (
                kind == "TRANSIENT_RETRY" or subject.endswith("driver-attempt=2")
            ):
                raise ValueError("budget is exhausted")

        scoped_reserve = _attempt_scoped_reserver(reserve)

        def step(
            *,
            scoped_reserve: object = scoped_reserve,
            dispatches: list[str] = dispatches,
            failures: object = failures,
        ) -> None:
            assert callable(scoped_reserve)
            scoped_reserve("MODEL1", "smoke")
            dispatches.append("tester")
            failure = next(failures)
            if failure is not None:
                raise failure

        with pytest.raises(ValueError, match="budget is exhausted"):
            _run_with_retry(
                step,
                RetryPolicy(max_attempts=2),
                before_retry=lambda _attempt, scoped_reserve=scoped_reserve: scoped_reserve(
                    "TRANSIENT_RETRY", "retry"
                ),
            )

        assert dispatches == ["tester"]
        assert calls[0] == ("MODEL1", "smoke;driver-attempt=1")
        if exhausted_kind == "TRANSIENT_RETRY":
            assert calls[1] == ("TRANSIENT_RETRY", "retry")
        else:
            assert calls[1] == ("TRANSIENT_RETRY", "retry")
            assert calls[2] == ("MODEL1", "smoke;driver-attempt=2")


def test_driver_retry_reserves_global_budget_before_the_repeated_step() -> None:
    events: list[tuple[str, int]] = []
    failures = iter((BacktestError("transient"), None))

    def step() -> None:
        events.append(("step", len(events)))
        failure = next(failures)
        if failure is not None:
            raise failure

    _run_with_retry(
        step,
        RetryPolicy(max_attempts=2),
        before_retry=lambda attempt: events.append(("reserve", attempt)),
    )

    assert events == [("step", 0), ("reserve", 2), ("step", 2)]


def test_retryable_failure_is_not_chained_to_later_ownership_refusal() -> None:
    prior_cause = RuntimeError("pre-existing ownership diagnostic")
    ownership_refusal = StagedOptimizationBlocked("claimed")
    ownership_refusal.__cause__ = prior_cause
    failures = iter((BacktestError("actual tester failure"), ownership_refusal))

    def step() -> None:
        raise next(failures)

    with pytest.raises(StagedOptimizationBlocked) as raised:
        _run_with_retry(step, RetryPolicy(max_attempts=2))

    assert raised.value is ownership_refusal
    assert raised.value.__cause__ is prior_cause
    assert prior_cause.__cause__ is None
    assert raised.value.__notes__ == [
        "Prior retryable failure: BacktestError: BacktestError('actual tester failure')"
    ]
    formatted = "".join(traceback.format_exception(raised.value))
    assert "actual tester failure" in formatted
    assert "claimed" in formatted
    assert "pre-existing ownership diagnostic" in formatted


def test_retryable_error_retries_same_step_and_succeeds(conn: sqlite3.Connection) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn, name="retry_ok", entry_state=CandidateState.OPTIMIZED
    )
    fake = FakeTester([BacktestError("transient tester failure"), _make_profitable_report()])

    outcome = _run(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        deps=fake.deps(),
        retry_policy=RetryPolicy(max_attempts=2),
    )

    assert outcome.kind is OutcomeKind.APPROVED
    # First attempt's fold-0 call failed; the whole step was re-run from
    # fold 0 -- proven by more than one call total.
    assert len(fake.calls) > 1


def test_fold_execution_error_retries_same_step_and_succeeds(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fold execution is retryable through the central taxonomy, not a local catch."""
    campaign, candidate, strategy, _ = _setup(
        conn, name="fold_retry_ok", entry_state=CandidateState.OPTIMIZED
    )
    import rtb.orchestrator.driver as driver_module

    real_run_walk_forward = driver_module.run_walk_forward
    calls = {"count": 0}

    def fail_once(*args: object, **kwargs: object):
        calls["count"] += 1
        if calls["count"] == 1:
            raise FoldExecutionError("transient fold execution failure")
        return real_run_walk_forward(*args, **kwargs)

    monkeypatch.setattr(driver_module, "run_walk_forward", fail_once)
    fake = FakeTester([_make_profitable_report()])

    outcome = _run(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        deps=fake.deps(),
        retry_policy=RetryPolicy(max_attempts=2),
    )

    assert outcome.kind is OutcomeKind.APPROVED
    assert calls["count"] == 2


def test_retryable_error_exhausted_returns_inconclusive_no_mutation(
    conn: sqlite3.Connection,
) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn, name="retry_exhausted", entry_state=CandidateState.OPTIMIZED
    )
    fake = FakeTester([BacktestError("persistent tester failure")])

    outcome = _run(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        deps=fake.deps(),
        retry_policy=RetryPolicy(max_attempts=2),
    )

    assert outcome.kind is OutcomeKind.INCONCLUSIVE
    assert outcome.attempts == 2
    assert "GridPointExecutionError" in outcome.failure
    # An exhausted ordinary retry is not the narrowly authorized
    # revalidation relaunch path, including in its operator document.
    assert outcome.retry_hint is None
    from rtb.orchestrator.bootstrap import outcome_to_document

    document, _exit_code = outcome_to_document(
        outcome,
        candidate_id=candidate.candidate_id,
        campaign_id=campaign.campaign_id,
        strategy=strategy,
        max_attempts=2,
    )
    assert document["retry_hint"] == "retry-may-help"
    assert document["retry_hint"] != "relaunch-authorized-drive"
    assert outcome.terminal_retry_disposition is TerminalRetryDisposition.RETRYABLE
    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.OPTIMIZED.value


def test_nonretryable_inconclusive_is_immediate_no_retry(conn: sqlite3.Connection) -> None:
    strict_wf = WalkForwardConfig(min_trades_per_fold=999)
    configs = _configs(walk_forward=strict_wf)
    campaign, candidate, strategy, _ = _setup(
        conn,
        name="nonretryable",
        entry_state=CandidateState.OPTIMIZED,
        configs=configs,
    )
    # min_trades_per_fold set impossibly high so the FIRST (profitable,
    # 40-trade) fold report deterministically triggers
    # InsufficientFoldTradesError -- a degenerate-data condition, not a
    # tester execution failure.
    fake = FakeTester([_make_profitable_report()])

    outcome = _run(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        deps=fake.deps(),
        configs=configs,
        retry_policy=RetryPolicy(max_attempts=2),
    )

    assert outcome.kind is OutcomeKind.INCONCLUSIVE
    assert outcome.attempts == 1
    assert len(fake.calls) == 6
    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.OPTIMIZED.value


def test_twf_nonretryable_inconclusive_keeps_retry_will_not_help_hint(
    conn: sqlite3.Connection,
) -> None:
    """TWF failures retain the generic D9 hint, never a relaunch authorization."""
    from rtb.orchestrator.bootstrap import outcome_to_document

    configs = _configs(walk_forward=WalkForwardConfig(min_trades_per_fold=999))
    campaign, candidate, strategy, _ = _setup(
        conn, name="twf_retry_hint", entry_state=CandidateState.OPTIMIZED, configs=configs
    )
    outcome = _run(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        deps=FakeTester([_make_profitable_report()]).deps(),
        configs=configs,
        retry_policy=RetryPolicy(max_attempts=2),
    )

    assert outcome.kind is OutcomeKind.INCONCLUSIVE
    assert outcome.attempts == 1
    assert outcome.retry_hint is None
    document, _exit_code = outcome_to_document(
        outcome,
        candidate_id=candidate.candidate_id,
        campaign_id=campaign.campaign_id,
        strategy=strategy,
        max_attempts=2,
    )
    assert document["retry_hint"] == "retry-will-not-help"



def test_mixed_retryable_then_nonretryable_reports_true_attempt_count(
    conn: sqlite3.Connection,
) -> None:
    """Judgment Day FIX-5: a RETRYABLE failure on attempt 1 followed by
    a NONRETRYABLE_INCONCLUSIVE failure on the retry (attempt 2) must
    report `attempts == 2` -- previously hardcoded to `1` regardless of
    how many attempts preceded the deterministic failure."""
    strict_wf = WalkForwardConfig(min_trades_per_fold=999)
    configs = _configs(walk_forward=strict_wf)
    campaign, candidate, strategy, _ = _setup(
        conn,
        name="mixed_attempts",
        entry_state=CandidateState.OPTIMIZED,
        configs=configs,
    )
    fake = FakeTester([BacktestError("transient tester failure"), _make_profitable_report()])

    outcome = _run(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        deps=fake.deps(),
        configs=configs,
        retry_policy=RetryPolicy(max_attempts=2),
    )

    assert outcome.kind is OutcomeKind.INCONCLUSIVE
    assert outcome.attempts == 2
    assert "InsufficientFoldTradesError" in outcome.failure
    assert outcome.terminal_retry_disposition is TerminalRetryDisposition.NONRETRYABLE
    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.OPTIMIZED.value


def test_empty_oos_deals_do_not_feed_monte_carlo(
    conn: sqlite3.Connection,
) -> None:
    """An empty final-OOS deal set is never used as Monte Carlo input."""
    degenerate_oos_report = BacktestReport(
        metrics=BacktestMetrics(
            total_net_profit=100.0,
            gross_profit=100.0,
            gross_loss=0.0,
            profit_factor=999.0,
            expected_payoff=100.0,
            total_trades=0,
            max_drawdown=0.0,
            max_drawdown_percent=0.0,
        ),
        deals=(),
    )
    campaign, candidate, strategy, _ = _setup(
        conn,
        name="empty_oos_deals",
        entry_state=CandidateState.SENSITIVITY_PASSED,
        oos_report=degenerate_oos_report,
    )
    fake = FakeTester([_make_profitable_report()])

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps()
    )

    assert outcome.kind is OutcomeKind.APPROVED
    assert outcome.attempts == 1
    assert len(fake.calls) == 0
    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.APPROVED_FOR_DEMO.value


def test_unclassified_exception_propagates_unchanged_no_retry(conn: sqlite3.Connection) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn, name="unclassified", entry_state=CandidateState.OPTIMIZED
    )
    fake = FakeTester([TypeError("an unclassified, non-tester-domain bug")])

    with pytest.raises(TypeError):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            deps=fake.deps(),
            retry_policy=RetryPolicy(max_attempts=2),
        )

    assert len(fake.calls) == 1
    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.OPTIMIZED.value


def test_deterministic_repeated_run_from_fresh_identical_state(tmp_path: Path) -> None:
    def _run_once() -> tuple:
        conn = db.connect(":memory:")
        campaign = _make_campaign(conn, campaign_id="camp_det")
        strategy = _register_strategy(conn, strategy_id="strat_det", magic=920001)
        candidate = _make_candidate(
            conn, campaign=campaign, candidate_id="cand_det", strategy=strategy
        )
        candidate, _ = _advance_candidate(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            target=CandidateState.SMOKE_TEST_PASSED,
        )
        fake = FakeTester(
            [_make_profitable_report()]
            + [_optimization_probe_report()] * _OPTIMIZATION_GRID_SIZE
            + [_make_profitable_report()]
        )
        outcome = _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps()
        )
        log = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        mc = MonteCarloResultRepository(conn).get(candidate.id)
        return outcome, tuple((row.to_state, row.reason) for row in log), mc.result_json

    outcome_1, log_1, mc_json_1 = _run_once()
    outcome_2, log_2, mc_json_2 = _run_once()

    assert outcome_1 == outcome_2
    assert log_1 == log_2
    assert mc_json_1 == mc_json_2


# --- Phase 4: fresh campaign/usage re-reads (Judgment Day FIX-6) --------


def test_stale_campaign_snapshot_does_not_mask_rejection_before_optimized_step(
    conn: sqlite3.Connection,
) -> None:
    """A campaign rejected OUT-OF-BAND between pipeline entry and the
    `BACKTESTED -> OPTIMIZED` step must be detected at that step -- the
    driver's own entry-time `campaign` snapshot (still `ACTIVE`) must
    never be what the ACTIVE-ness check sees.

    (This docstring used to name `transition()`'s guard, which never was
    the layer here: `_step_backtested()` goes through
    `evaluate_optimization_gate()`, not `machine.transition()`. See the
    comment in the body for which layer answers today.)"""
    campaign, candidate, strategy, _ = _setup(
        conn, name="stale_campaign", entry_state=CandidateState.BACKTESTED
    )
    # Simulate an out-of-band rejection (e.g. a concurrent limit
    # violation) between this call's entry and the BACKTESTED step --
    # never through the driver itself.
    conn.execute("UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,))
    conn.commit()
    # WHICH LAYER ANSWERS changed, and the distinction matters for what
    # this test still proves. It used to be the gate: the grid dispatched
    # in full and `evaluate_optimization_gate()`'s own in-transaction
    # fresh-state guard refused. Since `_refuse_if_campaign_closed()` was
    # added ahead of the dispatch, the refusal now comes from the driver
    # step and the grid never runs -- so what this test pins today is the
    # invariant "a stale ACTIVE snapshot never masks an out-of-band
    # rejection", not which layer enforces it. The gate's own guard is
    # pinned directly by
    # `test_optimization_gate.py::TestClosedCampaignRefusedByTheGateItself`,
    # which calls the gate with no driver in the way -- added when this
    # test stopped being its only route.
    #
    # The report is still the probe (a selectable point, non-zero
    # drawdown) so that reverting the preflight puts this test back on
    # its original path instead of failing for an unrelated reason.
    fake = FakeTester([_optimization_probe_report()])

    with pytest.raises(CampaignClosedError):
        _run(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps())

    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.BACKTESTED.value


@pytest.mark.parametrize(
    "entry_state",
    [
        CandidateState.GENERATED,
        CandidateState.COMPILED,
        CandidateState.SMOKE_TEST_PASSED,
        CandidateState.OPTIMIZED,
    ],
)
def test_closed_campaign_refuses_every_single_process_dispatch_before_it_runs(
    conn: sqlite3.Connection, entry_state: CandidateState
) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn, name=f"closed_single_{entry_state.value.lower()}", entry_state=entry_state
    )
    conn.execute("UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,))
    conn.commit()
    fake = FakeTester([_make_profitable_report()])

    with pytest.raises(CampaignClosedError):
        _run(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps())

    assert fake.calls == []
    assert CandidateRepository(conn).get(candidate.candidate_id).state == entry_state.value


# --- Phase 5: config validation (Judgment Day FIX-7) --------------------


def test_retry_policy_rejects_non_positive_max_attempts() -> None:
    with pytest.raises(OrchestratorError):
        RetryPolicy(max_attempts=0)


@pytest.mark.parametrize("bad", [float("nan"), 1.5, True])
def test_retry_policy_rejects_non_int_max_attempts(bad: object) -> None:
    """Judgment Day Phase-9 consolidated audit, item 2a: a bare `< 1`
    check lets `float('nan')` silently construct here (`nan < 1` is
    `False`), which then also disables every downstream `attempts >=
    retry_policy.max_attempts` comparison in `_run_with_retry()` --
    fail-open into unbounded retries. Must fail closed on any non-int
    (including a float that happens to be an integer value, and `bool`,
    an `int` subclass but not a genuine count) at construction."""
    with pytest.raises(OrchestratorError):
        RetryPolicy(max_attempts=bad)  # type: ignore[arg-type]


# --- Phase 6: IS/OOS window boundary (Judgment Day Phase-9 consolidated -
# audit, item 1) -----------------------------------------------------------


def _make_campaign_adjacent_is_oos(conn: sqlite3.Connection, *, campaign_id: str) -> Campaign:
    """A campaign whose `train_end_utc` calendar day equals its
    `oos_start_utc` calendar day -- the standard adjacent-window shape
    that previously wedged an honest `_step_backtested()` dispatch."""
    return CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json="{}",
        limits=_GENEROUS_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2020-06-30T00:00:00Z",
        validation_start_utc="2020-06-30T00:00:00Z",
        validation_end_utc="2020-06-30T00:00:00Z",
        oos_start_utc="2020-06-30T00:00:00Z",
        oos_end_utc="2021-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
        execution_fidelity=ExecutionFidelityPolicy(),
    )


def test_backtested_step_with_adjacent_is_oos_window_does_not_wedge(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    """Judgment Day Phase-9 consolidated audit, items 1 + 10 (HIGH): a
    campaign whose `train_end_utc` calendar day equals `oos_start_utc`'s
    own calendar day (the standard adjacent-window shape, as in
    `test_optimization_gate.py`'s own fixtures) previously drove BOTH
    the optimization backtest's `to_date`/`evaluation_to_utc`
    (`_step_backtested()`, item 1) AND the walk-forward -> sensitivity
    backtest's `to_date`/`evaluation_to_utc` (`_step_walk_forward_
    passed()`, item 10, the identical sibling shape) straight through as
    `train_end` (== `oos_start`) -- 1-day OOS bleed on each backtest
    dispatch, AND each evaluation window got rejected by its own gate's
    `eval_to >= oos_start` confinement guard (`OptimizationEvidenceError`
    / `SensitivityEvidenceError`), classified `NONRETRYABLE_INCONCLUSIVE`
    -- permanently wedging the candidate at `BACKTESTED` /
    `WALK_FORWARD_PASSED` respectively on every retry. Both dispatches
    must now clamp strictly before `oos_start`, so the pipeline drives
    ALL THE WAY through `OPTIMIZED` -> `OUT_OF_SAMPLE_PASSED` ->
    `WALK_FORWARD_PASSED` -> `SENSITIVITY_PASSED` -> `MONTE_CARLO_PASSED`
    -> `APPROVED_FOR_DEMO` cleanly for this adjacent-window campaign,
    with every in-sample-window dispatch's `to_date` strictly before
    `oos_start`."""
    campaign = _make_campaign_adjacent_is_oos(conn, campaign_id="camp_adjacent")
    strategy = _register_strategy(conn, strategy_id="strat_adjacent", magic=930001)
    candidate = _make_candidate(
        conn, campaign=campaign, candidate_id="cand_adjacent", strategy=strategy
    )
    candidate, _ = _advance_candidate(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        target=CandidateState.BACKTESTED,
    )
    assert candidate.state == CandidateState.BACKTESTED.value
    fake = FakeTester(
        [_optimization_probe_report()] * _OPTIMIZATION_GRID_SIZE + [_make_profitable_report()]
    )

    outcome = _run(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        deps=fake.deps(),
        artifacts=dataclasses.replace(_artifacts(), jobs_cwd=tmp_path),
    )

    assert outcome.kind is OutcomeKind.APPROVED
    rows = OptimizationResultRepository(conn).list_for_candidate(candidate.id)
    assert len(rows) == 1
    assert rows[0].passed is True
    wf = WalkForwardResultRepository(conn).get(candidate.id)
    assert wf is not None
    assert wf.passed is True
    sensitivity = SensitivityResultRepository(conn).get(candidate.id)
    assert sensitivity is not None
    assert sensitivity.passed is True

    sensitivity_calls = [
        call for call in fake.calls if call.cwd is not None and call.cwd.parent == tmp_path / "sens"
    ]
    assert len(sensitivity_calls) == len(
        generate_perturbation_grid(json.loads(candidate.params_json), _configs().sensitivity)
    )
    assert all(call.from_date == date(2020, 1, 1) for call in sensitivity_calls)
    assert all(call.to_date == date(2020, 6, 29) for call in sensitivity_calls)
    oos_calls = [call for call in fake.calls if call.cwd == tmp_path / "oos"]
    assert len(oos_calls) == 1
    last_sensitivity_call = max(fake.calls.index(call) for call in sensitivity_calls)
    assert last_sensitivity_call < fake.calls.index(oos_calls[0])


def _make_campaign_degenerate_single_day(conn: sqlite3.Connection, *, campaign_id: str) -> Campaign:
    """A campaign whose in-sample window has already collapsed to a
    single day (`train_start_utc == train_end_utc == oos_start_utc`,
    never validated at campaign-creation time) -- Judgment Day Phase-9
    consolidated audit ROUND 2, item R1: `_in_sample_upper_bound()`'s
    own `min(train_end, oos_start - 1 day)` computation, un-floored,
    returns a date STRICTLY BEFORE `train_start` for this exact shape."""
    return CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json="{}",
        limits=_GENEROUS_LIMITS,
        train_start_utc="2020-06-30T00:00:00Z",
        train_end_utc="2020-06-30T00:00:00Z",
        validation_start_utc="2020-06-30T00:00:00Z",
        validation_end_utc="2020-06-30T00:00:00Z",
        oos_start_utc="2020-06-30T00:00:00Z",
        oos_end_utc="2021-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
        execution_fidelity=ExecutionFidelityPolicy(),
    )


def test_backtested_step_with_degenerate_single_day_window_is_refused_before_dispatch(
    conn: sqlite3.Connection,
) -> None:
    """Judgment Day Phase-9 consolidated audit ROUND 2, item R1 (MUST):
    a campaign whose in-sample window has collapsed below its own
    `train_start` (the degenerate single-day
    `train_start == train_end == oos_start` shape) must raise
    `InputBindingError` from `_in_sample_upper_bound()` BEFORE any
    tester dispatch -- never send an inverted `from_date > to_date`
    window to `deps.run_backtest_fn`.

    Change `orchestrator-walkforward-preflight` moved WHICH refusal a
    full drive of this campaign raises, and this test now pins the new
    one. The degenerate shape (`oos_start == train_start`) leaves an
    in-sample range of ZERO days, and `WalkForwardConfig` caps `n_folds`
    at a minimum of 2, so no config can ever build fold windows for it;
    the driver's fold preflight therefore refuses the drive with
    `UnusableRobustnessConfigError` before `_in_sample_upper_bound()` is
    ever reached. Both refusals are correct and both happen before any
    dispatch -- the assertion that matters (`fake.calls == []`, state
    unchanged) is unchanged, and the earlier refusal is strictly better
    because it also lands before the campaign's write-once robustness
    config is pinned.

    Item R1's own protection is NOT lost by this: it is pinned directly,
    against `_in_sample_upper_bound()` itself, by
    `test_in_sample_upper_bound_refuses_a_collapsed_window` below."""
    campaign = _make_campaign_degenerate_single_day(conn, campaign_id="camp_degenerate")
    strategy = _register_strategy(conn, strategy_id="strat_degenerate", magic=930030)
    candidate = _make_candidate(
        conn, campaign=campaign, candidate_id="cand_degenerate", strategy=strategy
    )
    candidate, _ = _advance_candidate(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        target=CandidateState.BACKTESTED,
    )
    assert candidate.state == CandidateState.BACKTESTED.value
    fake = FakeTester([_optimization_probe_report()])

    with pytest.raises(UnusableRobustnessConfigError):
        _run(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps())

    assert fake.calls == []
    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.BACKTESTED.value


def test_in_sample_upper_bound_refuses_a_collapsed_window() -> None:
    """Item R1's protection, pinned directly rather than through a full
    drive: `_in_sample_upper_bound()` must refuse a campaign whose
    in-sample window has collapsed below its own `train_start` (the
    degenerate `train_start == train_end == oos_start` shape), so no
    caller can ever derive an inverted `from_date > to_date` window from
    it.

    This is a UNIT assertion on purpose. The driver-level test above can
    no longer reach this helper for the degenerate shape -- the fold
    preflight refuses that campaign earlier -- so pinning R1 through the
    driver alone would have quietly stopped testing it."""
    collapsed = Campaign(
        id=1,
        campaign_id="camp_collapsed",
        spec_json="{}",
        limits_json="{}",
        train_start_utc="2020-06-29T00:00:00Z",
        train_end_utc="2020-06-29T00:00:00Z",
        validation_start_utc="2020-06-29T00:00:00Z",
        validation_end_utc="2020-06-29T00:00:00Z",
        oos_start_utc="2020-06-29T00:00:00Z",
        oos_end_utc="2021-01-01T00:00:00Z",
        state="ACTIVE",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    with pytest.raises(InputBindingError):
        _in_sample_upper_bound(collapsed)


def test_in_sample_upper_bound_accepts_a_single_day_training_window() -> None:
    """Item P3's counterpart, likewise pinned directly: a single-day
    TRAINING window (`train_start == train_end`) sits exactly ON the
    floor, never before it, and must be accepted -- returning
    `train_start` itself."""
    single_day = Campaign(
        id=1,
        campaign_id="camp_single_day",
        spec_json="{}",
        limits_json="{}",
        train_start_utc="2020-06-29T00:00:00Z",
        train_end_utc="2020-06-29T00:00:00Z",
        validation_start_utc="2020-06-30T00:00:00Z",
        validation_end_utc="2020-12-30T00:00:00Z",
        oos_start_utc="2020-12-31T00:00:00Z",
        oos_end_utc="2021-06-01T00:00:00Z",
        state="ACTIVE",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    assert _in_sample_upper_bound(single_day) == date(2020, 6, 29)


def _make_campaign_legit_single_day(conn: sqlite3.Connection, *, campaign_id: str) -> Campaign:
    """A GENUINELY LEGITIMATE single-day TRAINING window
    (`train_start_utc == train_end_utc`) -- Judgment Day Phase-9
    consolidated audit ROUND 3, item P3: `_in_sample_upper_bound()`'s
    floor-at-`train_start` guard (item R1) must NOT reject this shape --
    `is_upper == train_end == train_start` is exactly equal to, never
    before, `train_start`.

    `oos_start_utc` moved 2020-06-30 -> 2020-12-31 by change
    `orchestrator-walkforward-preflight`, and the reason is a real
    property of the pipeline rather than a fixture convenience. The
    driver now preflights fold geometry before pinning the campaign's
    write-once robustness config, and `WalkForwardConfig` caps `n_folds`
    at a MINIMUM of 2, so an in-sample range of `[train_start,
    oos_start)` shorter than `2 * min_fold_days` can never build fold
    windows under ANY config. The old one-day range was therefore not a
    campaign the pipeline could ever complete: it was guaranteed to
    wedge at the walk-forward step, one edge AFTER its single write-once
    out-of-sample look had been spent.

    The property under test is untouched by the move. `_in_sample_upper_
    bound()` is the EARLIER of `train_end` and `oos_start - 1 day`; with
    `train_end == train_start` it returns `train_start` either way, so
    `is_upper` still sits exactly ON the floor and the guard is still
    exercised at its boundary. The optimization grid still dispatches
    `from_date == to_date == train_end`, which is what the assertions
    below check."""
    return CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json="{}",
        limits=_GENEROUS_LIMITS,
        train_start_utc="2020-06-29T00:00:00Z",
        train_end_utc="2020-06-29T00:00:00Z",
        validation_start_utc="2020-06-30T00:00:00Z",
        validation_end_utc="2020-12-30T00:00:00Z",
        oos_start_utc="2020-12-31T00:00:00Z",
        oos_end_utc="2021-06-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
        execution_fidelity=ExecutionFidelityPolicy(),
    )


def test_backtested_step_with_legit_single_day_window_does_not_reject_boundary(
    conn: sqlite3.Connection,
) -> None:
    """Judgment Day Phase-9 consolidated audit ROUND 3, item P3
    (coverage, flagged by both judges as an untested boundary): a
    campaign whose in-sample window is a genuinely legitimate single day
    (`train_start_utc == train_end_utc`, with `oos_start_utc` the very
    NEXT calendar day -- a real gap, not the degenerate `oos_start_utc
    == train_start_utc` shape item R1 targets) must NOT raise
    `InputBindingError` -- `_in_sample_upper_bound()` returns exactly
    `train_end == train_start` (equal to, never before, the floor), and
    the optimization grid dispatches with `to_date == train_end`."""
    campaign = _make_campaign_legit_single_day(conn, campaign_id="camp_legit_single_day")
    strategy = _register_strategy(conn, strategy_id="strat_legit_single_day", magic=930040)
    candidate = _make_candidate(
        conn, campaign=campaign, candidate_id="cand_legit_single_day", strategy=strategy
    )
    candidate, _ = _advance_candidate(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        target=CandidateState.BACKTESTED,
    )
    assert candidate.state == CandidateState.BACKTESTED.value
    fake = FakeTester(
        [_optimization_probe_report()] * _OPTIMIZATION_GRID_SIZE
        + [BacktestError("stop right after OPTIMIZED for this test's own scope")]
    )

    outcome = _run(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        deps=fake.deps(),
        retry_policy=RetryPolicy(max_attempts=1),
    )

    assert outcome.kind is OutcomeKind.INCONCLUSIVE
    assert outcome.stopped_at == CandidateState.OPTIMIZED.value
    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.OPTIMIZED.value
    single_day = date(2020, 6, 29)
    grid_calls = fake.calls[:_OPTIMIZATION_GRID_SIZE]
    assert len(grid_calls) == _OPTIMIZATION_GRID_SIZE
    assert all(call.from_date == single_day for call in grid_calls)
    assert all(call.to_date == single_day for call in grid_calls)  # to_date == train_end exactly


# --- Tick-dataset pinning seam (SDD change `campaign-tick-data-pinning`) ---


def _make_terminal_dir_for_pinning(tmp_path: Path) -> Path:
    """A minimal real terminal tree with one EURUSD tick-cache file --
    `_artifacts()` always binds `symbol="EURUSD"`, and the driver seam
    pins `binding.symbol`, so this fixture's own cache directory name
    must match it."""
    terminal_dir = tmp_path / "pin_terminal"
    cache_file = terminal_dir / "bases" / "Broker-Server" / "ticks" / "EURUSD" / "2020.01.tkc"
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_bytes(b"real-tick-cache-content-for-driver-seam-tests")
    return terminal_dir


class TestTickDatasetPinningSeam:
    """Driver tests for the required `tick_pin_terminal_dir` authority.

    Omitting it is an argument-shape failure before the driver body can
    launch or mutate anything; a declared directory pins once across two
    drives; a moved dataset propagates `TickDatasetMismatchError` before
    any state advance.
    """

    def test_omitting_the_parameter_launches_nothing_and_preserves_state(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign, candidate, strategy, _ = _setup(
            conn, name="tickpin_omit", entry_state=CandidateState.MONTE_CARLO_PASSED
        )
        fake = FakeTester([])

        with pytest.raises(TypeError, match="tick_pin_terminal_dir"):
            run_candidate_pipeline(
                conn,
                approved=_approved_target(),
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                artifacts=_artifacts(),
                configs=_configs(),
                usage=_SAFE_USAGE,
                now_fn=_now_fn_factory(),
                deps=fake.deps(),
            )

        assert fake.calls == []
        assert CandidateRepository(conn).get(candidate.candidate_id).state == (
            CandidateState.MONTE_CARLO_PASSED.value
        )
        row = conn.execute(
            "SELECT COUNT(*) FROM campaign_tick_datasets WHERE campaign_id = ?",
            (campaign.id,),
        ).fetchone()
        assert row[0] == 0

    def test_declared_directory_pins_once_across_two_drives(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Two SEPARATE `run_candidate_pipeline()` calls for the SAME
        candidate (the second re-entering at the SAME `BACKTESTED` state
        because the first call's own `FakeTester` script always fails
        the `OPTIMIZED` step's dispatch, so the candidate never advances
        past `BACKTESTED`) -- mirrors how
        `CampaignRobustnessConfigRepository`'s own binding is exercised
        by "every candidate/drive the campaign ever sees": the FIRST
        call inserts the pin, the SECOND is a pure verify-compare
        no-op, and exactly one row is ever persisted for this
        `(campaign, symbol)` pair."""
        terminal_dir = _make_terminal_dir_for_pinning(tmp_path)
        campaign, candidate, strategy, _ = _setup(
            conn, name="tickpin_two_drives", entry_state=CandidateState.BACKTESTED
        )
        fake = FakeTester([BacktestError("optimization dispatch never truly reached")])

        for _ in range(2):
            outcome = run_candidate_pipeline(
                conn,
                approved=_approved_target(),
                campaign=campaign,
                candidate=CandidateRepository(conn).get(candidate.candidate_id),
                strategy=strategy,
                artifacts=_artifacts(),
                configs=_configs(),
                usage=_SAFE_USAGE,
                now_fn=_now_fn_factory(),
                deps=fake.deps(),
                retry_policy=RetryPolicy(max_attempts=1),
                tick_pin_terminal_dir=terminal_dir,
                oos_spend_confirmed=True,
            )
            assert outcome.kind is OutcomeKind.INCONCLUSIVE
            # `stopped_at` names the state the driver was AT when the
            # step's dispatch failed (`BACKTESTED -> OPTIMIZED`'s own
            # entry state), not the target state it failed to reach.
            assert outcome.stopped_at == CandidateState.BACKTESTED.value

        # Stored `symbol` is CASEFOLDED (`snapshot.symbol`, not
        # `binding.symbol` -- FIX 2, case-insensitive matcher /
        # case-sensitive identity): `_artifacts()` binds `"EURUSD"`, so
        # the persisted row's key is `"eurusd"`.
        row_count = conn.execute(
            "SELECT COUNT(*) FROM campaign_tick_datasets WHERE campaign_id = ? AND symbol = ?",
            (campaign.id, "eurusd"),
        ).fetchone()[0]
        assert row_count == 1

    def test_moved_dataset_stops_before_any_state_advance(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        terminal_dir = _make_terminal_dir_for_pinning(tmp_path)
        campaign, candidate, strategy, _ = _setup(
            conn, name="tickpin_moved", entry_state=CandidateState.BACKTESTED
        )
        fake = FakeTester([BacktestError("optimization dispatch never truly reached")])

        first_outcome = run_candidate_pipeline(
            conn,
            approved=_approved_target(),
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            artifacts=_artifacts(),
            configs=_configs(),
            usage=_SAFE_USAGE,
            now_fn=_now_fn_factory(),
            deps=fake.deps(),
            retry_policy=RetryPolicy(max_attempts=1),
            tick_pin_terminal_dir=terminal_dir,
            oos_spend_confirmed=True,
        )
        assert first_outcome.kind is OutcomeKind.INCONCLUSIVE
        calls_after_first_drive = len(fake.calls)

        # The dataset "moves": the cached file's content changes.
        cache_file = terminal_dir / "bases" / "Broker-Server" / "ticks" / "EURUSD" / "2020.01.tkc"
        cache_file.write_bytes(b"moved-content-differs-from-the-first-pinned-drive")

        with pytest.raises(TickDatasetMismatchError):
            run_candidate_pipeline(
                conn,
                approved=_approved_target(),
                campaign=campaign,
                candidate=CandidateRepository(conn).get(candidate.candidate_id),
                strategy=strategy,
                artifacts=_artifacts(),
                configs=_configs(),
                usage=_SAFE_USAGE,
                now_fn=_now_fn_factory(),
                deps=fake.deps(),
                retry_policy=RetryPolicy(max_attempts=1),
                tick_pin_terminal_dir=terminal_dir,
                oos_spend_confirmed=True,
            )

        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.BACKTESTED.value
        assert len(fake.calls) == calls_after_first_drive


# --- Robustness-config preflight: the campaign-wedge trap ---------------
#
# Change `campaign-robustness-config-preflight`. The defect these pin:
# `run_candidate_pipeline()` pinned the campaign's canonical robustness
# config write-once BEFORE the dispatch loop, while the grid that config
# has to build was only constructed much later. A config that could not
# build that grid therefore became permanently canonical, the drive
# reported a plain INCONCLUSIVE outcome (reading as "transient, retry"),
# and every later drive -- including one with a CORRECTED config -- was
# refused against the pinned row. Only a new campaign recovered.


def _float_step_optimization_configs() -> PipelineConfigs:
    """`_configs()` with a FLOAT optimization step. The candidate's own
    `params_json` is `{"period": 14}` -- an int -- and
    `rtb.optimization.grid` refuses an int base paired with a float step,
    so this is the smallest config that reproduces the wedge. Note how
    little separates it from the healthy one: in JSON, `1` decodes to an
    int step and `1.0` to a float one."""
    return dataclasses.replace(
        _configs(),
        optimization=OptimizationConfig(
            axes=(OptimizationAxis(name="period", step=1.0, n_steps=1),),
            promotion_shortlist_k=2,
        ),
    )


def _float_step_sensitivity_configs() -> PipelineConfigs:
    """The same defect one pipeline edge later: `rtb.sensitivity.grid`
    carries an identical int-base/float-step refusal, so the
    `sensitivity` section can wedge a campaign by the same route as the
    `optimization` one."""
    return dataclasses.replace(
        _configs(),
        sensitivity=SensitivityConfig(
            perturbations=(ParameterPerturbation(name="period", step=1.0, n_steps=2),)
        ),
    )


def test_unusable_optimization_config_refused_before_the_campaign_pin(
    conn: sqlite3.Connection,
) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn, name="opt_wedge", entry_state=CandidateState.BACKTESTED
    )
    repo = CampaignRobustnessConfigRepository(conn)
    assert repo.get(campaign.id) is None

    with pytest.raises(UnusableRobustnessConfigError, match="'optimization'"):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            deps=FakeTester([]).deps(),
            configs=_float_step_optimization_configs(),
        )

    # The whole point: nothing was pinned, so the campaign is still usable.
    assert repo.get(campaign.id) is None
    assert CandidateRepository(conn).get(candidate.candidate_id).state == (
        CandidateState.BACKTESTED.value
    )


def test_unusable_sensitivity_config_refused_before_the_campaign_pin(
    conn: sqlite3.Connection,
) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn, name="sens_wedge", entry_state=CandidateState.BACKTESTED
    )
    repo = CampaignRobustnessConfigRepository(conn)

    with pytest.raises(UnusableRobustnessConfigError, match="'sensitivity'"):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            deps=FakeTester([]).deps(),
            configs=_float_step_sensitivity_configs(),
        )

    assert repo.get(campaign.id) is None


# --- walk_forward section of the preflight (change
# --- `orchestrator-walkforward-preflight`) ------------------------------


def _unbuildable_fold_configs() -> PipelineConfigs:
    """A `walk_forward` config whose fold geometry cannot be built for
    `_make_campaign()`'s in-sample range. Nothing exotic: these are the
    DEFAULT `WalkForwardConfig` values (`n_folds=5`, `min_fold_days=30`),
    which need at least 150 in-sample days."""
    return _configs(walk_forward=WalkForwardConfig(n_folds=5, min_fold_days=30))


def _make_campaign_short_in_sample(conn: sqlite3.Connection, *, campaign_id: str) -> Campaign:
    """90 in-sample days -- `90 // 5 = 18`, below the default
    `min_fold_days=30`. This is the wedge in its plainest form: a
    perfectly ordinary campaign shape plus the SHIPPED DEFAULT
    walk-forward config."""
    return CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json="{}",
        limits=_GENEROUS_LIMITS,
        train_start_utc="2021-01-01T00:00:00Z",
        train_end_utc="2021-03-15T00:00:00Z",
        validation_start_utc="2021-03-16T00:00:00Z",
        validation_end_utc="2021-03-31T00:00:00Z",
        oos_start_utc="2021-04-01T00:00:00Z",
        oos_end_utc="2021-09-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
        execution_fidelity=ExecutionFidelityPolicy(),
    )


def test_unbuildable_fold_geometry_is_refused_before_the_config_is_pinned(
    conn: sqlite3.Connection,
) -> None:
    """The defect this section closes. Fold geometry is a pure function
    of the campaign's own immutable dates and the config, so it is fully
    knowable here -- yet it used to be checked only at the walk-forward
    step, one edge AFTER the campaign's single write-once out-of-sample
    look had been spent. `FoldWindowError` is non-retryable, so that
    landing was permanent: the candidate could never advance,
    `CampaignClosedError` blocked creating a replacement, and the pinned
    config could never be amended.

    Note the campaign is ordinary and the config is the SHIPPED DEFAULT.
    Reaching this wedge required no unusual input at all."""
    campaign = _make_campaign_short_in_sample(conn, campaign_id="camp_short_is")
    strategy = _register_strategy(conn, strategy_id="strat_short_is", magic=930050)
    candidate = _make_candidate(
        conn, campaign=campaign, candidate_id="cand_short_is", strategy=strategy
    )
    candidate, _ = _advance_candidate(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        target=CandidateState.BACKTESTED,
    )
    fake = FakeTester([])

    with pytest.raises(UnusableRobustnessConfigError, match="'walk_forward'"):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            deps=fake.deps(),
            configs=_unbuildable_fold_configs(),
        )

    # Refused before ANY dispatch and before ANY durable write: no
    # canonical robustness config was pinned, so the campaign is still
    # usable with a corrected config.
    assert fake.calls == []
    assert CampaignRobustnessConfigRepository(conn).get(campaign.id) is None
    assert CandidateRepository(conn).get(candidate.candidate_id).state == (
        CandidateState.BACKTESTED.value
    )


def test_the_refusal_attributes_a_campaign_shape_fault_to_the_campaign(
    conn: sqlite3.Connection,
) -> None:
    """Two different faults reach this refusal and they need different
    actions, so the message must not blame both on the config. A
    non-positive in-sample range is a property of the CAMPAIGN, whose
    dates are immutable -- no `--config` edit can ever satisfy it, and
    telling an operator to go edit one sends them to a fault that is not
    there. A merely-too-demanding config on a real range is the opposite:
    editing it is exactly the fix.

    This mirrors the discipline `_refuse()` already applies to its own
    base/step hint, which was made conditional for the same reason."""
    degenerate = _make_campaign_degenerate_single_day(conn, campaign_id="camp_attr_degen")
    strategy = _register_strategy(conn, strategy_id="strat_attr_degen", magic=930080)
    candidate = _make_candidate(
        conn, campaign=degenerate, candidate_id="cand_attr_degen", strategy=strategy
    )
    candidate, _ = _advance_candidate(
        conn,
        campaign=degenerate,
        candidate=candidate,
        strategy=strategy,
        target=CandidateState.BACKTESTED,
    )
    with pytest.raises(UnusableRobustnessConfigError) as degenerate_exc:
        verify_robustness_config_usable(conn, candidate=candidate, configs=_configs())
    assert "CAMPAIGN's own shape" in str(degenerate_exc.value)
    assert "No --config edit can satisfy it" in str(degenerate_exc.value)
    assert "0 day(s)" in str(degenerate_exc.value)

    short = _make_campaign_short_in_sample(conn, campaign_id="camp_attr_short")
    strategy_b = _register_strategy(conn, strategy_id="strat_attr_short", magic=930090)
    candidate_b = _make_candidate(
        conn, campaign=short, candidate_id="cand_attr_short", strategy=strategy_b
    )
    candidate_b, _ = _advance_candidate(
        conn,
        campaign=short,
        candidate=candidate_b,
        strategy=strategy_b,
        target=CandidateState.BACKTESTED,
    )
    with pytest.raises(UnusableRobustnessConfigError) as short_exc:
        verify_robustness_config_usable(
            conn, candidate=candidate_b, configs=_unbuildable_fold_configs()
        )
    message = str(short_exc.value)
    assert "CAMPAIGN's own shape" not in message
    assert "in-sample range is 90 day(s)" in message
    assert "editing this config to fit it" in message


def test_a_one_day_in_sample_range_is_attributed_to_the_campaign(
    conn: sqlite3.Connection,
) -> None:
    """The boundary the FIRST version of this attribution got wrong, and
    the reason it is now a probe rather than an arithmetic threshold.

    A 1-day in-sample range is NOT "non-positive", so a `<= 0` test
    routes it to the config-blame branch -- but no legal config can
    serve it: `WalkForwardConfig` validates `n_folds >= 2` and
    `min_fold_days >= 1`, and `total_days // n_folds` is `1 // 2 == 0`,
    below `min_fold_days`, for every constructible config. Telling an
    operator to edit `--config` here sends them to a fault that is not
    there.

    The campaign shape is legitimate and persists cleanly
    (`train_start == train_end`, `oos_start` the next day), so this
    branch is genuinely reachable rather than theoretical."""
    campaign = CampaignRepository(conn).create(
        campaign_id="camp_one_day_is",
        spec_json="{}",
        limits=_GENEROUS_LIMITS,
        train_start_utc="2020-06-29T00:00:00Z",
        train_end_utc="2020-06-29T00:00:00Z",
        validation_start_utc="2020-06-29T00:00:00Z",
        validation_end_utc="2020-06-29T00:00:00Z",
        oos_start_utc="2020-06-30T00:00:00Z",
        oos_end_utc="2021-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    strategy = _register_strategy(conn, strategy_id="strat_one_day_is", magic=930100)
    candidate = _make_candidate(
        conn, campaign=campaign, candidate_id="cand_one_day_is", strategy=strategy
    )
    candidate, _ = _advance_candidate(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        target=CandidateState.BACKTESTED,
    )

    with pytest.raises(UnusableRobustnessConfigError) as excinfo:
        verify_robustness_config_usable(conn, candidate=candidate, configs=_configs())

    message = str(excinfo.value)
    assert "CAMPAIGN's own shape" in message
    assert "1 day(s)" in message
    assert "No --config edit can satisfy it" in message
    # The precise wording that was wrong before: this campaign must NOT
    # be told that editing the config resolves anything.
    assert "editing this config to fit it" not in message


def test_a_buildable_fold_geometry_is_not_refused(conn: sqlite3.Connection) -> None:
    """The discrimination half. A guard that fired on every campaign
    would pass the test above while being an outage; this pins that the
    refusal tracks buildability and nothing else. Same campaign shape,
    same candidate, a `walk_forward` config whose folds DO fit the
    90-day range."""
    campaign = _make_campaign_short_in_sample(conn, campaign_id="camp_short_ok")
    strategy = _register_strategy(conn, strategy_id="strat_short_ok", magic=930060)
    candidate = _make_candidate(
        conn, campaign=campaign, candidate_id="cand_short_ok", strategy=strategy
    )
    candidate, _ = _advance_candidate(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        target=CandidateState.BACKTESTED,
    )

    verify_robustness_config_usable(
        conn,
        candidate=candidate,
        configs=_configs(walk_forward=WalkForwardConfig(n_folds=3, min_fold_days=15)),
    )


def test_a_candidate_past_the_walk_forward_edge_is_not_refused(
    conn: sqlite3.Connection,
) -> None:
    """The over-strictness guard, and the reason
    `_WALK_FORWARD_TRAVERSING_ENTRY_STATES` deliberately excludes
    `WALK_FORWARD_PASSED`. A candidate resuming AT that state has
    already crossed the edge and will never call
    `generate_fold_windows()` again, so refusing its drive over a fold
    geometry it will never build would be a fresh outage rather than
    caution -- the failure mode this codebase has already paid for once.
    The config passed below is unbuildable for this campaign
    (`517 // 20 = 25` in-sample days per fold, against
    `min_fold_days=100`), and the preflight must still accept the drive.

    The candidate is advanced on the STANDARD campaign rather than the
    short-in-sample one, because reaching `WALK_FORWARD_PASSED` at all
    requires the walk-forward step to have built its folds -- which is
    itself a neat confirmation that the geometry this preflight now
    checks is genuinely load-bearing."""
    campaign, candidate, _strategy, _ = _setup(
        conn, name="past_wf", entry_state=CandidateState.WALK_FORWARD_PASSED
    )
    assert candidate.state == CandidateState.WALK_FORWARD_PASSED.value
    unbuildable = WalkForwardConfig(n_folds=20, min_fold_days=100)
    with pytest.raises(FoldWindowError):
        generate_fold_windows(campaign.train_start_utc, campaign.oos_start_utc, unbuildable)

    verify_robustness_config_usable(
        conn, candidate=candidate, configs=_configs(walk_forward=unbuildable)
    )


def test_campaign_survives_the_refusal_and_a_corrected_config_drives_to_approved(
    conn: sqlite3.Connection,
) -> None:
    """The recovery half, and the reason the refusal has to precede the
    pin rather than merely be louder: after the refused drive, the SAME
    campaign accepts a corrected config and runs to `APPROVED_FOR_DEMO`,
    pinning the corrected config as canonical."""
    campaign, candidate, strategy, _ = _setup(
        conn, name="wedge_recovery", entry_state=CandidateState.BACKTESTED
    )

    with pytest.raises(UnusableRobustnessConfigError):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            deps=FakeTester([]).deps(),
            configs=_float_step_optimization_configs(),
        )

    fake = FakeTester(
        [_optimization_probe_report() for _ in range(_OPTIMIZATION_GRID_SIZE)]
        + [_make_profitable_report()]
    )
    outcome = _run(
        conn,
        campaign=campaign,
        candidate=CandidateRepository(conn).get(candidate.candidate_id),
        strategy=strategy,
        deps=fake.deps(),
        configs=_configs(),
    )

    assert outcome.kind is OutcomeKind.APPROVED
    pinned = CampaignRobustnessConfigRepository(conn).get(campaign.id)
    assert pinned is not None
    assert pinned.optimization_json == canonical_config_json(_configs().optimization)


def test_entry_state_past_both_grids_is_not_refused_over_a_config_it_never_builds(
    conn: sqlite3.Connection,
) -> None:
    """The over-strictness guard. A candidate resuming at
    `MONTE_CARLO_PASSED` builds NEITHER grid, so a config that could not
    build them must not block it -- a refusal that fires on a healthy
    input is an outage, not caution. Both float-step sections are applied
    at once to pin that neither one leaks past its own entry-state set.

    Exercises the predicate directly rather than through `_run()`: every
    entry state above `BACKTESTED` is reached via `_advance_candidate()`,
    which necessarily pins the campaign's canonical robustness config on
    the way, so a full drive could not be handed a DIFFERENT config here
    without tripping `RobustnessConfigMismatchError` first and testing
    that instead."""
    _, candidate, _, _ = _setup(
        conn, name="past_grids", entry_state=CandidateState.MONTE_CARLO_PASSED
    )
    unusable_for_both = dataclasses.replace(
        _configs(),
        optimization=OptimizationConfig(
            axes=(OptimizationAxis(name="period", step=1.0, n_steps=1),),
            promotion_shortlist_k=2,
        ),
        sensitivity=SensitivityConfig(
            perturbations=(ParameterPerturbation(name="period", step=1.0, n_steps=2),)
        ),
    )

    # Must not raise.
    verify_robustness_config_usable(conn, candidate=candidate, configs=unusable_for_both)


def test_sensitivity_only_entry_state_still_checks_sensitivity_but_not_optimization(
    conn: sqlite3.Connection,
) -> None:
    """`WALK_FORWARD_PASSED` sits BETWEEN the two grids: past the
    optimization grid, still short of the perturbation one. So a float
    optimization step must NOT refuse it, while a float sensitivity step
    must -- the two entry-state sets are genuinely different, not one set
    used twice. Predicate exercised directly, for the reason the previous
    test's docstring gives."""
    _, candidate, _, _ = _setup(
        conn, name="between_grids", entry_state=CandidateState.WALK_FORWARD_PASSED
    )

    with pytest.raises(UnusableRobustnessConfigError, match="'sensitivity'"):
        verify_robustness_config_usable(
            conn, candidate=candidate, configs=_float_step_sensitivity_configs()
        )

    # The optimization grid is already behind this candidate -- must not raise.
    verify_robustness_config_usable(
        conn, candidate=candidate, configs=_float_step_optimization_configs()
    )


def _bounds_shift_wedge_configs() -> PipelineConfigs:
    """The wedge that survived the first preflight, one channel over.

    The candidate's `params_json` is `{"period": 14}`. The optimization
    axis below reaches `14 +/- 2 = 12..16`, so the gate may legitimately
    select a best point of `16`. The perturbation declares
    `max_value=17` with `step=1, n_steps=2`, so its extremes are
    `base +/- 2`: at base `14` that is `12..16` and BUILDS, at base `16`
    it is `14..18` and `18 > 17` REFUSES.

    Checking the perturbation grid against the candidate's CURRENT
    params therefore passes, `put_once()` pins the config, and the real
    `WALK_FORWARD_PASSED -> SENSITIVITY_PASSED` step -- which re-reads
    the post-optimization best params -- then raises `GridSpecError`
    against a config no corrected `--config` can replace. Nothing about
    int-ness is involved, which is why the original preflight's
    int-preservation argument did not cover it."""
    return dataclasses.replace(
        _configs(),
        optimization=OptimizationConfig(
            axes=(OptimizationAxis(name="period", step=1, n_steps=2),),
            promotion_shortlist_k=2,
        ),
        sensitivity=SensitivityConfig(
            perturbations=(ParameterPerturbation(name="period", step=1, n_steps=2, max_value=17),)
        ),
    )


def _bounds_headroom_configs() -> PipelineConfigs:
    """`_bounds_shift_wedge_configs()` with ONE unit more headroom:
    `max_value=18` accommodates the worst reachable base (`16`, extremes
    `14..18`). Every reachable optimization point builds a perturbation
    grid, so this config must NOT be refused.

    The over-strictness control. The enumeration added by change
    `orchestrator-sensitivity-reachable-params` rejects a config when
    SOME reachable point breaks the grid; this pins that it does not
    reject one where none does. A guard that fires on a healthy input is
    an outage, not caution."""
    return dataclasses.replace(
        _bounds_shift_wedge_configs(),
        sensitivity=SensitivityConfig(
            perturbations=(ParameterPerturbation(name="period", step=1, n_steps=2, max_value=18),)
        ),
    )


def test_sensitivity_bounds_are_checked_against_every_reachable_optimization_point(
    conn: sqlite3.Connection,
) -> None:
    """THE control for change `orchestrator-sensitivity-reachable-params`.

    Against the previous predicate this passes: the perturbation grid
    was built once, from the candidate's own `{"period": 14}`, where the
    declared `max_value=17` is satisfied. The campaign was then pinned
    to a config the real sensitivity step would refuse on the
    optimization gate's own best point -- the exact post-pin wedge the
    preflight exists to prevent, reachable without any int/float
    involvement.

    The refusal must name the offending grid point, not just the
    section: an operator who is told only "sensitivity" would go looking
    at `{"period": 14}` and find nothing wrong with it."""
    _, candidate, _, _ = _setup(conn, name="bounds_shift", entry_state=CandidateState.BACKTESTED)

    with pytest.raises(UnusableRobustnessConfigError) as excinfo:
        verify_robustness_config_usable(
            conn, candidate=candidate, configs=_bounds_shift_wedge_configs()
        )

    message = str(excinfo.value)
    assert "'sensitivity'" in message
    assert "optimization grid point" in message
    # The offending base is 16 -- offset +2 from the candidate's own 14.
    assert "'period': 2" in message
    assert "18" in message and "17" in message


def test_a_reachable_point_set_that_all_builds_is_not_refused(
    conn: sqlite3.Connection,
) -> None:
    """The over-strictness control, and the twin of the test above: the
    SAME optimization axis and the SAME perturbation shape, differing
    only in one unit of declared headroom, must be accepted. Without
    this, "refuse when any reachable point fails" could degenerate into
    "refuse whenever an axis and a perturbation share a parameter"."""
    _, candidate, _, _ = _setup(conn, name="bounds_headroom", entry_state=CandidateState.BACKTESTED)

    # Must not raise.
    verify_robustness_config_usable(conn, candidate=candidate, configs=_bounds_headroom_configs())


def _discriminating_past_optimization_configs() -> PipelineConfigs:
    """A config that SEPARATES the two routings at `WALK_FORWARD_PASSED`,
    where `_bounds_shift_wedge_configs()` cannot.

    The arithmetic, and why the exact value matters. At this entry state
    the candidate's persisted best point is `{"period": 13}` -- NOT the
    original 14 (see the assertion in the test below, which pins it).
    With `max_value=16` and a perturbation of `step=1, n_steps=2`:

    - the CORRECT single-base check runs from 13, extremes `11..15`, and
      `15 <= 16` BUILDS -- so a correct implementation does not raise;
    - a REGRESSED implementation that enumerated the optimization grid
      here would run from bases `13 +/- 2 = 11..15`; base 15 gives
      extremes `13..17`, and `17 > 16` REFUSES.

    `_bounds_shift_wedge_configs()`'s own `max_value=17` cannot make that
    distinction, because the worst enumerated extreme from base 13 is
    exactly `15 + 2 = 17` and `sensitivity/grid.py` refuses on a STRICT
    `>` -- `17 > 17` is False, so BOTH routings build and the test would
    pass either way. Do not "simplify" this helper back into the wedge
    one: the single unit between 16 and 17 is the entire discriminating
    power of the test below."""
    return dataclasses.replace(
        _bounds_shift_wedge_configs(),
        sensitivity=SensitivityConfig(
            perturbations=(ParameterPerturbation(name="period", step=1, n_steps=2, max_value=16),)
        ),
    )


def test_enumeration_does_not_apply_once_optimization_is_behind_the_candidate(
    conn: sqlite3.Connection,
) -> None:
    """Above `BACKTESTED` there is nothing to enumerate: the gate has
    already chosen, and `_resolve_effective_params()` returns that same
    persisted best point, so the check is exact against ONE base.
    Enumerating the optimization grid there would re-introduce
    over-strictness for a candidate whose optimization step is behind it
    -- it would be refused over points the gate has already declined to
    select.

    Uses `_discriminating_past_optimization_configs()` rather than the
    wedge config: see that helper for why the wedge config's own bound
    lands exactly on a tie point here and so pins nothing."""
    _, candidate, _, _ = _setup(
        conn, name="past_optimization", entry_state=CandidateState.WALK_FORWARD_PASSED
    )

    # Pin the fixture this test's arithmetic depends on. The optimization
    # gate ran during `_advance_candidate()` and persisted a best point;
    # its equal-score grid is tie-broken by lowest index, so the base
    # here is 13, one step BELOW the candidate's original 14. If a future
    # fixture change moves it, the helper's 16-vs-17 reasoning no longer
    # holds and this fails loudly instead of silently pinning nothing.
    assert _resolve_effective_params(conn, candidate) == {"period": 13}

    # Must not raise: 13 +/- 2 = 11..15 is within max_value=16. A
    # regression that enumerated the optimization grid would reach base
    # 15, whose extreme 17 exceeds 16, and would raise here.
    verify_robustness_config_usable(
        conn, candidate=candidate, configs=_discriminating_past_optimization_configs()
    )


def test_a_base_independent_refusal_is_not_blamed_on_a_synthesised_grid_point(
    conn: sqlite3.Connection,
) -> None:
    """Several of `generate_perturbation_grid()`'s refusals do not depend
    on the base params at all: the spec-total-over-cap check reads only
    the config, and the absent-name check reads only the key set, which
    every optimization grid point shares with the candidate's own params.
    Such a refusal fires identically for EVERY enumerated base, so
    reporting the first synthesised point tried would blame a specific
    point for a fault that is not about that point. This test keeps
    `_configs()`'s own axis (`step=1, n_steps=1`) over `{"period": 14}`,
    so the grid is 13/14/15 and the first enumerated point is `period=13`
    -- a value the operator's config never mentions, and which has
    nothing to do with a perturbation naming a parameter that does not
    exist.

    Uses a perturbation naming a parameter the candidate does not carry.
    The refusal must therefore be attributed to the candidate's own
    effective params, with NO grid-point attribution at all."""
    _, candidate, _, _ = _setup(
        conn, name="base_independent", entry_state=CandidateState.BACKTESTED
    )
    absent_name = dataclasses.replace(
        _configs(),
        sensitivity=SensitivityConfig(
            perturbations=(ParameterPerturbation(name="not_a_param", step=1, n_steps=2),)
        ),
    )

    with pytest.raises(UnusableRobustnessConfigError) as excinfo:
        verify_robustness_config_usable(conn, candidate=candidate, configs=absent_name)

    message = str(excinfo.value)
    assert "'sensitivity'" in message
    # Anchored to the candidate id, NOT to a bare "own effective params":
    # the per-point label ends "... from its own effective params", so the
    # bare substring is present under BOTH attributions and would pin
    # nothing on its own. What separates them is what follows the
    # candidate's own possessive -- "'s own effective params (" for the
    # identity base, versus "'s params {...} -- optimization grid point"
    # for a synthesised one.
    assert f"candidate {candidate.candidate_id!r}'s own effective params (" in message
    assert "optimization grid point" not in message


def test_the_base_step_hint_is_stated_conditionally(
    conn: sqlite3.Connection,
) -> None:
    """The trailing base/step hint must not read as an assertion about
    THIS refusal. A bounds violation has nothing to do with int/float
    typing, and a flat "Note that JSON '1' decodes to an int step..."
    ending sent the operator to audit step types instead of widening the
    bound the message had just named."""
    _, candidate, _, _ = _setup(
        conn, name="conditional_hint", entry_state=CandidateState.BACKTESTED
    )

    with pytest.raises(UnusableRobustnessConfigError) as excinfo:
        verify_robustness_config_usable(
            conn, candidate=candidate, configs=_bounds_shift_wedge_configs()
        )

    message = str(excinfo.value)
    # The real cause is still named verbatim...
    assert "exceeds declared max_value" in message
    # ...and the typing hint is scoped, not asserted.
    assert "If (and only if) the message above names a base/step type mismatch" in message


# --- Campaign-state preflight before a whole structure of backtests ----


def _close_campaign(conn: sqlite3.Connection, campaign: Campaign) -> None:
    """Close `campaign` OUT OF BAND, with the statement the gate FAIL
    branches use verbatim (`walk_forward_gate`, `sensitivity_gate`,
    `montecarlo_gate` and `service.record_oos_result` all issue this
    exact `UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id`).
    `rtb.campaign.limits.enforce_campaign_limits` reaches the same end
    state through a compare-and-swap (`... AND state = 'ACTIVE'`, whose
    `rowcount` it then branches on) -- a different statement, same
    resulting row, and this helper deliberately does not imitate it.

    Out of band is the whole scenario: the driver holds a snapshot read
    before the close, and the question is what it does with it."""
    conn.execute("UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,))
    conn.commit()


class TestClosedCampaignRefusedBeforeAnyBacktestIsDispatched:
    """The three steps that dispatch a whole STRUCTURE of real backtests
    -- an optimization grid, walk-forward folds, an OAT perturbation grid
    -- each did so before the gate that persists the result checked the
    campaign was still `ACTIVE`. A campaign closed out of band was
    therefore discovered only after N real terminal runs had been spent
    on a verdict that could never be recorded.

    Nothing was ever corrupted: the gates fail closed correctly, which is
    exactly why this is waste rather than a correctness defect. But the
    answer was knowable before the first run, and these runs are hours.

    Each test asserts the SAME two things: the typed refusal, and that
    `run_backtest_fn` was never called -- the second is the point. A
    check that refused only after the dispatch would pass the first
    assertion alone.
    """

    def test_the_optimization_grid_is_not_dispatched(self, conn: sqlite3.Connection) -> None:
        campaign, candidate, strategy, _ = _setup(
            conn, name="closed_grid", entry_state=CandidateState.BACKTESTED
        )
        _close_campaign(conn, campaign)
        fake = FakeTester([_optimization_probe_report()])

        with pytest.raises(CampaignClosedError, match="refusing to dispatch"):
            _run(
                conn,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                deps=fake.deps(),
            )

        assert fake.calls == []
        assert CandidateRepository(conn).get(candidate.candidate_id).state == (
            CandidateState.BACKTESTED.value
        )

    def test_the_walk_forward_folds_are_not_dispatched(self, conn: sqlite3.Connection) -> None:
        campaign, candidate, strategy, _ = _setup(
            conn, name="closed_wf", entry_state=CandidateState.OUT_OF_SAMPLE_PASSED
        )
        _close_campaign(conn, campaign)
        fake = FakeTester([_make_profitable_report()])

        with pytest.raises(CampaignClosedError, match="robustness replay refused"):
            _run(
                conn,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                deps=fake.deps(),
            )

        assert fake.calls == []

    def test_the_sensitivity_grid_is_not_dispatched(self, conn: sqlite3.Connection) -> None:
        campaign, candidate, strategy, _ = _setup(
            conn, name="closed_sens", entry_state=CandidateState.WALK_FORWARD_PASSED
        )
        _close_campaign(conn, campaign)
        fake = FakeTester([_make_profitable_report()])

        with pytest.raises(CampaignClosedError, match="not ACTIVE"):
            _run(
                conn,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                deps=fake.deps(),
            )

        assert fake.calls == []

    def test_an_active_campaign_still_dispatches_the_whole_grid(
        self, conn: sqlite3.Connection
    ) -> None:
        """The discrimination half. A preflight that refused every drive
        would satisfy the three tests above while being a total outage --
        this one pins that an ACTIVE campaign still runs every grid point
        and reaches the gate."""
        campaign, candidate, strategy, _ = _setup(
            conn, name="open_grid", entry_state=CandidateState.BACKTESTED
        )
        fake = FakeTester([_optimization_probe_report()])

        _run(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps())

        assert len(fake.calls) >= _OPTIMIZATION_GRID_SIZE
        assert CandidateRepository(conn).get(candidate.candidate_id).state != (
            CandidateState.BACKTESTED.value
        )


def test_screening_decision_concurrent_identical_requests_replay_one_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "screening-race.sqlite"
    setup_conn = db.connect(database)
    candidate, campaign, _strategy, _configs_for_campaign = (
        _setup_persisted_m1_robustness_for_screening(
            setup_conn, monkeypatch, name="screening_race", screening_opt_in=True
        )
    )
    setup_conn.close()

    barrier = Barrier(2)

    def record() -> object:
        conn = db.connect(database)
        try:
            barrier.wait()
            return ScreeningRepository(conn).record(
                candidate_id=candidate.id,
                campaign_id=campaign.id,
                decision="continue",
                actor="operator@example.test",
                recorded_at_utc="2020-01-03T00:00:00Z",
            )
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        first, second = tuple(executor.map(lambda _index: record(), range(2)))

    assert first == second
    verify_conn = db.connect(database)
    try:
        assert verify_conn.execute(
            "SELECT COUNT(*) FROM screening_decisions WHERE candidate_id=?", (candidate.id,)
        ).fetchone() == (1,)
        with pytest.raises(ValueError, match="immutable"):
            ScreeningRepository(verify_conn).record(
                candidate_id=candidate.id,
                campaign_id=campaign.id,
                decision="reject",
                actor="operator@example.test",
                recorded_at_utc="2020-01-03T00:00:01Z",
            )
    finally:
        verify_conn.close()


@pytest.mark.parametrize("legacy_without_report", [False, True])
def test_selected_revalidation_ingests_only_accepted_second_position(
    monkeypatch: pytest.MonkeyPatch, legacy_without_report: bool,
) -> None:
    """The selected Model4 attempt, not Model1/base evidence, owns OOS preflight."""
    import rtb.orchestrator.driver as driver

    selected = '{"fast":2}'
    attempt = SimpleNamespace(
        attempt_id="attempt-2",
        shortlist_position=2,
        receipt_json="receipt",
        outcome_json=json.dumps({
            "report": {},
            "report_sha256": "report-sha",
            "status": "completed",
            "accepted": True,
            "causal_verdict": "PASS",
            "net_profit": 2.0,
            "total_trades": 2,
        }),
    )
    receipt = SimpleNamespace(
        canonical_sha256=lambda: "receipt-sha",
        report_sha256="report-sha",
        reservation_identity=SimpleNamespace(
            requested_parameters_json=selected,
            requested_window_from_utc="2020-01-01T00:00:00Z",
            requested_window_to_utc="2020-02-01T00:00:00Z",
        ),
        post_run_evidence=SimpleNamespace(
            effective_parameters_json=selected,
            actual_window_from_utc="2020-01-01T00:00:00Z",
            actual_window_to_utc="2020-02-01T00:00:00Z",
        ),
    )
    captured: dict[str, object] = {}
    monkeypatch.setattr(
        driver, "FunnelCalibrationRepository",
        lambda _conn: SimpleNamespace(
            outcome=lambda _candidate_id: RevalidationOutcome("PASS", selected, 2),
            get_attempt=lambda _candidate_id, position: SimpleNamespace(
                professional_attempt_id="attempt-2", parameters_json=selected, receipt_sha256="receipt-sha"
            ) if position == 2 else pytest.fail("first position was selected"),
        ),
    )
    monkeypatch.setattr(
        driver, "ProfessionalAttemptRepository",
        lambda _conn: SimpleNamespace(require_passing_attempt=lambda **_kwargs: attempt),
    )
    monkeypatch.setattr(driver.TesterExecutionReceipt, "from_json", lambda _value: receipt)
    monkeypatch.setattr(
        driver, "_report_from_payload",
        lambda _payload: SimpleNamespace(metrics=SimpleNamespace(total_net_profit=2.0, total_trades=2)),
    )
    monkeypatch.setattr(
        driver, "ingest_report",
        lambda _conn, _report, _binding, **kwargs: captured.update(kwargs) or SimpleNamespace(backtest_id=73),
    )

    if legacy_without_report:
        old_outcome = json.loads(attempt.outcome_json)
        old_outcome.pop("report")
        attempt.outcome_json = json.dumps(old_outcome)
    timestamps: list[str] = []
    # A REAL CONNECTION, because the normal path opens `transaction(conn)` and `object()`
    # has no `in_transaction`: the test would fail on the connection rather than on the
    # contract it exists to hold. An empty in-memory database is faithful -- every
    # collaborator that would read from it is monkeypatched, no schema is implied, and no
    # tester evidence is invented. The legacy arm returns before `transaction` is reached.
    conn = sqlite3.connect(":memory:")
    result = driver._selected_revalidation_backtest_id(
        conn, candidate=SimpleNamespace(id=11), binding=object(),
        selected_parameters_json=selected, require_report=False,
        now_fn=lambda: timestamps.append("2020-03-01T00:00:00Z") or timestamps[-1],
    )
    if legacy_without_report:
        assert result is None
        assert captured == {}
        assert timestamps == []
        return
    backtest_id, attempt_id = result

    assert (backtest_id, attempt_id) == (73, "attempt-2")
    assert timestamps == ["2020-03-01T00:00:00Z"]
    stage = captured["candidate_stage"]
    assert stage.stage == "winner-revalidation"
    assert json.loads(stage.inputs_json)["attempt_id"] == "attempt-2"
    assert json.loads(stage.inputs_json)["parameters_json"] == selected
    assert stage.evaluation_from_utc == "2020-01-01T00:00:00Z"


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("parameter-mismatch", "attempt is unavailable"),
        ("foreign-attempt", "report is unverifiable"),
        ("missing-payload", "report is unverifiable"),
        ("receipt-report-mismatch", "does not match its authority"),
    ],
)
def test_selected_revalidation_evidence_fails_closed_before_ingest(
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    message: str,
) -> None:
    import rtb.orchestrator.driver as driver

    selected = '{"fast":2}'
    decisive_parameters = '{"fast":1}' if case == "parameter-mismatch" else selected
    monkeypatch.setattr(
        driver,
        "FunnelCalibrationRepository",
        lambda _conn: SimpleNamespace(
            outcome=lambda _candidate_id: RevalidationOutcome("PASS", selected, 2),
            get_attempt=lambda *_args: SimpleNamespace(
                professional_attempt_id="attempt-2",
                parameters_json=decisive_parameters,
                receipt_sha256="receipt-sha",
            ),
        ),
    )
    attempt = SimpleNamespace(
        attempt_id="attempt-2",
        shortlist_position=2,
        receipt_json="receipt",
        outcome_json=json.dumps(
            {}
            if case == "missing-payload"
            else {
                "report": {},
                "report_sha256": (
                    "different-report-sha"
                    if case == "receipt-report-mismatch"
                    else "report-sha"
                ),
                "status": "completed",
                "accepted": True,
                "causal_verdict": "PASS",
                "net_profit": 2.0,
                "total_trades": 2,
            }
        ),
    )

    def require_passing_attempt(**_kwargs: object) -> object:
        if case == "foreign-attempt":
            raise ValueError("professional attempt is not an authenticated committed PASS")
        return attempt

    monkeypatch.setattr(
        driver,
        "ProfessionalAttemptRepository",
        lambda _conn: SimpleNamespace(require_passing_attempt=require_passing_attempt),
    )
    receipt = SimpleNamespace(
        canonical_sha256=lambda: "receipt-sha",
        report_sha256="report-sha",
        reservation_identity=SimpleNamespace(
            requested_parameters_json=selected,
            requested_window_from_utc="2020-01-01T00:00:00Z",
            requested_window_to_utc="2020-02-01T00:00:00Z",
        ),
        post_run_evidence=SimpleNamespace(
            effective_parameters_json=selected,
            actual_window_from_utc="2020-01-01T00:00:00Z",
            actual_window_to_utc="2020-02-01T00:00:00Z",
        ),
    )
    monkeypatch.setattr(driver.TesterExecutionReceipt, "from_json", lambda _value: receipt)
    monkeypatch.setattr(
        driver,
        "_report_from_payload",
        lambda _payload: SimpleNamespace(
            metrics=SimpleNamespace(total_net_profit=2.0, total_trades=2)
        ),
    )
    ingest_calls: list[object] = []
    monkeypatch.setattr(
        driver,
        "ingest_report",
        lambda *_args, **_kwargs: ingest_calls.append(object()),
    )

    with pytest.raises(DegradedInputError, match=message):
        driver._selected_revalidation_backtest_id(
            object(),
            candidate=SimpleNamespace(id=11),
            binding=object(),
            selected_parameters_json=selected,
            now_fn=lambda: "2020-03-01T00:00:00Z",
        )

    assert ingest_calls == []


def test_selected_preflight_ignores_negative_base_expectancy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The accepted Model4 backtest id replaces the original base evidence."""
    import rtb.orchestrator.driver as driver

    base_lookups: list[tuple[int, str]] = []
    selected_id = 73
    monkeypatch.setattr(driver, "_strict_search_trial_count", lambda *_args, **_kwargs: 9)
    monkeypatch.setattr(
        driver,
        "CandidateBacktestRepository",
        lambda _conn: SimpleNamespace(
            get=lambda candidate_id, stage: base_lookups.append((candidate_id, stage)) or 41
        ),
    )
    monkeypatch.setattr(
        driver, "BacktestRepository", lambda _conn: SimpleNamespace(get=lambda backtest_id: backtest_id)
    )
    monkeypatch.setattr(
        driver,
        "_paired_trade_nets",
        lambda _conn, *, backtest_id: (
            ((25.0, datetime(2020, 1, 1)),) if backtest_id == selected_id
            else ((-25.0, datetime(2020, 1, 1)),)
        ),
    )

    result = _preflight_oos_promotion(
        object(),
        revalidation_backtest_id=selected_id,
        search_cost=9,
    )

    assert result.search_cost == 9
    assert result.in_sample_expectancy == 25.0
    assert base_lookups == []


def test_selected_preflight_propagates_incomplete_selected_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import rtb.orchestrator.driver as driver

    monkeypatch.setattr(driver, "_strict_search_trial_count", lambda *_args, **_kwargs: 9)
    monkeypatch.setattr(
        driver, "BacktestRepository", lambda _conn: SimpleNamespace(get=lambda backtest_id: backtest_id)
    )
    monkeypatch.setattr(
        driver,
        "_paired_trade_nets",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            DegradedInputError("paired-trade evidence is incomplete")
        ),
    )

    with pytest.raises(DegradedInputError, match="incomplete"):
        _preflight_oos_promotion(
            object(),
            revalidation_backtest_id=73,
            search_cost=9,
        )


def test_selected_preflight_rejects_non_finite_selected_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import rtb.orchestrator.driver as driver

    monkeypatch.setattr(driver, "_strict_search_trial_count", lambda *_args, **_kwargs: 9)
    monkeypatch.setattr(
        driver, "BacktestRepository", lambda _conn: SimpleNamespace(get=lambda backtest_id: backtest_id)
    )
    monkeypatch.setattr(
        driver,
        "_paired_trade_nets",
        lambda _conn, *, backtest_id: ((float("nan"), datetime(2020, 1, 1)),),
    )

    with pytest.raises(DegradedInputError, match="non-finite"):
        _preflight_oos_promotion(
            object(),
            revalidation_backtest_id=73,
            search_cost=9,
        )


def test_selected_expectancy_rejection_refuses_positive_or_unbound_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The terminal writer independently derives the economic rejection fact."""
    import rtb.campaign.pipeline as pipeline

    selected = '{"fast":2}'
    monkeypatch.setattr(
        pipeline, "FunnelCalibrationRepository",
        lambda _conn: SimpleNamespace(
            outcome=lambda _candidate_id: RevalidationOutcome("PASS", selected, 2),
            get_attempt=lambda *_args: SimpleNamespace(
                professional_attempt_id="attempt-2", parameters_json=selected
            ),
        ),
    )
    monkeypatch.setattr(
        pipeline, "CandidateBacktestRepository",
        lambda _conn: SimpleNamespace(get_evidence=lambda *_args: SimpleNamespace(
            backtest_id=73, inputs_json=json.dumps({"attempt_id": "attempt-2", "parameters_json": selected})
        )),
    )
    monkeypatch.setattr(
        pipeline, "ProfessionalAttemptRepository",
        lambda _conn: SimpleNamespace(require_passing_attempt=lambda **_kwargs: SimpleNamespace(shortlist_position=2)),
    )
    monkeypatch.setattr(pipeline, "DealRepository", lambda _conn: SimpleNamespace(list_for_backtest=lambda _id: ()))
    monkeypatch.setattr(
        pipeline, "pair_deals",
        lambda _deals: SimpleNamespace(pairing_ok=True, trades=(SimpleNamespace(profit=1.0, commission=0.0, swap=0.0),)),
    )

    with pytest.raises(TypeError, match="non-positive paired expectancy"):
        pipeline.record_selected_revalidation_expectancy_rejection(
            object(), campaign=SimpleNamespace(), candidate=SimpleNamespace(id=11), usage=SimpleNamespace(),
            selected_parameters_json=selected, attempt_id="attempt-2", backtest_id=73, now_utc="now",
        )

    rejected = SimpleNamespace(state=CandidateState.CANDIDATE_REJECTED.value)
    transition_calls: list[dict[str, object]] = []
    monkeypatch.setattr(
        pipeline,
        "pair_deals",
        lambda _deals: SimpleNamespace(
            pairing_ok=True,
            trades=(SimpleNamespace(profit=-1.0, commission=0.0, swap=0.0),),
        ),
    )
    monkeypatch.setattr(
        pipeline,
        "transition",
        lambda *_args, **kwargs: transition_calls.append(kwargs) or rejected,
    )

    result = pipeline.record_selected_revalidation_expectancy_rejection(
        object(), campaign=SimpleNamespace(), candidate=SimpleNamespace(id=11), usage=SimpleNamespace(),
        selected_parameters_json=selected, attempt_id="attempt-2", backtest_id=73, now_utc="now",
    )

    assert result is rejected
    assert transition_calls[0]["target_state"] is CandidateState.CANDIDATE_REJECTED
    assert transition_calls[0]["reason"] == (
        "winner-revalidation:rejected:selected-expectancy-non-positive"
    )

# --- In-sample checkpoint (task `in-sample-checkpoint`, SC1) --------------
#
# `stop_after_in_sample` is an OPERATOR CHECKPOINT, never an economic verdict:
# it stops the drive at persisted `BACKTESTED` before `_step_backtested()`,
# leaving the in-sample measurement it already persisted exactly as found.

_IN_SAMPLE_CHECKPOINT_RETRY_HINT = "confirm-in-sample-checkpoint"


def _checkpoint_configs() -> PipelineConfigs:
    return dataclasses.replace(_configs(), stop_after_in_sample=True)


def _checkpoint_deps(fake: FakeTester) -> tuple[_TesterDeps, list[tuple[str, str]]]:
    """`fake`'s own deps plus a reservation spy (mission-bound authority)."""
    reservations: list[tuple[str, str]] = []
    spy = dataclasses.replace(
        fake.deps(), reserve_execution_fn=lambda k, s: reservations.append((k, s))
    )
    return spy, reservations


def test_in_sample_checkpoint_stops_a_fresh_drive_before_optimization(
    conn: sqlite3.Connection,
) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn, name="is_checkpoint_fresh", entry_state=CandidateState.SMOKE_TEST_PASSED
    )
    before = len(TransitionLogRepository(conn).list_for_campaign(campaign.id))
    # A RED (unguarded) drive would run the real grid on calls 1..3.
    fake = FakeTester(
        [_make_profitable_report()] + [_optimization_probe_report()] * _OPTIMIZATION_GRID_SIZE
    )
    deps, reservations = _checkpoint_deps(fake)

    outcome = _run(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        deps=deps,
        configs=_checkpoint_configs(),
    )

    assert outcome.kind is OutcomeKind.OPERATOR_DECISION_REQUIRED
    assert outcome.retry_hint == _IN_SAMPLE_CHECKPOINT_RETRY_HINT
    assert outcome.divergence_incident_id is None
    assert outcome.final_state == CandidateState.BACKTESTED.value
    assert outcome.stopped_at == CandidateState.BACKTESTED.value
    # Exactly the one full in-sample dispatch: no grid point, no downstream
    # stage, and no reservation beyond that single ordinary-M1 measurement.
    assert len(fake.calls) == 1
    assert [kind for kind, _ in reservations] == ["MODEL1"]
    assert "stage=in-sample" in reservations[0][1]
    assert CandidateRepository(conn).get(candidate.candidate_id).state == CandidateState.BACKTESTED.value
    assert OptimizationResultRepository(conn).list_for_candidate(candidate.id) == ()
    # The measurement itself is RETAINED evidence, not rolled back.
    assert CandidateBacktestRepository(conn).get(candidate.id, "in-sample") is not None
    new_entries = TransitionLogRepository(conn).list_for_campaign(campaign.id)[before:]
    assert [entry.to_state for entry in new_entries] == [CandidateState.BACKTESTED.value]


def test_in_sample_checkpoint_resume_at_backtested_dispatches_nothing(
    conn: sqlite3.Connection,
) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn, name="is_checkpoint_resume", entry_state=CandidateState.BACKTESTED
    )
    in_sample_before = CandidateBacktestRepository(conn).get(candidate.id, "in-sample")
    backtests_before = conn.execute("SELECT COUNT(*) FROM backtests").fetchone()[0]
    transitions_before = len(TransitionLogRepository(conn).list_for_campaign(campaign.id))
    fake = FakeTester([_optimization_probe_report()] * _OPTIMIZATION_GRID_SIZE)
    deps, reservations = _checkpoint_deps(fake)

    outcome = _run(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        deps=deps,
        configs=_checkpoint_configs(),
    )

    assert outcome.kind is OutcomeKind.OPERATOR_DECISION_REQUIRED
    assert outcome.retry_hint == _IN_SAMPLE_CHECKPOINT_RETRY_HINT
    assert outcome.final_state == CandidateState.BACKTESTED.value
    assert outcome.stopped_at == CandidateState.BACKTESTED.value
    # The RESUME half of the contract: nothing at all was dispatched, so the
    # persisted in-sample evidence and the candidate's own state are unchanged.
    assert fake.calls == []
    assert reservations == []
    assert CandidateBacktestRepository(conn).get(candidate.id, "in-sample") == in_sample_before
    assert conn.execute("SELECT COUNT(*) FROM backtests").fetchone()[0] == backtests_before
    assert len(TransitionLogRepository(conn).list_for_campaign(campaign.id)) == transitions_before
    assert CandidateRepository(conn).get(candidate.candidate_id).state == CandidateState.BACKTESTED.value


def test_in_sample_checkpoint_refuses_a_state_already_past_it(conn: sqlite3.Connection) -> None:
    """A knob that cannot be honoured is refused, never silently ignored."""
    campaign, candidate, strategy, _ = _setup(
        conn, name="is_checkpoint_past", entry_state=CandidateState.OPTIMIZED
    )
    before = len(TransitionLogRepository(conn).list_for_campaign(campaign.id))
    fake = FakeTester([_make_profitable_report()])

    with pytest.raises(InputBindingError, match="stop_after_in_sample"):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            deps=fake.deps(),
            configs=_checkpoint_configs(),
        )

    assert fake.calls == []
    assert len(TransitionLogRepository(conn).list_for_campaign(campaign.id)) == before
    assert CandidateRepository(conn).get(candidate.candidate_id).state == CandidateState.OPTIMIZED.value


def test_in_sample_checkpoint_false_keeps_the_optimization_route(
    conn: sqlite3.Connection,
) -> None:
    campaign, candidate, strategy, _ = _setup(
        conn, name="is_checkpoint_false", entry_state=CandidateState.BACKTESTED
    )
    fake = FakeTester([_optimization_probe_report()] * _OPTIMIZATION_GRID_SIZE + [_make_profitable_report()])

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps(),
        configs=dataclasses.replace(_configs(), stop_after_in_sample=False),
    )

    assert outcome.kind is OutcomeKind.APPROVED
    assert len(fake.calls) >= _OPTIMIZATION_GRID_SIZE
    assert len(OptimizationResultRepository(conn).list_for_candidate(candidate.id)) == 1


@pytest.mark.parametrize(
    ("report", "kind", "state"),
    [
        (_make_losing_report(), OutcomeKind.REJECTED_BY_GATE, CandidateState.CANDIDATE_REJECTED),
        (
            _make_losing_report(n_trades=1, net_profit=-10.0),
            OutcomeKind.INCONCLUSIVE,
            CandidateState.BACKTESTED,
        ),
    ],
)
def test_in_sample_checkpoint_omitted_leaves_the_economic_verdicts_unchanged(
    conn: sqlite3.Connection, report: BacktestReport, kind: OutcomeKind, state: CandidateState
) -> None:
    """Rejection and `INCONCLUSIVE` are ECONOMIC answers; the omitted (default
    `False`) knob must not touch them, and neither may the checkpoint state."""
    campaign, candidate, strategy, _ = _setup(
        conn, name=f"is_checkpoint_verdict_{kind.value}", entry_state=CandidateState.BACKTESTED
    )
    fake = FakeTester([report])

    outcome = _run(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps())

    assert outcome.kind is kind
    assert outcome.final_state == state.value
    assert outcome.retry_hint is None


def test_in_sample_checkpoint_leaves_terminal_states_out_of_scope(
    conn: sqlite3.Connection,
) -> None:
    campaign, candidate, strategy, _ = _setup(conn, name="is_checkpoint_terminal", entry_state=CandidateState.BACKTESTED)
    candidate = machine.transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target_state=CandidateState.CANDIDATE_REJECTED,
        now_utc=_now_fn_factory()(),
        usage=_SAFE_USAGE,
    )
    fake = FakeTester([_make_profitable_report()])

    with pytest.raises(UnsupportedEntryStateError):
        _run(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            deps=fake.deps(),
            configs=_checkpoint_configs(),
        )

    assert fake.calls == []


# ---------------------------------------------------------------------------
# T2b: a campaign with no declared risk policy that never started is refused
# ---------------------------------------------------------------------------

# TEST-ONLY declared policy; never a program default.
_TEST_RISK_POLICY = {
    "version": 1, "max_drawdown_pct": 100.0, "drawdown_percentile": 95,
    "min_profit_p10_pct": -99.0, "ruin_enabled": False,
    "ruin_critical_loss_pct": None, "ruin_max_frequency_pct": None,
}


def _fresh_generated(conn: sqlite3.Connection, campaign_id: str):
    campaign = _make_campaign(conn, campaign_id=campaign_id)
    strategy = _register_strategy(conn, strategy_id=f"strat-{campaign_id}",
                                  magic=_stable_magic(campaign_id))
    candidate = _make_candidate(conn, campaign=campaign, candidate_id=f"cand-{campaign_id}",
                                strategy=strategy)
    candidate = machine.transition(conn, campaign=campaign, candidate=candidate,
                                   target_state=CandidateState.GENERATED,
                                   now_utc="2020-01-03T00:00:00Z", usage=_SAFE_USAGE)
    return campaign, candidate, strategy


class TestDeclaredRiskPolicyDriveBoundary:
    def test_an_unpinned_never_started_campaign_without_policy_is_refused(self, conn) -> None:
        campaign, candidate, strategy = _fresh_generated(conn, "t2b-unpinned")
        tester = FakeTester([_make_profitable_report()])
        with pytest.raises(InputBindingError, match="risk policy"):
            _run(conn, campaign=campaign, candidate=candidate, strategy=strategy,
                 deps=tester.deps())
        assert tester.calls == []
        assert CampaignRobustnessConfigRepository(conn).get(campaign.id) is None
        assert CandidateRepository(conn).get(candidate.candidate_id).state == "GENERATED"

    def test_a_pinned_never_started_legacy_campaign_is_refused_with_its_pin_unchanged(
        self, conn
    ) -> None:
        campaign, candidate, strategy = _fresh_generated(conn, "t2b-pinned")
        configs = _configs()
        CampaignRobustnessConfigRepository(conn).put_once(
            campaign.id,
            walk_forward_json=canonical_config_json(configs.walk_forward),
            sensitivity_json=canonical_config_json(configs.sensitivity),
            monte_carlo_json=canonical_monte_carlo_json(configs.monte_carlo),
            optimization_json=canonical_config_json(configs.optimization),
            recorded_at_utc="2020-01-03T00:00:00Z",
        )
        pin = CampaignRobustnessConfigRepository(conn).get(campaign.id)
        tester = FakeTester([_make_profitable_report()])
        with pytest.raises(InputBindingError, match="risk policy"):
            _run(conn, campaign=campaign, candidate=candidate, strategy=strategy,
                 deps=tester.deps(), configs=configs)
        assert tester.calls == []
        assert CampaignRobustnessConfigRepository(conn).get(campaign.id) == pin

    def test_a_declared_policy_is_pinned_on_the_first_drive(self, conn) -> None:
        # T3c: a first drive now also needs a declared cost stress and a bound
        # profile with its facts; the risk-policy pin this test owns is unchanged.
        from tests.cost_stress_fixtures import TEST_COST_STRESS

        campaign, candidate, strategy = _fresh_generated(conn, "t2b-declared")
        _bind_test_cost_profile(conn, campaign)
        configs = dataclasses.replace(
            _configs(), true_walk_forward=_T3C_TRUE_WFO, monte_carlo=MonteCarloConfig(
                n_simulations=100, risk_policy=_TEST_RISK_POLICY,
                cost_stress=TEST_COST_STRESS))
        tester = FakeTester([_make_profitable_report()])
        try:
            _run(conn, campaign=campaign, candidate=candidate, strategy=strategy,
                 deps=tester.deps(), configs=configs)
        except Exception as error:  # later stages are not this test's subject
            assert "risk policy" not in str(error)
        pin = CampaignRobustnessConfigRepository(conn).get(campaign.id)
        assert pin is not None
        assert json.loads(pin.monte_carlo_json)["risk_policy"] == _TEST_RISK_POLICY


# ---------------------------------------------------------------------------
# T3c: a never-started campaign also needs a declared, supported cost stress
# ---------------------------------------------------------------------------


def _bind_test_cost_profile(conn: sqlite3.Connection, campaign, **facts) -> None:
    from rtb.storage.campaigns import CampaignExecutionProfileInput, ExecutionProfileRepository
    from tests.cost_stress_fixtures import TEST_NATIVE_COST_FACTS
    from tests.test_tester_profile import _profile

    profile = dataclasses.replace(_profile(), **{**TEST_NATIVE_COST_FACTS, **facts})
    ExecutionProfileRepository(conn).bind_once(
        campaign.id,
        profile=CampaignExecutionProfileInput(
            schema_version=profile.schema_version, model=profile.model,
            profile_json=profile.canonical_json(), profile_sha256=profile.canonical_sha256(),
        ),
        recorded_at_utc="2020-01-03T00:00:00Z",
    )


_T3C_TRUE_WFO = ProfessionalWalkForwardConfig(
    WalkForwardMode.ANCHORED, 1, 20, 5, 5, max_fold_profit_share=1.0
)


class TestDeclaredCostStressDriveBoundary:
    def test_a_never_started_risk_only_campaign_is_refused_before_the_first_pin(
        self, conn
    ) -> None:
        campaign, candidate, strategy = _fresh_generated(conn, "t3c-risk-only")
        _bind_test_cost_profile(conn, campaign)
        configs = dataclasses.replace(
            _configs(), true_walk_forward=_T3C_TRUE_WFO, monte_carlo=MonteCarloConfig(
                n_simulations=100, risk_policy=_TEST_RISK_POLICY))
        tester = FakeTester([_make_profitable_report()])
        with pytest.raises(InputBindingError, match="cost_stress"):
            _run(conn, campaign=campaign, candidate=candidate, strategy=strategy,
                 deps=tester.deps(), configs=configs)
        assert tester.calls == []
        assert CampaignRobustnessConfigRepository(conn).get(campaign.id) is None
        assert CandidateRepository(conn).get(candidate.candidate_id).state == "GENERATED"

    def test_a_bound_profile_without_cost_facts_is_refused_before_the_first_pin(
        self, conn
    ) -> None:
        from tests.cost_stress_fixtures import TEST_COST_STRESS

        campaign, candidate, strategy = _fresh_generated(conn, "t3c-no-facts")
        _bind_test_cost_profile(conn, campaign, trade_calc_mode=None, currency_profit=None)
        configs = dataclasses.replace(
            _configs(), true_walk_forward=_T3C_TRUE_WFO, monte_carlo=MonteCarloConfig(
                n_simulations=100, risk_policy=_TEST_RISK_POLICY, cost_stress=TEST_COST_STRESS))
        tester = FakeTester([_make_profitable_report()])
        with pytest.raises(InputBindingError, match="trade_calc_mode"):
            _run(conn, campaign=campaign, candidate=candidate, strategy=strategy,
                 deps=tester.deps(), configs=configs)
        assert tester.calls == []
        assert CampaignRobustnessConfigRepository(conn).get(campaign.id) is None

    def test_declared_risk_and_supported_costs_are_pinned_on_the_first_drive(
        self, conn
    ) -> None:
        from tests.cost_stress_fixtures import TEST_COST_STRESS

        campaign, candidate, strategy = _fresh_generated(conn, "t3c-declared")
        _bind_test_cost_profile(conn, campaign)
        configs = dataclasses.replace(
            _configs(), true_walk_forward=_T3C_TRUE_WFO, monte_carlo=MonteCarloConfig(
                n_simulations=100, risk_policy=_TEST_RISK_POLICY, cost_stress=TEST_COST_STRESS))
        tester = FakeTester([_make_profitable_report()])
        try:
            _run(conn, campaign=campaign, candidate=candidate, strategy=strategy,
                 deps=tester.deps(), configs=configs)
        except Exception as error:  # later stages are not this test's subject
            assert "cost_stress" not in str(error) and "risk policy" not in str(error)
        pin = CampaignRobustnessConfigRepository(conn).get(campaign.id)
        assert pin is not None
        assert json.loads(pin.monte_carlo_json)["cost_stress"] == TEST_COST_STRESS


# --------------------------------------------------------------------------
# T2 / FX4b: automatic exact-close conversion capture in the public driver
# --------------------------------------------------------------------------


def _fx4b_parked_candidate(conn, monkeypatch, *, name: str):
    """A profile-bound JPY-profit candidate parked at OPTIMIZED with persisted
    sensitivity and walk-forward evidence, its stressed Monte Carlo not yet
    measured, and an FX4a route profile bound. Screening is on, so a drive that
    passes Monte Carlo stops at the operator checkpoint before any Model4 or OOS."""
    from rtb.robustness.config import MonteCarloConfig as _MonteCarloConfig
    from tests.test_cost_conversion_capture import USDJPY
    from tests.test_monte_carlo_costs import _stress

    class StopBeforeOos(Exception):
        pass

    monte_carlo = _MonteCarloConfig(n_simulations=100, seed=12345, cost_stress=_stress())
    configs = dataclasses.replace(
        _configs(mc_seed=12345), monte_carlo=monte_carlo,
        execution_fidelity=ExecutionFidelityPolicy(),
        true_walk_forward=ProfessionalWalkForwardConfig(
            WalkForwardMode.ANCHORED, 1, 20, 5, 5, max_fold_profit_share=1.0
        ),
    )
    campaign = _make_campaign(conn, campaign_id=f"camp_{name}", screening_opt_in=True)
    strategy = _register_strategy(conn, strategy_id=f"strat_{name}", magic=_stable_magic(name))
    candidate = _make_candidate(
        conn, campaign=campaign, candidate_id=f"cand_{name}", strategy=strategy
    )
    with monkeypatch.context() as setup_patch:
        setup_patch.setattr(
            f"{__name__}.record_oos_result",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(StopBeforeOos),
        )
        with pytest.raises(StopBeforeOos):
            _advance_candidate(
                conn, campaign=campaign, candidate=candidate, strategy=strategy,
                target=CandidateState.OUT_OF_SAMPLE_PASSED, configs=configs,
                monte_carlo=monte_carlo,
            )
    _bind_professional_profile(conn, campaign, configs=configs, profile_changes={
        "trade_calc_mode": 0, "currency_profit": "JPY", "swap_mode": 1,
        "swap_rollover3days": 3, "currency_conversion_route": [USDJPY],
    })
    candidate = CandidateRepository(conn).get(candidate.candidate_id)
    assert candidate.state == CandidateState.OPTIMIZED.value
    assert MonteCarloResultRepository(conn).get(candidate.id) is None
    return campaign, candidate, strategy, configs


def _fx4b_mt5(fake_type, ticks=None, **kwargs):
    """A synthetic session observing `_bind_professional_profile`'s identity."""
    account = SimpleNamespace(currency="USD", company="Broker", server="Demo")
    return fake_type(ticks, account=account, **kwargs)


def _fx4b_counts(conn) -> tuple[int, ...]:
    return tuple(conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in (
        "cost_conversion_evidence", "cost_conversion_evidence_bindings", "monte_carlo_results",
        "oos_results"))


def test_an_unequal_currency_drive_captures_exact_close_evidence_before_monte_carlo(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from rtb.orchestrator.producers import build_cost_conversion_capture_producer
    from tests.test_cost_conversion_capture import (
        FakeMt5,
        baseline_closes,
        install_fake_launcher,
        owned_boundary,
        ticks_for,
    )

    campaign, candidate, strategy, configs = _fx4b_parked_candidate(
        conn, monkeypatch, name="fx4b_capture")
    baseline = CandidateBacktestRepository(conn).get(candidate.id, sensitivity_stage(0))
    closes = baseline_closes(conn, baseline)
    launcher = install_fake_launcher(monkeypatch, _fx4b_mt5(FakeMt5))  # first: no ticks
    capture_calls: list[int] = []
    inner = build_cost_conversion_capture_producer(owned_boundary(tmp_path))

    def capture(conn_, **kwargs):
        capture_calls.append(kwargs["backtest_id"])
        return inner(conn_, **kwargs)

    def deps():
        return dataclasses.replace(FakeTester([_make_profitable_report()] * 4).deps(),
                                   cost_conversion_capture_fn=capture)

    unavailable = _run(conn, campaign=campaign, candidate=candidate, strategy=strategy,
                       deps=deps(), configs=configs)
    assert unavailable.kind is OutcomeKind.INCONCLUSIVE
    assert "exact-close conversion quotes are unavailable" in unavailable.failure
    assert capture_calls == [baseline] and len(launcher.launched) == 1  # one bounded attempt
    assert _fx4b_counts(conn) == (0, 0, 0, 0)  # no proof, no Monte Carlo row, no OOS
    assert CandidateRepository(conn).get(candidate.candidate_id).state == "OPTIMIZED"

    launcher.mt5 = _fx4b_mt5(FakeMt5, {"USDJPY": ticks_for(closes)})
    resumed = _run(conn, campaign=campaign, candidate=candidate, strategy=strategy,
                   deps=deps(), configs=configs)
    assert resumed.kind is OutcomeKind.OPERATOR_DECISION_REQUIRED  # screening checkpoint
    assert capture_calls == [baseline, baseline] and len(launcher.launched) == 2
    assert _fx4b_counts(conn) == (1, 1, 1, 0)
    row = MonteCarloResultRepository(conn).get(candidate.id)
    assert row.passed and row.backtest_id == baseline
    retained = json.loads(row.result_json)["cost_stress"]
    assert retained["model"] == "additional_adverse_cost_v2"
    stored_sha = conn.execute("SELECT evidence_sha256 FROM cost_conversion_evidence").fetchone()
    assert retained["conversion"]["evidence_sha256"] == stored_sha[0]

    again = _run(conn, campaign=campaign, candidate=candidate, strategy=strategy,
                 deps=deps(), configs=configs)
    assert again.kind is OutcomeKind.OPERATOR_DECISION_REQUIRED
    assert len(capture_calls) == 2 and len(launcher.launched) == 2  # reused, never recaptured
    assert _fx4b_counts(conn) == (1, 1, 1, 0)


def test_an_unequal_currency_drive_refuses_a_different_terminal_identity(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from rtb.orchestrator.producers import build_cost_conversion_capture_producer
    from tests.test_cost_conversion_capture import (
        FakeMt5,
        baseline_closes,
        install_fake_launcher,
        owned_boundary,
        ticks_for,
    )

    campaign, candidate, strategy, configs = _fx4b_parked_candidate(
        conn, monkeypatch, name="fx4b_identity")
    baseline = CandidateBacktestRepository(conn).get(candidate.id, sensitivity_stage(0))
    install_fake_launcher(monkeypatch, _fx4b_mt5(
        FakeMt5, {"USDJPY": ticks_for(baseline_closes(conn, baseline))}, build=5371))
    deps = dataclasses.replace(
        FakeTester([_make_profitable_report()] * 4).deps(),
        cost_conversion_capture_fn=build_cost_conversion_capture_producer(
            owned_boundary(tmp_path)),
    )
    with pytest.raises(InputBindingError, match="identity_mismatch"):
        _run(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=deps,
             configs=configs)
    assert _fx4b_counts(conn) == (0, 0, 0, 0)


def test_identical_quotes_serve_two_automatic_drives_sharing_a_profile(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Independent-verification regression (FX4b B1): two campaigns bound to the
    same profile with identical closes produce one evidence digest; the second
    capture reuses the recorded provenance instead of colliding with it."""
    import sys
    from datetime import UTC, datetime

    from rtb.orchestrator.producers import build_cost_conversion_capture_producer
    from rtb.tester import conversion_quote_probe as probe
    from rtb.tester import process as tester_process
    from tests.test_cost_conversion_capture import (
        FakeMt5,
        baseline_closes,
        install_fake_launcher,
        owned_boundary,
        ticks_for,
    )

    this_module = sys.modules[__name__]
    runs = [_fx4b_parked_candidate(conn, monkeypatch, name="fx4b_repeat_a")]
    profile_id = conn.execute("SELECT profile_id FROM campaign_execution_profiles").fetchone()[0]

    def reuse_profile(conn_, campaign, **_kwargs):
        conn_.execute(
            "INSERT INTO campaign_execution_profiles(campaign_id,profile_id,recorded_at_utc) "
            "VALUES (?, ?, 'now')", (campaign.id, profile_id),
        )

    monkeypatch.setattr(this_module, "_bind_professional_profile", reuse_profile)
    runs.append(_fx4b_parked_candidate(conn, monkeypatch, name="fx4b_repeat_b"))
    baseline = CandidateBacktestRepository(conn).get(runs[0][1].id, sensitivity_stage(0))
    launcher = install_fake_launcher(monkeypatch, _fx4b_mt5(
        FakeMt5, {"USDJPY": ticks_for(baseline_closes(conn, baseline))}))
    times = iter((datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 2, tzinfo=UTC)))
    monkeypatch.setattr(tester_process, "_read_conversion_quotes_in_process", lambda request:
                        probe.read_conversion_quotes(launcher.mt5, request,
                                                     now=lambda: next(times)))
    capture = build_cost_conversion_capture_producer(owned_boundary(tmp_path))
    for campaign, candidate, strategy, configs in runs:
        deps = dataclasses.replace(FakeTester([_make_profitable_report()] * 4).deps(),
                                   cost_conversion_capture_fn=capture)
        outcome = _run(conn, campaign=campaign, candidate=candidate, strategy=strategy,
                       deps=deps, configs=configs)
        assert outcome.kind is OutcomeKind.OPERATOR_DECISION_REQUIRED, outcome.failure
    assert _fx4b_counts(conn) == (1, 2, 2, 0)  # one batch, two bindings, two results
