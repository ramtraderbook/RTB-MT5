"""Tests for `rtb.campaign.sensitivity_gate` (change
`campaign-sensitivity`, PR4).

Mandatory RED tests (Phase 12 of the tasks artifact): written before
`rtb/campaign/sensitivity_gate.py` existed. Structural mirror of
`test_walk_forward_gate.py`, adapted for the
`WALK_FORWARD_PASSED -> SENSITIVITY_PASSED | CANDIDATE_REJECTED` edge:
candidate-ownership guard, evidence-binding + window-confinement +
length-mismatch guard, `conn.in_transaction` fail-loud guard, pure
criterion outside transactions, standalone `enforce_campaign_limits()`,
ONE atomic `with transaction(conn):` write block (candidate state,
FAIL-only campaign rejection, `sensitivity_results` evidence row, every
`transition_log` audit append together), retry-safe, and the OOS
write-once lock / migration-002 state-binding triggers entirely
untouched.
"""

from __future__ import annotations

import dataclasses
import json
import math
import sqlite3
from typing import Any

import pytest

from rtb.campaign.errors import (
    AggregateMismatchError,
    CampaignLimitExceededError,
    CandidateOwnershipError,
    IllegalTransitionError,
    SensitivityEvidenceError,
)
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.robustness_config_store import canonical_config_json, canonical_monte_carlo_json
from rtb.campaign.sensitivity_gate import (
    _base_params_json,
    _grid_points_json,
    _validate_sensitivity_aggregates,
    default_sensitivity_criterion,
    evaluate_sensitivity_gate,
    sensitivity_criterion,
    sensitivity_criterion_from_config,
)
from rtb.campaign.states import CandidateState
from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.robustness.config import MonteCarloConfig
from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
from rtb.sensitivity.errors import SensitivityError
from rtb.sensitivity.grid import generate_perturbation_grid
from rtb.sensitivity.models import (
    GridPoint,
    GridPointResult,
    SensitivityResult,
    build_sensitivity_result,
    sensitivity_stage,
)
from rtb.storage import db
from rtb.storage.campaigns import (
    CampaignRepository,
    CampaignRobustnessConfigRepository,
    CandidateBacktestRepository,
    CandidateRepository,
    SensitivityResultRepository,
    TransitionLogRepository,
    WalkForwardResultRepository,
)
from rtb.storage.repositories import BacktestRepository, StrategyRepository
from rtb.walkforward.config import WalkForwardConfig

_LIMITS = {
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

_TRAIN_START = "2020-01-01T00:00:00Z"
_OOS_START = "2020-06-30T00:00:00Z"
_EVAL_FROM = "2020-01-01"
_EVAL_TO = "2020-06-29"

_BASE_PARAMS = {"period": 14}

_SENS_CONFIG = SensitivityConfig(
    perturbations=(ParameterPerturbation(name="period", step=1, n_steps=2),)
)
"""ONE shared `SensitivityConfig` (FIX 2) -- both `_make_result()`'s own
grid generation AND `_evaluate()`'s default `config=` forwarded to
`evaluate_sensitivity_gate()` use this SAME instance, so the gate's new
regenerate-and-compare evidence guard (`generate_perturbation_grid(
candidate_params, config)` compared against `result.grid_points`)
always matches an honestly-built `_make_result()` fixture -- the guard
would otherwise false-reject every test in this file if the two
configs silently drifted apart."""


def _make_result(
    *,
    base_params: dict | None = None,
    profits: list[float] | None = None,
    max_neighbor_profit_degradation: float = 0.5,
    config: SensitivityConfig = _SENS_CONFIG,
) -> SensitivityResult:
    """A plausible `SensitivityResult` fixture -- baseline=100, 4
    neighbors [90, 95, 110, 120] (all robust under the default
    criterion) unless overridden. `max_neighbor_profit_degradation`
    defaults to `0.5` but is overridable (Fix 1 coverage: a campaign
    using a NON-default threshold). `config` defaults to `_SENS_CONFIG`
    -- the SAME config `_evaluate()` forwards to the gate's now-required
    `config=` argument (FIX 2)."""
    base_params = base_params if base_params is not None else _BASE_PARAMS
    grid = generate_perturbation_grid(base_params, config)
    profits = profits if profits is not None else [100.0, 90.0, 95.0, 110.0, 120.0]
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
        base_params,
        grid,
        point_results,
        max_neighbor_profit_degradation=max_neighbor_profit_degradation,
    )


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(
    conn: sqlite3.Connection,
    *,
    campaign_id: str = "camp_sens",
    train_start_utc: str = _TRAIN_START,
    oos_start_utc: str = _OOS_START,
    seed_config: bool = True,
):
    campaign = CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json="{}",
        limits=_LIMITS,
        train_start_utc=train_start_utc,
        train_end_utc=oos_start_utc,
        validation_start_utc=train_start_utc,
        validation_end_utc=oos_start_utc,
        oos_start_utc=oos_start_utc,
        oos_end_utc="2021-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    if seed_config:
        _seed_robustness_config(conn, campaign)
    return campaign


def _seed_robustness_config(conn: sqlite3.Connection, campaign, *, sensitivity_config=_SENS_CONFIG):
    """Seeds `campaign`'s canonical robustness config row (Judgment Day
    round-1 "Residual A" closure) -- every real `evaluate_sensitivity_
    gate()` call in this file passes `config=_SENS_CONFIG` (via
    `_evaluate()`'s own default), so seeding with the SAME `_SENS_CONFIG`
    here makes the gate's new config-binding guard a no-op for every
    EXISTING test in this file -- `TestConfigBindingGuard` below is this
    fix's own dedicated coverage of a genuinely MISMATCHED config.
    `walk_forward_json`/`monte_carlo_json`/`optimization_json` use
    arbitrary but fixed configs -- no test in this file exercises those
    gates' own (separate) config-binding surfaces."""
    CampaignRobustnessConfigRepository(conn).put_once(
        campaign.id,
        walk_forward_json=canonical_config_json(WalkForwardConfig()),
        sensitivity_json=canonical_config_json(sensitivity_config),
        monte_carlo_json=canonical_monte_carlo_json(MonteCarloConfig()),
        optimization_json=canonical_config_json(
            OptimizationConfig(axes=(OptimizationAxis(name="period", step=1),))
        ),
        recorded_at_utc="2020-01-01T00:00:00Z",
    )


def _make_candidate_at_walk_forward_passed(
    conn: sqlite3.Connection,
    campaign_row_id: int,
    *,
    candidate_id: str,
    params_json: str = json.dumps(_BASE_PARAMS),
):
    """Correctly-staged raw staircase (change
    `state-machine-structural-hardening`): force-construct a candidate
    directly AT `WALK_FORWARD_PASSED` -- mirrors
    `test_walk_forward_gate.py`'s
    `_make_candidate_at_out_of_sample_passed()`, one rung further: seed
    the same-campaign `passed=1` `oos_results` row the migration-002
    `candidates_oos_passed_requires_passed_result` trigger requires,
    advance to `OUT_OF_SAMPLE_PASSED`, THEN insert a `passed=1`
    `walk_forward_results` row BEFORE the final UPDATE -- migration
    008's `walk_forward_results_insert_requires_oos_passed_candidate`
    INSERT-origin trigger requires the candidate to be
    `OUT_OF_SAMPLE_PASSED` at insert time, and its
    `candidates_walk_forward_passed_requires_passed_result` UPDATE
    trigger requires that row to already exist before the candidate
    reaches `WALK_FORWARD_PASSED`."""
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign_row_id,
        candidate_id=candidate_id,
        params_json=params_json,
        generation=1,
        parameter_count=5,
        complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
    )
    conn.execute("UPDATE candidates SET state = 'BACKTESTED' WHERE id = ?", (candidate.id,))
    conn.execute(
        "INSERT INTO optimization_results (candidate_id, pass_number, base_params_json, "
        "grid_points_json, grid_metrics_json, scores_json, objective_name, best_index, "
        "best_params_json, best_score, evaluation_from_utc, evaluation_to_utc, passed, "
        "recorded_at_utc) VALUES (?, 1, '{}', '[]', '[]', '[]', "
        "'net_profit_over_max_drawdown', 0, '{}', 1.0, '2020-01-01', '2020-06-30', 1, "
        "'2020-01-01T00:00:00Z')",
        (candidate.id,),
    )
    conn.execute("UPDATE candidates SET state = 'OPTIMIZED' WHERE id = ?", (candidate.id,))
    conn.execute(
        "INSERT INTO oos_results (campaign_id, candidate_id, backtest_id, passed, "
        "metrics_json, recorded_at_utc) VALUES (?, ?, NULL, 1, '{}', '2020-01-01T00:00:00Z')",
        (campaign_row_id, candidate.id),
    )
    conn.execute(
        "UPDATE candidates SET state = 'OUT_OF_SAMPLE_PASSED' WHERE id = ?", (candidate.id,)
    )
    WalkForwardResultRepository(conn).insert(
        candidate_id=candidate.id,
        fold_windows_json="[]",
        fold_metrics_json="[]",
        profitable_fold_fraction=1.0,
        max_fold_profit_share=0.2,
        passed=True,
        recorded_at_utc="2020-01-01T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET state = 'WALK_FORWARD_PASSED' WHERE id = ?", (candidate.id,)
    )
    conn.commit()
    return CandidateRepository(conn).get(candidate_id)


class _FailAfterSQLProxy:
    """Duck-typed proxy around a real `sqlite3.Connection` (mirrors
    `test_walk_forward_gate.py`'s helper of the same shape)."""

    def __init__(self, real_conn: sqlite3.Connection, *, fail_after_substring: str) -> None:
        self._real = real_conn
        self._fail_after_substring = fail_after_substring
        self._triggered = False

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        cursor = self._real.execute(sql, params)
        if not self._triggered and self._fail_after_substring in sql:
            self._triggered = True
            raise RuntimeError(f"simulated failure after: {self._fail_after_substring!r}")
        return cursor

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


def _evaluate(
    conn,
    *,
    campaign,
    candidate,
    result,
    usage=_SAFE_USAGE,
    now_utc="2020-06-01T00:00:00Z",
    max_neighbor_profit_degradation=0.5,
    config=_SENS_CONFIG,
    **kwargs,
):
    """Fix 1: `max_neighbor_profit_degradation` is now a REQUIRED
    keyword-only parameter of `evaluate_sensitivity_gate()` -- this
    helper defaults it to `0.5`, matching `_make_result()`'s own
    default, so every existing call site keeps working unchanged unless
    a test explicitly overrides it. `config` (FIX 2) defaults to the
    SAME `_SENS_CONFIG` `_make_result()` builds its grid from."""
    if not conn.in_transaction:
        result = _persist_result_evidence(conn, candidate, result)
    return evaluate_sensitivity_gate(
        conn,
        campaign=campaign,
        candidate=candidate,
        result=result,
        config=config,
        evaluation_from_utc=_EVAL_FROM,
        evaluation_to_utc=_EVAL_TO,
        usage=usage,
        now_utc=now_utc,
        max_neighbor_profit_degradation=max_neighbor_profit_degradation,
        **kwargs,
    )


def _persist_result_evidence(
    conn,
    candidate,
    result: SensitivityResult,
    *,
    inputs_json_overrides: dict[int, str] | None = None,
) -> SensitivityResult:
    """Attach realistic persisted per-point backtests to a gate fixture."""
    if result.point_results and all(
        point_result.backtest_id is not None for point_result in result.point_results
    ):
        return result
    if len(result.grid_points) != len(result.point_results):
        return result
    indices = [point.index for point in result.grid_points]
    if len(indices) != len(set(indices)):
        return result

    strategy_id = f"sens-fixture-{candidate.id}"
    if conn.execute(
        "SELECT 1 FROM strategies WHERE strategy_id = ? AND version = 1",
        (strategy_id,),
    ).fetchone() is None:
        StrategyRepository(conn).register(
            strategy_id=strategy_id,
            version=1,
            magic_number=900_000 + candidate.id,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2020-01-01T00:00:00Z",
        )

    bound_results = []
    associations = CandidateBacktestRepository(conn)
    backtests = BacktestRepository(conn)
    for point, point_result in zip(result.grid_points, result.point_results, strict=True):
        stage = sensitivity_stage(point.index)
        backtest_id = associations.get(candidate.id, stage)
        if backtest_id is None:
            stored = backtests.create(
                run_hash=f"sens-fixture-{candidate.id}-{point.index}",
                strategy_id=strategy_id,
                strategy_version=1,
                magic_number=900_000 + candidate.id,
                symbol="EURUSD",
                timeframe="H1",
                ingested_at_utc="2020-06-01T00:00:00Z",
                total_net_profit=point_result.net_profit,
                gross_profit=max(point_result.net_profit, 0.0),
                gross_loss=min(point_result.net_profit, 0.0),
                profit_factor=point_result.profit_factor,
                expected_payoff=point_result.expected_payoff,
                total_trades=point_result.total_trades,
                max_drawdown=point_result.max_drawdown,
                max_drawdown_percent=point_result.max_drawdown_percent,
            )
            backtest_id = stored.id
            associations.record(
                candidate_id=candidate.id,
                stage=stage,
                backtest_id=backtest_id,
                recorded_at_utc="2020-06-01T00:00:00Z",
                inputs_json=(inputs_json_overrides or {}).get(
                    point.index,
                    json.dumps(dict(point.params), sort_keys=True, separators=(",", ":")),
                ),
                evaluation_from_utc=_EVAL_FROM,
                evaluation_to_utc=_EVAL_TO,
            )
        bound_results.append(dataclasses.replace(point_result, backtest_id=backtest_id))
    conn.commit()
    return dataclasses.replace(result, point_results=tuple(bound_results))


class TestCriterionTruthTable:
    """Task 12.1: `default_sensitivity_criterion()` truth table --
    INDEPENDENT hand-derived oracle cases, incl. plateau-passes/
    isolated-peak-fails edges (MC lesson: never golden-only)."""

    def test_passes_when_baseline_positive_and_robust_fraction_at_least_default(self) -> None:
        result = _make_result(profits=[100.0, 90.0, 95.0, 110.0, 120.0])
        assert result.baseline_net_profit == 100.0
        assert result.robust_point_fraction == 1.0
        assert default_sensitivity_criterion(result) is True

    def test_fails_when_baseline_not_positive(self) -> None:
        # baseline <= 0 -- fails regardless of how robust the neighbors
        # otherwise look.
        result = _make_result(profits=[0.0, 90.0, 95.0, 110.0, 120.0])
        assert result.baseline_net_profit == 0.0
        assert default_sensitivity_criterion(result) is False

    def test_fails_when_baseline_negative(self) -> None:
        result = _make_result(profits=[-10.0, 90.0, 95.0, 110.0, 120.0])
        assert default_sensitivity_criterion(result) is False

    def test_fails_isolated_peak_only_baseline_profitable(self) -> None:
        # Isolated peak -- baseline profitable, EVERY neighbor a loss.
        # robust_point_fraction = 0/4 = 0.0 < 0.7.
        result = _make_result(profits=[100.0, -10.0, -10.0, -10.0, -10.0])
        assert result.baseline_net_profit == 100.0
        assert result.robust_point_fraction == 0.0
        assert default_sensitivity_criterion(result) is False

    def test_boundary_exactly_at_070_threshold_passes(self) -> None:
        # baseline=100, degradation=0.5 -> threshold=50.0. 3/4 neighbors
        # robust (>=50, profitable): 0.75 >= 0.7 passes.
        result = _make_result(profits=[100.0, 60.0, 60.0, 60.0, -5.0])
        assert result.robust_point_fraction == 0.75
        assert default_sensitivity_criterion(result) is True

    def test_just_below_070_threshold_fails(self) -> None:
        # 2/4 robust = 0.5 < 0.7.
        result = _make_result(profits=[100.0, 60.0, 60.0, -5.0, -5.0])
        assert result.robust_point_fraction == 0.5
        assert default_sensitivity_criterion(result) is False

    def test_plateau_all_neighbors_robust_passes(self) -> None:
        # A "plateau" -- every neighbor stays close to the baseline.
        result = _make_result(profits=[100.0, 95.0, 98.0, 97.0, 99.0])
        assert result.robust_point_fraction == 1.0
        assert default_sensitivity_criterion(result) is True

    def test_boundary_exactly_at_070_ieee754_equality_passes(self) -> None:
        # Reliability WARNING fix: the existing "boundary" test above
        # uses 0.75, never the exact 0.70 value the `>=` comparison
        # actually pivots on -- mutating `default_sensitivity_criterion`'s
        # `>=` to `>` would still pass that test. This fixture builds a
        # 10-neighbor grid (n_steps=5) with EXACTLY 7 robust neighbors:
        # 7/10 == 0.7 in IEEE-754 double precision, matching the SAME
        # literal `0.7` `DEFAULT_MIN_ROBUST_POINT_FRACTION` is defined
        # with byte-for-byte -- so this pins the inclusive `>=` boundary
        # for real.
        from rtb.sensitivity.config import ParameterPerturbation

        config = SensitivityConfig(
            perturbations=(ParameterPerturbation(name="period", step=1, n_steps=5),)
        )
        grid = generate_perturbation_grid(_BASE_PARAMS, config)
        # baseline=100.0 (index 0), degradation=0.5 -> threshold=50.0.
        # 7 neighbors at 60.0 (>0 and >=50.0: robust) + 3 neighbors at
        # 40.0 (<50.0: not robust) = 7/10 neighbors robust.
        profits = [100.0] + [60.0] * 7 + [40.0] * 3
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
        result = build_sensitivity_result(
            _BASE_PARAMS, grid, point_results, max_neighbor_profit_degradation=0.5
        )
        assert result.robust_point_fraction == 7 / 10
        assert result.robust_point_fraction == 0.7  # exact IEEE-754 equality, not merely close
        assert default_sensitivity_criterion(result) is True


class TestCriterionFactory:
    """Task 12.2: `sensitivity_criterion(min_robust_fraction)` and
    `sensitivity_criterion_from_config(config)` factories apply ONLY
    their own configured thresholds, both validate `(0,1]` fail-closed."""

    def test_factory_uses_configured_threshold_not_default(self) -> None:
        result = _make_result(profits=[100.0, 60.0, 60.0, -5.0, -5.0])  # 0.5 fraction
        assert default_sensitivity_criterion(result) is False
        lenient = sensitivity_criterion(min_robust_fraction=0.4)
        assert lenient(result) is True

    def test_factory_still_enforces_positive_baseline(self) -> None:
        result = _make_result(profits=[-10.0, 90.0, 95.0, 110.0, 120.0])
        lenient = sensitivity_criterion(min_robust_fraction=0.1)
        assert lenient(result) is False

    def test_min_robust_fraction_above_one_rejected(self) -> None:
        with pytest.raises(SensitivityError, match="min_robust_fraction"):
            sensitivity_criterion(min_robust_fraction=1.5)

    def test_min_robust_fraction_zero_rejected(self) -> None:
        with pytest.raises(SensitivityError, match="min_robust_fraction"):
            sensitivity_criterion(min_robust_fraction=0.0)

    def test_config_derived_criterion_uses_the_configs_own_threshold(self) -> None:
        from rtb.sensitivity.config import ParameterPerturbation

        strict_config = SensitivityConfig(
            perturbations=(ParameterPerturbation(name="period", step=1, n_steps=1),),
            min_robust_point_fraction=0.95,
        )
        criterion = sensitivity_criterion_from_config(strict_config)
        result = _make_result(profits=[100.0, 60.0, 60.0, -5.0, -5.0])  # 0.5 fraction
        assert criterion(result) is False

    def test_config_derived_criterion_matches_default_for_default_config(self) -> None:
        from rtb.sensitivity.config import ParameterPerturbation

        perturbation = ParameterPerturbation(name="period", step=1, n_steps=1)
        criterion = sensitivity_criterion_from_config(
            SensitivityConfig(perturbations=(perturbation,))
        )
        result = _make_result()
        assert criterion(result) == default_sensitivity_criterion(result)


class TestOwnershipGuard:
    """Task 12.3: candidate.campaign_id != campaign.id -> ownership
    error, no row written."""

    def test_mismatched_candidate_campaign_raises_ownership_error_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        owning_campaign = _make_campaign(conn, campaign_id="camp_sens_owner")
        other_campaign = _make_campaign(conn, campaign_id="camp_sens_other")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, owning_campaign.id, candidate_id="cand_sens_owner_mismatch"
        )
        result = _make_result()

        with pytest.raises(CandidateOwnershipError):
            _evaluate(conn, campaign=other_campaign, candidate=candidate, result=result)

        reloaded = CandidateRepository(conn).get("cand_sens_owner_mismatch")
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False


class TestCampaignIdCASHardening:
    """Judgment Day Phase-9 consolidated audit, item 11 (mirrors item 9's
    identical hardening in `rtb.campaign.optimization_gate`, itself
    mirroring `rtb.campaign.machine.transition()`'s own hardened CAS): a
    candidate whose REAL, live `campaign_id` differs from the supplied
    `campaign` must never be mutated by the terminal UPDATE, even when
    the CALLER-supplied `candidate` snapshot's own `campaign_id` field
    lies (a forged/stale snapshot that would pass the guard-0 pre-check
    alone)."""

    def test_forged_candidate_snapshot_campaign_id_does_not_bypass_ownership(
        self, conn: sqlite3.Connection
    ) -> None:
        owning = _make_campaign(conn, campaign_id="camp_sens_cas_owner")
        other = _make_campaign(conn, campaign_id="camp_sens_cas_other")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, owning.id, candidate_id="cand_sens_cas"
        )
        # A forged snapshot claiming ownership by `other` -- the guard-0
        # pre-check (top of `evaluate_sensitivity_gate()`) only compares
        # THIS caller-supplied field against `campaign.id` and would
        # pass; only the fresh in-transaction re-read (and the UPDATE's
        # own WHERE predicate, as defense-in-depth) catches the real
        # mismatch against the candidate's actual, persisted
        # `campaign_id`.
        forged = dataclasses.replace(candidate, campaign_id=other.id)
        result = _make_result()

        with pytest.raises(CandidateOwnershipError):
            _evaluate(conn, campaign=other, candidate=forged, result=result)

        reloaded = CandidateRepository(conn).get("cand_sens_cas")
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False


class TestFailLoudInsideOpenTransaction:
    """Task 12.4: `conn` already `in_transaction` -> raises immediately
    before any statement."""

    def test_raises_runtime_error_when_conn_already_in_transaction(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_nested_guard")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_nested_guard"
        )
        result = _make_result()

        with db.transaction(conn):
            with pytest.raises(RuntimeError, match="must be called OUTSIDE"):
                _evaluate(conn, campaign=campaign, candidate=candidate, result=result)

        reloaded = CandidateRepository(conn).get("cand_sens_nested_guard")
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None


class TestEvidenceBindingGuard:
    """Task 12.5-12.8: evidence-binding + window-confinement +
    length-mismatch guard rejections, each with NO mutation."""

    def test_base_params_mismatch_rejected_no_mutation(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_params_mismatch")
        candidate = _make_candidate_at_walk_forward_passed(
            conn,
            campaign.id,
            candidate_id="cand_sens_params_mismatch",
            params_json=json.dumps({"period": 99}),
        )
        result = _make_result()  # base_params = {"period": 14}, mismatched

        with pytest.raises(SensitivityEvidenceError):
            _evaluate(conn, campaign=campaign, candidate=candidate, result=result)

        reloaded = CandidateRepository(conn).get("cand_sens_params_mismatch")
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    def test_claimed_metric_tampering_is_rejected_before_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_metric_tamper")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_metric_tamper"
        )
        honest = _persist_result_evidence(conn, candidate, _make_result())
        tampered_points = list(honest.point_results)
        tampered_points[0] = dataclasses.replace(
            tampered_points[0], net_profit=tampered_points[0].net_profit + 1.0
        )
        tampered = dataclasses.replace(honest, point_results=tuple(tampered_points))

        with pytest.raises(SensitivityEvidenceError, match="metrics do not exactly match"):
            _evaluate(conn, campaign=campaign, candidate=candidate, result=tampered)

        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None

    def test_persisted_input_context_tampering_is_rejected_before_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_context_tamper")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_context_tamper"
        )
        honest = _make_result()
        bound = _persist_result_evidence(
            conn,
            candidate,
            honest,
            inputs_json_overrides={0: '{"period":999}'},
        )

        with pytest.raises(SensitivityEvidenceError, match="exact inputs"):
            _evaluate(conn, campaign=campaign, candidate=candidate, result=bound)

        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None

    def test_missing_baseline_point_rejected_no_mutation(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_no_baseline")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_no_baseline"
        )
        # Craft a result with NO baseline point (every grid point has a
        # non-None param_name) -- bypasses build_sensitivity_result() by
        # constructing SensitivityResult directly.
        grid_points = (
            GridPoint(index=0, param_name="period", offset=1, params={"period": 15}),
            GridPoint(index=1, param_name="period", offset=2, params={"period": 16}),
        )
        point_results = (
            GridPointResult(
                index=0, param_name="period", offset=1, net_profit=100.0, profit_factor=1.5,
                expected_payoff=10.0, total_trades=15, max_drawdown=10.0, max_drawdown_percent=1.0,
            ),
            GridPointResult(
                index=1, param_name="period", offset=2, net_profit=90.0, profit_factor=1.5,
                expected_payoff=10.0, total_trades=15, max_drawdown=10.0, max_drawdown_percent=1.0,
            ),
        )
        crafted_result = SensitivityResult(
            n_points=2,
            base_params=_BASE_PARAMS,
            grid_points=grid_points,
            point_results=point_results,
            baseline_net_profit=100.0,
            robust_point_fraction=1.0,
            neighbor_degradation_threshold=0.5,
            worst_point_net_profit=90.0,
        )

        with pytest.raises(SensitivityEvidenceError):
            _evaluate(conn, campaign=campaign, candidate=candidate, result=crafted_result)

        reloaded = CandidateRepository(conn).get("cand_sens_no_baseline")
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    def test_baseline_params_not_equal_to_base_params_rejected_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        """Fix 2(a): grid point 0 has `param_name is None` (looks like a
        baseline) but its OWN `params` do not equal `result.base_params`
        -- a crafted result whose declared `base_params` matches the
        candidate, but whose baseline grid point was actually computed
        around a different value, must still be rejected."""
        campaign = _make_campaign(conn, campaign_id="camp_sens_baseline_mismatch")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_baseline_mismatch"
        )
        grid_points = (
            GridPoint(index=0, param_name=None, offset=0, params={"period": 99}),
            GridPoint(index=1, param_name="period", offset=1, params={"period": 15}),
        )
        point_results = (
            GridPointResult(
                index=0, param_name=None, offset=0, net_profit=100.0, profit_factor=1.5,
                expected_payoff=10.0, total_trades=15, max_drawdown=10.0, max_drawdown_percent=1.0,
            ),
            GridPointResult(
                index=1, param_name="period", offset=1, net_profit=90.0, profit_factor=1.5,
                expected_payoff=10.0, total_trades=15, max_drawdown=10.0, max_drawdown_percent=1.0,
            ),
        )
        crafted_result = SensitivityResult(
            n_points=2,
            base_params=_BASE_PARAMS,  # {"period": 14} -- matches the candidate
            grid_points=grid_points,   # but the baseline POINT's own params don't
            point_results=point_results,
            baseline_net_profit=100.0,
            robust_point_fraction=1.0,
            neighbor_degradation_threshold=0.5,
            worst_point_net_profit=90.0,
        )

        with pytest.raises(SensitivityEvidenceError):
            _evaluate(conn, campaign=campaign, candidate=candidate, result=crafted_result)

        reloaded = CandidateRepository(conn).get("cand_sens_baseline_mismatch")
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    def test_baseline_not_at_index_zero_rejected_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        """Fix 2(a): a real baseline point (`param_name is None`, params
        matching `base_params`) exists SOMEWHERE in `grid_points`, but not
        at index 0 -- must still be rejected (the old `any()` check would
        have accepted this)."""
        campaign = _make_campaign(conn, campaign_id="camp_sens_baseline_not_index0")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_baseline_not_index0"
        )
        grid_points = (
            GridPoint(index=0, param_name="period", offset=1, params={"period": 15}),
            GridPoint(index=1, param_name=None, offset=0, params=_BASE_PARAMS),
        )
        point_results = (
            GridPointResult(
                index=0, param_name="period", offset=1, net_profit=90.0, profit_factor=1.5,
                expected_payoff=10.0, total_trades=15, max_drawdown=10.0, max_drawdown_percent=1.0,
            ),
            GridPointResult(
                index=1, param_name=None, offset=0, net_profit=100.0, profit_factor=1.5,
                expected_payoff=10.0, total_trades=15, max_drawdown=10.0, max_drawdown_percent=1.0,
            ),
        )
        crafted_result = SensitivityResult(
            n_points=2,
            base_params=_BASE_PARAMS,
            grid_points=grid_points,
            point_results=point_results,
            baseline_net_profit=90.0,
            robust_point_fraction=1.0,
            neighbor_degradation_threshold=0.5,
            worst_point_net_profit=90.0,
        )

        with pytest.raises(SensitivityEvidenceError):
            _evaluate(conn, campaign=campaign, candidate=candidate, result=crafted_result)

        reloaded = CandidateRepository(conn).get("cand_sens_baseline_not_index0")
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    def test_non_baseline_point_differing_in_more_than_one_key_rejected_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        """Fix 2(b): a non-baseline grid point whose `params` differ from
        `base_params` in TWO keys (not a genuine single-axis OAT
        perturbation) must be rejected, even though `base_params` itself
        matches the candidate and the baseline is correctly at index 0."""
        campaign = _make_campaign(conn, campaign_id="camp_sens_multi_key_diff")
        base_params = {"period": 14, "lots": 0.1}
        candidate = _make_candidate_at_walk_forward_passed(
            conn,
            campaign.id,
            candidate_id="cand_sens_multi_key_diff",
            params_json=json.dumps(base_params),
        )
        grid_points = (
            GridPoint(index=0, param_name=None, offset=0, params=base_params),
            # Both "period" AND "lots" differ from base_params -- not a
            # genuine one-at-a-time perturbation.
            GridPoint(
            index=1, param_name="period", offset=1,
                params={"period": 15, "lots": 0.2},
            ),
        )
        point_results = (
            GridPointResult(
                index=0,
                param_name=None,
                offset=0,
                net_profit=100.0,
                profit_factor=1.5,
                expected_payoff=10.0,
                total_trades=15,
                max_drawdown=10.0,
                max_drawdown_percent=1.0,
            ),
            GridPointResult(
                index=1,
                param_name="period",
                offset=1,
                net_profit=90.0,
                profit_factor=1.5,
                expected_payoff=10.0,
                total_trades=15,
                max_drawdown=10.0,
                max_drawdown_percent=1.0,
            ),
        )
        crafted_result = SensitivityResult(
            n_points=2,
            base_params=base_params,
            grid_points=grid_points,
            point_results=point_results,
            baseline_net_profit=100.0,
            robust_point_fraction=1.0,
            neighbor_degradation_threshold=0.5,
            worst_point_net_profit=90.0,
        )

        with pytest.raises(SensitivityEvidenceError):
            _evaluate(conn, campaign=campaign, candidate=candidate, result=crafted_result)

        reloaded = CandidateRepository(conn).get("cand_sens_multi_key_diff")
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    def test_non_baseline_point_identical_to_base_accepted_no_false_reject(
        self, conn: sqlite3.Connection
    ) -> None:
        """Round-2 correction: a non-baseline grid point whose perturbed
        value coincidentally rounds back to `base_params` (0 differing
        keys) -- the float-precision edge `generate_perturbation_grid()`
        can produce for an extreme-magnitude base whose ULP exceeds
        `n_steps*step`, e.g. `1e16 + 1.0 == 1e16` -- is a genuine,
        degenerate OAT perturbation, NOT tampering, and must be ACCEPTED
        by the guard instead of raising `SensitivityEvidenceError`.

        FIX 2 update: the grid MUST now be the REAL
        `generate_perturbation_grid()` output (never hand-built) -- the
        gate's new regenerate-and-compare evidence guard rejects any
        grid that does not equal a fresh regenerate from the candidate's
        own params_json plus `_SENS_CONFIG`, so a hand-crafted 2-point
        grid subset would be rejected for that structural reason alone,
        independent of the ULP edge case this test exists to exercise.
        `_SENS_CONFIG`'s `n_steps=2, step=1` at `base=1e16` genuinely
        produces the collapse at offsets -1/+1 (verified: `1e16 + 1.0 ==
        1e16` and `1e16 - 1.0 == 1e16` in float64) while -2/+2 remain
        distinct -- so this real grid still exercises the exact
        degenerate-OAT-point tolerance this test is about."""
        campaign = _make_campaign(conn, campaign_id="camp_sens_zero_key_diff")
        base_params = {"period": 1e16}
        candidate = _make_candidate_at_walk_forward_passed(
            conn,
            campaign.id,
            candidate_id="cand_sens_zero_key_diff",
            params_json=json.dumps(base_params),
        )
        grid_points = generate_perturbation_grid(base_params, _SENS_CONFIG)
        point_results = tuple(
            GridPointResult(
                index=point.index,
                param_name=point.param_name,
                offset=point.offset,
                net_profit=100.0,
                profit_factor=1.5,
                expected_payoff=10.0,
                total_trades=15,
                max_drawdown=10.0,
                max_drawdown_percent=1.0,
            )
            for point in grid_points
        )
        crafted_result = SensitivityResult(
            n_points=len(grid_points),
            base_params=base_params,
            grid_points=grid_points,
            point_results=point_results,
            baseline_net_profit=100.0,
            robust_point_fraction=1.0,
            neighbor_degradation_threshold=0.5,
            worst_point_net_profit=100.0,
        )

        updated = _evaluate(conn, campaign=campaign, candidate=candidate, result=crafted_result)

        assert updated.state == CandidateState.SENSITIVITY_PASSED.value

    def test_non_baseline_point_differing_key_not_matching_param_name_rejected_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        """Round-2 correction (closes re-judge A's SUGGESTION): a
        non-baseline grid point that differs from `base_params` in
        exactly ONE key, but that key is NOT the point's own declared
        `param_name` -- the persisted perturbation label lies about which
        parameter it actually perturbed -- must be rejected."""
        campaign = _make_campaign(conn, campaign_id="camp_sens_param_name_mismatch")
        base_params = {"period": 14, "lots": 0.1}
        candidate = _make_candidate_at_walk_forward_passed(
            conn,
            campaign.id,
            candidate_id="cand_sens_param_name_mismatch",
            params_json=json.dumps(base_params),
        )
        grid_points = (
            GridPoint(index=0, param_name=None, offset=0, params=base_params),
            # Declares param_name="period", but the key that actually
            # differs from base_params is "lots".
            GridPoint(
                index=1,
                param_name="period",
                offset=1,
                params={"period": 14, "lots": 0.2},
            ),
        )
        point_results = (
            GridPointResult(
                index=0,
                param_name=None,
                offset=0,
                net_profit=100.0,
                profit_factor=1.5,
                expected_payoff=10.0,
                total_trades=15,
                max_drawdown=10.0,
                max_drawdown_percent=1.0,
            ),
            GridPointResult(
                index=1,
                param_name="period",
                offset=1,
                net_profit=90.0,
                profit_factor=1.5,
                expected_payoff=10.0,
                total_trades=15,
                max_drawdown=10.0,
                max_drawdown_percent=1.0,
            ),
        )
        crafted_result = SensitivityResult(
            n_points=2,
            base_params=base_params,
            grid_points=grid_points,
            point_results=point_results,
            baseline_net_profit=100.0,
            robust_point_fraction=1.0,
            neighbor_degradation_threshold=0.5,
            worst_point_net_profit=90.0,
        )

        with pytest.raises(SensitivityEvidenceError):
            _evaluate(conn, campaign=campaign, candidate=candidate, result=crafted_result)

        reloaded = CandidateRepository(conn).get("cand_sens_param_name_mismatch")
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    def test_inverted_evaluation_window_rejected_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        """Fix 3: `evaluation_from_utc > evaluation_to_utc` -- an inverted
        window -- must be rejected even though `evaluation_from_utc`
        alone is `>= train_start` and `evaluation_to_utc` alone is
        `< oos_start`."""
        campaign = _make_campaign(conn, campaign_id="camp_sens_inverted_window")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_inverted_window"
        )
        result = _make_result()

        with pytest.raises(SensitivityEvidenceError):
            evaluate_sensitivity_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                config=_SENS_CONFIG,
                evaluation_from_utc=_EVAL_TO,  # swapped: from > to
                evaluation_to_utc=_EVAL_FROM,
                max_neighbor_profit_degradation=0.5,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_sens_inverted_window")
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    def test_window_end_at_oos_start_rejected_no_mutation(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_window_end")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_window_end"
        )
        result = _make_result()

        with pytest.raises(SensitivityEvidenceError):
            evaluate_sensitivity_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                config=_SENS_CONFIG,
                evaluation_from_utc=_EVAL_FROM,
                evaluation_to_utc="2020-06-30",  # == campaign.oos_start_utc's date
                max_neighbor_profit_degradation=0.5,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_sens_window_end")
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    def test_window_start_before_train_start_rejected_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_window_start")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_window_start"
        )
        result = _make_result()

        with pytest.raises(SensitivityEvidenceError):
            evaluate_sensitivity_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                config=_SENS_CONFIG,
                evaluation_from_utc="2019-12-31",  # before train_start_utc
                evaluation_to_utc=_EVAL_TO,
                max_neighbor_profit_degradation=0.5,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_sens_window_start")
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    def test_window_within_bounds_is_accepted(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_window_ok")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_window_ok"
        )
        result = _make_result()

        updated = _evaluate(conn, campaign=campaign, candidate=candidate, result=result)

        assert updated.state == CandidateState.SENSITIVITY_PASSED.value

    def test_grid_points_point_results_length_mismatch_rejected_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_length_mismatch")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_length_mismatch"
        )
        grid_points = (
            GridPoint(index=0, param_name=None, offset=0, params=_BASE_PARAMS),
            GridPoint(index=1, param_name="period", offset=1, params={"period": 15}),
        )
        point_results = (
            GridPointResult(
                index=0,
                param_name=None,
                offset=0,
                net_profit=100.0,
                profit_factor=1.5,
                expected_payoff=10.0,
                total_trades=15,
                max_drawdown=10.0,
                max_drawdown_percent=1.0,
            ),
        )
        crafted_result = SensitivityResult(
            n_points=1,
            base_params=_BASE_PARAMS,
            grid_points=grid_points,
            point_results=point_results,
            baseline_net_profit=100.0,
            robust_point_fraction=1.0,
            neighbor_degradation_threshold=0.5,
            worst_point_net_profit=100.0,
        )

        with pytest.raises(SensitivityEvidenceError):
            _evaluate(conn, campaign=campaign, candidate=candidate, result=crafted_result)

        reloaded = CandidateRepository(conn).get("cand_sens_length_mismatch")
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    def test_malformed_campaign_bound_is_rejected_as_campaign_typed_error(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_malformed_bound")
        # Judgment Day Phase-9 audit round 2, item CF7: `CampaignRepository
        # .create()` now itself rejects a malformed `train_start_utc` at
        # creation time (`InvalidCampaignWindowError`), so this test's own
        # target -- the GATE's own defense-in-depth `parse_utc_date()`
        # guard -- can no longer be reached via `_make_campaign()` alone.
        # Simulate a legacy-malformed row already in the DB (e.g. one
        # persisted before that creation-time guard existed) via a raw
        # UPDATE, bypassing the repository entirely.
        conn.execute(
            "UPDATE campaigns SET train_start_utc = 'not-a-valid-date' WHERE id = ?",
            (campaign.id,),
        )
        conn.commit()
        campaign = CampaignRepository(conn).get(campaign.campaign_id)
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_malformed_bound"
        )
        result = _make_result()

        with pytest.raises(SensitivityEvidenceError):
            _evaluate(conn, campaign=campaign, candidate=candidate, result=result)

        reloaded = CandidateRepository(conn).get("cand_sens_malformed_bound")
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False


class TestConfigBindingGuard:
    """Judgment Day round-1 "Residual A" closure (`rtb.campaign.
    robustness_config_store`): `_validate_sensitivity_evidence()` now
    ALSO binds `config` to the campaign's own persisted canonical
    robustness config. `_make_campaign()` seeds every campaign's
    canonical `sensitivity_json` with `_SENS_CONFIG` -- these tests pass
    a MISMATCHED config or an unseeded campaign directly."""

    def test_mismatched_sensitivity_config_is_rejected(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_config_mismatch")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_config_mismatch"
        )
        # A genuinely DIFFERENT SensitivityConfig -- disagrees with the
        # campaign's own persisted canonical config (a different
        # min_robust_point_fraction, not merely a different perturbation
        # set that would also fail the grid-regeneration guard first).
        mismatched_config = SensitivityConfig(
            perturbations=(ParameterPerturbation(name="period", step=1, n_steps=2),),
            min_robust_point_fraction=0.9,
        )
        result = _make_result(config=mismatched_config)

        with pytest.raises(SensitivityEvidenceError):
            evaluate_sensitivity_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                config=mismatched_config,
                evaluation_from_utc=_EVAL_FROM,
                evaluation_to_utc=_EVAL_TO,
                max_neighbor_profit_degradation=0.5,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_sens_config_mismatch")
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    @pytest.mark.parametrize(
        ("persisted_json", "accepts"),
        [
            (canonical_config_json(_SENS_CONFIG).replace('"n_steps":2', '"n_steps":2.0'), True),
            (canonical_config_json(_SENS_CONFIG).replace('"n_steps":2', '"n_steps":3'), False),
            (
                canonical_config_json(_SENS_CONFIG).replace(
                    '"n_steps":2', '"n_steps":2,"n_steps":2'
                ),
                False,
            ),
        ],
    )
    def test_persisted_config_numeric_equivalence_and_invalid_values(
        self, conn: sqlite3.Connection, persisted_json: str, accepts: bool
    ) -> None:
        campaign = _make_campaign(
            conn, campaign_id=f"camp_sens_config_{accepts}", seed_config=False
        )
        CampaignRobustnessConfigRepository(conn).put_once(
            campaign.id,
            walk_forward_json=canonical_config_json(WalkForwardConfig()),
            sensitivity_json=persisted_json,
            monte_carlo_json=canonical_monte_carlo_json(MonteCarloConfig()),
            optimization_json=canonical_config_json(
                OptimizationConfig(axes=(OptimizationAxis(name="period", step=1),))
            ),
            recorded_at_utc="2020-01-01T00:00:00Z",
        )
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id=f"cand_sens_config_{accepts}"
        )

        if accepts:
            updated = _evaluate(conn, campaign=campaign, candidate=candidate, result=_make_result())
            assert updated.state == CandidateState.SENSITIVITY_PASSED.value
        else:
            with pytest.raises(SensitivityEvidenceError):
                _evaluate(conn, campaign=campaign, candidate=candidate, result=_make_result())
            assert (
                CandidateRepository(conn).get(candidate.candidate_id).state
                == CandidateState.WALK_FORWARD_PASSED.value
            )

    def test_missing_persisted_config_row_is_rejected(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_config_unseeded", seed_config=False)
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_config_unseeded"
        )
        result = _make_result()

        with pytest.raises(SensitivityEvidenceError):
            _evaluate(conn, campaign=campaign, candidate=candidate, result=result)

        reloaded = CandidateRepository(conn).get("cand_sens_config_unseeded")
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None


class _NoSQLProxy:
    """Allow evidence SELECTs but fail if a guard attempts any write."""

    def __init__(self, real_conn: sqlite3.Connection) -> None:
        self._real = real_conn

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        if sql.strip().upper().startswith("SELECT"):
            return self._real.execute(sql, params)
        raise AssertionError(
            f"aggregate-consistency guard executed a write before raising: {sql!r}"
        )

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


class TestAggregateConsistencyGuard:
    """Change `gate-aggregate-trust-hardening`: `_validate_sensitivity_
    aggregates()` recomputes `build_sensitivity_result()` from the
    supplied result's own `base_params`/`grid_points`/`point_results`,
    using the gate's TRUSTED `max_neighbor_profit_degradation` -- never
    the caller's self-reported `neighbor_degradation_threshold` -- and
    rejects with `AggregateMismatchError` on any mismatch, before any
    mutation."""

    def test_honest_result_matches_recompute_and_proceeds_no_false_reject(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_agg_honest")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_agg_honest"
        )
        result = _make_result()

        updated = _evaluate(conn, campaign=campaign, candidate=candidate, result=result)

        assert updated.state == CandidateState.SENSITIVITY_PASSED.value

    def test_hand_set_robust_point_fraction_rejected_before_any_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_agg_fraction")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_agg_fraction"
        )
        honest = _make_result()
        tampered = dataclasses.replace(
            honest, robust_point_fraction=honest.robust_point_fraction - 0.5
        )

        with pytest.raises(AggregateMismatchError):
            _evaluate(conn, campaign=campaign, candidate=candidate, result=tampered)

        reloaded = CandidateRepository(conn).get("cand_sens_agg_fraction")
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    def test_inflated_self_reported_threshold_cannot_buy_a_pass(
        self, conn: sqlite3.Connection
    ) -> None:
        """Genuine `point_results`, self-reported
        `neighbor_degradation_threshold` hand-set to `1.0` while the
        gate's trusted `max_neighbor_profit_degradation` stays at the
        stricter default `0.5` -- the recompute (using the TRUSTED
        value, never `result.neighbor_degradation_threshold`) differs
        from the supplied result -> `AggregateMismatchError`."""
        campaign = _make_campaign(conn, campaign_id="camp_sens_agg_threshold")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_agg_threshold"
        )
        honest = _make_result()
        tampered = dataclasses.replace(honest, neighbor_degradation_threshold=1.0)

        with pytest.raises(AggregateMismatchError):
            _evaluate(conn, campaign=campaign, candidate=candidate, result=tampered)

        reloaded = CandidateRepository(conn).get("cand_sens_agg_threshold")
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None

    # NOTE (deviation from the tasks-artifact list of 6 remaining
    # fields): `base_params` and `grid_points` are deliberately
    # EXCLUDED from this parametrized, full-gate tamper matrix.
    # `build_sensitivity_result()` echoes both straight through to the
    # output (they are INPUT identities the builder never derives or
    # recomputes from anything else -- only their LENGTH correspondence
    # is checked), so a `dataclasses.replace(honest, base_params=...)`
    # tamper is, by construction, always exactly reproduced by the
    # recompute: there is no way for either field to independently
    # disagree with the recompute through THIS guard alone. Any
    # `base_params` mismatch against the candidate's own persisted
    # `params_json`, or any `grid_points`/`point_results` length
    # mismatch, is ALSO checked by the pre-existing
    # `_validate_sensitivity_evidence()` guard (step 0.5), which runs
    # immediately before this one and would raise
    # `SensitivityEvidenceError` first -- see
    # `test_empty_point_results_direct_unit_call_launders_grid_spec_error`
    # below for a direct unit-level exercise of this guard's own
    # length-mismatch/`GridSpecError`-laundering path, bypassing the
    # evidence guard the way task 5.7 in the tasks artifact describes.
    @pytest.mark.parametrize(
        "field, tamper",
        [
            ("n_points", lambda r: r.n_points + 1),
            (
                "point_results",
                lambda r: (
                    (
                        dataclasses.replace(
                            r.point_results[0], net_profit=r.point_results[0].net_profit + 1.0
                        ),
                    )
                    + r.point_results[1:]
                ),
            ),
            ("baseline_net_profit", lambda r: r.baseline_net_profit + 1.0),
            ("worst_point_net_profit", lambda r: r.worst_point_net_profit - 1.0),
        ],
    )
    def test_each_remaining_field_tampered_individually_rejected(
        self, conn: sqlite3.Connection, field: str, tamper
    ) -> None:
        campaign = _make_campaign(conn, campaign_id=f"camp_sens_agg_{field}")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id=f"cand_sens_agg_{field}"
        )
        honest = _make_result()
        tampered = dataclasses.replace(honest, **{field: tamper(honest)})

        with pytest.raises(AggregateMismatchError):
            _evaluate(conn, campaign=campaign, candidate=candidate, result=tampered)

        reloaded = CandidateRepository(conn).get(f"cand_sens_agg_{field}")
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None

    def test_out_of_range_trusted_threshold_fails_closed_before_recompute(
        self, conn: sqlite3.Connection
    ) -> None:
        """Fix 4: an out-of-range TRUSTED `max_neighbor_profit_
        degradation` is a caller/config programming error, not a
        result-aggregate mismatch -- the guard raises a plain
        `ValueError`, never `AggregateMismatchError`."""
        campaign = _make_campaign(conn, campaign_id="camp_sens_agg_bad_threshold")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_agg_bad_threshold"
        )
        result = _make_result()

        for bad_value in (0.0, 1.5):
            with pytest.raises(ValueError):
                _evaluate(
                    conn,
                    campaign=campaign,
                    candidate=candidate,
                    result=result,
                    max_neighbor_profit_degradation=bad_value,
                )

        reloaded = CandidateRepository(conn).get("cand_sens_agg_bad_threshold")
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    def test_guard_runs_before_transaction_without_writes(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_agg_zero_sql")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_agg_zero_sql"
        )
        honest = _make_result()
        tampered = dataclasses.replace(
            honest, robust_point_fraction=honest.robust_point_fraction - 0.5
        )
        tampered = _persist_result_evidence(conn, candidate, tampered)
        proxy = _NoSQLProxy(conn)

        with pytest.raises(AggregateMismatchError):
            _evaluate(proxy, campaign=campaign, candidate=candidate, result=tampered)

    def test_empty_point_results_direct_unit_call_launders_grid_spec_error(
        self, conn: sqlite3.Connection
    ) -> None:
        """Task 5.7: a unit-level call to `_validate_sensitivity_
        aggregates()` with a `SensitivityResult` constructed directly
        (bypassing `build_sensitivity_result()`) with empty
        `grid_points`/`point_results` -- the guard's internal recompute
        raises `GridSpecError`, laundered to `AggregateMismatchError`,
        never leaking `GridSpecError`. Exercised at the unit level
        (not through the full `evaluate_sensitivity_gate()` gate)
        because the pre-existing `_validate_sensitivity_evidence()`
        guard already rejects an empty `grid_points` on its own, before
        this guard would ever run in the full call sequence -- see the
        NOTE above `test_each_remaining_field_tampered_individually_
        rejected` for why `grid_points`/`point_results` structural
        mismatches cannot independently reach this guard through the
        public `evaluate_sensitivity_gate()` entry point."""
        campaign = _make_campaign(conn, campaign_id="camp_sens_agg_empty_points")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_agg_empty_points"
        )
        crafted_result = SensitivityResult(
            n_points=0,
            base_params=_BASE_PARAMS,
            grid_points=(),
            point_results=(),
            baseline_net_profit=0.0,
            robust_point_fraction=0.0,
            neighbor_degradation_threshold=0.5,
            worst_point_net_profit=0.0,
        )

        with pytest.raises(AggregateMismatchError):
            _validate_sensitivity_aggregates(candidate, crafted_result, 0.5)


class TestRequiredTrustedThresholdNoDefault:
    """Fix 1: `max_neighbor_profit_degradation` is a REQUIRED keyword-
    only parameter of `evaluate_sensitivity_gate()`, matching MC's
    required `series`/`config` pattern -- a campaign configuring a
    NON-default `SensitivityConfig.max_neighbor_profit_degradation`
    (e.g. `0.3`) must have that exact value forwarded, or an honest
    result gets false-rejected (recompute would silently use the wrong
    threshold)."""

    def test_non_default_threshold_honest_result_accepted_with_matching_value(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_nondefault_ok")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_nondefault_ok"
        )
        result = _make_result(max_neighbor_profit_degradation=0.3)

        updated = _evaluate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            max_neighbor_profit_degradation=0.3,
        )

        assert updated.state == CandidateState.SENSITIVITY_PASSED.value

    def test_non_default_threshold_rejected_with_mismatching_value(
        self, conn: sqlite3.Connection
    ) -> None:
        """A caller that forgets to forward the campaign's own `0.3` and
        instead passes (or falls back to) a DIFFERENT threshold (e.g.
        the module default `0.5`) recomputes against the WRONG
        threshold -- the honest `0.3`-built result is false-rejected as
        an `AggregateMismatchError`, exactly the bug Fix 1 closes by
        making the caller supply the right value explicitly."""
        campaign = _make_campaign(conn, campaign_id="camp_sens_nondefault_mismatch")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_nondefault_mismatch"
        )
        result = _make_result(max_neighbor_profit_degradation=0.3)

        with pytest.raises(AggregateMismatchError):
            _evaluate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                max_neighbor_profit_degradation=0.5,
            )

        reloaded = CandidateRepository(conn).get("cand_sens_nondefault_mismatch")
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None


class TestGatePass:
    """Task 12.9: candidate in WALK_FORWARD_PASSED, passing grid
    results, no override -> SENSITIVITY_PASSED + sensitivity_results
    row."""

    def test_passing_result_transitions_to_sensitivity_passed(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_pass")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_pass"
        )
        result = _make_result()

        updated = _evaluate(conn, campaign=campaign, candidate=candidate, result=result)

        assert updated.state == CandidateState.SENSITIVITY_PASSED.value
        reloaded = CandidateRepository(conn).get("cand_sens_pass")
        assert reloaded.state == CandidateState.SENSITIVITY_PASSED.value

        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        candidate_logs = [log for log in logs if log.candidate_id == candidate.id]
        assert len(candidate_logs) == 1
        assert candidate_logs[0].from_state == CandidateState.WALK_FORWARD_PASSED.value
        assert candidate_logs[0].to_state == CandidateState.SENSITIVITY_PASSED.value

        row = SensitivityResultRepository(conn).get(candidate.id)
        assert row is not None
        assert row.passed is True
        assert row.robust_point_fraction == result.robust_point_fraction
        assert row.baseline_net_profit == result.baseline_net_profit
        # Fix 5: the evaluation window is persisted, not discarded.
        assert row.evaluation_from_utc == _EVAL_FROM
        assert row.evaluation_to_utc == _EVAL_TO

        reloaded_campaign = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign.state == "ACTIVE"


class TestGateReject:
    """Task 12.10: failing grid results -> CANDIDATE_REJECTED +
    CAMPAIGN_REJECTED, sensitivity_results.passed=0 recorded."""

    def test_failing_result_rejects_candidate_and_campaign(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_reject")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_reject"
        )
        result = _make_result(profits=[100.0, -10.0, -10.0, -10.0, -10.0])  # isolated peak

        updated = _evaluate(conn, campaign=campaign, candidate=candidate, result=result)

        assert updated.state == CandidateState.CANDIDATE_REJECTED.value
        reloaded_candidate = CandidateRepository(conn).get("cand_sens_reject")
        assert reloaded_candidate.state == CandidateState.CANDIDATE_REJECTED.value

        reloaded_campaign = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign.state == "CAMPAIGN_REJECTED"

        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        candidate_logs = [log for log in logs if log.candidate_id == candidate.id]
        campaign_level_logs = [log for log in logs if log.candidate_id is None]
        assert len(candidate_logs) == 1
        assert candidate_logs[0].to_state == CandidateState.CANDIDATE_REJECTED.value
        assert len(campaign_level_logs) == 1
        assert campaign_level_logs[0].to_state == "CAMPAIGN_REJECTED"

        row = SensitivityResultRepository(conn).get(candidate.id)
        assert row is not None
        assert row.passed is False
        assert row.evaluation_from_utc == _EVAL_FROM
        assert row.evaluation_to_utc == _EVAL_TO


class TestGateAtomicity:
    """Task 12.11: mid-write failure after candidate UPDATE +
    transition_log append -> full rollback, candidate stays
    WALK_FORWARD_PASSED, retry succeeds with exactly one evidence row;
    also covers a mid-write failure inside the sensitivity_results
    insert on the PASS path."""

    def test_failure_after_candidate_update_rolls_back_everything_and_retry_succeeds(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_atomic_1")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_atomic_1"
        )
        result = _make_result(profits=[100.0, -10.0, -10.0, -10.0, -10.0])  # would REJECT
        proxy = _FailAfterSQLProxy(conn, fail_after_substring="UPDATE candidates SET state")

        with pytest.raises(RuntimeError, match="simulated failure after"):
            _evaluate(proxy, campaign=campaign, candidate=candidate, result=result)

        assert conn.in_transaction is False
        reloaded_candidate = CandidateRepository(conn).get("cand_sens_atomic_1")
        assert reloaded_candidate.state == CandidateState.WALK_FORWARD_PASSED.value
        reloaded_campaign = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign.state == "ACTIVE"
        assert SensitivityResultRepository(conn).get(candidate.id) is None
        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert len(logs) == 0

        updated = _evaluate(
            conn,
            campaign=campaign,
            candidate=reloaded_candidate,
            result=result,
            now_utc="2020-06-01T00:00:01Z",
        )
        assert updated.state == CandidateState.CANDIDATE_REJECTED.value
        reloaded_after_retry = CandidateRepository(conn).get("cand_sens_atomic_1")
        assert reloaded_after_retry.state == CandidateState.CANDIDATE_REJECTED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is not None
        logs_after_retry = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        candidate_logs = [log for log in logs_after_retry if log.candidate_id == candidate.id]
        assert len(candidate_logs) == 1

    def test_failure_inside_result_insert_rolls_back_candidate_too_on_pass_path(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_atomic_2")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_atomic_2"
        )
        result = _make_result()  # would PASS
        proxy = _FailAfterSQLProxy(conn, fail_after_substring="INSERT INTO sensitivity_results")

        with pytest.raises(RuntimeError, match="simulated failure after"):
            _evaluate(proxy, campaign=campaign, candidate=candidate, result=result)

        assert conn.in_transaction is False
        reloaded_candidate = CandidateRepository(conn).get("cand_sens_atomic_2")
        assert reloaded_candidate.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None
        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert len(logs) == 0

        updated = _evaluate(
            conn,
            campaign=campaign,
            candidate=reloaded_candidate,
            result=result,
            now_utc="2020-06-01T00:00:01Z",
        )
        assert updated.state == CandidateState.SENSITIVITY_PASSED.value


class TestOOSLockAndStateBindingPreserved:
    """Task 12.12: no new states/edges, gate never writes/re-writes
    oos_results."""

    def test_gate_does_not_touch_oos_results(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_oos_lock")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_oos_lock"
        )
        oos_count_before = conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0]
        result = _make_result()

        _evaluate(conn, campaign=campaign, candidate=candidate, result=result)

        oos_count_after = conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0]
        assert oos_count_after == oos_count_before

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE oos_results SET passed = 0 WHERE candidate_id = ?", (candidate.id,)
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM oos_results WHERE candidate_id = ?", (candidate.id,))

    def test_candidate_not_at_walk_forward_passed_is_refused_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_wrong_state")
        candidate = CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand_sens_wrong_state",
            params_json=json.dumps(_BASE_PARAMS),
            generation=1,
            parameter_count=5,
            complexity_score=1.0,
            created_at_utc="2020-01-01T00:00:00Z",
        )
        result = _make_result()

        with pytest.raises(IllegalTransitionError):
            _evaluate(conn, campaign=campaign, candidate=candidate, result=result)

        reloaded = CandidateRepository(conn).get("cand_sens_wrong_state")
        assert reloaded.state == "IDEA"
        assert SensitivityResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False


class TestGateEnforcesCampaignLimits:
    def test_usage_exceeding_a_limit_raises_and_rejects_campaign_candidate_untouched(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_limits_exceeded")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_limits_exceeded"
        )
        result = _make_result()  # would otherwise PASS
        over_limit_usage = CampaignUsage(
            candidate_count=_LIMITS["max_candidates"] + 1,
            generation=1,
            optimization_passes=1,
            elapsed_runtime_seconds=1.0,
            parameter_count=1,
            complexity_score=1.0,
        )

        with pytest.raises(CampaignLimitExceededError):
            _evaluate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                usage=over_limit_usage,
            )

        reloaded_campaign = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign.state == "CAMPAIGN_REJECTED"
        reloaded_candidate = CandidateRepository(conn).get("cand_sens_limits_exceeded")
        assert reloaded_candidate.state == CandidateState.WALK_FORWARD_PASSED.value
        assert SensitivityResultRepository(conn).get(candidate.id) is None
        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert len(logs) == 1
        assert logs[0].candidate_id is None
        assert logs[0].reason == "limit:max_candidates"
        assert conn.in_transaction is False


class TestGridMetricsJsonStrictJSON:
    """Judgment Day Phase-9 audit round 2, item CF2 (sibling of
    `rtb.campaign.optimization_gate`'s own item-8 `_scores_json`
    hardening): `point_results`' own `net_profit`/`profit_factor`/
    `expected_payoff`/`max_drawdown`/`max_drawdown_percent` are
    ordinary, never-guaranteed-finite backtest metrics -- the PERSISTED
    `grid_metrics_json` column must still be strict-valid JSON (no bare
    `NaN`/`Infinity` token), mapping any non-finite value to `null`
    instead."""

    def test_non_finite_metric_persisted_as_strict_json_null_and_round_trips(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_metrics_json")
        candidate = _make_candidate_at_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_metrics_json"
        )
        grid = generate_perturbation_grid(_BASE_PARAMS, _SENS_CONFIG)
        profits = [100.0, 90.0, 95.0, 110.0, 120.0]
        point_results = tuple(
            GridPointResult(
                index=p.index,
                param_name=p.param_name,
                offset=p.offset,
                net_profit=profits[p.index],
                profit_factor=1.5,
                expected_payoff=10.0,
                total_trades=15,
                # index 1 carries a non-finite RAW metric -- survives
                # straight through to the persisted grid_metrics_json
                # unchanged (aggregation only reads net_profit).
                max_drawdown=(float("inf") if p.index == 1 else 100.0),
                max_drawdown_percent=5.0,
            )
            for p in grid
        )
        result = build_sensitivity_result(
            _BASE_PARAMS, grid, point_results, max_neighbor_profit_degradation=0.5
        )
        assert math.isinf(result.point_results[1].max_drawdown)

        _evaluate(conn, campaign=campaign, candidate=candidate, result=result)

        row = SensitivityResultRepository(conn).get(candidate.id)
        assert "NaN" not in row.grid_metrics_json
        assert "Infinity" not in row.grid_metrics_json
        parsed = json.loads(row.grid_metrics_json)  # raises if not strict-valid JSON
        assert parsed[1]["max_drawdown"] is None
        assert parsed[0]["max_drawdown"] == 100.0

        # Sibling serializer: SensitivityResult.to_json() itself (never
        # called by the gate, but a public API surface) applies the SAME
        # sanitization.
        result_json = result.to_json()
        assert "NaN" not in result_json
        assert "Infinity" not in result_json
        parsed_result = json.loads(result_json)
        assert parsed_result["point_results"][1]["max_drawdown"] is None


class TestParamsAndGridPointsJsonStrictJSON:
    """Judgment Day Phase-9 audit round 2, item RC2 (completing item
    CF2's own sanitization -- `_grid_metrics_json` was the only
    serializer hardened at the time): `base_params`/`grid_points`'
    `params` dicts carry CALLER-DECLARED axis names as keys, never
    known ahead of time -- `_base_params_json`/`_grid_points_json` must
    sanitize a non-finite value inside those dicts to strict-valid JSON
    `null`, exactly like `_grid_metrics_json` already does for its own
    fixed-shape fields.

    In the REAL, gate-validated path this is unreachable (the gate's
    own evidence-binding guard would reject a caller-supplied
    `SensitivityResult` whose `base_params`/`grid_points` disagree with
    the honestly-regenerated grid) -- these serializers are exercised
    DIRECTLY here (mirrors `test_optimization_gate.py`'s own
    `TestParamsAndGridPointsJsonStrictJSON` precedent), against a
    manually-constructed `SensitivityResult`."""

    @staticmethod
    def _tampered_result() -> SensitivityResult:
        tampered_params = {"period": float("nan")}
        grid_points = (GridPoint(index=0, param_name=None, offset=0, params=tampered_params),)
        point_results = (
            GridPointResult(
                index=0,
                param_name=None,
                offset=0,
                net_profit=100.0,
                profit_factor=1.5,
                expected_payoff=10.0,
                total_trades=20,
                max_drawdown=10.0,
                max_drawdown_percent=5.0,
            ),
        )
        return SensitivityResult(
            n_points=1,
            base_params=tampered_params,
            grid_points=grid_points,
            point_results=point_results,
            baseline_net_profit=100.0,
            robust_point_fraction=1.0,
            neighbor_degradation_threshold=0.5,
            worst_point_net_profit=100.0,
        )

    def test_base_params_json_sanitizes_non_finite_value(self) -> None:
        result_json = _base_params_json(self._tampered_result())
        assert "NaN" not in result_json
        parsed = json.loads(result_json)  # raises if not strict-valid JSON
        assert parsed["period"] is None

    def test_grid_points_json_sanitizes_non_finite_params_value(self) -> None:
        result_json = _grid_points_json(self._tampered_result())
        assert "NaN" not in result_json
        parsed = json.loads(result_json)  # raises if not strict-valid JSON
        assert parsed[0]["params"]["period"] is None


def _percentage_gate_fixture(conn):
    from rtb.optimization.profile_config import EligibleParameter, PercentAxis
    from rtb.sensitivity.profile_config import PercentageOatConfig

    config = PercentageOatConfig(
        (PercentAxis("period"),), (EligibleParameter("period", "int", 10, 0, 100),),
        "declared-strategy", "declared-revision",
    )
    campaign = _make_campaign(conn, seed_config=False)
    _seed_robustness_config(conn, campaign, sensitivity_config=config)
    candidate = _make_candidate_at_walk_forward_passed(
        conn, campaign.id, candidate_id="percentage-gate-candidate",
    )
    return campaign, candidate, config


def test_percentage_oat_native_gate_accepts_current_selected_center_not_initial_declaration(conn):
    campaign, candidate, config = _percentage_gate_fixture(conn)
    result = _make_result(config=config)
    assert result.base_params["period"] == 14
    assert config.eligible_parameters[0].baseline == 10
    outcome = _evaluate(conn, campaign=campaign, candidate=candidate, result=result, config=config)
    assert outcome.state == "SENSITIVITY_PASSED"
    assert default_sensitivity_criterion(result)


@pytest.mark.parametrize("change", ["stale", "revision", "bounds", "type", "window"])
def test_percentage_oat_native_gate_refuses_substituted_anchor_config_or_window(conn, change):
    campaign, candidate, config = _percentage_gate_fixture(conn)
    result = _make_result(config=config)
    if change == "stale":
        result = _make_result(base_params={"period": 10}, config=config)
    elif change == "revision":
        config = dataclasses.replace(config, strategy_revision="foreign-revision")
    elif change == "bounds":
        config = dataclasses.replace(config, perturbations=(
            dataclasses.replace(config.perturbations[0], max_value=13),
        ))
    elif change == "type":
        result = dataclasses.replace(result, grid_points=tuple(
            dataclasses.replace(point, params={"period": float(point.params["period"])})
            for point in result.grid_points
        ))
        # Bind the original typed inputs, then submit the substituted value representation.
        original = _make_result(config=config)
        original = _persist_result_evidence(conn, candidate, original)
        result = dataclasses.replace(result, point_results=original.point_results)
    elif change == "window":
        result = _persist_result_evidence(conn, candidate, result)
        with pytest.raises(SensitivityEvidenceError):
            evaluate_sensitivity_gate(
                conn, campaign=campaign, candidate=candidate, result=result, config=config,
                evaluation_from_utc="2020-01-02", evaluation_to_utc=_EVAL_TO,
                usage=_SAFE_USAGE, now_utc="2020-06-01T00:00:00Z",
                max_neighbor_profit_degradation=0.5,
            )
        return
    with pytest.raises(SensitivityEvidenceError):
        _evaluate(conn, campaign=campaign, candidate=candidate, result=result, config=config)
