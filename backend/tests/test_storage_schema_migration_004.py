"""Tests for migration 004 (`rtb.storage.schema`, change
`phase-5-monte-carlo-robustness`, PR2) -- the additive
`monte_carlo_results` table persisting
`rtb.robustness.models.MonteCarloResult` JSON, plus
`rtb.storage.campaigns.MonteCarloResultRepository`.

Mandatory RED tests (user's explicit PR2 instructions): written before
migration 004 was appended to `schema.MIGRATIONS` and
`MonteCarloResultRepository` existed in `campaigns.py`. Demonstrated RED
by temporarily reverting both files to their pre-PR2 (migration-003-only)
state and re-running this file -- every test that depends on the new
table/repository genuinely failed (`AttributeError` for the missing
golden constant/repository, `sqlite3.OperationalError: no such table:
monte_carlo_results`, or `current_version() == 3` instead of `4`). See
this change's `apply-progress` Engram artifact for the exact captured
RED output. They now pass against migration 004 and the repository.

Mirrors `test_storage_schema_migration_003.py`'s structure: golden
hash-pinned migrations 001/002/003 (proving migration 004 never mutates
any prior migration script), `user_version` reaches 4, table created,
downgrade below 4 still rejected.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from rtb.robustness.models import MonteCarloResult
from rtb.storage import db, schema
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateRepository,
    MonteCarloResultRepository,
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

# Golden hashes of migrations 001/002/003's SQL text, captured from
# `schema.py` BEFORE this change (PR2) touched the file at all -- proves
# migration 004 is purely additive and never mutates any prior migration
# script (mandatory RED test: "Migration 004 additive; 001/002/003
# byte-identical; downgrade rejected"). The 001/002 hashes are the same
# golden values pinned by `test_storage_schema_migration_003.py`; the 003
# hash was captured fresh from this codebase before this PR's edits.
_MIGRATION_001_GOLDEN_SHA256 = "cc15877d44f2930ff66fee128a55f5adff130ffdf23a178746fe3ff051e38a5c"
_MIGRATION_002_GOLDEN_SHA256 = "92f6b9dc7ba2396ecd5d082cd0ce33cc6f1b64cfa3d9d91200132d29cbdb4eaa"
_MIGRATION_003_GOLDEN_SHA256 = "8bd6c136f56f07d48c76188116c8556cff7671c086211362f8b502dac6f1e932"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str = "camp_004"):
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


def _stage_candidate_to_sensitivity_passed(
    conn: sqlite3.Connection, campaign_row_id: int, *, candidate_id: str
):
    """Correctly-staged raw staircase (change
    `state-machine-structural-hardening`): advance a fresh candidate to
    `SENSITIVITY_PASSED` one rung at a time, inserting each rung's own
    `passed=1` evidence row BEFORE the candidate UPDATE that rung's
    migration-008 evidence-required trigger will check for -- mirroring
    the real gates' own insert-before-update ordering exactly. Needed
    here because `MonteCarloResultRepository.insert()` now requires
    (migration 008's `monte_carlo_results_insert_requires_sensitivity_
    passed_candidate` INSERT-origin trigger) the candidate to be
    `SENSITIVITY_PASSED` at insert time -- a fresh `IDEA` candidate no
    longer suffices."""
    candidate = _make_candidate(conn, campaign_row_id, candidate_id=candidate_id)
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
    conn.execute(
        "INSERT INTO walk_forward_results (candidate_id, fold_windows_json, "
        "fold_metrics_json, profitable_fold_fraction, max_fold_profit_share, passed, "
        "provenance_json, provenance_sha256, recorded_at_utc) "
        "VALUES (?, '[]', '[]', 1.0, 0.2, 1, '{}', ?, '2020-01-01T00:00:00Z')",
        (candidate.id, hashlib.sha256(b"{}").hexdigest()),
    )
    conn.execute(
        "UPDATE candidates SET state = 'WALK_FORWARD_PASSED' WHERE id = ?", (candidate.id,)
    )
    conn.execute(
        "INSERT INTO sensitivity_results (candidate_id, base_params_json, "
        "grid_points_json, grid_metrics_json, robust_point_fraction, "
        "baseline_net_profit, evaluation_from_utc, evaluation_to_utc, passed, "
        "recorded_at_utc) VALUES (?, '{}', '[]', '[]', 1.0, 10.0, '2020-01-01', "
        "'2020-05-31', 1, '2020-01-01T00:00:00Z')",
        (candidate.id,),
    )
    conn.execute(
        "UPDATE candidates SET state = 'SENSITIVITY_PASSED' WHERE id = ?", (candidate.id,)
    )
    conn.commit()
    return CandidateRepository(conn).get(candidate_id)


def _make_result_json() -> str:
    result = MonteCarloResult(
        n_simulations=1000,
        seed=1,
        methods=("cost", "reorder", "bootstrap", "dropout"),
        starting_balance=10000.0,
        dd_p50=1000.0,
        dd_p80=1600.0,
        dd_p90=2000.0,
        dd_p95=2400.0,
        profit_p10=-200.0,
        profit_p50=500.0,
        profit_p90=1500.0,
        losing_streak_p50=3.0,
        losing_streak_p90=6.0,
        losing_streak_max=8,
        risk_of_ruin=0.02,
        expectancy_ci_low=-5.0,
        expectancy_ci_mid=10.0,
        expectancy_ci_high=25.0,
        prob_end_negative=0.15,
    )
    return result.to_json()


class TestMigration004Additivity:
    """Migration 004 is additive: user_version reaches (at least) 4,
    migrations 001/002/003 remain byte-identical, downgrade still
    rejected.

    NOTE (change `campaign-walk-forward`, PR3): the exact-equality
    (`== 4`) and un-pinned `apply_migrations(conn)` (implicitly
    targeting `latest_version()`) assertions this class originally had
    were tied to migration 004 being the newest migration at the time.
    Migration 005 (this change) is now additive on top of it, so these
    assertions are widened to `>=`/explicit `target_version=4` —
    mirrors the SAME forward-compatible pattern
    `test_storage_schema_migration_003.py` already used (`>= 3`) for
    exactly this reason. This does not touch migration 004's own SQL
    text (still golden-hash-pinned below) or its behavior."""

    def test_fresh_connect_reaches_at_least_version_4(self, conn: sqlite3.Connection) -> None:
        assert schema.current_version(conn) >= 4
        assert schema.latest_version() >= 4

    def test_migrations_001_002_003_sql_are_byte_identical_to_golden(self) -> None:
        assert _sha256(schema._MIGRATION_001_INITIAL_SCHEMA) == _MIGRATION_001_GOLDEN_SHA256
        assert _sha256(schema._MIGRATION_002_CAMPAIGNS) == _MIGRATION_002_GOLDEN_SHA256
        assert (
            _sha256(schema._MIGRATION_003_OOS_INSERT_OWNERSHIP_GUARD)
            == _MIGRATION_003_GOLDEN_SHA256
        )

    def test_migrations_tuple_starts_with_four_entries_in_order(self) -> None:
        versions = [version for version, _ in schema.MIGRATIONS]
        assert versions[:4] == [1, 2, 3, 4]

    def test_migration_004_does_not_drop_or_alter_existing_tables(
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
        }

    def test_downgrade_below_version_4_still_rejected(self, conn: sqlite3.Connection) -> None:
        version_before = schema.current_version(conn)
        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=3)
        assert schema.current_version(conn) == version_before

    def test_migration_004_applies_on_top_of_existing_version_3_database(
        self, tmp_path: Path
    ) -> None:
        db_path = tmp_path / "migration_004_upgrade.sqlite3"
        conn = sqlite3.connect(db_path)
        conn.executescript(schema._MIGRATION_001_INITIAL_SCHEMA)
        conn.execute("PRAGMA user_version = 1")
        conn.executescript(schema._MIGRATION_002_CAMPAIGNS)
        conn.execute("PRAGMA user_version = 2")
        conn.executescript(schema._MIGRATION_003_OOS_INSERT_OWNERSHIP_GUARD)
        conn.execute("PRAGMA user_version = 3")
        conn.commit()

        result = schema.apply_migrations(conn, target_version=4)

        assert result == 4
        assert schema.current_version(conn) == 4


class TestMonteCarloResultsSchema:
    """Structural shape of the new table -- STRICT, `candidate_id`
    UNIQUE + FK, `passed` boolean-CHECK, no impact on any Phase 4/4b
    table or trigger."""

    def test_monte_carlo_results_is_strict_table(self, conn: sqlite3.Connection) -> None:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='monte_carlo_results'"
        ).fetchone()
        assert row is not None
        assert "STRICT" in row[0]

    def test_candidate_id_unique_rejects_second_row_for_same_candidate(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn)
        candidate = _stage_candidate_to_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_unique"
        )
        repo = MonteCarloResultRepository(conn)
        repo.insert(
            candidate_id=candidate.id,
            passed=True,
            real_max_drawdown=1500.0,
            result_json=_make_result_json(),
            recorded_at_utc="2020-06-01T00:00:00Z",
        )

        with pytest.raises(sqlite3.IntegrityError):
            repo.insert(
                candidate_id=candidate.id,
                passed=False,
                real_max_drawdown=2500.0,
                result_json=_make_result_json(),
                recorded_at_utc="2020-06-02T00:00:00Z",
            )

    def test_oos_results_and_transition_log_triggers_untouched(
        self, conn: sqlite3.Connection
    ) -> None:
        """No new migration-004 statement re-defines or drops any
        migration-002/003 trigger -- write-once/append-only enforcement
        on `oos_results`/`transition_log` is exactly as it was."""
        triggers = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'"
            ).fetchall()
        }
        assert {
            "oos_results_no_update",
            "oos_results_no_delete",
            "oos_results_one_per_campaign",
            "candidates_no_insert_after_campaign_oos",
            "candidates_insert_must_be_initial_state",
            "candidates_oos_passed_requires_passed_result",
            "candidates_freeze_after_campaign_oos",
            "candidates_no_regression_after_own_oos",
            "transition_log_no_update",
            "transition_log_no_delete",
            "oos_results_insert_requires_owned_optimized_candidate",
        } <= triggers


class TestMonteCarloResultRepository:
    """`insert()`/`get()` round-trip -- deterministic JSON persisted
    verbatim."""

    def test_insert_then_get_round_trips(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_004_repo")
        candidate = _stage_candidate_to_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_004_repo"
        )
        result_json = _make_result_json()

        inserted = MonteCarloResultRepository(conn).insert(
            candidate_id=candidate.id,
            passed=True,
            real_max_drawdown=1500.0,
            result_json=result_json,
            recorded_at_utc="2020-06-01T00:00:00Z",
        )

        fetched = MonteCarloResultRepository(conn).get(candidate.id)
        assert fetched is not None
        assert fetched.id == inserted.id
        assert fetched.candidate_id == candidate.id
        assert fetched.passed is True
        assert fetched.real_max_drawdown == 1500.0
        assert json.loads(fetched.result_json) == json.loads(result_json)
        assert fetched.recorded_at_utc == "2020-06-01T00:00:00Z"

    def test_get_returns_none_when_no_result_recorded(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_004_none")
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_004_none")

        assert MonteCarloResultRepository(conn).get(candidate.id) is None
