"""Tests for migration 005 (`rtb.storage.schema`, change
`campaign-walk-forward`, PR3) -- the additive `walk_forward_results`
table persisting `rtb.walkforward.models.WalkForwardResult`'s fold
windows/metrics, plus `rtb.storage.campaigns.WalkForwardResultRepository`.

Mandatory RED tests: written before migration 005 was appended to
`schema.MIGRATIONS` and `WalkForwardResultRepository` existed in
`campaigns.py`. Mirrors `test_storage_schema_migration_004.py`'s
structure exactly: golden hash-pinned migrations 001/002/003/004
(proving migration 005 never mutates any prior migration script),
`user_version` reaches 5, table created, downgrade below 5 still
rejected.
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

# Golden hashes of migrations 001/002/003/004's SQL text, captured from
# `schema.py` BEFORE this change (PR3) touched the file at all -- proves
# migration 005 is purely additive and never mutates any prior migration
# script. The 001/002/003 hashes are the same golden values pinned by
# `test_storage_schema_migration_004.py`; the 004 hash was captured
# fresh from this codebase before this PR's edits.
_MIGRATION_001_GOLDEN_SHA256 = "cc15877d44f2930ff66fee128a55f5adff130ffdf23a178746fe3ff051e38a5c"
_MIGRATION_002_GOLDEN_SHA256 = "92f6b9dc7ba2396ecd5d082cd0ce33cc6f1b64cfa3d9d91200132d29cbdb4eaa"
_MIGRATION_003_GOLDEN_SHA256 = "8bd6c136f56f07d48c76188116c8556cff7671c086211362f8b502dac6f1e932"
_MIGRATION_004_GOLDEN_SHA256 = "ed142bf1dc7ba34af6b646f8801a2252a1fe7f640a74f0699bb3894153101b89"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str = "camp_005"):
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


def _stage_candidate_to_out_of_sample_passed(
    conn: sqlite3.Connection, campaign_row_id: int, *, candidate_id: str
):
    """Correctly-staged raw staircase (change
    `state-machine-structural-hardening`): advance a fresh candidate to
    `OUT_OF_SAMPLE_PASSED`, inserting its `passed=1` `oos_results` row
    BEFORE the candidate UPDATE, mirroring `record_oos_result()`'s own
    insert-before-update ordering. Needed here because
    `WalkForwardResultRepository.insert()` now requires (migration 008's
    `walk_forward_results_insert_requires_oos_passed_candidate`
    INSERT-origin trigger) the candidate to be `OUT_OF_SAMPLE_PASSED` at
    insert time -- a fresh `IDEA` candidate no longer suffices."""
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
    conn.commit()
    return CandidateRepository(conn).get(candidate_id)


def _make_fold_windows_json() -> str:
    return json.dumps(
        [{"index": 0, "from_date": "2020-01-02", "to_date": "2020-02-06"}],
        separators=(",", ":"),
    )


def _make_fold_metrics_json() -> str:
    return json.dumps(
        [
            {
                "index": 0,
                "from_date": "2020-01-02",
                "to_date": "2020-02-06",
                "net_profit": 100.0,
                "profit_factor": 1.5,
                "expected_payoff": 10.0,
                "total_trades": 15,
                "max_drawdown": 50.0,
                "max_drawdown_percent": 5.0,
            }
        ],
        separators=(",", ":"),
    )


class TestMigration005Additivity:
    """Migration 005 is additive: user_version reaches (at least) 5,
    migrations 001/002/003/004 remain byte-identical, downgrade still
    rejected.

    NOTE (change `campaign-sensitivity`, PR3): the exact-equality
    (`== 5`) and un-pinned `apply_migrations(conn)` (implicitly
    targeting `latest_version()`) assertions this class originally had
    were tied to migration 005 being the newest migration at the time.
    Migration 006 (this change) is now additive on top of it, so these
    assertions are widened to `>=`/explicit `target_version=5` --
    mirrors the SAME forward-compatible pattern
    `test_storage_schema_migration_004.py` already used (`>= 4`) for
    exactly this reason. This does not touch migration 005's own SQL
    text (still golden-hash-pinned below) or its behavior."""

    def test_fresh_connect_reaches_at_least_version_5(self, conn: sqlite3.Connection) -> None:
        assert schema.current_version(conn) >= 5
        assert schema.latest_version() >= 5

    def test_migrations_001_through_004_sql_are_byte_identical_to_golden(self) -> None:
        assert _sha256(schema._MIGRATION_001_INITIAL_SCHEMA) == _MIGRATION_001_GOLDEN_SHA256
        assert _sha256(schema._MIGRATION_002_CAMPAIGNS) == _MIGRATION_002_GOLDEN_SHA256
        assert (
            _sha256(schema._MIGRATION_003_OOS_INSERT_OWNERSHIP_GUARD)
            == _MIGRATION_003_GOLDEN_SHA256
        )
        assert (
            _sha256(schema._MIGRATION_004_MONTE_CARLO_RESULTS) == _MIGRATION_004_GOLDEN_SHA256
        )

    def test_migrations_tuple_starts_with_five_entries_in_order(self) -> None:
        versions = [version for version, _ in schema.MIGRATIONS]
        assert versions[:5] == [1, 2, 3, 4, 5]

    def test_migration_005_does_not_drop_or_alter_existing_tables(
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
        }

    def test_downgrade_below_version_5_still_rejected(self, conn: sqlite3.Connection) -> None:
        version_before = schema.current_version(conn)
        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=4)
        assert schema.current_version(conn) == version_before

    def test_migration_005_applies_on_top_of_existing_version_4_database(
        self, tmp_path: Path
    ) -> None:
        db_path = tmp_path / "migration_005_upgrade.sqlite3"
        conn = sqlite3.connect(db_path)
        conn.executescript(schema._MIGRATION_001_INITIAL_SCHEMA)
        conn.execute("PRAGMA user_version = 1")
        conn.executescript(schema._MIGRATION_002_CAMPAIGNS)
        conn.execute("PRAGMA user_version = 2")
        conn.executescript(schema._MIGRATION_003_OOS_INSERT_OWNERSHIP_GUARD)
        conn.execute("PRAGMA user_version = 3")
        conn.executescript(schema._MIGRATION_004_MONTE_CARLO_RESULTS)
        conn.execute("PRAGMA user_version = 4")
        conn.commit()

        result = schema.apply_migrations(conn, target_version=5)

        assert result == 5
        assert schema.current_version(conn) == 5


class TestWalkForwardResultsSchema:
    """Structural shape of the new table -- STRICT, `candidate_id`
    UNIQUE + FK, `passed` boolean-CHECK, no impact on any prior table
    or trigger."""

    def test_walk_forward_results_is_strict_table(self, conn: sqlite3.Connection) -> None:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='walk_forward_results'"
        ).fetchone()
        assert row is not None
        assert "STRICT" in row[0]

    def test_candidate_id_unique_rejects_second_row_for_same_candidate(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn)
        candidate = _stage_candidate_to_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_unique"
        )
        repo = WalkForwardResultRepository(conn)
        repo.insert(
            candidate_id=candidate.id,
            fold_windows_json=_make_fold_windows_json(),
            fold_metrics_json=_make_fold_metrics_json(),
            profitable_fold_fraction=1.0,
            max_fold_profit_share=0.2,
            passed=True,
            recorded_at_utc="2020-06-01T00:00:00Z",
        )

        with pytest.raises(sqlite3.IntegrityError):
            repo.insert(
                candidate_id=candidate.id,
                fold_windows_json=_make_fold_windows_json(),
                fold_metrics_json=_make_fold_metrics_json(),
                profitable_fold_fraction=0.2,
                max_fold_profit_share=0.9,
                passed=False,
                recorded_at_utc="2020-06-02T00:00:00Z",
            )

    def test_oos_results_and_transition_log_triggers_untouched(
        self, conn: sqlite3.Connection
    ) -> None:
        """No new migration-005 statement re-defines or drops any prior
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


class TestWalkForwardResultRepository:
    """`insert()`/`get()` round-trip -- deterministic JSON persisted
    verbatim."""

    def test_insert_then_get_round_trips(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_005_repo")
        candidate = _stage_candidate_to_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_005_repo"
        )
        fold_windows_json = _make_fold_windows_json()
        fold_metrics_json = _make_fold_metrics_json()

        inserted = WalkForwardResultRepository(conn).insert(
            candidate_id=candidate.id,
            fold_windows_json=fold_windows_json,
            fold_metrics_json=fold_metrics_json,
            profitable_fold_fraction=0.8,
            max_fold_profit_share=0.3,
            passed=True,
            recorded_at_utc="2020-06-01T00:00:00Z",
        )

        fetched = WalkForwardResultRepository(conn).get(candidate.id)
        assert fetched is not None
        assert fetched.id == inserted.id
        assert fetched.candidate_id == candidate.id
        assert fetched.passed is True
        assert fetched.profitable_fold_fraction == 0.8
        assert fetched.max_fold_profit_share == 0.3
        assert json.loads(fetched.fold_windows_json) == json.loads(fold_windows_json)
        assert json.loads(fetched.fold_metrics_json) == json.loads(fold_metrics_json)
        assert json.loads(fetched.provenance_json) == {"legacy": True, "stage": "walk_forward"}
        assert fetched.provenance_sha256 == hashlib.sha256(
            fetched.provenance_json.encode()
        ).hexdigest()
        assert fetched.recorded_at_utc == "2020-06-01T00:00:00Z"

    @pytest.mark.parametrize(
        ("provenance_json", "provenance_sha256"),
        [
            ("not-json", hashlib.sha256(b"not-json").hexdigest()),
            ('{"stage":"walk_forward"}', "0" * 64),
        ],
    )
    def test_insert_refuses_malformed_or_mismatched_explicit_provenance(
        self,
        conn: sqlite3.Connection,
        provenance_json: str,
        provenance_sha256: str,
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_005_invalid_provenance")
        candidate = _stage_candidate_to_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_005_invalid_provenance"
        )

        with pytest.raises(ValueError, match="walk-forward provenance"):
            WalkForwardResultRepository(conn).insert(
                candidate_id=candidate.id,
                fold_windows_json=_make_fold_windows_json(),
                fold_metrics_json=_make_fold_metrics_json(),
                profitable_fold_fraction=1.0,
                max_fold_profit_share=0.2,
                passed=True,
                recorded_at_utc="2020-06-01T00:00:00Z",
                provenance_json=provenance_json,
                provenance_sha256=provenance_sha256,
            )

    def test_get_returns_none_when_no_result_recorded(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_005_none")
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_005_none")

        assert WalkForwardResultRepository(conn).get(candidate.id) is None
