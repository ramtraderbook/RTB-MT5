"""Tests for migration 015 (`rtb.storage.schema`, change
`rtb-flow-generation-front`, Slice 4a) -- the additive `strategy_designs`
table (the upstream registration point for a generation job), its seven
write-once/append-only/immutability triggers, and its three structural
CHECKs (mint-on-success, artifact-hash, failure-stage).

Mirrors `test_storage_schema_migration_010.py`'s structure: golden
hash-pinned migrations 001-014 (proving migration 015 never mutates any
prior migration script), `user_version` reaches 15, tables/triggers
created, downgrade below 15 still rejected, upgrade from a version-14
database, RAISE-lint (no `||` concatenation), and full behavioral
coverage of every trigger + CHECK from design-slice4a.md's mirror table.

Migration 015's OWN SQL text is also golden hash-pinned
(`_MIGRATION_015_GOLDEN_SHA256`).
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

_LIMITS = {
    "max_candidates": 10,
    "max_generations": 5,
    "max_optimization_passes": 3,
    "max_campaign_runtime_seconds": 3600,
    "max_parameter_count": 20,
    "max_strategy_complexity_score": 100.0,
}

# Golden hashes of migrations 001-014's SQL text -- copied VERBATIM from
# `test_storage_schema_migration_014.py` (the most recent prior golden-pin
# test at the time this file was written), NEVER hand-typed -- proving
# migration 015 is purely additive and never mutates any prior migration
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
_MIGRATION_010_GOLDEN_SHA256 = "ab15fad7df28653d1af5c633eb83e1aac29d82e75b957c59d07a1cdd123200ea"
_MIGRATION_011_GOLDEN_SHA256 = "a3037b50cc86dd02984c18b826ffabaeb8115e3e5a7cc7ee71f2e9e275c57746"
_MIGRATION_012_GOLDEN_SHA256 = "427d7b6d0ffad82ffbaab92d4249c7dcd8b4a79f0305daa9a2725f806384846f"
_MIGRATION_013_GOLDEN_SHA256 = "126dda6c32d67e2d56069cf39d2460e5585a9e8074731f6be03ffa1fee7d07b9"
_MIGRATION_014_GOLDEN_SHA256 = "920188dec2b0652d803ab9ff499f9c91f450f6407b8ec9ad84b6799bf063ca8e"

# Golden hash of migration 015's OWN SQL text -- computed from the ACTUAL
# `schema._MIGRATION_015_STRATEGY_DESIGNS` string once it was written
# (tasks 2.1-2.3), never invented or hand-typed.
_MIGRATION_015_GOLDEN_SHA256 = "cf24cb3f26f6cca7a95ee6e551563c55282e7044cb32f9dd73930fa388ef7547"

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
}

_STRATEGY_DESIGNS_TRIGGERS = {
    "strategy_designs_no_delete",
    "strategy_designs_no_reinsert_existing",
    "strategy_designs_insert_must_be_drafted",
    "strategy_designs_insert_requires_active_campaign",
    "strategy_designs_terminal_immutable",
    "strategy_designs_id_immutable",
    "strategy_designs_design_id_immutable",
    "strategy_designs_campaign_id_immutable",
    "strategy_designs_candidate_id_immutable_once_set",
    "strategy_designs_candidate_campaign_match",
}


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _raw_conn_recursive_triggers_off(tmp_path: Path, name: str) -> sqlite3.Connection:
    """A connection reaching the latest schema version WITHOUT going
    through `db.connect()` -- so `PRAGMA recursive_triggers` stays at
    SQLite's default (`OFF`), mirroring an attacker-controlled/foreign
    connection that skips this codebase's own connection helper entirely.
    Mirrors `test_storage_schema_migration_011.py`'s own helper of the
    same name."""
    raw = sqlite3.connect(str(tmp_path / name), isolation_level=None)
    raw.execute("PRAGMA foreign_keys = ON")
    schema.apply_migrations(raw)
    return raw


def _make_campaign(
    conn: sqlite3.Connection, *, campaign_id: str = "camp_015", state: str = "ACTIVE"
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
    """Seeded as `GENERATED` by default: that is the state a candidate is
    in by the time a design binds to it (the mint creates the row as
    `IDEA`, advances it with its own CAS, then finalizes the design).
    Migration 016 refuses a binding to a still-`IDEA` candidate."""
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


def _insert_design(
    conn: sqlite3.Connection,
    *,
    design_id: str,
    campaign_id: int,
    status: str = "DRAFTED",
    candidate_id: int | None = None,
    code_sha256: str | None = None,
    failure_stage: str | None = None,
    finalized_at_utc: str | None = None,
):
    return conn.execute(
        "INSERT INTO strategy_designs (design_id, campaign_id, design_json, status, "
        "candidate_id, code_sha256, failure_stage, created_at_utc, finalized_at_utc) "
        "VALUES (?, ?, '{}', ?, ?, ?, ?, '2020-01-01T00:00:00Z', ?)",
        (
            design_id,
            campaign_id,
            status,
            candidate_id,
            code_sha256,
            failure_stage,
            finalized_at_utc,
        ),
    )


class TestMigration015Additivity:
    """Migration 015 is additive: `user_version` reaches 15, migrations
    001-014 remain byte-identical, downgrade still rejected."""

    def test_migration_015_is_present_in_the_ledger(self, conn: sqlite3.Connection) -> None:
        """Migration 015's own presence and ordering. The ledger HEAD
        moves with every later migration, so the current-version pin
        lives in that migration's own test file, not here -- otherwise
        every future migration would have to edit this one."""
        assert (15, schema._MIGRATION_015_STRATEGY_DESIGNS) in schema.MIGRATIONS
        assert schema.current_version(conn) >= 15
        assert schema.latest_version() >= 15

    def test_migrations_001_through_014_sql_are_byte_identical_to_golden(self) -> None:
        for attr, golden in _PRIOR_GOLDENS.items():
            assert _sha256(getattr(schema, attr)) == golden, attr

    def test_migration_015_sql_is_byte_identical_to_golden(self) -> None:
        assert (
            _sha256(schema._MIGRATION_015_STRATEGY_DESIGNS) == _MIGRATION_015_GOLDEN_SHA256
        )

    def test_migrations_tuple_is_gapless_and_ordered_through_015(self) -> None:
        versions = [version for version, _ in schema.MIGRATIONS]
        assert versions[:15] == list(range(1, 16))
        assert versions == sorted(set(versions))

    def test_migration_015_adds_exactly_one_new_table(self, conn: sqlite3.Connection) -> None:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        assert "strategy_designs" in tables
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
            # migration 015's own.
            "schema_migrations",
            # change `campaign-tick-data-pinning` (migration 020): same
            # reasoning as the migration-019 note above.
            "campaign_tick_datasets",
            "campaign_true_walk_forward_configs",
            # Migration 025 added `candidate_backtests`: a candidate's
            # in-sample backtest was UNATTRIBUTABLE, so this set grows by
            # one. Exact-set is the right shape -- it makes a new table a
            # decision rather than a side effect.
            "candidate_backtests",
            # Migration 026 added `backtest_openings`: the account's
            # opening level and TIME were parsed and then dropped at
            # ingest, so a balance series read back from `deals` started
            # one deal late. Same exact-set reasoning as the note above.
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

    def test_strategy_designs_column_set(self, conn: sqlite3.Connection) -> None:
        # A fresh connection migrates to `latest_version()`, which now
        # ALSO includes migration 017's additive `fingerprint` column
        # (change `rtb-flow-generation-front`, Slice 5) -- migration
        # 015's own SQL text (golden-pinned above) never gains that
        # column itself; this assertion reflects the fully-migrated
        # table shape a real connection actually sees, not migration
        # 015 in isolation.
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

    def test_downgrade_below_version_15_still_rejected(self, conn: sqlite3.Connection) -> None:
        version_before = schema.current_version(conn)
        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=14)
        assert schema.current_version(conn) == version_before

    def test_migration_015_applies_on_top_of_existing_version_14_database(
        self, tmp_path: Path
    ) -> None:
        db_path = tmp_path / "migration_015_upgrade.sqlite3"
        raw = sqlite3.connect(db_path)
        for version, sql_script in schema.MIGRATIONS:
            if version >= 15:
                break
            raw.executescript(sql_script)
            raw.execute(f"PRAGMA user_version = {version}")
        raw.commit()

        result = schema.apply_migrations(raw, target_version=15)

        assert result == 15
        assert schema.current_version(raw) == 15
        raw.close()


class TestTriggerSetPresent:
    def test_all_migration_015_triggers_exist(self, conn: sqlite3.Connection) -> None:
        triggers = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'"
            ).fetchall()
        }
        assert _STRATEGY_DESIGNS_TRIGGERS <= triggers


class TestRaiseLintScanFindsNoConcatenation:
    def test_no_double_pipe_concatenation_in_migration_015(self) -> None:
        raise_call_pattern = re.compile(r"raise\s*\(([^)]*)\)", re.IGNORECASE | re.DOTALL)
        for match in raise_call_pattern.finditer(schema._MIGRATION_015_STRATEGY_DESIGNS):
            assert "||" not in match.group(1), match.group(0)


class TestAppendOnlyNoDelete:
    def test_delete_drafted_row_raises(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        _insert_design(conn, design_id="d_del_drafted", campaign_id=campaign.id)
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM strategy_designs WHERE design_id = ?", ("d_del_drafted",))
        conn.rollback()
        count = conn.execute(
            "SELECT COUNT(*) FROM strategy_designs WHERE design_id = ?", ("d_del_drafted",)
        ).fetchone()[0]
        assert count == 1

    def test_delete_generated_row_raises(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_del_gen")
        _insert_design(conn, design_id="d_del_gen", campaign_id=campaign.id)
        conn.execute(
            "UPDATE strategy_designs SET status = 'GENERATED', candidate_id = ?, "
            "code_sha256 = ?, finalized_at_utc = ? WHERE design_id = ?",
            (candidate.id, "a" * 64, "2020-01-02T00:00:00Z", "d_del_gen"),
        )
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM strategy_designs WHERE design_id = ?", ("d_del_gen",))
        conn.rollback()
        count = conn.execute(
            "SELECT COUNT(*) FROM strategy_designs WHERE design_id = ?", ("d_del_gen",)
        ).fetchone()[0]
        assert count == 1


class TestNoReinsertExisting:
    def test_insert_or_replace_reusing_design_id_raises(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        cursor = _insert_design(conn, design_id="d_reinsert", campaign_id=campaign.id)
        conn.commit()
        existing_id = cursor.lastrowid

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT OR REPLACE INTO strategy_designs (id, design_id, campaign_id, "
                "design_json, status, candidate_id, code_sha256, failure_stage, "
                "created_at_utc, finalized_at_utc) VALUES "
                "(?, 'd_reinsert', ?, '{}', 'DRAFTED', NULL, NULL, NULL, "
                "'2020-01-01T00:00:00Z', NULL)",
                (existing_id, campaign.id),
            )
        conn.rollback()
        count = conn.execute(
            "SELECT COUNT(*) FROM strategy_designs WHERE design_id = ?", ("d_reinsert",)
        ).fetchone()[0]
        assert count == 1

    def test_insert_or_replace_reusing_id_raises(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        cursor = _insert_design(conn, design_id="d_reinsert_id", campaign_id=campaign.id)
        conn.commit()
        existing_id = cursor.lastrowid

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT OR REPLACE INTO strategy_designs (id, design_id, campaign_id, "
                "design_json, status, candidate_id, code_sha256, failure_stage, "
                "created_at_utc, finalized_at_utc) VALUES "
                "(?, 'd_reinsert_id_new', ?, '{}', 'DRAFTED', NULL, NULL, NULL, "
                "'2020-01-01T00:00:00Z', NULL)",
                (existing_id, campaign.id),
            )
        conn.rollback()
        count = conn.execute(
            "SELECT COUNT(*) FROM strategy_designs WHERE id = ?", (existing_id,)
        ).fetchone()[0]
        assert count == 1


class TestInsertMustBeDrafted:
    def test_insert_generated_status_raises(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_ins_gen")
        with pytest.raises(sqlite3.IntegrityError):
            _insert_design(
                conn,
                design_id="d_ins_gen",
                campaign_id=campaign.id,
                status="GENERATED",
                candidate_id=candidate.id,
                code_sha256="b" * 64,
                finalized_at_utc="2020-01-02T00:00:00Z",
            )
        conn.rollback()

    def test_insert_generation_failed_status_raises(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        with pytest.raises(sqlite3.IntegrityError):
            _insert_design(
                conn,
                design_id="d_ins_failed",
                campaign_id=campaign.id,
                status="GENERATION_FAILED",
                failure_stage="compile",
                finalized_at_utc="2020-01-02T00:00:00Z",
            )
        conn.rollback()

    def test_insert_drafted_status_succeeds(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        _insert_design(conn, design_id="d_ins_ok", campaign_id=campaign.id)
        conn.commit()
        count = conn.execute(
            "SELECT COUNT(*) FROM strategy_designs WHERE design_id = ?", ("d_ins_ok",)
        ).fetchone()[0]
        assert count == 1


class TestInsertRequiresActiveCampaign:
    def test_insert_against_closed_campaign_raises(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(
            conn, campaign_id="camp_rejected_015", state="CAMPAIGN_REJECTED"
        )
        with pytest.raises(sqlite3.IntegrityError):
            _insert_design(conn, design_id="d_closed_camp", campaign_id=campaign.id)
        conn.rollback()

    def test_insert_against_completed_campaign_raises(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_completed_015", state="COMPLETED")
        with pytest.raises(sqlite3.IntegrityError):
            _insert_design(conn, design_id="d_completed_camp", campaign_id=campaign.id)
        conn.rollback()

    def test_insert_against_active_campaign_succeeds(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_active_015")
        _insert_design(conn, design_id="d_active_camp", campaign_id=campaign.id)
        conn.commit()
        count = conn.execute(
            "SELECT COUNT(*) FROM strategy_designs WHERE design_id = ?", ("d_active_camp",)
        ).fetchone()[0]
        assert count == 1


class TestTerminalImmutable:
    def test_any_update_after_generated_raises(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_term_gen")
        _insert_design(conn, design_id="d_term_gen", campaign_id=campaign.id)
        conn.execute(
            "UPDATE strategy_designs SET status = 'GENERATED', candidate_id = ?, "
            "code_sha256 = ?, finalized_at_utc = ? WHERE design_id = ?",
            (candidate.id, "c" * 64, "2020-01-02T00:00:00Z", "d_term_gen"),
        )
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            # An unrelated column, re-set to its OWN current value -- even
            # this must be refused; the trigger fires on ANY UPDATE once
            # OLD.status is terminal.
            conn.execute(
                "UPDATE strategy_designs SET status = 'GENERATED' WHERE design_id = ?",
                ("d_term_gen",),
            )
        conn.rollback()

    def test_any_update_after_generation_failed_raises(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        _insert_design(conn, design_id="d_term_failed", campaign_id=campaign.id)
        conn.execute(
            "UPDATE strategy_designs SET status = 'GENERATION_FAILED', failure_stage = ?, "
            "finalized_at_utc = ? WHERE design_id = ?",
            ("compile", "2020-01-02T00:00:00Z", "d_term_failed"),
        )
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE strategy_designs SET failure_stage = 'compile' WHERE design_id = ?",
                ("d_term_failed",),
            )
        conn.rollback()


class TestIdentityImmutability:
    def test_id_immutable(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        cursor = _insert_design(conn, design_id="d_id_immut", campaign_id=campaign.id)
        conn.commit()
        row_id = cursor.lastrowid
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE strategy_designs SET id = ? WHERE id = ?", (row_id + 1000, row_id))
        conn.rollback()

    def test_design_id_immutable(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        _insert_design(conn, design_id="d_design_id_immut", campaign_id=campaign.id)
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE strategy_designs SET design_id = 'renamed' WHERE design_id = ?",
                ("d_design_id_immut",),
            )
        conn.rollback()

    def test_campaign_id_immutable(self, conn: sqlite3.Connection) -> None:
        campaign_a = _make_campaign(conn, campaign_id="camp_a_015")
        campaign_b = _make_campaign(conn, campaign_id="camp_b_015")
        _insert_design(conn, design_id="d_campaign_id_immut", campaign_id=campaign_a.id)
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE strategy_designs SET campaign_id = ? WHERE design_id = ?",
                (campaign_b.id, "d_campaign_id_immut"),
            )
        conn.rollback()


class TestCandidateIdImmutableOnceSet:
    def test_update_after_candidate_id_set_raises(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        candidate_a = _make_candidate(conn, campaign.id, candidate_id="cand_bind_a")
        candidate_b = _make_candidate(conn, campaign.id, candidate_id="cand_bind_b")
        cursor = _insert_design(conn, design_id="d_cand_bind", campaign_id=campaign.id)
        conn.commit()
        row_id = cursor.lastrowid
        # Legitimate finalize path: DRAFTED -> GENERATED, candidate_id bound.
        conn.execute(
            "UPDATE strategy_designs SET status = 'GENERATED', candidate_id = ?, "
            "code_sha256 = ?, finalized_at_utc = ? WHERE id = ?",
            (candidate_a.id, "d" * 64, "2020-01-02T00:00:00Z", row_id),
        )
        conn.commit()
        # `strategy_designs_terminal_immutable` already refuses ANY further
        # UPDATE once GENERATED -- this specific trigger is defense-in-depth
        # for a hypothetical UPDATE that changes ONLY candidate_id while
        # status stays unchanged (still refused, by this trigger, even if
        # terminal-immutable somehow did not fire first).
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE strategy_designs SET candidate_id = ? WHERE id = ?",
                (candidate_b.id, row_id),
            )
        conn.rollback()


class TestCandidateCampaignMatch:
    """`strategy_designs_candidate_campaign_match` -- a bound candidate_id
    must belong to the SAME campaign as the design; raw SQL cannot bind a
    design in campaign A to a candidate that lives in campaign B."""

    def test_bind_candidate_from_different_campaign_raises(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign_a = _make_campaign(conn, campaign_id="camp_match_a")
        campaign_b = _make_campaign(conn, campaign_id="camp_match_b")
        candidate_b = _make_candidate(conn, campaign_b.id, candidate_id="cand_match_other_camp")
        cursor = _insert_design(conn, design_id="d_cross_campaign_bind", campaign_id=campaign_a.id)
        conn.commit()
        row_id = cursor.lastrowid
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE strategy_designs SET status = 'GENERATED', candidate_id = ?, "
                "code_sha256 = ?, finalized_at_utc = ? WHERE id = ?",
                (candidate_b.id, "1" * 64, "2020-01-02T00:00:00Z", row_id),
            )
        conn.rollback()
        row = conn.execute(
            "SELECT status, candidate_id FROM strategy_designs WHERE id = ?", (row_id,)
        ).fetchone()
        assert row == ("DRAFTED", None)

    def test_bind_candidate_from_same_campaign_succeeds(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_match_same")
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_match_same_camp")
        cursor = _insert_design(conn, design_id="d_same_campaign_bind", campaign_id=campaign.id)
        conn.commit()
        row_id = cursor.lastrowid
        conn.execute(
            "UPDATE strategy_designs SET status = 'GENERATED', candidate_id = ?, "
            "code_sha256 = ?, finalized_at_utc = ? WHERE id = ?",
            (candidate.id, "2" * 64, "2020-01-02T00:00:00Z", row_id),
        )
        conn.commit()
        row = conn.execute(
            "SELECT status, candidate_id FROM strategy_designs WHERE id = ?", (row_id,)
        ).fetchone()
        assert row == ("GENERATED", candidate.id)


class TestMintOnSuccessCheck:
    """`(status = 'GENERATED') = (candidate_id IS NOT NULL)` -- both
    directions of the biconditional."""

    def test_generated_without_candidate_id_raises(self, conn: sqlite3.Connection) -> None:
        # Insert-side: `strategy_designs_insert_must_be_drafted` already
        # refuses a non-DRAFTED INSERT, so this CHECK is isolated via an
        # UPDATE from a DRAFTED row instead -- otherwise this test could
        # not tell which of the two guards actually fired.
        campaign = _make_campaign(conn)
        _insert_design(conn, design_id="d_check_gen_no_cand", campaign_id=campaign.id)
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE strategy_designs SET status = 'GENERATED', code_sha256 = ?, "
                "finalized_at_utc = ? WHERE design_id = ?",
                ("e" * 64, "2020-01-02T00:00:00Z", "d_check_gen_no_cand"),
            )
        conn.rollback()

    def test_non_generated_with_candidate_id_raises(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_check_bad")
        with pytest.raises(sqlite3.IntegrityError):
            _insert_design(
                conn,
                design_id="d_check_drafted_with_cand",
                campaign_id=campaign.id,
                status="DRAFTED",
                candidate_id=candidate.id,
            )
        conn.rollback()


class TestArtifactHashCheck:
    """`(status = 'GENERATED') = (code_sha256 IS NOT NULL)` -- both
    directions."""

    def test_generated_without_code_sha256_raises(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_check_hash_missing")
        _insert_design(conn, design_id="d_check_gen_no_hash", campaign_id=campaign.id)
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE strategy_designs SET status = 'GENERATED', candidate_id = ?, "
                "finalized_at_utc = ? WHERE design_id = ?",
                (candidate.id, "2020-01-02T00:00:00Z", "d_check_gen_no_hash"),
            )
        conn.rollback()

    def test_non_generated_with_code_sha256_raises(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        with pytest.raises(sqlite3.IntegrityError):
            _insert_design(
                conn,
                design_id="d_check_drafted_with_hash",
                campaign_id=campaign.id,
                status="DRAFTED",
                code_sha256="f" * 64,
            )
        conn.rollback()


class TestFailureStageCheck:
    """`(status = 'GENERATION_FAILED') = (failure_stage IS NOT NULL)` --
    both directions."""

    def test_generation_failed_without_failure_stage_raises(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn)
        _insert_design(conn, design_id="d_check_failed_no_stage", campaign_id=campaign.id)
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE strategy_designs SET status = 'GENERATION_FAILED', "
                "finalized_at_utc = ? WHERE design_id = ?",
                ("2020-01-02T00:00:00Z", "d_check_failed_no_stage"),
            )
        conn.rollback()

    def test_non_failed_with_failure_stage_raises(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        with pytest.raises(sqlite3.IntegrityError):
            _insert_design(
                conn,
                design_id="d_check_drafted_with_stage",
                campaign_id=campaign.id,
                status="DRAFTED",
                failure_stage="compile",
            )
        conn.rollback()


class TestRecursiveTriggersOffForgeResistance:
    """Mirrors `test_storage_schema_migration_011.py`'s raw-`sqlite3.
    connect()` + `PRAGMA recursive_triggers=OFF` pattern: `strategy_
    designs_no_reinsert_existing` (the INSERT-half of `INSERT OR
    REPLACE`) and the terminal-immutable / no-delete guards must still
    fire under a raw connection that never went through `db.connect()`
    and so never turned `recursive_triggers` on."""

    def test_insert_or_replace_reusing_design_id_rejected_with_recursive_triggers_off(
        self, tmp_path: Path
    ) -> None:
        raw = _raw_conn_recursive_triggers_off(
            tmp_path, "migration_015_reinsert_off.sqlite3"
        )
        campaign = _make_campaign(raw, campaign_id="camp_015_reinsert_off")
        cursor = _insert_design(
            raw, design_id="d_reinsert_off", campaign_id=campaign.id
        )
        raw.commit()
        existing_id = cursor.lastrowid

        with pytest.raises(sqlite3.IntegrityError):
            raw.execute(
                "INSERT OR REPLACE INTO strategy_designs (id, design_id, campaign_id, "
                "design_json, status, candidate_id, code_sha256, failure_stage, "
                "created_at_utc, finalized_at_utc) VALUES "
                "(?, 'd_reinsert_off', ?, '{}', 'DRAFTED', NULL, NULL, NULL, "
                "'2020-01-01T00:00:00Z', NULL)",
                (existing_id, campaign.id),
            )

        count = raw.execute(
            "SELECT COUNT(*) FROM strategy_designs WHERE design_id = ?", ("d_reinsert_off",)
        ).fetchone()[0]
        assert count == 1

    def test_terminal_immutable_still_fires_with_recursive_triggers_off(
        self, tmp_path: Path
    ) -> None:
        raw = _raw_conn_recursive_triggers_off(
            tmp_path, "migration_015_terminal_off.sqlite3"
        )
        campaign = _make_campaign(raw, campaign_id="camp_015_terminal_off")
        candidate = _make_candidate(raw, campaign.id, candidate_id="cand_015_terminal_off")
        _insert_design(raw, design_id="d_terminal_off", campaign_id=campaign.id)
        raw.execute(
            "UPDATE strategy_designs SET status = 'GENERATED', candidate_id = ?, "
            "code_sha256 = ?, finalized_at_utc = ? WHERE design_id = ?",
            (candidate.id, "9" * 64, "2020-01-02T00:00:00Z", "d_terminal_off"),
        )
        raw.commit()

        with pytest.raises(sqlite3.IntegrityError):
            raw.execute(
                "UPDATE strategy_designs SET status = 'GENERATED' WHERE design_id = ?",
                ("d_terminal_off",),
            )

        reloaded = raw.execute(
            "SELECT candidate_id FROM strategy_designs WHERE design_id = ?",
            ("d_terminal_off",),
        ).fetchone()
        assert reloaded == (candidate.id,)

    def test_no_delete_still_fires_with_recursive_triggers_off(
        self, tmp_path: Path
    ) -> None:
        raw = _raw_conn_recursive_triggers_off(tmp_path, "migration_015_no_delete_off.sqlite3")
        campaign = _make_campaign(raw, campaign_id="camp_015_no_delete_off")
        _insert_design(raw, design_id="d_no_delete_off", campaign_id=campaign.id)
        raw.commit()

        with pytest.raises(sqlite3.IntegrityError):
            raw.execute(
                "DELETE FROM strategy_designs WHERE design_id = ?", ("d_no_delete_off",)
            )

        count = raw.execute(
            "SELECT COUNT(*) FROM strategy_designs WHERE design_id = ?", ("d_no_delete_off",)
        ).fetchone()[0]
        assert count == 1
