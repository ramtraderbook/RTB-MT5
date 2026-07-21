"""Gated real-terminal end-to-end run for `rtb.orchestrator`
(PR2, change `phase-9a-orchestrator-driver`).

Marked `@pytest.mark.real_terminal` (already registered in
`pyproject.toml` and excluded via `addopts = "-m 'not mt5live and not
real_terminal'"`) -- this test is SKIPPED by default and requires a
real, installed research MT5 terminal plus a genuine, compiled `.ex5`
candidate to run. It is not exercised in this environment; it exists
so a future operator with real terminal access can validate the driver
end-to-end against a live research terminal, mirroring the existing
`test_tester_e2e.py`/`real_terminal` precedent (spec
`research-orchestrator-driver`, requirement "Tested Against Fakes;
Live Run Gated")."""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from rtb.campaign import machine
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.states import CandidateState
from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.optimization.grid import generate_optimization_grid
from rtb.optimization.runner import run_optimization
from rtb.orchestrator.driver import run_candidate_pipeline
from rtb.orchestrator.models import CandidateArtifacts, OutcomeKind, PipelineConfigs, SmokeConfig
from rtb.registry.loader import load_registry
from rtb.robustness.config import MonteCarloConfig
from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
from rtb.storage import db
from rtb.storage.campaigns import CampaignRepository, CandidateRepository, OOSResultRepository
from rtb.storage.repositories import StrategyRepository
from rtb.tester.guard import approve
from rtb.walkforward.config import WalkForwardConfig

_REPO_CONFIG_TERMINALS = Path(__file__).resolve().parents[2] / "config" / "terminals.yaml"


@pytest.mark.real_terminal
def test_run_candidate_pipeline_against_a_real_research_terminal(tmp_path: Path) -> None:
    """One real, unattended, end-to-end `run_candidate_pipeline()` call
    against a genuine research terminal.

    Requires: a real, installed `research`-mode terminal registered in
    `config/terminals.yaml`, and a genuinely compiled `.ex5` candidate
    on disk at a path this test supplies. This test does NOT run in
    default `pytest` collection -- it is excluded via
    `addopts = "-m 'not mt5live and not real_terminal'"` and must be
    invoked explicitly, e.g. `pytest -m real_terminal
    backend/tests/test_orchestrator_live_e2e.py`."""
    registry = load_registry(_REPO_CONFIG_TERMINALS)
    research_terminals = [cfg for cfg in registry if cfg.mode.value == "research"]
    assert research_terminals, "no research-mode terminal registered in config/terminals.yaml"
    terminal = research_terminals[0]
    approved = approve(registry, terminal.id)

    conn: sqlite3.Connection = db.connect(tmp_path / "orchestrator_live_e2e.sqlite3")
    now_utc = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    campaign = CampaignRepository(conn).create(
        campaign_id="camp_live_e2e",
        spec_json="{}",
        limits={
            "max_candidates": 1000,
            "max_generations": 1000,
            "max_optimization_passes": 1000,
            "max_campaign_runtime_seconds": 1_000_000,
            "max_parameter_count": 1000,
            "max_strategy_complexity_score": 1000.0,
        },
        train_start_utc="2023-01-01T00:00:00Z",
        train_end_utc="2023-06-01T00:00:00Z",
        validation_start_utc="2023-06-01T00:00:00Z",
        validation_end_utc="2023-09-01T00:00:00Z",
        oos_start_utc="2023-09-01T00:00:00Z",
        oos_end_utc="2024-01-01T00:00:00Z",
        created_at_utc=now_utc,
    )
    strategy = StrategyRepository(conn).register(
        strategy_id="strat_live_e2e", version=1, magic_number=990001, symbol="EURUSD",
        timeframe="M15", created_at_utc=now_utc,
    )
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign.id, candidate_id="cand_live_e2e", params_json='{"period": 14}',
        generation=1, parameter_count=1, complexity_score=1.0, created_at_utc=now_utc,
        lineage_strategy_id=strategy.strategy_id,
    )
    usage = CampaignUsage(
        candidate_count=1, generation=1, optimization_passes=1, elapsed_runtime_seconds=1.0,
        parameter_count=1, complexity_score=1.0,
    )
    # Generation/compilation/smoke-test truthing is out of this driver's
    # scope (a later change's generation orchestrator) -- bare-stamped
    # here so this stub is genuinely runnable once a real operator
    # supplies a real compiled `.ex5` below.
    for target_state in (
        CandidateState.GENERATED, CandidateState.COMPILED, CandidateState.SMOKE_TEST_PASSED,
    ):
        candidate = machine.transition(
            conn, campaign=campaign, candidate=candidate, target_state=target_state,
            now_utc=now_utc, usage=usage,
        )

    # Real operator supplies a genuinely compiled candidate here -- not
    # a bare placeholder path (this whole test only runs when a real
    # terminal, and the operator's own compiled EA, are present).
    ex5_path = Path("MyCompiledCandidate.ex5")

    outcome = run_candidate_pipeline(
        conn,
        approved=approved,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        artifacts=CandidateArtifacts(
            ex5_path=ex5_path, symbol="EURUSD", period="M15", code_sha256="a" * 64,
        ),
        configs=PipelineConfigs(
            walk_forward=WalkForwardConfig(),
            sensitivity=SensitivityConfig(
                perturbations=(ParameterPerturbation(name="period", step=1, n_steps=2),)
            ),
            monte_carlo=MonteCarloConfig(n_simulations=1000),
            optimization=OptimizationConfig(
                axes=(OptimizationAxis(name="period", step=1, n_steps=1),)
            ),
            smoke=SmokeConfig(window_days=30),
        ),
        usage=usage,
        now_fn=lambda: datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )

    # Branch-specific evidence checks are the real content here (an
    # `outcome.kind in {APPROVED, REJECTED_BY_GATE, INCONCLUSIVE}`
    # membership check on its own would be tautological, since
    # `OutcomeKind` has no other member -- Judgment Day FIX-9/round-2
    # cleanup): an APPROVED outcome MUST carry real, persisted evidence
    # -- a non-null `oos_backtest_id` equal to the candidate's own
    # persisted `oos_results.backtest_id`; a non-APPROVED outcome MUST
    # still record which step it stopped at, since this run entered at
    # `SMOKE_TEST_PASSED` (never already-terminal), so at least one step
    # was dispatched before the REJECTED_BY_GATE/INCONCLUSIVE stop.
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


@pytest.mark.mt5live
def test_run_optimization_against_a_real_research_terminal(tmp_path: Path) -> None:
    """One real, isolated `run_optimization()` call against a genuine
    research terminal (change `phase-9b-candidate-optimization`, task
    2.31) -- the in-sample optimization step's own dedicated live path,
    distinct from the full-chain `real_terminal` test above. Excluded by
    default via `addopts = "-m 'not mt5live and not real_terminal'"`;
    must be invoked explicitly, e.g. `pytest -m mt5live
    backend/tests/test_orchestrator_live_e2e.py`.

    Requires: a real, installed `research`-mode terminal registered in
    `config/terminals.yaml`, and a genuinely compiled `.ex5` candidate on
    disk at the path this test supplies."""
    registry = load_registry(_REPO_CONFIG_TERMINALS)
    research_terminals = [cfg for cfg in registry if cfg.mode.value == "research"]
    assert research_terminals, "no research-mode terminal registered in config/terminals.yaml"
    terminal = research_terminals[0]
    approved = approve(registry, terminal.id)

    base_params = {"period": 14}
    config = OptimizationConfig(axes=(OptimizationAxis(name="period", step=1, n_steps=1),))
    grid = generate_optimization_grid(base_params, config)

    # Real operator supplies a genuinely compiled candidate here -- not a
    # bare placeholder path (this whole test only runs when a real
    # terminal, and the operator's own compiled EA, are present).
    ex5_path = Path("MyCompiledCandidate.ex5")

    result = run_optimization(
        approved,
        ex5_path,
        grid,
        config,
        base_params=base_params,
        symbol="EURUSD",
        period="M15",
        from_date=date(2023, 1, 1),
        to_date=date(2023, 6, 1),
        cwd=tmp_path / "optimization",
    )

    assert result.n_points == len(grid)
    assert result.best_index in range(len(grid))
    assert result.best_params
