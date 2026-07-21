"""Tests for migration 003 (`rtb.storage.schema`, change
`phase-4b-resilience-hardening`, WU-4) -- the folded-in Phase 4 Judgment
Day residual hardening (Engram `rtb-mt5/phase4-judgment-day`, residual
#1): an INSERT-side trigger on `oos_results` that rejects a raw 2-
statement fabrication (insert a `passed=1` evidence row for a candidate
that does not belong to the referenced campaign, or is not `OPTIMIZED`,
then `UPDATE` its state) -- closing the fabrication at its origin, the
`oos_results` INSERT itself, on top of migration 002's existing
UPDATE-side/INSERT-side state-binding triggers.

Mandatory RED tests (WU-4, tasks Phase 1): written before migration 003
was appended to `schema.MIGRATIONS`. At that point every raw-INSERT test
in this file that expects `sqlite3.IntegrityError` FAILED (no trigger
existed yet, so the raw INSERT succeeded silently). They now pass against
`schema.py`'s migration 003.

Also covers the additivity contract: migration 003 only ADDS the new
trigger, `user_version` reaches 3, and migrations 001/002 stay
byte-identical (hash-pinned against a golden captured before this change
touched the file at all) -- and the downgrade guard still rejects a
downgrade attempt post-migration-003.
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

# Golden hashes of migrations 001/002's SQL text, captured from
# `schema.py` BEFORE this change (WU-4) touched the file at all --
# proves migration 003 is purely additive and never mutates the prior
# migration scripts (task: "migration 003 is additive; 001/002
# byte-identical").
_MIGRATION_001_GOLDEN_SHA256 = "cc15877d44f2930ff66fee128a55f5adff130ffdf23a178746fe3ff051e38a5c"
_MIGRATION_002_GOLDEN_SHA256 = "92f6b9dc7ba2396ecd5d082cd0ce33cc6f1b64cfa3d9d91200132d29cbdb4eaa"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str = "camp_003"):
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
        # Migration 010 (change `phase-9b-candidate-optimization`)
        # requires a same-candidate passed=1 optimization_results row
        # BEFORE this UPDATE, and that row's own INSERT-origin trigger
        # requires the candidate to already be BACKTESTED or OPTIMIZED
        # at insert time.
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


class TestMigration003Additivity:
    """Migration 003 is additive: user_version reaches (at least) 3,
    migrations 001/002 remain byte-identical, downgrade still rejected.

    NOTE (change `phase-5-monte-carlo-robustness`, PR2): these
    assertions were loosened from exact-equality against `3` to
    `>= 3`/prefix checks when migration 004 was appended on top of this
    one -- migration 003 itself is untouched; only this test file's
    "is 003 the LATEST migration" assumption, true when this file was
    written, needed updating to stay true as an additive migration."""

    def test_fresh_connect_reaches_at_least_version_3(self, conn: sqlite3.Connection) -> None:
        assert schema.current_version(conn) >= 3
        assert schema.latest_version() >= 3

    def test_migration_001_and_002_sql_are_byte_identical_to_golden(self) -> None:
        assert _sha256(schema._MIGRATION_001_INITIAL_SCHEMA) == _MIGRATION_001_GOLDEN_SHA256
        assert _sha256(schema._MIGRATION_002_CAMPAIGNS) == _MIGRATION_002_GOLDEN_SHA256

    def test_migrations_tuple_starts_with_three_entries_in_order(self) -> None:
        versions = [version for version, _ in schema.MIGRATIONS]
        assert versions[:3] == [1, 2, 3]

    def test_migration_003_does_not_drop_or_alter_existing_tables(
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

    def test_downgrade_below_version_3_still_rejected(self, conn: sqlite3.Connection) -> None:
        version_before = schema.current_version(conn)
        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=2)
        assert schema.current_version(conn) == version_before

    def test_migration_003_applies_on_top_of_existing_version_2_database(
        self, tmp_path: Path
    ) -> None:
        db_path = tmp_path / "migration_003_upgrade.sqlite3"
        conn = sqlite3.connect(db_path)
        conn.executescript(schema._MIGRATION_001_INITIAL_SCHEMA)
        conn.execute("PRAGMA user_version = 1")
        conn.executescript(schema._MIGRATION_002_CAMPAIGNS)
        conn.execute("PRAGMA user_version = 2")
        conn.commit()

        # Isolate migration 003's own applicability: target it explicitly
        # rather than the codebase's current latest version (which, after
        # `phase-5-monte-carlo-robustness` PR2, is 4).
        result = schema.apply_migrations(conn, target_version=3)

        assert result == 3
        assert schema.current_version(conn) == 3


class TestOOSInsertOwnershipTrigger:
    """The folded-in JD residual #1: a raw INSERT into `oos_results`
    naming a candidate that does not belong to the referenced campaign,
    or is not OPTIMIZED, is rejected by the migration-003 trigger --
    closing the raw 2-statement fabrication bypass."""

    def test_raw_insert_for_foreign_candidate_is_rejected(self, conn: sqlite3.Connection) -> None:
        """Candidate belongs to a DIFFERENT campaign than the one named
        in the oos_results row -- the trigger must reject it even though
        the candidate IS OPTIMIZED (just for the wrong campaign)."""
        campaign_a = _make_campaign(conn, campaign_id="camp_a")
        campaign_b = _make_campaign(conn, campaign_id="camp_b")
        candidate_b = _make_candidate_at_state(
            conn, campaign_b.id, candidate_id="cand_b", state="OPTIMIZED"
        )

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO oos_results "
                "(campaign_id, candidate_id, backtest_id, passed, metrics_json, "
                "recorded_at_utc) VALUES (?, ?, NULL, 1, '{}', '2022-01-01T00:00:00Z')",
                (campaign_a.id, candidate_b.id),
            )

        count = conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0]
        assert count == 0

    def test_raw_insert_for_non_optimized_candidate_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        """Candidate belongs to the RIGHT campaign but is not OPTIMIZED
        (e.g. still BACKTESTED) -- the trigger must reject it too."""
        campaign = _make_campaign(conn, campaign_id="camp_not_optimized")
        candidate = _make_candidate_at_state(
            conn, campaign.id, candidate_id="cand_not_optimized", state="BACKTESTED"
        )

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO oos_results "
                "(campaign_id, candidate_id, backtest_id, passed, metrics_json, "
                "recorded_at_utc) VALUES (?, ?, NULL, 1, '{}', '2022-01-01T00:00:00Z')",
                (campaign.id, candidate.id),
            )

        count = conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0]
        assert count == 0

    def test_raw_insert_for_owned_optimized_candidate_succeeds(
        self, conn: sqlite3.Connection
    ) -> None:
        """Positive control: the exact same statement succeeds when the
        candidate genuinely belongs to the campaign and is OPTIMIZED --
        proves the trigger targets the fabrication case specifically,
        not every raw insert."""
        campaign = _make_campaign(conn, campaign_id="camp_legit_raw")
        candidate = _make_candidate_at_state(
            conn, campaign.id, candidate_id="cand_legit_raw", state="OPTIMIZED"
        )

        conn.execute(
            "INSERT INTO oos_results "
            "(campaign_id, candidate_id, backtest_id, passed, metrics_json, "
            "recorded_at_utc) VALUES (?, ?, NULL, 1, '{}', '2022-01-01T00:00:00Z')",
            (campaign.id, candidate.id),
        )
        conn.commit()

        count = conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0]
        assert count == 1
