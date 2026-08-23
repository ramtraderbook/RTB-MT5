"""Tests for migration 020 (`rtb.storage.schema`, SDD change
`campaign-tick-data-pinning`) -- the additive, write-once
`campaign_tick_datasets` table plus
`rtb.storage.campaigns.CampaignTickDatasetRepository`.

Mirrors `test_storage_schema_migration_018.py`'s structure (the
simple-additive-migration template tasks.md points at): golden
hash-pinned migrations 001-019 (carrying `test_storage_schema_migration_
019.py`'s own `_PRIOR_GOLDENS` forward and adding 019's own golden --
`test_storage_schema_migration_019.py::TestMigration019GoldenHashPin`'s
pinned literal, never hand-typed), migration 020's own golden,
gapless/ordered tuple through 20, the exact expected table-name set
updated with `campaign_tick_datasets`, no dropped tables, downgrade
below 20 rejected, upgrade from a version-19 database, the RAISE-lint
class, and the three write-once triggers exercised for real (not merely
asserted present).
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from pathlib import Path

import pytest

from rtb.storage import db, schema
from rtb.storage.campaigns import CampaignRepository
from rtb.storage.errors import SchemaDowngradeError

_LIMITS = {
    "max_candidates": 10,
    "max_generations": 5,
    "max_optimization_passes": 3,
    "max_campaign_runtime_seconds": 3600,
    "max_parameter_count": 20,
    "max_strategy_complexity_score": 100.0,
}

# Golden hashes of migrations 001-018's SQL text -- copied VERBATIM from
# `test_storage_schema_migration_019.py`'s own `_PRIOR_GOLDENS` dict
# (which itself carries 001-017 forward from
# `test_storage_schema_migration_018.py` and adds 018's own golden) --
# NEVER hand-typed -- proving migration 020 is purely additive and never
# mutates any prior migration script.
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
_MIGRATION_014_GOLDEN_SHA256 = "920188dec2b0652d803ab9ff499f9c91f450f6407b8ec9ad84b6799bf063ca8e"
_MIGRATION_015_GOLDEN_SHA256 = "cf24cb3f26f6cca7a95ee6e551563c55282e7044cb32f9dd73930fa388ef7547"
_MIGRATION_016_GOLDEN_SHA256 = "e8e5205264b82d10a499f046cec922708464ff99080de6795be6439031f521c3"
_MIGRATION_017_GOLDEN_SHA256 = "6086b3ce6eee48dd8411f2dd6247614a62bc20fa7692e97ed94271821595bda2"
_MIGRATION_018_GOLDEN_SHA256 = "b29eaef312a8254e4b6c8111424d9f920398e3a3631208dd65a2bc71813b42ef"

# Migration 019's own golden -- the SAME literal
# `test_storage_schema_migration_019.py::TestMigration019GoldenHashPin.
# _MIGRATION_019_GOLDEN_SHA256` pins (computed there from the actual
# `schema._MIGRATION_019_SCHEMA_MIGRATIONS_LEDGER` constant, never
# hand-typed here either).
_MIGRATION_019_GOLDEN_SHA256 = "741096a83fc76000a011b8f1ed2904b5c9cf8282ee5c4c796a8fc8ee3e132698"

# Golden hash of migration 020's OWN SQL text -- computed from the
# ACTUAL `schema._MIGRATION_020_CAMPAIGN_TICK_DATASETS` string once it
# was written, never invented or hand-typed.
_MIGRATION_020_GOLDEN_SHA256 = "586688968c620bed6116b410013534857b3855269d42d55320ec3e624c4258d3"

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
    "_MIGRATION_014_EVIDENCE_SOURCE_IMMUTABILITY": _MIGRATION_014_GOLDEN_SHA256,
    "_MIGRATION_015_STRATEGY_DESIGNS": _MIGRATION_015_GOLDEN_SHA256,
    "_MIGRATION_016_MINTING_INTEGRITY_HARDENING": _MIGRATION_016_GOLDEN_SHA256,
    "_MIGRATION_017_STRATEGY_DESIGNS_FINGERPRINT": _MIGRATION_017_GOLDEN_SHA256,
    "_MIGRATION_018_STRATEGY_DESIGNS_FINGERPRINT_WRITE_ONCE": _MIGRATION_018_GOLDEN_SHA256,
    "_MIGRATION_019_SCHEMA_MIGRATIONS_LEDGER": _MIGRATION_019_GOLDEN_SHA256,
}


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str = "camp_020"):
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


class TestMigration020Additivity:
    """Migration 020 is additive: `user_version` reaches (at least) 20,
    migrations 001-019 remain byte-identical, downgrade below 20 still
    rejected."""

    def test_migration_020_is_present_in_the_ledger(self, conn: sqlite3.Connection) -> None:
        assert (
            20,
            schema._MIGRATION_020_CAMPAIGN_TICK_DATASETS,
        ) in schema.MIGRATIONS
        assert schema.current_version(conn) >= 20
        assert schema.latest_version() >= 20

    def test_migrations_001_through_019_sql_are_byte_identical_to_golden(self) -> None:
        for attr, golden in _PRIOR_GOLDENS.items():
            assert _sha256(getattr(schema, attr)) == golden, attr

    def test_migration_020_sql_is_byte_identical_to_golden(self) -> None:
        assert (
            _sha256(schema._MIGRATION_020_CAMPAIGN_TICK_DATASETS) == _MIGRATION_020_GOLDEN_SHA256
        )

    def test_migrations_tuple_is_gapless_and_ordered_through_020(self) -> None:
        versions = [version for version, _ in schema.MIGRATIONS]
        assert versions[:20] == list(range(1, 21))
        # The tail tripwire this test used to carry (`MIGRATIONS[-1][0]
        # == 20`) did its job: migration 021 (change `storage-write-once-
        # replace-guard`) could not be appended without an explicit test
        # edit. Per the same hand-off `test_storage_schema_migration_
        # 019.py:565-574` performed when 020 was appended, the exact-tail
        # pin now moves to `test_storage_schema_migration_021.py` and
        # this assertion becomes forward-compatible. Membership is still
        # pinned exactly, so 020 cannot silently vanish from the tuple.
        assert (20, schema._MIGRATION_020_CAMPAIGN_TICK_DATASETS) in schema.MIGRATIONS
        assert schema.latest_version() >= 20

    def test_migration_020_adds_no_dropped_tables(self, conn: sqlite3.Connection) -> None:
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
            "campaign_robustness_configs",
            "strategy_designs",
            "schema_migrations",
            "campaign_tick_datasets",
            "campaign_true_walk_forward_configs",
            # Migration 025 added `candidate_backtests`: the in-sample
            # backtest of a candidate was UNATTRIBUTABLE, so this set
            # grows by one. An exact-set assertion is the right shape
            # here -- it is what makes a new table a decision rather
            # than a side effect.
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

    def test_campaign_tick_datasets_column_set(self, conn: sqlite3.Connection) -> None:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(campaign_tick_datasets)")}
        assert columns == {
            "id",
            "campaign_id",
            "symbol",
            "snapshot_json",
            "snapshot_sha256",
            "recorded_at_utc",
        }

    def test_campaign_tick_datasets_is_strict_table(self, conn: sqlite3.Connection) -> None:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='campaign_tick_datasets'"
        ).fetchone()
        assert row is not None
        assert "STRICT" in row[0]

    def test_downgrade_below_version_20_still_rejected(self, conn: sqlite3.Connection) -> None:
        version_before = schema.current_version(conn)
        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=19)
        assert schema.current_version(conn) == version_before

    def test_migration_020_applies_on_top_of_existing_version_19_database(
        self, tmp_path: Path
    ) -> None:
        db_path = tmp_path / "migration_020_upgrade.sqlite3"
        raw = sqlite3.connect(db_path)
        for version, sql_script in schema.MIGRATIONS:
            if version >= 20:
                break
            raw.executescript(sql_script)
            raw.execute(f"PRAGMA user_version = {version}")
        raw.commit()

        result = schema.apply_migrations(raw, target_version=20)

        assert result == 20
        assert schema.current_version(raw) == 20
        raw.close()


class TestRaiseLintScanFindsNoConcatenation:
    def test_no_double_pipe_concatenation_in_migration_020(self) -> None:
        raise_call_pattern = re.compile(r"raise\s*\(([^)]*)\)", re.IGNORECASE | re.DOTALL)
        for match in raise_call_pattern.finditer(schema._MIGRATION_020_CAMPAIGN_TICK_DATASETS):
            assert "||" not in match.group(1), match.group(0)


class TestTriggerRefusalsExercisedForReal:
    """Not merely "present in sqlite_master" -- each of the three
    write-once triggers is fired for real against a genuinely persisted
    row."""

    def _seed_row(self, conn: sqlite3.Connection, *, campaign_id: int) -> None:
        conn.execute(
            "INSERT INTO campaign_tick_datasets "
            "(campaign_id, symbol, snapshot_json, snapshot_sha256, recorded_at_utc) "
            "VALUES (?, 'EURUSD', '{}', ?, '2020-01-01T00:00:00Z')",
            (campaign_id, "a" * 64),
        )
        conn.commit()

    def test_direct_update_raises_and_row_unchanged(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_020_wo_update")
        self._seed_row(conn, campaign_id=campaign.id)

        with pytest.raises(sqlite3.IntegrityError, match="write-once: UPDATE forbidden"):
            conn.execute(
                "UPDATE campaign_tick_datasets SET snapshot_json = '{\"a\":1}' "
                "WHERE campaign_id = ?",
                (campaign.id,),
            )
        conn.rollback()

        row = conn.execute(
            "SELECT snapshot_json FROM campaign_tick_datasets WHERE campaign_id = ?",
            (campaign.id,),
        ).fetchone()
        assert row[0] == "{}"

    def test_direct_delete_raises_and_row_unchanged(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_020_wo_delete")
        self._seed_row(conn, campaign_id=campaign.id)

        with pytest.raises(sqlite3.IntegrityError, match="write-once: DELETE forbidden"):
            conn.execute(
                "DELETE FROM campaign_tick_datasets WHERE campaign_id = ?", (campaign.id,)
            )
        conn.rollback()

        row = conn.execute(
            "SELECT COUNT(*) FROM campaign_tick_datasets WHERE campaign_id = ?",
            (campaign.id,),
        ).fetchone()
        assert row[0] == 1

    def test_second_raw_insert_same_campaign_and_symbol_refused(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_020_wo_second_insert")
        self._seed_row(conn, campaign_id=campaign.id)

        with pytest.raises(
            sqlite3.IntegrityError, match="write-once: campaign/symbol dataset already recorded"
        ):
            conn.execute(
                "INSERT INTO campaign_tick_datasets "
                "(campaign_id, symbol, snapshot_json, snapshot_sha256, recorded_at_utc) "
                "VALUES (?, 'EURUSD', '{\"different\":true}', ?, '2020-01-02T00:00:00Z')",
                (campaign.id, "b" * 64),
            )
        conn.rollback()

        row = conn.execute(
            "SELECT COUNT(*) FROM campaign_tick_datasets WHERE campaign_id = ?",
            (campaign.id,),
        ).fetchone()
        assert row[0] == 1

    def test_different_symbol_same_campaign_inserts_independently(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_020_multi_symbol")
        self._seed_row(conn, campaign_id=campaign.id)

        conn.execute(
            "INSERT INTO campaign_tick_datasets "
            "(campaign_id, symbol, snapshot_json, snapshot_sha256, recorded_at_utc) "
            "VALUES (?, 'GBPUSD', '{}', ?, '2020-01-02T00:00:00Z')",
            (campaign.id, "c" * 64),
        )
        conn.commit()

        row = conn.execute(
            "SELECT COUNT(*) FROM campaign_tick_datasets WHERE campaign_id = ?",
            (campaign.id,),
        ).fetchone()
        assert row[0] == 2
