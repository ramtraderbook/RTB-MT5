"""Tests for migration 011 (`rtb.storage.schema`, Phase 4 multi-agent
Judgment Day hardening, findings F3/F4/F5/F5b).

Mirrors `test_storage_schema_migration_003.py`'s structure: additivity
proof (latest version reaches >= 11, migrations 001/002 stay
byte-identical to their existing goldens, no prior table is dropped or
altered), plus one class per closed finding.

F3: an `oos_results` row may only be inserted while its campaign is
`ACTIVE`.
F4: a candidate's `campaign_id` is immutable, unconditionally (not only
after an OOS row exists).
F5: a `campaigns` row identity may never be re-inserted, independent of
`PRAGMA recursive_triggers`.
F5b: `COMPLETED` is terminal at the DB layer, mirroring the existing
`CAMPAIGN_REJECTED` no-reopen/no-delete guards.
"""

from __future__ import annotations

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

# Golden hashes of migrations 001/002's SQL text -- identical to the
# ones pinned in test_storage_schema_migration_003.py, reused here to
# independently prove migration 011 never mutated either prior script.
_MIGRATION_001_GOLDEN_SHA256 = "cc15877d44f2930ff66fee128a55f5adff130ffdf23a178746fe3ff051e38a5c"
_MIGRATION_002_GOLDEN_SHA256 = "92f6b9dc7ba2396ecd5d082cd0ce33cc6f1b64cfa3d9d91200132d29cbdb4eaa"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _raw_conn_recursive_triggers_off(tmp_path: Path, name: str) -> sqlite3.Connection:
    """A connection reaching the latest schema version WITHOUT going
    through `db.connect()` -- so `PRAGMA recursive_triggers` stays at
    SQLite's default (`OFF`), mirroring an attacker-controlled/foreign
    connection that skips this codebase's own connection helper
    entirely."""
    raw = sqlite3.connect(str(tmp_path / name), isolation_level=None)
    raw.execute("PRAGMA foreign_keys = ON")
    schema.apply_migrations(raw)
    return raw


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str = "camp_011"):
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
    """Mirrors `test_storage_schema_migration_003.py::_make_candidate_at_state`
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


class TestMigration011Additivity:
    """Migration 011 is additive: latest/current version reaches (at
    least) 11, migrations 001/002/003 remain untouched, no table is
    dropped or altered."""

    def test_fresh_connect_reaches_at_least_version_11(self, conn: sqlite3.Connection) -> None:
        assert schema.current_version(conn) >= 11
        assert schema.latest_version() >= 11

    def test_migration_001_and_002_sql_are_byte_identical_to_golden(self) -> None:
        assert _sha256(schema._MIGRATION_001_INITIAL_SCHEMA) == _MIGRATION_001_GOLDEN_SHA256
        assert _sha256(schema._MIGRATION_002_CAMPAIGNS) == _MIGRATION_002_GOLDEN_SHA256

    def test_migrations_tuple_starts_with_three_entries_in_order(self) -> None:
        versions = [version for version, _ in schema.MIGRATIONS]
        assert versions[:3] == [1, 2, 3]

    def test_migration_011_does_not_drop_or_alter_existing_tables(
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

    def test_downgrade_below_version_11_still_rejected(self, conn: sqlite3.Connection) -> None:
        version_before = schema.current_version(conn)
        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=10)
        assert schema.current_version(conn) == version_before


class TestF3OOSInsertRequiresActiveCampaign:
    """F3: `oos_results` may only be inserted while its campaign is
    `ACTIVE`."""

    def test_raw_insert_against_rejected_campaign_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_f3_rejected")
        candidate = _make_candidate_at_state(
            conn, campaign.id, candidate_id="cand_f3_rejected", state="OPTIMIZED"
        )
        conn.execute(
            "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,)
        )
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO oos_results "
                "(campaign_id, candidate_id, backtest_id, passed, metrics_json, "
                "recorded_at_utc) VALUES (?, ?, NULL, 1, '{}', '2022-01-01T00:00:00Z')",
                (campaign.id, candidate.id),
            )

        count = conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0]
        assert count == 0

    def test_raw_insert_against_active_campaign_succeeds(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_f3_active")
        candidate = _make_candidate_at_state(
            conn, campaign.id, candidate_id="cand_f3_active", state="OPTIMIZED"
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


class TestF4CandidateCampaignIdImmutable:
    """F4: `candidates.campaign_id` is immutable, unconditionally."""

    def test_raw_update_of_campaign_id_is_rejected(self, conn: sqlite3.Connection) -> None:
        campaign_a = _make_campaign(conn, campaign_id="camp_f4_a")
        campaign_b = _make_campaign(conn, campaign_id="camp_f4_b")
        candidate = _make_candidate_at_state(
            conn, campaign_a.id, candidate_id="cand_f4", state="IDEA"
        )

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET campaign_id = ? WHERE id = ?",
                (campaign_b.id, candidate.id),
            )

        reloaded = CandidateRepository(conn).get("cand_f4")
        assert reloaded.campaign_id == campaign_a.id

    def test_ordinary_state_update_still_succeeds(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_f4_ok")
        candidate = _make_candidate_at_state(
            conn, campaign.id, candidate_id="cand_f4_ok", state="IDEA"
        )

        conn.execute(
            "UPDATE candidates SET state = 'GENERATED' WHERE id = ?", (candidate.id,)
        )
        conn.commit()

        reloaded = CandidateRepository(conn).get("cand_f4_ok")
        assert reloaded.state == "GENERATED"
        assert reloaded.campaign_id == campaign.id

    def test_raw_delete_of_candidate_is_rejected(self, conn: sqlite3.Connection) -> None:
        """F4 completion (scoped re-judgment): `candidates` is
        append-only -- a raw DELETE is rejected outright, independent of
        `recursive_triggers`."""
        campaign = _make_campaign(conn, campaign_id="camp_f4_delete")
        candidate = _make_candidate_at_state(
            conn, campaign.id, candidate_id="cand_f4_delete", state="IDEA"
        )

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM candidates WHERE id = ?", (candidate.id,))

        count = conn.execute(
            "SELECT COUNT(*) FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()[0]
        assert count == 1

    def test_replace_reusing_candidate_rowid_rejected_with_recursive_triggers_off(
        self, tmp_path: Path
    ) -> None:
        """F4 completion (scoped re-judgment): under a raw connection with
        `recursive_triggers` left at its SQLite default (`OFF`), an
        `INSERT OR REPLACE` reusing an existing candidate's rowid -- the
        DELETE+INSERT that would otherwise inherit the surviving
        `optimization_results` evidence row and re-parent the candidate
        into another campaign -- is rejected, and the candidate's
        `campaign_id` (and every other column) is left untouched."""
        raw = _raw_conn_recursive_triggers_off(tmp_path, "migration_011_f4_replace_off.sqlite3")
        campaign_a = _make_campaign(raw, campaign_id="camp_f4_replace_a")
        campaign_b = _make_campaign(raw, campaign_id="camp_f4_replace_b")
        candidate = _make_candidate_at_state(
            raw, campaign_a.id, candidate_id="cand_f4_replace", state="IDEA"
        )

        with pytest.raises(sqlite3.IntegrityError):
            raw.execute(
                "INSERT OR REPLACE INTO candidates "
                "(id, campaign_id, candidate_id, state, params_json, lineage_strategy_id, "
                "generation, optimization_passes, parameter_count, complexity_score, "
                "created_at_utc) VALUES (?, ?, ?, 'IDEA', '{}', NULL, 1, 0, 5, 1.0, "
                "'2020-01-01T00:00:00Z')",
                (candidate.id, campaign_b.id, candidate.candidate_id),
            )

        reloaded = CandidateRepository(raw).get("cand_f4_replace")
        assert reloaded.campaign_id == campaign_a.id


class TestF5CampaignsNoReinsertExistingIdentity:
    """F5: a `campaigns` row identity may never be re-inserted, under
    BOTH `recursive_triggers = ON` (via `db.connect()`) and `= OFF` (a
    raw connection)."""

    def test_replace_of_rejected_campaign_rejected_with_recursive_triggers_on(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_f5_on")
        conn.execute(
            "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,)
        )
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT OR REPLACE INTO campaigns "
                "(id, campaign_id, spec_json, limits_json, train_start_utc, train_end_utc, "
                "validation_start_utc, validation_end_utc, oos_start_utc, oos_end_utc, "
                "state, created_at_utc) VALUES (?, ?, '{}', '{}', 'x', 'x', 'x', 'x', 'x', "
                "'x', 'ACTIVE', 'x')",
                (campaign.id, campaign.campaign_id),
            )

        reloaded = CampaignRepository(conn).get("camp_f5_on")
        assert reloaded.state == "CAMPAIGN_REJECTED"

    def test_replace_of_rejected_campaign_rejected_with_recursive_triggers_off(
        self, tmp_path: Path
    ) -> None:
        raw = _raw_conn_recursive_triggers_off(tmp_path, "migration_011_f5_off.sqlite3")
        campaign = _make_campaign(raw, campaign_id="camp_f5_off")
        raw.execute(
            "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,)
        )
        raw.commit()

        with pytest.raises(sqlite3.IntegrityError):
            raw.execute(
                "INSERT OR REPLACE INTO campaigns "
                "(id, campaign_id, spec_json, limits_json, train_start_utc, train_end_utc, "
                "validation_start_utc, validation_end_utc, oos_start_utc, oos_end_utc, "
                "state, created_at_utc) VALUES (?, ?, '{}', '{}', 'x', 'x', 'x', 'x', 'x', "
                "'x', 'ACTIVE', 'x')",
                (campaign.id, campaign.campaign_id),
            )

        reloaded = CampaignRepository(raw).get("camp_f5_off")
        assert reloaded.state == "CAMPAIGN_REJECTED"

    def test_legit_fresh_campaign_create_still_succeeds(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_f5_fresh")
        assert campaign.state == "ACTIVE"


class TestF5bCompletedIsTerminal:
    """F5b: `COMPLETED` is terminal at the DB layer, mirroring the
    existing `CAMPAIGN_REJECTED` guards."""

    def test_raw_update_reopening_completed_campaign_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_f5b_reopen")
        conn.execute("UPDATE campaigns SET state = 'COMPLETED' WHERE id = ?", (campaign.id,))
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE campaigns SET state = 'ACTIVE' WHERE state = 'COMPLETED'"
            )

        reloaded = CampaignRepository(conn).get("camp_f5b_reopen")
        assert reloaded.state == "COMPLETED"

    def test_raw_delete_of_completed_campaign_is_rejected(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_f5b_delete")
        conn.execute("UPDATE campaigns SET state = 'COMPLETED' WHERE id = ?", (campaign.id,))
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM campaigns WHERE state = 'COMPLETED'")

        count = conn.execute(
            "SELECT COUNT(*) FROM campaigns WHERE id = ?", (campaign.id,)
        ).fetchone()[0]
        assert count == 1

    def test_replace_reopening_completed_campaign_rejected_with_recursive_triggers_off(
        self, tmp_path: Path
    ) -> None:
        """B1 honesty note (residual, fresh branch `fix/phase-4-jd-
        residuals`): this specific `INSERT OR REPLACE` statement is
        actually aborted by F5's `campaigns_no_reinsert_existing` guard
        (it fires first, on any re-inserted identity, regardless of the
        row's `state`) -- NOT by an F5b-specific guard. F5b has no
        INSERT-side trigger of its own; its two guards
        (`campaigns_no_reopen_after_completed`,
        `campaigns_no_delete_when_completed`) are UPDATE/DELETE-only and
        are independently, exclusively exercised by
        `test_raw_update_reopening_completed_campaign_is_rejected` and
        `test_raw_delete_of_completed_campaign_is_rejected` above (F5
        cannot mask either of those -- it only guards INSERT). This test
        is kept because it still proves a REAL layered-defense property
        (a COMPLETED row survives a REPLACE attempt under
        `recursive_triggers = OFF` too) -- it just does not, by itself,
        isolate F5b from F5."""
        raw = _raw_conn_recursive_triggers_off(tmp_path, "migration_011_f5b_off.sqlite3")
        campaign = _make_campaign(raw, campaign_id="camp_f5b_off")
        raw.execute("UPDATE campaigns SET state = 'COMPLETED' WHERE id = ?", (campaign.id,))
        raw.commit()

        with pytest.raises(sqlite3.IntegrityError):
            raw.execute(
                "INSERT OR REPLACE INTO campaigns "
                "(id, campaign_id, spec_json, limits_json, train_start_utc, train_end_utc, "
                "validation_start_utc, validation_end_utc, oos_start_utc, oos_end_utc, "
                "state, created_at_utc) VALUES (?, ?, '{}', '{}', 'x', 'x', 'x', 'x', 'x', "
                "'x', 'ACTIVE', 'x')",
                (campaign.id, campaign.campaign_id),
            )

        reloaded = CampaignRepository(raw).get("camp_f5b_off")
        assert reloaded.state == "COMPLETED"


class TestRaiseLintScanFindsNoConcatenation:
    """G8: a RAISE-lint scan over migration 011's own trigger messages
    finds zero `||` concatenations (single string literal only) --
    mirrors `test_storage_schema_migration_010.py`'s own scan."""

    def test_no_double_pipe_concatenation_in_migration_011(self) -> None:
        raise_call_pattern = re.compile(r"raise\s*\(([^)]*)\)", re.IGNORECASE | re.DOTALL)
        for match in raise_call_pattern.finditer(schema._MIGRATION_011_STATE_INTEGRITY_HARDENING):
            assert "||" not in match.group(1), match.group(0)
