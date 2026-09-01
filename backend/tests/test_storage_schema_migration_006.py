"""Tests for migration 006 (`rtb.storage.schema`, change
`campaign-sensitivity`, PR3) -- the additive `sensitivity_results` table
persisting `rtb.sensitivity.models.SensitivityResult`'s base params,
grid points, and per-point metrics, plus
`rtb.storage.campaigns.SensitivityResultRepository`.

Mandatory RED tests: written before migration 006 was appended to
`schema.MIGRATIONS` and `SensitivityResultRepository` existed in
`campaigns.py`. Mirrors `test_storage_schema_migration_005.py`'s
structure exactly: golden hash-pinned migrations 001-005 (proving
migration 006 never mutates any prior migration script), `user_version`
reaches 6, table created, downgrade below 6 still rejected.

Migration 006's OWN SQL text is also golden hash-pinned
(`_MIGRATION_006_GOLDEN_SHA256`), captured AFTER this PR's evaluation-
window columns (`evaluation_from_utc`/`evaluation_to_utc`) were added --
this is the ONE migration whose golden hash is expected to move in this
change; every earlier migration's hash (001-005) must never move again.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from rtb.storage import db, schema
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateRepository,
    SensitivityResultRepository,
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

# Golden hashes of migrations 001-005's SQL text, captured from
# `schema.py` BEFORE this change (PR3) touched the file at all -- proves
# migration 006 is purely additive and never mutates any prior migration
# script. The 001-004 hashes are the same golden values pinned by
# `test_storage_schema_migration_005.py`; the 005 hash was captured
# fresh from this codebase before this PR's edits.
_MIGRATION_001_GOLDEN_SHA256 = "cc15877d44f2930ff66fee128a55f5adff130ffdf23a178746fe3ff051e38a5c"
_MIGRATION_002_GOLDEN_SHA256 = "92f6b9dc7ba2396ecd5d082cd0ce33cc6f1b64cfa3d9d91200132d29cbdb4eaa"
_MIGRATION_003_GOLDEN_SHA256 = "8bd6c136f56f07d48c76188116c8556cff7671c086211362f8b502dac6f1e932"
_MIGRATION_004_GOLDEN_SHA256 = "ed142bf1dc7ba34af6b646f8801a2252a1fe7f640a74f0699bb3894153101b89"
_MIGRATION_005_GOLDEN_SHA256 = "10b5d94b6082a987719f06e542bbc80945e11a1228e853c63450c11eae509eb0"

# Golden hash of migration 006's OWN SQL text -- captured AFTER this PR
# added the `evaluation_from_utc`/`evaluation_to_utc` columns to
# `sensitivity_results` (change `campaign-sensitivity`, Judgment Day
# hardening round, fix "persist the evaluation window in
# sensitivity_results"), so it pins the FINAL text, not an intermediate
# one. Migration 006 is new in this change -- pinning its own hash here
# (rather than only the prior migrations') is what makes this test
# module's "migrations 001-005 golden-hash-pinned" docstring claim
# actually complete: with this addition, EVERY migration this codebase
# has ever shipped up to and including 006 is tamper-evident.
_MIGRATION_006_GOLDEN_SHA256 = "a5212cf8aa494325e628c0b93c47a4e5c37661cae33cb9be736b4dd70bd71aa2"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str = "camp_006"):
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


def _stage_candidate_to_walk_forward_passed(
    conn: sqlite3.Connection, campaign_row_id: int, *, candidate_id: str
):
    """Correctly-staged raw staircase (change
    `state-machine-structural-hardening`): advance a fresh candidate to
    `WALK_FORWARD_PASSED`, inserting each rung's own `passed=1` evidence
    row BEFORE the candidate UPDATE that rung's migration-008
    evidence-required trigger will check for -- mirroring the real
    gates' own insert-before-update ordering exactly. Needed here
    because `SensitivityResultRepository.insert()` now requires
    (migration 008's `sensitivity_results_insert_requires_walk_forward_
    passed_candidate` INSERT-origin trigger) the candidate to be
    `WALK_FORWARD_PASSED` at insert time -- a fresh `IDEA` candidate no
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
    conn.commit()
    return CandidateRepository(conn).get(candidate_id)


def _make_base_params_json() -> str:
    return json.dumps({"period": 14}, separators=(",", ":"))


def _make_grid_points_json() -> str:
    return json.dumps(
        [
            {"index": 0, "param_name": None, "offset": 0, "params": {"period": 14}},
            {"index": 1, "param_name": "period", "offset": 1, "params": {"period": 15}},
        ],
        separators=(",", ":"),
    )


def _make_grid_metrics_json() -> str:
    return json.dumps(
        [
            {
                "index": 0,
                "param_name": None,
                "offset": 0,
                "net_profit": 100.0,
                "profit_factor": 1.5,
                "expected_payoff": 10.0,
                "total_trades": 15,
                "max_drawdown": 50.0,
                "max_drawdown_percent": 5.0,
            },
            {
                "index": 1,
                "param_name": "period",
                "offset": 1,
                "net_profit": 90.0,
                "profit_factor": 1.4,
                "expected_payoff": 9.0,
                "total_trades": 15,
                "max_drawdown": 50.0,
                "max_drawdown_percent": 5.0,
            },
        ],
        separators=(",", ":"),
    )


class TestMigration006Additivity:
    """Migration 006 is additive: user_version reaches (at least) 6,
    migrations 001-005 remain byte-identical, downgrade still rejected.

    NOTE (change `phase-6-approved-package-freezing`, PR2): the
    exact-equality (`== 6`) and un-pinned `apply_migrations(conn)`
    (implicitly targeting `latest_version()`) assertions this class
    originally had were tied to migration 006 being the newest migration
    at the time. Migration 007 (this change) is now additive on top of
    it, so these assertions are widened to `>=`/explicit
    `target_version=6` -- mirrors the SAME forward-compatible pattern
    `test_storage_schema_migration_005.py` already used (`>= 5`) for
    exactly this reason. This does not touch migration 006's own SQL
    text (still golden-hash-pinned below) or its behavior."""

    def test_fresh_connect_reaches_at_least_version_6(self, conn: sqlite3.Connection) -> None:
        assert schema.current_version(conn) >= 6
        assert schema.latest_version() >= 6

    def test_migrations_001_through_005_sql_are_byte_identical_to_golden(self) -> None:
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

    def test_migration_006_sql_is_byte_identical_to_golden(self) -> None:
        """Migration 006's OWN SQL text, pinned AFTER this PR's
        evaluation-window columns were added -- see the module docstring
        and `_MIGRATION_006_GOLDEN_SHA256`'s own comment."""
        assert (
            _sha256(schema._MIGRATION_006_SENSITIVITY_RESULTS) == _MIGRATION_006_GOLDEN_SHA256
        )

    def test_migrations_tuple_starts_with_six_entries_in_order(self) -> None:
        versions = [version for version, _ in schema.MIGRATIONS]
        assert versions[:6] == [1, 2, 3, 4, 5, 6]

    def test_migration_006_does_not_drop_or_alter_existing_tables(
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
        }

    def test_downgrade_below_version_6_still_rejected(self, conn: sqlite3.Connection) -> None:
        version_before = schema.current_version(conn)
        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=5)
        assert schema.current_version(conn) == version_before

    def test_migration_006_applies_on_top_of_existing_version_5_database(
        self, tmp_path: Path
    ) -> None:
        db_path = tmp_path / "migration_006_upgrade.sqlite3"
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
        conn.commit()

        result = schema.apply_migrations(conn, target_version=6)

        assert result == 6
        assert schema.current_version(conn) == 6


class TestSensitivityResultsSchema:
    """Structural shape of the new table -- STRICT, `candidate_id`
    UNIQUE + FK, `passed` boolean-CHECK, no impact on any prior table
    or trigger."""

    def test_sensitivity_results_is_strict_table(self, conn: sqlite3.Connection) -> None:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='sensitivity_results'"
        ).fetchone()
        assert row is not None
        assert "STRICT" in row[0]

    def test_candidate_id_unique_rejects_second_row_for_same_candidate(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn)
        candidate = _stage_candidate_to_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_unique"
        )
        repo = SensitivityResultRepository(conn)
        repo.insert(
            candidate_id=candidate.id,
            base_params_json=_make_base_params_json(),
            grid_points_json=_make_grid_points_json(),
            grid_metrics_json=_make_grid_metrics_json(),
            robust_point_fraction=1.0,
            baseline_net_profit=100.0,
            evaluation_from_utc="2020-01-01",
            evaluation_to_utc="2020-05-31",
            passed=True,
            recorded_at_utc="2020-06-01T00:00:00Z",
        )

        with pytest.raises(sqlite3.IntegrityError):
            repo.insert(
                candidate_id=candidate.id,
                base_params_json=_make_base_params_json(),
                grid_points_json=_make_grid_points_json(),
                grid_metrics_json=_make_grid_metrics_json(),
                robust_point_fraction=0.2,
                baseline_net_profit=-10.0,
                evaluation_from_utc="2020-01-01",
                evaluation_to_utc="2020-05-31",
                passed=False,
                recorded_at_utc="2020-06-02T00:00:00Z",
            )

    def test_oos_results_and_transition_log_triggers_untouched(
        self, conn: sqlite3.Connection
    ) -> None:
        """No new migration-006 statement re-defines or drops any prior
        migration's trigger -- write-once/append-only enforcement on
        `oos_results`/`transition_log` is exactly as it was."""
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


class TestSensitivityResultRepository:
    """`insert()`/`get()` round-trip -- deterministic JSON persisted
    verbatim."""

    def test_insert_then_get_round_trips(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_006_repo")
        candidate = _stage_candidate_to_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_006_repo"
        )
        base_params_json = _make_base_params_json()
        grid_points_json = _make_grid_points_json()
        grid_metrics_json = _make_grid_metrics_json()

        inserted = SensitivityResultRepository(conn).insert(
            candidate_id=candidate.id,
            base_params_json=base_params_json,
            grid_points_json=grid_points_json,
            grid_metrics_json=grid_metrics_json,
            robust_point_fraction=0.8,
            baseline_net_profit=100.0,
            evaluation_from_utc="2020-01-01",
            evaluation_to_utc="2020-05-31",
            passed=True,
            recorded_at_utc="2020-06-01T00:00:00Z",
        )

        fetched = SensitivityResultRepository(conn).get(candidate.id)
        assert fetched is not None
        assert fetched.id == inserted.id
        assert fetched.candidate_id == candidate.id
        assert fetched.passed is True
        assert fetched.robust_point_fraction == 0.8
        assert fetched.baseline_net_profit == 100.0
        assert fetched.evaluation_from_utc == "2020-01-01"
        assert fetched.evaluation_to_utc == "2020-05-31"
        assert json.loads(fetched.base_params_json) == json.loads(base_params_json)
        assert json.loads(fetched.grid_points_json) == json.loads(grid_points_json)
        assert json.loads(fetched.grid_metrics_json) == json.loads(grid_metrics_json)
        assert fetched.recorded_at_utc == "2020-06-01T00:00:00Z"

    def test_get_returns_none_when_no_result_recorded(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_006_none")
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_006_none")

        assert SensitivityResultRepository(conn).get(candidate.id) is None
