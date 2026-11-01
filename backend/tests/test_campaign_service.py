"""Tests for `rtb.campaign.service` (PR3, Phase 5 of change
`phase-4-campaign-state-machine`) -- the OOS write-once "one look"
service, the load-bearing invariant slice.

Mandatory RED tests (task 5.1, plus the user-mandated Judgment-Day
proof list): written before `rtb/campaign/service.py` existed. At that
point every test in this file failed at collection
(`ModuleNotFoundError: No module named 'rtb.campaign.service'`). They
now pass against the implementation.

Covers spec `oos-write-once-lock`, requirements "The Locked OOS May Be
Evaluated At Most Once Per Campaign", "Touching the OOS Closes
Candidate Generation for the Campaign", "An Evaluated Candidate Is
Immutable", and "OOS Result Rows Are Write-Once at the Database Layer";
and spec `campaign-state-machine`, requirement "Pre-OOS Failures Are
Per-Candidate; Post-OOS-Touch Failures Reject the Campaign" (OOS
failure branch).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from rtb.campaign import machine
from rtb.campaign.errors import (
    BacktestLineageMismatchError,
    CampaignClosedError,
    CandidateOwnershipError,
    IllegalTransitionError,
    OOSWriteOnceViolationError,
    StaleCandidateStateError,
)
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.service import (
    guard_candidate_generation_allowed,
    guard_candidate_mutable,
    record_oos_result,
)
from rtb.campaign.states import CampaignState, CandidateState
from rtb.causality import CausalityPreconditionError
from rtb.storage import db, schema
from rtb.storage.campaigns import CampaignRepository, CandidateRepository, OOSResultRepository
from rtb.storage.errors import OOSWriteOnceViolationError as StorageOOSWriteOnceViolationError

_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}

# Usage well within every limit above -- the limits guard never fires
# unless a test deliberately constructs a violating CampaignUsage.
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


def _make_campaign(
    conn: sqlite3.Connection, *, campaign_id: str = "camp_s", oos_promotion_policy=None
):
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
        oos_promotion_policy=oos_promotion_policy,
    )


_POST_OOS_STATES = frozenset(
    {
        CandidateState.OUT_OF_SAMPLE_PASSED.value,
        CandidateState.WALK_FORWARD_PASSED.value,
        CandidateState.SENSITIVITY_PASSED.value,
        CandidateState.MONTE_CARLO_PASSED.value,
        CandidateState.APPROVED_FOR_DEMO.value,
    }
)


def _make_candidate_at_state(
    conn: sqlite3.Connection, campaign_row_id: int, *, candidate_id: str, state: str
):
    """Test-only construction of a candidate directly AT `state`.
    `CandidateRepository.create()` only accepts the legitimate initial
    state (`IDEA`, Judgment Day ROUND-2 FIX 1/2) -- so this inserts at
    `IDEA` and, if `state` differs, force-sets it via a raw `UPDATE`,
    seeding a matching `passed=1` `oos_results` row FIRST when `state`
    is one of the post-OOS states (FIX 4 requires that same-campaign/
    -candidate evidence for ALL post-OOS states, not just
    `OUT_OF_SAMPLE_PASSED`). Change `phase-4b-resilience-hardening`
    (WU-4) migration 003 additionally requires the candidate to be
    OPTIMIZED (and owned by this same campaign, already true here) AT
    THE MOMENT of the `oos_results` INSERT -- so this force-sets the
    candidate to `OPTIMIZED` via a raw `UPDATE` immediately before
    seeding that row, mirroring exactly what the legitimate
    `record_oos_result()` path does."""
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign_row_id,
        candidate_id=candidate_id,
        params_json='{"period": 14}',
        generation=1,
        parameter_count=5,
        complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
    )
    if state == candidate.state:
        return candidate
    if state in _POST_OOS_STATES or state == CandidateState.OPTIMIZED.value:
        # Migration 010 (change `phase-9b-candidate-optimization`)
        # requires a same-candidate passed=1 optimization_results row
        # BEFORE the candidate ever enters OPTIMIZED -- seeded here,
        # mirroring `evaluate_optimization_gate()`'s own
        # insert-before-update ordering.
        conn.execute(
            "UPDATE candidates SET state = 'BACKTESTED' WHERE id = ?", (candidate.id,)
        )
        conn.execute(
            "INSERT INTO optimization_results (candidate_id, pass_number, base_params_json, "
            "grid_points_json, grid_metrics_json, scores_json, objective_name, best_index, "
            "best_params_json, best_score, evaluation_from_utc, evaluation_to_utc, passed, "
            "recorded_at_utc) VALUES (?, 1, '{}', '[]', '[]', '[]', "
            "'net_profit_over_max_drawdown', 0, '{}', 1.0, '2020-01-01', '2020-06-30', 1, "
            "'2020-01-01T00:00:00Z')",
            (candidate.id,),
        )
        conn.execute(
            "UPDATE candidates SET state = 'OPTIMIZED' WHERE id = ?", (candidate.id,)
        )
    if state in _POST_OOS_STATES:
        conn.execute(
            "INSERT INTO oos_results (campaign_id, candidate_id, backtest_id, passed, "
            "metrics_json, recorded_at_utc) VALUES (?, ?, NULL, 1, '{}', "
            "'2020-01-01T00:00:00Z')",
            (campaign_row_id, candidate.id),
        )
    conn.execute("UPDATE candidates SET state = ? WHERE id = ?", (state, candidate.id))
    conn.commit()
    return CandidateRepository(conn).get(candidate_id)


def _make_optimized_candidate(
    conn: sqlite3.Connection, campaign_row_id: int, *, candidate_id: str = "cand_s"
):
    return _make_candidate_at_state(
        conn, campaign_row_id, candidate_id=candidate_id, state=CandidateState.OPTIMIZED.value
    )


def test_direct_oos_writer_refuses_unauthenticated_profile(conn: sqlite3.Connection) -> None:
    campaign = _make_campaign(conn, campaign_id="causal-bypass")
    candidate = _make_optimized_candidate(conn, campaign.id, candidate_id="causal-candidate")
    conn.execute("INSERT INTO tester_execution_profiles VALUES "
                 "(1,1,4,'{}',?,'now')", ("1" * 64,))
    conn.execute("INSERT INTO campaign_execution_profiles VALUES (1,?,1,'now')", (campaign.id,))
    with pytest.raises(CausalityPreconditionError, match="authority or runtime profile"):
        record_oos_result(
            conn, campaign=campaign, candidate=candidate, usage=_SAFE_USAGE, passed=True,
            backtest_id=None, metrics_json="{}", now_utc="2022-02-01T00:00:00Z",
        )
    assert OOSResultRepository(conn).get(campaign.id) is None


def test_positive_inconclusive_records_a_locked_nonpass(conn: sqlite3.Connection) -> None:
    from rtb.campaign.professional_gates import (
        OOSPromotionResult,
        oos_decision_metrics_json,
    )
    from rtb.oos_metrics import (
        EvidenceVerdict,
        OOSPromotionFailureCode,
        OOSPromotionPolicy,
        OOSSignificanceEvidence,
    )

    campaign = _make_campaign(
        conn, oos_promotion_policy=OOSPromotionPolicy.current_professional()
    )
    candidate = _make_optimized_candidate(conn, campaign.id)
    significance = OOSSignificanceEvidence(100, 55, 1.0, 55.0, 50.0, 45.0, 65.0, True, "crosses")
    metrics = oos_decision_metrics_json(
        '{"total_net_profit":100}',
        result=OOSPromotionResult(
            EvidenceVerdict.POSITIVE_INCONCLUSIVE,
            (OOSPromotionFailureCode.SIGNIFICANCE_CROSSES,), significance,
        ),
        policy=OOSPromotionPolicy(4, 5, 0.0, 20.0, 0.5, 0.6, 0.5),
        search_cost=1,
    )
    updated, result = record_oos_result(
        conn, campaign=campaign, candidate=candidate, usage=_SAFE_USAGE, passed=False,
        backtest_id=None, metrics_json=metrics, now_utc="2022-02-01T00:00:00Z",
        positive_inconclusive=True,
    )
    assert updated.state == "CANDIDATE_POSITIVE_INCONCLUSIVE"
    assert result.passed is False and result.metrics_json == metrics
    assert CampaignRepository(conn).get(campaign.campaign_id).state == "ACTIVE"
    assert OOSResultRepository(conn).locked(campaign.id)


@pytest.mark.parametrize("pinned", ["v3", "none"])
def test_positive_inconclusive_requires_a_v4_pinned_campaign(
    conn: sqlite3.Connection, pinned: str
) -> None:
    from rtb.campaign.professional_gates import OOSPromotionResult, oos_decision_metrics_json
    from rtb.oos_metrics import (
        EvidenceVerdict,
        OOSPromotionFailureCode,
        OOSPromotionPolicy,
        OOSSignificanceEvidence,
    )

    campaign = _make_campaign(
        conn,
        oos_promotion_policy=(
            OOSPromotionPolicy.calibrated_defaults() if pinned == "v3" else None
        ),
    )
    candidate = _make_optimized_candidate(conn, campaign.id)
    significance = OOSSignificanceEvidence(100, 55, 1.0, 55.0, 50.0, 45.0, 65.0, True, "crosses")
    metrics = oos_decision_metrics_json(
        '{"total_net_profit":100}',
        result=OOSPromotionResult(
            EvidenceVerdict.POSITIVE_INCONCLUSIVE,
            (OOSPromotionFailureCode.SIGNIFICANCE_CROSSES,), significance,
        ),
        policy=OOSPromotionPolicy.current_professional(),
        search_cost=1,
    )
    with pytest.raises(ValueError, match="pinned to professional OOS promotion v4"):
        record_oos_result(
            conn, campaign=campaign, candidate=candidate, usage=_SAFE_USAGE, passed=False,
            backtest_id=None, metrics_json=metrics, now_utc="2022-02-01T00:00:00Z",
            positive_inconclusive=True,
        )
    assert OOSResultRepository(conn).get(campaign.id) is None
    assert CandidateRepository(conn).get(candidate.candidate_id).state == "OPTIMIZED"


def test_positive_inconclusive_envelope_cannot_be_recorded_as_rejection(
    conn: sqlite3.Connection,
) -> None:
    from rtb.campaign.professional_gates import (
        OOSPromotionResult,
        oos_decision_metrics_json,
    )
    from rtb.oos_metrics import (
        EvidenceVerdict,
        OOSPromotionFailureCode,
        OOSPromotionPolicy,
        OOSSignificanceEvidence,
    )

    campaign = _make_campaign(conn)
    candidate = _make_optimized_candidate(conn, campaign.id)
    significance = OOSSignificanceEvidence(100, 55, 1.0, 55.0, 50.0, 45.0, 65.0, True, "crosses")
    metrics = oos_decision_metrics_json(
        '{"total_net_profit":100}',
        result=OOSPromotionResult(
            EvidenceVerdict.POSITIVE_INCONCLUSIVE,
            (OOSPromotionFailureCode.SIGNIFICANCE_CROSSES,), significance,
        ),
        policy=OOSPromotionPolicy(4, 5, 0.0, 20.0, 0.5, 0.6, 0.5),
        search_cost=1,
    )
    with pytest.raises(ValueError, match="positive_inconclusive=True"):
        record_oos_result(
            conn, campaign=campaign, candidate=candidate, usage=_SAFE_USAGE, passed=False,
            backtest_id=None, metrics_json=metrics, now_utc="2022-02-01T00:00:00Z",
        )
    assert OOSResultRepository(conn).get(campaign.id) is None
    assert CandidateRepository(conn).get(candidate.candidate_id).state == "OPTIMIZED"
    assert CampaignRepository(conn).get(campaign.campaign_id).state == "ACTIVE"


class TestOneLookRecordsExactlyOnce:
    """Spec `oos-write-once-lock`, requirement "The Locked OOS May Be
    Evaluated At Most Once Per Campaign" -- the SINGLE "one look" entry,
    the ONLY way a candidate enters `OUT_OF_SAMPLE_PASSED`."""

    def test_first_evaluation_succeeds_and_enters_out_of_sample_passed(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_one_look")
        candidate = _make_optimized_candidate(conn, campaign.id)

        updated, oos_result = record_oos_result(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=_SAFE_USAGE,
            passed=True,
            backtest_id=None,
            metrics_json="{}",
            now_utc="2022-02-01T00:00:00Z",
        )

        assert updated.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert oos_result.campaign_id == campaign.id
        assert oos_result.candidate_id == candidate.id
        assert oos_result.passed is True
        assert OOSResultRepository(conn).locked(campaign.id) is True

    def test_second_record_for_same_campaign_refused_at_service_guard(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_second_look")
        candidate1 = _make_optimized_candidate(conn, campaign.id, candidate_id="cand_first")
        candidate2 = _make_optimized_candidate(conn, campaign.id, candidate_id="cand_second")
        record_oos_result(
            conn,
            campaign=campaign,
            candidate=candidate1,
            usage=_SAFE_USAGE,
            passed=True,
            backtest_id=None,
            metrics_json="{}",
            now_utc="2022-02-01T00:00:00Z",
        )

        with pytest.raises(OOSWriteOnceViolationError):
            record_oos_result(
                conn,
                campaign=campaign,
                candidate=candidate2,
                usage=_SAFE_USAGE,
                passed=True,
                backtest_id=None,
                metrics_json="{}",
                now_utc="2022-02-02T00:00:00Z",
            )

        # No second oos_results row exists.
        count = conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0]
        assert count == 1
        # candidate2 was never advanced past OPTIMIZED.
        reloaded = CandidateRepository(conn).get("cand_second")
        assert reloaded.state == CandidateState.OPTIMIZED.value

    def test_second_record_also_refused_at_the_database_layer_directly(
        self, conn: sqlite3.Connection
    ) -> None:
        """Proves the DB itself (UNIQUE(campaign_id) + the
        `oos_results_one_per_campaign` trigger) would reject a second
        write for this campaign even bypassing `record_oos_result()`
        entirely -- both enforcement layers are exercised, not just the
        service guard."""
        campaign = _make_campaign(conn, campaign_id="camp_second_look_raw")
        candidate1 = _make_optimized_candidate(conn, campaign.id, candidate_id="cand_raw_1")
        candidate2 = _make_optimized_candidate(conn, campaign.id, candidate_id="cand_raw_2")
        record_oos_result(
            conn,
            campaign=campaign,
            candidate=candidate1,
            usage=_SAFE_USAGE,
            passed=True,
            backtest_id=None,
            metrics_json="{}",
            now_utc="2022-02-01T00:00:00Z",
        )

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO oos_results "
                "(campaign_id, candidate_id, backtest_id, passed, metrics_json, "
                "recorded_at_utc) VALUES (?, ?, ?, ?, ?, ?)",
                (campaign.id, candidate2.id, None, 1, "{}", "2022-02-03T00:00:00Z"),
            )

    def test_retry_of_same_candidate_identical_inputs_also_refused(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_retry")
        candidate = _make_optimized_candidate(conn, campaign.id)
        record_oos_result(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=_SAFE_USAGE,
            passed=True,
            backtest_id=None,
            metrics_json="{}",
            now_utc="2022-02-01T00:00:00Z",
        )

        with pytest.raises(OOSWriteOnceViolationError):
            record_oos_result(
                conn,
                campaign=campaign,
                candidate=candidate,
                usage=_SAFE_USAGE,
                passed=True,
                backtest_id=None,
                metrics_json="{}",
                now_utc="2022-02-01T00:00:00Z",
            )


class TestGenerationRefusedAfterOOSLock:
    """Spec `oos-write-once-lock`, requirement "Touching the OOS Closes
    Candidate Generation for the Campaign" -- regardless of pass/fail."""

    @pytest.mark.parametrize("passed", [True, False])
    def test_guard_refuses_new_generation_after_oos_recorded(
        self, conn: sqlite3.Connection, passed: bool
    ) -> None:
        campaign = _make_campaign(conn, campaign_id=f"camp_gen_refused_{passed}")
        candidate = _make_optimized_candidate(conn, campaign.id, candidate_id=f"cand_gen_{passed}")
        record_oos_result(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=_SAFE_USAGE,
            passed=passed,
            backtest_id=None,
            metrics_json="{}",
            now_utc="2022-02-01T00:00:00Z",
        )
        reloaded_campaign = CampaignRepository(conn).get(campaign.campaign_id)

        with pytest.raises(CampaignClosedError):
            guard_candidate_generation_allowed(conn, reloaded_campaign)

    def test_candidate_repository_create_also_refuses_after_oos_recorded(
        self, conn: sqlite3.Connection
    ) -> None:
        """PR1's repository-layer + trigger guard independently proves
        the same closure -- this service does not weaken it."""
        campaign = _make_campaign(conn, campaign_id="camp_gen_repo_refused")
        candidate = _make_optimized_candidate(conn, campaign.id, candidate_id="cand_gen_repo")
        record_oos_result(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=_SAFE_USAGE,
            passed=True,
            backtest_id=None,
            metrics_json="{}",
            now_utc="2022-02-01T00:00:00Z",
        )

        with pytest.raises(StorageOOSWriteOnceViolationError):
            CandidateRepository(conn).create(
                campaign_id=campaign.id,
                candidate_id="cand_gen_new_after_lock",
                params_json="{}",
                generation=2,
                parameter_count=5,
                complexity_score=1.0,
                created_at_utc="2022-02-02T00:00:00Z",
            )

    def test_guard_allows_generation_before_any_oos_recorded(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_gen_allowed")
        guard_candidate_generation_allowed(conn, campaign)  # must not raise


class TestCandidateImmutableAfterOwnOOS:
    """Spec `oos-write-once-lock`, requirement "An Evaluated Candidate
    Is Immutable"."""

    def test_service_guard_refuses_mutation_after_oos_recorded(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_immutable_guard")
        candidate = _make_optimized_candidate(conn, campaign.id, candidate_id="cand_immutable")
        record_oos_result(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=_SAFE_USAGE,
            passed=True,
            backtest_id=None,
            metrics_json="{}",
            now_utc="2022-02-01T00:00:00Z",
        )
        reloaded = CandidateRepository(conn).get("cand_immutable")

        with pytest.raises(OOSWriteOnceViolationError):
            guard_candidate_mutable(conn, reloaded)

    def test_guard_allows_mutation_before_oos_recorded(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_mutable_ok")
        candidate = _make_optimized_candidate(conn, campaign.id, candidate_id="cand_mutable_ok")

        guard_candidate_mutable(conn, candidate)  # must not raise

    def test_raw_sql_update_of_non_state_column_after_oos_raises_integrity_error(
        self, conn: sqlite3.Connection
    ) -> None:
        """Direct proof the DB-level freeze trigger
        (`candidates_freeze_after_campaign_oos`) rejects the write
        independently of any Python-level guard."""
        campaign = _make_campaign(conn, campaign_id="camp_immutable_raw")
        candidate = _make_optimized_candidate(conn, campaign.id, candidate_id="cand_immutable_raw")
        record_oos_result(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=_SAFE_USAGE,
            passed=True,
            backtest_id=None,
            metrics_json="{}",
            now_utc="2022-02-01T00:00:00Z",
        )

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET params_json = ? WHERE id = ?",
                ('{"period": 999}', candidate.id),
            )


class TestFailedOOSRejectsCampaign:
    """Spec `campaign-state-machine`, requirement "Pre-OOS Failures Are
    Per-Candidate; Post-OOS-Touch Failures Reject the Campaign" -- the
    OOS-failure branch: candidate -> `CANDIDATE_REJECTED`, campaign ->
    `CAMPAIGN_REJECTED`, first-class outcome."""

    def test_failed_oos_moves_candidate_and_campaign_to_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_oos_fail")
        candidate = _make_optimized_candidate(conn, campaign.id, candidate_id="cand_oos_fail")

        updated, oos_result = record_oos_result(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=_SAFE_USAGE,
            passed=False,
            backtest_id=None,
            metrics_json="{}",
            now_utc="2022-02-01T00:00:00Z",
        )

        assert updated.state == CandidateState.CANDIDATE_REJECTED.value
        assert oos_result.passed is False
        reloaded_campaign = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign.state == CampaignState.CAMPAIGN_REJECTED.value

    def test_failed_oos_writes_exactly_two_transition_log_rows(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_oos_fail_log")
        candidate = _make_optimized_candidate(conn, campaign.id, candidate_id="cand_oos_fail_log")

        record_oos_result(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=_SAFE_USAGE,
            passed=False,
            backtest_id=None,
            metrics_json="{}",
            now_utc="2022-02-01T00:00:00Z",
        )

        rows = conn.execute(
            "SELECT candidate_id, to_state FROM transition_log WHERE campaign_id = ? ORDER BY id",
            (campaign.id,),
        ).fetchall()
        assert len(rows) == 2
        assert rows[0][1] == CandidateState.CANDIDATE_REJECTED.value
        assert rows[1] == (None, CampaignState.CAMPAIGN_REJECTED.value)


class TestRestartProofLock:
    """Spec `oos-write-once-lock`, scenario "process restart between
    optimization and OOS evaluation -> repository reads oos_results
    presence from DB" -- lock is DERIVED from row existence, never a
    cached/in-memory flag, and survives a fresh connection/process."""

    def test_campaign_still_oos_closed_after_reconnect(self, tmp_path: Path) -> None:
        db_path = tmp_path / "restart_service.sqlite3"
        conn1 = db.connect(db_path)
        campaign = _make_campaign(conn1, campaign_id="camp_restart_service")
        candidate = _make_optimized_candidate(
            conn1, campaign.id, candidate_id="cand_restart_service"
        )
        record_oos_result(
            conn1,
            campaign=campaign,
            candidate=candidate,
            usage=_SAFE_USAGE,
            passed=True,
            backtest_id=None,
            metrics_json="{}",
            now_utc="2022-02-01T00:00:00Z",
        )
        conn1.close()

        conn2 = db.connect(db_path)  # fresh connection -- no shared state with conn1
        reloaded_campaign = CampaignRepository(conn2).get("camp_restart_service")

        assert OOSResultRepository(conn2).locked(reloaded_campaign.id) is True
        with pytest.raises(CampaignClosedError):
            guard_candidate_generation_allowed(conn2, reloaded_campaign)

    def test_no_new_candidate_addable_after_reconnect(self, tmp_path: Path) -> None:
        db_path = tmp_path / "restart_service_gen.sqlite3"
        conn1 = db.connect(db_path)
        campaign = _make_campaign(conn1, campaign_id="camp_restart_gen")
        candidate = _make_optimized_candidate(conn1, campaign.id, candidate_id="cand_restart_gen")
        record_oos_result(
            conn1,
            campaign=campaign,
            candidate=candidate,
            usage=_SAFE_USAGE,
            passed=True,
            backtest_id=None,
            metrics_json="{}",
            now_utc="2022-02-01T00:00:00Z",
        )
        conn1.close()

        conn2 = db.connect(db_path)
        reloaded_campaign = CampaignRepository(conn2).get("camp_restart_gen")

        with pytest.raises(StorageOOSWriteOnceViolationError):
            CandidateRepository(conn2).create(
                campaign_id=reloaded_campaign.id,
                candidate_id="cand_restart_gen_new",
                params_json="{}",
                generation=2,
                parameter_count=5,
                complexity_score=1.0,
                created_at_utc="2022-02-02T00:00:00Z",
            )


class TestServiceIsOnlyPathToOOSPassed:
    """The service is the ONLY way a candidate enters
    `OUT_OF_SAMPLE_PASSED` -- direct `machine.transition()` to that
    state is still refused (PR2's guard is untouched by PR3)."""

    def test_direct_machine_transition_to_oos_passed_still_refused(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_only_path")
        candidate = _make_optimized_candidate(conn, campaign.id, candidate_id="cand_only_path")

        with pytest.raises(OOSWriteOnceViolationError):
            machine.transition(
                conn,
                campaign=campaign,
                candidate=candidate,
                target_state=CandidateState.OUT_OF_SAMPLE_PASSED,
                now_utc="2022-02-01T00:00:00Z",
                usage=_SAFE_USAGE,
                reason="illegal direct attempt",
            )

        # The candidate is untouched -- still OPTIMIZED, not OOS-evaluated.
        reloaded = CandidateRepository(conn).get("cand_only_path")
        assert reloaded.state == CandidateState.OPTIMIZED.value
        assert OOSResultRepository(conn).locked(campaign.id) is False

        # But the service succeeds where the generic machine refuses.
        updated, _ = record_oos_result(
            conn,
            campaign=campaign,
            candidate=reloaded,
            usage=_SAFE_USAGE,
            passed=True,
            backtest_id=None,
            metrics_json="{}",
            now_utc="2022-02-01T00:00:01Z",
        )
        assert updated.state == CandidateState.OUT_OF_SAMPLE_PASSED.value


class TestNonOptimizedCandidateRefused:
    """`record_oos_result()` is only legal from `OPTIMIZED` -- any other
    source state is refused with no mutation (fail-closed, mirroring
    `machine.transition()`'s guard-4 table-lookup discipline).

    `WALK_FORWARD_PASSED` and `APPROVED_FOR_DEMO` are deliberately absent
    from this parametrize list (Judgment Day ROUND-2 FIX 4 ripple): both
    are post-OOS states, so constructing a candidate directly at either
    one now REQUIRES a same-campaign `passed=1` `oos_results` row to
    exist (`_make_candidate_at_state` seeds one). But once that row
    exists, `record_oos_result()`'s guard 2 (OOS lock,
    `OOSWriteOnceViolationError`) fires before guard 4 (candidate state,
    `IllegalTransitionError`) is ever reached -- a different, and already
    separately covered, scenario (see `TestOneLookRecordsExactlyOnce`).
    The "non-OPTIMIZED source refused via guard 4, OOS still unlocked"
    scenario this test targets is no longer constructible for those two
    states, which is exactly FIX 4's intended closure."""

    @pytest.mark.parametrize(
        "state",
        [
            CandidateState.IDEA,
            CandidateState.GENERATED,
            CandidateState.COMPILED,
            CandidateState.SMOKE_TEST_PASSED,
            CandidateState.BACKTESTED,
            CandidateState.CANDIDATE_REJECTED,
        ],
    )
    def test_non_optimized_source_state_refused(
        self, conn: sqlite3.Connection, state: CandidateState
    ) -> None:
        campaign = _make_campaign(conn, campaign_id=f"camp_non_opt_{state.value}")
        candidate = _make_candidate_at_state(
            conn,
            campaign.id,
            candidate_id=f"cand_non_opt_{state.value}",
            state=state.value,
        )

        with pytest.raises(IllegalTransitionError):
            record_oos_result(
                conn,
                campaign=campaign,
                candidate=candidate,
                usage=_SAFE_USAGE,
                passed=True,
                backtest_id=None,
                metrics_json="{}",
                now_utc="2022-02-01T00:00:00Z",
            )

        assert OOSResultRepository(conn).locked(campaign.id) is False


class TestCampaignMustBeActive:
    """Guard 1 (mirrors `machine.transition()`): a non-`ACTIVE` campaign
    refuses `record_oos_result()` regardless of candidate state."""

    def test_campaign_rejected_refuses_oos_recording(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_not_active")
        candidate = _make_optimized_candidate(conn, campaign.id, candidate_id="cand_not_active")
        conn.execute(
            "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,)
        )
        conn.commit()
        reloaded_campaign = CampaignRepository(conn).get("camp_not_active")

        with pytest.raises(CampaignClosedError):
            record_oos_result(
                conn,
                campaign=reloaded_campaign,
                candidate=candidate,
                usage=_SAFE_USAGE,
                passed=True,
                backtest_id=None,
                metrics_json="{}",
                now_utc="2022-02-01T00:00:00Z",
            )

        assert OOSResultRepository(conn).locked(campaign.id) is False


class TestGuard5CandidateOwnership:
    """WU-4 (change `phase-4b-resilience-hardening`, folded-in Phase 4
    Judgment Day residual #2, Engram `rtb-mt5/phase4-judgment-day`):
    `record_oos_result()` asserts `candidate.campaign_id == campaign.id`
    as GUARD 5 -- LAST, after guards 1-4 -- raising the TYPED
    `CandidateOwnershipError` instead of letting a raw
    `sqlite3.IntegrityError` (or, worse, a silently-wrong INSERT tying
    the evidence to the wrong campaign) reach the caller."""

    def test_candidate_from_a_different_campaign_raises_typed_ownership_error(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign_a = _make_campaign(conn, campaign_id="camp_owner_a")
        campaign_b = _make_campaign(conn, campaign_id="camp_owner_b")
        candidate_b = _make_optimized_candidate(conn, campaign_b.id, candidate_id="cand_owner_b")

        with pytest.raises(CandidateOwnershipError):
            record_oos_result(
                conn,
                campaign=campaign_a,
                candidate=candidate_b,
                usage=_SAFE_USAGE,
                passed=True,
                backtest_id=None,
                metrics_json="{}",
                now_utc="2022-02-01T00:00:00Z",
            )

        # No mutation: neither campaign's OOS lock is touched, and the
        # foreign candidate's state is unchanged.
        assert OOSResultRepository(conn).locked(campaign_a.id) is False
        assert OOSResultRepository(conn).locked(campaign_b.id) is False
        reloaded = CandidateRepository(conn).get("cand_owner_b")
        assert reloaded.state == CandidateState.OPTIMIZED.value

    def test_ownership_error_is_typed_not_a_raw_integrity_error(
        self, conn: sqlite3.Connection
    ) -> None:
        """Explicitly proves the mismatch surfaces as the domain-typed
        error, never a raw `sqlite3.IntegrityError` bubbling up from the
        DB layer -- the exact residual the JD flagged."""
        campaign_a = _make_campaign(conn, campaign_id="camp_owner_typed_a")
        campaign_b = _make_campaign(conn, campaign_id="camp_owner_typed_b")
        candidate_b = _make_optimized_candidate(
            conn, campaign_b.id, candidate_id="cand_owner_typed_b"
        )

        try:
            record_oos_result(
                conn,
                campaign=campaign_a,
                candidate=candidate_b,
                usage=_SAFE_USAGE,
                passed=True,
                backtest_id=None,
                metrics_json="{}",
                now_utc="2022-02-01T00:00:00Z",
            )
            pytest.fail("expected CandidateOwnershipError")
        except sqlite3.IntegrityError:
            pytest.fail("ownership mismatch leaked as a raw sqlite3.IntegrityError")
        except CandidateOwnershipError:
            pass


class TestLegitimateOwnedOptimizedCandidateStillWorksRegression:
    """WU-4 regression guard: guard 5 must not disturb the legitimate
    one-look path -- an OPTIMIZED candidate genuinely owned by the SAME
    campaign still records successfully end-to-end (oos_results row +
    candidate advance + audit log), exactly as before this change."""

    def test_same_campaign_optimized_candidate_still_records_successfully(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_owner_legit")
        candidate = _make_optimized_candidate(conn, campaign.id, candidate_id="cand_owner_legit")

        updated, oos_result = record_oos_result(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=_SAFE_USAGE,
            passed=True,
            backtest_id=None,
            metrics_json="{}",
            now_utc="2022-02-01T00:00:00Z",
        )

        assert updated.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert oos_result.campaign_id == campaign.id
        assert oos_result.candidate_id == candidate.id
        assert OOSResultRepository(conn).locked(campaign.id) is True
        rows = conn.execute(
            "SELECT to_state FROM transition_log WHERE campaign_id = ? ORDER BY id",
            (campaign.id,),
        ).fetchall()
        assert rows == [(CandidateState.OUT_OF_SAMPLE_PASSED.value,)]


def _connect_with_race(race_candidate_ids: list[int]) -> sqlite3.Connection:
    """A connection whose `.execute()` simulates a concurrent writer:
    immediately after the `oos_results` INSERT this same call issues (the
    one `record_oos_result()` performs FIRST, in its own transaction),
    this injects an extra `UPDATE candidates SET state = ...` for the
    candidate id in `race_candidate_ids` -- BEFORE `record_oos_result()`'s
    own subsequent compare-and-swap `UPDATE candidates ... WHERE state =
    ?` runs. `race_candidate_ids` is consumed (emptied) after firing once,
    so this only races the very next matching INSERT. Built via a
    `sqlite3.Connection` subclass (rather than monkeypatching `.execute`
    directly, which `sqlite3.Connection` instances refuse -- the attribute
    is read-only) with the same pragmas/migration setup as
    `rtb.storage.db.connect()`."""

    class _RacingConnection(sqlite3.Connection):
        def execute(self, sql, *args, **kwargs):  # type: ignore[override]
            cursor = super().execute(sql, *args, **kwargs)
            if race_candidate_ids and sql.startswith("INSERT INTO oos_results"):
                candidate_row_id = race_candidate_ids.pop()
                super().execute(
                    "UPDATE candidates SET state = 'CANDIDATE_REJECTED' WHERE id = ?",
                    (candidate_row_id,),
                )
            return cursor

    conn = sqlite3.connect(":memory:", isolation_level=None, factory=_RacingConnection)
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA recursive_triggers = ON")
    schema.apply_migrations(conn)
    return conn


class TestStaleCandidateStateCompareAndSwapOOSPath:
    """Phase 4 multi-agent Judgment Day hardening, finding F2 (OOS
    path): `record_oos_result()` refuses to advance the candidate when
    its actual on-disk `state` no longer matches the caller-supplied
    `OPTIMIZED` snapshot at the moment of the compare-and-swap `UPDATE`
    -- raising the typed `StaleCandidateStateError` and rolling back the
    ENTIRE transaction, including the `oos_results` INSERT that already
    ran."""

    def test_concurrent_state_change_between_insert_and_update_raises_stale_error(
        self,
    ) -> None:
        race_candidate_ids: list[int] = []
        conn = _connect_with_race(race_candidate_ids)
        campaign = _make_campaign(conn, campaign_id="camp_stale_service")
        candidate = _make_optimized_candidate(conn, campaign.id, candidate_id="cand_stale_service")
        race_candidate_ids.append(candidate.id)

        with pytest.raises(StaleCandidateStateError):
            record_oos_result(
                conn,
                campaign=campaign,
                candidate=candidate,
                usage=_SAFE_USAGE,
                passed=True,
                backtest_id=None,
                metrics_json="{}",
                now_utc="2022-02-01T00:00:00Z",
            )

        # The whole transaction rolled back -- the oos_results row the
        # racing INSERT created is gone too, and the candidate is back at
        # OPTIMIZED (the raced CANDIDATE_REJECTED write never survives).
        count = conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0]
        assert count == 0
        reloaded = CandidateRepository(conn).get("cand_stale_service")
        assert reloaded.state == CandidateState.OPTIMIZED.value


class TestSecondOOSRecordAlwaysTypedNeverRawIntegrityError:
    """Regression test (locks F9): a second `record_oos_result()` call
    for a campaign whose OOS is already locked -- whether via a prior
    call through this same service, or a pre-existing raw `oos_results`
    row -- always raises the typed `OOSWriteOnceViolationError`, never a
    raw `sqlite3.IntegrityError` leaking from the DB layer."""

    def test_second_call_raises_typed_error_not_raw_integrity_error(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_f9_second_call")
        candidate1 = _make_optimized_candidate(
            conn, campaign.id, candidate_id="cand_f9_second_call_1"
        )
        candidate2 = _make_optimized_candidate(
            conn, campaign.id, candidate_id="cand_f9_second_call_2"
        )
        record_oos_result(
            conn,
            campaign=campaign,
            candidate=candidate1,
            usage=_SAFE_USAGE,
            passed=True,
            backtest_id=None,
            metrics_json="{}",
            now_utc="2022-02-01T00:00:00Z",
        )

        try:
            record_oos_result(
                conn,
                campaign=campaign,
                candidate=candidate2,
                usage=_SAFE_USAGE,
                passed=True,
                backtest_id=None,
                metrics_json="{}",
                now_utc="2022-02-02T00:00:00Z",
            )
            pytest.fail("expected OOSWriteOnceViolationError")
        except sqlite3.IntegrityError:
            pytest.fail("second OOS record leaked as a raw sqlite3.IntegrityError")
        except OOSWriteOnceViolationError:
            pass

    def test_pre_existing_raw_oos_row_also_raises_typed_error(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_f9_pre_existing")
        candidate1 = _make_optimized_candidate(
            conn, campaign.id, candidate_id="cand_f9_pre_existing_1"
        )
        candidate2 = _make_optimized_candidate(
            conn, campaign.id, candidate_id="cand_f9_pre_existing_2"
        )
        conn.execute(
            "INSERT INTO oos_results (campaign_id, candidate_id, backtest_id, passed, "
            "metrics_json, recorded_at_utc) VALUES (?, ?, NULL, 1, '{}', "
            "'2022-01-01T00:00:00Z')",
            (campaign.id, candidate1.id),
        )
        conn.commit()

        try:
            record_oos_result(
                conn,
                campaign=campaign,
                candidate=candidate2,
                usage=_SAFE_USAGE,
                passed=True,
                backtest_id=None,
                metrics_json="{}",
                now_utc="2022-02-02T00:00:00Z",
            )
            pytest.fail("expected OOSWriteOnceViolationError")
        except sqlite3.IntegrityError:
            pytest.fail("second OOS record leaked as a raw sqlite3.IntegrityError")
        except OOSWriteOnceViolationError:
            pass


class TestF3RaceCorrectlyTypedAsCampaignClosed:
    """Residual A3 (fresh branch `fix/phase-4-jd-residuals`): the
    `except sqlite3.IntegrityError` block inside `record_oos_result()`'s
    transaction must distinguish which DB-layer guard actually aborted
    the `oos_results` INSERT -- a concurrent SECOND OOS insert (write-once)
    versus a concurrent CAMPAIGN REJECTION (migration-011's
    `oos_results_insert_requires_active_campaign`) -- by re-reading the
    campaign's live state, rather than mislabelling the latter as a
    write-once race."""

    def test_campaign_closed_race_raises_campaign_closed_error_not_write_once(
        self, conn: sqlite3.Connection
    ) -> None:
        """No monkeypatching: the caller's own `campaign` snapshot is
        simply stale (still `ACTIVE`) because a raw `UPDATE` rejected the
        campaign directly on `conn` AFTER the snapshot was captured --
        exactly what migration-011's guard-1 pre-check (working from that
        same stale snapshot) cannot itself catch."""
        campaign = _make_campaign(conn, campaign_id="camp_f3_race_closed")
        candidate = _make_optimized_candidate(
            conn, campaign.id, candidate_id="cand_f3_race_closed"
        )

        # The campaign is concurrently rejected AFTER `campaign` (this
        # test's own snapshot, still ACTIVE) was captured -- migration-011's
        # `oos_results_insert_requires_active_campaign` trigger will see
        # this live CAMPAIGN_REJECTED state when the INSERT below runs.
        conn.execute(
            "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,)
        )
        conn.commit()

        with pytest.raises(CampaignClosedError):
            record_oos_result(
                conn,
                campaign=campaign,  # stale ACTIVE snapshot -- guard 1 passes
                candidate=candidate,
                usage=_SAFE_USAGE,
                passed=True,
                backtest_id=None,
                metrics_json="{}",
                now_utc="2022-02-01T00:00:00Z",
            )

        count = conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0]
        assert count == 0
        reloaded_campaign = CampaignRepository(conn).get("camp_f3_race_closed")
        assert reloaded_campaign.state == "CAMPAIGN_REJECTED"

    def test_campaign_closed_race_never_leaks_raw_integrity_error(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_f3_race_typed")
        candidate = _make_optimized_candidate(
            conn, campaign.id, candidate_id="cand_f3_race_typed"
        )
        conn.execute(
            "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,)
        )
        conn.commit()

        try:
            record_oos_result(
                conn,
                campaign=campaign,
                candidate=candidate,
                usage=_SAFE_USAGE,
                passed=True,
                backtest_id=None,
                metrics_json="{}",
                now_utc="2022-02-01T00:00:00Z",
            )
            pytest.fail("expected CampaignClosedError")
        except sqlite3.IntegrityError:
            pytest.fail("campaign-closed race leaked as a raw sqlite3.IntegrityError")
        except OOSWriteOnceViolationError:
            pytest.fail(
                "campaign-closed race mislabelled as OOSWriteOnceViolationError "
                "(write-once race), not CampaignClosedError"
            )
        except CampaignClosedError:
            pass


class TestG3RaceCorrectlyTypedAsStaleCandidateState:
    """JD R2 finding G3: `record_oos_result()`'s `except
    sqlite3.IntegrityError` handler must distinguish a THIRD cause too --
    migration 003's `oos_results_insert_requires_owned_optimized_candidate`
    insert-origin guard aborting the INSERT because the candidate is no
    longer OPTIMIZED-and-owned by this campaign, even though the campaign
    itself is still ACTIVE and no write-once row exists -- raising the
    typed `StaleCandidateStateError`, never mislabelling it as
    `OOSWriteOnceViolationError` or leaking a raw `sqlite3.IntegrityError`."""

    def test_candidate_moved_out_of_optimized_raises_stale_candidate_state_error(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_g3_stale_candidate")
        candidate = _make_optimized_candidate(
            conn, campaign.id, candidate_id="cand_g3_stale_candidate"
        )

        # A concurrent writer moves the candidate backward out of
        # OPTIMIZED (campaign stays ACTIVE, no oos_results row exists) --
        # `candidate` (this test's own snapshot) is now stale.
        conn.execute(
            "UPDATE candidates SET state = 'BACKTESTED' WHERE id = ?", (candidate.id,)
        )
        conn.commit()

        with pytest.raises(StaleCandidateStateError):
            record_oos_result(
                conn,
                campaign=campaign,
                candidate=candidate,  # stale OPTIMIZED snapshot -- guard 4 passes
                usage=_SAFE_USAGE,
                passed=True,
                backtest_id=None,
                metrics_json="{}",
                now_utc="2022-02-01T00:00:00Z",
            )

        count = conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0]
        assert count == 0
        reloaded = CandidateRepository(conn).get("cand_g3_stale_candidate")
        assert reloaded.state == "BACKTESTED"

    def test_candidate_moved_out_of_optimized_never_leaks_raw_integrity_or_write_once(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_g3_stale_typed")
        candidate = _make_optimized_candidate(
            conn, campaign.id, candidate_id="cand_g3_stale_typed"
        )
        conn.execute(
            "UPDATE candidates SET state = 'BACKTESTED' WHERE id = ?", (candidate.id,)
        )
        conn.commit()

        try:
            record_oos_result(
                conn,
                campaign=campaign,
                candidate=candidate,
                usage=_SAFE_USAGE,
                passed=True,
                backtest_id=None,
                metrics_json="{}",
                now_utc="2022-02-01T00:00:00Z",
            )
            pytest.fail("expected StaleCandidateStateError")
        except sqlite3.IntegrityError:
            pytest.fail("stale-candidate race leaked as a raw sqlite3.IntegrityError")
        except OOSWriteOnceViolationError:
            pytest.fail(
                "stale-candidate race mislabelled as OOSWriteOnceViolationError "
                "(write-once race), not StaleCandidateStateError"
            )
        except StaleCandidateStateError:
            pass


class TestBacktestLineageProvenance:
    """F-B (migration-014 `oos_results_backtest_matches_candidate_lineage`
    provenance guard): `record_oos_result()` re-raises the trigger's abort
    as a typed `BacktestLineageMismatchError` -- preserving the service's
    typed-error discipline -- when the caller-supplied `backtest_id`
    references a backtest produced under a strategy other than the
    candidate's own `lineage_strategy_id`. No mutation on refusal."""

    def _seed_strategy_and_backtest(
        self, conn: sqlite3.Connection, *, strategy_id: str, magic: int
    ) -> int:
        conn.execute(
            "INSERT INTO strategies (strategy_id, version, magic_number, symbol, timeframe, "
            "created_at_utc) VALUES (?, 1, ?, 'EURUSD', 'M15', '2020-01-01T00:00:00Z')",
            (strategy_id, magic),
        )
        cursor = conn.execute(
            "INSERT INTO backtests (run_hash, strategy_id, strategy_version, magic_number, "
            "symbol, timeframe, ingested_at_utc, total_net_profit, gross_profit, gross_loss, "
            "total_trades) VALUES (?, ?, 1, ?, 'EURUSD', 'M15', '2020-01-02T00:00:00Z', "
            "100.0, 100.0, 0.0, 10)",
            (f"run_{strategy_id}", strategy_id, magic),
        )
        conn.commit()
        return cursor.lastrowid

    def _stage_lineage(self, conn: sqlite3.Connection, candidate_id: str, lineage: str) -> None:
        # Allowed while the candidate is still pre-OOS (no oos_results row
        # exists yet, so `candidates_freeze_after_campaign_oos` does not fire).
        conn.execute(
            "UPDATE candidates SET lineage_strategy_id = ? WHERE candidate_id = ?",
            (lineage, candidate_id),
        )
        conn.commit()

    def test_mismatched_backtest_raises_typed_error_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_prov")
        _make_optimized_candidate(conn, campaign.id, candidate_id="cand_prov")
        self._stage_lineage(conn, "cand_prov", "strat_cand")
        candidate = CandidateRepository(conn).get("cand_prov")
        backtest_id = self._seed_strategy_and_backtest(conn, strategy_id="strat_bt", magic=7001)

        with pytest.raises(BacktestLineageMismatchError):
            record_oos_result(
                conn,
                campaign=campaign,
                candidate=candidate,
                usage=_SAFE_USAGE,
                passed=True,
                backtest_id=backtest_id,
                metrics_json="{}",
                now_utc="2022-02-01T00:00:00Z",
            )

        assert OOSResultRepository(conn).locked(campaign.id) is False
        assert (
            CandidateRepository(conn).get("cand_prov").state
            == CandidateState.OPTIMIZED.value
        )

    def test_matching_backtest_records_successfully(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_prov_ok")
        _make_optimized_candidate(conn, campaign.id, candidate_id="cand_prov_ok")
        self._stage_lineage(conn, "cand_prov_ok", "strat_ok")
        candidate = CandidateRepository(conn).get("cand_prov_ok")
        backtest_id = self._seed_strategy_and_backtest(conn, strategy_id="strat_ok", magic=7002)

        updated, oos_result = record_oos_result(
            conn,
            campaign=campaign,
            candidate=candidate,
            usage=_SAFE_USAGE,
            passed=True,
            backtest_id=backtest_id,
            metrics_json="{}",
            now_utc="2022-02-01T00:00:00Z",
        )

        assert updated.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert oos_result.backtest_id == backtest_id
