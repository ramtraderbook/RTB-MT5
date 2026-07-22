"""Tests for migration 013 (`rtb.storage.schema`, Judgment Day round-1
"Residual A" closure, branch `fix/phase-5-jd-r1`) -- the additive,
write-once `campaign_robustness_configs` table persisting one canonical
robustness config row per campaign, plus
`rtb.storage.campaigns.CampaignRobustnessConfigRepository`.

Mirrors `test_storage_schema_migration_009.py`'s structure: golden
hash-pinned migration 013's own SQL text, `user_version` reaches (at
least) 13, table/triggers created, downgrade below 13 still rejected,
write-once enforcement (first insert succeeds, direct UPDATE/DELETE
refused, second insert for the SAME campaign_id refused at the schema
layer), and `CampaignRobustnessConfigRepository.put_once()`'s own
repository-layer write-once-by-verification behavior (Judgment Day
round-1 "Residual A" closure, `RobustnessConfigMismatchError`).
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from rtb.campaign.errors import RobustnessConfigMismatchError
from rtb.storage import db, schema
from rtb.storage.campaigns import CampaignRepository, CampaignRobustnessConfigRepository
from rtb.storage.errors import SchemaDowngradeError

_LIMITS = {
    "max_candidates": 10,
    "max_generations": 5,
    "max_optimization_passes": 3,
    "max_campaign_runtime_seconds": 3600,
    "max_parameter_count": 20,
    "max_strategy_complexity_score": 100.0,
}

# Golden hash of migration 013's OWN SQL text -- pins this migration
# going forward, mirroring every prior migration test's own precedent.
_MIGRATION_013_GOLDEN_SHA256 = "126dda6c32d67e2d56069cf39d2460e5585a9e8074731f6be03ffa1fee7d07b9"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str = "camp_013"):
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


class TestMigration013Additivity:
    """Migration 013 is additive: `user_version` reaches (at least) 13,
    no prior migration is mutated, no prior table is dropped or
    altered, downgrade below 13 still rejected."""

    def test_fresh_connect_reaches_at_least_version_13(self, conn: sqlite3.Connection) -> None:
        assert schema.current_version(conn) >= 13
        assert schema.latest_version() >= 13

    def test_migrations_tuple_starts_with_thirteen_entries_in_order(self) -> None:
        versions = [version for version, _ in schema.MIGRATIONS]
        assert versions[:13] == list(range(1, 14))

    def test_migration_013_sql_is_byte_identical_to_golden(self) -> None:
        assert (
            _sha256(schema._MIGRATION_013_CAMPAIGN_ROBUSTNESS_CONFIGS)
            == _MIGRATION_013_GOLDEN_SHA256
        )

    def test_migration_013_does_not_drop_or_alter_existing_tables(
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
            "optimization_results",
            "campaign_robustness_configs",
        }

    def test_downgrade_below_version_13_still_rejected(self, conn: sqlite3.Connection) -> None:
        version_before = schema.current_version(conn)
        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=12)
        assert schema.current_version(conn) == version_before

    def test_migration_013_applies_on_top_of_existing_version_12_database(self) -> None:
        raw = sqlite3.connect(":memory:")
        raw.executescript(schema._MIGRATION_001_INITIAL_SCHEMA)
        raw.execute("PRAGMA user_version = 1")
        raw.executescript(schema._MIGRATION_002_CAMPAIGNS)
        raw.execute("PRAGMA user_version = 2")
        raw.executescript(schema._MIGRATION_003_OOS_INSERT_OWNERSHIP_GUARD)
        raw.execute("PRAGMA user_version = 3")
        raw.executescript(schema._MIGRATION_004_MONTE_CARLO_RESULTS)
        raw.execute("PRAGMA user_version = 4")
        raw.executescript(schema._MIGRATION_005_WALK_FORWARD_RESULTS)
        raw.execute("PRAGMA user_version = 5")
        raw.executescript(schema._MIGRATION_006_SENSITIVITY_RESULTS)
        raw.execute("PRAGMA user_version = 6")
        raw.executescript(schema._MIGRATION_007_APPROVED_PACKAGES)
        raw.execute("PRAGMA user_version = 7")
        raw.executescript(schema._MIGRATION_008_ROBUSTNESS_CHAIN_LOCK)
        raw.execute("PRAGMA user_version = 8")
        raw.executescript(schema._MIGRATION_009_AUDIT_RESULTS)
        raw.execute("PRAGMA user_version = 9")
        raw.executescript(schema._MIGRATION_010_OPTIMIZATION_RESULTS)
        raw.execute("PRAGMA user_version = 10")
        raw.executescript(schema._MIGRATION_011_STATE_INTEGRITY_HARDENING)
        raw.execute("PRAGMA user_version = 11")
        raw.executescript(schema._MIGRATION_012_IDENTITY_IMMUTABILITY_HARDENING)
        raw.execute("PRAGMA user_version = 12")
        raw.commit()

        result = schema.apply_migrations(raw, target_version=13)

        assert result == 13
        assert schema.current_version(raw) == 13
        raw.close()


class TestTableShape:
    def test_table_and_triggers_exist(self, conn: sqlite3.Connection) -> None:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "campaign_robustness_configs" in tables

        triggers = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'"
            ).fetchall()
        }
        assert {
            "campaign_robustness_configs_no_update",
            "campaign_robustness_configs_no_delete",
            "campaign_robustness_configs_one_per_campaign",
        } <= triggers

    def test_columns_are_not_null(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_013_columns")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO campaign_robustness_configs (campaign_id, walk_forward_json, "
                "sensitivity_json, monte_carlo_json, optimization_json, recorded_at_utc) "
                "VALUES (?, NULL, '{}', '{}', '{}', '2020-01-01T00:00:00Z')",
                (campaign.id,),
            )


class TestWriteOnceAtSchemaLayer:
    """Spec-mirroring write-once coverage: first insert succeeds, direct
    UPDATE/DELETE blocked, and a second raw INSERT for the SAME
    `campaign_id` is refused (both by the schema `UNIQUE` constraint and
    the explicit `campaign_robustness_configs_one_per_campaign`
    trigger)."""

    def test_first_insert_succeeds(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_013_wo_insert")
        conn.execute(
            "INSERT INTO campaign_robustness_configs (campaign_id, walk_forward_json, "
            "sensitivity_json, monte_carlo_json, optimization_json, recorded_at_utc) "
            "VALUES (?, '{}', '{}', '{}', '{}', '2020-01-01T00:00:00Z')",
            (campaign.id,),
        )
        conn.commit()
        row = conn.execute(
            "SELECT COUNT(*) FROM campaign_robustness_configs WHERE campaign_id = ?",
            (campaign.id,),
        ).fetchone()
        assert row[0] == 1

    def test_direct_update_raises_and_row_unchanged(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_013_wo_update")
        conn.execute(
            "INSERT INTO campaign_robustness_configs (campaign_id, walk_forward_json, "
            "sensitivity_json, monte_carlo_json, optimization_json, recorded_at_utc) "
            "VALUES (?, '{\"a\":1}', '{}', '{}', '{}', '2020-01-01T00:00:00Z')",
            (campaign.id,),
        )
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE campaign_robustness_configs SET walk_forward_json = '{\"a\":2}' "
                "WHERE campaign_id = ?",
                (campaign.id,),
            )
        conn.rollback()

        row = conn.execute(
            "SELECT walk_forward_json FROM campaign_robustness_configs WHERE campaign_id = ?",
            (campaign.id,),
        ).fetchone()
        assert row[0] == '{"a":1}'

    def test_direct_delete_raises_and_row_unchanged(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_013_wo_delete")
        conn.execute(
            "INSERT INTO campaign_robustness_configs (campaign_id, walk_forward_json, "
            "sensitivity_json, monte_carlo_json, optimization_json, recorded_at_utc) "
            "VALUES (?, '{}', '{}', '{}', '{}', '2020-01-01T00:00:00Z')",
            (campaign.id,),
        )
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "DELETE FROM campaign_robustness_configs WHERE campaign_id = ?", (campaign.id,)
            )
        conn.rollback()

        row = conn.execute(
            "SELECT COUNT(*) FROM campaign_robustness_configs WHERE campaign_id = ?",
            (campaign.id,),
        ).fetchone()
        assert row[0] == 1

    def test_second_raw_insert_same_campaign_refused(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_013_wo_second_insert")
        conn.execute(
            "INSERT INTO campaign_robustness_configs (campaign_id, walk_forward_json, "
            "sensitivity_json, monte_carlo_json, optimization_json, recorded_at_utc) "
            "VALUES (?, '{}', '{}', '{}', '{}', '2020-01-01T00:00:00Z')",
            (campaign.id,),
        )
        conn.commit()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO campaign_robustness_configs (campaign_id, walk_forward_json, "
                "sensitivity_json, monte_carlo_json, optimization_json, recorded_at_utc) "
                "VALUES (?, '{\"different\":true}', '{}', '{}', '{}', '2020-01-02T00:00:00Z')",
                (campaign.id,),
            )
        conn.rollback()

        row = conn.execute(
            "SELECT COUNT(*) FROM campaign_robustness_configs WHERE campaign_id = ?",
            (campaign.id,),
        ).fetchone()
        assert row[0] == 1


class TestPutOnceRepository:
    """`CampaignRobustnessConfigRepository.put_once()` (Judgment Day
    round-1 "Residual A" closure): the repository-layer write-once-by-
    verification behavior, on top of the schema-layer guards above."""

    def test_first_call_inserts(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_013_repo_insert")
        repo = CampaignRobustnessConfigRepository(conn)

        record = repo.put_once(
            campaign.id,
            walk_forward_json='{"n_folds":5}',
            sensitivity_json="{}",
            monte_carlo_json="{}",
            optimization_json="{}",
            recorded_at_utc="2020-01-01T00:00:00Z",
        )

        assert record.campaign_id == campaign.id
        assert record.walk_forward_json == '{"n_folds":5}'
        fetched = repo.get(campaign.id)
        assert fetched == record

    def test_second_call_with_identical_configs_is_a_no_op_verify(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_013_repo_verify")
        repo = CampaignRobustnessConfigRepository(conn)
        first = repo.put_once(
            campaign.id,
            walk_forward_json='{"n_folds":5}',
            sensitivity_json="{}",
            monte_carlo_json="{}",
            optimization_json="{}",
            recorded_at_utc="2020-01-01T00:00:00Z",
        )

        second = repo.put_once(
            campaign.id,
            walk_forward_json='{"n_folds":5}',
            sensitivity_json="{}",
            monte_carlo_json="{}",
            optimization_json="{}",
            recorded_at_utc="2020-01-01T00:00:00Z",
        )

        assert second == first
        row = conn.execute(
            "SELECT COUNT(*) FROM campaign_robustness_configs WHERE campaign_id = ?",
            (campaign.id,),
        ).fetchone()
        assert row[0] == 1

    def test_second_call_with_differing_config_raises_mismatch_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_013_repo_mismatch")
        repo = CampaignRobustnessConfigRepository(conn)
        repo.put_once(
            campaign.id,
            walk_forward_json='{"n_folds":5}',
            sensitivity_json="{}",
            monte_carlo_json="{}",
            optimization_json="{}",
            recorded_at_utc="2020-01-01T00:00:00Z",
        )

        with pytest.raises(RobustnessConfigMismatchError):
            repo.put_once(
                campaign.id,
                walk_forward_json='{"n_folds":10}',  # DIFFERS from the first write
                sensitivity_json="{}",
                monte_carlo_json="{}",
                optimization_json="{}",
                recorded_at_utc="2020-01-02T00:00:00Z",
            )

        reloaded = repo.get(campaign.id)
        assert reloaded.walk_forward_json == '{"n_folds":5}'

    def test_get_returns_none_when_unseeded(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_013_repo_unseeded")
        assert CampaignRobustnessConfigRepository(conn).get(campaign.id) is None


def _connect_with_robustness_config_race(
    db_path: str,
    race_campaign_ids: list[int],
    race_row: tuple[str, str, str, str, str],
) -> sqlite3.Connection:
    """A connection whose `.execute()` simulates a genuine concurrent
    writer winning `CampaignRobustnessConfigRepository.put_once()`'s own
    read-then-insert TOCTOU race (fix, dual-confirmed WARNING closure):
    immediately AFTER `put_once()`'s own `self.get(campaign_id)` read
    (the `SELECT ... FROM campaign_robustness_configs WHERE campaign_id
    = ?` this connection issues BEFORE it ever opens its own
    transaction) returns "no row yet" for a campaign id in
    `race_campaign_ids`, this opens a SEPARATE connection to the SAME
    on-disk database file and commits a competing row for the SAME
    campaign_id on that separate connection -- a fully-committed,
    independent transaction that lands strictly BETWEEN this
    connection's own read and its later `BEGIN IMMEDIATE` (unlike
    injecting the competing write once this connection's own `with
    transaction(self._conn):` has already acquired its write lock, which
    would deadlock the injected connection against its own busy_timeout
    instead of racing it). The real INSERT `put_once()` goes on to issue
    then fails with a genuine `sqlite3.IntegrityError` from the
    schema-layer `UNIQUE(campaign_id)`/`campaign_robustness_configs_one_
    per_campaign` guard, exactly as an actual concurrent first-writer
    would produce. `race_row` supplies the four `*_json` columns plus
    `recorded_at_utc` the injected row carries. `race_campaign_ids` is
    consumed (emptied) after firing once, so this only races the very
    next matching read. Built via a `sqlite3.Connection` subclass
    (rather than monkeypatching `.execute` directly, which
    `sqlite3.Connection` instances refuse -- the attribute is read-only),
    mirroring `test_campaign_service.py`'s own `_connect_with_race()`
    precedent, adapted to require a real on-disk file (two independent
    connections cannot observe each other's commits against
    `":memory:"`)."""

    class _RacingConnection(sqlite3.Connection):
        def execute(self, sql, *args, **kwargs):  # type: ignore[override]
            cursor = super().execute(sql, *args, **kwargs)
            if (
                race_campaign_ids
                and sql.startswith("SELECT")
                and "FROM campaign_robustness_configs WHERE campaign_id = ?" in sql
            ):
                campaign_id = race_campaign_ids.pop()
                other = sqlite3.connect(db_path, isolation_level=None)
                try:
                    other.execute("PRAGMA busy_timeout = 5000")
                    other.execute(
                        "INSERT INTO campaign_robustness_configs "
                        "(campaign_id, walk_forward_json, sensitivity_json, "
                        "monte_carlo_json, optimization_json, recorded_at_utc) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (campaign_id, *race_row),
                    )
                finally:
                    other.close()
            return cursor

    conn = sqlite3.connect(db_path, isolation_level=None, factory=_RacingConnection)
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA recursive_triggers = ON")
    return conn


class TestPutOnceIntegrityErrorRace:
    """`put_once()`'s own read-then-insert TOCTOU race (fix, dual-
    confirmed WARNING): `self.get(campaign_id) is None` and the INSERT
    that follows are two separate statements, so a concurrent FIRST
    writer for the SAME `campaign_id` can win the schema-layer
    `UNIQUE(campaign_id)`/`campaign_robustness_configs_one_per_campaign`
    guard in between them. The resulting `sqlite3.IntegrityError` must
    never leak raw: an honest concurrent writer (identical config) is a
    silent no-op, and a genuinely different concurrent config still
    raises the typed `RobustnessConfigMismatchError` -- mirroring
    `CandidateRepository.create()`'s and `OOSResultRepository._record()`'s
    own established read-then-insert race handling in this same module."""

    def test_race_with_identical_config_is_a_no_op_verify(self, tmp_path: Path) -> None:
        db_path = str(tmp_path / "race_identical.sqlite3")
        seed_conn = db.connect(db_path)
        campaign = _make_campaign(seed_conn, campaign_id="camp_013_race_identical")
        seed_conn.close()

        race_row = ('{"n_folds":5}', "{}", "{}", "{}", "2020-01-01T00:00:00Z")
        racing_conn = _connect_with_robustness_config_race(db_path, [campaign.id], race_row)
        schema.apply_migrations(racing_conn)
        repo = CampaignRobustnessConfigRepository(racing_conn)

        try:
            record = repo.put_once(
                campaign.id,
                walk_forward_json='{"n_folds":5}',
                sensitivity_json="{}",
                monte_carlo_json="{}",
                optimization_json="{}",
                recorded_at_utc="2020-01-01T00:00:01Z",
            )
        except sqlite3.IntegrityError:
            pytest.fail("concurrent-writer race leaked a raw sqlite3.IntegrityError")
        finally:
            racing_conn.close()

        assert record.campaign_id == campaign.id
        assert record.walk_forward_json == '{"n_folds":5}'

        verify_conn = db.connect(db_path)
        row = verify_conn.execute(
            "SELECT COUNT(*) FROM campaign_robustness_configs WHERE campaign_id = ?",
            (campaign.id,),
        ).fetchone()
        assert row[0] == 1
        verify_conn.close()

    def test_race_with_differing_config_raises_typed_mismatch_not_raw_integrity_error(
        self, tmp_path: Path
    ) -> None:
        db_path = str(tmp_path / "race_mismatch.sqlite3")
        seed_conn = db.connect(db_path)
        campaign = _make_campaign(seed_conn, campaign_id="camp_013_race_mismatch")
        seed_conn.close()

        race_row = ('{"n_folds":5}', "{}", "{}", "{}", "2020-01-01T00:00:00Z")
        racing_conn = _connect_with_robustness_config_race(db_path, [campaign.id], race_row)
        schema.apply_migrations(racing_conn)
        repo = CampaignRobustnessConfigRepository(racing_conn)

        try:
            with pytest.raises(RobustnessConfigMismatchError):
                repo.put_once(
                    campaign.id,
                    walk_forward_json='{"n_folds":10}',  # DIFFERS from the race winner
                    sensitivity_json="{}",
                    monte_carlo_json="{}",
                    optimization_json="{}",
                    recorded_at_utc="2020-01-01T00:00:01Z",
                )
            reloaded = repo.get(campaign.id)
        finally:
            racing_conn.close()

        assert reloaded.walk_forward_json == '{"n_folds":5}'
