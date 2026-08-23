"""Tests for migration 018 (`rtb.storage.schema`, change
`rtb-flow-schema-minting-hardening`) -- the additive
`strategy_designs_fingerprint_immutable` trigger.

Mirrors `test_storage_schema_migration_017.py`'s structure: golden
hash-pinned migrations 001-017 (proving migration 018 never mutates any
prior migration script), `user_version` reaches 18, no new table/column,
downgrade below 18 rejected, upgrade from a version-17 database, and
RAISE-lint (single string literal, no `||` concatenation).

Defect regression (`rtb-flow-schema-minting-hardening` DEFECT 1, four
independent auditors, confirmed by executed SQL): migration 017's own
comment claimed `fingerprint` "inherits `design_json`'s exact write-once/
terminal-immutable protection profile" -- false for the DRAFTED window,
since no column-specific trigger existed for `fingerprint` before this
migration. `TestFingerprintWriteOnceRegression` below reproduces the
exact executed vector from the finding and proves it is now refused,
alongside the controls that must keep behaving unchanged.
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
from rtb.storage.strategy_designs import StrategyDesignRepository

_LIMITS = {
    "max_candidates": 10,
    "max_generations": 5,
    "max_optimization_passes": 3,
    "max_campaign_runtime_seconds": 3600,
    "max_parameter_count": 20,
    "max_strategy_complexity_score": 100.0,
}

# Golden hashes of migrations 001-017's SQL text -- copied VERBATIM from
# `test_storage_schema_migration_017.py` (001-016's own goldens) plus
# migration 017's own pinned hash (from that same test file) -- NEVER
# hand-typed -- proving migration 018 is purely additive and never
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

# Golden hash of migration 018's OWN SQL text -- computed from the
# ACTUAL `schema._MIGRATION_018_STRATEGY_DESIGNS_FINGERPRINT_WRITE_ONCE`
# string once it was written, never invented or hand-typed.
_MIGRATION_018_GOLDEN_SHA256 = "b29eaef312a8254e4b6c8111424d9f920398e3a3631208dd65a2bc71813b42ef"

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
}


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(
    conn: sqlite3.Connection, *, campaign_id: str = "camp_018", state: str = "ACTIVE"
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


class TestMigration018Additivity:
    """Migration 018 is additive: `user_version` reaches 18, migrations
    001-017 remain byte-identical, downgrade still rejected."""

    def test_migration_018_is_present_in_the_ledger(self, conn: sqlite3.Connection) -> None:
        # `>=`, not `==`: mirrors `test_storage_schema_migration_017.py`'s own
        # forward-compatible pattern -- a fresh connection always migrates to
        # `latest_version()`, which keeps advancing as later migrations
        # (019's schema-migrations ledger, change
        # `rtb-storage-migration-attestation`) are appended. This assertion's
        # expectation legitimately changed when migration 019 was appended
        # (was `== 18`); the ledger membership check below is unaffected.
        assert (
            18,
            schema._MIGRATION_018_STRATEGY_DESIGNS_FINGERPRINT_WRITE_ONCE,
        ) in schema.MIGRATIONS
        assert schema.current_version(conn) >= 18
        assert schema.latest_version() >= 18

    def test_migrations_001_through_017_sql_are_byte_identical_to_golden(self) -> None:
        for attr, golden in _PRIOR_GOLDENS.items():
            assert _sha256(getattr(schema, attr)) == golden, attr

    def test_migration_018_sql_is_byte_identical_to_golden(self) -> None:
        assert (
            _sha256(schema._MIGRATION_018_STRATEGY_DESIGNS_FINGERPRINT_WRITE_ONCE)
            == _MIGRATION_018_GOLDEN_SHA256
        )

    def test_migrations_tuple_is_gapless_and_ordered_through_018(self) -> None:
        # Slice, not exact-equality: mirrors `test_storage_schema_migration_
        # 017.py`'s own `versions[:17] == list(range(1, 18))` pattern -- this
        # expectation legitimately changed when migration 019 was appended
        # (was `versions == list(range(1, 19))`), the same way 017's own
        # equivalent assertion changed when 018 was appended.
        versions = [version for version, _ in schema.MIGRATIONS]
        assert versions[:18] == list(range(1, 19))

    def test_migration_018_adds_no_new_table(self, conn: sqlite3.Connection) -> None:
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
            # same reasoning as the migration-013/015 notes elsewhere in
            # this repository's test suite -- this fixture connection
            # always migrates to `latest_version()`, so this exact-set
            # assertion must include every table added by any LATER
            # migration too, not only migration 018's own.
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

    def test_strategy_designs_column_set_unchanged(self, conn: sqlite3.Connection) -> None:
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

    def test_fingerprint_immutable_trigger_present_in_sqlite_master(
        self, conn: sqlite3.Connection
    ) -> None:
        names = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger'"
            ).fetchall()
        }
        assert "strategy_designs_fingerprint_immutable" in names

    def test_downgrade_below_version_18_still_rejected(self, conn: sqlite3.Connection) -> None:
        version_before = schema.current_version(conn)
        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=17)
        assert schema.current_version(conn) == version_before

    def test_migration_018_applies_on_top_of_existing_version_17_database(
        self, tmp_path: Path
    ) -> None:
        db_path = tmp_path / "migration_018_upgrade.sqlite3"
        raw = sqlite3.connect(db_path)
        for version, sql_script in schema.MIGRATIONS:
            if version >= 18:
                break
            raw.executescript(sql_script)
            raw.execute(f"PRAGMA user_version = {version}")
        raw.commit()

        result = schema.apply_migrations(raw, target_version=18)

        assert result == 18
        assert schema.current_version(raw) == 18
        raw.close()


class TestRaiseLintScanFindsNoConcatenation:
    def test_no_double_pipe_concatenation_in_migration_018(self) -> None:
        raise_call_pattern = re.compile(r"raise\s*\(([^)]*)\)", re.IGNORECASE | re.DOTALL)
        for match in raise_call_pattern.finditer(
            schema._MIGRATION_018_STRATEGY_DESIGNS_FINGERPRINT_WRITE_ONCE
        ):
            assert "||" not in match.group(1), match.group(0)


class TestFingerprintWriteOnceRegression:
    """Defect regression (`rtb-flow-schema-minting-hardening` DEFECT 1):
    reproduces the exact executed vector the finding was confirmed with,
    plus the controls that must keep behaving unchanged."""

    def test_draft_still_sets_fingerprint_on_insert(self, conn: sqlite3.Connection) -> None:
        """Control: a fresh INSERT (via `draft()`) still sets
        `fingerprint` -- migration 018 only guards UPDATE, never
        INSERT."""
        campaign = _make_campaign(conn)
        record = StrategyDesignRepository(conn).draft(
            campaign_id=campaign.id,
            design_id="design_018_insert",
            design_json="{}",
            created_at_utc="2020-01-01T00:00:00Z",
            fingerprint="original_fingerprint",
        )
        assert record.fingerprint == "original_fingerprint"

    def test_null_fingerprint_row_still_inserts(self, conn: sqlite3.Connection) -> None:
        """Control: a `draft()` call omitting `fingerprint` still
        inserts cleanly with `fingerprint IS NULL` -- migration 018 does
        not touch INSERT behavior or NULL handling."""
        campaign = _make_campaign(conn)
        record = StrategyDesignRepository(conn).draft(
            campaign_id=campaign.id,
            design_id="design_018_null",
            design_json="{}",
            created_at_utc="2020-01-01T00:00:00Z",
        )
        assert record.fingerprint is None

    def test_raw_update_of_fingerprint_on_drafted_row_is_now_refused(
        self, conn: sqlite3.Connection
    ) -> None:
        """THE defect regression: reproduces the executed vector from
        the finding exactly -- before migration 018, `UPDATE
        strategy_designs SET fingerprint='deadbeef'` against a DRAFTED
        row committed cleanly. It must now be refused."""
        campaign = _make_campaign(conn)
        StrategyDesignRepository(conn).draft(
            campaign_id=campaign.id,
            design_id="design_018_drafted_raw_update",
            design_json="{}",
            created_at_utc="2020-01-01T00:00:00Z",
            fingerprint="original_fingerprint",
        )

        with pytest.raises(sqlite3.IntegrityError, match="fingerprint is write-once"):
            conn.execute(
                "UPDATE strategy_designs SET fingerprint = 'deadbeef' WHERE design_id = ?",
                ("design_018_drafted_raw_update",),
            )

        row = conn.execute(
            "SELECT fingerprint, status FROM strategy_designs WHERE design_id = ?",
            ("design_018_drafted_raw_update",),
        ).fetchone()
        assert row == ("original_fingerprint", "DRAFTED")

    def test_raw_update_of_design_json_on_drafted_row_is_still_refused(
        self, conn: sqlite3.Connection
    ) -> None:
        """Control: `design_json`'s own migration-016 write-once trigger
        is unaffected by migration 018 -- still refused on a DRAFTED
        row, exactly as before."""
        campaign = _make_campaign(conn)
        StrategyDesignRepository(conn).draft(
            campaign_id=campaign.id,
            design_id="design_018_design_json_control",
            design_json='{"a": 1}',
            created_at_utc="2020-01-01T00:00:00Z",
        )

        with pytest.raises(sqlite3.IntegrityError, match="design_json is write-once"):
            conn.execute(
                "UPDATE strategy_designs SET design_json = '{}' WHERE design_id = ?",
                ("design_018_design_json_control",),
            )

    def test_raw_update_of_fingerprint_on_terminal_row_is_still_refused(
        self, conn: sqlite3.Connection
    ) -> None:
        """Control: terminal immutability (migration 015's
        `strategy_designs_terminal_immutable`) is unaffected -- a
        GENERATION_FAILED row still refuses every UPDATE, fingerprint
        included, exactly as before migration 018. Either guard is
        acceptable here (018's own new trigger also fires on a terminal
        row, since it is unconditional on status) -- both are correct,
        defense-in-depth refusals, so the message is not pinned to one
        or the other, only the outcome (refused, value unchanged)."""
        campaign = _make_campaign(conn)
        StrategyDesignRepository(conn).draft(
            campaign_id=campaign.id,
            design_id="design_018_terminal_control",
            design_json="{}",
            created_at_utc="2020-01-01T00:00:00Z",
            fingerprint="fp_terminal",
        )
        StrategyDesignRepository(conn).finalize_failed(
            design_id="design_018_terminal_control",
            failure_stage="compile",
            finalized_at_utc="2020-01-02T00:00:00Z",
        )

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE strategy_designs SET fingerprint = 'deadbeef' WHERE design_id = ?",
                ("design_018_terminal_control",),
            )

        row = conn.execute(
            "SELECT fingerprint FROM strategy_designs WHERE design_id = ?",
            ("design_018_terminal_control",),
        ).fetchone()
        assert row == ("fp_terminal",)

    def test_finalize_generated_carries_fingerprint_over_unchanged(
        self, conn: sqlite3.Connection
    ) -> None:
        """Control: the sanctioned `finalize_generated()` UPDATE never
        names `fingerprint`, so migration 018's trigger never fires
        against it -- the value survives the legitimate DRAFTED ->
        GENERATED transition untouched."""
        from rtb.storage.campaigns import CandidateRepository

        campaign = _make_campaign(conn)
        StrategyDesignRepository(conn).draft(
            campaign_id=campaign.id,
            design_id="design_018_finalize_generated",
            design_json="{}",
            created_at_utc="2020-01-01T00:00:00Z",
            fingerprint="fp_survives_finalize",
        )
        candidate = CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand_018_finalize_generated",
            params_json="{}",
            generation=1,
            parameter_count=1,
            complexity_score=1.0,
            created_at_utc="2020-01-01T00:00:00Z",
        )
        conn.execute(
            "UPDATE candidates SET state = 'GENERATED' WHERE id = ?", (candidate.id,)
        )
        conn.commit()

        record = StrategyDesignRepository(conn).finalize_generated(
            design_id="design_018_finalize_generated",
            candidate_id=candidate.id,
            code_sha256="a" * 64,
            finalized_at_utc="2020-01-02T00:00:00Z",
        )

        assert record.fingerprint == "fp_survives_finalize"
