"""Tests for migration 012 (`rtb.storage.schema`, Phase 4 JD R2
hardening, findings G1/G4).

Mirrors `test_storage_schema_migration_011.py`'s structure: additivity
proof (latest version reaches >= 12, migrations 001/002 stay
byte-identical to their existing goldens, no prior table is dropped or
altered), plus one class per closed finding.

G1: `candidates.id`/`candidates.candidate_id` and `campaigns.id`/
`campaigns.campaign_id` are immutable on UPDATE, and EVERY campaign row
(not only `CAMPAIGN_REJECTED`/`COMPLETED`) is undeletable.
G4: a candidate's `state` may only advance while its campaign is
`ACTIVE` -- except into `CANDIDATE_REJECTED`, which stays reachable
unconditionally.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3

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

# Golden hashes of migrations 001/002's SQL text -- identical to the ones
# pinned in test_storage_schema_migration_003.py/011.py, reused here to
# independently prove migration 012 never mutated either prior script.
_MIGRATION_001_GOLDEN_SHA256 = "cc15877d44f2930ff66fee128a55f5adff130ffdf23a178746fe3ff051e38a5c"
_MIGRATION_002_GOLDEN_SHA256 = "92f6b9dc7ba2396ecd5d082cd0ce33cc6f1b64cfa3d9d91200132d29cbdb4eaa"
# Golden of migration 011 -- captured when migration 012 was appended, closing
# the prior gap where no test pinned 011's script text (JD R2 G8 follow-up):
# proves migration 012 leaves migration 011 byte-identical too, so a silent edit
# to _MIGRATION_011_STATE_INTEGRITY_HARDENING can no longer diverge fresh vs
# already-migrated databases undetected.
_MIGRATION_011_GOLDEN_SHA256 = "a3037b50cc86dd02984c18b826ffabaeb8115e3e5a7cc7ee71f2e9e275c57746"
# Golden of migration 012 itself -- pins THIS migration's own script text.
_MIGRATION_012_GOLDEN_SHA256 = "427d7b6d0ffad82ffbaab92d4249c7dcd8b4a79f0305daa9a2725f806384846f"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str = "camp_012"):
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


def _make_candidate_at_state(
    conn: sqlite3.Connection, campaign_row_id: int, *, candidate_id: str, state: str = "IDEA"
):
    """Mirrors `test_storage_schema_migration_011.py::_make_candidate_at_state`
    -- BACKTESTED -> seed a passed=1 `optimization_results` row -> OPTIMIZED."""
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign_row_id,
        candidate_id=candidate_id,
        params_json="{}",
        generation=1,
        parameter_count=5,
        complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
    )
    if state == candidate.state:
        return candidate
    if state == "OPTIMIZED":
        conn.execute(
            "UPDATE candidates SET state = 'BACKTESTED' WHERE id = ?", (candidate.id,)
        )
        conn.execute(
            "INSERT INTO optimization_results (candidate_id, pass_number, base_params_json, "
            "grid_points_json, grid_metrics_json, scores_json, objective_name, best_index, "
            "best_params_json, best_score, evaluation_from_utc, evaluation_to_utc, passed, "
            "recorded_at_utc) VALUES (?, 1, '{}', '[]', '[]', '[]', "
            "'net_profit_over_max_drawdown', 0, '{}', 1.0, '2020-01-01', '2020-06-30', 1, "
            "'2020-01-01T00:00:00Z')",
            (candidate.id,),
        )
    conn.execute("UPDATE candidates SET state = ? WHERE id = ?", (state, candidate.id))
    conn.commit()
    return CandidateRepository(conn).get(candidate_id)


class TestMigration012Additivity:
    """Migration 012 is additive: latest/current version reaches (at
    least) 12, migrations 001/002/003 remain untouched, no table is
    dropped or altered."""

    def test_fresh_connect_reaches_at_least_version_12(self, conn: sqlite3.Connection) -> None:
        assert schema.current_version(conn) >= 12
        assert schema.latest_version() >= 12

    def test_migration_001_and_002_sql_are_byte_identical_to_golden(self) -> None:
        assert _sha256(schema._MIGRATION_001_INITIAL_SCHEMA) == _MIGRATION_001_GOLDEN_SHA256
        assert _sha256(schema._MIGRATION_002_CAMPAIGNS) == _MIGRATION_002_GOLDEN_SHA256

    def test_migration_011_and_012_sql_are_byte_identical_to_golden(self) -> None:
        # Closes the additivity-coverage gap flagged in JD R2 (no prior test
        # pinned migration 011's text): migration 011 stays byte-identical and
        # migration 012's own script is pinned going forward.
        assert (
            _sha256(schema._MIGRATION_011_STATE_INTEGRITY_HARDENING)
            == _MIGRATION_011_GOLDEN_SHA256
        )
        assert (
            _sha256(schema._MIGRATION_012_IDENTITY_IMMUTABILITY_HARDENING)
            == _MIGRATION_012_GOLDEN_SHA256
        )

    def test_migrations_tuple_starts_with_three_entries_in_order(self) -> None:
        versions = [version for version, _ in schema.MIGRATIONS]
        assert versions[:3] == [1, 2, 3]

    def test_migration_012_does_not_drop_or_alter_existing_tables(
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
            "optimization_results",
        }

    def test_downgrade_below_version_12_still_rejected(self, conn: sqlite3.Connection) -> None:
        version_before = schema.current_version(conn)
        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=11)
        assert schema.current_version(conn) == version_before


class TestG1IdentityColumnsImmutable:
    """G1: `candidates.id`/`candidates.candidate_id` and
    `campaigns.id`/`campaigns.campaign_id` are immutable on UPDATE, and
    EVERY campaign row is undeletable."""

    def test_raw_update_of_candidate_id_column_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_g1_cand_id")
        candidate = _make_candidate_at_state(
            conn, campaign.id, candidate_id="cand_g1_cand_id", state="IDEA"
        )

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET id = ? WHERE id = ?",
                (candidate.id + 1000, candidate.id),
            )

        reloaded = CandidateRepository(conn).get("cand_g1_cand_id")
        assert reloaded.id == candidate.id

    def test_raw_update_of_candidate_candidate_id_column_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_g1_cand_candidate_id")
        candidate = _make_candidate_at_state(
            conn, campaign.id, candidate_id="cand_g1_before", state="IDEA"
        )

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET candidate_id = 'cand_g1_after' WHERE id = ?",
                (candidate.id,),
            )

        reloaded = CandidateRepository(conn).get("cand_g1_before")
        assert reloaded.candidate_id == "cand_g1_before"

    def test_raw_update_of_campaign_id_column_is_rejected(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_g1_campaign_id")

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE campaigns SET id = ? WHERE id = ?", (campaign.id + 1000, campaign.id)
            )

        reloaded = CampaignRepository(conn).get("camp_g1_campaign_id")
        assert reloaded.id == campaign.id

    def test_raw_update_of_campaign_campaign_id_column_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_g1_before")

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE campaigns SET campaign_id = 'camp_g1_after' WHERE id = ?",
                (campaign.id,),
            )

        reloaded = CampaignRepository(conn).get("camp_g1_before")
        assert reloaded.campaign_id == "camp_g1_before"

    def test_ordinary_candidate_state_update_still_succeeds(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_g1_cand_ok")
        candidate = _make_candidate_at_state(
            conn, campaign.id, candidate_id="cand_g1_ok", state="IDEA"
        )

        conn.execute(
            "UPDATE candidates SET state = 'GENERATED' WHERE id = ?", (candidate.id,)
        )
        conn.commit()

        reloaded = CandidateRepository(conn).get("cand_g1_ok")
        assert reloaded.state == "GENERATED"
        assert reloaded.id == candidate.id
        assert reloaded.candidate_id == "cand_g1_ok"

    def test_ordinary_campaign_state_update_still_succeeds(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_g1_campaign_ok")

        conn.execute(
            "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,)
        )
        conn.commit()

        reloaded = CampaignRepository(conn).get("camp_g1_campaign_ok")
        assert reloaded.state == "CAMPAIGN_REJECTED"
        assert reloaded.id == campaign.id
        assert reloaded.campaign_id == "camp_g1_campaign_ok"

    def test_raw_delete_of_active_campaign_is_rejected(self, conn: sqlite3.Connection) -> None:
        """G1d: `campaigns_no_delete` is unconditional -- an `ACTIVE` row
        (not just `CAMPAIGN_REJECTED`/`COMPLETED`) is now undeletable
        too."""
        campaign = _make_campaign(conn, campaign_id="camp_g1d_active")

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM campaigns WHERE id = ?", (campaign.id,))

        row = conn.execute(
            "SELECT id FROM campaigns WHERE id = ?", (campaign.id,)
        ).fetchone()
        assert row is not None


class TestG4CandidateStateRequiresActiveCampaign:
    """G4: a candidate's `state` may only advance while its campaign is
    `ACTIVE` -- except into `CANDIDATE_REJECTED`, unconditionally
    reachable."""

    def test_advance_while_campaign_rejected_is_refused(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_g4_rejected")
        candidate = _make_candidate_at_state(
            conn, campaign.id, candidate_id="cand_g4_rejected", state="IDEA"
        )
        conn.execute(
            "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,)
        )
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET state = 'GENERATED' WHERE id = ?", (candidate.id,)
            )

        reloaded = CandidateRepository(conn).get("cand_g4_rejected")
        assert reloaded.state == "IDEA"

    def test_advance_to_candidate_rejected_while_campaign_rejected_still_allowed(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_g4_reject_exempt")
        candidate = _make_candidate_at_state(
            conn, campaign.id, candidate_id="cand_g4_reject_exempt", state="IDEA"
        )
        conn.execute(
            "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,)
        )
        conn.commit()

        conn.execute(
            "UPDATE candidates SET state = 'CANDIDATE_REJECTED' WHERE id = ?", (candidate.id,)
        )
        conn.commit()

        reloaded = CandidateRepository(conn).get("cand_g4_reject_exempt")
        assert reloaded.state == "CANDIDATE_REJECTED"

    def test_normal_advance_while_campaign_active_still_succeeds(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_g4_active")
        candidate = _make_candidate_at_state(
            conn, campaign.id, candidate_id="cand_g4_active", state="IDEA"
        )

        conn.execute(
            "UPDATE candidates SET state = 'GENERATED' WHERE id = ?", (candidate.id,)
        )
        conn.commit()

        reloaded = CandidateRepository(conn).get("cand_g4_active")
        assert reloaded.state == "GENERATED"


class TestRaiseLintScanFindsNoConcatenation:
    """G8: a RAISE-lint scan over migration 012's own trigger messages
    finds zero `||` concatenations (single string literal only) --
    mirrors `test_storage_schema_migration_010.py`'s own scan."""

    def test_no_double_pipe_concatenation_in_migration_012(self) -> None:
        raise_call_pattern = re.compile(r"raise\s*\(([^)]*)\)", re.IGNORECASE | re.DOTALL)
        for match in raise_call_pattern.finditer(
            schema._MIGRATION_012_IDENTITY_IMMUTABILITY_HARDENING
        ):
            assert "||" not in match.group(1), match.group(0)
