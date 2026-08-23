"""Tests for migration 008 (`rtb.storage.schema`, change
`state-machine-structural-hardening`) -- the six additive triggers that
close the last structural gap in the robustness chain: three `BEFORE
INSERT` insert-origin triggers on `walk_forward_results`/
`sensitivity_results`/`monte_carlo_results` (mirroring migration 003's
`oos_results_insert_requires_owned_optimized_candidate`), and three
`BEFORE UPDATE ON candidates` evidence-required triggers for
`WALK_FORWARD_PASSED`/`SENSITIVITY_PASSED`/`MONTE_CARLO_PASSED`
(mirroring migration 002's `candidates_oos_passed_requires_passed_
result` and migration 007's `candidates_approved_for_demo_requires_
package`).

Mirrors `test_storage_schema_migration_007.py`'s structure exactly:
golden hash-pinned migrations 001-007 (proving migration 008 never
mutates any prior migration script), `user_version` reaches 8,
triggers created, downgrade below 8 still rejected.

Migration 008's OWN SQL text is also golden hash-pinned
(`_MIGRATION_008_GOLDEN_SHA256`).
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from rtb.storage import db, schema
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateRepository,
    MonteCarloResultRepository,
    SensitivityResultRepository,
    WalkForwardResultRepository,
)
from rtb.storage.errors import SchemaDowngradeError

_LIMITS = {
    "max_candidates": 10,
    "max_generations": 5,
    "max_optimization_passes": 3,
    "max_campaign_runtime_seconds": 3600,
    "max_parameter_count": 20,
    "max_strategy_complexity_score": 100.0,
}

# Golden hashes of migrations 001-007's SQL text -- the SAME golden
# values pinned by `test_storage_schema_migration_007.py`, captured from
# `schema.py` BEFORE this change touched the file at all -- proves
# migration 008 is purely additive and never mutates any prior migration
# script.
_MIGRATION_001_GOLDEN_SHA256 = "cc15877d44f2930ff66fee128a55f5adff130ffdf23a178746fe3ff051e38a5c"
_MIGRATION_002_GOLDEN_SHA256 = "92f6b9dc7ba2396ecd5d082cd0ce33cc6f1b64cfa3d9d91200132d29cbdb4eaa"
_MIGRATION_003_GOLDEN_SHA256 = "8bd6c136f56f07d48c76188116c8556cff7671c086211362f8b502dac6f1e932"
_MIGRATION_004_GOLDEN_SHA256 = "ed142bf1dc7ba34af6b646f8801a2252a1fe7f640a74f0699bb3894153101b89"
_MIGRATION_005_GOLDEN_SHA256 = "10b5d94b6082a987719f06e542bbc80945e11a1228e853c63450c11eae509eb0"
_MIGRATION_006_GOLDEN_SHA256 = "a5212cf8aa494325e628c0b93c47a4e5c37661cae33cb9be736b4dd70bd71aa2"
_MIGRATION_007_GOLDEN_SHA256 = "07b8296533a4ed57a28e5062975914f2d410fd39a32702ffc7e5fa1ba2e1a37f"

# Golden hash of migration 008's OWN SQL text.
_MIGRATION_008_GOLDEN_SHA256 = "2899807be0c707e0982e02a71234d6d949360277c25a304406e836a20c899fa8"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str = "camp_008"):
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


def _make_candidate(conn: sqlite3.Connection, campaign_row_id: int, *, candidate_id: str):
    return CandidateRepository(conn).create(
        campaign_id=campaign_row_id,
        candidate_id=candidate_id,
        params_json="{}",
        generation=1,
        parameter_count=5,
        complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
    )


def _optimize(conn: sqlite3.Connection, candidate_row_id: int) -> None:
    # Migration 010 (change `phase-9b-candidate-optimization`) requires a
    # same-candidate passed=1 optimization_results row before this UPDATE,
    # and that row's own INSERT-origin trigger requires the candidate to
    # already be BACKTESTED or OPTIMIZED at insert time.
    conn.execute(
        "UPDATE candidates SET state = 'BACKTESTED' WHERE id = ?", (candidate_row_id,)
    )
    conn.execute(
        "INSERT INTO optimization_results (candidate_id, pass_number, base_params_json, "
        "grid_points_json, grid_metrics_json, scores_json, objective_name, best_index, "
        "best_params_json, best_score, evaluation_from_utc, evaluation_to_utc, passed, "
        "recorded_at_utc) VALUES (?, 1, '{}', '[]', '[]', '[]', "
        "'net_profit_over_max_drawdown', 0, '{}', 1.0, '2020-01-01', '2020-06-30', 1, "
        "'2020-01-01T00:00:00Z')",
        (candidate_row_id,),
    )
    conn.execute("UPDATE candidates SET state = 'OPTIMIZED' WHERE id = ?", (candidate_row_id,))


def _insert_raw_oos_result(
    conn: sqlite3.Connection, *, campaign_id: int, candidate_id: int, passed: int = 1
) -> None:
    conn.execute(
        "INSERT INTO oos_results (campaign_id, candidate_id, backtest_id, passed, "
        "metrics_json, recorded_at_utc) VALUES (?, ?, NULL, ?, '{}', '2020-01-01T00:00:00Z')",
        (campaign_id, candidate_id, passed),
    )


def _stage_to_out_of_sample_passed(
    conn: sqlite3.Connection, campaign_row_id: int, *, candidate_id: str
):
    """Correctly-staged raw staircase, first rung: a fresh candidate
    advanced to `OUT_OF_SAMPLE_PASSED`, its `passed=1` `oos_results` row
    inserted BEFORE the candidate UPDATE, mirroring
    `record_oos_result()`'s own insert-before-update ordering."""
    candidate = _make_candidate(conn, campaign_row_id, candidate_id=candidate_id)
    _optimize(conn, candidate.id)
    _insert_raw_oos_result(conn, campaign_id=campaign_row_id, candidate_id=candidate.id, passed=1)
    conn.execute(
        "UPDATE candidates SET state = 'OUT_OF_SAMPLE_PASSED' WHERE id = ?", (candidate.id,)
    )
    conn.commit()
    return CandidateRepository(conn).get(candidate_id)


def _stage_to_walk_forward_passed(
    conn: sqlite3.Connection, campaign_row_id: int, *, candidate_id: str, passed: int = 1
):
    """Correctly-staged raw staircase, second rung."""
    candidate = _stage_to_out_of_sample_passed(conn, campaign_row_id, candidate_id=candidate_id)
    WalkForwardResultRepository(conn).insert(
        candidate_id=candidate.id,
        fold_windows_json="[]",
        fold_metrics_json="[]",
        profitable_fold_fraction=1.0,
        max_fold_profit_share=0.2,
        passed=bool(passed),
        recorded_at_utc="2020-01-01T00:00:00Z",
    )
    if passed:
        conn.execute(
            "UPDATE candidates SET state = 'WALK_FORWARD_PASSED' WHERE id = ?", (candidate.id,)
        )
        conn.commit()
    return CandidateRepository(conn).get(candidate_id)


def _stage_to_sensitivity_passed(
    conn: sqlite3.Connection, campaign_row_id: int, *, candidate_id: str, passed: int = 1
):
    """Correctly-staged raw staircase, third rung."""
    candidate = _stage_to_walk_forward_passed(conn, campaign_row_id, candidate_id=candidate_id)
    SensitivityResultRepository(conn).insert(
        candidate_id=candidate.id,
        base_params_json="{}",
        grid_points_json="[]",
        grid_metrics_json="[]",
        robust_point_fraction=1.0,
        baseline_net_profit=10.0,
        evaluation_from_utc="2020-01-01",
        evaluation_to_utc="2020-05-31",
        passed=bool(passed),
        recorded_at_utc="2020-01-01T00:00:00Z",
    )
    if passed:
        conn.execute(
            "UPDATE candidates SET state = 'SENSITIVITY_PASSED' WHERE id = ?", (candidate.id,)
        )
        conn.commit()
    return CandidateRepository(conn).get(candidate_id)


class TestMigration008Additivity:
    """Migration 008 is additive: user_version reaches 8, migrations
    001-007 remain byte-identical, downgrade still rejected.

    Version-exactness assertions below are forward-compatible (`>=`,
    "starts with") rather than pinned to `== 8`/exactly eight entries --
    change `phase-7-audit-tooling` added migration 009 on top, mirroring
    this same file's own precedent when migration 008 landed on top of
    007 (see `test_storage_schema_migration_007.py`'s equivalent
    relaxation in that commit)."""

    def test_fresh_connect_reaches_at_least_version_8(self, conn: sqlite3.Connection) -> None:
        assert schema.current_version(conn) >= 8
        assert schema.latest_version() >= 8

    def test_migrations_001_through_007_sql_are_byte_identical_to_golden(self) -> None:
        assert _sha256(schema._MIGRATION_001_INITIAL_SCHEMA) == _MIGRATION_001_GOLDEN_SHA256
        assert _sha256(schema._MIGRATION_002_CAMPAIGNS) == _MIGRATION_002_GOLDEN_SHA256
        assert (
            _sha256(schema._MIGRATION_003_OOS_INSERT_OWNERSHIP_GUARD)
            == _MIGRATION_003_GOLDEN_SHA256
        )
        assert (
            _sha256(schema._MIGRATION_004_MONTE_CARLO_RESULTS) == _MIGRATION_004_GOLDEN_SHA256
        )
        assert (
            _sha256(schema._MIGRATION_005_WALK_FORWARD_RESULTS) == _MIGRATION_005_GOLDEN_SHA256
        )
        assert (
            _sha256(schema._MIGRATION_006_SENSITIVITY_RESULTS) == _MIGRATION_006_GOLDEN_SHA256
        )
        assert (
            _sha256(schema._MIGRATION_007_APPROVED_PACKAGES) == _MIGRATION_007_GOLDEN_SHA256
        )

    def test_migration_008_sql_is_byte_identical_to_golden(self) -> None:
        assert (
            _sha256(schema._MIGRATION_008_ROBUSTNESS_CHAIN_LOCK) == _MIGRATION_008_GOLDEN_SHA256
        )

    def test_migrations_tuple_starts_with_eight_entries_in_order(self) -> None:
        versions = [version for version, _ in schema.MIGRATIONS]
        assert versions[:8] == [1, 2, 3, 4, 5, 6, 7, 8]

    def test_migration_008_does_not_drop_or_alter_existing_tables(
        self, conn: sqlite3.Connection
    ) -> None:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        assert tables >= {
            "strategies",
            "backtests",
            "deals",
            "baselines",
            "campaigns",
            "candidates",
            "oos_results",
            "transition_log",
            "monte_carlo_results",
            "walk_forward_results",
            "sensitivity_results",
            "approved_packages",
        }

    def test_migration_008_adds_no_new_tables_of_its_own(self, conn: sqlite3.Connection) -> None:
        """Migration 008 itself is triggers-only -- no new tables/columns
        (spec `campaign-state-machine` delta, requirement "Migration 008
        Is Additive and Forward-Only"). Proven via the golden-hash pin
        above (migration 008's SQL text contains no `CREATE TABLE`)
        rather than an exact post-008 table-set snapshot, since a LATER
        migration (009) legitimately adds its own table on top."""
        assert "CREATE TABLE" not in schema._MIGRATION_008_ROBUSTNESS_CHAIN_LOCK

    def test_downgrade_below_version_8_still_rejected(self, conn: sqlite3.Connection) -> None:
        version_before = schema.current_version(conn)
        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=7)
        assert schema.current_version(conn) == version_before

    def test_migration_008_applies_on_top_of_existing_version_7_database(
        self, tmp_path: Path
    ) -> None:
        db_path = tmp_path / "migration_008_upgrade.sqlite3"
        conn = sqlite3.connect(db_path)
        conn.executescript(schema._MIGRATION_001_INITIAL_SCHEMA)
        conn.execute("PRAGMA user_version = 1")
        conn.executescript(schema._MIGRATION_002_CAMPAIGNS)
        conn.execute("PRAGMA user_version = 2")
        conn.executescript(schema._MIGRATION_003_OOS_INSERT_OWNERSHIP_GUARD)
        conn.execute("PRAGMA user_version = 3")
        conn.executescript(schema._MIGRATION_004_MONTE_CARLO_RESULTS)
        conn.execute("PRAGMA user_version = 4")
        conn.executescript(schema._MIGRATION_005_WALK_FORWARD_RESULTS)
        conn.execute("PRAGMA user_version = 5")
        conn.executescript(schema._MIGRATION_006_SENSITIVITY_RESULTS)
        conn.execute("PRAGMA user_version = 6")
        conn.executescript(schema._MIGRATION_007_APPROVED_PACKAGES)
        conn.execute("PRAGMA user_version = 7")
        conn.commit()

        result = schema.apply_migrations(conn, target_version=8)

        assert result == 8
        assert schema.current_version(conn) == 8


class TestTriggerSetPresent:
    def test_robustness_trigger_set_reflects_migration_045_replacement(
        self, conn: sqlite3.Connection
    ) -> None:
        triggers = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'"
            ).fetchall()
        }
        assert {
            "walk_forward_results_insert_requires_oos_passed_candidate",
            "sensitivity_results_insert_requires_optimized_or_walk_forward_passed_candidate",
            "monte_carlo_results_insert_requires_sensitivity_passed_candidate",
            "candidates_walk_forward_passed_requires_passed_result",
            "candidates_sensitivity_passed_requires_passed_result",
            "candidates_monte_carlo_passed_requires_passed_result",
        } <= triggers


class TestWalkForwardResultsInsertOriginGuard:
    """`walk_forward_results_insert_requires_oos_passed_candidate`: the
    candidate must be `OUT_OF_SAMPLE_PASSED` at INSERT time."""

    def test_legit_gate_path_insert_succeeds(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_wf_insert_ok")
        candidate = _stage_to_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_insert_ok"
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
        row = conn.execute(
            "SELECT COUNT(*) FROM walk_forward_results WHERE candidate_id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == 1

    @pytest.mark.parametrize("wrong_state", ["IDEA", "OPTIMIZED"])
    def test_insert_at_wrong_candidate_state_refused(
        self, conn: sqlite3.Connection, wrong_state: str
    ) -> None:
        campaign = _make_campaign(conn, campaign_id=f"camp_wf_insert_bad_{wrong_state}")
        candidate = _make_candidate(
            conn, campaign.id, candidate_id=f"cand_wf_insert_bad_{wrong_state}"
        )
        if wrong_state == "OPTIMIZED":
            _optimize(conn, candidate.id)
            conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            WalkForwardResultRepository(conn).insert(
                candidate_id=candidate.id,
                fold_windows_json="[]",
                fold_metrics_json="[]",
                profitable_fold_fraction=1.0,
                max_fold_profit_share=0.2,
                passed=True,
                recorded_at_utc="2020-01-01T00:00:00Z",
            )
        row = conn.execute(
            "SELECT COUNT(*) FROM walk_forward_results WHERE candidate_id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == 0

    def test_insert_own_target_state_post_hoc_refused(self, conn: sqlite3.Connection) -> None:
        """A candidate already AT `WALK_FORWARD_PASSED` cannot receive a
        SECOND raw `walk_forward_results` insert -- it is no longer
        `OUT_OF_SAMPLE_PASSED` by the time of this second attempt."""
        campaign = _make_campaign(conn, campaign_id="camp_wf_insert_post_hoc")
        candidate = _stage_to_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_wf_insert_post_hoc"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO walk_forward_results (candidate_id, fold_windows_json, "
                "fold_metrics_json, profitable_fold_fraction, max_fold_profit_share, passed, "
                "recorded_at_utc) VALUES (?, '[]', '[]', 1.0, 0.2, 1, '2020-01-01T00:00:00Z')",
                (candidate.id,),
            )

    def test_insert_for_nonexistent_candidate_refused(self, conn: sqlite3.Connection) -> None:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO walk_forward_results (candidate_id, fold_windows_json, "
                "fold_metrics_json, profitable_fold_fraction, max_fold_profit_share, passed, "
                "recorded_at_utc) VALUES (?, '[]', '[]', 1.0, 0.2, 1, '2020-01-01T00:00:00Z')",
                (999_999,),
            )


class TestSensitivityResultsInsertOriginGuard:
    """`sensitivity_results_insert_requires_walk_forward_passed_
    candidate`: the candidate must be `WALK_FORWARD_PASSED` at INSERT
    time."""

    def test_legit_gate_path_insert_succeeds(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_insert_ok")
        candidate = _stage_to_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_insert_ok"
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
        row = conn.execute(
            "SELECT COUNT(*) FROM sensitivity_results WHERE candidate_id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == 1

    @pytest.mark.parametrize("wrong_state", ["IDEA", "OUT_OF_SAMPLE_PASSED"])
    def test_insert_at_wrong_candidate_state_refused(
        self, conn: sqlite3.Connection, wrong_state: str
    ) -> None:
        campaign = _make_campaign(conn, campaign_id=f"camp_sens_insert_bad_{wrong_state}")
        if wrong_state == "OUT_OF_SAMPLE_PASSED":
            candidate = _stage_to_out_of_sample_passed(
                conn, campaign.id, candidate_id=f"cand_sens_insert_bad_{wrong_state}"
            )
        else:
            candidate = _make_candidate(
                conn, campaign.id, candidate_id=f"cand_sens_insert_bad_{wrong_state}"
            )
        with pytest.raises(sqlite3.IntegrityError):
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
        row = conn.execute(
            "SELECT COUNT(*) FROM sensitivity_results WHERE candidate_id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == 0

    def test_insert_for_nonexistent_candidate_refused(self, conn: sqlite3.Connection) -> None:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO sensitivity_results (candidate_id, base_params_json, "
                "grid_points_json, grid_metrics_json, robust_point_fraction, "
                "baseline_net_profit, evaluation_from_utc, evaluation_to_utc, passed, "
                "recorded_at_utc) VALUES (?, '{}', '[]', '[]', 1.0, 10.0, '2020-01-01', "
                "'2020-05-31', 1, '2020-01-01T00:00:00Z')",
                (999_999,),
            )


class TestMonteCarloResultsInsertOriginGuard:
    """`monte_carlo_results_insert_requires_sensitivity_passed_
    candidate`: the candidate must be `SENSITIVITY_PASSED` at INSERT
    time."""

    def test_legit_gate_path_insert_succeeds(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_mc_insert_ok")
        candidate = _stage_to_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_mc_insert_ok"
        )
        MonteCarloResultRepository(conn).insert(
            candidate_id=candidate.id,
            passed=True,
            real_max_drawdown=10.0,
            result_json="{}",
            recorded_at_utc="2020-01-01T00:00:00Z",
        )
        row = conn.execute(
            "SELECT COUNT(*) FROM monte_carlo_results WHERE candidate_id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == 1

    @pytest.mark.parametrize("wrong_state", ["IDEA", "WALK_FORWARD_PASSED"])
    def test_insert_at_wrong_candidate_state_refused(
        self, conn: sqlite3.Connection, wrong_state: str
    ) -> None:
        campaign = _make_campaign(conn, campaign_id=f"camp_mc_insert_bad_{wrong_state}")
        if wrong_state == "WALK_FORWARD_PASSED":
            candidate = _stage_to_walk_forward_passed(
                conn, campaign.id, candidate_id=f"cand_mc_insert_bad_{wrong_state}"
            )
        else:
            candidate = _make_candidate(
                conn, campaign.id, candidate_id=f"cand_mc_insert_bad_{wrong_state}"
            )
        with pytest.raises(sqlite3.IntegrityError):
            MonteCarloResultRepository(conn).insert(
                candidate_id=candidate.id,
                passed=True,
                real_max_drawdown=10.0,
                result_json="{}",
                recorded_at_utc="2020-01-01T00:00:00Z",
            )
        row = conn.execute(
            "SELECT COUNT(*) FROM monte_carlo_results WHERE candidate_id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == 0

    def test_insert_for_nonexistent_candidate_refused(self, conn: sqlite3.Connection) -> None:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO monte_carlo_results (candidate_id, backtest_id, passed, "
                "real_max_drawdown, result_json, recorded_at_utc) VALUES (?, NULL, 1, 10.0, "
                "'{}', '2020-01-01T00:00:00Z')",
                (999_999,),
            )


class TestWalkForwardPassedEvidenceRequiredGuard:
    """`candidates_walk_forward_passed_requires_passed_result`: raw
    UPDATE to `WALK_FORWARD_PASSED` requires a same-candidate `passed=1`
    `walk_forward_results` row."""

    def test_legit_gate_path_update_succeeds(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_wf_update_ok")
        candidate = _stage_to_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_wf_update_ok"
        )
        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == "WALK_FORWARD_PASSED"

    def test_raw_update_with_no_evidence_row_refused(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_wf_update_none")
        candidate = _stage_to_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_wf_update_none"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET state = 'WALK_FORWARD_PASSED' WHERE id = ?",
                (candidate.id,),
            )
        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == "OUT_OF_SAMPLE_PASSED"

    def test_raw_update_with_passed_zero_row_refused(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_wf_update_failed")
        candidate = _stage_to_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_wf_update_failed", passed=0
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET state = 'WALK_FORWARD_PASSED' WHERE id = ?",
                (candidate.id,),
            )
        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == "OUT_OF_SAMPLE_PASSED"

    def test_raw_update_with_different_candidates_row_refused(
        self, conn: sqlite3.Connection
    ) -> None:
        # Two SEPARATE campaigns -- `candidates_no_insert_after_campaign_
        # oos` refuses a second candidate in the SAME campaign once that
        # campaign has an `oos_results` row.
        owner_campaign = _make_campaign(conn, campaign_id="camp_wf_update_cross_owner")
        victim_campaign = _make_campaign(conn, campaign_id="camp_wf_update_cross_victim")
        owner = _stage_to_walk_forward_passed(
            conn, owner_campaign.id, candidate_id="cand_wf_update_cross_owner"
        )
        victim = _stage_to_out_of_sample_passed(
            conn, victim_campaign.id, candidate_id="cand_wf_update_cross_victim"
        )
        assert owner.id != victim.id
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET state = 'WALK_FORWARD_PASSED' WHERE id = ?",
                (victim.id,),
            )
        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (victim.id,)
        ).fetchone()
        assert row[0] == "OUT_OF_SAMPLE_PASSED"


class TestSensitivityPassedEvidenceRequiredGuard:
    """`candidates_sensitivity_passed_requires_passed_result`: raw
    UPDATE to `SENSITIVITY_PASSED` requires a same-candidate `passed=1`
    `sensitivity_results` row."""

    def test_legit_gate_path_update_succeeds(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_update_ok")
        candidate = _stage_to_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_sens_update_ok"
        )
        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == "SENSITIVITY_PASSED"

    def test_raw_update_with_no_evidence_row_refused(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_update_none")
        candidate = _stage_to_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_sens_update_none"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET state = 'SENSITIVITY_PASSED' WHERE id = ?",
                (candidate.id,),
            )
        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == "WALK_FORWARD_PASSED"

    def test_raw_update_with_passed_zero_row_refused(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sens_update_failed")
        candidate = _stage_to_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_sens_update_failed", passed=0
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET state = 'SENSITIVITY_PASSED' WHERE id = ?",
                (candidate.id,),
            )
        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == "WALK_FORWARD_PASSED"

    def test_raw_update_with_different_candidates_row_refused(
        self, conn: sqlite3.Connection
    ) -> None:
        owner_campaign = _make_campaign(conn, campaign_id="camp_sens_update_cross_owner")
        victim_campaign = _make_campaign(conn, campaign_id="camp_sens_update_cross_victim")
        owner = _stage_to_sensitivity_passed(
            conn, owner_campaign.id, candidate_id="cand_sens_update_cross_owner"
        )
        victim = _stage_to_walk_forward_passed(
            conn, victim_campaign.id, candidate_id="cand_sens_update_cross_victim"
        )
        assert owner.id != victim.id
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET state = 'SENSITIVITY_PASSED' WHERE id = ?",
                (victim.id,),
            )
        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (victim.id,)
        ).fetchone()
        assert row[0] == "WALK_FORWARD_PASSED"


class TestMonteCarloPassedEvidenceRequiredGuard:
    """`candidates_monte_carlo_passed_requires_passed_result`: raw
    UPDATE to `MONTE_CARLO_PASSED` requires a same-candidate `passed=1`
    `monte_carlo_results` row."""

    def test_legit_gate_path_update_succeeds(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_mc_update_ok")
        candidate = _stage_to_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_mc_update_ok"
        )
        MonteCarloResultRepository(conn).insert(
            candidate_id=candidate.id,
            passed=True,
            real_max_drawdown=10.0,
            result_json="{}",
            recorded_at_utc="2020-01-01T00:00:00Z",
        )
        conn.execute(
            "UPDATE candidates SET state = 'MONTE_CARLO_PASSED' WHERE id = ?", (candidate.id,)
        )
        conn.commit()
        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == "MONTE_CARLO_PASSED"

    def test_raw_update_with_no_evidence_row_refused(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_mc_update_none")
        candidate = _stage_to_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_mc_update_none"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET state = 'MONTE_CARLO_PASSED' WHERE id = ?",
                (candidate.id,),
            )
        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == "SENSITIVITY_PASSED"

    def test_raw_update_with_passed_zero_row_refused(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_mc_update_failed")
        candidate = _stage_to_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_mc_update_failed"
        )
        MonteCarloResultRepository(conn).insert(
            candidate_id=candidate.id,
            passed=False,
            real_max_drawdown=10.0,
            result_json="{}",
            recorded_at_utc="2020-01-01T00:00:00Z",
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET state = 'MONTE_CARLO_PASSED' WHERE id = ?",
                (candidate.id,),
            )
        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == "SENSITIVITY_PASSED"

    def test_raw_update_with_different_candidates_row_refused(
        self, conn: sqlite3.Connection
    ) -> None:
        owner_campaign = _make_campaign(conn, campaign_id="camp_mc_update_cross_owner")
        victim_campaign = _make_campaign(conn, campaign_id="camp_mc_update_cross_victim")
        owner = _stage_to_sensitivity_passed(
            conn, owner_campaign.id, candidate_id="cand_mc_update_cross_owner"
        )
        MonteCarloResultRepository(conn).insert(
            candidate_id=owner.id,
            passed=True,
            real_max_drawdown=10.0,
            result_json="{}",
            recorded_at_utc="2020-01-01T00:00:00Z",
        )
        victim = _stage_to_sensitivity_passed(
            conn, victim_campaign.id, candidate_id="cand_mc_update_cross_victim"
        )
        assert owner.id != victim.id
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET state = 'MONTE_CARLO_PASSED' WHERE id = ?",
                (victim.id,),
            )
        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (victim.id,)
        ).fetchone()
        assert row[0] == "SENSITIVITY_PASSED"


class TestCandidateRejectedRemainsUnguarded:
    """Negative control: the migration-008 evidence-required UPDATE
    triggers apply ONLY to the three PASSED states, never to
    `CANDIDATE_REJECTED` -- that edge remains reachable with zero
    evidence, by design, from any of these gates' own fail paths."""

    def test_candidate_rejected_reachable_with_zero_evidence(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_reject_zero_evidence")
        candidate = _make_candidate(
            conn, campaign.id, candidate_id="cand_reject_zero_evidence"
        )
        conn.execute(
            "UPDATE candidates SET state = 'CANDIDATE_REJECTED' WHERE id = ?", (candidate.id,)
        )
        conn.commit()
        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == "CANDIDATE_REJECTED"


class TestEvidenceTablesAreOnePerCandidateEvenUnderReplace:
    """Full-review residual (all three reviewers): the three evidence
    tables gain `*_one_per_candidate` BEFORE INSERT triggers so an
    `INSERT OR REPLACE` cannot overwrite an existing (e.g. passed=0)
    evidence row with a forged passed=1 one -- even on an attacker's
    own connection with `PRAGMA recursive_triggers = OFF`, where the
    migration-007 BEFORE DELETE `*_no_delete` trigger would NOT fire on
    REPLACE's delete half. A BEFORE INSERT trigger fires on REPLACE's
    insert half regardless of that pragma, so its RAISE(ABORT) backs out
    the whole statement (mirrors `oos_results_one_per_campaign`)."""

    def test_insert_or_replace_walk_forward_row_refused_with_recursive_triggers_off(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_replace_wf")
        candidate = _stage_to_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_replace_wf"
        )
        # Simulate the attacker's own connection: recursive_triggers OFF, so
        # REPLACE's implicit DELETE would NOT fire walk_forward_results_no_delete.
        conn.execute("PRAGMA recursive_triggers = OFF")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT OR REPLACE INTO walk_forward_results "
                "(candidate_id, fold_windows_json, fold_metrics_json, "
                "profitable_fold_fraction, max_fold_profit_share, passed, recorded_at_utc) "
                "VALUES (?, '[]', '[]', 1.0, 0.2, 1, '2020-01-01T00:00:00Z')",
                (candidate.id,),
            )
        conn.rollback()
        # The original row is untouched (still exactly one).
        count = conn.execute(
            "SELECT COUNT(*) FROM walk_forward_results WHERE candidate_id = ?", (candidate.id,)
        ).fetchone()[0]
        assert count == 1


class TestCandidatesCannotBeBornApprovedForDemo:
    """F3 regression: a raw `INSERT INTO candidates` carrying an
    already-terminal `state='APPROVED_FOR_DEMO'` is aborted by migration
    002's `candidates_insert_must_be_initial_state` BEFORE INSERT trigger
    -- a candidate can never be born straight into the approved state,
    bypassing the freeze gate and its `approved_packages` structural
    lock. Mirrors `test_storage_campaigns.py`'s
    `TestCandidateInsertMustBeInitialState`, pinned here to this specific
    terminal state."""

    def test_raw_insert_born_approved_for_demo_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_born_approved")
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO candidates (campaign_id, candidate_id, state, params_json, "
                "generation, optimization_passes, parameter_count, complexity_score, "
                "created_at_utc) VALUES (?, 'cand_born_approved', 'APPROVED_FOR_DEMO', "
                "'{}', 1, 0, 5, 1.0, '2020-01-01T00:00:00Z')",
                (campaign.id,),
            )

        count = conn.execute(
            "SELECT COUNT(*) FROM candidates WHERE candidate_id = ?",
            ("cand_born_approved",),
        ).fetchone()[0]
        assert count == 0


class TestCandidateRejectedIsTerminalAtDbLayer:
    """Full-review residual: `candidates_no_reopen_after_rejected` makes
    CANDIDATE_REJECTED structurally terminal for candidates (mirroring
    `campaigns_no_reopen_after_rejected`), so a raw UPDATE cannot move a
    rejected candidate back to a PASSED state its own genuine passed=1
    evidence would still satisfy."""

    def test_rejected_candidate_cannot_be_reopened_to_earlier_passed_state(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_no_reopen")
        candidate = _stage_to_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_no_reopen"
        )
        # A later rung rejects it (fail path reaches CANDIDATE_REJECTED).
        conn.execute(
            "UPDATE candidates SET state = 'CANDIDATE_REJECTED' WHERE id = ?", (candidate.id,)
        )
        conn.commit()
        # Its genuine passed=1 sensitivity_results row still exists, but the
        # candidate can no longer be moved back out of CANDIDATE_REJECTED.
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET state = 'SENSITIVITY_PASSED' WHERE id = ?", (candidate.id,)
            )
        conn.rollback()
        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == "CANDIDATE_REJECTED"
