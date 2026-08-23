"""Tests for migration 017 (`rtb.storage.schema`, change
`rtb-flow-generation-front`, Slice 5, design-slice5.md) -- the additive
`strategy_designs.fingerprint` column + its partial index.

Mirrors `test_storage_schema_migration_015.py`'s/`test_storage_schema_
migration_016.py`'s structure: golden hash-pinned migrations 001-016
(proving migration 017 never mutates any prior migration script),
`user_version` reaches 17, column + index present, NULL backfill for
pre-017 rows, downgrade below 17 rejected, upgrade from a version-16
database, and RAISE-lint (no `||` concatenation -- trivially satisfied
since this migration contains no `RAISE()` call at all).

Migration 017's OWN SQL text is also golden hash-pinned
(`_MIGRATION_017_GOLDEN_SHA256`).
"""

from __future__ import annotations

import dataclasses
import hashlib
import re
import sqlite3
from pathlib import Path

import pytest

from rtb.storage import db, schema
from rtb.storage.campaigns import CampaignRepository, CandidateRepository
from rtb.storage.errors import SchemaDowngradeError
from rtb.storage.strategy_designs import StrategyDesignRepository

_LIMITS = {
    "max_candidates": 10,
    "max_generations": 5,
    "max_optimization_passes": 3,
    "max_campaign_runtime_seconds": 3600,
    "max_parameter_count": 20,
    "max_strategy_complexity_score": 100.0,
}

# Golden hashes of migrations 001-016's SQL text -- copied VERBATIM from
# `test_storage_schema_migration_015.py` (001-014's own goldens),
# migration 015's own pinned hash (from that same test file), and
# migration 016's own pinned hash (from `test_storage_schema_migration_
# 016.py`) -- NEVER hand-typed -- proving migration 017 is purely
# additive and never mutates any prior migration script.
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
# Deliberately re-pinned (Judgment Day round 2, audit finding F9) --
# see `test_storage_schema_migration_016.py`'s own comment on this same
# constant for why: a factually-stale trigger-justification comment was
# corrected; migration 016's actual trigger SQL is unchanged.
_MIGRATION_016_GOLDEN_SHA256 = "e8e5205264b82d10a499f046cec922708464ff99080de6795be6439031f521c3"

# Golden hash of migration 017's OWN SQL text -- computed from the
# ACTUAL `schema._MIGRATION_017_STRATEGY_DESIGNS_FINGERPRINT` string once
# it was written, never invented or hand-typed.
_MIGRATION_017_GOLDEN_SHA256 = "6086b3ce6eee48dd8411f2dd6247614a62bc20fa7692e97ed94271821595bda2"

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
}


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(
    conn: sqlite3.Connection, *, campaign_id: str = "camp_017", state: str = "ACTIVE"
):
    campaign = CampaignRepository(conn).create(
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
    if state != "ACTIVE":
        conn.execute("UPDATE campaigns SET state = ? WHERE id = ?", (state, campaign.id))
        conn.commit()
        campaign = CampaignRepository(conn).get(campaign_id)
    return campaign


def _make_candidate(
    conn: sqlite3.Connection, campaign_row_id: int, *, candidate_id: str, state: str = "GENERATED"
):
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign_row_id,
        candidate_id=candidate_id,
        params_json="{}",
        generation=1,
        parameter_count=1,
        complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
    )
    if state != "IDEA":
        conn.execute("UPDATE candidates SET state = ? WHERE id = ?", (state, candidate.id))
        conn.commit()
        candidate = dataclasses.replace(candidate, state=state)
    return candidate


class TestMigration017Additivity:
    """Migration 017 is additive: `user_version` reaches 17, migrations
    001-016 remain byte-identical, downgrade still rejected."""

    def test_migration_017_is_present_in_the_ledger(self, conn: sqlite3.Connection) -> None:
        # `>=`, not `==`: mirrors `test_storage_schema_migration_016.py`'s own
        # forward-compatible pattern -- a fresh connection always migrates to
        # `latest_version()`, which keeps advancing as later migrations
        # (018's fingerprint write-once trigger, change
        # `rtb-flow-schema-minting-hardening`) are appended. This assertion's
        # expectation legitimately changed when migration 018 was appended
        # (was `== 17`); the ledger membership check below is unaffected.
        assert (17, schema._MIGRATION_017_STRATEGY_DESIGNS_FINGERPRINT) in schema.MIGRATIONS
        assert schema.current_version(conn) >= 17
        assert schema.latest_version() >= 17

    def test_migrations_001_through_016_sql_are_byte_identical_to_golden(self) -> None:
        for attr, golden in _PRIOR_GOLDENS.items():
            assert _sha256(getattr(schema, attr)) == golden, attr

    def test_migration_017_sql_is_byte_identical_to_golden(self) -> None:
        assert (
            _sha256(schema._MIGRATION_017_STRATEGY_DESIGNS_FINGERPRINT)
            == _MIGRATION_017_GOLDEN_SHA256
        )

    def test_migrations_tuple_is_gapless_and_ordered_through_017(self) -> None:
        # Slice, not exact-equality: mirrors `test_storage_schema_migration_
        # 016.py`'s own `versions[:16] == list(range(1, 17))` pattern -- this
        # expectation legitimately changed when migration 018 was appended
        # (was `versions == list(range(1, 18))`), the same way 016's own
        # equivalent assertion changed when 017 was appended.
        versions = [version for version, _ in schema.MIGRATIONS]
        assert versions[:17] == list(range(1, 18))

    def test_migration_017_adds_no_new_table(self, conn: sqlite3.Connection) -> None:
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
            # change `rtb-storage-migration-attestation` (migration 019):
            # this fixture connection always migrates to
            # `latest_version()`, so this exact-set assertion must include
            # every table added by any LATER migration too, not only
            # migration 017's own.
            "schema_migrations",
            # change `campaign-tick-data-pinning` (migration 020): same
            # reasoning as the migration-019 note above.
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

    def test_strategy_designs_column_set_gains_fingerprint(
        self, conn: sqlite3.Connection
    ) -> None:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(strategy_designs)")}
        assert columns == {
            "id",
            "design_id",
            "campaign_id",
            "design_json",
            "status",
            "candidate_id",
            "code_sha256",
            "failure_stage",
            "created_at_utc",
            "finalized_at_utc",
            "fingerprint",
        }

    def test_fingerprint_index_present_in_sqlite_master(self, conn: sqlite3.Connection) -> None:
        names = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            ).fetchall()
        }
        assert "idx_strategy_designs_fingerprint" in names

    def test_downgrade_below_version_17_still_rejected(self, conn: sqlite3.Connection) -> None:
        version_before = schema.current_version(conn)
        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=16)
        assert schema.current_version(conn) == version_before

    def test_migration_017_applies_on_top_of_existing_version_16_database(
        self, tmp_path: Path
    ) -> None:
        db_path = tmp_path / "migration_017_upgrade.sqlite3"
        raw = sqlite3.connect(db_path)
        for version, sql_script in schema.MIGRATIONS:
            if version >= 17:
                break
            raw.executescript(sql_script)
            raw.execute(f"PRAGMA user_version = {version}")
        raw.commit()

        result = schema.apply_migrations(raw, target_version=17)

        assert result == 17
        assert schema.current_version(raw) == 17
        raw.close()


class TestRaiseLintScanFindsNoConcatenation:
    def test_no_double_pipe_concatenation_in_migration_017(self) -> None:
        raise_call_pattern = re.compile(r"raise\s*\(([^)]*)\)", re.IGNORECASE | re.DOTALL)
        for match in raise_call_pattern.finditer(
            schema._MIGRATION_017_STRATEGY_DESIGNS_FINGERPRINT
        ):
            assert "||" not in match.group(1), match.group(0)

    def test_migration_017_contains_no_trigger_at_all(self) -> None:
        """Design decision (design-slice5.md Â§ 4.2): `fingerprint`
        inherits `design_json`'s exact write-once protection profile --
        no NEW trigger is added for it."""
        assert "CREATE TRIGGER" not in schema._MIGRATION_017_STRATEGY_DESIGNS_FINGERPRINT


class TestNullBackfillAndColumnBehavior:
    def test_row_inserted_before_fingerprint_column_existed_reads_null(
        self, conn: sqlite3.Connection
    ) -> None:
        """Simulates a pre-017 row (fingerprint omitted from the INSERT
        entirely, as every pre-Slice-5 raw INSERT in this codebase's own
        test suite already does) -- reads back `fingerprint IS NULL`."""
        campaign = _make_campaign(conn)
        conn.execute(
            "INSERT INTO strategy_designs (design_id, campaign_id, design_json, status, "
            "candidate_id, code_sha256, failure_stage, created_at_utc, finalized_at_utc) "
            "VALUES ('design_pre017', ?, '{}', 'DRAFTED', NULL, NULL, NULL, "
            "'2020-01-01T00:00:00Z', NULL)",
            (campaign.id,),
        )
        conn.commit()

        row = conn.execute(
            "SELECT fingerprint FROM strategy_designs WHERE design_id = 'design_pre017'"
        ).fetchone()
        assert row == (None,)

    def test_draft_without_fingerprint_argument_stores_null(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        record = StrategyDesignRepository(conn).draft(
            campaign_id=campaign.id,
            design_id="design_017_draft_null",
            design_json="{}",
            created_at_utc="2020-02-01T00:00:00Z",
        )

        assert record.fingerprint is None

    def test_draft_with_fingerprint_argument_round_trips(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        fingerprint = "a" * 64
        record = StrategyDesignRepository(conn).draft(
            campaign_id=campaign.id,
            design_id="design_017_draft_fp",
            design_json="{}",
            created_at_utc="2020-02-01T00:00:00Z",
            fingerprint=fingerprint,
        )

        assert record.fingerprint == fingerprint
        assert StrategyDesignRepository(conn).get("design_017_draft_fp").fingerprint == fingerprint


class TestPriorAttemptsForAgainstFreshVersion17Database:
    def test_prior_attempts_for_finds_a_matching_row(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        repo = StrategyDesignRepository(conn)
        fingerprint = "b" * 64
        repo.draft(
            campaign_id=campaign.id,
            design_id="design_017_prior_match",
            design_json="{}",
            created_at_utc="2020-02-01T00:00:00Z",
            fingerprint=fingerprint,
        )

        results = repo.prior_attempts_for(fingerprint)

        assert len(results) == 1
        assert results[0].design_id == "design_017_prior_match"

    def test_prior_attempts_for_none_returns_empty_list(self, conn: sqlite3.Connection) -> None:
        assert StrategyDesignRepository(conn).prior_attempts_for(None) == []
