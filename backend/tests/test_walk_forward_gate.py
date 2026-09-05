"""Tests for `rtb.campaign.walk_forward_gate` (change
`campaign-walk-forward`, PR4).

Mandatory RED tests (Phase 12 of the tasks artifact): written before
`rtb/campaign/walk_forward_gate.py` existed. Structural mirror of
`test_montecarlo_gate.py`, adapted for the
`OUT_OF_SAMPLE_PASSED -> WALK_FORWARD_PASSED | CANDIDATE_REJECTED` edge:
candidate-ownership guard, `conn.in_transaction` fail-loud guard, pure
criterion outside transactions, standalone `enforce_campaign_limits()`,
ONE atomic `with transaction(conn):` write block (candidate state,
FAIL-only campaign rejection, `walk_forward_results` evidence row,
every `transition_log` audit append together), retry-safe, and the
OOS write-once lock / migration-002 state-binding triggers entirely
untouched.
"""

from __future__ import annotations

import dataclasses
import hashlib
import math
import sqlite3
from dataclasses import replace
from typing import Any

import pytest

from rtb.campaign.errors import (
    AggregateMismatchError,
    CampaignLimitExceededError,
    CandidateOwnershipError,
    FoldConfinementError,
    IllegalTransitionError,
    WalkForwardEvidenceError,
)
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.robustness_config_store import canonical_config_json, canonical_monte_carlo_json
from rtb.campaign.states import CandidateState
from rtb.campaign.walk_forward_gate import (
    default_walk_forward_criterion,
    walk_forward_criterion,
    walk_forward_criterion_from_config,
)
from rtb.campaign.walk_forward_gate import (
    evaluate_walk_forward_gate as _evaluate_walk_forward_gate,
)
from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.robustness.config import MonteCarloConfig
from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
from rtb.storage import db
from rtb.storage.campaigns import (
    CampaignRepository,
    CampaignRobustnessConfigRepository,
    CandidateRepository,
    TransitionLogRepository,
    WalkForwardResultRepository,
)
from rtb.walkforward.config import WalkForwardConfig
from rtb.walkforward.errors import WalkForwardError
from rtb.walkforward.folds import generate_fold_windows
from rtb.walkforward.models import (
    FoldResult,
    FoldWindow,
    WalkForwardResult,
    build_walk_forward_result,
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

_TRAIN_START = "2020-01-01T00:00:00Z"
_OOS_START = "2020-06-30T00:00:00Z"

_PROVENANCE_JSON = '{"test":"walk-forward"}'
_PROVENANCE_SHA256 = hashlib.sha256(_PROVENANCE_JSON.encode()).hexdigest()


def evaluate_walk_forward_gate(*args: object, **kwargs: object) -> object:
    kwargs.setdefault("provenance_json", _PROVENANCE_JSON)
    kwargs.setdefault("provenance_sha256", _PROVENANCE_SHA256)
    return _evaluate_walk_forward_gate(*args, **kwargs)


_DEFAULT_WF_CONFIG = WalkForwardConfig(n_folds=5, min_fold_days=1)
"""The `config=` value every `evaluate_walk_forward_gate()` call in this
file forwards (Judgment Day round-1 "Residual A" closure, config
binding is now REQUIRED) -- `_make_campaign()` seeds every campaign's
canonical `walk_forward_json` with this SAME instance, matching the
`WalkForwardConfig(n_folds=5, min_fold_days=1)` `_windows()`'s own
DEFAULT `n_folds=5` call uses to generate fold windows (config binding
is by canonical-JSON identity only -- it is never re-validated against
the actual fold window count, so a `_windows(n_folds=3)` call elsewhere
in this file does not need a differently-seeded campaign)."""


def _windows(n_folds: int = 5):
    config = WalkForwardConfig(n_folds=n_folds, min_fold_days=1)
    return generate_fold_windows(_TRAIN_START, _OOS_START, config)


def _make_result(*, profits: list[float] | None = None):
    """A plausible `WalkForwardResult` fixture -- 5 folds, default
    profits [300, 200, 150, -50, -20] (3/5 profitable, dominance =
    300/650 = 0.4615..., total = 580) PASS under the default criterion
    unless overridden."""
    profits = profits if profits is not None else [300.0, 200.0, 150.0, -50.0, -20.0]
    windows = _windows(len(profits))
    fold_results = tuple(
        FoldResult(
            index=window.index,
            from_date=window.from_date,
            to_date=window.to_date,
            net_profit=profit,
            profit_factor=1.5,
            expected_payoff=10.0,
            total_trades=15,
            max_drawdown=100.0,
            max_drawdown_percent=5.0,
        )
        for window, profit in zip(windows, profits, strict=True)
    )
    return build_walk_forward_result(windows, fold_results)


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(
    conn: sqlite3.Connection,
    *,
    campaign_id: str = "camp_wf",
    train_start_utc: str = _TRAIN_START,
    oos_start_utc: str = _OOS_START,
    seed_config: bool = True,
):
    """Fix 4: `train_start_utc`/`oos_start_utc` default to the SAME
    `_TRAIN_START`/`_OOS_START` constants `_windows()` generates fold
    windows against, so `_make_result()`'s fold windows are always
    confined within the campaign's own persisted bounds by default --
    the previous fixture used a MISMATCHED `oos_start_utc`
    (`2021-06-01`) against fold windows generated from
    `_OOS_START` (`2020-06-30`), which the new
    `evaluate_walk_forward_gate()` cross-validation guard would now
    reject on every other test in this file. Overriding `oos_start_utc`
    to something earlier than `_OOS_START` is exactly how
    `TestFoldConfinementGuard` below constructs a genuine violation."""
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


def _seed_robustness_config(conn: sqlite3.Connection, campaign, *, walk_forward_config=None):
    """Seeds `campaign`'s canonical robustness config row (Judgment Day
    round-1 "Residual A" closure) -- every real `evaluate_walk_forward_
    gate()` call in this file passes `config=_DEFAULT_WF_CONFIG`, so
    seeding with the SAME instance here makes the gate's new
    config-binding guard a no-op for every EXISTING test in this file --
    `TestConfigBindingGuard` below is this fix's own dedicated coverage
    of a genuinely MISMATCHED config. `sensitivity_json`/`monte_carlo_
    json`/`optimization_json` use arbitrary but fixed configs -- no test
    in this file exercises those gates' own (separate) config-binding
    surfaces."""
    CampaignRobustnessConfigRepository(conn).put_once(
        campaign.id,
        walk_forward_json=canonical_config_json(walk_forward_config or _DEFAULT_WF_CONFIG),
        sensitivity_json=canonical_config_json(
            SensitivityConfig(perturbations=(ParameterPerturbation(name="period", step=1),))
        ),
        monte_carlo_json=canonical_monte_carlo_json(MonteCarloConfig()),
        optimization_json=canonical_config_json(
            OptimizationConfig(axes=(OptimizationAxis(name="period", step=1),))
        ),
        recorded_at_utc="2020-01-01T00:00:00Z",
    )


def _make_candidate_at_out_of_sample_passed(
    conn: sqlite3.Connection, campaign_row_id: int, *, candidate_id: str
):
    """Force-construct a candidate directly AT `OUT_OF_SAMPLE_PASSED` --
    mirrors `test_montecarlo_gate.py`'s
    `_make_candidate_at_sensitivity_passed()`, one state earlier: insert
    at the legitimate `IDEA` state, force `OPTIMIZED`, seed the
    same-campaign `passed=1` `oos_results` row the migration-002
    `candidates_oos_passed_requires_passed_result` trigger requires,
    THEN force the state to `OUT_OF_SAMPLE_PASSED`."""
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
    conn.commit()
    return CandidateRepository(conn).get(candidate_id)


class _FailAfterSQLProxy:
    """Duck-typed proxy around a real `sqlite3.Connection` (mirrors
    `test_montecarlo_gate.py`'s helper of the same shape)."""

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


class TestCriterionTruthTable:
    """Task 12.1: `default_walk_forward_criterion()` truth table --
    INDEPENDENT hand-derived oracle cases, incl. the dominance edge
    case (MC lesson: never golden-only)."""

    def test_passes_when_all_three_conditions_hold(self) -> None:
        result = _make_result(profits=[300.0, 200.0, 150.0, -50.0, -20.0])
        assert result.profitable_fold_fraction == 0.6
        assert result.total_net_profit == 580.0
        assert default_walk_forward_criterion(result) is True

    def test_fails_when_profitable_fraction_below_threshold(self) -> None:
        # Only 2/5 profitable (0.4 < 0.6) -- fails regardless of profit sign.
        result = _make_result(profits=[300.0, 200.0, -10.0, -10.0, -10.0])
        assert result.profitable_fold_fraction == 0.4
        assert default_walk_forward_criterion(result) is False

    def test_fails_when_total_net_profit_not_positive(self) -> None:
        # 3/5 profitable (0.6, passes that leg) but total <= 0.
        result = _make_result(profits=[10.0, 10.0, 10.0, -50.0, -50.0])
        assert result.profitable_fold_fraction == 0.6
        assert result.total_net_profit == -70.0
        assert default_walk_forward_criterion(result) is False

    def test_fails_on_dominance_edge_case_one_fold_carries_result(self) -> None:
        # 1/5 profitable -- fraction already fails (0.2 < 0.6), AND
        # dominance = 1.0 (one lucky fold carries the whole result) --
        # exactly the failure mode design decision 2 targets.
        result = _make_result(profits=[1000.0, -10.0, -10.0, -10.0, -10.0])
        assert result.profitable_fold_fraction == 0.2
        assert result.max_fold_profit_share == 1.0
        assert default_walk_forward_criterion(result) is False

    def test_fails_when_dominance_exceeds_ceiling_even_with_good_fraction(self) -> None:
        # 4/5 profitable (0.8 >= 0.6) and total positive, but one fold
        # dominates: profits [900, 10, 10, 10, -20] -> positive sum =
        # 930, max = 900 -> dominance = 900/930 = 0.9677... > 0.65.
        result = _make_result(profits=[900.0, 10.0, 10.0, 10.0, -20.0])
        assert result.profitable_fold_fraction == 0.8
        assert result.total_net_profit == 910.0
        assert result.max_fold_profit_share > 0.65
        assert default_walk_forward_criterion(result) is False

    def test_boundary_exactly_at_all_three_thresholds_passes(self) -> None:
        # 3/5 profitable = 0.6 exactly (>=0.6 passes); dominance exactly
        # 0.65: positive profits summing so max/sum == 0.65 -- e.g.
        # [65, 35, 0.001, -1, -1] -> positive sum = 100.001, not exact.
        # Use clean numbers: profits [65, 35, 1, -1, -1] -> positive sum
        # = 101, max/sum = 65/101 =/= 0.65. Construct precisely instead:
        # two profitable folds [65, 35] -> sum=100, dominance=65/100=0.65.
        result = _make_result(profits=[65.0, 35.0, 5.0, -50.0, -50.0])
        # fraction: 3/5 = 0.6 (65,35,5 profitable)
        assert result.profitable_fold_fraction == 0.6
        # dominance: max(65,35,5)/(65+35+5) = 65/105 = 0.6190... <= 0.65
        assert result.max_fold_profit_share <= 0.65
        assert result.total_net_profit == 5.0
        assert default_walk_forward_criterion(result) is True

    def test_dominance_exactly_at_the_065_ceiling_passes(self) -> None:
        # Fix 5: pin the `<=` boundary EXACTLY at 0.65 -- three
        # profitable folds [65, 34, 1] -> positive sum = 100,
        # dominance = 65/100 = 0.65 exactly (the existing "boundary"
        # test above actually lands at 0.619..., never exercising the
        # true ceiling). fraction = 3/5 = 0.6 (still passes that leg);
        # total = 65+34+1-10-10 = 80 > 0.
        result = _make_result(profits=[65.0, 34.0, 1.0, -10.0, -10.0])
        assert result.profitable_fold_fraction == 0.6
        assert result.max_fold_profit_share == 0.65
        assert result.total_net_profit == 80.0
        assert default_walk_forward_criterion(result) is True


class TestCriterionFactory:
    """Task 12.2: `walk_forward_criterion(min_profitable_fraction,
    max_profit_share)` applies ONLY its own configured thresholds."""

    def test_factory_uses_configured_thresholds_not_default(self) -> None:
        result = _make_result(profits=[300.0, 200.0, -10.0, -10.0, -10.0])
        assert result.profitable_fold_fraction == 0.4
        # Default criterion would reject (0.4 < 0.6) -- a lenient
        # factory-built criterion with a lower threshold accepts it.
        assert default_walk_forward_criterion(result) is False
        lenient = walk_forward_criterion(min_profitable_fraction=0.3, max_profit_share=1.0)
        assert lenient(result) is True

    def test_factory_still_enforces_positive_total_profit(self) -> None:
        result = _make_result(profits=[10.0, 10.0, 10.0, -50.0, -50.0])
        # 3/5 profitable satisfies a lenient fraction, but total is
        # negative -- the factory ALWAYS requires total_net_profit > 0.
        lenient = walk_forward_criterion(min_profitable_fraction=0.1, max_profit_share=1.0)
        assert lenient(result) is False

    def test_two_criteria_are_pure_and_repeatable(self) -> None:
        result = _make_result()
        strict = walk_forward_criterion(min_profitable_fraction=0.9, max_profit_share=0.3)
        outcomes = {strict(result) for _ in range(5)}
        assert outcomes == {False}


class TestCriterionFactoryValidation:
    """Fix 2: `walk_forward_criterion()` fails closed on out-of-range
    thresholds -- without this, a caller passing e.g. `1.5` would
    silently degrade the gate to only checking `total_net_profit > 0`,
    defeating the dominance bound."""

    def test_min_profitable_fraction_above_one_rejected(self) -> None:
        with pytest.raises(WalkForwardError, match="min_profitable_fraction"):
            walk_forward_criterion(min_profitable_fraction=1.5, max_profit_share=0.65)

    def test_min_profitable_fraction_zero_rejected(self) -> None:
        with pytest.raises(WalkForwardError, match="min_profitable_fraction"):
            walk_forward_criterion(min_profitable_fraction=0.0, max_profit_share=0.65)

    def test_max_profit_share_above_one_rejected(self) -> None:
        with pytest.raises(WalkForwardError, match="max_profit_share"):
            walk_forward_criterion(min_profitable_fraction=0.6, max_profit_share=1.2)

    def test_max_profit_share_zero_rejected(self) -> None:
        with pytest.raises(WalkForwardError, match="max_profit_share"):
            walk_forward_criterion(min_profitable_fraction=0.6, max_profit_share=0.0)

    def test_in_range_thresholds_still_construct_a_working_criterion(self) -> None:
        criterion = walk_forward_criterion(min_profitable_fraction=0.6, max_profit_share=0.65)
        result = _make_result()
        assert criterion(result) is True


class TestCriterionFromConfig:
    """Fix 2: `WalkForwardConfig.min_profitable_fold_fraction`/
    `max_fold_profit_share` are CONSUMED via
    `walk_forward_criterion_from_config()` -- previously validated at
    construction but dormant (read by no production code)."""

    def test_config_derived_criterion_uses_the_configs_own_thresholds(self) -> None:
        # Stricter than default: requires 90% of folds profitable.
        strict_config = WalkForwardConfig(
            min_profitable_fold_fraction=0.9, max_fold_profit_share=1.0
        )
        criterion = walk_forward_criterion_from_config(strict_config)

        result = _make_result(profits=[300.0, 200.0, 150.0, -50.0, -20.0])  # 3/5 = 0.6
        assert default_walk_forward_criterion(result) is True
        assert criterion(result) is False

    def test_config_derived_criterion_matches_default_for_default_config(self) -> None:
        criterion = walk_forward_criterion_from_config(WalkForwardConfig())
        result = _make_result()
        assert criterion(result) == default_walk_forward_criterion(result)


class TestOwnershipGuard:
    """Task 12.3: candidate.campaign_id != campaign.id -> ownership
    error, no row written."""

    def test_mismatched_candidate_campaign_raises_ownership_error_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        owning_campaign = _make_campaign(conn, campaign_id="camp_wf_owner")
        other_campaign = _make_campaign(conn, campaign_id="camp_wf_other")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, owning_campaign.id, candidate_id="cand_wf_owner_mismatch"
        )
        result = _make_result()

        with pytest.raises(CandidateOwnershipError):
            evaluate_walk_forward_gate(
                conn,
                campaign=other_campaign,
                candidate=candidate,
                result=result,
                config=_DEFAULT_WF_CONFIG,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_wf_owner_mismatch")
        assert reloaded.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert WalkForwardResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False


class TestCampaignIdCASHardening:
    """Judgment Day Phase-9 audit round 2, item CF3 (mirrors items 9/11's
    identical hardening in `rtb.campaign.optimization_gate`/
    `sensitivity_gate`, itself mirroring `rtb.campaign.machine.
    transition()`'s own hardened CAS): a candidate whose REAL, live
    `campaign_id` differs from the supplied `campaign` must never be
    mutated by the terminal UPDATE, even when the CALLER-supplied
    `candidate` snapshot's own `campaign_id` field lies (a forged/stale
    snapshot that would pass the guard-0 pre-check alone)."""

    def test_forged_candidate_snapshot_campaign_id_does_not_bypass_ownership(
        self, conn: sqlite3.Connection
    ) -> None:
        owning = _make_campaign(conn, campaign_id="camp_wf_cas_owner")
        other = _make_campaign(conn, campaign_id="camp_wf_cas_other")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, owning.id, candidate_id="cand_wf_cas"
        )
        # A forged snapshot claiming ownership by `other` -- the guard-0
        # pre-check (top of `evaluate_walk_forward_gate()`) only compares
        # THIS caller-supplied field against `campaign.id` and would
        # pass; only the fresh in-transaction re-read (and the UPDATE's
        # own WHERE predicate, as defense-in-depth) catches the real
        # mismatch against the candidate's actual, persisted
        # `campaign_id`.
        forged = dataclasses.replace(candidate, campaign_id=other.id)
        result = _make_result()

        with pytest.raises(CandidateOwnershipError):
            evaluate_walk_forward_gate(
                conn,
                campaign=other,
                candidate=forged,
                result=result,
                config=_DEFAULT_WF_CONFIG,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_wf_cas")
        assert reloaded.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert WalkForwardResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False


class TestFoldConfinementGuard:
    """Fix 4 (defense-in-depth on OOS confinement): a fold window
    crossing the campaign's OWN `oos_start_utc` is rejected before any
    mutation, even though the caller-supplied `WalkForwardResult`
    already passed its own generation-time guard against a DIFFERENT
    (wrong) `oos_start`."""

    def test_fold_window_crossing_campaigns_oos_start_is_rejected_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        # The campaign's real oos_start_utc (2020-05-01) is EARLIER than
        # the oos_start_utc the fold windows were generated against
        # (_OOS_START = 2020-06-30) -- folds 3-4 now cross the
        # campaign's true OOS boundary (folds 0-2 stay confined); the
        # guard fires on the first crossing fold (index 3).
        campaign = _make_campaign(
            conn, campaign_id="camp_wf_confinement", oos_start_utc="2020-05-01T00:00:00Z"
        )
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_confinement"
        )
        result = _make_result()

        with pytest.raises(FoldConfinementError):
            evaluate_walk_forward_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                config=_DEFAULT_WF_CONFIG,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_wf_confinement")
        assert reloaded.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert WalkForwardResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    def test_fold_windows_within_campaigns_own_bounds_are_accepted(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_wf_confinement_ok")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_confinement_ok"
        )
        result = _make_result()

        updated = evaluate_walk_forward_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            config=_DEFAULT_WF_CONFIG,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert updated.state == CandidateState.WALK_FORWARD_PASSED.value

    def test_oos_crossing_fold_results_rejected_even_with_confined_empty_fold_windows(
        self, conn: sqlite3.Connection
    ) -> None:
        """Judgment Day round-2 hardening: the gate ALSO persists
        `fold_metrics_json` from `result.fold_results` (each carrying
        its own `from_date`/`to_date`), so a guard that only inspected
        `result.fold_windows` could be evaded by a `WalkForwardResult`
        with a confined-or-empty `fold_windows` alongside OOS-crossing
        `fold_results`. This crafted result bypasses
        `build_walk_forward_result()` (which now separately rejects this
        exact shape via its own length-correspondence check) by
        constructing `WalkForwardResult` directly, to prove the gate's
        OWN guard independently rejects an OOS-crossing `fold_results`
        entry too."""
        campaign = _make_campaign(conn, campaign_id="camp_wf_confinement_fold_results")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_confinement_fold_results"
        )
        crafted_result = WalkForwardResult(
            n_folds=1,
            fold_windows=(),
            fold_results=(
                FoldResult(
                    index=0,
                    from_date="2020-07-01",  # after _OOS_START (2020-06-30) -- crosses
                    to_date="2020-07-10",
                    net_profit=100.0,
                    profit_factor=1.5,
                    expected_payoff=10.0,
                    total_trades=10,
                    max_drawdown=10.0,
                    max_drawdown_percent=1.0,
                ),
            ),
            total_net_profit=100.0,
            profitable_fold_fraction=1.0,
            max_fold_profit_share=1.0,
            worst_fold_net_profit=100.0,
        )

        with pytest.raises(FoldConfinementError):
            evaluate_walk_forward_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=crafted_result,
                config=_DEFAULT_WF_CONFIG,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_wf_confinement_fold_results")
        assert reloaded.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert WalkForwardResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    def test_malformed_campaign_bound_is_rejected_as_campaign_typed_error(
        self, conn: sqlite3.Connection
    ) -> None:
        """Fix 2: `_validate_fold_confinement()` calls `parse_utc_date()`
        on `campaign.train_start_utc`, which raises the WALKFORWARD-typed
        `FoldWindowError` on a malformed date -- the guard must catch
        that and re-raise the CAMPAIGN-typed `FoldConfinementError`, so a
        caller catching `CampaignError` for gate refusals catches this
        too, and the module docstring's "FoldWindowError never reaches
        this module" claim stays true."""
        campaign = _make_campaign(conn, campaign_id="camp_wf_malformed_bound")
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
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_malformed_bound"
        )
        result = _make_result()

        with pytest.raises(FoldConfinementError):
            evaluate_walk_forward_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                config=_DEFAULT_WF_CONFIG,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_wf_malformed_bound")
        assert reloaded.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert WalkForwardResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False


class TestInvertedFoldWindowGuard:
    """FIX 5b (walk-forward evidence integrity edges): a fold window or
    fold result whose `from_date > to_date` (inverted) is rejected --
    symmetric with the sensitivity gate's own `evaluation_from_utc <=
    evaluation_to_utc` check. Crafted `WalkForwardResult`s constructed
    directly (bypassing `build_walk_forward_result()`), mirroring
    `TestFoldConfinementGuard`'s own OOS-crossing coverage."""

    def test_inverted_fold_window_rejected_no_mutation(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_wf_inverted_window")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_inverted_window"
        )
        crafted_result = WalkForwardResult(
            n_folds=1,
            fold_windows=(
                FoldWindow(index=0, from_date="2020-02-10", to_date="2020-02-01"),  # inverted
            ),
            fold_results=(
                FoldResult(
                    index=0,
                    from_date="2020-02-01",
                    to_date="2020-02-10",
                    net_profit=100.0,
                    profit_factor=1.5,
                    expected_payoff=10.0,
                    total_trades=10,
                    max_drawdown=10.0,
                    max_drawdown_percent=1.0,
                ),
            ),
            total_net_profit=100.0,
            profitable_fold_fraction=1.0,
            max_fold_profit_share=1.0,
            worst_fold_net_profit=100.0,
        )

        with pytest.raises(FoldConfinementError):
            evaluate_walk_forward_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=crafted_result,
                config=_DEFAULT_WF_CONFIG,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_wf_inverted_window")
        assert reloaded.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert WalkForwardResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    def test_inverted_fold_result_rejected_no_mutation(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_wf_inverted_result")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_inverted_result"
        )
        crafted_result = WalkForwardResult(
            n_folds=1,
            fold_windows=(FoldWindow(index=0, from_date="2020-02-01", to_date="2020-02-10"),),
            fold_results=(
                FoldResult(
                    index=0,
                    from_date="2020-02-10",  # inverted relative to to_date below
                    to_date="2020-02-01",
                    net_profit=100.0,
                    profit_factor=1.5,
                    expected_payoff=10.0,
                    total_trades=10,
                    max_drawdown=10.0,
                    max_drawdown_percent=1.0,
                ),
            ),
            total_net_profit=100.0,
            profitable_fold_fraction=1.0,
            max_fold_profit_share=1.0,
            worst_fold_net_profit=100.0,
        )

        with pytest.raises(FoldConfinementError):
            evaluate_walk_forward_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=crafted_result,
                config=_DEFAULT_WF_CONFIG,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_wf_inverted_result")
        assert reloaded.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert WalkForwardResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False


class TestConfigBindingGuard:
    """Judgment Day round-1 "Residual A" closure (`rtb.campaign.
    robustness_config_store`): `evaluate_walk_forward_gate()` now
    REQUIRES a `config: WalkForwardConfig` argument, bound to the
    campaign's own persisted canonical robustness config via
    `_validate_walk_forward_config_binding()`. `_make_campaign()` seeds
    every campaign's canonical `walk_forward_json` with
    `_DEFAULT_WF_CONFIG` -- these tests pass a MISMATCHED config or an
    unseeded campaign directly."""

    def test_mismatched_walk_forward_config_is_rejected(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_wf_config_mismatch")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_config_mismatch"
        )
        result = _make_result()
        mismatched_config = WalkForwardConfig(
            n_folds=5, min_fold_days=1, min_profitable_fold_fraction=0.9
        )

        with pytest.raises(FoldConfinementError):
            evaluate_walk_forward_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                config=mismatched_config,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_wf_config_mismatch")
        assert reloaded.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert WalkForwardResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    @pytest.mark.parametrize(
        ("persisted_json", "accepts"),
        [
            (
                canonical_config_json(_DEFAULT_WF_CONFIG).replace('"n_folds":5', '"n_folds":5.0'),
                True,
            ),
            (
                canonical_config_json(_DEFAULT_WF_CONFIG).replace('"n_folds":5', '"n_folds":6'),
                False,
            ),
            (
                canonical_config_json(_DEFAULT_WF_CONFIG).replace(
                    '"n_folds":5', '"n_folds":5,"n_folds":5'
                ),
                False,
            ),
        ],
    )
    def test_persisted_config_numeric_equivalence_and_invalid_values(
        self, conn: sqlite3.Connection, persisted_json: str, accepts: bool
    ) -> None:
        campaign = _make_campaign(conn, campaign_id=f"camp_wf_config_{accepts}", seed_config=False)
        CampaignRobustnessConfigRepository(conn).put_once(
            campaign.id,
            walk_forward_json=persisted_json,
            sensitivity_json=canonical_config_json(
                SensitivityConfig(perturbations=(ParameterPerturbation(name="period", step=1),))
            ),
            monte_carlo_json=canonical_monte_carlo_json(MonteCarloConfig()),
            optimization_json=canonical_config_json(
                OptimizationConfig(axes=(OptimizationAxis(name="period", step=1),))
            ),
            recorded_at_utc="2020-01-01T00:00:00Z",
        )
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id=f"cand_wf_config_{accepts}"
        )

        if accepts:
            updated = evaluate_walk_forward_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=_make_result(),
                config=_DEFAULT_WF_CONFIG,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )
            assert updated.state == CandidateState.WALK_FORWARD_PASSED.value
        else:
            with pytest.raises(FoldConfinementError):
                evaluate_walk_forward_gate(
                    conn,
                    campaign=campaign,
                    candidate=candidate,
                    result=_make_result(),
                    config=_DEFAULT_WF_CONFIG,
                    usage=_SAFE_USAGE,
                    now_utc="2020-06-01T00:00:00Z",
                )
            assert (
                CandidateRepository(conn).get(candidate.candidate_id).state
                == CandidateState.OUT_OF_SAMPLE_PASSED.value
            )

    def test_missing_persisted_config_row_is_rejected(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_wf_config_unseeded", seed_config=False)
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_config_unseeded"
        )
        result = _make_result()

        with pytest.raises(FoldConfinementError):
            evaluate_walk_forward_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                config=_DEFAULT_WF_CONFIG,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_wf_config_unseeded")
        assert reloaded.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert WalkForwardResultRepository(conn).get(candidate.id) is None


class _NoSQLProxy:
    """Duck-typed proxy that raises `AssertionError` on any `execute()`
    call OTHER than the config-binding guard's own legitimate read-only
    `SELECT ... FROM campaign_robustness_configs` -- used to prove the
    aggregate-consistency guard raises before ANY SQL statement runs
    against `conn` beyond that one expected read (task 2.4: zero-
    mutation assertion, extended by the Judgment Day round-1 "Residual
    A" closure, which adds exactly ONE legitimate read-only lookup
    ahead of the aggregate guard -- see `_validate_walk_forward_config_
    binding()`)."""

    def __init__(self, real_conn: sqlite3.Connection) -> None:
        self._real = real_conn

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        if "campaign_robustness_configs" in sql and sql.strip().upper().startswith("SELECT"):
            return self._real.execute(sql, params)
        raise AssertionError(
            f"aggregate-consistency guard executed SQL before raising: {sql!r}"
        )

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


class TestAggregateConsistencyGuard:
    """Change `gate-aggregate-trust-hardening`: `_validate_walk_forward_
    aggregates()` recomputes `build_walk_forward_result()` from the
    supplied result's own `fold_windows`/`fold_results` and rejects with
    `AggregateMismatchError` on any mismatch, before any mutation."""

    def test_honest_result_matches_recompute_and_proceeds_no_false_reject(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_wf_agg_honest")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_agg_honest"
        )
        result = _make_result()

        updated = evaluate_walk_forward_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            config=_DEFAULT_WF_CONFIG,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert updated.state == CandidateState.WALK_FORWARD_PASSED.value

    def test_hand_set_total_net_profit_rejected_before_any_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_wf_agg_total")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_agg_total"
        )
        honest = _make_result()
        tampered = dataclasses.replace(honest, total_net_profit=honest.total_net_profit + 1.0)

        with pytest.raises(AggregateMismatchError):
            evaluate_walk_forward_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=tampered,
                config=_DEFAULT_WF_CONFIG,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_wf_agg_total")
        assert reloaded.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert WalkForwardResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False

    @pytest.mark.parametrize(
        "field, tamper",
        [
            ("n_folds", lambda r: r.n_folds + 1),
            # `fold_windows` is NOT in this table any more (change
            # `audit-queue-hardening`): dropping a window no longer
            # reaches the aggregate guard, because the earlier
            # regenerate-and-compare guard recognises it as not the
            # set this campaign generates and refuses with the more
            # specific `WalkForwardEvidenceError`. That case is
            # covered by `TestForgedFoldWindowsAreRefused` below.
            (
                "fold_results",
                lambda r: r.fold_results[:-1]
                + (
                    dataclasses.replace(
                        r.fold_results[-1], net_profit=r.fold_results[-1].net_profit + 1.0
                    ),
                ),
            ),
            ("profitable_fold_fraction", lambda r: r.profitable_fold_fraction + 0.01),
            ("max_fold_profit_share", lambda r: r.max_fold_profit_share + 0.01),
            ("worst_fold_net_profit", lambda r: r.worst_fold_net_profit - 1.0),
        ],
    )
    def test_each_remaining_field_tampered_individually_rejected(
        self, conn: sqlite3.Connection, field: str, tamper
    ) -> None:
        campaign = _make_campaign(conn, campaign_id=f"camp_wf_agg_{field}")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id=f"cand_wf_agg_{field}"
        )
        honest = _make_result()
        tampered = dataclasses.replace(honest, **{field: tamper(honest)})

        with pytest.raises(AggregateMismatchError):
            evaluate_walk_forward_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=tampered,
                config=_DEFAULT_WF_CONFIG,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get(f"cand_wf_agg_{field}")
        assert reloaded.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert WalkForwardResultRepository(conn).get(candidate.id) is None

    def test_guard_runs_before_transaction_zero_sql_executed(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_wf_agg_zero_sql")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_agg_zero_sql"
        )
        honest = _make_result()
        tampered = dataclasses.replace(honest, total_net_profit=honest.total_net_profit + 1.0)
        proxy = _NoSQLProxy(conn)

        with pytest.raises(AggregateMismatchError):
            evaluate_walk_forward_gate(
                proxy,
                campaign=campaign,
                candidate=candidate,
                result=tampered,
                config=_DEFAULT_WF_CONFIG,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

    def test_empty_fold_results_bypassing_builder_launders_fold_window_error(
        self, conn: sqlite3.Connection
    ) -> None:
        """A `WalkForwardResult` constructed directly (bypassing
        `build_walk_forward_result()`) with an empty `fold_results` --
        the guard's internal recompute raises `FoldWindowError`,
        laundered to `AggregateMismatchError`, never leaking
        `FoldWindowError`."""
        campaign = _make_campaign(conn, campaign_id="camp_wf_agg_empty_folds")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_agg_empty_folds"
        )
        # Change `audit-queue-hardening`: the windows must be the REAL
        # generated ones. An empty `fold_windows` now trips the earlier
        # regenerate-and-compare guard, which would leave this test
        # asserting that guard instead of the laundering path it was
        # written for. Empty `fold_results` alongside REAL windows still
        # makes the recompute raise `FoldWindowError`, so the claim under
        # test -- that it never leaks -- is exercised exactly as before.
        crafted_result = WalkForwardResult(
            n_folds=0,
            fold_windows=generate_fold_windows(
                campaign.train_start_utc, campaign.oos_start_utc, _DEFAULT_WF_CONFIG
            ),
            fold_results=(),
            total_net_profit=0.0,
            profitable_fold_fraction=0.0,
            max_fold_profit_share=0.0,
            worst_fold_net_profit=0.0,
        )

        with pytest.raises(AggregateMismatchError):
            evaluate_walk_forward_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=crafted_result,
                config=_DEFAULT_WF_CONFIG,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_wf_agg_empty_folds")
        assert reloaded.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert WalkForwardResultRepository(conn).get(candidate.id) is None

    def test_honest_result_with_nan_field_not_falsely_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        """Fix 2 (resilience WARNING): plain `!=` comparison would
        falsely flag a byte-identical NaN-carrying field as a mismatch
        (`nan != nan`). Placing a `NaN` profit FIRST in the fold list
        makes `min()`/`sum()` propagate it deterministically into
        `worst_fold_net_profit`/`total_net_profit` -- since the
        recompute runs `build_walk_forward_result()` over the SAME
        `fold_windows`/`fold_results` the supplied result already
        carries, the recompute lands on the exact same NaN in the same
        field, and the NaN-aware guard must NOT raise
        `AggregateMismatchError` for that."""
        campaign = _make_campaign(conn, campaign_id="camp_wf_agg_nan_honest")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_agg_nan_honest"
        )
        result = _make_result(profits=[float("nan"), 200.0, 150.0, -50.0, -20.0])
        assert math.isnan(result.worst_fold_net_profit)
        assert math.isnan(result.total_net_profit)

        # Must not raise AggregateMismatchError -- the criterion itself
        # rejects (NaN > 0 is False), which is an unrelated, expected
        # outcome, not a false aggregate-mismatch report.
        updated = evaluate_walk_forward_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            config=_DEFAULT_WF_CONFIG,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )
        assert updated.state == CandidateState.CANDIDATE_REJECTED.value

    def test_nan_vs_finite_tamper_still_rejected(self, conn: sqlite3.Connection) -> None:
        """Fix 2's counterpart: a NaN-vs-finite tamper on the SAME field
        the previous test proved is NaN-aware-tolerant must still be
        caught -- the NaN-aware equality is not a blanket tolerance."""
        campaign = _make_campaign(conn, campaign_id="camp_wf_agg_nan_tamper")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_agg_nan_tamper"
        )
        honest = _make_result(profits=[float("nan"), 200.0, 150.0, -50.0, -20.0])
        assert math.isnan(honest.worst_fold_net_profit)
        tampered = dataclasses.replace(honest, worst_fold_net_profit=-999.0)

        with pytest.raises(AggregateMismatchError):
            evaluate_walk_forward_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=tampered,
                config=_DEFAULT_WF_CONFIG,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_wf_agg_nan_tamper")
        assert reloaded.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert WalkForwardResultRepository(conn).get(candidate.id) is None


class TestBuildWalkForwardResultRejectsStructuralMismatch:
    """Fix 1: `build_walk_forward_result()` requires `fold_windows` and
    `fold_results` to correspond one-to-one, so the malformed
    confined-or-empty-`fold_windows`-with-non-empty-`fold_results` shape
    can never be constructed via the sanctioned builder in the first
    place."""

    def test_empty_fold_windows_with_non_empty_fold_results_rejected(self) -> None:
        fold_result = FoldResult(
            index=0,
            from_date="2020-01-02",
            to_date="2020-02-06",
            net_profit=100.0,
            profit_factor=1.5,
            expected_payoff=10.0,
            total_trades=10,
            max_drawdown=10.0,
            max_drawdown_percent=1.0,
        )

        with pytest.raises(WalkForwardError, match="fold_windows"):
            build_walk_forward_result((), (fold_result,))


class TestFailLoudInsideOpenTransaction:
    """Task 12.4: `conn` already `in_transaction` -> raises immediately
    before any statement."""

    def test_raises_runtime_error_when_conn_already_in_transaction(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_wf_nested_guard")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_nested_guard"
        )
        result = _make_result()

        with db.transaction(conn):
            with pytest.raises(RuntimeError, match="must be called OUTSIDE"):
                evaluate_walk_forward_gate(
                    conn,
                    campaign=campaign,
                    candidate=candidate,
                    result=result,
                    config=_DEFAULT_WF_CONFIG,
                    usage=_SAFE_USAGE,
                    now_utc="2020-06-01T00:00:00Z",
                )

        reloaded = CandidateRepository(conn).get("cand_wf_nested_guard")
        assert reloaded.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert WalkForwardResultRepository(conn).get(candidate.id) is None


class TestGatePass:
    """Task 12.5: candidate in OUT_OF_SAMPLE_PASSED, passing fold
    results, no override -> WALK_FORWARD_PASSED + walk_forward_results
    row."""

    def test_passing_result_transitions_to_walk_forward_passed(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_wf_pass")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_pass"
        )
        result = _make_result()

        updated = evaluate_walk_forward_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            config=_DEFAULT_WF_CONFIG,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert updated.state == CandidateState.WALK_FORWARD_PASSED.value
        reloaded = CandidateRepository(conn).get("cand_wf_pass")
        assert reloaded.state == CandidateState.WALK_FORWARD_PASSED.value

        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        candidate_logs = [log for log in logs if log.candidate_id == candidate.id]
        assert len(candidate_logs) == 1
        assert candidate_logs[0].from_state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert candidate_logs[0].to_state == CandidateState.WALK_FORWARD_PASSED.value

        wf_row = WalkForwardResultRepository(conn).get(candidate.id)
        assert wf_row is not None
        assert wf_row.passed is True
        assert wf_row.profitable_fold_fraction == result.profitable_fold_fraction
        assert wf_row.max_fold_profit_share == result.max_fold_profit_share

        reloaded_campaign = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign.state == "ACTIVE"


class TestGateReject:
    """Task 12.6: failing fold results -> CANDIDATE_REJECTED +
    CAMPAIGN_REJECTED, walk_forward_results.passed=0 recorded."""

    def test_failing_result_rejects_candidate_and_campaign(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_wf_reject")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_reject"
        )
        result = _make_result(profits=[1000.0, -10.0, -10.0, -10.0, -10.0])

        updated = evaluate_walk_forward_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            config=_DEFAULT_WF_CONFIG,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert updated.state == CandidateState.CANDIDATE_REJECTED.value
        reloaded_candidate = CandidateRepository(conn).get("cand_wf_reject")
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

        wf_row = WalkForwardResultRepository(conn).get(candidate.id)
        assert wf_row is not None
        assert wf_row.passed is False


class TestGateAtomicity:
    """Task 12.7: mid-write failure after candidate UPDATE +
    transition_log append -> full rollback, candidate stays
    OUT_OF_SAMPLE_PASSED, retry succeeds with exactly one evidence row."""

    def test_failure_after_candidate_update_rolls_back_everything_and_retry_succeeds(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_wf_atomic_1")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_atomic_1"
        )
        result = _make_result(profits=[1000.0, -10.0, -10.0, -10.0, -10.0])  # would REJECT
        proxy = _FailAfterSQLProxy(conn, fail_after_substring="UPDATE candidates SET state")

        with pytest.raises(RuntimeError, match="simulated failure after"):
            evaluate_walk_forward_gate(
                proxy,
                campaign=campaign,
                candidate=candidate,
                result=result,
                config=_DEFAULT_WF_CONFIG,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        assert conn.in_transaction is False
        reloaded_candidate = CandidateRepository(conn).get("cand_wf_atomic_1")
        assert reloaded_candidate.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        reloaded_campaign = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign.state == "ACTIVE"
        assert WalkForwardResultRepository(conn).get(candidate.id) is None
        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert len(logs) == 0

        updated = evaluate_walk_forward_gate(
            conn,
            campaign=campaign,
            candidate=reloaded_candidate,
            result=result,
            config=_DEFAULT_WF_CONFIG,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:01Z",
        )
        assert updated.state == CandidateState.CANDIDATE_REJECTED.value
        reloaded_after_retry = CandidateRepository(conn).get("cand_wf_atomic_1")
        assert reloaded_after_retry.state == CandidateState.CANDIDATE_REJECTED.value
        assert WalkForwardResultRepository(conn).get(candidate.id) is not None
        logs_after_retry = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        candidate_logs = [log for log in logs_after_retry if log.candidate_id == candidate.id]
        assert len(candidate_logs) == 1

    def test_failure_inside_result_insert_rolls_back_candidate_too_on_pass_path(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_wf_atomic_2")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_atomic_2"
        )
        result = _make_result()  # would PASS
        proxy = _FailAfterSQLProxy(conn, fail_after_substring="INSERT INTO walk_forward_results")

        with pytest.raises(RuntimeError, match="simulated failure after"):
            evaluate_walk_forward_gate(
                proxy,
                campaign=campaign,
                candidate=candidate,
                result=result,
                config=_DEFAULT_WF_CONFIG,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        assert conn.in_transaction is False
        reloaded_candidate = CandidateRepository(conn).get("cand_wf_atomic_2")
        assert reloaded_candidate.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert WalkForwardResultRepository(conn).get(candidate.id) is None
        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert len(logs) == 0

        updated = evaluate_walk_forward_gate(
            conn,
            campaign=campaign,
            candidate=reloaded_candidate,
            result=result,
            config=_DEFAULT_WF_CONFIG,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:01Z",
        )
        assert updated.state == CandidateState.WALK_FORWARD_PASSED.value


class TestOOSLockAndStateBindingPreserved:
    """Task 12.8: no new states/edges, gate never writes/re-writes
    oos_results."""

    def test_gate_does_not_touch_oos_results(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_wf_oos_lock")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_oos_lock"
        )
        oos_count_before = conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0]
        result = _make_result()

        evaluate_walk_forward_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=result,
            config=_DEFAULT_WF_CONFIG,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )

        oos_count_after = conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0]
        assert oos_count_after == oos_count_before

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE oos_results SET passed = 0 WHERE candidate_id = ?", (candidate.id,)
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM oos_results WHERE candidate_id = ?", (candidate.id,))

    def test_candidate_not_at_out_of_sample_passed_is_refused_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_wf_wrong_state")
        candidate = CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand_wf_wrong_state",
            params_json="{}",
            generation=1,
            parameter_count=5,
            complexity_score=1.0,
            created_at_utc="2020-01-01T00:00:00Z",
        )
        result = _make_result()

        with pytest.raises(IllegalTransitionError):
            evaluate_walk_forward_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                config=_DEFAULT_WF_CONFIG,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_wf_wrong_state")
        assert reloaded.state == "IDEA"
        assert WalkForwardResultRepository(conn).get(candidate.id) is None
        assert conn.in_transaction is False


class TestGateEnforcesCampaignLimits:
    def test_usage_exceeding_a_limit_raises_and_rejects_campaign_candidate_untouched(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_wf_limits_exceeded")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_limits_exceeded"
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
            evaluate_walk_forward_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=result,
                config=_DEFAULT_WF_CONFIG,
                usage=over_limit_usage,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded_campaign = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign.state == "CAMPAIGN_REJECTED"
        reloaded_candidate = CandidateRepository(conn).get("cand_wf_limits_exceeded")
        assert reloaded_candidate.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert WalkForwardResultRepository(conn).get(candidate.id) is None
        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert len(logs) == 1
        assert logs[0].candidate_id is None
        assert logs[0].reason == "limit:max_candidates"
        assert conn.in_transaction is False


class TestForgedFoldWindowsAreRefused:
    """Change `audit-queue-hardening`, mirroring
    `sensitivity_gate`'s own FIX 2 regenerate-and-compare guard.

    The confinement guard checks each window is non-inverted and inside
    `[train_start, oos_start)`. It never regenerated, and nothing checked
    fold COUNT, LENGTH, DISJOINTNESS or COVERAGE -- so five copies of ONE
    cherry-picked in-sample week satisfied it perfectly and drove a
    candidate to `WALK_FORWARD_PASSED`, with the forged windows persisted
    verbatim. Whatever that measures, it is not walk-forward: the whole
    point is DISJOINT successive periods.
    """

    def _forged(self, honest: tuple) -> tuple:
        """Every window replaced by a copy of the FIRST one. Each is
        individually confined and non-inverted, which is exactly why the
        old guard let them through."""
        first = honest[0]
        return tuple(replace(first, index=i) for i in range(len(honest)))

    def test_five_identical_windows_are_refused(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_wf_forged")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_forged"
        )
        honest_result = _make_result()
        honest = honest_result.fold_windows
        forged = self._forged(honest)
        # The forgery is individually confined -- the old guard's whole
        # test -- and only its RELATIONSHIP to the campaign is wrong.
        assert all(w.from_date <= w.to_date for w in forged)
        assert len({(w.from_date, w.to_date) for w in forged}) == 1

        crafted = replace(honest_result, fold_windows=forged)

        with pytest.raises(WalkForwardEvidenceError, match="not the ones"):
            evaluate_walk_forward_gate(
                conn,
                campaign=campaign,
                candidate=candidate,
                result=crafted,
                config=_DEFAULT_WF_CONFIG,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_wf_forged")
        assert reloaded.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert WalkForwardResultRepository(conn).get(candidate.id) is None

    def test_the_honest_windows_are_still_accepted(self, conn: sqlite3.Connection) -> None:
        """The discrimination half: a guard that refused every result
        would pass the test above while blocking the real pipeline. The
        honest driver always generates these exact windows."""
        campaign = _make_campaign(conn, campaign_id="camp_wf_honest")
        candidate = _make_candidate_at_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_honest"
        )
        evaluate_walk_forward_gate(
            conn,
            campaign=campaign,
            candidate=candidate,
            result=_make_result(),
            config=_DEFAULT_WF_CONFIG,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert CandidateRepository(conn).get("cand_wf_honest").state == (
            CandidateState.WALK_FORWARD_PASSED.value
        )
