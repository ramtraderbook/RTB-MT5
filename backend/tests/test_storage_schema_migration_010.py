"""Tests for migration 010 (`rtb.storage.schema`, change
`phase-9b-candidate-optimization`, PR2) -- the additive, MULTI-PASS
`optimization_results` table persisting `rtb.optimization.models.
OptimizationResult` and THE LOAD-BEARING STRUCTURAL LOCK
(`candidates_optimized_requires_passed_result`).

Mandatory RED tests: written before migration 010 was appended to
`schema.MIGRATIONS`. Mirrors `test_storage_schema_migration_009.py`'s
structure exactly: golden hash-pinned migrations 001-009 (proving
migration 010 never mutates any prior migration script), `user_version`
reaches 10, tables/triggers created, downgrade below 10 still rejected,
upgrade from a version-9 database, write-once enforcement (UPDATE/
DELETE refused), the migration-008/009 `INSERT OR REPLACE` lesson
applied to `(candidate_id, pass_number)` from the start, the
insert-origin candidate-state guard, and THE LOAD-BEARING STRUCTURAL
LOCK on `candidates.state = 'OPTIMIZED'`.

Migration 010's OWN SQL text is also golden hash-pinned
(`_MIGRATION_010_GOLDEN_SHA256`).
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from pathlib import Path

import pytest

from rtb.storage import db, schema
from rtb.storage.campaigns import CampaignRepository, CandidateRepository
from rtb.storage.errors import SchemaDowngradeError

_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}

# Golden hashes of migrations 001-009's SQL text -- the SAME golden
# values pinned by `test_storage_schema_migration_009.py`, captured from
# `schema.py` BEFORE this change touched the file at all -- proves
# migration 010 is purely additive and never mutates any prior migration
# script.
_MIGRATION_001_GOLDEN_SHA256 = "cc15877d44f2930ff66fee128a55f5adff130ffdf23a178746fe3ff051e38a5c"
_MIGRATION_002_GOLDEN_SHA256 = "92f6b9dc7ba2396ecd5d082cd0ce33cc6f1b64cfa3d9d91200132d29cbdb4eaa"
_MIGRATION_003_GOLDEN_SHA256 = "8bd6c136f56f07d48c76188116c8556cff7671c086211362f8b502dac6f1e932"
_MIGRATION_004_GOLDEN_SHA256 = "ed142bf1dc7ba34af6b646f8801a2252a1fe7f640a74f0699bb3894153101b89"
_MIGRATION_005_GOLDEN_SHA256 = "10b5d94b6082a987719f06e542bbc80945e11a1228e853c63450c11eae509eb0"
_MIGRATION_006_GOLDEN_SHA256 = "a5212cf8aa494325e628c0b93c47a4e5c37661cae33cb9be736b4dd70bd71aa2"
_MIGRATION_007_GOLDEN_SHA256 = "07b8296533a4ed57a28e5062975914f2d410fd39a32702ffc7e5fa1ba2e1a37f"
_MIGRATION_008_GOLDEN_SHA256 = "2899807be0c707e0982e02a71234d6d949360277c25a304406e836a20c899fa8"
_MIGRATION_009_GOLDEN_SHA256 = "2c2b0788774dfc001a77efb0f1826dc8eced141534a5cea91f40a7f394ec5c0c"

# Golden hash of migration 010's OWN SQL text.
_MIGRATION_010_GOLDEN_SHA256 = "ab15fad7df28653d1af5c633eb83e1aac29d82e75b957c59d07a1cdd123200ea"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str = "camp_010"):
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


def _make_candidate_at_backtested(
    conn: sqlite3.Connection, campaign_row_id: int, *, candidate_id: str
):
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign_row_id,
        candidate_id=candidate_id,
        params_json='{"period": 14}',
        generation=1,
        parameter_count=1,
        complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
    )
    conn.execute("UPDATE candidates SET state = 'BACKTESTED' WHERE id = ?", (candidate.id,))
    conn.commit()
    return CandidateRepository(conn).get(candidate_id)


def _insert_optimization_result(
    conn: sqlite3.Connection,
    *,
    candidate_id: int,
    pass_number: int = 1,
    passed: int = 1,
) -> None:
    conn.execute(
        "INSERT INTO optimization_results (candidate_id, pass_number, base_params_json, "
        "grid_points_json, grid_metrics_json, scores_json, objective_name, best_index, "
        "best_params_json, best_score, evaluation_from_utc, evaluation_to_utc, passed, "
        "recorded_at_utc) VALUES (?, ?, '{}', '[]', '[]', '[]', "
        "'net_profit_over_max_drawdown', 0, '{}', 1.0, '2020-01-01', '2020-06-30', ?, "
        "'2020-01-02T00:00:00Z')",
        (candidate_id, pass_number, passed),
    )


class TestMigration010Additivity:
    """Migration 010 is additive: user_version reaches 10, migrations
    001-009 remain byte-identical, downgrade still rejected."""

    def test_fresh_connect_reaches_version_10(self, conn: sqlite3.Connection) -> None:
        # Loosened from exact-equality to >= 10 (mirrors
        # test_storage_schema_migration_003.py's own note) when migration
        # 011 was appended on top of this one -- migration 010 itself is
        # untouched; only this test file's "is 010 the LATEST migration"
        # assumption, true when this file was written, needed updating.
        assert schema.current_version(conn) >= 10
        assert schema.latest_version() >= 10

    def test_migrations_001_through_009_sql_are_byte_identical_to_golden(self) -> None:
        assert _sha256(schema._MIGRATION_001_INITIAL_SCHEMA) == _MIGRATION_001_GOLDEN_SHA256
        assert _sha256(schema._MIGRATION_002_CAMPAIGNS) == _MIGRATION_002_GOLDEN_SHA256
        assert (
            _sha256(schema._MIGRATION_003_OOS_INSERT_OWNERSHIP_GUARD)
            == _MIGRATION_003_GOLDEN_SHA256
        )
        assert _sha256(schema._MIGRATION_004_MONTE_CARLO_RESULTS) == _MIGRATION_004_GOLDEN_SHA256
        assert (
            _sha256(schema._MIGRATION_005_WALK_FORWARD_RESULTS) == _MIGRATION_005_GOLDEN_SHA256
        )
        assert (
            _sha256(schema._MIGRATION_006_SENSITIVITY_RESULTS) == _MIGRATION_006_GOLDEN_SHA256
        )
        assert _sha256(schema._MIGRATION_007_APPROVED_PACKAGES) == _MIGRATION_007_GOLDEN_SHA256
        assert (
            _sha256(schema._MIGRATION_008_ROBUSTNESS_CHAIN_LOCK) == _MIGRATION_008_GOLDEN_SHA256
        )
        assert _sha256(schema._MIGRATION_009_AUDIT_RESULTS) == _MIGRATION_009_GOLDEN_SHA256

    def test_migration_010_sql_is_byte_identical_to_golden(self) -> None:
        assert (
            _sha256(schema._MIGRATION_010_OPTIMIZATION_RESULTS) == _MIGRATION_010_GOLDEN_SHA256
        )

    def test_migrations_tuple_has_exactly_ten_entries_in_order(self) -> None:
        # Loosened to a prefix check (see the note on
        # test_fresh_connect_reaches_version_10 above) now that migration
        # 011 appends an eleventh entry.
        versions = [version for version, _ in schema.MIGRATIONS]
        assert versions[:10] == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]

    def test_migration_010_adds_exactly_one_new_table(self, conn: sqlite3.Connection) -> None:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        assert tables == {
            "strategies",
            "backtests",
            "deals",
            "baselines",
            "campaigns",
            "candidates",
            "candidate_causal_authorities",
            "oos_results",
            "oos_dispatch_owners",
            "transition_log",
            "monte_carlo_results",
            "walk_forward_results",
            "sensitivity_results",
            "approved_packages",
            "operator_jobs",
            "audit_results",
            "optimization_results",
            # change `fix/phase-5-jd-r1` (Residual A closure, migration
            # 013): additive on top of migration 010 -- this fixture
            # connection always migrates to `latest_version()`, so this
            # exact-set assertion must include every table added by any
            # LATER migration too, not only migration 010's own.
            "campaign_robustness_configs",
            # change `rtb-flow-generation-front`, Slice 4a (migration
            # 015): same reasoning as the migration-013 note above.
            "strategy_designs",
            # change `rtb-storage-migration-attestation` (migration 019):
            # same reasoning as the migration-013/015 notes above.
            "schema_migrations",
            # change `campaign-tick-data-pinning` (migration 020): same
            # reasoning as the migration-013/015/019 notes above.
            "campaign_tick_datasets",
            "campaign_true_walk_forward_configs",
        # Migration 025 added `candidate_backtests`: a candidate's
        # in-sample backtest was UNATTRIBUTABLE, so this set grows by
        # one. Exact-set is the right shape -- it makes a new table a
        # decision rather than a side effect.
        "candidate_backtests",
        # Migration 026 added `backtest_openings`: the account's opening
        # level and TIME were parsed and then dropped at ingest, so a
        # balance series read back from `deals` started one deal late.
        # Same exact-set reasoning as the note above.
        "backtest_openings",
            "monte_carlo_visualization_artifacts",
            "tester_execution_profiles",
            "execution_profile_fields",
            "execution_profile_supersessions",
            "terminal_profile_operations",
            "campaign_execution_profiles",
            "tester_execution_receipts",
            "optimization_trials",
            "professional_approval_evidence",
            "professional_stage_attempts",
            "causal_validation_results",
            "true_walk_forward_results",
            "research_requests",
            "research_request_checkpoints",
            "research_request_actions",
            "true_walk_forward_checkpoints",
            "generation_attempts",
            "generation_seeds",
            "generation_code_authorities",
            "successful_generations",
            "final_oos_owners",
            "final_oos_recoveries",
            "final_oos_bindings",
    "staged_optimization_plans",
    "staged_attempt_dispatches",
    "staged_attempt_claims",
    "staged_attempt_outcomes",
    "staged_attempt_recoveries",
    "staged_promotions",
    "staged_decisive_results",
        }

    def test_downgrade_below_version_10_still_rejected(self, conn: sqlite3.Connection) -> None:
        version_before = schema.current_version(conn)
        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=9)
        assert schema.current_version(conn) == version_before

    def test_migration_010_applies_on_top_of_existing_version_9_database(
        self, tmp_path: Path
    ) -> None:
        db_path = tmp_path / "migration_010_upgrade.sqlite3"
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
        conn.executescript(schema._MIGRATION_008_ROBUSTNESS_CHAIN_LOCK)
        conn.execute("PRAGMA user_version = 8")
        conn.executescript(schema._MIGRATION_009_AUDIT_RESULTS)
        conn.execute("PRAGMA user_version = 9")
        conn.commit()

        # Isolate migration 010's own applicability: target it explicitly
        # rather than the codebase's current latest version (now 11,
        # since migration 011 was appended on top of this one).
        result = schema.apply_migrations(conn, target_version=10)

        assert result == 10
        assert schema.current_version(conn) == 10


class TestTriggerSetPresent:
    def test_all_migration_010_triggers_exist(self, conn: sqlite3.Connection) -> None:
        triggers = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'"
            ).fetchall()
        }
        assert {
            "optimization_results_no_update",
            "optimization_results_no_delete",
            "optimization_results_insert_requires_backtested_or_optimized_candidate",
            "optimization_results_one_per_pass",
            "candidates_optimized_requires_passed_result",
        } <= triggers


class TestWriteOnce:
    def test_first_insert_succeeds(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        candidate = _make_candidate_at_backtested(conn, campaign.id, candidate_id="cand_wo_insert")
        _insert_optimization_result(conn, candidate_id=candidate.id)
        conn.commit()

        row = conn.execute(
            "SELECT COUNT(*) FROM optimization_results WHERE candidate_id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == 1

    def test_direct_update_raises_and_row_unchanged(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        candidate = _make_candidate_at_backtested(conn, campaign.id, candidate_id="cand_wo_update")
        _insert_optimization_result(conn, candidate_id=candidate.id)
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE optimization_results SET passed = 0 WHERE candidate_id = ?",
                (candidate.id,),
            )
        conn.rollback()
        row = conn.execute(
            "SELECT passed FROM optimization_results WHERE candidate_id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == 1

    def test_direct_delete_raises_and_row_unchanged(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        candidate = _make_candidate_at_backtested(conn, campaign.id, candidate_id="cand_wo_delete")
        _insert_optimization_result(conn, candidate_id=candidate.id)
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "DELETE FROM optimization_results WHERE candidate_id = ?", (candidate.id,)
            )
        conn.rollback()
        row = conn.execute(
            "SELECT COUNT(*) FROM optimization_results WHERE candidate_id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == 1


class TestMultiplePassesRecordedForOneCandidate:
    def test_second_distinct_pass_number_succeeds(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        candidate = _make_candidate_at_backtested(conn, campaign.id, candidate_id="cand_multi")
        _insert_optimization_result(conn, candidate_id=candidate.id, pass_number=1)
        conn.execute(
            "UPDATE candidates SET state = 'OPTIMIZED' WHERE id = ?", (candidate.id,)
        )
        conn.commit()

        _insert_optimization_result(conn, candidate_id=candidate.id, pass_number=2)
        conn.commit()

        row = conn.execute(
            "SELECT COUNT(*) FROM optimization_results WHERE candidate_id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == 2

    def test_replace_guard_refuses_same_pass_number_with_recursive_triggers_off(
        self, conn: sqlite3.Connection
    ) -> None:
        """The migration-008 lesson applied here: `INSERT OR REPLACE`
        targeting an existing `(candidate_id, pass_number)` fires the
        one-per-pass guard on REPLACE's own insert half, even under
        `PRAGMA recursive_triggers = OFF`."""
        campaign = _make_campaign(conn)
        candidate = _make_candidate_at_backtested(
            conn, campaign.id, candidate_id="cand_replace_guard"
        )
        _insert_optimization_result(conn, candidate_id=candidate.id, pass_number=1, passed=1)
        conn.commit()

        existing_id = conn.execute(
            "SELECT id FROM optimization_results WHERE candidate_id = ? AND pass_number = 1",
            (candidate.id,),
        ).fetchone()[0]

        conn.execute("PRAGMA recursive_triggers = OFF")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT OR REPLACE INTO optimization_results (id, candidate_id, pass_number, "
                "base_params_json, grid_points_json, grid_metrics_json, scores_json, "
                "objective_name, best_index, best_params_json, best_score, "
                "evaluation_from_utc, evaluation_to_utc, passed, recorded_at_utc) VALUES "
                "(?, ?, 1, '{}', '[]', '[]', '[]', 'net_profit_over_max_drawdown', 0, '{}', "
                "1.0, '2020-01-01', '2020-06-30', 0, '2020-01-02T00:00:00Z')",
                (existing_id, candidate.id),
            )
        conn.rollback()

        row = conn.execute(
            "SELECT passed FROM optimization_results WHERE id = ?", (existing_id,)
        ).fetchone()
        assert row[0] == 1


class TestInsertOriginGuard:
    def test_insert_refused_when_candidate_not_backtested_or_optimized(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn)
        candidate = CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand_wrong_state",
            params_json="{}",
            generation=1,
            parameter_count=1,
            complexity_score=1.0,
            created_at_utc="2020-01-01T00:00:00Z",
        )
        conn.commit()  # candidate stays at IDEA

        with pytest.raises(sqlite3.IntegrityError):
            _insert_optimization_result(conn, candidate_id=candidate.id)
        conn.rollback()


class TestCandidatesOptimizedRequiresPassedResult:
    """THE LOAD-BEARING STRUCTURAL LOCK: a raw `UPDATE candidates SET
    state = 'OPTIMIZED'` is refused with no `passed=1`
    `optimization_results` row for the candidate; the candidate stays
    `BACKTESTED`."""

    def test_raw_update_without_evidence_is_refused(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        candidate = _make_candidate_at_backtested(
            conn, campaign.id, candidate_id="cand_no_evidence"
        )

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET state = 'OPTIMIZED' WHERE id = ?", (candidate.id,)
            )
        conn.rollback()
        refreshed = CandidateRepository(conn).get("cand_no_evidence")
        assert refreshed.state == "BACKTESTED"

    def test_raw_update_with_passed_evidence_succeeds(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        candidate = _make_candidate_at_backtested(
            conn, campaign.id, candidate_id="cand_with_evidence"
        )
        _insert_optimization_result(conn, candidate_id=candidate.id, passed=1)
        conn.execute(
            "UPDATE candidates SET state = 'OPTIMIZED' WHERE id = ?", (candidate.id,)
        )
        conn.commit()

        refreshed = CandidateRepository(conn).get("cand_with_evidence")
        assert refreshed.state == "OPTIMIZED"

    def test_raw_update_with_only_failed_evidence_row_still_refused(
        self, conn: sqlite3.Connection
    ) -> None:
        """Judgment Day FIX-6: a candidate with ONLY a `passed=0`
        `optimization_results` row (never a `passed=1` one) is STILL
        refused `OPTIMIZED` -- the trigger's `AND passed = 1` predicate
        does not treat the mere PRESENCE of a same-candidate row as
        sufficient evidence."""
        campaign = _make_campaign(conn)
        candidate = _make_candidate_at_backtested(
            conn, campaign.id, candidate_id="cand_only_failed_evidence"
        )
        _insert_optimization_result(conn, candidate_id=candidate.id, passed=0)
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET state = 'OPTIMIZED' WHERE id = ?", (candidate.id,)
            )
        conn.rollback()
        refreshed = CandidateRepository(conn).get("cand_only_failed_evidence")
        assert refreshed.state == "BACKTESTED"


class TestRaiseLintScanFindsNoConcatenation:
    """Task 2.7: a RAISE-lint scan over migration 010's new trigger
    messages finds zero `||` concatenations (single string literal
    only)."""

    def test_no_double_pipe_concatenation_in_migration_010(self) -> None:
        raise_call_pattern = re.compile(r"raise\s*\(([^)]*)\)", re.IGNORECASE | re.DOTALL)
        for match in raise_call_pattern.finditer(schema._MIGRATION_010_OPTIMIZATION_RESULTS):
            assert "||" not in match.group(1), match.group(0)
