"""Tests for migration 014 (`rtb.storage.schema`, change
`phase-6-backtests-immutability`, findings F-A/F-B) -- the five additive
triggers that (F-A) make `backtests` and `strategies` structurally
write-once, mirroring `oos_results`'s own write-once triggers, and (F-B)
bind `oos_results.backtest_id` provenance to the candidate's
`lineage_strategy_id`.

Mirrors `test_storage_schema_migration_008.py`'s structure: golden
hash-pinned migrations 001-013 (proving migration 014 never mutates any
prior migration script), `user_version` reaches (at least) 14, triggers
created, downgrade below 14 still rejected. Migration 014's OWN SQL text
is also golden hash-pinned (`_MIGRATION_014_GOLDEN_SHA256`).
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from rtb.storage import db, schema
from rtb.storage.campaigns import CampaignRepository, CandidateRepository
from rtb.storage.errors import SchemaDowngradeError

_LIMITS = {
    "max_candidates": 10,
    "max_generations": 5,
    "max_optimization_passes": 3,
    "max_campaign_runtime_seconds": 3600,
    "max_parameter_count": 20,
    "max_strategy_complexity_score": 100.0,
}

# Golden hashes of migrations 001-013's SQL text -- captured from
# `schema.py` and identical to the values pinned by every prior migration
# test, proving migration 014 is purely additive and never mutates any
# prior migration script.
_MIGRATION_001_GOLDEN_SHA256 = "cc15877d44f2930ff66fee128a55f5adff130ffdf23a178746fe3ff051e38a5c"
_MIGRATION_002_GOLDEN_SHA256 = "92f6b9dc7ba2396ecd5d082cd0ce33cc6f1b64cfa3d9d91200132d29cbdb4eaa"
_MIGRATION_003_GOLDEN_SHA256 = "8bd6c136f56f07d48c76188116c8556cff7671c086211362f8b502dac6f1e932"
_MIGRATION_004_GOLDEN_SHA256 = "ed142bf1dc7ba34af6b646f8801a2252a1fe7f640a74f0699bb3894153101b89"
_MIGRATION_005_GOLDEN_SHA256 = "10b5d94b6082a987719f06e542bbc80945e11a1228e853c63450c11eae509eb0"
_MIGRATION_006_GOLDEN_SHA256 = "a5212cf8aa494325e628c0b93c47a4e5c37661cae33cb9be736b4dd70bd71aa2"
_MIGRATION_007_GOLDEN_SHA256 = "07b8296533a4ed57a28e5062975914f2d410fd39a32702ffc7e5fa1ba2e1a37f"
_MIGRATION_008_GOLDEN_SHA256 = "2899807be0c707e0982e02a71234d6d949360277c25a304406e836a20c899fa8"
_MIGRATION_009_GOLDEN_SHA256 = "2c2b0788774dfc001a77efb0f1826dc8eced141534a5cea91f40a7f394ec5c0c"
_MIGRATION_010_GOLDEN_SHA256 = "ab15fad7df28653d1af5c633eb83e1aac29d82e75b957c59d07a1cdd123200ea"
_MIGRATION_011_GOLDEN_SHA256 = "a3037b50cc86dd02984c18b826ffabaeb8115e3e5a7cc7ee71f2e9e275c57746"
_MIGRATION_012_GOLDEN_SHA256 = "427d7b6d0ffad82ffbaab92d4249c7dcd8b4a79f0305daa9a2725f806384846f"
_MIGRATION_013_GOLDEN_SHA256 = "126dda6c32d67e2d56069cf39d2460e5585a9e8074731f6be03ffa1fee7d07b9"

# Golden hash of migration 014's OWN SQL text.
_MIGRATION_014_GOLDEN_SHA256 = "920188dec2b0652d803ab9ff499f9c91f450f6407b8ec9ad84b6799bf063ca8e"

_PRIOR_GOLDENS = {
    "_MIGRATION_001_INITIAL_SCHEMA": _MIGRATION_001_GOLDEN_SHA256,
    "_MIGRATION_002_CAMPAIGNS": _MIGRATION_002_GOLDEN_SHA256,
    "_MIGRATION_003_OOS_INSERT_OWNERSHIP_GUARD": _MIGRATION_003_GOLDEN_SHA256,
    "_MIGRATION_004_MONTE_CARLO_RESULTS": _MIGRATION_004_GOLDEN_SHA256,
    "_MIGRATION_005_WALK_FORWARD_RESULTS": _MIGRATION_005_GOLDEN_SHA256,
    "_MIGRATION_006_SENSITIVITY_RESULTS": _MIGRATION_006_GOLDEN_SHA256,
    "_MIGRATION_007_APPROVED_PACKAGES": _MIGRATION_007_GOLDEN_SHA256,
    "_MIGRATION_008_ROBUSTNESS_CHAIN_LOCK": _MIGRATION_008_GOLDEN_SHA256,
    "_MIGRATION_009_AUDIT_RESULTS": _MIGRATION_009_GOLDEN_SHA256,
    "_MIGRATION_010_OPTIMIZATION_RESULTS": _MIGRATION_010_GOLDEN_SHA256,
    "_MIGRATION_011_STATE_INTEGRITY_HARDENING": _MIGRATION_011_GOLDEN_SHA256,
    "_MIGRATION_012_IDENTITY_IMMUTABILITY_HARDENING": _MIGRATION_012_GOLDEN_SHA256,
    "_MIGRATION_013_CAMPAIGN_ROBUSTNESS_CONFIGS": _MIGRATION_013_GOLDEN_SHA256,
}


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str = "camp_014"):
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


def _insert_strategy_and_backtest(
    conn: sqlite3.Connection, *, strategy_id: str, magic_number: int
) -> int:
    """Insert one `strategies` row plus one `backtests` row produced under
    it, returning the backtest's row id."""
    conn.execute(
        "INSERT INTO strategies (strategy_id, version, magic_number, symbol, timeframe, "
        "created_at_utc) VALUES (?, 1, ?, 'EURUSD', 'H1', '2020-01-01T00:00:00Z')",
        (strategy_id, magic_number),
    )
    cursor = conn.execute(
        "INSERT INTO backtests (run_hash, strategy_id, strategy_version, magic_number, symbol, "
        "timeframe, ingested_at_utc, total_net_profit, gross_profit, gross_loss, profit_factor, "
        "expected_payoff, total_trades, max_drawdown, max_drawdown_percent) VALUES "
        "(?, ?, 1, ?, 'EURUSD', 'H1', '2020-01-01T00:00:00Z', 100.0, 200.0, -100.0, 2.0, 1.0, "
        "50, 10.0, 5.0)",
        (f"run_{strategy_id}_{magic_number}", strategy_id, magic_number),
    )
    return int(cursor.lastrowid)


def _optimize(conn: sqlite3.Connection, candidate_row_id: int) -> None:
    """Advance a candidate to OPTIMIZED via the correctly-staged raw
    staircase (mirrors `test_storage_schema_migration_008.py`)."""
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


def _stage_optimized_candidate(
    conn: sqlite3.Connection,
    *,
    campaign_id: str,
    candidate_id: str,
    lineage_strategy_id: str | None,
):
    """Fresh campaign + candidate advanced to OPTIMIZED, with
    `lineage_strategy_id` set to the requested value (NULL when None) --
    the exact preconditions an `oos_results` INSERT needs to reach
    migration 014's F-B provenance trigger (migration 003 requires
    OPTIMIZED + owned; migration 011 requires ACTIVE campaign)."""
    campaign = _make_campaign(conn, campaign_id=campaign_id)
    candidate = _make_candidate(conn, campaign.id, candidate_id=candidate_id)
    if lineage_strategy_id is not None:
        conn.execute(
            "UPDATE candidates SET lineage_strategy_id = ? WHERE id = ?",
            (lineage_strategy_id, candidate.id),
        )
    _optimize(conn, candidate.id)
    conn.commit()
    return campaign, CandidateRepository(conn).get(candidate_id)


class TestMigration014Additivity:
    """Migration 014 is additive: `user_version` reaches (at least) 14,
    migrations 001-013 remain byte-identical, downgrade still rejected."""

    def test_fresh_connect_reaches_at_least_version_14(self, conn: sqlite3.Connection) -> None:
        assert schema.current_version(conn) >= 14
        assert schema.latest_version() >= 14

    def test_migrations_001_through_013_sql_are_byte_identical_to_golden(self) -> None:
        for attr, golden in _PRIOR_GOLDENS.items():
            assert _sha256(getattr(schema, attr)) == golden, attr

    def test_migration_014_sql_is_byte_identical_to_golden(self) -> None:
        assert (
            _sha256(schema._MIGRATION_014_EVIDENCE_SOURCE_IMMUTABILITY)
            == _MIGRATION_014_GOLDEN_SHA256
        )

    def test_migrations_tuple_starts_with_fourteen_entries_in_order(self) -> None:
        versions = [version for version, _ in schema.MIGRATIONS]
        assert versions[:14] == list(range(1, 15))

    def test_migration_014_adds_no_new_tables_of_its_own(self, conn: sqlite3.Connection) -> None:
        """Migration 014 is triggers-only -- no `CREATE TABLE`."""
        assert "CREATE TABLE" not in schema._MIGRATION_014_EVIDENCE_SOURCE_IMMUTABILITY

    def test_migration_014_does_not_drop_or_alter_existing_tables(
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
        }

    def test_downgrade_below_version_14_still_rejected(self, conn: sqlite3.Connection) -> None:
        version_before = schema.current_version(conn)
        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=13)
        assert schema.current_version(conn) == version_before

    def test_migration_014_applies_on_top_of_existing_version_13_database(
        self, tmp_path: Path
    ) -> None:
        db_path = tmp_path / "migration_014_upgrade.sqlite3"
        raw = sqlite3.connect(db_path)
        for version, sql_script in schema.MIGRATIONS:
            if version >= 14:
                break
            raw.executescript(sql_script)
            raw.execute(f"PRAGMA user_version = {version}")
        raw.commit()

        result = schema.apply_migrations(raw, target_version=14)

        assert result == 14
        assert schema.current_version(raw) == 14
        raw.close()


class TestTriggerSetPresent:
    def test_all_five_migration_014_triggers_exist(self, conn: sqlite3.Connection) -> None:
        triggers = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'"
            ).fetchall()
        }
        assert {
            "backtests_no_update",
            "backtests_no_delete",
            "strategies_no_update",
            "strategies_no_delete",
            "oos_results_backtest_matches_candidate_lineage",
        } <= triggers


class TestBacktestsWriteOnce:
    """F-A: `backtests` is structurally write-once -- UPDATE and DELETE
    are both refused, mirroring `oos_results`'s own write-once triggers."""

    def test_update_refused(self, conn: sqlite3.Connection) -> None:
        backtest_id = _insert_strategy_and_backtest(conn, strategy_id="strat_bt_u", magic_number=1)
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE backtests SET total_net_profit = 999.0 WHERE id = ?", (backtest_id,)
            )
        conn.rollback()
        row = conn.execute(
            "SELECT total_net_profit FROM backtests WHERE id = ?", (backtest_id,)
        ).fetchone()
        assert row[0] == 100.0

    def test_delete_refused(self, conn: sqlite3.Connection) -> None:
        backtest_id = _insert_strategy_and_backtest(conn, strategy_id="strat_bt_d", magic_number=2)
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM backtests WHERE id = ?", (backtest_id,))
        conn.rollback()
        count = conn.execute(
            "SELECT COUNT(*) FROM backtests WHERE id = ?", (backtest_id,)
        ).fetchone()[0]
        assert count == 1


class TestStrategiesWriteOnce:
    """F-A: `strategies` is structurally write-once -- UPDATE and DELETE
    are both refused."""

    def test_update_refused(self, conn: sqlite3.Connection) -> None:
        _insert_strategy_and_backtest(conn, strategy_id="strat_s_u", magic_number=3)
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE strategies SET symbol = 'GBPUSD' WHERE strategy_id = ?", ("strat_s_u",)
            )
        conn.rollback()
        row = conn.execute(
            "SELECT symbol FROM strategies WHERE strategy_id = ?", ("strat_s_u",)
        ).fetchone()
        assert row[0] == "EURUSD"

    def test_delete_refused(self, conn: sqlite3.Connection) -> None:
        _insert_strategy_and_backtest(conn, strategy_id="strat_s_d", magic_number=4)
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM strategies WHERE strategy_id = ?", ("strat_s_d",))
        conn.rollback()
        count = conn.execute(
            "SELECT COUNT(*) FROM strategies WHERE strategy_id = ?", ("strat_s_d",)
        ).fetchone()[0]
        assert count == 1


class TestOosResultsBacktestLineageBinding:
    """F-B: `oos_results_backtest_matches_candidate_lineage` refuses an
    oos_results INSERT whose backtest's `strategy_id` differs from the
    candidate's `lineage_strategy_id`, but is NULL-safe (only enforced
    when both are non-null)."""

    def _insert_oos(
        self, conn: sqlite3.Connection, *, campaign_id: int, candidate_id: int, backtest_id: int
    ):
        return conn.execute(
            "INSERT INTO oos_results (campaign_id, candidate_id, backtest_id, passed, "
            "metrics_json, recorded_at_utc) VALUES (?, ?, ?, 1, '{}', '2020-01-01T00:00:00Z')",
            (campaign_id, candidate_id, backtest_id),
        )

    def test_matching_lineage_backtest_insert_succeeds(self, conn: sqlite3.Connection) -> None:
        backtest_id = _insert_strategy_and_backtest(
            conn, strategy_id="strat_match", magic_number=10
        )
        campaign, candidate = _stage_optimized_candidate(
            conn,
            campaign_id="camp_match",
            candidate_id="cand_match",
            lineage_strategy_id="strat_match",
        )
        self._insert_oos(
            conn, campaign_id=campaign.id, candidate_id=candidate.id, backtest_id=backtest_id
        )
        conn.commit()
        count = conn.execute(
            "SELECT COUNT(*) FROM oos_results WHERE candidate_id = ?", (candidate.id,)
        ).fetchone()[0]
        assert count == 1

    def test_mismatched_lineage_backtest_insert_refused(self, conn: sqlite3.Connection) -> None:
        backtest_id = _insert_strategy_and_backtest(
            conn, strategy_id="strat_bt_owner", magic_number=11
        )
        campaign, candidate = _stage_optimized_candidate(
            conn,
            campaign_id="camp_mismatch",
            candidate_id="cand_mismatch",
            lineage_strategy_id="strat_other_lineage",  # != backtest's strategy_id
        )
        with pytest.raises(sqlite3.IntegrityError):
            self._insert_oos(
                conn, campaign_id=campaign.id, candidate_id=candidate.id, backtest_id=backtest_id
            )
        conn.rollback()
        count = conn.execute(
            "SELECT COUNT(*) FROM oos_results WHERE candidate_id = ?", (candidate.id,)
        ).fetchone()[0]
        assert count == 0

    def test_null_lineage_backtest_insert_succeeds(self, conn: sqlite3.Connection) -> None:
        backtest_id = _insert_strategy_and_backtest(
            conn, strategy_id="strat_null_case", magic_number=12
        )
        campaign, candidate = _stage_optimized_candidate(
            conn,
            campaign_id="camp_null",
            candidate_id="cand_null",
            lineage_strategy_id=None,  # NULL lineage -> guard is a no-op
        )
        self._insert_oos(
            conn, campaign_id=campaign.id, candidate_id=candidate.id, backtest_id=backtest_id
        )
        conn.commit()
        count = conn.execute(
            "SELECT COUNT(*) FROM oos_results WHERE candidate_id = ?", (candidate.id,)
        ).fetchone()[0]
        assert count == 1

    def test_null_backtest_id_with_lineage_insert_succeeds(self, conn: sqlite3.Connection) -> None:
        # The OTHER null leg of the WHEN clause: a backtest-less OOS row
        # (backtest_id IS NULL) on a candidate that DOES carry a lineage --
        # the exact sanctioned `record_oos_result(backtest_id=None)` shape.
        # `NEW.backtest_id IS NOT NULL` short-circuits the guard, so the
        # insert must succeed (F1's documented backtest-less residual).
        campaign, candidate = _stage_optimized_candidate(
            conn,
            campaign_id="camp_null_bt",
            candidate_id="cand_null_bt",
            lineage_strategy_id="strat_has_lineage",
        )
        conn.execute(
            "INSERT INTO oos_results (campaign_id, candidate_id, backtest_id, passed, "
            "metrics_json, recorded_at_utc) VALUES (?, ?, NULL, 1, '{}', '2020-01-01T00:00:00Z')",
            (campaign.id, candidate.id),
        )
        conn.commit()
        count = conn.execute(
            "SELECT COUNT(*) FROM oos_results WHERE candidate_id = ?", (candidate.id,)
        ).fetchone()[0]
        assert count == 1
