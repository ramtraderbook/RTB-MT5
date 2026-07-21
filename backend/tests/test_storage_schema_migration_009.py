"""Tests for migration 009 (`rtb.storage.schema`, change
`phase-7-audit-tooling`, Phase 7) -- the write-once `audit_results`
table persisting `rtb.audit.runner.run_audit()`'s on-demand demo/real
audit outcome.

Mirrors `test_storage_schema_migration_008.py`'s structure exactly:
golden hash-pinned migrations 001-008 (proving migration 009 never
mutates any prior migration script), `user_version` reaches 9, the new
table/triggers exist, downgrade below 9 still rejected, upgrade from a
version-8 database, write-once enforcement (UPDATE/DELETE refused), and
the migration-008 `INSERT OR REPLACE` lesson applied from the start
(one-per-hash BEFORE INSERT guard resists a bypass under
`PRAGMA recursive_triggers = OFF`).

Migration 009's OWN SQL text is also golden hash-pinned
(`_MIGRATION_009_GOLDEN_SHA256`).
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from rtb.campaign.approval_gate import freeze_approved_package
from rtb.campaign.limits import CampaignUsage
from rtb.storage import db, schema
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateRepository,
    MonteCarloResultRepository,
    SensitivityResultRepository,
    WalkForwardResultRepository,
)
from rtb.storage.errors import SchemaDowngradeError
from rtb.storage.repositories import StrategyRepository

_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}

_SAFE_USAGE = CampaignUsage(
    candidate_count=1,
    generation=1,
    optimization_passes=1,
    elapsed_runtime_seconds=1.0,
    parameter_count=1,
    complexity_score=1.0,
)

_VALID_CODE_SHA256 = "a" * 64

# Golden hashes of migrations 001-008's SQL text -- the SAME golden
# values pinned by `test_storage_schema_migration_008.py`, captured from
# `schema.py` BEFORE this change touched the file at all -- proves
# migration 009 is purely additive and never mutates any prior migration
# script.
_MIGRATION_001_GOLDEN_SHA256 = "cc15877d44f2930ff66fee128a55f5adff130ffdf23a178746fe3ff051e38a5c"
_MIGRATION_002_GOLDEN_SHA256 = "92f6b9dc7ba2396ecd5d082cd0ce33cc6f1b64cfa3d9d91200132d29cbdb4eaa"
_MIGRATION_003_GOLDEN_SHA256 = "8bd6c136f56f07d48c76188116c8556cff7671c086211362f8b502dac6f1e932"
_MIGRATION_004_GOLDEN_SHA256 = "ed142bf1dc7ba34af6b646f8801a2252a1fe7f640a74f0699bb3894153101b89"
_MIGRATION_005_GOLDEN_SHA256 = "10b5d94b6082a987719f06e542bbc80945e11a1228e853c63450c11eae509eb0"
_MIGRATION_006_GOLDEN_SHA256 = "a5212cf8aa494325e628c0b93c47a4e5c37661cae33cb9be736b4dd70bd71aa2"
_MIGRATION_007_GOLDEN_SHA256 = "07b8296533a4ed57a28e5062975914f2d410fd39a32702ffc7e5fa1ba2e1a37f"
_MIGRATION_008_GOLDEN_SHA256 = "2899807be0c707e0982e02a71234d6d949360277c25a304406e836a20c899fa8"

# Golden hash of migration 009's OWN SQL text. Updated (bugfix,
# `jd-fix-round-1`, FIX-2) when `audit_results_one_per_id` was added --
# see that trigger's own comment for why.
_MIGRATION_009_GOLDEN_SHA256 = "2c2b0788774dfc001a77efb0f1826dc8eced141534a5cea91f40a7f394ec5c0c"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_strategy(conn: sqlite3.Connection, *, strategy_id: str):
    return StrategyRepository(conn).register(
        strategy_id=strategy_id,
        version=1,
        magic_number=hash(strategy_id) % 100_000 + 500_000,
        symbol="EURUSD",
        timeframe="M15",
        created_at_utc="2020-01-01T00:00:00Z",
    )


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str):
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


def _make_approved_package(conn: sqlite3.Connection, *, suffix: str):
    """Build a fully evidence-complete candidate, stage it through to
    `MONTE_CARLO_PASSED`, and freeze it -- returns the resulting
    `ApprovedPackageRecord` (its `.id` is the FK `audit_results.
    approved_package_id` needs)."""
    strategy = _make_strategy(conn, strategy_id=f"strat_{suffix}")
    campaign = _make_campaign(conn, campaign_id=f"camp_{suffix}")
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign.id,
        candidate_id=f"cand_{suffix}",
        params_json="{}",
        generation=1,
        parameter_count=5,
        complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
        lineage_strategy_id=strategy.strategy_id,
    )
    conn.execute("UPDATE candidates SET state = 'BACKTESTED' WHERE id = ?", (candidate.id,))
    conn.execute(
        "INSERT INTO optimization_results (candidate_id, pass_number, base_params_json, "
        "grid_points_json, grid_metrics_json, scores_json, objective_name, best_index, "
        "best_params_json, best_score, evaluation_from_utc, evaluation_to_utc, passed, "
        "recorded_at_utc) VALUES (?, 1, '{}', '[]', '[]', '[]', "
        "'net_profit_over_max_drawdown', 0, '{}', 1.0, '2020-01-01', '2020-06-30', 1, "
        "'2020-01-01T00:00:00Z')",
        (candidate.id,),
    )
    conn.execute("UPDATE candidates SET state = 'OPTIMIZED' WHERE id = ?", (candidate.id,))
    conn.execute(
        "INSERT INTO oos_results (campaign_id, candidate_id, backtest_id, passed, "
        "metrics_json, recorded_at_utc) VALUES (?, ?, NULL, 1, '{}', '2020-01-01T00:00:00Z')",
        (campaign.id, candidate.id),
    )
    conn.execute(
        "UPDATE candidates SET state = 'OUT_OF_SAMPLE_PASSED' WHERE id = ?", (candidate.id,)
    )
    WalkForwardResultRepository(conn).insert(
        candidate_id=candidate.id,
        fold_windows_json="[]",
        fold_metrics_json="[]",
        profitable_fold_fraction=1.0,
        max_fold_profit_share=0.2,
        passed=True,
        recorded_at_utc="2020-01-02T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET state = 'WALK_FORWARD_PASSED' WHERE id = ?", (candidate.id,)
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
        recorded_at_utc="2020-01-03T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET state = 'SENSITIVITY_PASSED' WHERE id = ?", (candidate.id,)
    )
    MonteCarloResultRepository(conn).insert(
        candidate_id=candidate.id,
        passed=True,
        real_max_drawdown=10.0,
        result_json="{}",
        recorded_at_utc="2020-01-04T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET state = 'MONTE_CARLO_PASSED' WHERE id = ?", (candidate.id,)
    )
    conn.commit()
    candidate = CandidateRepository(conn).get(candidate.candidate_id)

    _, package = freeze_approved_package(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        code_sha256=_VALID_CODE_SHA256,
        usage=_SAFE_USAGE,
        now_utc="2020-01-05T00:00:00Z",
    )
    return package


def _insert_audit_result(
    conn: sqlite3.Connection,
    *,
    approved_package_id: int,
    audit_hash: str,
    verdict: str = "PASS",
    blocked_reason: str | None = None,
    comparison_json: str | None = '{"deviations":[]}',
) -> None:
    conn.execute(
        "INSERT INTO audit_results (approved_package_id, audit_hash, deals_sha256, "
        "terminal_id, account_login, account_kind, window_start_utc, window_end_utc, "
        "verdict, blocked_reason, comparison_json, threshold_config_json, deal_count, "
        "recorded_at_utc) VALUES (?, ?, 'deadbeef', 'darwinex_demo', 12345, 'demo', "
        "'2020-01-01T00:00:00Z', '2020-02-01T00:00:00Z', ?, ?, ?, '{}', 3, "
        "'2020-01-06T00:00:00Z')",
        (approved_package_id, audit_hash, verdict, blocked_reason, comparison_json),
    )


class TestMigration009Additivity:
    """Migration 009 is additive: user_version reaches 9, migrations
    001-008 remain byte-identical, downgrade still rejected.

    Version-exactness assertions below are forward-compatible (`>=`,
    "starts with") rather than pinned to `== 9`/exactly nine entries --
    change `phase-9b-candidate-optimization` added migration 010 on top,
    mirroring this same file's own precedent when migration 009 landed on
    top of 008 (see `test_storage_schema_migration_008.py`'s equivalent
    relaxation in that commit)."""

    def test_fresh_connect_reaches_at_least_version_9(self, conn: sqlite3.Connection) -> None:
        assert schema.current_version(conn) >= 9
        assert schema.latest_version() >= 9

    def test_migrations_001_through_008_sql_are_byte_identical_to_golden(self) -> None:
        assert _sha256(schema._MIGRATION_001_INITIAL_SCHEMA) == _MIGRATION_001_GOLDEN_SHA256
        assert _sha256(schema._MIGRATION_002_CAMPAIGNS) == _MIGRATION_002_GOLDEN_SHA256
        assert (
            _sha256(schema._MIGRATION_003_OOS_INSERT_OWNERSHIP_GUARD)
            == _MIGRATION_003_GOLDEN_SHA256
        )
        assert _sha256(schema._MIGRATION_004_MONTE_CARLO_RESULTS) == _MIGRATION_004_GOLDEN_SHA256
        assert (
            _sha256(schema._MIGRATION_005_WALK_FORWARD_RESULTS) == _MIGRATION_005_GOLDEN_SHA256
        )
        assert (
            _sha256(schema._MIGRATION_006_SENSITIVITY_RESULTS) == _MIGRATION_006_GOLDEN_SHA256
        )
        assert _sha256(schema._MIGRATION_007_APPROVED_PACKAGES) == _MIGRATION_007_GOLDEN_SHA256
        assert (
            _sha256(schema._MIGRATION_008_ROBUSTNESS_CHAIN_LOCK) == _MIGRATION_008_GOLDEN_SHA256
        )

    def test_migration_009_sql_is_byte_identical_to_golden(self) -> None:
        assert _sha256(schema._MIGRATION_009_AUDIT_RESULTS) == _MIGRATION_009_GOLDEN_SHA256

    def test_migrations_tuple_starts_with_nine_entries_in_order(self) -> None:
        versions = [version for version, _ in schema.MIGRATIONS]
        assert versions[:9] == [1, 2, 3, 4, 5, 6, 7, 8, 9]

    def test_migration_009_does_not_drop_or_alter_existing_tables(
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
            "audit_results",
        }

    def test_downgrade_below_version_9_still_rejected(self, conn: sqlite3.Connection) -> None:
        version_before = schema.current_version(conn)
        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=8)
        assert schema.current_version(conn) == version_before

    def test_migration_009_applies_on_top_of_existing_version_8_database(
        self, tmp_path: Path
    ) -> None:
        db_path = tmp_path / "migration_009_upgrade.sqlite3"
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
        conn.executescript(schema._MIGRATION_007_APPROVED_PACKAGES)
        conn.execute("PRAGMA user_version = 7")
        conn.executescript(schema._MIGRATION_008_ROBUSTNESS_CHAIN_LOCK)
        conn.execute("PRAGMA user_version = 8")
        conn.commit()

        result = schema.apply_migrations(conn, target_version=9)

        assert result == 9
        assert schema.current_version(conn) == 9


class TestTriggerSetPresent:
    def test_both_migration_009_triggers_exist(self, conn: sqlite3.Connection) -> None:
        triggers = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'"
            ).fetchall()
        }
        assert {
            "audit_results_no_update",
            "audit_results_no_delete",
            "audit_results_one_per_hash",
            "audit_results_one_per_id",
        } <= triggers


class TestWriteOnce:
    """Spec `audit-verdict` scenarios: First insert succeeds; Direct
    UPDATE and DELETE blocked."""

    def test_first_insert_succeeds(self, conn: sqlite3.Connection) -> None:
        package = _make_approved_package(conn, suffix="wo_insert")
        _insert_audit_result(conn, approved_package_id=package.id, audit_hash="hash_wo_insert")
        conn.commit()

        row = conn.execute(
            "SELECT COUNT(*) FROM audit_results WHERE approved_package_id = ?", (package.id,)
        ).fetchone()
        assert row[0] == 1

    def test_direct_update_raises_and_row_unchanged(self, conn: sqlite3.Connection) -> None:
        package = _make_approved_package(conn, suffix="wo_update")
        _insert_audit_result(conn, approved_package_id=package.id, audit_hash="hash_wo_update")
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE audit_results SET verdict = 'FAIL' WHERE approved_package_id = ?",
                (package.id,),
            )
        conn.rollback()
        row = conn.execute(
            "SELECT verdict FROM audit_results WHERE approved_package_id = ?", (package.id,)
        ).fetchone()
        assert row[0] == "PASS"

    def test_direct_delete_raises_and_row_unchanged(self, conn: sqlite3.Connection) -> None:
        package = _make_approved_package(conn, suffix="wo_delete")
        _insert_audit_result(conn, approved_package_id=package.id, audit_hash="hash_wo_delete")
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "DELETE FROM audit_results WHERE approved_package_id = ?", (package.id,)
            )
        conn.rollback()
        row = conn.execute(
            "SELECT COUNT(*) FROM audit_results WHERE approved_package_id = ?", (package.id,)
        ).fetchone()
        assert row[0] == 1

    def test_multiple_audits_per_package_allowed(self, conn: sqlite3.Connection) -> None:
        """Unlike `approved_packages`, `audit_results` has NO
        one-per-package trigger -- a package may be re-audited many
        times, each a distinct `audit_hash`."""
        package = _make_approved_package(conn, suffix="wo_multi")
        _insert_audit_result(conn, approved_package_id=package.id, audit_hash="hash_multi_1")
        _insert_audit_result(conn, approved_package_id=package.id, audit_hash="hash_multi_2")
        conn.commit()

        row = conn.execute(
            "SELECT COUNT(*) FROM audit_results WHERE approved_package_id = ?", (package.id,)
        ).fetchone()
        assert row[0] == 2


class TestInsertOrReplaceGuardResists:
    """Full-review lesson applied from the start (mirrors migration
    008's `*_one_per_candidate` triggers): `INSERT OR REPLACE` under
    `PRAGMA recursive_triggers = OFF` is still refused by the BEFORE
    INSERT one-per-hash guard, even though that pragma setting would
    bypass the BEFORE DELETE `audit_results_no_delete` trigger on
    REPLACE's own internal delete half."""

    def test_insert_or_replace_same_hash_refused_with_recursive_triggers_off(
        self, conn: sqlite3.Connection
    ) -> None:
        package = _make_approved_package(conn, suffix="replace_guard")
        _insert_audit_result(
            conn, approved_package_id=package.id, audit_hash="hash_replace_guard"
        )
        conn.commit()

        conn.execute("PRAGMA recursive_triggers = OFF")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT OR REPLACE INTO audit_results (id, approved_package_id, audit_hash, "
                "deals_sha256, terminal_id, account_login, account_kind, window_start_utc, "
                "window_end_utc, verdict, blocked_reason, comparison_json, "
                "threshold_config_json, deal_count, recorded_at_utc) SELECT id, "
                "approved_package_id, audit_hash, deals_sha256, terminal_id, account_login, "
                "account_kind, window_start_utc, window_end_utc, 'FAIL', NULL, "
                "'{\"deviations\":[]}', threshold_config_json, deal_count, recorded_at_utc "
                "FROM audit_results WHERE approved_package_id = ?",
                (package.id,),
            )
        conn.rollback()

        row = conn.execute(
            "SELECT verdict FROM audit_results WHERE approved_package_id = ?", (package.id,)
        ).fetchone()
        assert row[0] == "PASS"


class TestInsertOrReplaceIdBypassClosed:
    """Bugfix `jd-fix-round-1`, FIX-2: an `INSERT OR REPLACE` supplying
    a FRESH `audit_hash` together with an EXISTING `id` resolves its
    PRIMARY KEY conflict via REPLACE's own internal DELETE, which does
    NOT fire `audit_results_no_delete` under `PRAGMA recursive_triggers
    = OFF` -- `audit_results_one_per_hash` alone (matching only
    `NEW.audit_hash`) does not stop this, since the hash here is fresh.
    `audit_results_one_per_id` closes it."""

    def test_insert_or_replace_fresh_hash_existing_id_refused_with_recursive_triggers_off(
        self, conn: sqlite3.Connection
    ) -> None:
        package = _make_approved_package(conn, suffix="id_bypass")
        _insert_audit_result(
            conn,
            approved_package_id=package.id,
            audit_hash="hash_id_bypass_original",
            verdict="PASS",
        )
        conn.commit()

        existing_id = conn.execute(
            "SELECT id FROM audit_results WHERE audit_hash = 'hash_id_bypass_original'"
        ).fetchone()[0]

        conn.execute("PRAGMA recursive_triggers = OFF")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT OR REPLACE INTO audit_results (id, approved_package_id, audit_hash, "
                "deals_sha256, terminal_id, account_login, account_kind, window_start_utc, "
                "window_end_utc, verdict, blocked_reason, comparison_json, "
                "threshold_config_json, deal_count, recorded_at_utc) VALUES (?, ?, ?, "
                "'deadbeef', 'darwinex_demo', 12345, 'demo', '2020-01-01T00:00:00Z', "
                "'2020-02-01T00:00:00Z', 'FAIL', NULL, '{\"deviations\":[]}', '{}', 3, "
                "'2020-01-06T00:00:00Z')",
                (existing_id, package.id, "hash_id_bypass_fresh"),
            )
        conn.rollback()

        row = conn.execute(
            "SELECT verdict, audit_hash FROM audit_results WHERE id = ?", (existing_id,)
        ).fetchone()
        assert row[0] == "PASS"
        assert row[1] == "hash_id_bypass_original"


class TestComparisonJsonCheckConstraint:
    """Design decision "audit_results schema (migration 009)":
    `comparison_json` is required for PASS/FAIL, nullable for BLOCKED."""

    def test_pass_verdict_requires_comparison_json(self, conn: sqlite3.Connection) -> None:
        package = _make_approved_package(conn, suffix="check_pass")
        with pytest.raises(sqlite3.IntegrityError):
            _insert_audit_result(
                conn,
                approved_package_id=package.id,
                audit_hash="hash_check_pass",
                verdict="PASS",
                comparison_json=None,
            )

    def test_blocked_verdict_allows_null_comparison_json(self, conn: sqlite3.Connection) -> None:
        package = _make_approved_package(conn, suffix="check_blocked")
        _insert_audit_result(
            conn,
            approved_package_id=package.id,
            audit_hash="hash_check_blocked",
            verdict="BLOCKED",
            blocked_reason="no active baseline",
            comparison_json=None,
        )
        conn.commit()
        row = conn.execute(
            "SELECT comparison_json FROM audit_results WHERE approved_package_id = ?",
            (package.id,),
        ).fetchone()
        assert row[0] is None

    def test_blocked_verdict_requires_blocked_reason(self, conn: sqlite3.Connection) -> None:
        package = _make_approved_package(conn, suffix="check_reason")
        with pytest.raises(sqlite3.IntegrityError):
            _insert_audit_result(
                conn,
                approved_package_id=package.id,
                audit_hash="hash_check_reason",
                verdict="BLOCKED",
                blocked_reason=None,
                comparison_json=None,
            )
