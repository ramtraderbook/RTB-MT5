"""Tests for the compile + smoke-test pipeline front (change
`phase-9-compile-smoke-front`): `_step_generated` (`GENERATED ->
COMPILED`) and `_step_compiled` (`COMPILED -> SMOKE_TEST_PASSED`),
driven entirely through the public `run_candidate_pipeline()` entry
point -- never the private step functions directly, mirroring
`test_orchestrator_driver.py`'s own established convention.

Entirely against the fake-tester DI seam (`TesterDeps`) plus a new
`FakeCompiler` fake for `TesterDeps.compile_ea_fn` -- no real MT5
terminal, no real MetaEditor. Campaign/candidate setup helpers are
duplicated locally per `test_orchestrator_driver.py`'s own stated
convention of not importing test-only helpers across test files."""

from __future__ import annotations

import hashlib
import os
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from rtb.campaign import machine
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.pipeline import generate_candidate
from rtb.campaign.states import CandidateState
from rtb.campaign_scope import required_evaluation_windows
from rtb.fidelity import ExecutionFidelityPolicy
from rtb.native_report import parse_report_bytes
from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.orchestrator.driver import run_candidate_pipeline
from rtb.orchestrator.errors import InputBindingError, UnusableRobustnessConfigError
from rtb.orchestrator.models import (
    CandidateArtifacts,
    OutcomeKind,
    PipelineConfigs,
    RetryPolicy,
    SmokeConfig,
)
from rtb.orchestrator.models import (
    TesterDeps as _TesterDeps,
)
from rtb.registry.loader import TerminalRegistry
from rtb.registry.models import Mode, TerminalConfig
from rtb.robustness.config import MonteCarloConfig
from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
from rtb.storage import db
from rtb.storage.campaigns import (
    Campaign,
    CampaignRepository,
    Candidate,
    CandidateRepository,
    OOSResultRepository,
    TransitionLogRepository,
)
from rtb.storage.repositories import Strategy, StrategyRepository
from rtb.tester.errors import BacktestError, CompileError, CompileLaunchError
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
from rtb.walkforward.errors import FoldWindowError
from rtb.walkforward.professional import ProfessionalWalkForwardConfig, WalkForwardMode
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
        execution_fidelity=ExecutionFidelityPolicy(),
    )


def _register_strategy(conn: sqlite3.Connection, *, strategy_id: str, magic: int) -> Strategy:
    return StrategyRepository(conn).register(
        strategy_id=strategy_id, version=1, magic_number=magic, symbol="EURUSD",
        timeframe="M15", created_at_utc="2020-01-01T00:00:00Z",
    )


def _make_candidate_at_generated(
    conn: sqlite3.Connection, *, campaign: Campaign, candidate_id: str,
    lineage_strategy_id: str | None = None,
) -> Candidate:
    candidate = generate_candidate(
        conn, campaign=campaign, usage=_SAFE_USAGE, candidate_id=candidate_id,
        params_json='{"period": 14}', generation=1, parameter_count=1, complexity_score=1.0,
        created_at_utc="2020-01-02T00:00:00Z", lineage_strategy_id=lineage_strategy_id,
    )
    return machine.transition(
        conn, campaign=campaign, candidate=candidate, target_state=CandidateState.GENERATED,
        now_utc="2020-01-03T00:00:00Z", usage=_SAFE_USAGE,
    )


def _make_candidate_at_compiled(
    conn: sqlite3.Connection, *, campaign: Campaign, candidate_id: str
) -> Candidate:
    candidate = _make_candidate_at_generated(conn, campaign=campaign, candidate_id=candidate_id)
    return machine.transition(
        conn, campaign=campaign, candidate=candidate, target_state=CandidateState.COMPILED,
        now_utc="2020-01-04T00:00:00Z", usage=_SAFE_USAGE,
    )


def _now_fn_factory(start: str = "2020-03-01T00:00:00Z"):
    base = datetime.fromisoformat(start.replace("Z", "+00:00"))
    counter = {"n": 0}

    def _now() -> str:
        counter["n"] += 1
        return (base + timedelta(seconds=counter["n"])).strftime("%Y-%m-%dT%H:%M:%SZ")

    return _now


_RESEARCH_TREE = "C:/MT5/Research-01"
"""The fake research terminal's own directory tree -- `_approved_target()`'s
`approved.path` canonicalizes to `{_RESEARCH_TREE}/terminal64.exe`, so
`_artifacts()`'s default `mq5_path`/`ex5_path` are placed under this SAME
tree (Judgment Day Phase-9 consolidated audit, item 6 -> ROUND 2 item R5):
`_step_generated()`'s research-tree confinement check requires both to
resolve under `approved.path`'s own parent directory."""


def _approved_target(research_tree: Path | None = None):
    tree = research_tree or Path(_RESEARCH_TREE)
    terminal = TerminalConfig(
        id="research_01", path=str(tree / "terminal64.exe"), mode=Mode.RESEARCH,
        installed=True,
    )
    registry = TerminalRegistry([terminal])
    return approve(registry, "research_01", research_prefix=str(tree))


def _artifacts(
    *, mq5_path: Path | None = Path(f"{_RESEARCH_TREE}/fake.mq5")
) -> CandidateArtifacts:
    return CandidateArtifacts(
        ex5_path=Path(f"{_RESEARCH_TREE}/fake.ex5"), symbol="EURUSD", period="M15",
        code_sha256="c" * 64, mq5_path=mq5_path,
    )


def _temporary_research_artifacts(tmp_path: Path) -> CandidateArtifacts:
    """Materialize a confined sibling source/executable pair for full-chain fakes."""
    research_tree = tmp_path / "Research-01"
    research_tree.mkdir()
    mq5_path = research_tree / "fake.mq5"
    ex5_path = research_tree / "fake.ex5"
    mq5_path.write_bytes(b"// deterministic fake source\n")
    ex5_path.write_bytes(b"deterministic fake executable\n")
    return CandidateArtifacts(
        ex5_path=ex5_path,
        symbol="EURUSD",
        period="M15",
        code_sha256=hashlib.sha256(ex5_path.read_bytes()).hexdigest(),
        mq5_path=mq5_path,
    )


def _configs(*, window_days: int = 30, min_smoke_trades: int = 1) -> PipelineConfigs:
    return PipelineConfigs(
        walk_forward=WalkForwardConfig(),
        sensitivity=SensitivityConfig(
            perturbations=(ParameterPerturbation(name="period", step=1, n_steps=2),)
        ),
        monte_carlo=MonteCarloConfig(n_simulations=100, seed=12345),
        optimization=OptimizationConfig(
            axes=(OptimizationAxis(name="period", step=1, n_steps=1),),
            promotion_shortlist_k=2,
        ),
        smoke=SmokeConfig(window_days=window_days, min_smoke_trades=min_smoke_trades),
        execution_fidelity=ExecutionFidelityPolicy(),
        true_walk_forward=ProfessionalWalkForwardConfig(
            WalkForwardMode.ANCHORED, 1, 20, 5, 5, max_fold_profit_share=1.0
        ),
    )


def _make_report(n_trades: int = 40, max_drawdown: float = 0.0) -> BacktestReport:
    """`n_trades` ROUND-TURN trades (each an `in`+`out` deal pair,
    mirroring `test_orchestrator_driver.py::_make_profitable_report()`)
    -- a bare one-leg-per-trade report would starve
    `extract_pnl_series()`'s paired-trade extraction downstream
    (Monte Carlo / sensitivity gates both require >= 30 paired trades)."""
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

class FakeCompiler:
    """Fakes `TesterDeps.compile_ea_fn`. `script` is consumed one entry
    per call, in order; once exhausted, the LAST entry repeats
    forever."""

    def __init__(self, script: list[Path | BaseException]) -> None:
        self._script = list(script)
        self.calls: list[SimpleNamespace] = []

    def compile_ea_fn(self, approved, mq5_path, *, cwd=None) -> Path:
        call_number = len(self.calls)
        self.calls.append(SimpleNamespace(approved=approved, mq5_path=mq5_path, cwd=cwd))
        entry = self._script[min(call_number, len(self._script) - 1)]
        if isinstance(entry, BaseException):
            raise entry
        return entry


class FakeTester:
    """Fakes `run_backtest_fn`/`parse_report_fn` at the `TesterDeps`
    seam -- mirrors `test_orchestrator_driver.py::FakeTester` exactly."""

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


def _bind_professional_profile(
    conn: sqlite3.Connection, campaign: Campaign, *, configs: PipelineConfigs | None = None,
) -> None:
    """Bind the smallest valid Model4 profile fixture required by the funnel.

    The front tests stop before professional dispatch; the profile only admits
    their canonical funnel configuration without changing the tested stage.
    """
    try:
        windows = required_evaluation_windows(campaign, configs)
    except FoldWindowError:
        windows = ((campaign.train_start_utc, campaign.train_end_utc),)
    manifest = EvaluationDatasetManifestV2(
        2, "research_01", 5370, 4, "eurusd",
        symbol_contract_sha256(
            name="EURUSD", digits=5, point=0.00001, trade_contract_size=100_000.0,
            volume_min=0.01, volume_max=100.0, volume_step=0.01,
            trade_stops_level=0, trade_freeze_level=0,
        ),
        "M15", tuple(DatasetWindow(start, end, 1, "a" * 64) for start, end in windows),
    )
    snapshot = canonical_evaluation_manifest_json(manifest)
    profile = _TesterExecutionProfile(
        1, 4, 10_000.0, "USD", 100, "research_01", 5370, "local", "Broker", "Demo",
        "hedging", "EURUSD", "", 5, 0.00001, 100_000.0, 0.01, 100.0, 0.01, 0, 0,
        10.0, 0.0, 0.0, 0.0, 0.0, ("mon-fri:00:00-23:59",), "UTC", snapshot,
        hashlib.sha256(snapshot.encode("utf-8")).hexdigest(),
    )
    conn.execute(
        "INSERT INTO tester_execution_profiles "
        "(schema_version,model,profile_json,profile_sha256,recorded_at_utc) "
        "VALUES (1,4,?,?,'now')",
        (profile.canonical_json(), profile.canonical_sha256()),
    )
    profile_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute(
        "INSERT INTO campaign_execution_profiles(campaign_id,profile_id,recorded_at_utc) "
        "VALUES (?,?, 'now')", (campaign.id, profile_id),
    )


def _run(
    conn: sqlite3.Connection, *, campaign: Campaign, candidate: Candidate, strategy: Strategy,
    compiler: FakeCompiler | None = None, tester: FakeTester | None = None,
    artifacts: CandidateArtifacts | None = None, configs: PipelineConfigs | None = None,
    retry_policy: RetryPolicy | None = None,
    approved=None,
    profile_bound: bool = True,
):
    compiler = compiler or FakeCompiler([Path("fake.ex5")])
    tester = tester or FakeTester([_make_report()])
    selected_configs = configs or _configs()
    if profile_bound:
        _bind_professional_profile(conn, campaign, configs=selected_configs)
    deps = _TesterDeps(
        run_backtest_fn=tester.run_backtest_fn, parse_report_fn=tester.parse_report_fn,
        compile_ea_fn=compiler.compile_ea_fn,
    )
    return run_candidate_pipeline(
        conn, approved=approved or _approved_target(), campaign=campaign, candidate=candidate,
        strategy=strategy, artifacts=artifacts or _artifacts(), configs=selected_configs,
        usage=_SAFE_USAGE, now_fn=_now_fn_factory(),
        tick_pin_terminal_dir=_DECLARED_TICK_SOURCE, deps=deps,
        retry_policy=retry_policy or RetryPolicy(),
        oos_spend_confirmed=True,
    )


# --- SmokeConfig fail-closed construction (task 3.6) ---------------------


@pytest.mark.parametrize("window_days", [0, -1])
def test_smoke_config_rejects_non_positive_window_days(window_days: int) -> None:
    from rtb.orchestrator.errors import OrchestratorError

    with pytest.raises(OrchestratorError):
        SmokeConfig(window_days=window_days)


@pytest.mark.parametrize("bad", [float("nan"), 1.5, True])
def test_smoke_config_rejects_non_int_window_days(bad: object) -> None:
    # Judgment Day Phase-9 consolidated audit ROUND 2, item R2b: a bare
    # `<= 0` check lets `float('nan')` silently construct here
    # (`nan <= 0` is `False`), which later crashes as an uncaught
    # `TypeError` from `timedelta(days=nan)` in `_step_compiled()`
    # instead of failing closed at this config's own origin.
    from rtb.orchestrator.errors import OrchestratorError

    with pytest.raises(OrchestratorError):
        SmokeConfig(window_days=bad)  # type: ignore[arg-type]


def test_smoke_config_rejects_negative_min_smoke_trades() -> None:
    from rtb.orchestrator.errors import OrchestratorError

    with pytest.raises(OrchestratorError):
        SmokeConfig(window_days=30, min_smoke_trades=-1)


def test_smoke_config_rejects_zero_min_smoke_trades() -> None:
    # A `0` threshold makes the smoke pass condition `trades >= 0` always
    # true, voiding the dud-rejection path. It must be rejected at
    # construction, not silently accepted.
    from rtb.orchestrator.errors import OrchestratorError

    with pytest.raises(OrchestratorError):
        SmokeConfig(window_days=30, min_smoke_trades=0)


@pytest.mark.parametrize("bad", [float("nan"), 1.5, True])
def test_smoke_config_rejects_non_int_min_smoke_trades(bad: object) -> None:
    # JD R2 G7 follow-up: a bare `< 1` check let a NaN/float/bool threshold
    # construct here (`float('nan') < 1` is False), deferring the failure to a
    # mid-pipeline record_smoke_result() TypeError. The config must fail closed
    # at its own origin on any non-int.
    from rtb.orchestrator.errors import OrchestratorError

    with pytest.raises(OrchestratorError):
        SmokeConfig(window_days=30, min_smoke_trades=bad)


# --- _step_generated: compile outcomes ----------------------------------


def test_unprofiled_compile_success_is_refused_before_dispatch(conn: sqlite3.Connection) -> None:
    campaign = _make_campaign(conn, campaign_id="camp_compile_ok")
    strategy = _register_strategy(conn, strategy_id="strat_compile_ok", magic=920001)
    candidate = _make_candidate_at_generated(
        conn, campaign=campaign, candidate_id="cand_compile_ok"
    )
    compiler = FakeCompiler([Path("fake.ex5")])
    # The canonical funnel refuses unprofiled execution before compilation.
    tester = FakeTester([BacktestError("smoke hiccup")])

    with pytest.raises(InputBindingError, match="professional campaign profile"):
        _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, compiler=compiler,
            tester=tester, retry_policy=RetryPolicy(max_attempts=1), profile_bound=False,
        )

    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.GENERATED.value
    assert compiler.calls == []
    assert tester.calls == []


def test_unprofiled_compile_error_is_refused_before_dispatch(conn: sqlite3.Connection) -> None:
    campaign = _make_campaign(conn, campaign_id="camp_compile_err")
    strategy = _register_strategy(conn, strategy_id="strat_compile_err", magic=920002)
    candidate = _make_candidate_at_generated(
        conn, campaign=campaign, candidate_id="cand_compile_err"
    )
    compiler = FakeCompiler([CompileError("1 errors: undeclared identifier")])

    with pytest.raises(InputBindingError, match="professional campaign profile"):
        _run(conn, campaign=campaign, candidate=candidate, strategy=strategy, compiler=compiler,
             profile_bound=False)

    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.GENERATED.value
    assert compiler.calls == []


def test_unprofiled_compile_launch_is_refused_before_dispatch(
    conn: sqlite3.Connection,
) -> None:
    campaign = _make_campaign(conn, campaign_id="camp_compile_launch")
    strategy = _register_strategy(conn, strategy_id="strat_compile_launch", magic=920003)
    candidate = _make_candidate_at_generated(
        conn, campaign=campaign, candidate_id="cand_compile_launch"
    )
    compiler = FakeCompiler([CompileLaunchError("MetaEditor launch timed out")])

    with pytest.raises(InputBindingError, match="professional campaign profile"):
        _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, compiler=compiler,
            retry_policy=RetryPolicy(max_attempts=2), profile_bound=False,
        )

    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.GENERATED.value
    assert compiler.calls == []


def test_mq5_path_none_raises_input_binding_error(conn: sqlite3.Connection) -> None:
    campaign = _make_campaign(conn, campaign_id="camp_no_mq5")
    strategy = _register_strategy(conn, strategy_id="strat_no_mq5", magic=920004)
    candidate = _make_candidate_at_generated(conn, campaign=campaign, candidate_id="cand_no_mq5")

    with pytest.raises(InputBindingError):
        _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy,
            artifacts=_artifacts(mq5_path=None),
        )

    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.GENERATED.value


def test_mq5_ex5_suffix_mismatch_raises_input_binding_error(conn: sqlite3.Connection) -> None:
    campaign = _make_campaign(conn, campaign_id="camp_mismatch")
    strategy = _register_strategy(conn, strategy_id="strat_mismatch", magic=920005)
    candidate = _make_candidate_at_generated(conn, campaign=campaign, candidate_id="cand_mismatch")

    with pytest.raises(InputBindingError):
        _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy,
            artifacts=_artifacts(mq5_path=Path("Other.mq5")),
        )

    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.GENERATED.value


def test_mq5_path_without_mq5_suffix_raises_input_binding_error(
    conn: sqlite3.Connection,
) -> None:
    """FIX 4 (Judgment Day): the sibling-consistency check
    (`mq5_path.with_suffix(".ex5") == ex5_path`) alone is not a real
    allowlist -- a `mq5_path` equal to `ex5_path` itself (suffix
    `.ex5`, not `.mq5`) satisfies it. `_step_generated` must also
    fail closed when `artifacts.mq5_path.suffix` isn't `.mq5`."""
    campaign = _make_campaign(conn, campaign_id="camp_bad_suffix")
    strategy = _register_strategy(conn, strategy_id="strat_bad_suffix", magic=920006)
    candidate = _make_candidate_at_generated(
        conn, campaign=campaign, candidate_id="cand_bad_suffix"
    )

    with pytest.raises(InputBindingError):
        _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy,
            # `Path(f"{_RESEARCH_TREE}/fake.ex5")` satisfies the OLD
            # sibling check (`.with_suffix(".ex5") == ex5_path`)
            # trivially, since it equals `ex5_path` (the default in
            # `_artifacts()`) -- but its suffix is `.ex5`, never `.mq5`.
            artifacts=_artifacts(mq5_path=Path(f"{_RESEARCH_TREE}/fake.ex5")),
        )

    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.GENERATED.value


def test_out_of_tree_mq5_path_raises_input_binding_error_before_any_compile(
    conn: sqlite3.Connection,
) -> None:
    """Judgment Day Phase-9 consolidated audit, item 6 -> ROUND 2 item
    R5 (now implemented): a `mq5_path` that resolves OUTSIDE `approved.
    path`'s own research-terminal directory tree must be refused with
    `InputBindingError` -- BEFORE `deps.compile_ea_fn` is ever called.
    The real `compile_ea()`'s pre-launch cleanup unconditionally unlinks
    `mq5_path.with_suffix(".ex5")`, so an out-of-tree `mq5_path` reaching
    it would delete an ARBITRARY sibling `.ex5` file outside the
    research tree -- a real destructive consequence, not cosmetic."""
    campaign = _make_campaign(conn, campaign_id="camp_out_of_tree")
    strategy = _register_strategy(conn, strategy_id="strat_out_of_tree", magic=920018)
    candidate = _make_candidate_at_generated(
        conn, campaign=campaign, candidate_id="cand_out_of_tree"
    )
    compiler = FakeCompiler([Path("fake.ex5")])
    # Both suffix- and sibling-consistent with each other (satisfies
    # every EARLIER check), but resolves under an entirely DIFFERENT
    # tree than `approved.path`'s own `C:/MT5/Research-01`.
    out_of_tree_mq5 = Path("C:/MT5/Darwinex-Demo/EA.mq5")
    out_of_tree_ex5 = out_of_tree_mq5.with_suffix(".ex5")

    with pytest.raises(InputBindingError):
        _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, compiler=compiler,
            artifacts=CandidateArtifacts(
                ex5_path=out_of_tree_ex5, symbol="EURUSD", period="M15", code_sha256="c" * 64,
                mq5_path=out_of_tree_mq5,
            ),
        )

    assert compiler.calls == []
    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.GENERATED.value


def test_unprofiled_junction_compile_is_refused_before_dispatch(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Judgment Day Phase-9 consolidated audit ROUND 3, item P1 (MUST,
    confirmed by two independent reviewers): the research-tree
    confinement check must `os.path.realpath`-resolve BOTH sides of the
    comparison -- `approved.path`'s own directory AND the artifact paths
    -- symmetrically. Comparing a realpath'd artifact against a
    NON-resolved terminal directory would wrongly REJECT a genuinely
    in-tree artifact whenever the terminal directory is itself reached
    through a junction/symlink (a real MT5 deployment pattern:
    redirecting the terminal directory to another drive) -- the
    artifact resolves to the link TARGET while an un-resolved root stays
    at the link's own path.

    Simulated here via a monkeypatched `driver.os.path.realpath` that
    maps EVERY path under `C:/MT5/Research-01` (both `approved.path`'s
    own directory AND the default in-tree `mq5_path`/`ex5_path`
    fixtures) to a DIFFERENT `D:/ActualResearch/Research-01` tree,
    consistently -- proving both sides are resolved through the SAME
    function: if only the artifact side were realpath'd (the pre-fix
    regression), this would incorrectly raise `InputBindingError` even
    though the artifact IS genuinely in-tree relative to the (also
    junctioned) terminal directory."""
    import rtb.orchestrator.driver as driver_module

    real_realpath = os.path.realpath
    junction_source = os.path.normpath(_RESEARCH_TREE)
    junction_target = os.path.normpath("D:/ActualResearch/Research-01")

    def _junction_realpath(path: object) -> str:
        normalized = os.path.normpath(str(path))
        if normalized.casefold().startswith(junction_source.casefold()):
            return junction_target + normalized[len(junction_source) :]
        return real_realpath(normalized)

    monkeypatch.setattr(driver_module.os.path, "realpath", _junction_realpath)

    campaign = _make_campaign(conn, campaign_id="camp_junction")
    strategy = _register_strategy(conn, strategy_id="strat_junction", magic=920019)
    candidate = _make_candidate_at_generated(conn, campaign=campaign, candidate_id="cand_junction")
    compiler = FakeCompiler([Path("fake.ex5")])
    tester = FakeTester([BacktestError("smoke hiccup -- test scope stops at compile")])

    with pytest.raises(InputBindingError, match="professional campaign profile"):
        _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, compiler=compiler,
            tester=tester, retry_policy=RetryPolicy(max_attempts=1), profile_bound=False,
        )

    assert compiler.calls == []
    assert tester.calls == []
    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.GENERATED.value


# --- _step_compiled: smoke outcomes -------------------------------------


def test_smoke_pass_transitions_to_smoke_test_passed(conn: sqlite3.Connection) -> None:
    campaign = _make_campaign(conn, campaign_id="camp_smoke_pass")
    strategy = _register_strategy(conn, strategy_id="strat_smoke_pass", magic=920010)
    candidate = _make_candidate_at_compiled(
        conn, campaign=campaign, candidate_id="cand_smoke_pass"
    )
    tester = FakeTester([_make_report(n_trades=5), BacktestError("next step hiccup")])

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, tester=tester,
        retry_policy=RetryPolicy(max_attempts=1),
    )

    assert outcome.kind is OutcomeKind.INCONCLUSIVE
    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.SMOKE_TEST_PASSED.value
    log = TransitionLogRepository(conn).list_for_campaign(campaign.id)
    smoke_entry = next(e for e in log if e.to_state == CandidateState.SMOKE_TEST_PASSED.value)
    assert smoke_entry.reason == "smoke:passed:trades=5:min=1"


def test_smoke_dud_rejects_candidate(conn: sqlite3.Connection) -> None:
    campaign = _make_campaign(conn, campaign_id="camp_smoke_dud")
    strategy = _register_strategy(conn, strategy_id="strat_smoke_dud", magic=920011)
    candidate = _make_candidate_at_compiled(conn, campaign=campaign, candidate_id="cand_smoke_dud")
    tester = FakeTester([_make_report(n_trades=0)])

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, tester=tester,
        configs=_configs(min_smoke_trades=1),
    )

    assert outcome.kind is OutcomeKind.REJECTED_BY_GATE
    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.CANDIDATE_REJECTED.value
    log = TransitionLogRepository(conn).list_for_campaign(campaign.id)
    assert log[-1].reason == "smoke:rejected:trades=0:min=1"


def test_smoke_execution_hiccup_is_inconclusive_state_unchanged(
    conn: sqlite3.Connection,
) -> None:
    campaign = _make_campaign(conn, campaign_id="camp_smoke_hiccup")
    strategy = _register_strategy(conn, strategy_id="strat_smoke_hiccup", magic=920012)
    candidate = _make_candidate_at_compiled(
        conn, campaign=campaign, candidate_id="cand_smoke_hiccup"
    )
    tester = FakeTester([BacktestError("smoke run crashed")])

    outcome = _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, tester=tester,
        retry_policy=RetryPolicy(max_attempts=1),
    )

    assert outcome.kind is OutcomeKind.INCONCLUSIVE
    assert outcome.stopped_at == CandidateState.COMPILED.value
    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.COMPILED.value


def test_smoke_window_is_clamped_prefix_of_train_window_never_full_or_oos(
    conn: sqlite3.Connection,
) -> None:
    campaign = _make_campaign(conn, campaign_id="camp_smoke_window")
    strategy = _register_strategy(conn, strategy_id="strat_smoke_window", magic=920013)
    candidate = _make_candidate_at_compiled(
        conn, campaign=campaign, candidate_id="cand_smoke_window"
    )
    tester = FakeTester([_make_report(n_trades=5), BacktestError("next step hiccup")])

    _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, tester=tester,
        configs=_configs(window_days=10), retry_policy=RetryPolicy(max_attempts=1),
    )

    assert len(tester.calls) >= 1
    smoke_call = tester.calls[0]
    assert smoke_call.from_date == date(2020, 1, 1)
    assert smoke_call.to_date == date(2020, 1, 11)
    assert smoke_call.to_date < date(2021, 1, 1)  # strictly a prefix of the train window
    assert smoke_call.to_date < date(2021, 6, 1)  # never reaches into OOS territory


def test_smoke_window_clamps_at_train_end_when_window_exceeds_it(
    conn: sqlite3.Connection,
) -> None:
    campaign = _make_campaign(conn, campaign_id="camp_smoke_clamp")
    strategy = _register_strategy(conn, strategy_id="strat_smoke_clamp", magic=920014)
    candidate = _make_candidate_at_compiled(
        conn, campaign=campaign, candidate_id="cand_smoke_clamp"
    )
    tester = FakeTester([_make_report(n_trades=5), BacktestError("next step hiccup")])

    _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, tester=tester,
        configs=_configs(window_days=10_000), retry_policy=RetryPolicy(max_attempts=1),
    )

    smoke_call = tester.calls[0]
    assert smoke_call.from_date == date(2020, 1, 1)
    assert smoke_call.to_date == date(2021, 1, 1)  # clamped to train_end_utc, never past it


def _make_campaign_adjacent_is_oos(conn: sqlite3.Connection, *, campaign_id: str) -> Campaign:
    """A campaign whose `train_end_utc` calendar day equals its
    `oos_start_utc` calendar day (Judgment Day Phase-9 consolidated
    audit, item 1) -- mirrors `test_orchestrator_driver.py`'s own
    helper of the same name/shape."""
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
    )


def test_smoke_window_clamps_strictly_before_oos_start_not_merely_train_end(
    conn: sqlite3.Connection,
) -> None:
    """Judgment Day Phase-9 consolidated audit, item 1: for a campaign
    whose `train_end_utc` calendar day equals `oos_start_utc`'s own
    calendar day (the standard adjacent-window shape), an oversized
    `window_days` must clamp the smoke `to_date` to the day STRICTLY
    BEFORE `oos_start`, never `train_end` itself (which here equals
    `oos_start` and would otherwise reproduce the same 1-day OOS bleed
    `_step_backtested()`'s own regression test targets)."""
    campaign = _make_campaign_adjacent_is_oos(conn, campaign_id="camp_smoke_adjacent")
    strategy = _register_strategy(conn, strategy_id="strat_smoke_adjacent", magic=920015)
    candidate = _make_candidate_at_compiled(
        conn, campaign=campaign, candidate_id="cand_smoke_adjacent"
    )
    tester = FakeTester([_make_report(n_trades=5), BacktestError("next step hiccup")])

    _run(
        conn, campaign=campaign, candidate=candidate, strategy=strategy, tester=tester,
        configs=_configs(window_days=10_000), retry_policy=RetryPolicy(max_attempts=1),
    )

    smoke_call = tester.calls[0]
    assert smoke_call.from_date == date(2020, 1, 1)
    assert smoke_call.to_date == date(2020, 6, 29)  # strictly before oos_start, never == it


def _make_campaign_degenerate_single_day(conn: sqlite3.Connection, *, campaign_id: str) -> Campaign:
    """A campaign whose in-sample window has already collapsed to a
    single day (`train_start_utc == train_end_utc == oos_start_utc`,
    never validated at campaign-creation time) -- Judgment Day Phase-9
    consolidated audit ROUND 2, item R1 -- mirrors
    `test_orchestrator_driver.py`'s own helper of the same name/shape."""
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
    )


def test_smoke_step_with_degenerate_single_day_window_is_refused_before_dispatch(
    conn: sqlite3.Connection,
) -> None:
    """Judgment Day Phase-9 consolidated audit ROUND 2, item R1 (MUST):
    same claim as `test_orchestrator_driver.py`'s own regression test,
    at the `_step_compiled()` (`COMPILED -> SMOKE_TEST_PASSED`) entry
    point -- a degenerate single-day in-sample window must raise
    `InputBindingError` BEFORE any tester dispatch, never an inverted
    `from_date > to_date` window sent to `deps.run_backtest_fn`.

    Change `orchestrator-walkforward-preflight` moved WHICH refusal this
    drive raises, exactly as it did for the sibling test in
    `test_orchestrator_driver.py`. The degenerate shape leaves a
    ZERO-day in-sample range, and `WalkForwardConfig` caps `n_folds` at
    a minimum of 2, so no config can ever build fold windows for this
    campaign; the driver's fold preflight refuses first. Both refusals
    are correct, both precede any dispatch, and the new one additionally
    precedes the campaign's write-once config pin. Item R1's own claim
    is pinned directly against `_in_sample_upper_bound()` by
    `test_orchestrator_driver.py::
    test_in_sample_upper_bound_refuses_a_collapsed_window`."""
    campaign = _make_campaign_degenerate_single_day(conn, campaign_id="camp_smoke_degenerate")
    strategy = _register_strategy(conn, strategy_id="strat_smoke_degenerate", magic=920017)
    candidate = _make_candidate_at_compiled(
        conn, campaign=campaign, candidate_id="cand_smoke_degenerate"
    )
    tester = FakeTester([_make_report(n_trades=5)])

    with pytest.raises(UnusableRobustnessConfigError):
        _run(conn, campaign=campaign, candidate=candidate, strategy=strategy, tester=tester)

    assert tester.calls == []
    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.COMPILED.value


# --- Full chain integration ----------------------------------------------


def test_unprofiled_full_chain_is_refused_before_dispatch(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    """An unprofiled fake chain is refused before any tester dispatch."""
    campaign = _make_campaign(conn, campaign_id="camp_full_chain")
    strategy = _register_strategy(conn, strategy_id="strat_full_chain", magic=920020)
    candidate = _make_candidate_at_generated(
        conn, campaign=campaign, candidate_id="cand_full_chain",
        lineage_strategy_id=strategy.strategy_id,
    )
    artifacts = _temporary_research_artifacts(tmp_path)
    compiler = FakeCompiler([artifacts.ex5_path])
    tester = FakeTester([_make_report()])

    with pytest.raises(InputBindingError, match="professional campaign profile"):
        _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, compiler=compiler,
            tester=tester, artifacts=artifacts,
            approved=_approved_target(artifacts.ex5_path.parent),
            profile_bound=False,
        )

    assert compiler.calls == []
    assert tester.calls == []
    reloaded = CandidateRepository(conn).get(candidate.candidate_id)
    assert reloaded.state == CandidateState.GENERATED.value


_RTB_FRONT_LIVE_MQ5_PATH = os.environ.get("RTB_FRONT_LIVE_MQ5_PATH")


@pytest.mark.mt5live
def test_generated_to_smoke_test_passed_against_a_real_research_terminal(
    tmp_path: Path,
) -> None:
    """Gated live path (task 5.6): `GENERATED -> COMPILED ->
    SMOKE_TEST_PASSED` (and onward through the rest of the chain)
    against a real, installed research terminal + MetaEditor. Excluded
    from default `pytest` collection via `addopts = "-m 'not mt5live and
    not real_terminal'"`; must be invoked explicitly, e.g. `pytest -m
    mt5live backend/tests/test_orchestrator_driver_front.py`. Requires a
    real research terminal registered in `config/terminals.yaml` and a
    genuine `.mq5` source on disk at the path supplied via the
    `RTB_FRONT_LIVE_MQ5_PATH` environment variable (mirrors
    `test_tester_e2e.py`'s own `RTB_E2E_MQ5_PATH` precedent) -- SKIPPED,
    never a vacuous pass, when that path is unset or does not exist
    (Judgment Day FIX-9/round-2 cleanup: an
    `outcome.kind in {APPROVED, REJECTED_BY_GATE, INCONCLUSIVE}`
    membership check alone is tautological, since `OutcomeKind` has no
    other member, and a hardcoded nonexistent placeholder path could
    never have exercised a real spawn anyway)."""
    from rtb.registry.loader import load_registry

    if not _RTB_FRONT_LIVE_MQ5_PATH:
        pytest.skip(
            "RTB_FRONT_LIVE_MQ5_PATH is not set; this genuine live test "
            "requires a real .mq5 Expert Advisor source path to compile "
            "and smoke-test against a real terminal."
        )
    mq5_path = Path(_RTB_FRONT_LIVE_MQ5_PATH)
    if not mq5_path.exists():
        pytest.skip(f"RTB_FRONT_LIVE_MQ5_PATH {mq5_path!r} does not exist.")

    repo_config_terminals = Path(__file__).resolve().parents[2] / "config" / "terminals.yaml"
    registry = load_registry(repo_config_terminals)
    research_terminals = [cfg for cfg in registry if cfg.mode.value == "research"]
    assert research_terminals, "no research-mode terminal registered in config/terminals.yaml"
    approved = approve(registry, research_terminals[0].id)

    conn: sqlite3.Connection = db.connect(tmp_path / "orchestrator_front_live.sqlite3")
    now_utc = "2023-01-01T00:00:00Z"
    campaign = _make_campaign(conn, campaign_id="camp_live_front")
    strategy = _register_strategy(conn, strategy_id="strat_live_front", magic=990002)
    candidate = _make_candidate_at_generated(
        conn, campaign=campaign, candidate_id="cand_live_front",
        lineage_strategy_id=strategy.strategy_id,
    )

    outcome = run_candidate_pipeline(
        conn, approved=approved, campaign=campaign, candidate=candidate, strategy=strategy,
        artifacts=CandidateArtifacts(
            ex5_path=mq5_path.with_suffix(".ex5"), symbol="EURUSD", period="M15",
            code_sha256="d" * 64, mq5_path=mq5_path,
        ),
        configs=_configs(),
        usage=_SAFE_USAGE, now_fn=lambda: now_utc,
        tick_pin_terminal_dir=Path(approved.path).parent,
        retry_policy=RetryPolicy(max_attempts=1),
    )

    # Branch-specific evidence, not a tautological enum-membership check
    # (mirrors `test_orchestrator_live_e2e.py`'s FIX-9/round-2 pattern):
    # this run entered at `GENERATED` (never already-terminal), so an
    # APPROVED outcome must carry real, persisted OOS evidence, and a
    # non-APPROVED outcome must still record which step it stopped at
    # (plus a failure description, if INCONCLUSIVE).
    if outcome.kind is OutcomeKind.APPROVED:
        assert outcome.oos_backtest_id is not None
        persisted_oos = OOSResultRepository(conn).get(campaign.id)
        assert persisted_oos is not None
        assert persisted_oos.backtest_id == outcome.oos_backtest_id
    else:
        assert outcome.kind in {OutcomeKind.REJECTED_BY_GATE, OutcomeKind.INCONCLUSIVE}
        assert outcome.stopped_at is not None
        if outcome.kind is OutcomeKind.INCONCLUSIVE:
            assert outcome.failure is not None
