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
import math
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from rtb.campaign.errors import (
    AggregateMismatchError,
    CampaignClosedError,
    CampaignLimitExceededError,
    CandidateOwnershipError,
    IllegalTransitionError,
    OptimizationEvidenceError,
)
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.optimization_gate import (
    _base_params_json,
    _best_params_json,
    _grid_points_json,
    evaluate_optimization_gate,
)
from rtb.campaign.states import CandidateState
from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.optimization.grid import generate_optimization_grid
from rtb.optimization.models import (
    OptimizationGridPoint,
    OptimizationPointResult,
    OptimizationResult,
    build_optimization_result,
)
from rtb.optimization.objective import objective_from_config
from rtb.optimization.runner import run_optimization
from rtb.storage import db
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateRepository,
    OptimizationResultRepository,
    TransitionLogRepository,
)
from rtb.tester.report import BacktestMetrics, BacktestReport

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


class _FakeOptTester:
    """Minimal fake `run_backtest_fn`/`parse_report_fn` seam for
    `run_optimization()` -- mirrors `test_optimization_runner.py`'s
    `_FakeTester`."""

    def __init__(self, metrics_sequence: list[BacktestMetrics]) -> None:
        self._metrics_sequence = metrics_sequence
        self.calls = 0

    def run_backtest_fn(self, approved: object, ex5_path: object, **kwargs: object) -> Path:
        self.calls += 1
        return Path(f"C:/fake/report_{self.calls}.htm")

    def parse_report_fn(self, path: Path) -> BacktestReport:
        index = int(path.stem.rsplit("_", 1)[-1]) - 1
        return BacktestReport(metrics=self._metrics_sequence[index], deals=())


class TestFractionalFloatBaseParamsNoReconstruction:
    """Judgment Day FIX-1 (CRITICAL): `base=0.1`, `step=0.7` is NOT
    float-invertible via `point.params[name] - offset*step` -- the
    pre-fix `run_optimization()` reconstructed `base_params` that way and
    could produce a value that failed `evaluate_optimization_gate()`'s
    exact-equality evidence guard on an otherwise HONEST run.
    `run_optimization()` now takes `base_params` as an explicit,
    required keyword-only argument, threaded VERBATIM into
    `OptimizationResult.base_params` -- exercised here through the REAL
    `run_optimization()` + `evaluate_optimization_gate()` pair, not a
    hand-built `OptimizationResult`."""

    def test_fractional_axis_reaches_optimized_with_byte_identical_base_params(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_opt_fractional")
        fractional_params = {"period": 0.1}
        candidate = _make_candidate_at_backtested(
            conn, campaign.id, candidate_id="cand_opt_fractional",
            params_json=json.dumps(fractional_params),
        )
        fractional_config = OptimizationConfig(
            axes=(OptimizationAxis(name="period", step=0.7, n_steps=2),)
        )
        grid = generate_optimization_grid(fractional_params, fractional_config)
        fake = _FakeOptTester(
            [
                BacktestMetrics(
                    total_net_profit=50.0 + 25.0 * i, gross_profit=100.0 + 25.0 * i,
                    gross_loss=-10.0, profit_factor=1.5, expected_payoff=5.0,
                    total_trades=20, max_drawdown=10.0, max_drawdown_percent=5.0,
                )
                for i in range(len(grid))
            ]
        )

        result = run_optimization(
            object(), "C:/fake.ex5", grid, fractional_config,
            base_params=fractional_params,
            symbol="EURUSD", period="H1",
            from_date=date(2020, 1, 1), to_date=date(2020, 6, 30),
            run_backtest_fn=fake.run_backtest_fn, parse_report_fn=fake.parse_report_fn,
        )

        # The runner's own returned result already carries the caller's
        # EXACT base_params -- no float arithmetic reconstruction.
        assert result.base_params == fractional_params

        updated = _evaluate(conn, campaign=campaign, candidate=candidate, result=result,
                             config=fractional_config)

        assert updated.state == CandidateState.OPTIMIZED.value
        row = OptimizationResultRepository(conn).list_for_candidate(candidate.id)[0]
        assert json.loads(row.base_params_json) == fractional_params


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


class TestGateFailsLoudInsideOpenTransaction:
    """Judgment Day FIX-6: `evaluate_optimization_gate()` raises
    `RuntimeError`, fail-loud, before touching anything, if `conn` is
    already inside an open transaction -- mirrors
    `test_montecarlo_gate.py::TestGateFailsLoudInsideOpenTransaction`
    and `rtb.campaign.limits.enforce_campaign_limits()`'s own guard."""

    def test_raises_runtime_error_when_conn_already_in_transaction(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_opt_nested_guard")
        candidate = _make_candidate_at_backtested(
            conn, campaign.id, candidate_id="cand_opt_nested_guard"
        )
        result = _make_result()

        with db.transaction(conn):
            with pytest.raises(RuntimeError, match="must be called OUTSIDE"):
                _evaluate(conn, campaign=campaign, candidate=candidate, result=result)

        # No mutation at all -- the guard fired before touching `conn`.
        reloaded = CandidateRepository(conn).get("cand_opt_nested_guard")
        assert reloaded.state == CandidateState.BACKTESTED.value
        assert OptimizationResultRepository(conn).list_for_candidate(candidate.id) == ()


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


class TestCampaignIdCASHardening:
    """Judgment Day Phase-9 consolidated audit, item 9 (pre-existing,
    LOW, mirrors `rtb.campaign.machine.transition()`'s own hardened
    CAS): a candidate whose REAL, live `campaign_id` differs from the
    supplied `campaign` must never be mutated by the terminal UPDATE,
    even when the CALLER-supplied `candidate` snapshot's own
    `campaign_id` field lies (a forged/stale snapshot that would pass
    the guard-0 pre-check alone)."""

    def test_forged_candidate_snapshot_campaign_id_does_not_bypass_ownership(
        self, conn: sqlite3.Connection
    ) -> None:
        import dataclasses

        owning = _make_campaign(conn, campaign_id="camp_opt_cas_owner")
        other = _make_campaign(conn, campaign_id="camp_opt_cas_other")
        candidate = _make_candidate_at_backtested(conn, owning.id, candidate_id="cand_opt_cas")
        # A forged snapshot claiming ownership by `other` -- the guard-0
        # pre-check (top of `evaluate_optimization_gate()`) only compares
        # THIS caller-supplied field against `campaign.id` and would pass;
        # only the fresh in-transaction re-read (and the UPDATE's own
        # WHERE predicate, as defense-in-depth) catches the real mismatch
        # against the candidate's actual, persisted `campaign_id`.
        forged = dataclasses.replace(candidate, campaign_id=other.id)
        result = _make_result()

        with pytest.raises(CandidateOwnershipError):
            _evaluate(conn, campaign=other, candidate=forged, result=result)

        reloaded = CandidateRepository(conn).get("cand_opt_cas")
        assert reloaded.state == "BACKTESTED"
        assert reloaded.optimization_passes == 0
        assert OptimizationResultRepository(conn).list_for_candidate(candidate.id) == ()


class TestScoresJsonStrictJSON:
    """Judgment Day Phase-9 consolidated audit, item 8 (+ ROUND 2 item
    R3, the sibling `grid_metrics_json` serializer): `result.scores`
    deliberately preserves a non-finite (NaN/inf) score for a
    non-selectable point RAW (design decision, `build_optimization_
    result()`'s own docstring), and `point_results`' own `net_profit`/
    `max_drawdown` are ordinary, never-guaranteed-finite backtest
    metrics -- BOTH persisted columns must still be strict-valid JSON
    (no bare `NaN`/`Infinity` token), mapping any non-finite value to
    `null` instead."""

    def test_non_finite_score_persisted_as_strict_json_null_and_round_trips(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_opt_scores_json")
        candidate = _make_candidate_at_backtested(
            conn, campaign.id, candidate_id="cand_opt_scores_json"
        )
        config = _config()
        grid = generate_optimization_grid(_BASE_PARAMS, config)

        def _mixed_objective(result: OptimizationPointResult) -> float | None:
            # Index 1 reports a NaN score -- excluded from selection but
            # still preserved raw in `result.scores` for the persisted
            # evidence record (mirrors `test_optimization_objective.py`'s
            # own `TestCustomObjectiveNonFiniteScoreNeverSelectable`).
            if result.index == 1:
                return float("nan")
            return float(result.index)

        point_results = tuple(
            OptimizationPointResult(
                index=p.index, offsets=p.offsets,
                # index 0 also carries a non-finite RAW metric (R3):
                # `_mixed_objective` never reads `net_profit`/
                # `max_drawdown`, so this survives straight through to
                # the persisted `grid_metrics_json` unchanged.
                net_profit=100.0, max_drawdown=(float("inf") if p.index == 0 else 10.0),
                total_trades=20,
            )
            for p in grid
        )
        result = build_optimization_result(
            _BASE_PARAMS, grid, point_results, objective=_mixed_objective,
            objective_name="mixed_custom",
        )
        assert math.isnan(result.scores[1])
        assert math.isinf(result.point_results[0].max_drawdown)

        _evaluate(
            conn, campaign=campaign, candidate=candidate, result=result, config=config,
            objective=_mixed_objective,
        )

        row = OptimizationResultRepository(conn).list_for_candidate(candidate.id)[0]
        assert "NaN" not in row.scores_json
        assert "Infinity" not in row.scores_json
        parsed_scores = json.loads(row.scores_json)  # raises if not strict-valid JSON
        assert parsed_scores[1] is None
        assert parsed_scores[0] == result.scores[0]
        assert parsed_scores[2] == result.scores[2]

        assert "NaN" not in row.grid_metrics_json
        assert "Infinity" not in row.grid_metrics_json
        parsed_metrics = json.loads(row.grid_metrics_json)  # raises if not strict-valid JSON
        assert parsed_metrics[0]["max_drawdown"] is None
        assert parsed_metrics[0]["net_profit"] == 100.0
        assert parsed_metrics[1]["max_drawdown"] == 10.0

        # Sibling serializer (R3): `OptimizationResult.to_json()` itself
        # (never called by the gate, but a public API surface) applies
        # the SAME sanitization.
        result_json = result.to_json()
        assert "NaN" not in result_json
        assert "Infinity" not in result_json
        parsed_result = json.loads(result_json)
        assert parsed_result["scores"][1] is None
        assert parsed_result["point_results"][0]["max_drawdown"] is None

    def test_non_finite_best_score_sanitized_in_to_json(self) -> None:
        """Judgment Day Phase-9 consolidated audit ROUND 3, item P2:
        `build_optimization_result()`'s own selection logic guarantees a
        finite `best_score` for any result IT constructs, but
        `OptimizationResult` is a plain public frozen dataclass, directly
        constructible (or `dataclasses.replace()`-able) by any caller --
        a non-finite `best_score` on a directly-constructed/tampered
        instance must still be sanitized to `null` by `to_json()`,
        proving `allow_nan=False` is genuinely unreachable there, not
        merely for the fields this class's OWN construction path already
        keeps finite."""
        import dataclasses

        config = _config()
        grid = generate_optimization_grid(_BASE_PARAMS, config)
        point_results = tuple(
            OptimizationPointResult(
                index=p.index, offsets=p.offsets, net_profit=100.0, max_drawdown=10.0,
                total_trades=20,
            )
            for p in grid
        )
        result = build_optimization_result(
            _BASE_PARAMS, grid, point_results, objective=objective_from_config(config),
            objective_name="net_profit_over_max_drawdown",
        )
        tampered = dataclasses.replace(result, best_score=float("nan"))

        result_json = tampered.to_json()

        assert "NaN" not in result_json
        assert "Infinity" not in result_json
        parsed = json.loads(result_json)  # raises if not strict-valid JSON
        assert parsed["best_score"] is None


class TestParamsAndGridPointsJsonStrictJSON:
    """Judgment Day Phase-9 audit round 2, item CF5: `params`/
    `base_params`/`best_params`/`offsets` dicts carry CALLER-DECLARED
    axis names as keys, never known ahead of time -- the remaining
    un-sanitized serializers (`_base_params_json`/`_grid_points_json`/
    `_best_params_json`, the last one also feeding the LIVE
    `candidates.params_json` column) must sanitize a non-finite value
    inside those dicts to strict-valid JSON `null`, exactly like
    `_scores_json`/`_grid_metrics_json` already do for their own
    fixed-shape fields.

    In the REAL, gate-validated path this is unreachable (`rtb.
    optimization.grid.generate_optimization_grid()` already fails
    closed on a non-finite base value, item 2e, or an overflowed
    generated value, item CF5's own extreme-value check, and the
    gate's own regenerate-and-compare evidence guard would reject any
    caller-supplied `OptimizationResult` whose `grid_points` disagree
    with the honestly-regenerated grid) -- these serializers are
    exercised DIRECTLY here (mirrors `test_sensitivity_gate.py`'s own
    precedent of importing a private `_validate_*` helper for
    white-box coverage), against a manually-constructed
    `OptimizationResult`, proving the sanitize-then-`allow_nan=False`
    discipline holds even for a direct-construction bypass."""

    @staticmethod
    def _tampered_result() -> OptimizationResult:
        tampered_params = {"period": float("nan")}
        grid_points = (
            OptimizationGridPoint(index=0, offsets={"period": 0}, params=tampered_params),
        )
        point_results = (
            OptimizationPointResult(
                index=0, offsets={"period": 0}, net_profit=100.0, max_drawdown=10.0,
                total_trades=20,
            ),
        )
        return OptimizationResult(
            n_points=1,
            base_params=tampered_params,
            grid_points=grid_points,
            point_results=point_results,
            scores=(10.0,),
            best_index=0,
            best_params=tampered_params,
            best_score=10.0,
            objective_name="net_profit_over_max_drawdown",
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

    def test_best_params_json_sanitizes_non_finite_value(self) -> None:
        # `_best_params_json()` is the SAME string persisted as BOTH
        # `optimization_results.best_params_json` AND the LIVE
        # `candidates.params_json` column.
        result_json = _best_params_json(self._tampered_result())
        assert "NaN" not in result_json
        parsed = json.loads(result_json)  # raises if not strict-valid JSON
        assert parsed["period"] is None


class TestClosedCampaignRefusedByTheGateItself:
    """The gate's OWN in-transaction campaign-state guard
    (`optimization_gate.py`, the `SELECT state FROM campaigns` inside
    `with transaction(conn)`), exercised directly.

    It is written at this level deliberately. The guard used to be
    reachable from the driver -- `test_orchestrator_driver.py::
    test_stale_campaign_snapshot_does_not_mask_rejection_before_optimized_step`
    dispatched the whole grid and let the gate refuse at the end. Change
    `orchestrator-campaign-state-preflight` now refuses one layer
    earlier, before the dispatch, which is the point of that change --
    but it also meant nothing in the suite reached this guard any more,
    so deleting it would have left every test green. A guard that no
    test can reach is a guard nobody will notice losing.

    Directly here, with no driver in the way, the coverage no longer
    depends on which layer happens to answer first."""

    def test_a_closed_campaign_is_refused_with_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_opt_closed")
        candidate = _make_candidate_at_backtested(
            conn, campaign.id, candidate_id="cand_opt_closed"
        )
        result = _make_result()
        # Closed AFTER the caller's snapshot was taken -- `campaign` here
        # still says ACTIVE, which is exactly the stale-snapshot case the
        # guard exists for.
        conn.execute(
            "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,)
        )
        conn.commit()

        with pytest.raises(CampaignClosedError, match="no optimization evaluation accepted"):
            _evaluate(conn, campaign=campaign, candidate=candidate, result=result)

        assert CandidateRepository(conn).get("cand_opt_closed").state == "BACKTESTED"
        assert OptimizationResultRepository(conn).list_for_candidate(candidate.id) == ()
