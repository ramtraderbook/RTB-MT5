"""Tests for `rtb.campaign.states` and `rtb.campaign.machine` (PR2,
Phase 3 of change `phase-4-campaign-state-machine`).

Mandatory RED tests (tasks 3.2, 3.4, plus the user-mandated OOS-direct-
entry refusal): written before `rtb/campaign/{states,machine}.py`
existed. At that point every test in this file failed at collection
(`ModuleNotFoundError: No module named 'rtb.campaign.machine'` /
`'rtb.campaign.states'`). They now pass against the implementation.

Covers spec `campaign-state-machine`, requirement "Only Table-Defined
Transitions Succeed" (exhaustive state x state matrix — task 3.2),
determinism (task 3.4), and the PR2 scope instruction: a direct attempt
to enter `OUT_OF_SAMPLE_PASSED` via `machine.transition()` (bypassing
the PR3 OOS service) must be refused.
"""

from __future__ import annotations

import dataclasses
import itertools
import sqlite3
from typing import Any

import pytest

from rtb.campaign import machine
from rtb.campaign.errors import (
    ApprovalFreezeViolationError,
    CampaignClosedError,
    CandidateOwnershipError,
    IllegalTransitionError,
    OOSWriteOnceViolationError,
    RobustnessGateWriteOnceViolationError,
    StaleCandidateStateError,
)
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.states import CANDIDATE_TRANSITIONS, CampaignState, CandidateState
from rtb.storage import db
from rtb.storage.campaigns import CampaignRepository, CandidateRepository, TransitionLogRepository

_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}

# Usage well within every limit above -- guard 3 (limits) never fires
# unless a test deliberately constructs a violating CampaignUsage.
_SAFE_USAGE = CampaignUsage(
    candidate_count=1,
    generation=1,
    optimization_passes=1,
    elapsed_runtime_seconds=1.0,
    parameter_count=1,
    complexity_score=1.0,
)

ALL_STATES: tuple[CandidateState, ...] = tuple(CandidateState)


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(
    conn: sqlite3.Connection, *, campaign_id: str = "camp_m", oos_promotion_policy=None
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


def make_v4_campaign(conn: sqlite3.Connection, campaign_id: str):
    """A campaign pinned to professional OOS promotion v4, the only policy that
    admits CANDIDATE_POSITIVE_INCONCLUSIVE (migration 097)."""
    from rtb.oos_metrics import OOSPromotionPolicy

    return _make_campaign(
        conn, campaign_id=campaign_id,
        oos_promotion_policy=OOSPromotionPolicy.current_professional(),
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


def _insert_oos_evidence(
    conn: sqlite3.Connection, campaign_row_id: int, candidate_row_id: int
) -> None:
    conn.execute(
        "INSERT INTO oos_results (campaign_id, candidate_id, backtest_id, passed, "
        "metrics_json, recorded_at_utc) VALUES (?, ?, NULL, 1, '{}', "
        "'2020-01-01T00:00:00Z')",
        (campaign_row_id, candidate_row_id),
    )


def _insert_walk_forward_evidence(conn: sqlite3.Connection, candidate_row_id: int) -> None:
    conn.execute(
        "INSERT INTO walk_forward_results (candidate_id, fold_windows_json, "
        "fold_metrics_json, profitable_fold_fraction, max_fold_profit_share, passed, "
        "provenance_json, provenance_sha256, recorded_at_utc) "
        "VALUES (?, '[]', '[]', 1.0, 0.2, 1, ?, ?, '2020-01-01T00:00:00Z')",
        (
            candidate_row_id,
            '{"test":"walk-forward"}',
            "a1d9bcf08edf4a76518f228b987fe8ad0893a064e70ae372acecb8d053779575",
        ),
    )


def _insert_sensitivity_evidence(conn: sqlite3.Connection, candidate_row_id: int) -> None:
    conn.execute(
        "INSERT INTO sensitivity_results (candidate_id, base_params_json, "
        "grid_points_json, grid_metrics_json, robust_point_fraction, "
        "baseline_net_profit, evaluation_from_utc, evaluation_to_utc, passed, "
        "recorded_at_utc) VALUES (?, '{}', '[]', '[]', 1.0, 10.0, '2020-01-01', "
        "'2020-05-31', 1, '2020-01-01T00:00:00Z')",
        (candidate_row_id,),
    )


def _insert_monte_carlo_evidence(conn: sqlite3.Connection, candidate_row_id: int) -> None:
    conn.execute(
        "INSERT INTO monte_carlo_results (candidate_id, backtest_id, passed, "
        "real_max_drawdown, result_json, recorded_at_utc) VALUES (?, NULL, 1, 10.0, "
        "'{}', '2020-01-01T00:00:00Z')",
        (candidate_row_id,),
    )


def _insert_approved_package_evidence(conn: sqlite3.Connection, candidate_row_id: int) -> None:
    conn.execute(
        "INSERT INTO approved_packages (candidate_id, manifest_json, code_sha256, "
        "package_sha256, recorded_at_utc) VALUES (?, '{}', ?, ?, "
        "'2020-01-01T00:00:00Z')",
        (candidate_row_id, "0" * 64, "0" * 64),
    )


# Correctly-staged raw staircase (change `state-machine-structural-
# hardening`): the ordered post-OOS rung chain, each rung paired with
# the evidence-insert step that migration 008's (and migration 007's)
# own INSERT-origin/evidence-required triggers now require to already
# exist BEFORE the candidate UPDATE that rung represents -- mirroring
# the real gates' own insert-before-update discipline exactly.
_POST_OOS_RUNGS: tuple[tuple[str, Any], ...] = (
    # OOS evidence is inserted separately above (needs campaign_row_id,
    # which this rung loop's generic insert_evidence(conn, candidate.id)
    # shape does not carry).
    (CandidateState.OUT_OF_SAMPLE_PASSED.value, None),
    (CandidateState.WALK_FORWARD_PASSED.value, _insert_walk_forward_evidence),
    (CandidateState.SENSITIVITY_PASSED.value, _insert_sensitivity_evidence),
    (CandidateState.MONTE_CARLO_PASSED.value, _insert_monte_carlo_evidence),
    (CandidateState.APPROVED_FOR_DEMO.value, _insert_approved_package_evidence),
)


def _make_candidate(
    conn: sqlite3.Connection, campaign_row_id: int, *, state: str, candidate_id: str
):
    """Test-only construction of a candidate directly AT `state`, for
    exhaustive/isolated state-machine testing that must not walk every
    legal edge one hop at a time via the real gates. `CandidateRepository.
    create()` only accepts the legitimate initial state (`IDEA`, Judgment
    Day ROUND-2 FIX 1/2) -- so this inserts at `IDEA` and, if `state`
    differs, force-sets it via raw `UPDATE`(s).

    For any state OUTSIDE the post-OOS chain (`GENERATED`, `COMPILED`,
    `SMOKE_TEST_PASSED`, `BACKTESTED`, `OPTIMIZED`, `CANDIDATE_REJECTED`)
    this is still a single raw UPDATE -- none of those states require any
    evidence row.

    For a post-OOS state (change `state-machine-structural-hardening`,
    correctly-staged raw staircase): force `OPTIMIZED`, insert the
    same-campaign `passed=1` `oos_results` row migration 002's
    `candidates_oos_passed_requires_passed_result` trigger requires
    (migration 003 additionally requires the candidate to be OPTIMIZED
    AT THE MOMENT of that INSERT, mirroring `record_oos_result()`'s own
    insert-before-update ordering), advance to `OUT_OF_SAMPLE_PASSED`,
    THEN walk `_POST_OOS_RUNGS` one rung at a time up to the requested
    `state` -- each rung's own evidence row inserted BEFORE the UPDATE
    that rung's migration-008 (or migration-007, for
    `APPROVED_FOR_DEMO`) evidence-required trigger checks for. Migration
    008's INSERT-origin triggers on `walk_forward_results`/
    `sensitivity_results`/`monte_carlo_results` additionally require the
    candidate to be in each table's own exact prior state at insert
    time -- satisfied here because each rung's evidence is inserted
    immediately after the PREVIOUS rung's UPDATE, never before it."""
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign_row_id,
        candidate_id=candidate_id,
        params_json="{}",
        generation=1,
        parameter_count=5,
        complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
    )
    if state == candidate.state:
        return candidate

    def _insert_optimization_evidence() -> None:
        # Migration 010 (change `phase-9b-candidate-optimization`)
        # requires a same-candidate passed=1 optimization_results row
        # BEFORE the candidate ever enters OPTIMIZED, and the row's own
        # INSERT-origin trigger requires the candidate to already be
        # BACKTESTED or OPTIMIZED at insert time.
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

    if state == CandidateState.OPTIMIZED.value:
        _insert_optimization_evidence()
        conn.execute("UPDATE candidates SET state = 'OPTIMIZED' WHERE id = ?", (candidate.id,))
        conn.commit()
        return CandidateRepository(conn).get(candidate_id)

    if state == CandidateState.CANDIDATE_POSITIVE_INCONCLUSIVE.value:
        # Migration 097: entry requires a v4 professional promotion pin (create
        # the campaign with make_v4_campaign) and a same-campaign passed=0 OOS
        # row whose envelope verdict is POSITIVE_INCONCLUSIVE, inserted while
        # OPTIMIZED.
        _insert_optimization_evidence()
        conn.execute("UPDATE candidates SET state = 'OPTIMIZED' WHERE id = ?", (candidate.id,))
        conn.execute(
            "INSERT INTO oos_results (campaign_id, candidate_id, backtest_id, passed, "
            "metrics_json, recorded_at_utc) VALUES (?, ?, NULL, 0, "
            "'{\"oos_promotion\":{\"verdict\":\"POSITIVE_INCONCLUSIVE\"}}', "
            "'2020-01-01T00:00:00Z')",
            (campaign_row_id, candidate.id),
        )
        conn.execute("UPDATE candidates SET state = ? WHERE id = ?", (state, candidate.id))
        conn.commit()
        return CandidateRepository(conn).get(candidate_id)

    if state not in _POST_OOS_STATES:
        conn.execute("UPDATE candidates SET state = ? WHERE id = ?", (state, candidate.id))
        conn.commit()
        return CandidateRepository(conn).get(candidate_id)

    _insert_optimization_evidence()
    conn.execute("UPDATE candidates SET state = 'OPTIMIZED' WHERE id = ?", (candidate.id,))
    _insert_oos_evidence(conn, campaign_row_id, candidate.id)
    conn.execute(
        "UPDATE candidates SET state = 'OUT_OF_SAMPLE_PASSED' WHERE id = ?", (candidate.id,)
    )
    for rung_state, insert_evidence in _POST_OOS_RUNGS:
        if rung_state == CandidateState.OUT_OF_SAMPLE_PASSED.value:
            # Already reached above -- the OOS evidence insert needs
            # campaign_row_id, which this rung loop's generic
            # `insert_evidence(conn, candidate.id)` shape does not carry.
            if state == rung_state:
                break
            continue
        insert_evidence(conn, candidate.id)
        conn.execute(
            "UPDATE candidates SET state = ? WHERE id = ?", (rung_state, candidate.id)
        )
        if state == rung_state:
            break
    conn.commit()
    return CandidateRepository(conn).get(candidate_id)


class TestStatesAreFixedAndFrozen:
    """Spec `campaign-state-machine`, requirement "Candidate States Are
    Fixed and Enumerable" (task 3.1)."""

    def test_thirteen_candidate_states_defined(self) -> None:
        assert len(ALL_STATES) == 13

    def test_three_campaign_states_defined(self) -> None:
        assert {s.value for s in CampaignState} == {"ACTIVE", "CAMPAIGN_REJECTED", "COMPLETED"}

    def test_transition_table_covers_every_state_as_a_key(self) -> None:
        assert set(CANDIDATE_TRANSITIONS.keys()) == set(ALL_STATES)

    def test_transition_table_is_frozen_mapping_of_frozensets(self) -> None:
        for targets in CANDIDATE_TRANSITIONS.values():
            assert isinstance(targets, frozenset)
        with pytest.raises(TypeError):
            CANDIDATE_TRANSITIONS["IDEA"] = frozenset()  # type: ignore[index]


class TestExhaustiveTransitionMatrix:
    """Spec `campaign-state-machine`, requirement "Only Table-Defined
    Transitions Succeed" (task 3.2) — every legal edge succeeds, every
    other pair (including any terminal-state source) fails closed with
    no mutation and no `transition_log` row."""

    @pytest.mark.parametrize("source,target", list(itertools.product(ALL_STATES, repeat=2)))
    def test_matrix_cell(
        self, conn: sqlite3.Connection, source: CandidateState, target: CandidateState
    ) -> None:
        name = f"camp_{source.value}_{target.value}"
        campaign = (
            make_v4_campaign(conn, name)
            if source is CandidateState.CANDIDATE_POSITIVE_INCONCLUSIVE
            else _make_campaign(conn, campaign_id=name)
        )
        candidate = _make_candidate(
            conn,
            campaign.id,
            state=source.value,
            candidate_id=f"cand_{source.value}_{target.value}",
        )

        if target in (
            CandidateState.OUT_OF_SAMPLE_PASSED,
            CandidateState.CANDIDATE_POSITIVE_INCONCLUSIVE,
        ):
            # Guard 2 (OOS lock) fires before the table lookup, for every
            # source -- this generic function never writes either state;
            # only rtb.campaign.service.record_oos_result() may.
            with pytest.raises(OOSWriteOnceViolationError):
                machine.transition(
                    conn,
                    campaign=campaign,
                    candidate=candidate,
                    target_state=target,
                    now_utc="2020-06-01T00:00:00Z",
                    reason="test",
                    usage=_SAFE_USAGE,
                )
            self._assert_no_mutation(conn, candidate.id, source)
            return

        if target is CandidateState.APPROVED_FOR_DEMO:
            # Guard 2.5 (approval freeze lock, change
            # `phase-6-approved-package-freezing`) fires before the table
            # lookup, for every source -- this generic function never
            # writes that state; only
            # rtb.campaign.approval_gate.freeze_approved_package() may.
            with pytest.raises(ApprovalFreezeViolationError):
                machine.transition(
                    conn,
                    campaign=campaign,
                    candidate=candidate,
                    target_state=target,
                    now_utc="2020-06-01T00:00:00Z",
                    reason="test",
                    usage=_SAFE_USAGE,
                )
            self._assert_no_mutation(conn, candidate.id, source)
            return

        if target in (
            CandidateState.OPTIMIZED,
            CandidateState.WALK_FORWARD_PASSED,
            CandidateState.SENSITIVITY_PASSED,
            CandidateState.MONTE_CARLO_PASSED,
        ):
            # Guards 2.6-2.9 (robustness-gate write-once locks, changes
            # `state-machine-structural-hardening` and
            # `phase-9b-candidate-optimization`) fire before the table
            # lookup, for every source -- this generic function never
            # writes these four states; only each target's own sanctioned
            # gate may. Guard 2.9 (OPTIMIZED) fires unconditionally too,
            # including from source=OPTIMIZED itself (the self-loop).
            with pytest.raises(RobustnessGateWriteOnceViolationError):
                machine.transition(
                    conn,
                    campaign=campaign,
                    candidate=candidate,
                    target_state=target,
                    now_utc="2020-06-01T00:00:00Z",
                    reason="test",
                    usage=_SAFE_USAGE,
                )
            self._assert_no_mutation(conn, candidate.id, source)
            return

        is_legal = target in CANDIDATE_TRANSITIONS[source]

        if is_legal:
            result = machine.transition(
                conn,
                campaign=campaign,
                candidate=candidate,
                target_state=target,
                now_utc="2020-06-01T00:00:00Z",
                reason="test",
                usage=_SAFE_USAGE,
            )
            assert result.state == target.value
            logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
            assert len(logs) == 1
            assert logs[0].from_state == source.value
            assert logs[0].to_state == target.value
        else:
            with pytest.raises(IllegalTransitionError):
                machine.transition(
                    conn,
                    campaign=campaign,
                    candidate=candidate,
                    target_state=target,
                    now_utc="2020-06-01T00:00:00Z",
                    reason="test",
                    usage=_SAFE_USAGE,
                )
            self._assert_no_mutation(conn, candidate.id, source)

    @staticmethod
    def _assert_no_mutation(
        conn: sqlite3.Connection, candidate_row_id: int, source: CandidateState
    ) -> None:
        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate_row_id,)
        ).fetchone()
        assert row[0] == source.value
        log_count = conn.execute(
            "SELECT COUNT(*) FROM transition_log WHERE candidate_id = ?", (candidate_row_id,)
        ).fetchone()[0]
        assert log_count == 0


class TestCampaignMustBeActive:
    """Spec `campaign-state-machine` guard order step 1 -- no transition
    is accepted once the campaign has left `ACTIVE`."""

    @pytest.mark.parametrize("campaign_state", ["CAMPAIGN_REJECTED", "COMPLETED"])
    def test_transition_refused_when_campaign_not_active(
        self, conn: sqlite3.Connection, campaign_state: str
    ) -> None:
        campaign = _make_campaign(conn, campaign_id=f"camp_inactive_{campaign_state}")
        candidate = _make_candidate(conn, campaign.id, state="IDEA", candidate_id="cand_inactive")
        conn.execute("UPDATE campaigns SET state = ? WHERE id = ?", (campaign_state, campaign.id))
        conn.commit()
        campaign = CampaignRepository(conn).get(campaign.campaign_id)

        with pytest.raises(CampaignClosedError):
            machine.transition(
                conn,
                campaign=campaign,
                candidate=candidate,
                target_state=CandidateState.GENERATED,
                now_utc="2020-06-01T00:00:00Z",
                reason="test",
                usage=_SAFE_USAGE,
            )

        row = conn.execute("SELECT state FROM candidates WHERE id = ?", (candidate.id,)).fetchone()
        assert row[0] == "IDEA"
        log_count = conn.execute(
            "SELECT COUNT(*) FROM transition_log WHERE candidate_id = ?", (candidate.id,)
        ).fetchone()[0]
        assert log_count == 0


class TestDirectOOSEntryRefused:
    """User-mandated PR2 RED test: a direct attempt to enter
    `OUT_OF_SAMPLE_PASSED` via `machine.transition()` (bypassing the PR3
    OOS service) is refused, from its one legitimately-adjacent source
    (`OPTIMIZED`) and from an arbitrary other source."""

    def test_direct_entry_from_optimized_refused(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_oos_direct_1")
        candidate = _make_candidate(
            conn, campaign.id, state="OPTIMIZED", candidate_id="cand_oos_direct_1"
        )

        with pytest.raises(OOSWriteOnceViolationError):
            machine.transition(
                conn,
                campaign=campaign,
                candidate=candidate,
                target_state=CandidateState.OUT_OF_SAMPLE_PASSED,
                now_utc="2020-06-01T00:00:00Z",
                reason="test",
                usage=_SAFE_USAGE,
            )

        row = conn.execute("SELECT state FROM candidates WHERE id = ?", (candidate.id,)).fetchone()
        assert row[0] == "OPTIMIZED"
        log_count = conn.execute(
            "SELECT COUNT(*) FROM transition_log WHERE candidate_id = ?", (candidate.id,)
        ).fetchone()[0]
        assert log_count == 0

    def test_direct_entry_from_unrelated_source_refused(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_oos_direct_2")
        candidate = _make_candidate(
            conn, campaign.id, state="IDEA", candidate_id="cand_oos_direct_2"
        )

        with pytest.raises(OOSWriteOnceViolationError):
            machine.transition(
                conn,
                campaign=campaign,
                candidate=candidate,
                target_state=CandidateState.OUT_OF_SAMPLE_PASSED,
                now_utc="2020-06-01T00:00:00Z",
                reason="test",
                usage=_SAFE_USAGE,
            )


class TestDeterminism:
    """Task 3.4: identical `(state, event, now_utc)` repeated N times
    yields identical outcomes and identical log content -- no wall-clock
    or random reads inside the decision logic."""

    def test_repeated_identical_transition_yields_identical_outcome_and_log(
        self, conn: sqlite3.Connection
    ) -> None:
        outcomes = []
        logs = []
        for i in range(5):
            campaign = _make_campaign(conn, campaign_id=f"camp_det_{i}")
            candidate = _make_candidate(
                conn, campaign.id, state="COMPILED", candidate_id=f"cand_det_{i}"
            )

            result = machine.transition(
                conn,
                campaign=campaign,
                candidate=candidate,
                target_state=CandidateState.SMOKE_TEST_PASSED,
                now_utc="2020-06-01T00:00:00Z",
                reason="smoke test passed",
                usage=_SAFE_USAGE,
            )
            outcomes.append(result.state)

            campaign_logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
            assert len(campaign_logs) == 1
            entry = campaign_logs[0]
            logs.append((entry.from_state, entry.to_state, entry.reason, entry.occurred_at_utc))

        assert len(set(outcomes)) == 1
        assert len(set(logs)) == 1

    def test_transition_source_has_no_clock_or_random_imports(self) -> None:
        """Static, import-free proof that the decision logic never reads
        the wall clock or a random source: `machine.py`'s source text
        contains no reference to `datetime.now`, `datetime.utcnow`,
        `time.time`, or the `random` module. `now_utc` is always caller-
        injected (see the `test_repeated_identical_transition...` test
        above for the behavioral proof)."""
        import inspect

        source = inspect.getsource(machine)
        forbidden = ("datetime.now(", "datetime.utcnow(", "time.time(", "import random", "random.")
        for token in forbidden:
            assert token not in source, f"machine.py must not use {token!r}"


class TestGuard5CandidateOwnership:
    """Phase 4 multi-agent Judgment Day hardening, finding F1:
    `transition()` refuses a mismatched `(candidate, campaign)` pair --
    `candidate.campaign_id != campaign.id` -- with the typed
    `CandidateOwnershipError`, no mutation performed."""

    def test_mismatched_pair_raises_ownership_error_with_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign_a = _make_campaign(conn, campaign_id="camp_owner_machine_a")
        campaign_b = _make_campaign(conn, campaign_id="camp_owner_machine_b")
        candidate_b = _make_candidate(
            conn, campaign_b.id, state="IDEA", candidate_id="cand_owner_machine_b"
        )

        with pytest.raises(CandidateOwnershipError):
            machine.transition(
                conn,
                campaign=campaign_a,
                candidate=candidate_b,
                target_state=CandidateState.GENERATED,
                now_utc="2020-06-01T00:00:00Z",
                reason="test",
                usage=_SAFE_USAGE,
            )

        reloaded = CandidateRepository(conn).get("cand_owner_machine_b")
        assert reloaded.state == "IDEA"
        log_count = conn.execute(
            "SELECT COUNT(*) FROM transition_log WHERE candidate_id = ?", (candidate_b.id,)
        ).fetchone()[0]
        assert log_count == 0


class TestStaleCandidateStateCompareAndSwap:
    """Phase 4 multi-agent Judgment Day hardening, finding F2:
    `transition()` refuses to write when the candidate's actual on-disk
    `state` no longer matches the caller-supplied snapshot -- a
    concurrent modification -- raising the typed `StaleCandidateStateError`,
    no mutation performed."""

    def test_stale_snapshot_raises_and_commits_nothing(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_stale_machine")
        candidate = _make_candidate(
            conn, campaign.id, state="IDEA", candidate_id="cand_stale_machine"
        )

        # A concurrent writer advances the candidate's real DB state --
        # `candidate` (this test's own snapshot) is now stale.
        conn.execute(
            "UPDATE candidates SET state = 'GENERATED' WHERE id = ?", (candidate.id,)
        )
        conn.commit()

        with pytest.raises(StaleCandidateStateError):
            machine.transition(
                conn,
                campaign=campaign,
                candidate=candidate,
                target_state=CandidateState.GENERATED,
                now_utc="2020-06-01T00:00:00Z",
                reason="test",
                usage=_SAFE_USAGE,
            )

        reloaded = CandidateRepository(conn).get("cand_stale_machine")
        assert reloaded.state == "GENERATED"
        log_count = conn.execute(
            "SELECT COUNT(*) FROM transition_log WHERE candidate_id = ?", (candidate.id,)
        ).fetchone()[0]
        assert log_count == 0


class TestFDReturnsPersistedRowNotCallerSnapshot:
    """F-D (change `phase-6-backtests-immutability`): `transition()`
    returns a `Candidate` built from the freshly re-read, persisted row
    the CAS just advanced -- not the caller-supplied snapshot with only
    `state` swapped. A caller snapshot whose non-state fields diverge from
    the persisted row (e.g. a stale `params_json`) must NOT be echoed
    back: the returned object reflects persisted bytes for every non-state
    field."""

    def test_returned_candidate_reflects_persisted_non_state_fields(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_fd_persisted")
        candidate = _make_candidate(
            conn, campaign.id, state="IDEA", candidate_id="cand_fd_persisted"
        )

        # A forged/divergent caller snapshot: `params_json` differs from
        # what is actually persisted. `id`/`state`/`campaign_id` are left
        # intact so the compare-and-swap (keyed on those three) still
        # matches exactly one row and the transition succeeds.
        forged_snapshot = dataclasses.replace(
            candidate, params_json='{"forged": true, "stale": 999}'
        )
        assert forged_snapshot.params_json != candidate.params_json

        result = machine.transition(
            conn,
            campaign=campaign,
            candidate=forged_snapshot,
            target_state=CandidateState.GENERATED,
            now_utc="2020-06-01T00:00:00Z",
            reason="test",
            usage=_SAFE_USAGE,
        )

        assert result.state == CandidateState.GENERATED.value
        # The returned object carries the PERSISTED params_json (unchanged
        # in the database), never the forged caller snapshot's value.
        persisted = CandidateRepository(conn).get("cand_fd_persisted")
        assert result.params_json == persisted.params_json
        assert result.params_json == candidate.params_json
        assert result.params_json != forged_snapshot.params_json


class TestG2DBVerifiedOwnershipInCompareAndSwap:
    """JD R2 finding G2: guard 5 (F1) trusts the caller's `Candidate`
    dataclass -- a FORGED snapshot whose `campaign_id` field is set to
    match `campaign.id` while `id` actually belongs to a DIFFERENT
    campaign's row bypasses guard 5 entirely. The compare-and-swap's
    `AND campaign_id = ?` clause closes it at the write: the forged
    snapshot's own `campaign_id` never matches the real row's, so the
    `UPDATE` matches zero rows and `StaleCandidateStateError` is raised,
    with no cross-campaign mutation."""

    def test_forged_ownership_candidate_refused_by_cas_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign_a = _make_campaign(conn, campaign_id="camp_g2_forge_a")
        campaign_b = _make_campaign(conn, campaign_id="camp_g2_forge_b")
        candidate_b = _make_candidate(
            conn, campaign_b.id, state="IDEA", candidate_id="cand_g2_forge_b"
        )

        # Forge a snapshot: real row id/state belong to candidate_b (owned
        # by campaign_b), but `campaign_id` is overwritten to match
        # `campaign_a.id` -- exactly what guard 5's Python-level check
        # alone cannot detect, since it only compares this SAME forged
        # field against `campaign_a.id`.
        forged_candidate = dataclasses.replace(candidate_b, campaign_id=campaign_a.id)

        with pytest.raises(StaleCandidateStateError):
            machine.transition(
                conn,
                campaign=campaign_a,
                candidate=forged_candidate,
                target_state=CandidateState.GENERATED,
                now_utc="2020-06-01T00:00:00Z",
                reason="test",
                usage=_SAFE_USAGE,
            )

        reloaded = CandidateRepository(conn).get("cand_g2_forge_b")
        assert reloaded.state == "IDEA"
        assert reloaded.campaign_id == campaign_b.id
        log_count = conn.execute(
            "SELECT COUNT(*) FROM transition_log WHERE candidate_id = ?", (candidate_b.id,)
        ).fetchone()[0]
        assert log_count == 0

    def test_stale_active_campaign_snapshot_raises_campaign_closed_error(
        self, conn: sqlite3.Connection
    ) -> None:
        """JD R2 finding G4/G2 race retyping: the caller's own `campaign`
        snapshot is stale (still `ACTIVE`) because a raw `UPDATE`
        rejected it directly on `conn` AFTER the snapshot was captured --
        migration-012's `candidates_state_change_requires_active_campaign`
        trigger aborts the CAS `UPDATE`, and `transition()` re-types that
        as `CampaignClosedError` rather than letting a raw
        `sqlite3.IntegrityError` leak."""
        campaign = _make_campaign(conn, campaign_id="camp_g2_stale_active")
        candidate = _make_candidate(
            conn, campaign.id, state="IDEA", candidate_id="cand_g2_stale_active"
        )

        conn.execute(
            "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,)
        )
        conn.commit()

        with pytest.raises(CampaignClosedError):
            machine.transition(
                conn,
                campaign=campaign,  # stale ACTIVE snapshot -- guard 1 passes
                candidate=candidate,
                target_state=CandidateState.GENERATED,
                now_utc="2020-06-01T00:00:00Z",
                reason="test",
                usage=_SAFE_USAGE,
            )

        reloaded = CandidateRepository(conn).get("cand_g2_stale_active")
        assert reloaded.state == "IDEA"
        log_count = conn.execute(
            "SELECT COUNT(*) FROM transition_log WHERE candidate_id = ?", (candidate.id,)
        ).fetchone()[0]
        assert log_count == 0
