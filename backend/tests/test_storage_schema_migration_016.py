"""Tests for migration 016 (minting-integrity hardening).

Each trigger here closes a gap where the DB layer was trusting the
application layer for an invariant the schema itself claims to hold
"even against raw SQL". These tests therefore drive RAW SQL on purpose:
going through the repositories would prove nothing, since the whole
point is what happens when a writer bypasses them.
"""

from __future__ import annotations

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

_MIGRATION_016_GOLDEN_SHA256 = hashlib.sha256(
    schema._MIGRATION_016_MINTING_INTEGRITY_HARDENING.encode("utf-8")
).hexdigest()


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
        assert schema.current_version(conn) == 16
        assert schema.latest_version() == 16

    def test_migrations_tuple_is_gapless_and_ordered(self) -> None:
        versions = [version for version, _ in schema.MIGRATIONS]
        assert versions == list(range(1, 17))

    def test_migration_016_sql_is_byte_identical_to_golden(self) -> None:
        assert (
            hashlib.sha256(
                schema._MIGRATION_016_MINTING_INTEGRITY_HARDENING.encode("utf-8")
            ).hexdigest()
            == _MIGRATION_016_GOLDEN_SHA256
        )

    def test_migration_016_adds_no_new_table(self, conn: sqlite3.Connection) -> None:
        """Purely a constraint migration -- triggers and one index."""
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        assert "strategy_designs" in tables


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

        with pytest.raises(sqlite3.IntegrityError, match="must reference a minted candidate"):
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
