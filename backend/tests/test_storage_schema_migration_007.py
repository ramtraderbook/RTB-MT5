"""Tests for migration 007 (`rtb.storage.schema`, change
`phase-6-approved-package-freezing`, PR2) -- the additive
`approved_packages` write-once table, write-once hardening on
`monte_carlo_results`/`walk_forward_results`/`sensitivity_results`, THE
LOAD-BEARING STRUCTURAL LOCK (`candidates_approved_for_demo_requires_
package`), and `rtb.storage.campaigns.ApprovedPackageRepository`.

Mandatory RED tests: written before migration 007 was appended to
`schema.MIGRATIONS` and `ApprovedPackageRepository` existed in
`campaigns.py`. Mirrors `test_storage_schema_migration_006.py`'s
structure exactly: golden hash-pinned migrations 001-006 (proving
migration 007 never mutates any prior migration script), `user_version`
reaches 7, tables/triggers created, downgrade below 7 still rejected.

Migration 007's OWN SQL text is also golden hash-pinned
(`_MIGRATION_007_GOLDEN_SHA256`).
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from rtb.storage import db, schema
from rtb.storage.campaigns import (
    ApprovedPackageRepository,
    CampaignRepository,
    CandidateRepository,
    MonteCarloResultRepository,
    SensitivityResultRepository,
    WalkForwardResultRepository,
)
from rtb.storage.errors import SchemaDowngradeError

_LIMITS = {
    "max_candidates": 10,
    "max_generations": 5,
    "max_optimization_passes": 3,
    "max_campaign_runtime_seconds": 3600,
    "max_parameter_count": 20,
    "max_strategy_complexity_score": 100.0,
}

# Golden hashes of migrations 001-006's SQL text -- the SAME golden
# values pinned by `test_storage_schema_migration_006.py`, captured from
# `schema.py` BEFORE this change (Phase 6) touched the file at all --
# proves migration 007 is purely additive and never mutates any prior
# migration script.
_MIGRATION_001_GOLDEN_SHA256 = "cc15877d44f2930ff66fee128a55f5adff130ffdf23a178746fe3ff051e38a5c"
_MIGRATION_002_GOLDEN_SHA256 = "92f6b9dc7ba2396ecd5d082cd0ce33cc6f1b64cfa3d9d91200132d29cbdb4eaa"
_MIGRATION_003_GOLDEN_SHA256 = "8bd6c136f56f07d48c76188116c8556cff7671c086211362f8b502dac6f1e932"
_MIGRATION_004_GOLDEN_SHA256 = "ed142bf1dc7ba34af6b646f8801a2252a1fe7f640a74f0699bb3894153101b89"
_MIGRATION_005_GOLDEN_SHA256 = "10b5d94b6082a987719f06e542bbc80945e11a1228e853c63450c11eae509eb0"
_MIGRATION_006_GOLDEN_SHA256 = "a5212cf8aa494325e628c0b93c47a4e5c37661cae33cb9be736b4dd70bd71aa2"

# Golden hash of migration 007's OWN SQL text. Re-pinned by Judgment Day
# round-2 Fix 1: the `approved_packages_insert_requires_full_evidence`
# RAISE() message was collapsed from a `||`-concatenated expression into
# a single string literal (SQLite < 3.47 compatibility -- see the module
# docstring and the comment above `_MIGRATION_007_APPROVED_PACKAGES`).
_MIGRATION_007_GOLDEN_SHA256 = "07b8296533a4ed57a28e5062975914f2d410fd39a32702ffc7e5fa1ba2e1a37f"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str = "camp_007"):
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


def _optimize(conn: sqlite3.Connection, candidate_row_id: int) -> None:
    # Migration 010 (change `phase-9b-candidate-optimization`) requires a
    # same-candidate passed=1 optimization_results row before this UPDATE,
    # and that row's own INSERT-origin trigger requires the candidate to
    # already be BACKTESTED or OPTIMIZED at insert time. Guarded by a
    # version check -- this helper is also used against `_connect_v7()`
    # connections (below), pinned BEFORE migration 010 ever applies,
    # where the `optimization_results` table does not exist at all.
    if schema.current_version(conn) >= 10:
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
    conn.commit()


def _insert_raw_oos_result(
    conn: sqlite3.Connection, *, campaign_id: int, candidate_id: int, passed: int = 1
) -> None:
    conn.execute(
        "INSERT INTO oos_results (campaign_id, candidate_id, backtest_id, passed, "
        "metrics_json, recorded_at_utc) VALUES (?, ?, NULL, ?, '{}', '2020-01-01T00:00:00Z')",
        (campaign_id, candidate_id, passed),
    )
    conn.commit()


def _stage_candidate_to_out_of_sample_passed(
    conn: sqlite3.Connection, campaign_row_id: int, *, candidate_id: str
):
    """Correctly-staged raw staircase, first rung (change
    `state-machine-structural-hardening`): a fresh candidate advanced to
    `OUT_OF_SAMPLE_PASSED`, its `passed=1` `oos_results` row inserted
    BEFORE the candidate UPDATE, mirroring `record_oos_result()`'s own
    insert-before-update ordering."""
    candidate = _make_candidate(conn, campaign_row_id, candidate_id=candidate_id)
    _optimize(conn, candidate.id)
    _insert_raw_oos_result(conn, campaign_id=campaign_row_id, candidate_id=candidate.id, passed=1)
    conn.execute(
        "UPDATE candidates SET state = 'OUT_OF_SAMPLE_PASSED' WHERE id = ?", (candidate.id,)
    )
    conn.commit()
    return CandidateRepository(conn).get(candidate_id)


def _stage_candidate_to_walk_forward_passed(
    conn: sqlite3.Connection, campaign_row_id: int, *, candidate_id: str
):
    """Correctly-staged raw staircase, second rung."""
    candidate = _stage_candidate_to_out_of_sample_passed(
        conn, campaign_row_id, candidate_id=candidate_id
    )
    WalkForwardResultRepository(conn).insert(
        candidate_id=candidate.id,
        fold_windows_json="[]",
        fold_metrics_json="[]",
        profitable_fold_fraction=1.0,
        max_fold_profit_share=0.2,
        passed=True,
        recorded_at_utc="2020-01-01T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET state = 'WALK_FORWARD_PASSED' WHERE id = ?", (candidate.id,)
    )
    conn.commit()
    return CandidateRepository(conn).get(candidate_id)


def _stage_candidate_to_sensitivity_passed(
    conn: sqlite3.Connection, campaign_row_id: int, *, candidate_id: str
):
    """Correctly-staged raw staircase, third rung."""
    candidate = _stage_candidate_to_walk_forward_passed(
        conn, campaign_row_id, candidate_id=candidate_id
    )
    SensitivityResultRepository(conn).insert(
        candidate_id=candidate.id,
        base_params_json="{}",
        grid_points_json="[]",
        grid_metrics_json="[]",
        robust_point_fraction=1.0,
        baseline_net_profit=10.0,
        evaluation_from_utc="2020-01-01",
        evaluation_to_utc="2020-05-31",
        passed=True,
        recorded_at_utc="2020-01-01T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET state = 'SENSITIVITY_PASSED' WHERE id = ?", (candidate.id,)
    )
    conn.commit()
    return CandidateRepository(conn).get(candidate_id)


def _make_candidate_at_monte_carlo_passed(
    conn: sqlite3.Connection, campaign_row_id: int, *, candidate_id: str
):
    """Correctly-staged raw staircase, FINAL rung (change
    `state-machine-structural-hardening`): a fresh candidate advanced
    ALL THE WAY to `MONTE_CARLO_PASSED`, one rung at a time, each rung's
    own `passed=1` evidence row inserted BEFORE the candidate UPDATE
    that rung's migration-008 evidence-required trigger checks for.
    `_seed_all_evidence()`'s three inserts -- which used to run AFTER a
    raw jump straight to `MONTE_CARLO_PASSED` with only `oos_results`
    seeded -- are folded in HERE now: that raw-jump-then-backfill shape
    is no longer constructible once migration 008 exists (its own
    INSERT-origin triggers require the candidate to already be in each
    table's own prior state at insert time)."""
    candidate = _stage_candidate_to_sensitivity_passed(
        conn, campaign_row_id, candidate_id=candidate_id
    )
    MonteCarloResultRepository(conn).insert(
        candidate_id=candidate.id,
        passed=True,
        real_max_drawdown=10.0,
        result_json="{}",
        recorded_at_utc="2020-01-01T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET state = 'MONTE_CARLO_PASSED' WHERE id = ?", (candidate.id,)
    )
    conn.commit()
    return CandidateRepository(conn).get(candidate_id)


def _make_candidate_at_monte_carlo_passed_oos_only(
    conn: sqlite3.Connection, campaign_row_id: int, *, candidate_id: str
):
    """The ORIGINAL (pre-migration-008) shape of
    `_make_candidate_at_monte_carlo_passed()`, kept VERBATIM: force-
    construct a candidate directly AT `MONTE_CARLO_PASSED` with only a
    `passed=1` `oos_results` row -- no walk-forward/sensitivity/
    Monte-Carlo evidence. Used EXCLUSIVELY against a `_connect_v7()`
    connection (change `state-machine-structural-hardening`) by
    `TestApprovedPackagesInsertRequiresFullEvidence.
    test_raw_insert_missing_one_evidence_row_is_refused`: migration
    008's INSERT-origin/evidence-required triggers refuse this exact raw
    jump at v8."""
    candidate = _make_candidate(conn, campaign_row_id, candidate_id=candidate_id)
    _optimize(conn, candidate.id)
    _insert_raw_oos_result(conn, campaign_id=campaign_row_id, candidate_id=candidate.id, passed=1)
    conn.execute(
        "UPDATE candidates SET state = 'MONTE_CARLO_PASSED' WHERE id = ?", (candidate.id,)
    )
    conn.commit()
    return CandidateRepository(conn).get(candidate_id)


def _connect_v7() -> sqlite3.Connection:
    """A connection pinned at migration 007, NEVER advanced to migration
    008 (change `state-machine-structural-hardening`). Used exclusively
    by `TestApprovedPackagesInsertRequiresFullEvidence.
    test_raw_insert_missing_one_evidence_row_is_refused`: that test's
    precondition (a candidate holding SOME but not ALL of the three
    non-OOS evidence rows, in an arbitrary combination) is
    UNCONSTRUCTIBLE at v8 -- migration 008's own chain-ordering triggers
    make it impossible to hold `sensitivity_results` without
    `walk_forward_results` already present, for instance. Mirrors
    `db.connect()`'s own pragma setup exactly (see that function's
    docstring)."""
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA recursive_triggers = ON")
    schema.apply_migrations(conn, target_version=7)
    return conn


def _valid_hex(prefix: str = "a") -> str:
    return (prefix * 64)[:64]


class TestMigration007Additivity:
    """Migration 007 is additive: user_version reaches (at least) 7,
    migrations 001-006 remain byte-identical, downgrade still rejected.

    NOTE (change `state-machine-structural-hardening`): the exact-
    equality (`== 7`) and un-pinned `apply_migrations(conn)` (implicitly
    targeting `latest_version()`) assertions this class originally had
    were tied to migration 007 being the newest migration at the time.
    Migration 008 (this change) is now additive on top of it, so these
    assertions are widened to `>=`/explicit `target_version=7` — mirrors
    the SAME forward-compatible pattern
    `test_storage_schema_migration_004/005/006.py` already used for
    exactly this reason. This does not touch migration 007's own SQL
    text (still golden-hash-pinned below) or its behavior."""

    def test_fresh_connect_reaches_at_least_version_7(self, conn: sqlite3.Connection) -> None:
        assert schema.current_version(conn) >= 7
        assert schema.latest_version() >= 7

    def test_migrations_001_through_006_sql_are_byte_identical_to_golden(self) -> None:
        assert _sha256(schema._MIGRATION_001_INITIAL_SCHEMA) == _MIGRATION_001_GOLDEN_SHA256
        assert _sha256(schema._MIGRATION_002_CAMPAIGNS) == _MIGRATION_002_GOLDEN_SHA256
        assert (
            _sha256(schema._MIGRATION_003_OOS_INSERT_OWNERSHIP_GUARD)
            == _MIGRATION_003_GOLDEN_SHA256
        )
        assert (
            _sha256(schema._MIGRATION_004_MONTE_CARLO_RESULTS) == _MIGRATION_004_GOLDEN_SHA256
        )
        assert (
            _sha256(schema._MIGRATION_005_WALK_FORWARD_RESULTS) == _MIGRATION_005_GOLDEN_SHA256
        )
        assert (
            _sha256(schema._MIGRATION_006_SENSITIVITY_RESULTS) == _MIGRATION_006_GOLDEN_SHA256
        )

    def test_migration_007_sql_is_byte_identical_to_golden(self) -> None:
        assert (
            _sha256(schema._MIGRATION_007_APPROVED_PACKAGES) == _MIGRATION_007_GOLDEN_SHA256
        )

    def test_migrations_tuple_starts_with_seven_entries_in_order(self) -> None:
        versions = [version for version, _ in schema.MIGRATIONS]
        assert versions[:7] == [1, 2, 3, 4, 5, 6, 7]

    def test_migration_007_does_not_drop_or_alter_existing_tables(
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
            "monte_carlo_results",
            "walk_forward_results",
            "sensitivity_results",
            "approved_packages",
        }

    def test_downgrade_below_version_7_still_rejected(self, conn: sqlite3.Connection) -> None:
        version_before = schema.current_version(conn)
        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=6)
        assert schema.current_version(conn) == version_before

    def test_migration_007_applies_on_top_of_existing_version_6_database(
        self, tmp_path: Path
    ) -> None:
        db_path = tmp_path / "migration_007_upgrade.sqlite3"
        conn = sqlite3.connect(db_path)
        conn.executescript(schema._MIGRATION_001_INITIAL_SCHEMA)
        conn.execute("PRAGMA user_version = 1")
        conn.executescript(schema._MIGRATION_002_CAMPAIGNS)
        conn.execute("PRAGMA user_version = 2")
        conn.executescript(schema._MIGRATION_003_OOS_INSERT_OWNERSHIP_GUARD)
        conn.execute("PRAGMA user_version = 3")
        conn.executescript(schema._MIGRATION_004_MONTE_CARLO_RESULTS)
        conn.execute("PRAGMA user_version = 4")
        conn.executescript(schema._MIGRATION_005_WALK_FORWARD_RESULTS)
        conn.execute("PRAGMA user_version = 5")
        conn.executescript(schema._MIGRATION_006_SENSITIVITY_RESULTS)
        conn.execute("PRAGMA user_version = 6")
        conn.commit()

        result = schema.apply_migrations(conn, target_version=7)

        assert result == 7
        assert schema.current_version(conn) == 7


class TestApprovedPackagesSchema:
    """Structural shape of the new table -- STRICT, `candidate_id`
    UNIQUE + FK."""

    def test_approved_packages_is_strict_table(self, conn: sqlite3.Connection) -> None:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='approved_packages'"
        ).fetchone()
        assert row is not None
        assert "STRICT" in row[0]

    def test_full_trigger_set_across_all_seven_migrations_is_present(
        self, conn: sqlite3.Connection
    ) -> None:
        """Asserts the FULL trigger set created by migrations 001-007 is
        present -- not just the oos_results/transition_log triggers the
        old name implied, but every migration-002/003 candidate/oos/
        transition_log trigger AND every migration-007 approved_packages/
        evidence-table/candidates-lock trigger, including the Judgment
        Day insert-side evidence guard
        (`approved_packages_insert_requires_full_evidence`)."""
        triggers = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'"
            ).fetchall()
        }
        assert {
            "oos_results_no_update",
            "oos_results_no_delete",
            "oos_results_one_per_campaign",
            "candidates_no_insert_after_campaign_oos",
            "candidates_insert_must_be_initial_state",
            "candidates_oos_passed_requires_passed_result",
            "candidates_freeze_after_campaign_oos",
            "candidates_no_regression_after_own_oos",
            "transition_log_no_update",
            "transition_log_no_delete",
            "oos_results_insert_requires_owned_optimized_candidate",
            "approved_packages_no_update",
            "approved_packages_no_delete",
            "approved_packages_one_per_candidate",
            "approved_packages_insert_requires_full_evidence",
            "monte_carlo_results_no_update",
            "monte_carlo_results_no_delete",
            "walk_forward_results_no_update",
            "walk_forward_results_no_delete",
            "sensitivity_results_no_update",
            "sensitivity_results_no_delete",
            "candidates_approved_for_demo_requires_package",
        } <= triggers


class TestApprovedPackagesWriteOnce:
    """Task 6.2: direct UPDATE blocked, direct DELETE blocked, second
    INSERT for the same candidate blocked."""

    def _seed_package(self, conn: sqlite3.Connection, *, candidate_id: str) -> None:
        campaign = _make_campaign(conn, campaign_id=f"camp_wo_{candidate_id}")
        candidate = _make_candidate_at_monte_carlo_passed(
            conn, campaign.id, candidate_id=candidate_id
        )
        # Satisfy the insert-side evidence guard (Judgment Day Fix 1)
        # before the package insert, and the structural lock: insert the
        # package BEFORE the candidate UPDATE to APPROVED_FOR_DEMO.
        ApprovedPackageRepository(conn).insert(
            candidate_id=candidate.id,
            manifest_json="{}",
            code_sha256=_valid_hex(),
            package_sha256=_valid_hex("b"),
            recorded_at_utc="2020-01-01T00:00:00Z",
        )
        conn.execute(
            "UPDATE candidates SET state = 'APPROVED_FOR_DEMO' WHERE id = ?", (candidate.id,)
        )
        conn.commit()
        self.candidate_id = candidate.id

    def test_direct_update_blocked(self, conn: sqlite3.Connection) -> None:
        self._seed_package(conn, candidate_id="cand_wo_update")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE approved_packages SET code_sha256 = ? WHERE candidate_id = ?",
                (_valid_hex("c"), self.candidate_id),
            )

    def test_direct_delete_blocked(self, conn: sqlite3.Connection) -> None:
        self._seed_package(conn, candidate_id="cand_wo_delete")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "DELETE FROM approved_packages WHERE candidate_id = ?", (self.candidate_id,)
            )

    def test_second_insert_for_same_candidate_rejected(self, conn: sqlite3.Connection) -> None:
        self._seed_package(conn, candidate_id="cand_wo_second_insert")
        with pytest.raises(sqlite3.IntegrityError):
            ApprovedPackageRepository(conn).insert(
                candidate_id=self.candidate_id,
                manifest_json="{}",
                code_sha256=_valid_hex("d"),
                package_sha256=_valid_hex("e"),
                recorded_at_utc="2020-01-02T00:00:00Z",
            )


class TestStructuralLock:
    """THE LOAD-BEARING STRUCTURAL LOCK: a raw UPDATE candidates SET
    state='APPROVED_FOR_DEMO' with a passing oos_results row but NO
    approved_packages row is refused; the freeze gate's insert-then-
    update ordering satisfies it."""

    def test_raw_update_to_approved_for_demo_without_package_is_refused(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_lock_refused")
        candidate = _make_candidate_at_monte_carlo_passed(
            conn, campaign.id, candidate_id="cand_lock_refused"
        )

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET state = 'APPROVED_FOR_DEMO' WHERE id = ?",
                (candidate.id,),
            )

        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == "MONTE_CARLO_PASSED"

    def test_insert_then_update_ordering_satisfies_the_lock(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_lock_satisfied")
        candidate = _make_candidate_at_monte_carlo_passed(
            conn, campaign.id, candidate_id="cand_lock_satisfied"
        )

        ApprovedPackageRepository(conn).insert(
            candidate_id=candidate.id,
            manifest_json="{}",
            code_sha256=_valid_hex(),
            package_sha256=_valid_hex("b"),
            recorded_at_utc="2020-01-01T00:00:00Z",
        )
        conn.execute(
            "UPDATE candidates SET state = 'APPROVED_FOR_DEMO' WHERE id = ?", (candidate.id,)
        )
        conn.commit()

        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == "APPROVED_FOR_DEMO"

    def test_two_statement_raw_bypass_to_approved_for_demo_is_closed_end_to_end(
        self,
    ) -> None:
        """Judgment Day Fix 1, proven end-to-end: the raw 2-statement
        bypass this fix closes -- INSERT a bogus `approved_packages` row
        for a candidate that only has a passing `oos_results` row (no
        walk-forward/sensitivity/Monte-Carlo evidence), then UPDATE that
        candidate's state to `APPROVED_FOR_DEMO` -- is refused at the
        FIRST statement, before the UPDATE is ever attempted. This
        supersedes the pre-Fix-1 `TestStructuralLock` coverage that
        exercised only the candidates-side UPDATE lock in isolation
        (`test_raw_update_to_approved_for_demo_without_package_is_refused`
        above): with the INSERT-side guard in place, a candidate can
        never legally acquire an `approved_packages` row without its full
        evidence chain in the first place, so the migration-002 OOS-lock
        UPDATE trigger can no longer be exercised via this bypass shape
        at all -- it is unreachable, not merely redundant.

        Change `state-machine-structural-hardening`: this precondition
        (a candidate holding ONLY the `oos_results` row, at
        `MONTE_CARLO_PASSED`) is itself UNCONSTRUCTIBLE at v8 -- migration
        008's own evidence-required UPDATE trigger would refuse the raw
        jump to `MONTE_CARLO_PASSED` before this test even gets to
        exercise the INSERT-side guard under test. Uses `_connect_v7()`
        (migration 008 never applied) and the verbatim OOS-only
        constructor instead of the module-level `conn` fixture."""
        conn = _connect_v7()
        campaign = _make_campaign(conn, campaign_id="camp_lock_oos_still_fires")
        candidate = _make_candidate_at_monte_carlo_passed_oos_only(
            conn, campaign.id, candidate_id="cand_lock_oos_still_fires"
        )
        # Only the OOS row exists (from the MONTE_CARLO_PASSED
        # force-construction helper) -- walk-forward/sensitivity/
        # Monte-Carlo evidence is deliberately NOT seeded.

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO approved_packages (candidate_id, manifest_json, code_sha256, "
                "package_sha256, recorded_at_utc) VALUES (?, ?, ?, ?, ?)",
                (candidate.id, "{}", _valid_hex(), _valid_hex("b"), "2020-01-01T00:00:00Z"),
            )

        assert ApprovedPackageRepository(conn).get(candidate.id) is None
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET state = 'APPROVED_FOR_DEMO' WHERE id = ?",
                (candidate.id,),
            )
        row = conn.execute(
            "SELECT state FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()
        assert row[0] == "MONTE_CARLO_PASSED"


class TestApprovedPackagesInsertRequiresFullEvidence:
    """Judgment Day Fix 1: `approved_packages_insert_requires_full_
    evidence` refuses a raw INSERT unless a passed=1 `oos_results` row
    bound to the candidate AND its campaign, a passed=1
    `walk_forward_results` row, a passed=1 `sensitivity_results` row,
    and a passed=1 `monte_carlo_results` row all already exist for the
    inserted `candidate_id`."""

    def test_raw_insert_without_any_evidence_is_refused(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_insert_no_evidence")
        candidate = _make_candidate(
            conn, campaign.id, candidate_id="cand_insert_no_evidence"
        )
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO approved_packages (candidate_id, manifest_json, code_sha256, "
                "package_sha256, recorded_at_utc) VALUES (?, ?, ?, ?, ?)",
                (candidate.id, "{}", _valid_hex(), _valid_hex("b"), "2020-01-01T00:00:00Z"),
            )
        assert ApprovedPackageRepository(conn).get(candidate.id) is None

    @pytest.mark.parametrize("missing", ["walk_forward", "sensitivity", "monte_carlo"])
    def test_raw_insert_missing_one_evidence_row_is_refused(
        self, missing: str
    ) -> None:
        """Change `state-machine-structural-hardening`: this
        precondition (a candidate holding SOME but not ALL of the three
        non-OOS evidence rows) is UNCONSTRUCTIBLE at v8 -- migration
        008's own chain-ordering triggers refuse, e.g., a
        `sensitivity_results` insert while `walk_forward_results` is
        absent. Uses `_connect_v7()` (migration 008 never applied)
        instead of the module-level `conn` fixture, mirroring
        `TestApprovedPackagesInsertRequiresFullEvidence` in
        `test_approval_gate.py`'s own v7-pinning of this exact test
        shape."""
        conn = _connect_v7()
        campaign = _make_campaign(conn, campaign_id=f"camp_insert_missing_{missing}")
        candidate = _make_candidate_at_monte_carlo_passed_oos_only(
            conn, campaign.id, candidate_id=f"cand_insert_missing_{missing}"
        )
        if missing != "walk_forward":
            WalkForwardResultRepository(conn).insert(
                candidate_id=candidate.id,
                fold_windows_json="[]",
                fold_metrics_json="[]",
                profitable_fold_fraction=1.0,
                max_fold_profit_share=0.2,
                passed=True,
                recorded_at_utc="2020-01-01T00:00:00Z",
            )
        if missing != "sensitivity":
            SensitivityResultRepository(conn).insert(
                candidate_id=candidate.id,
                base_params_json="{}",
                grid_points_json="[]",
                grid_metrics_json="[]",
                robust_point_fraction=1.0,
                baseline_net_profit=10.0,
                evaluation_from_utc="2020-01-01",
                evaluation_to_utc="2020-05-31",
                passed=True,
                recorded_at_utc="2020-01-01T00:00:00Z",
            )
        if missing != "monte_carlo":
            MonteCarloResultRepository(conn).insert(
                candidate_id=candidate.id,
                passed=True,
                real_max_drawdown=10.0,
                result_json="{}",
                recorded_at_utc="2020-01-01T00:00:00Z",
            )

        with pytest.raises(sqlite3.IntegrityError):
            ApprovedPackageRepository(conn).insert(
                candidate_id=candidate.id,
                manifest_json="{}",
                code_sha256=_valid_hex(),
                package_sha256=_valid_hex("b"),
                recorded_at_utc="2020-01-01T00:00:00Z",
            )
        assert ApprovedPackageRepository(conn).get(candidate.id) is None

    def test_raw_insert_with_full_evidence_succeeds(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_insert_full_evidence")
        candidate = _make_candidate_at_monte_carlo_passed(
            conn, campaign.id, candidate_id="cand_insert_full_evidence"
        )

        inserted = ApprovedPackageRepository(conn).insert(
            candidate_id=candidate.id,
            manifest_json="{}",
            code_sha256=_valid_hex(),
            package_sha256=_valid_hex("b"),
            recorded_at_utc="2020-01-01T00:00:00Z",
        )
        assert ApprovedPackageRepository(conn).get(candidate.id) == inserted


class TestEvidenceTablesWriteOnceHardening:
    """Task 6.6: `monte_carlo_results`/`walk_forward_results`/
    `sensitivity_results` reject direct UPDATE/DELETE."""

    def test_monte_carlo_results_rejects_update_and_delete(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_evidence_mc")
        candidate = _stage_candidate_to_sensitivity_passed(
            conn, campaign.id, candidate_id="cand_evidence_mc"
        )
        MonteCarloResultRepository(conn).insert(
            candidate_id=candidate.id,
            passed=True,
            real_max_drawdown=10.0,
            result_json="{}",
            recorded_at_utc="2020-01-01T00:00:00Z",
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE monte_carlo_results SET passed = 0 WHERE candidate_id = ?",
                (candidate.id,),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "DELETE FROM monte_carlo_results WHERE candidate_id = ?", (candidate.id,)
            )

    def test_walk_forward_results_rejects_update_and_delete(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_evidence_wf")
        candidate = _stage_candidate_to_out_of_sample_passed(
            conn, campaign.id, candidate_id="cand_evidence_wf"
        )
        WalkForwardResultRepository(conn).insert(
            candidate_id=candidate.id,
            fold_windows_json="[]",
            fold_metrics_json="[]",
            profitable_fold_fraction=1.0,
            max_fold_profit_share=0.2,
            passed=True,
            recorded_at_utc="2020-01-01T00:00:00Z",
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE walk_forward_results SET passed = 0 WHERE candidate_id = ?",
                (candidate.id,),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "DELETE FROM walk_forward_results WHERE candidate_id = ?", (candidate.id,)
            )

    def test_sensitivity_results_rejects_update_and_delete(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_evidence_sens")
        candidate = _stage_candidate_to_walk_forward_passed(
            conn, campaign.id, candidate_id="cand_evidence_sens"
        )
        SensitivityResultRepository(conn).insert(
            candidate_id=candidate.id,
            base_params_json="{}",
            grid_points_json="[]",
            grid_metrics_json="[]",
            robust_point_fraction=1.0,
            baseline_net_profit=10.0,
            evaluation_from_utc="2020-01-01",
            evaluation_to_utc="2020-05-31",
            passed=True,
            recorded_at_utc="2020-01-01T00:00:00Z",
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE sensitivity_results SET passed = 0 WHERE candidate_id = ?",
                (candidate.id,),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "DELETE FROM sensitivity_results WHERE candidate_id = ?", (candidate.id,)
            )


class TestApprovedPackageRepository:
    """Task 6.7: `insert()`/`get()` round-trip."""

    def test_insert_then_get_round_trips(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_007_repo")
        candidate = _make_candidate_at_monte_carlo_passed(
            conn, campaign.id, candidate_id="cand_007_repo"
        )

        inserted = ApprovedPackageRepository(conn).insert(
            candidate_id=candidate.id,
            manifest_json='{"manifest_version":1}',
            code_sha256=_valid_hex(),
            package_sha256=_valid_hex("b"),
            recorded_at_utc="2020-06-01T00:00:00Z",
        )

        fetched = ApprovedPackageRepository(conn).get(candidate.id)
        assert fetched is not None
        assert fetched.id == inserted.id
        assert fetched.candidate_id == candidate.id
        assert fetched.manifest_json == '{"manifest_version":1}'
        assert fetched.code_sha256 == _valid_hex()
        assert fetched.package_sha256 == _valid_hex("b")
        assert fetched.recorded_at_utc == "2020-06-01T00:00:00Z"

    def test_get_returns_none_when_no_package_recorded(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_007_none")
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_007_none")

        assert ApprovedPackageRepository(conn).get(candidate.id) is None


class TestApprovedPackagesOnePerCandidateEvenUnderReplace:
    """F2 regression: `approved_packages_one_per_candidate` (BEFORE
    INSERT) blocks an `INSERT OR REPLACE INTO approved_packages`
    targeting a candidate_id that ALREADY has a package row -- even on an
    attacker's own connection with `PRAGMA recursive_triggers = OFF`,
    where REPLACE's implicit DELETE half would NOT fire the migration-007
    `approved_packages_no_delete` BEFORE DELETE trigger. A BEFORE INSERT
    trigger fires on REPLACE's insert half regardless of that pragma, so
    its RAISE(ABORT) backs out the whole statement and the original,
    write-once package row is left byte-identical (mirrors
    `TestEvidenceTablesAreOnePerCandidateEvenUnderReplace` in
    `test_storage_schema_migration_008.py`). This test MUST fail if the
    `approved_packages_one_per_candidate` trigger were removed: without
    it, the REPLACE would silently delete-and-reinsert a forged row."""

    def test_insert_or_replace_existing_package_refused_with_recursive_triggers_off(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_replace_pkg")
        candidate = _make_candidate_at_monte_carlo_passed(
            conn, campaign.id, candidate_id="cand_replace_pkg"
        )
        # A legitimate, write-once package row (full evidence chain seeded
        # by the staircase above satisfies the insert-side evidence guard),
        # then drive the candidate to APPROVED_FOR_DEMO via the structural
        # lock's insert-before-update ordering.
        original = ApprovedPackageRepository(conn).insert(
            candidate_id=candidate.id,
            manifest_json='{"manifest_version":1}',
            code_sha256=_valid_hex(),
            package_sha256=_valid_hex("b"),
            recorded_at_utc="2020-06-01T00:00:00Z",
        )
        conn.execute(
            "UPDATE candidates SET state = 'APPROVED_FOR_DEMO' WHERE id = ?", (candidate.id,)
        )
        conn.commit()

        _PKG_COLUMNS = (
            "id, candidate_id, manifest_json, code_sha256, package_sha256, recorded_at_utc"
        )
        before = conn.execute(
            f"SELECT {_PKG_COLUMNS} FROM approved_packages WHERE candidate_id = ?",
            (candidate.id,),
        ).fetchone()

        # Attacker's own connection: recursive_triggers OFF, so REPLACE's
        # implicit DELETE would NOT fire approved_packages_no_delete.
        conn.execute("PRAGMA recursive_triggers = OFF")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT OR REPLACE INTO approved_packages (candidate_id, manifest_json, "
                "code_sha256, package_sha256, recorded_at_utc) VALUES (?, ?, ?, ?, ?)",
                (
                    candidate.id,
                    '{"forged":true}',
                    _valid_hex("c"),
                    _valid_hex("d"),
                    "2021-01-01T00:00:00Z",
                ),
            )
        conn.rollback()

        after = conn.execute(
            f"SELECT {_PKG_COLUMNS} FROM approved_packages WHERE candidate_id = ?",
            (candidate.id,),
        ).fetchone()
        assert after == before
        assert after[0] == original.id
        count = conn.execute(
            "SELECT COUNT(*) FROM approved_packages WHERE candidate_id = ?", (candidate.id,)
        ).fetchone()[0]
        assert count == 1
