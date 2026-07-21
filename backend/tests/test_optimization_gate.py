"""Tests for `rtb.campaign.optimization_gate` (change
`phase-9b-candidate-optimization`, PR2, tasks 2.12-2.19).

Mandatory RED tests: written before `rtb/campaign/optimization_gate.py`
existed. Structural mirror of `test_sensitivity_gate.py`, adapted for
the `BACKTESTED -> OPTIMIZED` edge (and, uniquely, the `OPTIMIZED ->
OPTIMIZED` self-loop): candidate-ownership guard, regenerate-and-compare
evidence guard, aggregate-recompute guard, `conn.in_transaction`
fail-loud guard, standalone `enforce_campaign_limits()` with the gate's
own computed pass count, ONE atomic `with transaction(conn):` write
block (evidence row BEFORE candidate UPDATE, `transition_log` append),
retry-safe, fresh-snapshot concurrent-pass guard, and multi-pass support.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

import pytest

from rtb.campaign.errors import (
    AggregateMismatchError,
    CampaignLimitExceededError,
    CandidateOwnershipError,
    IllegalTransitionError,
    OptimizationEvidenceError,
)
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.optimization_gate import evaluate_optimization_gate
from rtb.campaign.states import CandidateState
from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.optimization.grid import generate_optimization_grid
from rtb.optimization.models import OptimizationPointResult, build_optimization_result
from rtb.optimization.objective import objective_from_config
from rtb.storage import db
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateRepository,
    OptimizationResultRepository,
    TransitionLogRepository,
)

_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 3,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}

_SAFE_USAGE = CampaignUsage(
    candidate_count=1,
    generation=1,
    optimization_passes=0,
    elapsed_runtime_seconds=1.0,
    parameter_count=1,
    complexity_score=1.0,
)

_TRAIN_START = "2020-01-01T00:00:00Z"
_OOS_START = "2020-06-30T00:00:00Z"
_EVAL_FROM = "2020-01-01"
_EVAL_TO = "2020-06-29"

_BASE_PARAMS = {"period": 14.0}


def _config() -> OptimizationConfig:
    return OptimizationConfig(axes=(OptimizationAxis(name="period", step=1.0, n_steps=1),))


def _make_result(
    *, base_params: dict | None = None, config: OptimizationConfig | None = None,
    profits: list[float] | None = None, drawdowns: list[float] | None = None,
):
    """A plausible, CONCLUSIVE `OptimizationResult` fixture built the
    REAL way -- `generate_optimization_grid()` + `build_optimization_
    result()` with the config's own default objective -- 3 points
    (n_steps=1), profits/drawdowns default to a clear, deterministic
    winner at index 2 (offset +1)."""
    base_params = base_params if base_params is not None else _BASE_PARAMS
    config = config if config is not None else _config()
    grid = generate_optimization_grid(base_params, config)
    if profits is None:
        # Deterministic ascending-then-descending profile, big enough
        # margin that the true winner is unambiguous for any grid size.
        profits = [50.0 + 25.0 * index for index in range(len(grid))]
    if drawdowns is None:
        drawdowns = [10.0] * len(grid)
    point_results = tuple(
        OptimizationPointResult(
            index=point.index, offsets=point.offsets, net_profit=profit,
            max_drawdown=drawdown, total_trades=20,
        )
        for point, profit, drawdown in zip(grid, profits, drawdowns, strict=True)
    )
    objective = objective_from_config(config)
    return build_optimization_result(
        base_params, grid, point_results, objective=objective,
        objective_name="net_profit_over_max_drawdown",
    )


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(
    conn: sqlite3.Connection, *, campaign_id: str = "camp_opt",
    train_start_utc: str = _TRAIN_START, oos_start_utc: str = _OOS_START,
):
    return CampaignRepository(conn).create(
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


def _make_candidate_at_backtested(
    conn: sqlite3.Connection, campaign_row_id: int, *,
    candidate_id: str, params_json: str | None = None,
):
    params_json = params_json if params_json is not None else json.dumps(_BASE_PARAMS)
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign_row_id, candidate_id=candidate_id, params_json=params_json,
        generation=1, parameter_count=5, complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
    )
    conn.execute("UPDATE candidates SET state = 'BACKTESTED' WHERE id = ?", (candidate.id,))
    conn.commit()
    return CandidateRepository(conn).get(candidate_id)


class _FailAfterSQLProxy:
    """Duck-typed proxy around a real `sqlite3.Connection` (mirrors
    `test_sensitivity_gate.py`'s helper of the same shape)."""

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


def _evaluate(conn, *, campaign, candidate, result, config=None, usage=_SAFE_USAGE,
              now_utc="2020-06-01T00:00:00Z", **kwargs):
    return evaluate_optimization_gate(
        conn, campaign=campaign, candidate=candidate, result=result,
        config=config if config is not None else _config(),
        evaluation_from_utc=_EVAL_FROM, evaluation_to_utc=_EVAL_TO,
        usage=usage, now_utc=now_utc, **kwargs,
    )


class TestOwnershipGuard:
    def test_mismatched_candidate_campaign_raises_ownership_error_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        owning = _make_campaign(conn, campaign_id="camp_opt_owner")
        other = _make_campaign(conn, campaign_id="camp_opt_other")
        candidate = _make_candidate_at_backtested(conn, owning.id, candidate_id="cand_opt_owner")
        result = _make_result()

        with pytest.raises(CandidateOwnershipError):
            _evaluate(conn, campaign=other, candidate=candidate, result=result)

        assert CandidateRepository(conn).get("cand_opt_owner").state == "BACKTESTED"
        assert OptimizationResultRepository(conn).list_for_candidate(candidate.id) == ()


class TestWindowConfinement:
    def test_window_crossing_oos_boundary_rejected_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_opt_window")
        candidate = _make_candidate_at_backtested(
            conn, campaign.id, candidate_id="cand_opt_window"
        )
        result = _make_result()

        with pytest.raises(OptimizationEvidenceError):
            evaluate_optimization_gate(
                conn, campaign=campaign, candidate=candidate, result=result, config=_config(),
                evaluation_from_utc=_EVAL_FROM, evaluation_to_utc=_OOS_START,
                usage=_SAFE_USAGE, now_utc="2020-06-01T00:00:00Z",
            )

        assert CandidateRepository(conn).get("cand_opt_window").state == "BACKTESTED"
        assert OptimizationResultRepository(conn).list_for_candidate(candidate.id) == ()

    def test_window_within_bounds_succeeds(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_opt_window_ok")
        candidate = _make_candidate_at_backtested(
            conn, campaign.id, candidate_id="cand_opt_window_ok"
        )
        result = _make_result()
        updated = _evaluate(conn, campaign=campaign, candidate=candidate, result=result)
        assert updated.state == CandidateState.OPTIMIZED.value


class TestEvidenceGuardRegenerateAndCompare:
    def test_result_bound_to_different_candidate_params_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_opt_evidence")
        candidate = _make_candidate_at_backtested(
            conn, campaign.id, candidate_id="cand_opt_evidence",
            params_json=json.dumps({"period": 20.0}),
        )
        result = _make_result(base_params={"period": 14.0})  # different from candidate's own

        with pytest.raises(OptimizationEvidenceError):
            _evaluate(conn, campaign=campaign, candidate=candidate, result=result)

        assert CandidateRepository(conn).get("cand_opt_evidence").state == "BACKTESTED"

    def test_result_grid_not_matching_regenerated_grid_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_opt_evidence_grid")
        candidate = _make_candidate_at_backtested(
            conn, campaign.id, candidate_id="cand_opt_evidence_grid"
        )
        # A DIFFERENT config (different n_steps) produces a differently
        # shaped grid than the trusted config the gate regenerates from.
        tampered_config = OptimizationConfig(
            axes=(OptimizationAxis(name="period", step=1.0, n_steps=2),)
        )
        result = _make_result(config=tampered_config)

        with pytest.raises(OptimizationEvidenceError):
            _evaluate(conn, campaign=campaign, candidate=candidate, result=result)

        assert CandidateRepository(conn).get("cand_opt_evidence_grid").state == "BACKTESTED"


class TestAggregateMismatchGuard:
    def test_inflated_self_reported_best_point_rejected(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_opt_aggregate")
        candidate = _make_candidate_at_backtested(
            conn, campaign.id, candidate_id="cand_opt_aggregate"
        )
        result = _make_result()
        # Tamper with the self-reported best score/index after honest
        # aggregation -- the recompute must catch this.
        import dataclasses

        tampered = dataclasses.replace(result, best_score=result.best_score * 100)

        with pytest.raises(AggregateMismatchError):
            _evaluate(conn, campaign=campaign, candidate=candidate, result=tampered)

        assert CandidateRepository(conn).get("cand_opt_aggregate").state == "BACKTESTED"
        assert OptimizationResultRepository(conn).list_for_candidate(candidate.id) == ()


class TestGateAtomicityEvidenceBeforeUpdate:
    def test_failure_after_candidate_update_rolls_back_everything_and_retry_succeeds(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_opt_atomic_1")
        candidate = _make_candidate_at_backtested(
            conn, campaign.id, candidate_id="cand_opt_atomic_1"
        )
        result = _make_result()
        proxy = _FailAfterSQLProxy(conn, fail_after_substring="UPDATE candidates SET state")

        with pytest.raises(RuntimeError, match="simulated failure after"):
            _evaluate(proxy, campaign=campaign, candidate=candidate, result=result)

        assert conn.in_transaction is False
        reloaded = CandidateRepository(conn).get("cand_opt_atomic_1")
        assert reloaded.state == CandidateState.BACKTESTED.value
        assert reloaded.optimization_passes == 0
        assert OptimizationResultRepository(conn).list_for_candidate(candidate.id) == ()
        assert TransitionLogRepository(conn).list_for_campaign(campaign.id) == ()

        updated = _evaluate(
            conn, campaign=campaign, candidate=reloaded, result=result,
            now_utc="2020-06-01T00:00:01Z",
        )
        assert updated.state == CandidateState.OPTIMIZED.value
        assert updated.optimization_passes == 1
        assert len(OptimizationResultRepository(conn).list_for_candidate(candidate.id)) == 1

    def test_failure_inside_result_insert_rolls_back_candidate_too(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_opt_atomic_2")
        candidate = _make_candidate_at_backtested(
            conn, campaign.id, candidate_id="cand_opt_atomic_2"
        )
        result = _make_result()
        proxy = _FailAfterSQLProxy(conn, fail_after_substring="INSERT INTO optimization_results")

        with pytest.raises(RuntimeError, match="simulated failure after"):
            _evaluate(proxy, campaign=campaign, candidate=candidate, result=result)

        assert conn.in_transaction is False
        reloaded = CandidateRepository(conn).get("cand_opt_atomic_2")
        assert reloaded.state == CandidateState.BACKTESTED.value
        assert OptimizationResultRepository(conn).list_for_candidate(candidate.id) == ()

        updated = _evaluate(
            conn, campaign=campaign, candidate=reloaded, result=result,
            now_utc="2020-06-01T00:00:01Z",
        )
        assert updated.state == CandidateState.OPTIMIZED.value


class TestPassLimitGuard:
    def test_pass_at_limit_raises_no_evidence_row_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        limits = {**_LIMITS, "max_optimization_passes": 1}
        campaign = CampaignRepository(conn).create(
            campaign_id="camp_opt_limit", spec_json="{}", limits=limits,
            train_start_utc=_TRAIN_START, train_end_utc=_OOS_START,
            validation_start_utc=_TRAIN_START, validation_end_utc=_OOS_START,
            oos_start_utc=_OOS_START, oos_end_utc="2021-01-01T00:00:00Z",
            created_at_utc="2020-01-01T00:00:00Z",
        )
        candidate = _make_candidate_at_backtested(
            conn, campaign.id, candidate_id="cand_opt_limit"
        )
        result = _make_result()
        first = _evaluate(conn, campaign=campaign, candidate=candidate, result=result)
        assert first.state == CandidateState.OPTIMIZED.value
        assert first.optimization_passes == 1

        # A real second pass re-optimizes around the candidate's NEW
        # (post-pass-1) params -- `evaluate_optimization_gate()` updates
        # `params_json` to the selected best point, so a stale `result`
        # bound to the ORIGINAL params would fail the evidence guard, not
        # this limit guard; regenerate fresh, as a real caller would.
        second_result = _make_result(base_params=json.loads(first.params_json))
        with pytest.raises(CampaignLimitExceededError):
            _evaluate(conn, campaign=campaign, candidate=first, result=second_result)

        reloaded_campaign = CampaignRepository(conn).get("camp_opt_limit")
        assert reloaded_campaign.state == "CAMPAIGN_REJECTED"
        assert len(OptimizationResultRepository(conn).list_for_candidate(candidate.id)) == 1

    def test_passing_write_increments_optimization_passes_by_exactly_one(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_opt_increment")
        candidate = _make_candidate_at_backtested(
            conn, campaign.id, candidate_id="cand_opt_increment"
        )
        result = _make_result()
        updated = _evaluate(conn, campaign=campaign, candidate=candidate, result=result)
        assert updated.optimization_passes == candidate.optimization_passes + 1


class TestFreshSnapshotConcurrentPassGuard:
    def test_stale_optimization_passes_snapshot_rejected_inside_transaction(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_opt_stale")
        candidate = _make_candidate_at_backtested(
            conn, campaign.id, candidate_id="cand_opt_stale"
        )
        result = _make_result()
        # A concurrent pass recorded against the SAME candidate row,
        # advancing optimization_passes, AFTER this test's own `candidate`
        # snapshot was taken.
        _evaluate(conn, campaign=campaign, candidate=candidate, result=result)

        with pytest.raises(IllegalTransitionError):
            _evaluate(conn, campaign=campaign, candidate=candidate, result=result)


class TestSelfLoopSecondPass:
    def test_second_pass_on_already_optimized_candidate_succeeds_via_gate(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_opt_self_loop")
        candidate = _make_candidate_at_backtested(
            conn, campaign.id, candidate_id="cand_opt_self_loop"
        )
        result = _make_result()
        first = _evaluate(conn, campaign=campaign, candidate=candidate, result=result)
        assert first.state == CandidateState.OPTIMIZED.value
        assert first.optimization_passes == 1

        # Pass 2 re-optimizes around the NEW (post-pass-1) params -- a
        # real caller regenerates its grid/result fresh each pass, never
        # reuses a stale one bound to the pre-optimization params.
        second_result = _make_result(base_params=json.loads(first.params_json))
        second = _evaluate(
            conn, campaign=campaign, candidate=first, result=second_result,
            now_utc="2020-06-01T00:00:01Z",
        )
        assert second.state == CandidateState.OPTIMIZED.value
        assert second.optimization_passes == 2

        rows = OptimizationResultRepository(conn).list_for_candidate(candidate.id)
        assert [row.pass_number for row in rows] == [1, 2]
        assert OptimizationResultRepository(conn).latest_passed(candidate.id).pass_number == 2
