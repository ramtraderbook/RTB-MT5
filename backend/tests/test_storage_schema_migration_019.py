"""Tests for migration 019 (`rtb.storage.schema`, change
`rtb-storage-migration-attestation`, audit finding R2-C7, PR1a) -- the
additive, write-once `schema_migrations` ledger and
`apply_migrations()`'s verify-then-adopt wiring.

Mandatory RED tests: written before migration 019 was appended to
`schema.MIGRATIONS`. Covers: fresh-DB ledgering (rows 1..18 backfilled,
row 19 self-reported `'executed'`), the structural CHECK that refuses
an `'executed'`/`'blessed'` claim outside its pinned version,
verify-then-adopt on a clean pre-existing v18 database (including a
real on-disk close/reopen round trip), fail-closed zero-mutation
refusal on a mismatched v18 database, atomicity under fault injection,
and the golden-hash cross-check against
`test_storage_schema_migration_006.py` that makes this ledger's own
trust root externally verifiable.

Plan-defect resolution (see design.md and tasks.md 4.2): the delta
spec's own "source='self'" wording contradicts migration 019's DDL,
whose CHECK admits only `('executed','backfilled','blessed')`. The DDL
is authoritative -- migration 019's own row is `source='executed'`,
and "self-reported, cannot attest its own genesis" is expressed
STRUCTURALLY by `CHECK ((source='executed') = (version>=19))`: that
constraint is precisely what pins version 19 as the one and only
version ever permitted to claim `'executed'`, on the very transaction
that creates the table making the claim. `TestFreshDatabasePath.
test_version_19_is_self_reported_as_executed` below documents this
explicitly.

Scope note (PR1a of a 3-PR chain -- design.md, "Suggested Work Units";
tasks.md's Review Workload Forecast): concurrency non-regression, the
bless-override path's own dedicated test class, and `db.connect()`'s
kwarg-absence source-scan are PR1b (tasks.md Phase 5-7, added to this
same file by a later apply batch). `verify_migration_attestation()`
and its own test file are PR2 (tasks.md Phase 8-10). This file, as
written by PR1a, covers Phase 1-4 only -- the happy path, the
structural CHECKs, verify-then-adopt (match and mismatch), atomicity,
and the golden-hash cross-check.
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from rtb.storage import db, schema
from rtb.storage.errors import SchemaAttestationMismatchError

# Golden hashes of migrations 001-006's SQL text -- duplicated here
# (task 4.5) rather than imported: `test_storage_schema_migration_006.
# py` is the canonical SOURCE OF TRUTH for these six constants, and its
# own docstring is the authority on when any of them is allowed to
# move. This file's copy exists only so `schema._script_sha256()`
# (this ledger's hashing primitive) can be cross-checked against them
# directly, without adding a cross-test-module import dependency.
_MIGRATION_001_GOLDEN_SHA256 = "cc15877d44f2930ff66fee128a55f5adff130ffdf23a178746fe3ff051e38a5c"
_MIGRATION_002_GOLDEN_SHA256 = "92f6b9dc7ba2396ecd5d082cd0ce33cc6f1b64cfa3d9d91200132d29cbdb4eaa"
_MIGRATION_003_GOLDEN_SHA256 = "8bd6c136f56f07d48c76188116c8556cff7671c086211362f8b502dac6f1e932"
_MIGRATION_004_GOLDEN_SHA256 = "ed142bf1dc7ba34af6b646f8801a2252a1fe7f640a74f0699bb3894153101b89"
_MIGRATION_005_GOLDEN_SHA256 = "10b5d94b6082a987719f06e542bbc80945e11a1228e853c63450c11eae509eb0"
_MIGRATION_006_GOLDEN_SHA256 = "a5212cf8aa494325e628c0b93c47a4e5c37661cae33cb9be736b4dd70bd71aa2"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _build_raw_v18_database(path: str | Path = ":memory:") -> sqlite3.Connection:
    """A raw connection at `PRAGMA user_version` 18, built by replaying
    migrations 1..18 exactly like a genuine pre-ledger production
    database would look -- mirrors `test_storage_schema_migration_006.
    py`'s own upgrade-test pattern (raw `sqlite3.connect` + per-version
    `executescript` + `PRAGMA user_version`), deliberately NOT going
    through `apply_migrations()`/`db.connect()` so migration 019 is
    still genuinely pending."""
    raw_conn = sqlite3.connect(path)
    for version, sql_script in schema.MIGRATIONS:
        if version > 18:
            break
        raw_conn.executescript(sql_script)
        raw_conn.execute(f"PRAGMA user_version = {version}")
    raw_conn.commit()
    return raw_conn


def _table_names(target_conn: sqlite3.Connection) -> set[str]:
    return {
        row[0]
        for row in target_conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    }


class TestMigration019GoldenHashCrossCheck:
    """Task 4.5: the ledger's own external trust root. `schema.
    _script_sha256()` over migrations 001-006 must equal the existing
    golden constants `test_storage_schema_migration_006.py` already
    pins -- proving the hashing primitive this ledger's `script_sha256`
    relies on is byte-identical to the pre-existing golden-hash
    convention, never a parallel, silently-diverging one."""

    def test_script_sha256_matches_existing_golden_hashes_001_through_006(self) -> None:
        assert (
            schema._script_sha256(schema._MIGRATION_001_INITIAL_SCHEMA)
            == _MIGRATION_001_GOLDEN_SHA256
        )
        assert (
            schema._script_sha256(schema._MIGRATION_002_CAMPAIGNS) == _MIGRATION_002_GOLDEN_SHA256
        )
        assert (
            schema._script_sha256(schema._MIGRATION_003_OOS_INSERT_OWNERSHIP_GUARD)
            == _MIGRATION_003_GOLDEN_SHA256
        )
        assert (
            schema._script_sha256(schema._MIGRATION_004_MONTE_CARLO_RESULTS)
            == _MIGRATION_004_GOLDEN_SHA256
        )
        assert (
            schema._script_sha256(schema._MIGRATION_005_WALK_FORWARD_RESULTS)
            == _MIGRATION_005_GOLDEN_SHA256
        )
        assert (
            schema._script_sha256(schema._MIGRATION_006_SENSITIVITY_RESULTS)
            == _MIGRATION_006_GOLDEN_SHA256
        )

    def test_ledger_rows_1_through_6_cross_check_against_golden_hashes(
        self, conn: sqlite3.Connection
    ) -> None:
        """The ACTUAL ledger rows this codebase writes for versions
        1-6 on a fresh connect, not merely the hashing primitive in
        isolation."""
        golden = {
            1: _MIGRATION_001_GOLDEN_SHA256,
            2: _MIGRATION_002_GOLDEN_SHA256,
            3: _MIGRATION_003_GOLDEN_SHA256,
            4: _MIGRATION_004_GOLDEN_SHA256,
            5: _MIGRATION_005_GOLDEN_SHA256,
            6: _MIGRATION_006_GOLDEN_SHA256,
        }
        rows = conn.execute(
            "SELECT version, script_sha256 FROM schema_migrations WHERE version <= 6"
        ).fetchall()
        assert dict(rows) == golden


class TestSchemaMigrationsLedgerStructure:
    """STRICT, write-once, CHECK-constrained -- house convention
    (migrations 007/011/015's own `no_update`/`no_delete` shape)."""

    def test_schema_migrations_is_strict_table(self, conn: sqlite3.Connection) -> None:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
        ).fetchone()
        assert row is not None
        assert "STRICT" in row[0]

    def test_migrations_tuple_ends_with_version_19(self) -> None:
        assert schema.MIGRATIONS[-1][0] == 19
        assert schema.latest_version() >= 19

    def test_downgrade_below_19_still_rejected(self, conn: sqlite3.Connection) -> None:
        from rtb.storage.errors import SchemaDowngradeError

        version_before = schema.current_version(conn)
        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=18)
        assert schema.current_version(conn) == version_before

    def test_update_on_a_committed_row_is_refused(self, conn: sqlite3.Connection) -> None:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE schema_migrations SET source = 'blessed' WHERE version = 1")

    def test_delete_on_a_committed_row_is_refused(self, conn: sqlite3.Connection) -> None:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM schema_migrations WHERE version = 1")

    def test_check_refuses_an_executed_row_for_a_version_below_19(self) -> None:
        """Bootstrap honesty, structurally enforced (task 4.1): even a
        DIRECT raw-SQL INSERT attempting to claim `'executed'` for a
        pre-genesis version is refused by the CHECK itself -- not by
        any application-layer discipline. Uses an isolated DDL-only
        connection (rather than the `conn` fixture) so the failure is
        unambiguously the CHECK, not a PK conflict with an existing
        row."""
        isolated = sqlite3.connect(":memory:")
        isolated.executescript(schema._MIGRATION_019_SCHEMA_MIGRATIONS_LEDGER)
        with pytest.raises(sqlite3.IntegrityError):
            isolated.execute(
                "INSERT INTO schema_migrations "
                "(version, script_sha256, schema_sha256, applied_at_utc, source) "
                "VALUES (5, ?, ?, '2020-01-01T00:00:00Z', 'executed')",
                ("a" * 64, "b" * 64),
            )

    def test_check_refuses_a_blessed_row_for_a_version_other_than_18(self) -> None:
        isolated = sqlite3.connect(":memory:")
        isolated.executescript(schema._MIGRATION_019_SCHEMA_MIGRATIONS_LEDGER)
        with pytest.raises(sqlite3.IntegrityError):
            isolated.execute(
                "INSERT INTO schema_migrations "
                "(version, script_sha256, schema_sha256, applied_at_utc, source) "
                "VALUES (5, ?, ?, '2020-01-01T00:00:00Z', 'blessed')",
                ("a" * 64, "b" * 64),
            )


class TestFreshDatabasePath:
    """Task 4.1: a brand-new database walked from 0 all the way to 19
    in one `apply_migrations()` call still records rows 1..18 as
    `'backfilled'`, never `'executed'` -- the ledger cannot witness
    events before its own creation, even though THIS process executed
    1..18 moments earlier."""

    def test_fresh_connect_reaches_19_with_one_row_per_version(
        self, conn: sqlite3.Connection
    ) -> None:
        assert schema.current_version(conn) >= 19
        rows = conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
        assert [row[0] for row in rows] == list(range(1, 20))

    def test_versions_1_through_18_are_backfilled_not_executed(
        self, conn: sqlite3.Connection
    ) -> None:
        rows = conn.execute(
            "SELECT version, source FROM schema_migrations WHERE version < 19"
        ).fetchall()
        assert len(rows) == 18
        assert all(source == "backfilled" for _, source in rows)

    def test_version_19_is_self_reported_as_executed(self, conn: sqlite3.Connection) -> None:
        """Plan-defect resolution documented at module level: 019's own
        row is `'executed'` because the CHECK
        `(source='executed') = (version>=19)` structurally PINS
        version 19 as the one and only version ever permitted to claim
        it -- exactly what "self-reported genesis" means here. No row
        below 19 ever claims to attest its own genesis: every one of
        them is `'backfilled'`, proving schema equivalence only, never
        execution history."""
        row = conn.execute("SELECT source FROM schema_migrations WHERE version = 19").fetchone()
        assert row is not None
        assert row[0] == "executed"


class TestVerifyThenAdoptMatchingSchema:
    """Task 4.2: a pre-existing v18 database whose schema exactly
    matches a clean in-memory replay of 1..18 is adopted -- backfilled,
    not refused."""

    def test_matching_v18_database_is_adopted(self) -> None:
        adopted_conn = _build_raw_v18_database()
        assert schema.current_version(adopted_conn) == 18
        assert "schema_migrations" not in _table_names(adopted_conn)

        result = schema.apply_migrations(adopted_conn)

        assert result == 19
        rows = dict(
            adopted_conn.execute("SELECT version, source FROM schema_migrations").fetchall()
        )
        assert all(rows[version] == "backfilled" for version in range(1, 19))
        assert rows[19] == "executed"

    def test_adopted_row_script_sha256_matches_current_codebase_constants(self) -> None:
        adopted_conn = _build_raw_v18_database()
        schema.apply_migrations(adopted_conn)
        stored = dict(
            adopted_conn.execute("SELECT version, script_sha256 FROM schema_migrations").fetchall()
        )
        for version, sql_script in schema.MIGRATIONS:
            if version > 18:
                continue
            assert stored[version] == schema._script_sha256(sql_script)

    def test_adoption_survives_a_real_on_disk_close_and_reopen(self, tmp_path: Path) -> None:
        """Runtime harness evidence: a genuine filesystem round trip,
        not merely one long-lived open connection -- proves the ledger
        (and the schema it describes) actually persisted to disk."""
        db_path = tmp_path / "migration_019_adopt.sqlite3"
        adopted_conn = _build_raw_v18_database(db_path)
        adopted_conn.close()

        reopened = sqlite3.connect(db_path)
        result = schema.apply_migrations(reopened)
        assert result == 19
        reopened.close()

        final_conn = sqlite3.connect(db_path)
        assert schema.current_version(final_conn) == 19
        rows = dict(final_conn.execute("SELECT version, source FROM schema_migrations").fetchall())
        assert rows[1] == "backfilled"
        assert rows[19] == "executed"
        final_conn.close()


class TestVerifyThenAdoptMismatchedSchema:
    """Task 4.3: fail closed, zero mutation."""

    @staticmethod
    def _build_tampered_v18_database() -> sqlite3.Connection:
        tampered_conn = _build_raw_v18_database()
        tampered_conn.execute("CREATE INDEX idx_r2c7_tamper ON strategies (strategy_id)")
        tampered_conn.commit()
        return tampered_conn

    def test_mismatch_raises_and_leaves_zero_mutation(self) -> None:
        tampered_conn = self._build_tampered_v18_database()
        objects_before = tampered_conn.execute(
            "SELECT type, name, tbl_name, COALESCE(sql, '') FROM sqlite_master "
            "WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
        ).fetchall()
        assert not any(row[1] == "schema_migrations" for row in objects_before)

        with pytest.raises(SchemaAttestationMismatchError):
            schema.apply_migrations(tampered_conn)

        assert schema.current_version(tampered_conn) == 18
        objects_after = tampered_conn.execute(
            "SELECT type, name, tbl_name, COALESCE(sql, '') FROM sqlite_master "
            "WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
        ).fetchall()
        assert objects_after == objects_before
        assert not any(row[1] == "schema_migrations" for row in objects_after)

    def test_bless_override_records_the_drift_instead_of_refusing(self) -> None:
        """Not a PR1b concern -- the override kwarg itself is Phase 3
        (task 3.2/3.1) production code; only its DEDICATED adversarial
        test class (forensic detail on rows 1..17 vs. row 18) is
        deferred to PR1b (tasks.md Phase 6). This is a light smoke
        check that the happy 'bless' path does not raise."""
        tampered_conn = self._build_tampered_v18_database()

        result = schema.apply_migrations(tampered_conn, adopt_mismatched_schema=True)

        assert result == 19
        rows = dict(
            tampered_conn.execute("SELECT version, source FROM schema_migrations").fetchall()
        )
        assert rows[18] == "blessed"
        assert rows[19] == "executed"


class TestMigration019AtomicityUnderFaultInjection:
    """Task 4.4: a failure partway through migration 019's script
    leaves NEITHER the DDL NOR any ledger row behind -- `conn.
    rollback()` restores both `user_version` and the (absent)
    `schema_migrations` table exactly as they were, mirroring every
    other migration's atomicity guarantee (spec `storage-transactions`,
    scenario "migration failure leaves no orphaned ledger row")."""

    def test_fault_injected_failure_rolls_back_ddl_and_ledger_together(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        target_conn = sqlite3.connect(":memory:")
        original_ledger_insert_sql = schema._ledger_insert_sql

        def _break_version_19_own_insert(**kwargs: object) -> str:
            if kwargs.get("version") == 19 and kwargs.get("source") == "executed":
                return "THIS IS DELIBERATELY INVALID SQL;"
            return original_ledger_insert_sql(**kwargs)

        monkeypatch.setattr(schema, "_ledger_insert_sql", _break_version_19_own_insert)

        with pytest.raises(sqlite3.OperationalError):
            schema.apply_migrations(target_conn, target_version=19)

        # Migrations 1..18 committed fine, each in its own transaction,
        # BEFORE the fault-injected failure on 19's own script --
        # proves the rollback is isolated to migration 19's atomic
        # unit, not a wholesale rollback of everything this call did.
        assert schema.current_version(target_conn) == 18
        assert "strategies" in _table_names(target_conn)
        assert "schema_migrations" not in _table_names(target_conn)
