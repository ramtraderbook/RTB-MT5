"""Gated real-terminal end-to-end run for `rtb.orchestrator`
(PR2, change `phase-9a-orchestrator-driver`).

Marked `@pytest.mark.real_terminal` (already registered in
`pyproject.toml` and excluded via `addopts = "-m 'not mt5live and not
real_terminal'"`) -- this test is SKIPPED by default and requires a
real, installed research MT5 terminal plus a genuine `.mq5` candidate
source to run. It is not exercised in this environment; it exists so a
future operator with real terminal access can validate the driver
end-to-end against a live research terminal, mirroring the existing
`test_tester_e2e.py`/`real_terminal` precedent (spec
`research-orchestrator-driver`, requirement "Tested Against Fakes;
Live Run Gated").

Judgment Day Phase-9 audit round 2, item CF8 (coverage, this file
itself CANNOT be executed here -- gated real-terminal path -- so this
change is conservative and unexecuted, review the diff carefully):
`test_run_candidate_pipeline_against_a_real_research_terminal()` below
now enters at `GENERATED` (previously bare-stamped past `GENERATED`/
`COMPILED`/`SMOKE_TEST_PASSED` via `machine.transition()`, so it never
actually drove `_step_generated()`/`_step_compiled()` -- the compile +
smoke-test front, change `phase-9-compile-smoke-front`, was entirely
untested by this file), and uses a genuinely in-tree `.mq5` source path
supplied via the `RTB_LIVE_E2E_MQ5_PATH` environment variable (mirrors
`test_tester_e2e.py`'s own `RTB_E2E_MQ5_PATH` / `test_orchestrator_
driver_front.py`'s own `RTB_FRONT_LIVE_MQ5_PATH` precedent) -- SKIPPED,
never a vacuous pass, only when that path is unset or does not exist.
A path that IS set and exists but does NOT resolve under the approved
research terminal's own directory tree is never silently skipped: the
confinement `_step_generated()` itself now enforces (Judgment Day
Phase-9 consolidated audit item 6 -> round 2 items R5/P1/CF6) FAILS the
test instead, by letting the driver's own refusal propagate -- a
placeholder path outside that tree is refused by the driver before
ever reaching MetaEditor, which this test's own real-terminal purpose
requires to actually happen, so an out-of-tree path is this test's
responsibility to avoid supplying, not a condition it tolerates by
skipping)."""

from __future__ import annotations

import os
import sqlite3
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from rtb.campaign import machine
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.states import CandidateState
from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.optimization.errors import NoSelectablePointError
from rtb.optimization.grid import generate_optimization_grid
from rtb.optimization.models import OptimizationPointResult, build_optimization_result
from rtb.optimization.objective import DEFAULT_OBJECTIVE_NAME, objective_from_config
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

_RTB_LIVE_E2E_MQ5_PATH = os.environ.get("RTB_LIVE_E2E_MQ5_PATH")
"""A genuine `.mq5` Expert Advisor source path, supplied by the operator
running this gated test explicitly (Judgment Day Phase-9 audit round 2,
item CF8) -- mirrors `test_tester_e2e.py`'s own `RTB_E2E_MQ5_PATH` /
`test_orchestrator_driver_front.py`'s own `RTB_FRONT_LIVE_MQ5_PATH`
precedent. MUST resolve under the approved research terminal's own
directory tree (`_step_generated()`'s confinement check, item 6 ->
R5/P1/CF6, refuses an out-of-tree source before ever reaching
MetaEditor) -- e.g. a real terminal's own `MQL5/Experts/` subtree."""

_RTB_LIVE_OPTIMIZATION_EX5_PATH = os.environ.get("RTB_LIVE_OPTIMIZATION_EX5_PATH")
"""A genuinely COMPILED `.ex5` candidate path, supplied by the operator
running the gated optimization test explicitly -- the `.ex5` counterpart
to `_RTB_LIVE_E2E_MQ5_PATH` above, and the same opt-in precedent as
`test_tester_e2e.py`'s `RTB_E2E_MQ5_PATH` /
`test_orchestrator_driver_front.py`'s `RTB_FRONT_LIVE_MQ5_PATH`.

MUST resolve under the approved research terminal's own
`MQL5/Experts/` directory: `run_optimization()` reaches
`_relativize_expert()` (`rtb.tester.backtest`), which relativizes
`Expert=` against exactly that directory because MT5 prepends
`Experts\\` itself, and fails closed with `BacktestError` for an
absolute or differently-rooted path.

Before this constant existed the optimization test hardcoded a bare
`Path("MyCompiledCandidate.ex5")` placeholder with NO opt-in gate, so
selecting `-m mt5live` at all made it fail on that path check without
ever reaching a terminal -- a comment claiming "real operator supplies a
genuinely compiled candidate here" sat directly above the placeholder
that made supplying one impossible.

OPERATOR NOTE, and it is NOT "supply something profitable". The EA MUST
declare an input literally named `period`, because that is the axis this
test's grid varies and `write_ea_set_file()` emits the mapping key
unchanged -- MT5 silently ignores a `.set` entry naming an input the EA
does not have. `RtbSmokeTest.ex5` declares no such input, so every grid
point ran with the compiled defaults and produced BYTE-IDENTICAL results
(measured 2026-07-29: 2592 trades, net_profit -1435.62, max_drawdown
1504.31, identical on all three points). That is the real disqualifier,
and it is worse than being unprofitable: a test that passes on three
tied points proves nothing about optimization, because `best_index` is
arbitrary when every point ties.

Profit is deliberately NOT required -- see this test's own body for why
requiring it would make a live test depend on a strategy fitted to one
historical window. `backend/tests/fixtures/mql5/
optimization_axis_probe.mq5` is the in-repo fixture that satisfies the
real requirement; compile it into the terminal's own `MQL5/Experts/` and
point this variable at the resulting `.ex5`."""


@pytest.mark.real_terminal
def test_run_candidate_pipeline_against_a_real_research_terminal(tmp_path: Path) -> None:
    """One real, unattended, end-to-end `run_candidate_pipeline()` call
    against a genuine research terminal -- entering at `GENERATED`, so
    this run genuinely drives the compile + smoke-test front
    (`_step_generated()`/`_step_compiled()`, change `phase-9-compile-
    smoke-front`) through to walk-forward/sensitivity/Monte-Carlo/
    approval, never bare-stamping past those first two edges the way an
    earlier version of this test did (Judgment Day Phase-9 audit round
    2, item CF8).

    Requires: a real, installed `research`-mode terminal registered in
    `config/terminals.yaml`, and a genuine, in-tree `.mq5` source path
    supplied via the `RTB_LIVE_E2E_MQ5_PATH` environment variable (see
    that constant's own docstring) -- SKIPPED, never a vacuous pass,
    when unset or the path does not exist. This test does NOT run in
    default `pytest` collection -- it is excluded via
    `addopts = "-m 'not mt5live and not real_terminal'"` and must be
    invoked explicitly, e.g. `pytest -m real_terminal
    backend/tests/test_orchestrator_live_e2e.py`."""
    if not _RTB_LIVE_E2E_MQ5_PATH:
        pytest.skip(
            "RTB_LIVE_E2E_MQ5_PATH is not set; this genuine end-to-end test "
            "requires a real .mq5 Expert Advisor source path, in-tree under the "
            "approved research terminal's own directory, to compile, smoke-test, "
            "and drive through the full chain against a real terminal."
        )
    mq5_path = Path(_RTB_LIVE_E2E_MQ5_PATH)
    if not mq5_path.exists():
        pytest.skip(f"RTB_LIVE_E2E_MQ5_PATH {mq5_path!r} does not exist.")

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
    # Candidate GENERATION truthing itself is out of this driver's scope
    # (a later change's generation orchestrator) -- IDEA -> GENERATED is
    # still bare-stamped via `machine.transition()` (design's own
    # documented boundary: "IDEA still carries no evidence to
    # input-bind"). Item CF8: `COMPILED`/`SMOKE_TEST_PASSED` are NO
    # LONGER bare-stamped past here -- `run_candidate_pipeline()` itself
    # enters at `GENERATED` below and genuinely drives
    # `_step_generated()` (real MetaEditor compile) and `_step_compiled()`
    # (real smoke-test backtest) through the driver's own dispatch loop.
    candidate = machine.transition(
        conn, campaign=campaign, candidate=candidate, target_state=CandidateState.GENERATED,
        now_utc=now_utc, usage=usage,
    )

    # A genuine, in-tree `.mq5` source, supplied by the operator via
    # `RTB_LIVE_E2E_MQ5_PATH` (item CF8) -- not a bare placeholder path.
    # `ex5_path` is `mq5_path`'s own `.ex5` sibling, exactly as
    # `_step_generated()`'s binding checks require.
    ex5_path = mq5_path.with_suffix(".ex5")

    outcome = run_candidate_pipeline(
        conn,
        approved=approved,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        artifacts=CandidateArtifacts(
            ex5_path=ex5_path, symbol="EURUSD", period="M15", code_sha256="a" * 64,
            mq5_path=mq5_path,
        ),
        configs=PipelineConfigs(
            walk_forward=WalkForwardConfig(),
            sensitivity=SensitivityConfig(
                perturbations=(ParameterPerturbation(name="period", step=1, n_steps=2),)
            ),
            # A fresh campaign must declare a risk policy (T2b); TEST-ONLY values.
            monte_carlo=MonteCarloConfig(n_simulations=1000, risk_policy={
                "version": 1, "max_drawdown_pct": 100.0, "drawdown_percentile": 95,
                "min_profit_p10_pct": -99.0, "ruin_enabled": False,
                "ruin_critical_loss_pct": None, "ruin_max_frequency_pct": None,
            }),
            optimization=OptimizationConfig(
                axes=(OptimizationAxis(name="period", step=1, n_steps=1),)
            ),
            smoke=SmokeConfig(window_days=30),
        ),
        usage=usage,
        now_fn=lambda: datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        tick_pin_terminal_dir=Path(approved.path).parent,
    )

    # Branch-specific evidence checks are the real content here (an
    # `outcome.kind in {APPROVED, REJECTED_BY_GATE, INCONCLUSIVE}`
    # membership check on its own would be tautological, since
    # `OutcomeKind` has no other member -- Judgment Day FIX-9/round-2
    # cleanup): an APPROVED outcome MUST carry real, persisted evidence
    # -- a non-null `oos_backtest_id` equal to the candidate's own
    # persisted `oos_results.backtest_id`; a non-APPROVED outcome MUST
    # still record which step it stopped at -- `stopped_at` is set on
    # every loop iteration before dispatch (item CF8: now potentially as
    # early as `GENERATED` itself, since this run enters there instead
    # of a `SMOKE_TEST_PASSED` bare-stamp), so it is never `None` on any
    # REJECTED_BY_GATE/INCONCLUSIVE stop.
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
    `config/terminals.yaml`, and a genuinely compiled `.ex5` candidate
    supplied via the `RTB_LIVE_OPTIMIZATION_EX5_PATH` environment
    variable (see that constant's own docstring) -- SKIPPED, never a
    vacuous pass and never a spurious failure, when unset or the path
    does not exist.

    WHY THIS INJECTS AN OBJECTIVE INSTEAD OF REQUIRING A PROFITABLE EA.
    This test used to assert `best_index`/`best_params` under the DEFAULT
    objective (`net_profit / max_drawdown`), which excludes every point
    with `net_profit <= 0`. Satisfying that needs an EA that PROFITS over
    one fixed historical window, and the only way to get one is to keep
    adjusting a strategy until that particular window comes out positive.
    The green would then measure the fit, not the optimizer -- and it
    would break whenever the window, symbol, or broker's price history
    changed. Two mechanisms were written and measured before this
    conclusion was drawn, not instead of it (RSI mean reversion and a
    Donchian breakout; both lost on all three points -- the numbers are
    recorded in the fixture's own header).

    The default objective is PURE PYTHON (`rtb.optimization.objective.
    mar_objective()`), needs no terminal, and is already unit-tested
    directly -- including its `net_profit <= 0` exclusion. A live run is
    the ONLY place the following can be established, and none of them
    depend on profit:

      * each grid point's own `.set` file genuinely reached the EA, which
        is proven by the points producing DIFFERENT measurements. The
        previous version of this test asserted nothing of the kind, so it
        would have passed identically against an EA that ignored the axis
        entirely -- which is exactly what `RtbSmokeTest.ex5` did.
      * real MT5 reports parse into per-point results that are attributed
        to the RIGHT grid point (not permuted).
      * selection over those real measurements picks the true argmax.

    So the injected objective is `net_profit` itself, sign-agnostic and
    subject to the same `min_trades_per_point` floor. That keeps
    selection genuinely discriminating -- the best point is the one with
    the highest measured profit, asserted against an independently
    computed argmax below -- while removing the fitted dependency. The
    default objective is still exercised on this same real data, at the
    end, by re-aggregating the identical `point_results` through it: pure
    aggregation, so it costs no second terminal run, and it pins the
    documented refusal path (`NoSelectablePointError`) against genuine
    measurements rather than synthetic ones.

    A genuinely profitable candidate from the research factory satisfies
    every assertion here too, so pointing the env var at one later needs
    no edit to this test."""
    if not _RTB_LIVE_OPTIMIZATION_EX5_PATH:
        pytest.skip(
            "RTB_LIVE_OPTIMIZATION_EX5_PATH is not set; this genuine live test "
            "requires a real, compiled .ex5 candidate path under the approved "
            "research terminal's own MQL5/Experts directory to optimize against "
            "a real terminal."
        )
    ex5_path = Path(_RTB_LIVE_OPTIMIZATION_EX5_PATH)
    if not ex5_path.exists():
        pytest.skip(f"RTB_LIVE_OPTIMIZATION_EX5_PATH {ex5_path!r} does not exist.")

    registry = load_registry(_REPO_CONFIG_TERMINALS)
    research_terminals = [cfg for cfg in registry if cfg.mode.value == "research"]
    assert research_terminals, "no research-mode terminal registered in config/terminals.yaml"
    terminal = research_terminals[0]
    approved = approve(registry, terminal.id)

    base_params = {"period": 14}
    config = OptimizationConfig(axes=(OptimizationAxis(name="period", step=1, n_steps=1),))
    grid = generate_optimization_grid(base_params, config)

    def net_profit_objective(point: OptimizationPointResult) -> float | None:
        """Sign-agnostic selection: the same `min_trades_per_point` floor
        the default objective applies, but no profit filter -- see this
        test's own docstring for why profit is not required here."""
        if point.total_trades < config.min_trades_per_point:
            return None
        return point.net_profit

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
        objective=net_profit_objective,
        objective_name="net_profit_live_probe",
    )

    assert result.n_points == len(grid)
    assert result.best_index in range(len(grid))
    assert result.best_params

    # Every point ran and produced a real, populated measurement.
    assert len(result.point_results) == len(grid)
    assert all(point.total_trades >= config.min_trades_per_point for point in result.point_results)

    # The per-point `.set` files genuinely reached the EA. If the axis
    # were ignored -- an EA with no `period` input, or one renamed -- MT5
    # would run the compiled defaults every time and these measurements
    # would be identical. This is the assertion whose absence let the
    # earlier version of this test pass against an axis-blind EA.
    measurements = {
        (point.total_trades, point.net_profit, point.max_drawdown)
        for point in result.point_results
    }
    assert len(measurements) > 1, (
        f"all {len(grid)} grid points produced identical measurements "
        f"({measurements!r}) -- the EA at {ex5_path} is not responding to the "
        "'period' input, so this run proves nothing about optimization"
    )

    # Per-point results are attributed to the RIGHT grid point, and
    # selection picks the true argmax -- computed here independently of
    # `build_optimization_result()`'s own reduction.
    assert [point.index for point in result.point_results] == list(range(len(grid)))
    assert [dict(point.offsets) for point in result.point_results] == [
        dict(grid_point.offsets) for grid_point in result.grid_points
    ]
    expected_best = max(
        range(len(result.point_results)),
        key=lambda index: result.point_results[index].net_profit,
    )
    assert result.best_index == expected_best
    assert result.best_score == result.point_results[expected_best].net_profit
    assert result.objective_name == "net_profit_live_probe"

    # The DEFAULT objective, re-aggregated over these SAME real
    # measurements. Pure aggregation, so no second terminal run: it pins
    # the default objective's live behaviour either way, rather than
    # assuming which way it falls. With an unprofitable probe every point
    # is excluded and the documented refusal must fire; with a genuinely
    # profitable candidate it must instead select a positive-profit point.
    default_objective = objective_from_config(config)
    profitable = [
        point
        for point in result.point_results
        if default_objective(point) is not None
    ]
    if not profitable:
        with pytest.raises(NoSelectablePointError):
            build_optimization_result(
                base_params,
                result.grid_points,
                result.point_results,
                objective=default_objective,
                objective_name=DEFAULT_OBJECTIVE_NAME,
            )
    else:
        default_result = build_optimization_result(
            base_params,
            result.grid_points,
            result.point_results,
            objective=default_objective,
            objective_name=DEFAULT_OBJECTIVE_NAME,
        )
        assert default_result.point_results[default_result.best_index].net_profit > 0
