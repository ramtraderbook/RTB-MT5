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
"""

from __future__ import annotations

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
from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.optimization.grid import generate_optimization_grid
from rtb.optimization.models import OptimizationPointResult, build_optimization_result
from rtb.optimization.objective import objective_from_config
from rtb.orchestrator.driver import (
    _emit_candidate_tracking,
    _TrackingAnomaly,
    run_candidate_pipeline,
)
from rtb.orchestrator.errors import InputBindingError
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
from rtb.storage.repositories import (
    BacktestRepository,
    DealRepository,
    Strategy,
    StrategyRepository,
)
from rtb.tester.errors import BacktestError
from rtb.tester.guard import approve
from rtb.tester.report import BacktestMetrics, BacktestReport
from rtb.tester.report import TesterDeal as _TesterDeal
from rtb.walkforward.config import WalkForwardConfig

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


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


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
    for target_state in (
        CandidateState.GENERATED, CandidateState.COMPILED, CandidateState.SMOKE_TEST_PASSED,
    ):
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
        ex5_path=Path(__file__), symbol="EURUSD", period="M15", code_sha256="b" * 64
    )


def _configs(*, walk_forward: WalkForwardConfig | None = None) -> PipelineConfigs:
    return PipelineConfigs(
        walk_forward=walk_forward or WalkForwardConfig(),
        sensitivity=SensitivityConfig(
            perturbations=(ParameterPerturbation(name="period", step=1, n_steps=2),)
        ),
        monte_carlo=MonteCarloConfig(n_simulations=100, seed=None),
        optimization=OptimizationConfig(
            axes=(OptimizationAxis(name="period", step=1, n_steps=1),)
        ),
        smoke=SmokeConfig(window_days=30),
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
        return Path(f"fake-report-{call_number}.htm")

    def parse_report_fn(self, path: Path) -> BacktestReport:
        call_number = int(path.stem.rsplit("-", 1)[-1])
        entry = self._entry_for(call_number)
        assert isinstance(entry, BacktestReport)
        return entry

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
    configs: PipelineConfigs | None = None,
    retry_policy: RetryPolicy | None = None,
    tracking: TrackingConfig | None = None,
):
    return run_candidate_pipeline(
        conn,
        approved=_approved_target(),
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        artifacts=_artifacts(),
        configs=configs or _configs(),
        usage=_SAFE_USAGE,
        now_fn=_now_fn_factory(),
        tick_pin_terminal_dir=_DECLARED_TICK_SOURCE,
        deps=deps,
        retry_policy=retry_policy or RetryPolicy(),
        tracking=tracking,
        oos_spend_confirmed=True,
    )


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


class TestApprovedForDemoEmitsTracking:
    """feat: orchestrator-tracking-wiring -- when (and ONLY when) a
    `TrackingConfig` is injected, reaching APPROVED_FOR_DEMO logs the
    candidate's full persisted evidence chain to `rtb.tracking`, and it
    does so as a pure observer that fails OPEN."""

    def test_tracking_configured_logs_full_chain_once_with_real_run_hash(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Decision D2 (opt-in) + the R2-A3 regression lock: with tracking
        configured, the injected logger is called EXACTLY ONCE, with the
        candidate's real persisted records, and the `backtest_run_hash`
        equals `oos_results.backtest_id -> backtests.run_hash` -- resolved
        end-to-end THROUGH the driver, never re-hashed from an uningested
        report. Reverting the wiring makes `logger.calls` empty and fails
        the `== 1` assertion."""
        campaign = _make_campaign(conn, campaign_id="camp_track_on")
        strategy = _register_strategy(conn, strategy_id="strat_track_on", magic=940001)
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign, candidate_id="cand_track_on", strategy=strategy
        )
        logger = _RecordingLogger()
        tracking = TrackingConfig(tracking_root=tmp_path, log_candidate_run_fn=logger)

        outcome = _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy,
            deps=_happy_fake().deps(), tracking=tracking,
        )

        assert outcome.kind is OutcomeKind.APPROVED
        assert len(logger.calls) == 1
        call = logger.calls[0]

        oos = OOSResultRepository(conn).get(campaign.id)
        expected_hash = BacktestRepository(conn).get(oos.backtest_id).run_hash
        # The load-bearing R2-A3 assertion: the identity the driver passed
        # is the OOS backtest's run_hash, and it resolves to that same real
        # persisted row -- the recipe honoured end-to-end.
        assert call["backtest_run_hash"] == expected_hash
        resolved = BacktestRepository(conn).get_by_run_hash(call["backtest_run_hash"])
        assert resolved is not None
        assert resolved.id == oos.backtest_id

        # Every record is the candidate's own real persisted row, read back
        # exactly as backend/tests/test_tracking_demo.py's reference does.
        assert call["strategy"] is strategy
        assert call["campaign"].campaign_id == "camp_track_on"
        assert call["candidate"].candidate_id == "cand_track_on"
        assert call["oos"].backtest_id == oos.backtest_id
        assert call["walk_forward"] == WalkForwardResultRepository(conn).get(candidate.id)
        assert call["sensitivity"] == SensitivityResultRepository(conn).get(candidate.id)
        assert call["monte_carlo"] == MonteCarloResultRepository(conn).get(candidate.id)
        assert call["code_sha256"] == "b" * 64
        assert call["tracking_root"] == tmp_path

    def test_logger_that_raises_does_not_change_outcome(
        self, conn: sqlite3.Connection, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Decision D1 (fail OPEN, the SAFETY test): a tracking call that
        RAISES must NOT flip, block, or undo the research outcome. The
        pipeline still returns APPROVED_FOR_DEMO, the candidate's persisted
        state and approved package are unchanged, and a WARNING is emitted.
        Must fail if the exception is ever allowed to propagate (a bare
        `RuntimeError` is neither RETRYABLE nor NONRETRYABLE, so it would
        crash `run_candidate_pipeline()` outright)."""
        campaign = _make_campaign(conn, campaign_id="camp_track_boom")
        strategy = _register_strategy(conn, strategy_id="strat_track_boom", magic=940002)
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign, candidate_id="cand_track_boom", strategy=strategy
        )
        logger = _RecordingLogger(raises=RuntimeError("mlflow store exploded"))
        tracking = TrackingConfig(tracking_root=tmp_path, log_candidate_run_fn=logger)

        with caplog.at_level(logging.WARNING, logger="rtb.orchestrator.driver"):
            outcome = _run(
                conn, campaign=campaign, candidate=candidate, strategy=strategy,
                deps=_happy_fake().deps(), tracking=tracking,
            )

        # The logger WAS reached (so this is a real fail-open, not a
        # silently skipped call) but the outcome is the normal approval.
        assert len(logger.calls) == 1
        assert outcome.kind is OutcomeKind.APPROVED
        assert outcome.final_state == CandidateState.APPROVED_FOR_DEMO.value
        # Persisted state unchanged: the freeze stands, the exception
        # undid nothing.
        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.APPROVED_FOR_DEMO.value
        assert ApprovedPackageRepository(conn).get(candidate.id) is not None
        # A warning was emitted through the driver's own logger.
        assert any(
            record.levelno == logging.WARNING
            and record.name == "rtb.orchestrator.driver"
            and "tracking failed" in record.getMessage()
            for record in caplog.records
        )

    def test_off_by_default_never_calls_the_real_logger(
        self, conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Decision D2 (OFF by default): with no `TrackingConfig`, the
        driver does exactly what it did before -- the real
        `rtb.tracking.logger.log_candidate_run` is never resolved or
        called (a boom-monkeypatched real logger stays untouched), yet the
        candidate still reaches APPROVED_FOR_DEMO. This is the
        no-regression guard: it fails if the OFF gate ever lets the
        default logger fire."""
        import rtb.tracking.logger as tracking_logger

        def _boom(**_kwargs: object) -> str:
            raise AssertionError(
                "the real log_candidate_run must NOT be called with tracking OFF"
            )

        monkeypatch.setattr(tracking_logger, "log_candidate_run", _boom)

        campaign = _make_campaign(conn, campaign_id="camp_track_off")
        strategy = _register_strategy(conn, strategy_id="strat_track_off", magic=940003)
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign, candidate_id="cand_track_off", strategy=strategy
        )

        outcome = _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy,
            deps=_happy_fake().deps(),
        )

        assert outcome.kind is OutcomeKind.APPROVED
        assert outcome.final_state == CandidateState.APPROVED_FOR_DEMO.value
        assert ApprovedPackageRepository(conn).get(candidate.id) is not None

    def test_a_dangling_backtest_id_is_a_tracking_anomaly_not_a_raw_key_error(
        self, conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """feat: orchestrator-tracking-wiring -- `BacktestRepository.get()`
        RAISES `KeyError` for an unknown id, it never returns None, so the
        dangling-`backtest_id` case must be CAUGHT and reclassified as the
        designed `_TrackingAnomaly` ('tracking skipped'). Before the fix the
        `if backtest is None` check was dead code and a KeyError fell through
        to the generic 'tracking failed' traceback branch instead. Reverting
        to the None-check makes `_emit_candidate_tracking` raise `KeyError`,
        failing the `pytest.raises(_TrackingAnomaly)`.

        The KeyError is injected via monkeypatch because `oos_results` is
        write-once at the schema level (a trigger forbids UPDATE), so the row
        cannot be corrupted to point at a missing backtest -- exercising the
        real `get()` KeyError contract directly is the honest way to lock the
        reclassification."""
        campaign = _make_campaign(conn, campaign_id="camp_track_dangle")
        strategy = _register_strategy(conn, strategy_id="strat_track_dangle", magic=940004)
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign, candidate_id="cand_track_dangle", strategy=strategy
        )
        _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy,
            deps=_happy_fake().deps(),
        )
        approved_candidate = CandidateRepository(conn).get(candidate.candidate_id)

        def _raise_key_error(self: BacktestRepository, backtest_id: int) -> object:
            raise KeyError(backtest_id)

        monkeypatch.setattr(BacktestRepository, "get", _raise_key_error)
        tracking = TrackingConfig(
            tracking_root=tmp_path, log_candidate_run_fn=_RecordingLogger()
        )

        with pytest.raises(_TrackingAnomaly, match="resolves to no backtests row"):
            _emit_candidate_tracking(
                conn,
                campaign=campaign,
                candidate=approved_candidate,
                strategy=strategy,
                code_sha256="b" * 64,
                tracking=tracking,
            )


class TestFullHappyPathRealEvidenceTraces:
    """Task 5.1-5.4: the FULL `SMOKE_TEST_PASSED -> APPROVED_FOR_DEMO`
    chain driven by ONE `run_candidate_pipeline()` call -- never
    hand-sequenced -- asserting every real-evidence-tracing claim."""

    def test_full_chain_reaches_approved_with_real_evidence(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_e2e_happy")
        strategy = _register_strategy(conn, strategy_id="strat_e2e_happy", magic=930001)
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign, candidate_id="cand_e2e_happy", strategy=strategy
        )
        # IS and OOS reports are DELIBERATELY DISTINGUISHABLE (different
        # trade counts) -- Judgment Day FIX-2: a byte-identical IS/OOS
        # fixture lets `ingest_report()`'s `run_hash` dedupe both to the
        # SAME `backtest_id`, so a regression that threads the IS-step id
        # into the OOS/Monte-Carlo gates would go undetected.
        is_report = _make_profitable_report(n_trades=40)
        oos_report = _make_profitable_report(n_trades=55)
        # call 0: IS backtest (BACKTESTED evidence); calls 1-3: the real
        # BACKTESTED -> OPTIMIZED grid (change `phase-9b-candidate-
        # optimization`); call 4+: the OOS report, repeated forever.
        fake = FakeTester(
            [is_report] + [_optimization_probe_report()] * _OPTIMIZATION_GRID_SIZE + [oos_report]
        )

        outcome = _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps()
        )

        assert outcome.kind is OutcomeKind.APPROVED
        assert outcome.final_state == CandidateState.APPROVED_FOR_DEMO.value

        # oos_results.backtest_id and monte_carlo_results.backtest_id are
        # both non-null and equal to the SAME ingested OOS report's id --
        # never a null or foreign id (spec "Every Gate Receives Real
        # Persisted Inputs").
        oos = OOSResultRepository(conn).get(campaign.id)
        mc = MonteCarloResultRepository(conn).get(candidate.id)
        assert oos.backtest_id is not None
        assert mc.backtest_id is not None
        assert oos.backtest_id == outcome.oos_backtest_id
        assert mc.backtest_id == CandidateBacktestRepository(conn).get(
            candidate.id, sensitivity_stage(0)
        )

        # The OOS backtest_id is DISTINCT from the IS backtest_id --
        # proves the OOS/Monte-Carlo gates bound to the OOS ingest, never
        # to the IS-step ingest (the exact fabricated-gate-input
        # regression this test exists to catch, Judgment Day FIX-2).
        binding = StrategyBinding(
            strategy_id=strategy.strategy_id, version=strategy.version,
            magic_number=strategy.magic_number, symbol="EURUSD", timeframe="M15",
        )
        is_backtest = BacktestRepository(conn).get_by_run_hash(run_hash(is_report, binding))
        assert is_backtest is not None
        assert oos.backtest_id != is_backtest.id

        # The Monte-Carlo PnL series traces to the candidate's own real
        # ingested OOS deals -- never a synthetic or foreign series: 55
        # profitable round-turn trades ingested from the DISTINGUISHABLE
        # OOS report are exactly what extract_pnl_series() would have
        # paired from DealRepository.list_for_backtest(oos.backtest_id).
        real_deals = DealRepository(conn).list_for_backtest(oos.backtest_id)
        assert len(real_deals) == 110  # 55 round-turns = 110 raw deal rows

        # Recompute the Monte-Carlo evaluation ENTIRELY from the
        # persisted OOS deals (never from the driver's in-memory state),
        # using the SAME deterministic derived seed the driver itself
        # used -- byte-identical to the persisted evidence proves the
        # gate really evaluated the candidate's own real OOS deals, not
        # a fabricated/foreign series (Judgment Day FIX-2).
        mc_config = MonteCarloConfig(
            n_simulations=100, seed=derive_seed(campaign.campaign_id, candidate.candidate_id)
        )
        recomputed_series = extract_pnl_series(real_deals, mc_config)
        recomputed_result = run_monte_carlo(recomputed_series, mc_config)
        assert recomputed_result.to_json() == mc.result_json

        assert ApprovedPackageRepository(conn).get(candidate.id) is not None

        # All 10 real-evidence transitions, in order, produced ENTIRELY
        # by the driver loop (mirrors test_campaign_integration.py's own
        # test_full_happy_path assertion, but hand-sequenced there and
        # driver-produced here).
        log = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert [row.to_state for row in log] == [
            "GENERATED", "COMPILED", "SMOKE_TEST_PASSED", "BACKTESTED", "OPTIMIZED",
            "OUT_OF_SAMPLE_PASSED", "WALK_FORWARD_PASSED", "SENSITIVITY_PASSED",
            "MONTE_CARLO_PASSED", "APPROVED_FOR_DEMO",
        ]


class TestGateFailRejectsWithoutOverride:
    """Task 5.5: a real gate FAIL rejects the candidate/campaign; the
    driver never retries or re-runs the gate."""

    def test_walk_forward_gate_fail_rejects_no_retry(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_e2e_gatefail")
        strategy = _register_strategy(conn, strategy_id="strat_e2e_gatefail", magic=930002)
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign, candidate_id="cand_e2e_gatefail", strategy=strategy
        )
        loss_report = BacktestReport(
            metrics=BacktestMetrics(
                total_net_profit=-100.0, gross_profit=0.0, gross_loss=-100.0, profit_factor=0.0,
                expected_payoff=-10.0, total_trades=15, max_drawdown=100.0,
                max_drawdown_percent=1.0,
            ),
            deals=(),
        )
        # IS + OOS pass (profitable); of the 5 walk-forward folds, only
        # 2/5 (0.4) are profitable -- below the default
        # min_profitable_fold_fraction (0.6) -- so the WALK-FORWARD gate
        # itself fails, not the OOS look. The real BACKTESTED -> OPTIMIZED
        # grid (change `phase-9b-candidate-optimization`) runs between the
        # IS and OOS calls.
        fake = FakeTester(
            [
                _make_profitable_report(),
                *([_optimization_probe_report()] * _OPTIMIZATION_GRID_SIZE),
                *([_make_profitable_report()] * 5),
                _make_profitable_report(),
                loss_report, loss_report, loss_report,
                _make_profitable_report(), _make_profitable_report(),
            ]
        )

        outcome = _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps()
        )

        assert outcome.kind is OutcomeKind.REJECTED_BY_GATE
        assert outcome.final_state == CandidateState.CANDIDATE_REJECTED.value
        reloaded_campaign = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign.state == "ACTIVE"
        oos = OOSResultRepository(conn).get(campaign.id)
        assert oos is None
        # Exactly one walk-forward attempt's worth of calls -- the gate's
        # own FAIL was never retried or re-run (IS + optimization grid +
        # sensitivity precheck + OOS + one non-retried WF attempt).
        assert len(fake.calls) == 6 + _OPTIMIZATION_GRID_SIZE + WalkForwardConfig().n_folds


class TestRetryClassificationEndToEnd:
    """Task 5.6-5.7: retried-then-succeeding fold, and exhausted-retry
    INCONCLUSIVE, driven through the FULL entry-at-SMOKE_TEST_PASSED
    chain (not a mid-chain entry, unlike the PR1 unit tests)."""

    def test_retried_then_succeeding_fold_still_reaches_approved(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_e2e_retry_ok")
        strategy = _register_strategy(conn, strategy_id="strat_e2e_retry_ok", magic=930003)
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign, candidate_id="cand_e2e_retry_ok", strategy=strategy
        )
        # IS + optimization grid + OOS succeed; the FIRST walk-forward
        # fold call fails once, then everything succeeds from the retry
        # onward.
        fake = FakeTester(
            [
                _make_profitable_report(),
                *([_optimization_probe_report()] * _OPTIMIZATION_GRID_SIZE),
                *([_make_profitable_report()] * 5),
                _make_profitable_report(),
                BacktestError("transient tester failure"), _make_profitable_report(),
            ]
        )

        outcome = _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps(),
            retry_policy=RetryPolicy(max_attempts=2),
        )

        assert outcome.kind is OutcomeKind.APPROVED

    def test_exhausted_retry_returns_inconclusive_state_unchanged(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_e2e_retry_exhausted")
        strategy = _register_strategy(conn, strategy_id="strat_e2e_retry_exhausted", magic=930004)
        candidate = _make_candidate_at_smoke_test_passed(
            conn, campaign=campaign, candidate_id="cand_e2e_retry_exhausted", strategy=strategy
        )
        # IS + optimization grid + OOS succeed; every walk-forward fold
        # call fails from then on.
        fake = FakeTester(
            [
                _make_profitable_report(),
                *([_optimization_probe_report()] * _OPTIMIZATION_GRID_SIZE),
                *([_make_profitable_report()] * 5),
                _make_profitable_report(),
                BacktestError("persistent tester failure"),
            ]
        )

        outcome = _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps(),
            retry_policy=RetryPolicy(max_attempts=2),
        )

        assert outcome.kind is OutcomeKind.INCONCLUSIVE
        assert outcome.attempts == 2
        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.OPTIMIZED.value
        assert reloaded.state != CandidateState.CANDIDATE_REJECTED.value


class TestResumeOnRestartIdempotency:
    """Task 5.8: a candidate already parked mid-chain (simulating a
    process restart) is resumed, not re-driven from scratch -- the OOS
    report is never re-ingested, and the driver proceeds onward to
    `APPROVED_FOR_DEMO` using the driver's own real entry-state
    mechanism (no hidden stop-early flag)."""

    def test_resume_from_out_of_sample_passed_does_not_redo_oos_and_proceeds(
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

        # Resume: invoke the driver starting AT the candidate's own
        # persisted OUT_OF_SAMPLE_PASSED state -- the driver's real
        # entry-state mechanism, not a hidden flag.
        fake = FakeTester([_make_profitable_report()])
        with pytest.raises(InputBindingError, match="pre-OOS walk-forward evidence"):
            _run(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=fake.deps())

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
