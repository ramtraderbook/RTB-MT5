"""Tests for migration 016 (minting-integrity hardening).

Each trigger here closes a gap where the DB layer was trusting the
application layer for an invariant the schema itself claims to hold
"even against raw SQL". These tests therefore drive RAW SQL on purpose:
going through the repositories would prove nothing, since the whole
point is what happens when a writer bypasses them.
"""

from __future__ import annotations

import dataclasses
import hashlib
import sqlite3

import pytest

from rtb.storage import db, schema
from rtb.storage.campaigns import CampaignRepository, CandidateRepository
from rtb.storage.strategy_designs import StrategyDesignRepository

_LIMITS = {
    "max_candidates": 10,
    "max_generations": 5,
    "max_optimization_passes": 3,
    "max_campaign_runtime_seconds": 3600,
    "max_parameter_count": 20,
    "max_strategy_complexity_score": 100.0,
}

# A hardcoded literal, matching migrations 001-015's own pins. Deriving
# it from the module under test -- as the first version of this file did
# -- makes the assertion compare a value to itself: both sides move
# together under any edit, so the test can never fail and pins nothing.
# A security-hardening migration is exactly the text that most needs a
# real pin against silent mutation.
#
# Deliberately re-pinned (Judgment Day round 2, audit finding F9): the
# trigger comment justifying `strategy_designs_design_json_immutable`
# claimed weakening `acceptance_examples` to prose-only "turns the
# semantic verdict into NOT_APPLICABLE, which the mint gate accepts" --
# no longer true after audit finding F8 closed that gate (both
# `freeze_and_mint` and `run_generation_loop`'s own SEMANTIC stage now
# refuse `NOT_APPLICABLE`). This is the one sanctioned exception to "pin
# against silent mutation": a DELIBERATE, reviewed correction of a
# comment that had become factually wrong, not a silent drift -- the
# trigger's own SQL (`CREATE TRIGGER ... BEGIN SELECT RAISE(ABORT, ...)
# END;`) is UNCHANGED, only the prose above it was corrected.
_MIGRATION_016_GOLDEN_SHA256 = "e8e5205264b82d10a499f046cec922708464ff99080de6795be6439031f521c3"


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _campaign(conn: sqlite3.Connection, *, campaign_id: str = "camp_016", limits=None):
    return CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json="{}",
        limits=limits or _LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )


def _candidate(conn: sqlite3.Connection, campaign_row_id: int, *, candidate_id: str, state="IDEA"):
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
        # Keep the returned object consistent with the row -- the two
        # sibling helpers in test_storage_schema_migration_015.py and
        # test_storage_strategy_designs.py do the same, and a `.state`
        # that silently lies is a trap for the next test written here.
        candidate = dataclasses.replace(candidate, state=state)
    return candidate


def _draft(conn: sqlite3.Connection, campaign_row_id: int, *, design_id: str):
    return StrategyDesignRepository(conn).draft(
        campaign_id=campaign_row_id,
        design_id=design_id,
        design_json='{"strategy_id": "x"}',
        created_at_utc="2020-02-01T00:00:00Z",
    )


class TestLedgerAdditivity:
    def test_fresh_connect_reaches_version_16(self, conn: sqlite3.Connection) -> None:
        # `>=`, not `==`: mirrors `test_storage_schema_migration_015.py`'s
        # own forward-compatible pattern -- a fresh connection always
        # migrates to `latest_version()`, which keeps advancing as later
        # migrations (017's fingerprint column, change
        # `rtb-flow-generation-front` Slice 5) are appended.
        assert schema.current_version(conn) >= 16
        assert schema.latest_version() >= 16

    def test_migrations_tuple_is_gapless_and_ordered(self) -> None:
        versions = [version for version, _ in schema.MIGRATIONS]
        assert versions[:16] == list(range(1, 17))

    def test_migration_016_sql_is_byte_identical_to_golden(self) -> None:
        assert (
            hashlib.sha256(
                schema._MIGRATION_016_MINTING_INTEGRITY_HARDENING.encode("utf-8")
            ).hexdigest()
            == _MIGRATION_016_GOLDEN_SHA256
        )

    def test_migration_016_adds_no_new_table(self, conn: sqlite3.Connection) -> None:
        """Purely a constraint migration -- triggers and one index.

        Asserts the COMPLETE table set, not mere membership: a
        membership check cannot detect the very thing this test claims
        to rule out, a table this migration added by accident."""
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        assert tables == {
            "approved_packages",
            "operator_jobs",
            "audit_results",
            "backtests",
            "baselines",
            "campaign_robustness_configs",
            # change `campaign-tick-data-pinning` (migration 020): same
            # reasoning as the migration-019 note below.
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
            "campaigns",
            "candidates",
            "candidate_causal_authorities",
            "deals",
            "monte_carlo_results",
            "oos_results",
            "oos_dispatch_owners",
            "optimization_results",
            # change `rtb-storage-migration-attestation` (migration 019):
            # this fixture connection always migrates to
            # `latest_version()`, so this exact-set assertion must include
            # every table added by any LATER migration too, not only
            # migration 016's own.
            "schema_migrations",
            "sensitivity_results",
            "strategies",
            "strategy_designs",
            "transition_log",
            "walk_forward_results",
        }

    def test_migration_016_adds_its_triggers_and_index(self, conn: sqlite3.Connection) -> None:
        names = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('trigger', 'index')"
            ).fetchall()
        }
        assert {
            "strategy_designs_design_json_immutable",
            "strategy_designs_created_at_immutable",
            "strategy_designs_candidate_id_unique",
            "strategy_designs_candidate_must_be_generated_insert",
            "strategy_designs_candidate_must_be_generated_update",
            "candidates_insert_requires_active_campaign",
            "candidates_respect_max_candidates",
            "campaigns_limits_json_immutable",
        } <= names


class TestDesignContentIsWriteOnce:
    """The gap: only `strategy_designs_terminal_immutable` guarded these
    columns, and it fires only once status has ALREADY left DRAFTED --
    so the entire window in which a design is authored, verified and
    minted was unguarded. Weakening `acceptance_examples` there turns
    the semantic verdict into NOT_APPLICABLE, which the mint accepts."""

    def test_design_json_update_is_refused_while_drafted(self, conn: sqlite3.Connection) -> None:
        campaign = _campaign(conn)
        _draft(conn, campaign.id, design_id="design_immutable_json")

        with pytest.raises(sqlite3.IntegrityError, match="design_json is write-once"):
            conn.execute(
                "UPDATE strategy_designs SET design_json = ? WHERE design_id = ?",
                ('{"strategy_id": "tampered"}', "design_immutable_json"),
            )

    def test_created_at_update_is_refused_while_drafted(self, conn: sqlite3.Connection) -> None:
        campaign = _campaign(conn)
        _draft(conn, campaign.id, design_id="design_immutable_created")

        with pytest.raises(sqlite3.IntegrityError, match="created_at_utc is write-once"):
            conn.execute(
                "UPDATE strategy_designs SET created_at_utc = ? WHERE design_id = ?",
                ("2099-01-01T00:00:00Z", "design_immutable_created"),
            )

    def test_the_sanctioned_finalize_path_still_works(self, conn: sqlite3.Connection) -> None:
        """The triggers must not block the legitimate DRAFTED ->
        GENERATED finalize, which touches other columns only."""
        campaign = _campaign(conn)
        candidate = _candidate(conn, campaign.id, candidate_id="cand_ok", state="GENERATED")
        _draft(conn, campaign.id, design_id="design_finalize_ok")

        finalized = StrategyDesignRepository(conn).finalize_generated(
            design_id="design_finalize_ok",
            candidate_id=candidate.id,
            code_sha256="a" * 64,
            finalized_at_utc="2020-02-02T00:00:00Z",
        )

        assert finalized.status == "GENERATED"


class TestCandidateBindingIntegrity:
    def test_two_designs_cannot_bind_the_same_candidate(self, conn: sqlite3.Connection) -> None:
        campaign = _campaign(conn)
        candidate = _candidate(conn, campaign.id, candidate_id="cand_shared", state="GENERATED")
        _draft(conn, campaign.id, design_id="design_bind_a")
        _draft(conn, campaign.id, design_id="design_bind_b")
        repo = StrategyDesignRepository(conn)
        repo.finalize_generated(
            design_id="design_bind_a",
            candidate_id=candidate.id,
            code_sha256="a" * 64,
            finalized_at_utc="2020-02-02T00:00:00Z",
        )

        with pytest.raises(sqlite3.IntegrityError):
            repo.finalize_generated(
                design_id="design_bind_b",
                candidate_id=candidate.id,
                code_sha256="b" * 64,
                finalized_at_utc="2020-02-02T00:00:00Z",
            )

    def test_binding_a_still_idea_candidate_is_refused(self, conn: sqlite3.Connection) -> None:
        campaign = _campaign(conn)
        candidate = _candidate(conn, campaign.id, candidate_id="cand_idea")
        _draft(conn, campaign.id, design_id="design_bind_idea")

        with pytest.raises(sqlite3.IntegrityError, match="must reference a GENERATED candidate"):
            StrategyDesignRepository(conn).finalize_generated(
                design_id="design_bind_idea",
                candidate_id=candidate.id,
                code_sha256="c" * 64,
                finalized_at_utc="2020-02-02T00:00:00Z",
            )


class TestCandidateInsertGuards:
    def test_insert_against_a_closed_campaign_is_refused(self, conn: sqlite3.Connection) -> None:
        campaign = _campaign(conn, campaign_id="camp_closed")
        conn.execute(
            "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,)
        )
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError, match="campaign is ACTIVE"):
            conn.execute(
                "INSERT INTO candidates (campaign_id, candidate_id, state, params_json, "
                "generation, optimization_passes, parameter_count, complexity_score, "
                "created_at_utc) VALUES (?, 'cand_closed', 'IDEA', '{}', 1, 0, 1, 1.0, "
                "'2020-01-01T00:00:00Z')",
                (campaign.id,),
            )

    def test_max_candidates_is_enforced_by_counting_at_insert(
        self, conn: sqlite3.Connection
    ) -> None:
        """The application-layer check runs against a caller-supplied
        usage snapshot BEFORE the minting transaction opens, so two
        writers reading the same count both pass it. Counting in the
        insert statement itself is the only place the check and the
        write are one atomic unit."""
        limits = dict(_LIMITS, max_candidates=2)
        campaign = _campaign(conn, campaign_id="camp_capped", limits=limits)
        _candidate(conn, campaign.id, candidate_id="cand_cap_1")
        _candidate(conn, campaign.id, candidate_id="cand_cap_2")

        with pytest.raises(sqlite3.IntegrityError, match="max_candidates reached"):
            _candidate(conn, campaign.id, candidate_id="cand_cap_3")

    def test_a_campaign_under_its_cap_still_accepts_candidates(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _campaign(conn, campaign_id="camp_under", limits=dict(_LIMITS, max_candidates=2))

        first = _candidate(conn, campaign.id, candidate_id="cand_under_1")

        assert first.state == "IDEA"


class TestFailClosedAndImmutableCaps:
    """The cap is only as strong as the number it counts against."""

    def test_a_campaign_without_a_declared_cap_refuses_candidates(
        self, conn: sqlite3.Connection
    ) -> None:
        """`json_extract` returns NULL for a missing key, and SQLite
        treats a NULL WHEN clause as false -- so the obvious spelling of
        the cap trigger silently does NOT fire, leaving that campaign
        uncapped. It must abort instead."""
        # Inserted by RAW SQL, which is the only way to produce a
        # campaign whose limits_json omits a required key -- the
        # repository validates all six, and limits_json is now immutable
        # after creation.
        conn.execute(
            "INSERT INTO campaigns (campaign_id, spec_json, limits_json, train_start_utc, "
            "train_end_utc, validation_start_utc, validation_end_utc, oos_start_utc, "
            "oos_end_utc, state, created_at_utc) VALUES ('camp_no_cap', '{}', '{}', "
            "'2020-01-01T00:00:00Z', '2021-01-01T00:00:00Z', '2021-01-01T00:00:00Z', "
            "'2021-06-01T00:00:00Z', '2021-06-01T00:00:00Z', '2022-01-01T00:00:00Z', "
            "'ACTIVE', '2020-01-01T00:00:00Z')"
        )
        conn.commit()
        row_id = conn.execute(
            "SELECT id FROM campaigns WHERE campaign_id = 'camp_no_cap'"
        ).fetchone()[0]

        with pytest.raises(sqlite3.IntegrityError, match="reached or undeclared"):
            _candidate(conn, row_id, candidate_id="cand_no_cap")

    def test_limits_json_cannot_be_rewritten(self, conn: sqlite3.Connection) -> None:
        """Counting at insert is worthless if the ceiling can be raised
        afterwards."""
        campaign = _campaign(conn, campaign_id="camp_limits_frozen")

        with pytest.raises(sqlite3.IntegrityError, match="limits_json is immutable"):
            conn.execute(
                "UPDATE campaigns SET limits_json = ? WHERE id = ?",
                ('{"max_candidates": 999999}', campaign.id),
            )


class TestMigrationAppliesOnAPopulatedDatabase:
    """Every other test here fresh-installs straight to v16. This one
    proves 016 can also be applied ON TOP of a v15 database that already
    holds rows -- the only shape a real upgrade ever has."""

    def test_upgrade_from_populated_v15_succeeds(self, tmp_path) -> None:
        import sqlite3 as _sqlite3

        db_path = tmp_path / "v15.db"
        raw = _sqlite3.connect(str(db_path), isolation_level=None)
        raw.execute("PRAGMA foreign_keys = ON")
        # Stop at 15, then seed rows through the v15 schema.
        for version, script in schema.MIGRATIONS:
            if version > 15:
                break
            raw.executescript(
                f"BEGIN IMMEDIATE;\n{script}\nPRAGMA user_version = {version};\nCOMMIT;"
            )
        assert schema.current_version(raw) == 15

        campaign = CampaignRepository(raw).create(
            campaign_id="camp_upgrade",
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
        CandidateRepository(raw).create(
            campaign_id=campaign.id,
            candidate_id="cand_upgrade",
            params_json="{}",
            generation=1,
            parameter_count=1,
            complexity_score=1.0,
            created_at_utc="2020-01-01T00:00:00Z",
        )

        assert schema.apply_migrations(raw, target_version=16) == 16
        assert schema.current_version(raw) == 16
        assert raw.execute("SELECT COUNT(*) FROM candidates").fetchone()[0] == 1
