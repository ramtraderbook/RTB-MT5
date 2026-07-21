"""Tests for `rtb.campaign.montecarlo_gate` (Phase 5 PR2, change
`phase-5-monte-carlo-robustness`; signature and aggregate-consistency
guard hardened by change `gate-aggregate-trust-hardening`).

Mandatory RED tests (Phase 6 of the tasks artifact, plus the user's
explicit PR2 launch instructions): written before
`rtb/campaign/montecarlo_gate.py` existed. At that point every test in
this file failed at collection
(`ModuleNotFoundError: No module named 'rtb.campaign.montecarlo_gate'`).
They now pass against the implementation. See this change's
`apply-progress` Engram artifact for the exact captured RED output.

Covers spec `campaign-state-machine` delta, requirement "Monte Carlo
Gate Applies a Configurable Pass Criterion" -- the gate drives the
`SENSITIVITY_PASSED -> MONTE_CARLO_PASSED | CANDIDATE_REJECTED` edge
directly (Judgment Day atomicity fix: no longer via
`rtb.campaign.machine.transition()`, which would force the write into
two separate SQLite transactions); no new states/edges; OOS write-once
lock and structural state-binding triggers from Phase 4/4b are entirely
untouched; the WHOLE write sequence -- candidate state, the FAIL-only
campaign rejection, the `monte_carlo_results` evidence row, and every
`transition_log` audit append -- is ONE atomic `with transaction(conn):`
block, so a mid-write failure rolls back all of it together and the
gate is safely retryable afterward; the gate fails loud (RuntimeError)
if invoked while `conn` is already inside an open transaction,
mirroring `rtb.campaign.limits.enforce_campaign_limits()`'s own guard.

Change `gate-aggregate-trust-hardening` (PR3) additionally REQUIRES
`series`/`config` on every `evaluate_monte_carlo_gate()` call --
`_validate_monte_carlo_aggregates()` re-runs `run_monte_carlo(series,
config)` and rejects with `AggregateMismatchError` if the caller-
supplied `MonteCarloResult` does not match the re-run exactly. Every
`_make_result()` fixture in this file is therefore GENUINE
`run_monte_carlo()` output (never hand-built) -- see
`TestAggregateConsistencyGuard` for the guard's own dedicated coverage,
and `_series()`/`_config()` below for the shared honest fixture inputs
every other test class in this file also threads through.
"""

from __future__ import annotations

import dataclasses
import sqlite3
from typing import Any

import pytest

from rtb.campaign.errors import (
    AggregateMismatchError,
    CampaignLimitExceededError,
    CandidateOwnershipError,
    IllegalTransitionError,
)
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.montecarlo_gate import (
    default_monte_carlo_criterion,
    evaluate_monte_carlo_gate,
    monte_carlo_criterion_with_ruin_ceiling,
)
from rtb.campaign.states import CandidateState
from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.engine import run_monte_carlo
from rtb.robustness.input import PnLSeries
from rtb.robustness.models import MonteCarloResult
from rtb.storage import db
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateRepository,
    MonteCarloResultRepository,
    SensitivityResultRepository,
    TransitionLogRepository,
    WalkForwardResultRepository,
)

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


def _series() -> PnLSeries:
    """30 paired-trade net P&L values (15 losses of -100.0, 15 gains of
    90.0), deterministic and reused by every test in this file -- so
    every genuine `run_monte_carlo()` re-run inside the gate's own
    aggregate-consistency guard is byte-identical to this fixture's own
    honest computation."""
    return PnLSeries(net_pnl=tuple([-100.0] * 15 + [90.0] * 15), starting_balance=10000.0)


def _config(**overrides: Any) -> MonteCarloConfig:
    """A `MonteCarloConfig` with a FIXED explicit `seed` (a literal is
    sufficient for deterministic replay across every test in this file
    -- no need to derive one via `rtb.robustness.input.derive_seed()`)
    and `ruin_threshold_pct=90.0` (rather than the engine's `50.0`
    default) so `_series()`'s genuine `run_monte_carlo()` output has a
    non-trivial, non-zero `risk_of_ruin` -- needed by
    `TestGateReject`'s ruin-ceiling tests, which must exercise a real
    `risk_of_ruin > 0` to prove the ceiling criterion actually rejects
    something the default criterion would pass."""
    params: dict[str, Any] = {
        "n_simulations": 500,
        "seed": 20260720,
        "ruin_threshold_pct": 90.0,
    }
    params.update(overrides)
    return MonteCarloConfig(**params)


def _make_result(
    *, series: PnLSeries | None = None, config: MonteCarloConfig | None = None
) -> MonteCarloResult:
    """The HONEST `MonteCarloResult` fixture -- genuine
    `run_monte_carlo(series, config)` output, never hand-built (change
    `gate-aggregate-trust-hardening`: the gate's own aggregate-
    consistency guard now re-runs the engine and rejects any hand-built
    result that disagrees with it)."""
    return run_monte_carlo(series if series is not None else _series(), config or _config())


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str = "camp_mc"):
    return CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json="{}",
        limits=_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )


def _make_candidate_at_sensitivity_passed(
    conn: sqlite3.Connection, campaign_row_id: int, *, candidate_id: str
):
    """Correctly-staged raw staircase (change
    `state-machine-structural-hardening`): force-construct a candidate
    directly AT `SENSITIVITY_PASSED` -- mirrors
    `test_campaign_machine.py`'s `_make_candidate` helper: insert at the
    legitimate `IDEA` state, force `OPTIMIZED`, seed the same-campaign
    `passed=1` `oos_results` row the migration-002
    `candidates_oos_passed_requires_passed_result` trigger requires for
    every post-OOS state, advance to `OUT_OF_SAMPLE_PASSED`, insert a
    `passed=1` `walk_forward_results` row and advance to
    `WALK_FORWARD_PASSED`, THEN insert a `passed=1` `sensitivity_
    results` row BEFORE the final UPDATE to `SENSITIVITY_PASSED` --
    migration 008's INSERT-origin triggers on `walk_forward_results`/
    `sensitivity_results` require the candidate to be in each table's
    own exact prior state at insert time, and the matching
    evidence-required UPDATE triggers require each row to already exist
    before the candidate reaches its PASSED state."""
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign_row_id,
        candidate_id=candidate_id,
        params_json="{}",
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
    SensitivityResultRepository(conn).insert(
        candidate_id=candidate.id,
        base_params_json="{}",
        grid_points_json="[]",
        grid_metrics_json="[]",
        robust_point_fraction=1.0,
        baseline_net_profit=10.0,
        evaluation_from_utc="2020-01-01",
        evaluation_to_utc="2020-05-31",
        passed=True,
        recorded_at_utc="2020-01-01T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET state = 'SENSITIVITY_PASSED' WHERE id = ?", (candidate.id,)
    )
    conn.commit()
    return CandidateRepository(conn).get(candidate_id)


class _FailAfterSQLProxy:
    """Duck-typed proxy around a real `sqlite3.Connection` (mirrors
    `test_storage_transaction_atomicity.py`'s helper of the same shape).
    After the first `execute()` call whose SQL text contains
    `fail_after_substring` (that statement is allowed to run for real
    first), raises `RuntimeError` -- simulating a crash immediately after
    that statement lands, before the caller's next statement runs."""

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


class _NoSQLProxy:
    """Duck-typed proxy that raises `AssertionError` on the FIRST
    `execute()` call -- proves a guard raises before ANY SQL statement
    runs against `conn` (mirrors `test_walk_forward_gate.py`'s helper
    of the same shape)."""

    def __init__(self, real_conn: sqlite3.Connection) -> None:
        self._real = real_conn

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        raise AssertionError(
            f"aggregate-consistency guard executed SQL before raising: {sql!r}"
        )

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


class TestGatePass:
    """Task 6.1: real max-DD <= MC p90, no override -> transition() to
    MONTE_CARLO_PASSED, atomic, audit row."""

    def test_real_dd_within_p90_passes_to_monte_carlo_passed(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn)
        candidate = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_pass"
        )
        result = _make_result()

        updated = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            real_max_drawdown=result.dd_p90 - 1.0,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert updated.state == CandidateState.MONTE_CARLO_PASSED.value
        reloaded = CandidateRepository(conn).get("cand_pass")
        assert reloaded.state == CandidateState.MONTE_CARLO_PASSED.value

        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        candidate_logs = [log for log in logs if log.candidate_id == candidate.id]
        assert len(candidate_logs) == 1
        assert candidate_logs[0].from_state == CandidateState.SENSITIVITY_PASSED.value
        assert candidate_logs[0].to_state == CandidateState.MONTE_CARLO_PASSED.value

        mc_row = MonteCarloResultRepository(conn).get(candidate.id)
        assert mc_row is not None
        assert mc_row.passed is True
        assert mc_row.real_max_drawdown == result.dd_p90 - 1.0

        # Campaign untouched -- only a candidate-level pass, no campaign
        # side effect (spec: only post-OOS FAILURES reject the campaign).
        reloaded_campaign = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign.state == "ACTIVE"

    def test_real_dd_exactly_at_p90_boundary_passes(self, conn: sqlite3.Connection) -> None:
        """Boundary: `<=`, not `<` -- exactly at p90 still passes."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_boundary")
        candidate = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_boundary"
        )
        result = _make_result()

        updated = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            real_max_drawdown=result.dd_p90,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert updated.state == CandidateState.MONTE_CARLO_PASSED.value


class TestGateReject:
    """Task 6.2: real max-DD > MC p90 -> CANDIDATE_REJECTED +
    CAMPAIGN_REJECTED, atomic + audit row (spec `campaign-state-machine`
    delta, "Post-OOS-Touch Failures Reject the Campaign")."""

    def test_real_dd_exceeds_p90_rejects_candidate_and_campaign(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_mc_reject")
        candidate = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_reject"
        )
        result = _make_result()

        updated = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            real_max_drawdown=result.dd_p90 + 1.0,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert updated.state == CandidateState.CANDIDATE_REJECTED.value
        reloaded_candidate = CandidateRepository(conn).get("cand_reject")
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

        mc_row = MonteCarloResultRepository(conn).get(candidate.id)
        assert mc_row is not None
        assert mc_row.passed is False
        assert mc_row.real_max_drawdown == result.dd_p90 + 1.0

    def test_ruin_ceiling_exceeded_rejects_when_configured(self, conn: sqlite3.Connection) -> None:
        """Task 6.3: optional configured risk-of-ruin ceiling exceeded ->
        CANDIDATE_REJECTED -- off unless configured (the default
        criterion never looks at `risk_of_ruin` at all). `_config()`'s
        `ruin_threshold_pct=90.0` gives `_series()`'s genuine
        `run_monte_carlo()` output a non-trivial `risk_of_ruin > 0`; the
        configured ceiling here is set BELOW that genuine value."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_ruin")
        candidate = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_ruin"
        )
        # Real max-DD is comfortably WITHIN dd_p90 -- would PASS under the
        # default criterion -- but risk_of_ruin exceeds the configured
        # ceiling, so the ruin-aware criterion must still reject.
        result = _make_result()
        assert result.risk_of_ruin > 0.0
        ceiling = result.risk_of_ruin / 2.0

        updated = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            real_max_drawdown=result.dd_p90 - 1.0,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
            criterion=monte_carlo_criterion_with_ruin_ceiling(ceiling),
        )

        assert updated.state == CandidateState.CANDIDATE_REJECTED.value

    def test_ruin_ceiling_off_by_default_same_result_passes_under_default_criterion(
        self, conn: sqlite3.Connection
    ) -> None:
        """The exact same `result`/`real_max_drawdown` pair that the ruin
        ceiling rejects above PASSES under the default criterion -- proves
        the ceiling is OFF unless the caller explicitly opts in."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_ruin_off")
        candidate = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_ruin_off"
        )
        result = _make_result()

        updated = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            real_max_drawdown=result.dd_p90 - 1.0,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert updated.state == CandidateState.MONTE_CARLO_PASSED.value


class TestGateDeterministic:
    """Task 6.4: same inputs evaluated twice -> identical outcome
    (pure, deterministic, per-campaign-configurable criterion)."""

    def test_default_criterion_is_pure_and_repeatable(self) -> None:
        result = _make_result()
        outcomes = {default_monte_carlo_criterion(result, result.dd_p90 - 200.0) for _ in range(5)}
        assert outcomes == {True}
        outcomes_fail = {
            default_monte_carlo_criterion(result, result.dd_p90 + 200.0) for _ in range(5)
        }
        assert outcomes_fail == {False}

    def test_ruin_criterion_is_pure_and_repeatable(self) -> None:
        result = _make_result()
        assert result.risk_of_ruin > 0.0
        criterion = monte_carlo_criterion_with_ruin_ceiling(result.risk_of_ruin * 2.0)
        outcomes = {criterion(result, result.dd_p90 - 200.0) for _ in range(5)}
        assert outcomes == {True}

    def test_two_campaigns_different_criteria_same_result_diverge_independently(
        self, conn: sqlite3.Connection
    ) -> None:
        """Two campaigns configure different criteria; the SAME
        `MonteCarloResult`/`real_max_drawdown` pair yields a DIFFERENT
        outcome for each, and each evaluation is independently
        deterministic."""
        campaign_default = _make_campaign(conn, campaign_id="camp_mc_det_default")
        candidate_default = _make_candidate_at_sensitivity_passed(
            conn, campaign_default.id, candidate_id="cand_det_default"
        )
        campaign_strict = _make_campaign(conn, campaign_id="camp_mc_det_strict")
        candidate_strict = _make_candidate_at_sensitivity_passed(
            conn, campaign_strict.id, candidate_id="cand_det_strict"
        )
        result = _make_result()
        assert result.risk_of_ruin > 0.0
        strict_ceiling = result.risk_of_ruin / 2.0

        outcome_default = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign_default,
            candidate=candidate_default,
            result=result,
            real_max_drawdown=result.dd_p90 - 1.0,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )
        outcome_strict = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign_strict,
            candidate=candidate_strict,
            result=result,
            real_max_drawdown=result.dd_p90 - 1.0,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
            criterion=monte_carlo_criterion_with_ruin_ceiling(strict_ceiling),
        )

        assert outcome_default.state == CandidateState.MONTE_CARLO_PASSED.value
        assert outcome_strict.state == CandidateState.CANDIDATE_REJECTED.value


class TestOOSLockAndStateBindingPreserved:
    """Task 6.5: the gate introduces no new states/edges; write-once
    `oos_results` immutability and the migration-002/003 structural
    triggers are entirely unaffected -- the gate's candidate-state
    `UPDATE` is a plain `UPDATE candidates SET state = ?`, so migration
    002's `candidates_oos_passed_requires_passed_result` BEFORE UPDATE
    trigger still gates entry into `MONTE_CARLO_PASSED` exactly as it
    would if `rtb.campaign.machine.transition()` had issued the same
    UPDATE."""

    def test_gate_reuses_transition_and_does_not_touch_oos_results(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_mc_oos_lock")
        candidate = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_oos_lock"
        )
        oos_count_before = conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0]
        result = _make_result()

        evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            real_max_drawdown=result.dd_p90 - 1.0,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )

        oos_count_after = conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0]
        assert oos_count_after == oos_count_before

        # The write-once triggers still hold -- a raw UPDATE/DELETE of the
        # existing oos_results row is still refused after the gate ran.
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE oos_results SET passed = 0 WHERE candidate_id = ?", (candidate.id,)
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM oos_results WHERE candidate_id = ?", (candidate.id,))

    def test_candidate_without_passing_oos_row_cannot_reach_monte_carlo_passed(
        self, conn: sqlite3.Connection
    ) -> None:
        """Invariant: migration 002's
        `candidates_oos_passed_requires_passed_result` trigger fires on
        the raw `UPDATE candidates SET state = 'MONTE_CARLO_PASSED'`
        regardless of caller -- the exact statement shape the gate itself
        issues -- so a candidate with no same-campaign `passed = 1`
        `oos_results` row can never reach `MONTE_CARLO_PASSED`, whether
        through the gate or any other raw SQL. (A candidate cannot even
        legitimately reach `SENSITIVITY_PASSED` without that row already
        existing -- this same trigger also gates every other post-OOS
        state -- so this is the trigger firing at the earliest point a
        test can construct: straight from a fresh, OOS-untouched
        candidate.)"""
        campaign = _make_campaign(conn, campaign_id="camp_mc_no_oos_row")
        candidate = CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand_no_oos_row",
            params_json="{}",
            generation=1,
            parameter_count=5,
            complexity_score=1.0,
            created_at_utc="2020-01-01T00:00:00Z",
        )

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET state = 'MONTE_CARLO_PASSED' WHERE id = ?",
                (candidate.id,),
            )

    def test_candidate_not_at_sensitivity_passed_is_refused_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        """No new edge is introduced: a candidate NOT at
        `SENSITIVITY_PASSED` (e.g. still `IDEA`) is refused BEFORE any
        write -- the gate does not let a caller reach `MONTE_CARLO_PASSED`
        or `CANDIDATE_REJECTED` from any other source via this path."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_wrong_state")
        candidate = CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand_wrong_state",
            params_json="{}",
            generation=1,
            parameter_count=5,
            complexity_score=1.0,
            created_at_utc="2020-01-01T00:00:00Z",
        )
        result = _make_result()

        with pytest.raises(IllegalTransitionError):
            evaluate_monte_carlo_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                real_max_drawdown=result.dd_p90 - 1.0,
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_wrong_state")
        assert reloaded.state == "IDEA"
        assert MonteCarloResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False


class TestGateAtomicity:
    """Judgment Day atomicity fix: the WHOLE write sequence -- candidate
    state, the FAIL-only campaign rejection, the `monte_carlo_results`
    evidence row, and every `transition_log` audit append -- is ONE
    atomic `with transaction(conn):` block. A mid-write failure at ANY
    point rolls back ALL of it together (candidate state, campaign
    state, evidence row, audit rows), never leaving the candidate
    durably transitioned with no matching campaign/evidence state, and
    the gate is safely retryable afterward on the same, still-
    `SENSITIVITY_PASSED` candidate."""

    def test_failure_after_candidate_update_rolls_back_everything_and_retry_succeeds(
        self, conn: sqlite3.Connection
    ) -> None:
        """A failure immediately after the candidate `UPDATE` (which ran
        for real, uncommitted) -- before the candidate's own
        `transition_log` append, the campaign rejection, or the
        Monte-Carlo result insert ever run -- rolls back the candidate
        UPDATE too. All of {candidate state, campaign state, evidence
        row, audit rows} come back exactly as they started, and a retry
        of the SAME candidate afterward succeeds."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_atomic_1")
        candidate = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_atomic_1"
        )
        result = _make_result()
        proxy = _FailAfterSQLProxy(conn, fail_after_substring="UPDATE candidates SET state")

        with pytest.raises(RuntimeError, match="simulated failure after"):
            evaluate_monte_carlo_gate(
                proxy,
                campaign=campaign,
                candidate=candidate,
                result=result,
                # would REJECT -- exercises the more complex path
                real_max_drawdown=result.dd_p90 + 1.0,
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        assert conn.in_transaction is False
        reloaded_candidate = CandidateRepository(conn).get("cand_atomic_1")
        assert reloaded_candidate.state == CandidateState.SENSITIVITY_PASSED.value
        reloaded_campaign = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign.state == "ACTIVE"
        assert MonteCarloResultRepository(conn).get(candidate.id) is None
        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert len(logs) == 0

        # Recoverability: a retry for the SAME candidate, after the
        # transient failure clears, succeeds -- the gate is safely
        # retryable, exactly what atomic rollback is for.
        updated = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=reloaded_candidate,
            result=result,
            real_max_drawdown=result.dd_p90 + 1.0,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:01Z",
        )
        assert updated.state == CandidateState.CANDIDATE_REJECTED.value
        reloaded_after_retry = CandidateRepository(conn).get("cand_atomic_1")
        assert reloaded_after_retry.state == CandidateState.CANDIDATE_REJECTED.value
        reloaded_campaign_after_retry = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign_after_retry.state == "CAMPAIGN_REJECTED"
        assert MonteCarloResultRepository(conn).get(candidate.id) is not None

    def test_failure_after_campaign_reject_rolls_back_candidate_too_and_retry_succeeds(
        self, conn: sqlite3.Connection
    ) -> None:
        """A failure after the campaign-rejection `UPDATE` (which ran for
        real, uncommitted) -- on the REJECT path, AFTER the candidate's
        own `UPDATE` and `transition_log` append already ran for real,
        uncommitted, earlier in the SAME transaction -- rolls back
        EVERYTHING in this call together: the candidate `UPDATE` that ran
        earlier is undone too, not just the campaign `UPDATE`. This is
        the exact residual-state gap the pre-fix two-transaction design
        left open (candidate durably `CANDIDATE_REJECTED` with the
        campaign still `ACTIVE` and no evidence row, unrecoverable
        because the entry guard then refused any retry) -- the fix makes
        it impossible: the candidate is provably back at
        `SENSITIVITY_PASSED`, the campaign back at `ACTIVE`, no orphaned
        evidence row, no orphaned audit row of any kind, and retrying the
        SAME candidate afterward succeeds cleanly."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_atomic_2")
        candidate = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_atomic_2"
        )
        result = _make_result()
        proxy = _FailAfterSQLProxy(conn, fail_after_substring="UPDATE campaigns SET state")

        with pytest.raises(RuntimeError, match="simulated failure after"):
            evaluate_monte_carlo_gate(
                proxy,
                campaign=campaign,
                candidate=candidate,
                result=result,
                real_max_drawdown=result.dd_p90 + 1.0,
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        assert conn.in_transaction is False
        # The candidate UPDATE that ran earlier in this SAME transaction
        # is rolled back too -- still SENSITIVITY_PASSED, not orphaned as
        # CANDIDATE_REJECTED with no matching campaign/evidence state.
        reloaded_candidate = CandidateRepository(conn).get("cand_atomic_2")
        assert reloaded_candidate.state == CandidateState.SENSITIVITY_PASSED.value
        # Campaign rejection rolled back -- still ACTIVE.
        reloaded_campaign = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign.state == "ACTIVE"
        # No orphaned Monte-Carlo result row.
        assert MonteCarloResultRepository(conn).get(candidate.id) is None
        # No orphaned audit rows at all -- neither the candidate-level
        # transition nor the campaign-level rejection.
        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert len(logs) == 0

        # Recoverability: guard 2 (SENSITIVITY_PASSED) does NOT refuse a
        # retry -- the candidate never left that state -- and the retry
        # succeeds cleanly.
        updated = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=reloaded_candidate,
            result=result,
            real_max_drawdown=result.dd_p90 + 1.0,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:01Z",
        )
        assert updated.state == CandidateState.CANDIDATE_REJECTED.value
        reloaded_campaign_after_retry = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign_after_retry.state == "CAMPAIGN_REJECTED"
        assert MonteCarloResultRepository(conn).get(candidate.id) is not None
        logs_after_retry = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        campaign_level_logs = [log for log in logs_after_retry if log.candidate_id is None]
        assert len(campaign_level_logs) == 1

    def test_failure_inside_pass_path_result_insert_rolls_back_candidate_too(
        self, conn: sqlite3.Connection
    ) -> None:
        """The PASS path shares the same single-transaction block: a
        failure inside the `monte_carlo_results` INSERT (on the PASS
        path, no campaign-rejection step involved) rolls back the
        candidate `UPDATE` and its `transition_log` append too -- no
        candidate durably `MONTE_CARLO_PASSED` with no evidence row."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_atomic_3")
        candidate = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_atomic_3"
        )
        result = _make_result()
        proxy = _FailAfterSQLProxy(conn, fail_after_substring="INSERT INTO monte_carlo_results")

        with pytest.raises(RuntimeError, match="simulated failure after"):
            evaluate_monte_carlo_gate(
                proxy,
                campaign=campaign,
                candidate=candidate,
                result=result,
                real_max_drawdown=result.dd_p90 - 1.0,  # would PASS
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        assert conn.in_transaction is False
        reloaded_candidate = CandidateRepository(conn).get("cand_atomic_3")
        assert reloaded_candidate.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate.id) is None
        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert len(logs) == 0

        updated = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=reloaded_candidate,
            result=result,
            real_max_drawdown=result.dd_p90 - 1.0,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:01Z",
        )
        assert updated.state == CandidateState.MONTE_CARLO_PASSED.value


class TestGateFailsLoudInsideOpenTransaction:
    """Task 6.6: `evaluate_monte_carlo_gate()` raises `RuntimeError`,
    fail-loud, before touching anything, if `conn` is already inside an
    open transaction -- mirrors
    `rtb.campaign.limits.enforce_campaign_limits()`'s own guard."""

    def test_raises_runtime_error_when_conn_already_in_transaction(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_mc_nested_guard")
        candidate = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_nested_guard"
        )
        result = _make_result()

        with db.transaction(conn):
            with pytest.raises(RuntimeError, match="must be called OUTSIDE"):
                evaluate_monte_carlo_gate(
                    conn,
                    campaign=campaign,
                    candidate=candidate,
                    result=result,
                    real_max_drawdown=result.dd_p90 - 1.0,
                    series=_series(),
                    config=_config(),
                    usage=_SAFE_USAGE,
                    now_utc="2020-06-01T00:00:00Z",
                )

        # No mutation at all -- the guard fired before touching `conn`.
        reloaded = CandidateRepository(conn).get("cand_nested_guard")
        assert reloaded.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate.id) is None

    def test_in_transaction_guard_runs_before_aggregate_guard_even_with_tampered_result(
        self, conn: sqlite3.Connection
    ) -> None:
        """Fix 3 (resilience SUGGESTION): cheap-before-expensive
        ordering -- the O(1) `conn.in_transaction` check now runs
        BEFORE `_validate_monte_carlo_aggregates()`'s full Monte-Carlo
        re-run. Proven here with a TAMPERED result (which the aggregate
        guard would otherwise reject) supplied inside an open
        transaction: the raised error is `RuntimeError` (the cheap
        guard), never `AggregateMismatchError` (the expensive guard) --
        if the aggregate guard ran first, it would raise
        `AggregateMismatchError` instead, since it never even reaches
        the `in_transaction` check."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_reorder_guard")
        candidate = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_mc_reorder_guard"
        )
        honest = _make_result()
        tampered = dataclasses.replace(honest, dd_p90=honest.dd_p90 + 500.0)

        with db.transaction(conn):
            with pytest.raises(RuntimeError, match="must be called OUTSIDE"):
                evaluate_monte_carlo_gate(
                    conn,
                    campaign=campaign,
                    candidate=candidate,
                    result=tampered,
                    real_max_drawdown=honest.dd_p90 - 1.0,
                    series=_series(),
                    config=_config(),
                    usage=_SAFE_USAGE,
                    now_utc="2020-06-01T00:00:00Z",
                )

        reloaded = CandidateRepository(conn).get("cand_mc_reorder_guard")
        assert reloaded.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate.id) is None

    def test_standalone_call_outside_any_transaction_still_works(
        self, conn: sqlite3.Connection
    ) -> None:
        """Sanity check: a normal, standalone call (the only legitimate
        way to call this function) still works -- the guard only fires
        when nested."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_standalone")
        candidate = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_standalone"
        )
        result = _make_result()

        updated = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            real_max_drawdown=result.dd_p90 - 1.0,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )
        assert updated.state == CandidateState.MONTE_CARLO_PASSED.value


class TestGateEnforcesCampaignLimits:
    """Judgment Day round-2 correction: the round-1 atomicity rewrite
    dropped the ONLY call to `rtb.campaign.limits.
    enforce_campaign_limits()` on this edge (it used to run inside
    `rtb.campaign.machine.transition()`). This gate must still reject a
    campaign that has already exceeded one of its 6 hard ceilings at
    gate-eval time -- reinstated as a standalone step BEFORE the gate's
    own atomic write block (mirrors `transition()`'s and
    `record_oos_result()`'s own ordering)."""

    def test_usage_exceeding_a_limit_raises_and_rejects_campaign_candidate_untouched(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_mc_limits_exceeded")
        candidate = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_limits_exceeded"
        )
        result = _make_result()
        over_limit_usage = CampaignUsage(
            candidate_count=_LIMITS["max_candidates"] + 1,
            generation=1,
            optimization_passes=1,
            elapsed_runtime_seconds=1.0,
            parameter_count=1,
            complexity_score=1.0,
        )

        with pytest.raises(CampaignLimitExceededError):
            evaluate_monte_carlo_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                real_max_drawdown=result.dd_p90 - 1.0,  # would otherwise PASS
                series=_series(),
                config=_config(),
                usage=over_limit_usage,
                now_utc="2020-06-01T00:00:00Z",
            )

        # The campaign is rejected on the limits ceiling, durably --
        # this is a standalone, already-committed transaction, not
        # rolled back by the raise propagating out of this call.
        reloaded_campaign = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign.state == "CAMPAIGN_REJECTED"

        # The candidate is NOT promoted -- no MC write ever happened,
        # it is left exactly where it started.
        reloaded_candidate = CandidateRepository(conn).get("cand_limits_exceeded")
        assert reloaded_candidate.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate.id) is None

        # Correct limit-violation audit/reason row, campaign-level only
        # (no candidate-level transition ever happened for this call).
        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert len(logs) == 1
        assert logs[0].candidate_id is None
        assert logs[0].to_state == "CAMPAIGN_REJECTED"
        assert logs[0].reason == "limit:max_candidates"
        assert conn.in_transaction is False


class TestGateCandidateOwnership:
    """Judgment Day round-2 correction: cheap defense-in-depth mirroring
    `rtb.campaign.service.record_oos_result()`'s `CandidateOwnershipError`
    guard -- a caller passing a `candidate` that does not belong to
    `campaign` must be refused before any write, rather than being able
    to drive the WRONG campaign to `CAMPAIGN_REJECTED`."""

    def test_mismatched_candidate_campaign_raises_ownership_error_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        owning_campaign = _make_campaign(conn, campaign_id="camp_mc_owner")
        other_campaign = _make_campaign(conn, campaign_id="camp_mc_other")
        candidate = _make_candidate_at_sensitivity_passed(
            conn, owning_campaign.id, candidate_id="cand_owner_mismatch"
        )
        result = _make_result()

        with pytest.raises(CandidateOwnershipError):
            evaluate_monte_carlo_gate(
                conn,
                campaign=other_campaign,
                candidate=candidate,
                result=result,
                real_max_drawdown=result.dd_p90 - 1.0,
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded_candidate = CandidateRepository(conn).get("cand_owner_mismatch")
        assert reloaded_candidate.state == CandidateState.SENSITIVITY_PASSED.value
        reloaded_other_campaign = CampaignRepository(conn).get(other_campaign.campaign_id)
        assert reloaded_other_campaign.state == "ACTIVE"
        assert MonteCarloResultRepository(conn).get(candidate.id) is None
        logs = TransitionLogRepository(conn).list_for_campaign(other_campaign.id)
        assert len(logs) == 0
        assert conn.in_transaction is False


# Every field `MonteCarloResult` declares, in declared order -- used by
# `TestAggregateConsistencyGuard.test_each_field_tampered_individually_
# rejected` below (change `gate-aggregate-trust-hardening`, tasks 8.4/
# 8.5/8.6). Unlike `WalkForwardResult.fold_windows`/`SensitivityResult.
# base_params`, EVERY one of these 19 fields is independently
# detectable: `run_monte_carlo()` stamps `n_simulations`/`seed`/
# `methods`/`starting_balance` from the TRUSTED `config`/`series`
# arguments the guard re-runs with (never echoed from the caller-
# supplied `result`), and every remaining field is a genuine reduction
# over the re-run's own resampled matrix -- so a tamper on ANY field
# alone is always caught by the guard's fresh re-run.
_MC_FIELD_TAMPERS: list[tuple[str, Any]] = [
    ("n_simulations", lambda r: r.n_simulations + 1),
    ("seed", lambda r: r.seed + 1),
    ("methods", lambda r: r.methods[:-1]),
    ("starting_balance", lambda r: r.starting_balance + 1.0),
    ("dd_p50", lambda r: r.dd_p50 + 1.0),
    ("dd_p80", lambda r: r.dd_p80 + 1.0),
    ("dd_p90", lambda r: r.dd_p90 + 1.0),
    ("dd_p95", lambda r: r.dd_p95 + 1.0),
    ("profit_p10", lambda r: r.profit_p10 + 1.0),
    ("profit_p50", lambda r: r.profit_p50 + 1.0),
    ("profit_p90", lambda r: r.profit_p90 + 1.0),
    ("losing_streak_p50", lambda r: r.losing_streak_p50 + 1.0),
    ("losing_streak_p90", lambda r: r.losing_streak_p90 + 1.0),
    ("losing_streak_max", lambda r: r.losing_streak_max + 1),
    ("risk_of_ruin", lambda r: min(r.risk_of_ruin + 0.1, 1.0)),
    ("expectancy_ci_low", lambda r: r.expectancy_ci_low + 1.0),
    ("expectancy_ci_mid", lambda r: r.expectancy_ci_mid + 1.0),
    ("expectancy_ci_high", lambda r: r.expectancy_ci_high + 1.0),
    ("prob_end_negative", lambda r: min(r.prob_end_negative + 0.1, 1.0)),
]


class TestAggregateConsistencyGuard:
    """Change `gate-aggregate-trust-hardening`: `_validate_monte_carlo_
    aggregates()` re-runs `run_monte_carlo(series, config)` and rejects
    with `AggregateMismatchError` on any mismatch against the supplied
    `MonteCarloResult`, before any mutation. The gate never calls
    `rtb.robustness.input.derive_seed()` itself -- the seed lives on
    `config.seed` alone."""

    def test_honest_result_matches_rerun_and_proceeds_no_false_reject(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_mc_agg_honest")
        candidate = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_mc_agg_honest"
        )
        result = _make_result()

        updated = evaluate_monte_carlo_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            real_max_drawdown=result.dd_p90 - 1.0,
            series=_series(),
            config=_config(),
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert updated.state == CandidateState.MONTE_CARLO_PASSED.value

    def test_tampered_dd_p90_rejected_before_any_mutation(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_mc_agg_dd_p90")
        candidate = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_mc_agg_dd_p90"
        )
        honest = _make_result()
        tampered = dataclasses.replace(honest, dd_p90=honest.dd_p90 + 500.0)

        with pytest.raises(AggregateMismatchError):
            evaluate_monte_carlo_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=tampered,
                real_max_drawdown=honest.dd_p90 - 1.0,
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_mc_agg_dd_p90")
        assert reloaded.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    @pytest.mark.parametrize("field, tamper", _MC_FIELD_TAMPERS)
    def test_each_field_tampered_individually_rejected(
        self, conn: sqlite3.Connection, field: str, tamper
    ) -> None:
        """Task 8.5/8.6: every one of the 19 compared fields, tampered
        individually, is rejected. `seed` (task 8.6) is covered by this
        SAME generic parametrized path -- there is no separate check,
        proving it goes through the identical guard as every other
        field."""
        campaign = _make_campaign(conn, campaign_id=f"camp_mc_agg_{field}")
        candidate = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id=f"cand_mc_agg_{field}"
        )
        honest = _make_result()
        tampered = dataclasses.replace(honest, **{field: tamper(honest)})

        with pytest.raises(AggregateMismatchError):
            evaluate_monte_carlo_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=tampered,
                real_max_drawdown=honest.dd_p90 - 1.0,
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get(f"cand_mc_agg_{field}")
        assert reloaded.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate.id) is None

    def test_config_seed_none_launders_engine_value_error(self, conn: sqlite3.Connection) -> None:
        """Task 8.7: `config.seed=None` -- the engine's `ValueError` is
        laundered to `AggregateMismatchError`, never a bare `ValueError`;
        the guard MUST NOT call `derive_seed()` itself (design decision
        1) -- if it did, this call would silently succeed with a
        derived seed instead of failing closed on the caller's own
        unset `config.seed`."""
        campaign = _make_campaign(conn, campaign_id="camp_mc_agg_seed_none")
        candidate = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_mc_agg_seed_none"
        )
        honest = _make_result()
        no_seed_config = _config(seed=None)

        with pytest.raises(AggregateMismatchError):
            evaluate_monte_carlo_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=honest,
                real_max_drawdown=honest.dd_p90 - 1.0,
                series=_series(),
                config=no_seed_config,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_mc_agg_seed_none")
        assert reloaded.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate.id) is None

    def test_guard_runs_before_transaction_zero_sql_executed(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_mc_agg_zero_sql")
        candidate = _make_candidate_at_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_mc_agg_zero_sql"
        )
        honest = _make_result()
        tampered = dataclasses.replace(honest, dd_p90=honest.dd_p90 + 500.0)
        proxy = _NoSQLProxy(conn)

        with pytest.raises(AggregateMismatchError):
            evaluate_monte_carlo_gate(
                proxy,
                campaign=campaign,
                candidate=candidate,
                result=tampered,
                real_max_drawdown=honest.dd_p90 - 1.0,
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

    def test_existing_structural_guards_remain_unaffected(self, conn: sqlite3.Connection) -> None:
        """Task 8.9: re-running the ownership/campaign-limits/atomicity
        behaviors (already exercised end-to-end by the classes above,
        now all threaded with `series=`/`config=`) confirms the new
        aggregate guard is additive -- e.g. ownership is STILL checked
        BEFORE the aggregate guard even runs, so a mismatched-ownership
        call raises `CandidateOwnershipError`, not
        `AggregateMismatchError`, even when `result` is ALSO tampered."""
        owning_campaign = _make_campaign(conn, campaign_id="camp_mc_agg_ownership_first")
        other_campaign = _make_campaign(conn, campaign_id="camp_mc_agg_ownership_other")
        candidate = _make_candidate_at_sensitivity_passed(
            conn, owning_campaign.id, candidate_id="cand_mc_agg_ownership_first"
        )
        honest = _make_result()
        tampered = dataclasses.replace(honest, dd_p90=honest.dd_p90 + 500.0)

        with pytest.raises(CandidateOwnershipError):
            evaluate_monte_carlo_gate(
                conn,
                campaign=other_campaign,
                candidate=candidate,
                result=tampered,
                real_max_drawdown=honest.dd_p90 - 1.0,
                series=_series(),
                config=_config(),
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_mc_agg_ownership_first")
        assert reloaded.state == CandidateState.SENSITIVITY_PASSED.value
        assert MonteCarloResultRepository(conn).get(candidate.id) is None
