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
constraint is a BICONDITIONAL, drawing a FLOOR at 19 rather than
pinning 19 alone -- no row below 19 may ever claim `'executed'`, and
every row from 19 upward must (migration 020 and later included) --
and it draws that floor on the very transaction that creates the table
making the claim. `TestFreshDatabasePath.
test_version_19_is_self_reported_as_executed` below documents this
explicitly.

Scope note (PR1b of a 3-PR chain -- design.md, "Suggested Work Units";
tasks.md's Review Workload Forecast): this apply batch adds tasks.md
Phase 5-7 to this same file -- concurrency non-regression (Phase 5),
the bless-override path's own dedicated forensic test class plus
`db.connect()`'s kwarg-absence source-scan and an env-var-override
negative test (Phase 6), and write-once-across-all-source-kinds plus
a migrations-007-018 golden-hash re-affirmation (Phase 7). Phase 5
additionally surfaced a genuine PR1a concurrency defect -- see
`TestConcurrentMigration019RaceNonRegression`'s docstring -- which was
LEFT FAILING at the time, per this batch's adversarial-tests-only,
production-code-untouched scope. The production fix landed later, on
this same branch (JD4, Judgment Day round 1,
`rtb-storage-attestation-pr2`): script construction moved inside the
`try` holding the cold-start re-check (`apply_migrations()`'s own
loop, `schema.py`), and this class's test now passes.
`verify_migration_attestation()` and its own test file remain PR2
(tasks.md Phase 8-10).
"""

from __future__ import annotations

import hashlib
import inspect
import sqlite3
from pathlib import Path

import pytest

from rtb.storage import db, schema
from rtb.storage.errors import (
    SchemaAttestationMismatchError,
    UnsupportedMigrationShapeError,
)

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


class TestCanonicalSchemaShaAfterHandlesNonSelfContainedDDL:
    """JD3 (Judgment Day round 1, `rtb-storage-attestation-pr2`):
    `schema._canonical_schema_sha256_after()` used to run `extra_ddl`
    against an EMPTY scratch `:memory:` connection -- valid only when
    the DDL is fully self-contained. The DOMINANT migration shape in
    this codebase (`CREATE TRIGGER ... ON <table an EARLIER migration
    created>`, e.g. migrations 003/008/011/012/014/016/018) is NOT
    self-contained: an empty scratch connection has no `candidates`
    table (or whichever table) to attach a trigger to, and
    `executescript()` raised `sqlite3.OperationalError: no such table`.
    Written to simulate a HYPOTHETICAL migration 20 in that exact shape;
    migration 20 (change `campaign-tick-data-pinning`) has since landed
    for real, but this test's own `extra_ddl` below is still a synthetic
    probe passed EXPLICITLY as `version=20` to
    `_canonical_schema_sha256_after()` -- it exercises the same
    replay-then-diff mechanism regardless of what the real migration 020
    happens to contain, so the scenario this test proves remains valid
    unchanged."""

    def test_trigger_on_pre_existing_table_hashes_without_raising(self) -> None:
        conn = db.connect(":memory:")
        # `>=`, not `==`: a fresh connection now migrates past 19 (to 20,
        # change `campaign-tick-data-pinning`) -- this expectation
        # legitimately changed when migration 020 was appended.
        assert schema.current_version(conn) >= 19

        extra_ddl = (
            "CREATE TRIGGER jd3_probe_trigger BEFORE UPDATE ON candidates "
            "WHEN NEW.state != OLD.state "
            "BEGIN SELECT 1; END;"
        )

        # Must not raise "no such table: main.candidates" -- the
        # `candidates` table is created by an earlier migration, not
        # by `extra_ddl` itself.
        result_hash = schema._canonical_schema_sha256_after(conn, 20, extra_ddl)

        assert isinstance(result_hash, str)
        assert len(result_hash) == 64  # SHA-256 hex digest

    def test_result_matches_the_live_hash_after_actually_applying_the_same_ddl(
        self,
    ) -> None:
        """Stronger than "does not raise": the precomputed hash must
        equal what the LIVE connection actually reports after the same
        DDL runs against it for real -- proving the merged (live rows
        + newly-discovered scratch rows) result is correct, not merely
        non-crashing."""
        conn = db.connect(":memory:")
        extra_ddl = (
            "CREATE TRIGGER jd3_probe_trigger_2 BEFORE UPDATE ON candidates "
            "WHEN NEW.state != OLD.state "
            "BEGIN SELECT 1; END;"
        )

        precomputed_hash = schema._canonical_schema_sha256_after(conn, 20, extra_ddl)

        conn.execute(extra_ddl)
        conn.commit()
        actual_hash_after = schema._canonical_schema_sha256(conn)

        assert precomputed_hash == actual_hash_after


class TestCanonicalSchemaShaAfterRefusesNonAdditiveDDL:
    """Audit follow-up to R2-C7 (2026-07-27): `_canonical_schema_sha256_
    after()` documented -- but did not CHECK -- that it only handles DDL
    additive at the `sqlite_master` ROW level.

    The gap was not hypothetical. This module's append-only contract
    explicitly permits "new tables/columns/indexes", and a new column
    arrives via `ALTER TABLE ... ADD COLUMN`, which makes SQLite REWRITE
    the owning table's `sqlite_master.sql`. Migration 017 (`ALTER TABLE
    strategy_designs ADD COLUMN fingerprint TEXT`) is already exactly
    that shape; it is harmless only because it lands in the replayed
    `1..(version - 1)` prefix rather than in `extra_ddl`.

    Control run BEFORE the guard existed, against `main` @ `3a9b3c6e`,
    with `extra_ddl = "ALTER TABLE strategy_designs ADD COLUMN
    jd_probe_col TEXT;"` at `version=20` on a live v19 database:

        precomputed: c083bc1b0d392b527d6bd7bee05938195cc2e26d16f7c1547f0b1a2a2802e9c7
        actual:      38cf98e980eb359df394e596e92d945074894476a1ec4c1870bd8f0290cea718

    They differ because the rewritten `strategy_designs` row was absent
    from `before_rows` (its `sql` had changed), so it counted as NEW,
    while `live_rows` still held the pre-ALTER row -- the merged set
    carried `strategy_designs` TWICE (verified directly: the merged row
    list contained the name twice). That wrong hash was headed for a
    ledger row protected by a write-once trigger, i.e. permanent, with
    recovery only via `adopt_mismatched_schema=True` and a genesis
    degraded to `'blessed'` forever.

    These tests pin the refusal. They do NOT pin any particular hash for
    the non-additive shape -- there is no correct hash to pin until the
    helper is extended to supersede rows rather than append them."""

    _ALTER_DDL = "ALTER TABLE strategy_designs ADD COLUMN jd_probe_col TEXT;"

    def test_alter_table_add_column_raises_instead_of_returning_a_wrong_hash(self) -> None:
        conn = db.connect(":memory:")
        # `>=`, not `==`: same forward-compatible reasoning as the class
        # above -- a fresh connection now migrates past 19 (change
        # `campaign-tick-data-pinning`).
        assert schema.current_version(conn) >= 19

        with pytest.raises(UnsupportedMigrationShapeError):
            schema._canonical_schema_sha256_after(conn, 20, self._ALTER_DDL)

    def test_the_refusal_names_the_offending_object(self) -> None:
        """Whoever hits this is mid-way through adding a migration and
        needs to know WHICH object broke the assumption."""
        conn = db.connect(":memory:")

        with pytest.raises(UnsupportedMigrationShapeError) as excinfo:
            schema._canonical_schema_sha256_after(conn, 20, self._ALTER_DDL)

        message = str(excinfo.value)
        assert "table strategy_designs" in message
        assert "migration 20" in message

    def test_the_exact_prefix_shape_of_migration_017_is_what_trips_it(self) -> None:
        """Migration 017's exact SHAPE (`ALTER TABLE strategy_designs
        ADD COLUMN`) is refused -- proving the offending shape is real in
        this codebase rather than imagined.

        The column is deliberately named `fingerprint_probe` rather than
        migration 017's real `fingerprint`: replaying the literal DDL
        against a database that already carries that column raises
        `sqlite3.OperationalError: duplicate column name: fingerprint`
        from the scratch `executescript()` BEFORE the guard is ever
        consulted, which would test SQLite's duplicate-column rejection
        instead of this guard. The column NAME is irrelevant to what is
        under test; the shape is the whole point."""
        conn = db.connect(":memory:")

        with pytest.raises(UnsupportedMigrationShapeError):
            schema._canonical_schema_sha256_after(
                conn, 20, "ALTER TABLE strategy_designs ADD COLUMN fingerprint_probe TEXT;"
            )

    def test_dropping_an_object_an_earlier_migration_created_is_refused(self) -> None:
        """The same merge breaks in the other direction: a dropped
        object vanishes from the scratch's `after_rows` but survives in
        `live_rows`, so the hash would claim an object the post-migration
        database will not have. `DROP` is already forbidden by the module
        contract; this pins that the hasher does not silently tolerate
        it either."""
        conn = db.connect(":memory:")

        with pytest.raises(UnsupportedMigrationShapeError) as excinfo:
            schema._canonical_schema_sha256_after(conn, 20, "DROP TABLE strategy_designs;")

        assert "table strategy_designs" in str(excinfo.value)

    def test_creating_an_object_the_live_database_already_carries_is_refused(self) -> None:
        """The collision case, reachable on a blessed/adopted database:
        the live schema carries an acknowledged deviation that happens to
        pre-create the very object the new migration creates. The scratch
        replay knows nothing about it, so it lands in `new_rows` while
        `live_rows` already holds it -- again two rows for one identity."""
        conn = db.connect(":memory:")
        # Stand in for an acknowledged deviation: an object present in
        # the LIVE database but in no migration script.
        conn.execute("CREATE TABLE blessed_deviation_probe (id INTEGER PRIMARY KEY)")
        conn.commit()

        with pytest.raises(UnsupportedMigrationShapeError) as excinfo:
            schema._canonical_schema_sha256_after(
                conn, 20, "CREATE TABLE blessed_deviation_probe (id INTEGER PRIMARY KEY);"
            )

        assert "blessed_deviation_probe" in str(excinfo.value)

    def test_refusal_mutates_nothing_on_the_live_connection(self) -> None:
        """Mirrors `SchemaDowngradeError`'s no-mutation-before-raise
        discipline. The helper is called while
        `_build_ledgered_migration_script()` is still assembling SQL
        TEXT, so a raise here must leave the database byte-identical."""
        conn = db.connect(":memory:")
        version_before = schema.current_version(conn)
        hash_before = schema._canonical_schema_sha256(conn)
        tables_before = _table_names(conn)

        with pytest.raises(UnsupportedMigrationShapeError):
            schema._canonical_schema_sha256_after(conn, 20, self._ALTER_DDL)

        assert schema.current_version(conn) == version_before
        assert schema._canonical_schema_sha256(conn) == hash_before
        assert _table_names(conn) == tables_before

    def test_purely_additive_ddl_is_unaffected_by_the_guard(self) -> None:
        """The guard must not cost the shapes that already worked. A
        brand-new table AND the dominant trigger-on-an-earlier-table
        shape both still hash, and still match what the live connection
        reports after the same DDL runs for real."""
        for extra_ddl in (
            "CREATE TABLE guard_probe_new_table (id INTEGER PRIMARY KEY);",
            (
                "CREATE TRIGGER guard_probe_trigger BEFORE UPDATE ON candidates "
                "WHEN NEW.state != OLD.state BEGIN SELECT 1; END;"
            ),
        ):
            conn = db.connect(":memory:")

            precomputed_hash = schema._canonical_schema_sha256_after(conn, 20, extra_ddl)

            conn.executescript(extra_ddl)
            conn.commit()
            assert precomputed_hash == schema._canonical_schema_sha256(conn)

    def test_migration_019_itself_still_ledgers_on_a_fresh_database(self) -> None:
        """The guard sits on the ONLY path that writes a `schema_
        migrations` row for version >= 19, so the end-to-end proof that
        it did not break real migration application belongs here and not
        only in the suite at large."""
        conn = db.connect(":memory:")

        # `>=`, not `==`: same forward-compatible reasoning as the two
        # classes above (change `campaign-tick-data-pinning`).
        assert schema.current_version(conn) >= 19
        recorded = conn.execute(
            "SELECT version, source FROM schema_migrations WHERE version = 19"
        ).fetchone()
        assert recorded == (19, "executed")


class TestCanonicalSchemaShaAfterTranslatesUnreplayableDDL:
    """Judgment Day round 1 on the guard commit, judge A, SUGGESTION:
    `_canonical_schema_sha256_after()` let a raw `sqlite3.Error` escape
    from its scratch `executescript(extra_ddl)`. Fail-closed (no wrong
    hash is produced), but it reached the operator as an opaque
    scratch-connection error rather than one naming the actual problem.

    CORRECTED (Judgment Day round 1 on this change, judge A): this
    docstring previously justified the change by claiming "every other
    `rtb.storage` failure mode is a `StorageError` subclass". That is
    FALSE -- `ingest.py:332` deliberately lets a raw
    `sqlite3.IntegrityError` propagate for the unregistered-binding
    FK-violation path, as `StrategyBindingMismatchError`'s own docstring
    documents. The honest justification is narrower and still holds:
    this particular error is one the CALLER can act on (their migration
    DDL cannot be pre-hashed), so naming it beats leaking the scratch
    connection's internal complaint.

    Control run BEFORE the translation existed, on `main` @ `6e6ece75`,
    all three against a live v19 database at `version=20`:

        CREATE TRIGGER ... ON <live-only table>  -> OperationalError, typed=False
        ALTER TABLE ... ADD COLUMN <existing>    -> OperationalError, typed=False
        CREATE TABEL <syntax error>              -> OperationalError, typed=False

    All three now raise `UnsupportedMigrationShapeError` with the
    original chained as `__cause__`. The chaining is the point: this
    translates, it does not mask -- a genuinely malformed migration must
    stay diagnosable."""

    def _live_only_object_conn(self) -> sqlite3.Connection:
        """A v19 database carrying an object no migration creates --
        the blessed/adopted deviation shape."""
        conn = db.connect(":memory:")
        conn.execute("CREATE TABLE live_only_probe (id INTEGER PRIMARY KEY)")
        conn.commit()
        return conn

    def test_ddl_referencing_a_live_only_object_raises_typed(self) -> None:
        conn = self._live_only_object_conn()

        with pytest.raises(UnsupportedMigrationShapeError):
            schema._canonical_schema_sha256_after(
                conn,
                20,
                "CREATE TRIGGER live_only_trigger BEFORE UPDATE ON live_only_probe "
                "BEGIN SELECT 1; END;",
            )

    def test_invalid_ddl_raises_typed_rather_than_a_raw_sqlite_error(self) -> None:
        conn = db.connect(":memory:")

        with pytest.raises(UnsupportedMigrationShapeError):
            schema._canonical_schema_sha256_after(conn, 20, "CREATE TABEL oops (id INTEGER);")

    def test_the_original_sqlite_error_is_chained_not_swallowed(self) -> None:
        """The masking risk this change could have introduced, pinned:
        a malformed migration must remain diagnosable. Both the chained
        `__cause__` and the message text must carry SQLite's own words."""
        conn = db.connect(":memory:")

        with pytest.raises(UnsupportedMigrationShapeError) as excinfo:
            schema._canonical_schema_sha256_after(
                conn, 20, "ALTER TABLE strategy_designs ADD COLUMN fingerprint TEXT;"
            )

        cause = excinfo.value.__cause__
        assert isinstance(cause, sqlite3.Error)
        assert "duplicate column name" in str(cause)
        assert "duplicate column name" in str(excinfo.value)

    def test_the_message_names_the_migration_and_the_replayed_prefix(self) -> None:
        conn = db.connect(":memory:")

        with pytest.raises(UnsupportedMigrationShapeError) as excinfo:
            schema._canonical_schema_sha256_after(conn, 20, "CREATE TABEL oops (id INTEGER);")

        message = str(excinfo.value)
        assert "migration 20" in message
        assert "below version 20" in message

    def test_the_message_does_not_overstate_the_replayed_prefix(self) -> None:
        """Judgment Day round 1, judge A: the message used to describe
        the scratch as "built from migrations 1..(version - 1)", a closed
        form the replay loop does not honour -- it replays what
        `MIGRATIONS` actually contains and stops there. At `version=25`
        against a tuple reaching only 19, that phrasing claimed a
        1..24 prefix that never ran."""
        conn = db.connect(":memory:")
        overshoot = schema.latest_version() + 6

        with pytest.raises(UnsupportedMigrationShapeError) as excinfo:
            schema._canonical_schema_sha256_after(
                conn, overshoot, "CREATE TABEL oops (id INTEGER);"
            )

        message = str(excinfo.value)
        assert f"1..{overshoot - 1}" not in message
        assert f"below version {overshoot}" in message

    def test_the_message_does_not_claim_an_exhaustive_cause_list(self) -> None:
        """Judgment Day round 1, both judges: `except sqlite3.Error` also
        catches failures of the scratch CONNECTION (SQLITE_NOMEM, I/O)
        rather than of the DDL text, so the message's original "Either
        the DDL references ... or it is not valid ..." misdescribed a
        transient resource fault as a permanent authoring defect. The
        wording must stay non-exhaustive."""
        conn = db.connect(":memory:")

        with pytest.raises(UnsupportedMigrationShapeError) as excinfo:
            schema._canonical_schema_sha256_after(conn, 20, "CREATE TABEL oops (id INTEGER);")

        message = str(excinfo.value)
        assert "Either" not in message
        assert "likely" in message.lower()
        assert "__cause__" in message

    def test_a_failure_replaying_our_own_migrations_is_NOT_translated(self) -> None:
        """Scope boundary, and the reason the `try` wraps exactly one
        statement. The replay loop runs THIS codebase's own committed
        migrations; a failure there is an internal defect, not a
        caller-supplied shape this helper may reinterpret. Translating it
        would dress a real bug up as a migration-authoring mistake.

        Verified structurally rather than by corrupting `MIGRATIONS`:
        the INNER `try` -- the one whose handler translates -- must
        contain the `extra_ddl` execution and must NOT contain the replay
        loop. Isolated by taking everything before the translating
        handler and then splitting on the LAST `try:` in it; the function
        has two `try` blocks (the outer one only guarantees
        `scratch.close()`), and matching the first would wrongly sweep in
        the replay loop.

        TIGHTENED (Judgment Day round 1 on this change, judge A): this
        first asserted `"prior_sql_script" not in inner_try_body`, which
        keys the guarantee to a VARIABLE NAME -- renaming that loop
        variable would let the replay loop drift inside the translating
        `try` while this test stayed green. It now asserts the body is
        EXACTLY the one statement, which no rename can satisfy."""
        source = inspect.getsource(schema._canonical_schema_sha256_after)
        before_handler = source.split("except sqlite3.Error", 1)[0]
        inner_try_body = before_handler.rsplit("try:", 1)[1]

        assert inner_try_body.strip() == "scratch.executescript(extra_ddl)"

    def test_translation_does_not_disturb_the_additive_path(self) -> None:
        """Non-regression: DDL that replays cleanly still returns the
        hash the live database actually reports afterwards."""
        conn = db.connect(":memory:")
        extra_ddl = "CREATE TABLE translation_probe (id INTEGER PRIMARY KEY);"

        precomputed_hash = schema._canonical_schema_sha256_after(conn, 20, extra_ddl)

        conn.executescript(extra_ddl)
        conn.commit()
        assert precomputed_hash == schema._canonical_schema_sha256(conn)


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

    def test_migration_019_is_present_in_the_ledger(self) -> None:
        # `in`, not `[-1][0] ==`: mirrors `test_storage_schema_migration_
        # 018.py`'s own forward-compatible pattern -- a fresh connection
        # always migrates to `latest_version()`, which keeps advancing as
        # later migrations (020's tick-dataset pin, change
        # `campaign-tick-data-pinning`) are appended. This assertion's
        # expectation legitimately changed when migration 020 was appended
        # (was `schema.MIGRATIONS[-1][0] == 19`).
        assert (19, schema._MIGRATION_019_SCHEMA_MIGRATIONS_LEDGER) in schema.MIGRATIONS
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
        # `latest_version() + 1`, not a literal `20`: a fresh connection
        # always migrates all the way to `latest_version()`, which keeps
        # advancing as later migrations (020's tick-dataset pin, change
        # `campaign-tick-data-pinning`) are appended -- this expectation
        # legitimately changed when migration 020 was appended (was
        # `list(range(1, 20))`).
        assert [row[0] for row in rows] == list(range(1, schema.latest_version() + 1))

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
        `(source='executed') = (version>=19)` is a BICONDITIONAL whose
        floor is version 19 -- no row below 19 may ever claim
        `'executed'`, and 19 is the first version that must (020 and
        later must too) -- which is exactly what "self-reported
        genesis" means here. No row below 19 ever claims to attest its
        own genesis: every one of them is `'backfilled'`, proving
        schema equivalence only, never execution history."""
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

        # `target_version=19` explicit (change `campaign-tick-data-
        # pinning`): this test is specifically about migration 19's own
        # verify-then-adopt logic -- an unbounded call would now continue
        # on to 20 (migration 020) since that is the latest version.
        result = schema.apply_migrations(adopted_conn, target_version=19)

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
        # `target_version=19` explicit -- same reasoning as
        # `test_matching_v18_database_is_adopted` above.
        result = schema.apply_migrations(reopened, target_version=19)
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

        # `target_version=19` explicit -- same reasoning as
        # `TestVerifyThenAdoptMatchingSchema` above (change
        # `campaign-tick-data-pinning`).
        result = schema.apply_migrations(
            tampered_conn, adopt_mismatched_schema=True, target_version=19
        )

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


class TestConcurrentMigration019RaceNonRegression:
    """Task 5.1 (PR1b): mirrors `TestConcurrentColdStartMigrationRace`
    (`test_storage_db_resilience.py:326`, Judgment Day forensic R1 fix)
    for migration 019 specifically, exactly as task 5.1 specifies: a
    loser whose `current_version()` first read is stale (monkeypatch)
    races against a concurrent winner that has ALREADY committed 019,
    including its own ledger row. The required outcome (task 5.1,
    R2-C7): the loser no-ops -- no exception, no duplicate/missing
    ledger row for version 19.

    ADVERSARIAL FINDING (originally reproduced against unmodified PR1a
    `schema.py`, with no monkeypatch target other than
    `current_version` itself -- not a test-authoring artifact): this
    required assertion USED TO FAIL.
    `_build_ledgered_migration_script()` called
    `_migration_019_backfill_sql()`, which performed its own,
    UNPROTECTED live `_canonical_schema_sha256(conn)` read and
    match/mismatch decision -- OUTSIDE the `try/except` block that
    wraps `executescript()`, which is where the existing R1 re-check
    logic lives. When the winner's commit landed between the loser's
    stale `current_version()` read and the loser's OWN backfill hash
    read (a real, reachable interleaving for two independent OS
    processes -- nothing serializes those two reads), the loser
    observed a live schema that already included `schema_migrations`
    itself, which a plain 1..18 replay never has -- an inevitable,
    spurious MISMATCH -- and raised `SchemaAttestationMismatchError`
    directly to the caller, never reaching the `executescript()`/
    re-check path at all. This contradicted design.md Decision 3's
    "TOCTOU with a racer is benign -- the loser's script fails at
    CREATE TABLE and takes the existing re-check path" and Decision
    5's concurrency-safety story, both of which assume the ONLY thing
    that can race is the DDL/CREATE TABLE step -- not true for
    migration 019, whose backfill-decision read raced independently
    of, and strictly before, that step, with no lock protecting it.

    Per this apply batch's original, explicit PR1b scope ("adversarial
    TESTS ONLY... production code from PR1a must be untouched"), this
    test asserted the REQUIRED behavior and was originally left FAILING
    rather than weakened to match the observed (incorrect) behavior.

    FIXED (JD4, Judgment Day round 1, `rtb-storage-attestation-pr2`):
    the production change this docstring originally called out of
    scope has since landed on this same branch, in
    `_build_ledgered_migration_script()` (`schema.py`) -- script
    construction (including the backfill hash comparison) now lives
    INSIDE the `try` block that already holds the cold-start re-check,
    so a concurrent winner's commit lands in the SAME protected path
    instead of raising before it is ever reached. This test's
    assertion is unchanged and now PASSES."""

    def test_loser_no_ops_with_no_duplicate_or_missing_ledger_row_for_19(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conn = _build_raw_v18_database()

        # Simulate the CONCURRENT WINNER: a full, real apply_migrations()
        # call that takes this exact connection from v18 all the way to
        # 19, including the verify-then-adopt backfill and 19's own
        # ledger row -- exactly what a genuinely concurrent process
        # would have left behind by the time the loser gets to it.
        # `target_version=19` explicit (change `campaign-tick-data-
        # pinning`): this test is specifically about migration 19's own
        # ledger race, so the winner must stop AT 19 -- an unbounded call
        # would now continue on to 20 (migration 020) since that is the
        # latest version, which is not what this scenario simulates.
        winner_result = schema.apply_migrations(conn, target_version=19)
        assert winner_result == 19
        winner_row = conn.execute(
            "SELECT script_sha256, schema_sha256, applied_at_utc, source "
            "FROM schema_migrations WHERE version = 19"
        ).fetchone()
        assert winner_row is not None

        real_current_version = schema.current_version
        call_count = {"n": 0}

        def stale_first_read(c: sqlite3.Connection) -> int:
            call_count["n"] += 1
            if call_count["n"] == 1:
                # The LOSER's own pre-loop read: stale, believes the
                # database is still at v18 (migration 19 still
                # pending), even though a concurrent winner already
                # committed it.
                return 18
            return real_current_version(c)

        monkeypatch.setattr(schema, "current_version", stale_first_read)

        result = schema.apply_migrations(conn, target_version=19)

        assert result == 19
        assert real_current_version(conn) == 19

        rows = conn.execute(
            "SELECT script_sha256, schema_sha256, applied_at_utc, source "
            "FROM schema_migrations WHERE version = 19"
        ).fetchall()
        # No duplicate, no missing row: exactly one row for version 19,
        # byte-identical to what the winner alone committed -- the
        # loser's own attempted INSERT never happened.
        assert rows == [winner_row]

    def test_r1_cold_start_shape_for_migrations_1_through_18_unchanged_with_target_19(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Task 5.2: the pre-existing R1 no-op path
        (`test_storage_db_resilience.py::TestConcurrentColdStartMigrationRace
        ::test_loser_path_no_ops_to_latest_version_instead_of_raising`,
        exact shape: a single migration -- 001 -- applied out-of-band
        by a 'winner', then a loser whose `current_version()` first
        read is stale) still passes UNMODIFIED when driven all the way
        to `target_version=19` instead of stopping at `target_version=1`
        -- proving the ledger's addition does not regress the
        pre-019 race behavior. Unlike the Phase 5.1 scenario above, no
        concurrent process has touched migration 19 (or the ledger) at
        all here, so migration 19's own backfill/adoption logic runs
        exactly once, from a genuinely-pending state -- this is the
        SAFE interleaving Decision 3 describes, not the one Phase 5.1
        found unsafe."""
        conn = sqlite3.connect(":memory:", isolation_level=None)
        conn.execute("PRAGMA foreign_keys = ON")

        winner_script = (
            f"BEGIN IMMEDIATE;\n{schema._MIGRATION_001_INITIAL_SCHEMA}\n"
            "PRAGMA user_version = 1;\nCOMMIT;"
        )
        conn.executescript(winner_script)
        assert schema.current_version(conn) == 1

        real_current_version = schema.current_version
        call_count = {"n": 0}

        def stale_first_read(c: sqlite3.Connection) -> int:
            call_count["n"] += 1
            if call_count["n"] == 1:
                return 0
            return real_current_version(c)

        monkeypatch.setattr(schema, "current_version", stale_first_read)

        result = schema.apply_migrations(conn, target_version=19)

        assert result == 19
        assert real_current_version(conn) == 19
        # Migration 1's own tables exist exactly once -- the loser's
        # re-attempt of migration 1 rolled back cleanly and the
        # existing re-check picked up where the winner left off, same
        # as the original R1 test, just continuing all the way to 19
        # instead of stopping at 1.
        tables = _table_names(conn)
        assert {"strategies", "backtests", "deals", "baselines"} <= tables
        ledger_versions = [
            row[0]
            for row in conn.execute(
                "SELECT version FROM schema_migrations ORDER BY version"
            ).fetchall()
        ]
        assert ledger_versions == list(range(1, 20))
        sources = dict(conn.execute("SELECT version, source FROM schema_migrations").fetchall())
        assert all(sources[v] == "backfilled" for v in range(1, 19))
        assert sources[19] == "executed"


class TestBlessOverridePath:
    """Task 6.1 (PR1b): forensic detail on the bless-override path that
    task 3.2's `_migration_019_backfill_sql()` already implements --
    PR1a only smoke-tested that this path does not raise
    (`TestVerifyThenAdoptMismatchedSchema.
    test_bless_override_records_the_drift_instead_of_refusing`). This
    class proves WHAT it records: rows 1..17 backfilled (replay
    lineage hashes, same as the match path), row 18 specifically
    `'blessed'` carrying the OBSERVED live hash -- and that this
    observed hash is provably DIFFERENT from the replay hash the match
    path would have used, so a blessed genesis is forensically
    distinguishable from an honestly-matched one, not merely a
    cosmetic label (R2-C7)."""

    @staticmethod
    def _build_tampered_v18_database() -> sqlite3.Connection:
        tampered_conn = _build_raw_v18_database()
        tampered_conn.execute("CREATE INDEX idx_r2c7_pr1b_tamper ON strategies (strategy_id)")
        tampered_conn.commit()
        return tampered_conn

    def test_bless_backfills_1_through_17_and_blesses_18_with_observed_hash(self) -> None:
        tampered_conn = self._build_tampered_v18_database()
        replay_hash_v18 = schema._replay_migrations_1_through_18()[-1]
        observed_hash_v18 = schema._canonical_schema_sha256(tampered_conn)
        # The whole point of 'blessed': the observed live hash the
        # operator is acknowledging must actually diverge from the
        # clean replay hash -- otherwise there would be nothing to
        # bless (the match path would have applied instead), and a
        # 'blessed' row that happened to carry the replay hash would be
        # a cosmetically-labelled row, not a forensically
        # distinguishable one.
        assert observed_hash_v18 != replay_hash_v18

        # `target_version=19` explicit -- same reasoning as
        # `TestVerifyThenAdoptMatchingSchema` above (change
        # `campaign-tick-data-pinning`).
        result = schema.apply_migrations(
            tampered_conn, adopt_mismatched_schema=True, target_version=19
        )

        assert result == 19
        raw_rows = tampered_conn.execute(
            "SELECT version, source, schema_sha256 FROM schema_migrations"
        ).fetchall()
        by_version = {version: (source, schema_hash) for version, source, schema_hash in raw_rows}

        assert len(by_version) == 19
        assert all(by_version[version][0] == "backfilled" for version in range(1, 18))
        assert by_version[18][0] == "blessed"
        assert by_version[18][1] == observed_hash_v18
        assert by_version[18][1] != replay_hash_v18
        assert by_version[19][0] == "executed"

    def test_bless_backfilled_rows_1_through_17_use_replay_lineage_hashes(self) -> None:
        """Rows 1..17 are unaffected by the drift at 18 -- they still
        carry the clean replay's own per-version lineage hashes, exactly
        as the match path would have recorded, because the divergence
        is specifically at version 18's own schema state, not earlier."""
        tampered_conn = self._build_tampered_v18_database()
        lineage_hashes = schema._replay_migrations_1_through_18()

        schema.apply_migrations(tampered_conn, adopt_mismatched_schema=True)

        stored = dict(
            tampered_conn.execute(
                "SELECT version, schema_sha256 FROM schema_migrations WHERE version < 18"
            ).fetchall()
        )
        for i, (version, _sql_script) in enumerate(schema.MIGRATIONS[:17]):
            assert stored[version] == lineage_hashes[i]


class TestOverrideKwargNeverAmbient:
    """Tasks 6.2-6.3 (PR1b): the override is a DELIBERATE, reviewable,
    one-shot API keyword argument (design decision 3) -- never an
    ambient/process-wide mechanism. `db.connect()` must never pass the
    kwarg (source-scan, not behavioral: it is the kwarg's ABSENCE from
    that specific call site that is the guarantee), and no environment
    variable may influence `apply_migrations()` at all -- guarding
    against a future silent regression toward the rejected
    ambient-config design (design.md Decision 3: "an env var is
    ambient, process-wide, sticky, and invisible to review; System A
    runs unattended, so a lingering env var would silently bless every
    future drift")."""

    def test_db_connect_source_never_passes_the_override_kwarg(self) -> None:
        source = inspect.getsource(db.connect)
        assert "adopt_mismatched_schema" not in source

    def test_no_environment_variable_influences_apply_migrations(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Every plausible env-var name a future contributor might wire
        up is set (both an upper-case and a lower-case truthy spelling)
        against a genuinely mismatched v18 database; `apply_migrations()`
        must still raise `SchemaAttestationMismatchError` exactly as it
        would with a totally clean environment, proving none of them has
        any effect on the default (non-adopting) behavior."""
        plausible_names = [
            "RTB_ADOPT_MISMATCHED_SCHEMA",
            "ADOPT_MISMATCHED_SCHEMA",
            "RTB_STORAGE_ADOPT_MISMATCHED_SCHEMA",
            "RTB_SCHEMA_ATTESTATION_OVERRIDE",
            "RTB_FORCE_ADOPT",
        ]
        for name in plausible_names:
            monkeypatch.setenv(name, "1")
            monkeypatch.setenv(name.lower(), "true")

        tampered_conn = TestBlessOverridePath._build_tampered_v18_database()
        with pytest.raises(SchemaAttestationMismatchError):
            schema.apply_migrations(tampered_conn)
        assert schema.current_version(tampered_conn) == 18
        assert "schema_migrations" not in _table_names(tampered_conn)


class TestWriteOnceAcrossAllSourceKinds:
    """Task 7.1 (PR1b): PR1a's structural write-once tests
    (`TestSchemaMigrationsLedgerStructure`) only exercised a
    `'backfilled'` row (version 1 on a fresh connect). The `no_update`/
    `no_delete` triggers fire on the TABLE, not on any particular
    `source` value -- this proves that explicitly for all three source
    kinds the CHECK admits (`'backfilled'`, `'blessed'`, `'executed'`);
    a trigger that somehow only guarded one source literal would be a
    silent gap in this write-once guarantee (R2-C7)."""

    def test_update_refused_for_backfilled_row(self, conn: sqlite3.Connection) -> None:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE schema_migrations SET applied_at_utc = '2099-01-01T00:00:00Z' "
                "WHERE version = 1"
            )

    def test_delete_refused_for_backfilled_row(self, conn: sqlite3.Connection) -> None:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM schema_migrations WHERE version = 1")

    def test_update_refused_for_executed_row(self, conn: sqlite3.Connection) -> None:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE schema_migrations SET applied_at_utc = '2099-01-01T00:00:00Z' "
                "WHERE version = 19"
            )

    def test_delete_refused_for_executed_row(self, conn: sqlite3.Connection) -> None:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM schema_migrations WHERE version = 19")

    def test_update_refused_for_blessed_row(self) -> None:
        tampered_conn = TestBlessOverridePath._build_tampered_v18_database()
        schema.apply_migrations(tampered_conn, adopt_mismatched_schema=True)
        with pytest.raises(sqlite3.IntegrityError):
            tampered_conn.execute(
                "UPDATE schema_migrations SET applied_at_utc = '2099-01-01T00:00:00Z' "
                "WHERE version = 18"
            )

    def test_delete_refused_for_blessed_row(self) -> None:
        tampered_conn = TestBlessOverridePath._build_tampered_v18_database()
        schema.apply_migrations(tampered_conn, adopt_mismatched_schema=True)
        with pytest.raises(sqlite3.IntegrityError):
            tampered_conn.execute("DELETE FROM schema_migrations WHERE version = 18")


class TestMigrations007Through018GoldenHashUnaffected:
    """Task 7.2 (PR1b): migration 019's addition must not have touched
    migrations 001-018's own constant text -- including the write-once
    triggers those migrations already define (`design_json` immutable
    in 016, `terminal_immutable`/state-integrity triggers in 011/012,
    `fingerprint` immutable in 018). Rather than re-running each of
    those migrations' own dedicated behavioral test files here
    (already covered by the full-suite gate, task 7.3), this proves
    byte-identity directly: `schema._script_sha256()` over each of
    007-018's raw constants must still equal the golden hashes already
    pinned in `test_storage_schema_migration_018.py` (the SOURCE OF
    TRUTH for this full chain, duplicated here only for this ledger's
    own cross-check, per the same convention `test_
    ledger_rows_1_through_6...` above already established for
    001-006) -- no diff expected in migrations 1-18's constant text."""

    _GOLDEN_007_018 = {
        7: "07b8296533a4ed57a28e5062975914f2d410fd39a32702ffc7e5fa1ba2e1a37f",
        8: "2899807be0c707e0982e02a71234d6d949360277c25a304406e836a20c899fa8",
        9: "2c2b0788774dfc001a77efb0f1826dc8eced141534a5cea91f40a7f394ec5c0c",
        10: "ab15fad7df28653d1af5c633eb83e1aac29d82e75b957c59d07a1cdd123200ea",
        11: "a3037b50cc86dd02984c18b826ffabaeb8115e3e5a7cc7ee71f2e9e275c57746",
        12: "427d7b6d0ffad82ffbaab92d4249c7dcd8b4a79f0305daa9a2725f806384846f",
        13: "126dda6c32d67e2d56069cf39d2460e5585a9e8074731f6be03ffa1fee7d07b9",
        14: "920188dec2b0652d803ab9ff499f9c91f450f6407b8ec9ad84b6799bf063ca8e",
        15: "cf24cb3f26f6cca7a95ee6e551563c55282e7044cb32f9dd73930fa388ef7547",
        16: "e8e5205264b82d10a499f046cec922708464ff99080de6795be6439031f521c3",
        17: "6086b3ce6eee48dd8411f2dd6247614a62bc20fa7692e97ed94271821595bda2",
        18: "b29eaef312a8254e4b6c8111424d9f920398e3a3631208dd65a2bc71813b42ef",
    }

    def test_script_sha256_matches_existing_golden_hashes_007_through_018(self) -> None:
        constants_by_version = dict(schema.MIGRATIONS)
        for version, golden in self._GOLDEN_007_018.items():
            assert schema._script_sha256(constants_by_version[version]) == golden

    def test_ledger_rows_7_through_18_cross_check_against_golden_hashes(
        self, conn: sqlite3.Connection
    ) -> None:
        """The ACTUAL ledger rows this codebase writes for versions
        7-18 on a fresh connect (all `'backfilled'`, per bootstrap
        honesty), not merely the hashing primitive in isolation."""
        rows = dict(
            conn.execute(
                "SELECT version, script_sha256 FROM schema_migrations WHERE version >= 7"
            ).fetchall()
        )
        for version, golden in self._GOLDEN_007_018.items():
            assert rows[version] == golden


class TestMigration019GoldenHashPin:
    """JD-R3 (Judgment Day round 2, `rtb-storage-attestation-pr2`,
    R2-C7): design.md's own plan (design.md:124) called for migration
    019 to be golden-pinned exactly like every other entry in
    `MIGRATIONS` -- migrations 001-006 are pinned above and in
    `test_storage_schema_migration_006.py`, and 007-018 are pinned by
    `_GOLDEN_007_018` above. Migration 019 itself was the ONE entry
    left unpinned. Without this pin, a later edit to `_MIGRATION_019_
    SCHEMA_MIGRATIONS_LEDGER` -- including a comment-only edit -- would
    silently invalidate row 19's `script_sha256` on every already-
    migrated database, and `verify_migration_attestation()` would then
    raise for all of them, while this test suite stayed green."""

    # ROTATED ONCE, deliberately, on 2026-07-27 (change
    # `rtb-storage-migration-comment-accuracy`). The pin below did
    # exactly the job this class's docstring describes: it caught a
    # comment-only edit to `_MIGRATION_019_SCHEMA_MIGRATIONS_LEDGER`
    # and refused to let it pass silently.
    #
    # The edit was accepted anyway, because the comment it corrected
    # was FALSE -- it described `(source='executed') = (version >= 19)`
    # as pinning 19 as "the one and only version ever permitted to
    # claim 'executed'", when the biconditional in fact REQUIRES every
    # version >= 19 to claim it. The rotation was safe at this moment
    # and only at this moment: `db.connect()` defaults to `":memory:"`
    # and no `.db`/`.sqlite` file is tracked in this repository, so as
    # far as the repository can attest, no durable database had yet
    # written a version-19 ledger row carrying the previous hash.
    #
    # Read that as the scoped inference it is. The repository cannot
    # prove the negative: `rtb.api.__main__._init_db()` creates a real
    # file-backed database at an operator-supplied `--db` path, and
    # such a file lives outside version control. Any database that DOES
    # carry the old hash will now fail `verify_migration_attestation()`
    # permanently -- ledger rows are write-once by trigger and a
    # script-hash mismatch has no `adopt_mismatched_schema` equivalent.
    # That failure would be the ledger working, not a bug.
    #
    # DO NOT treat this as a reusable recipe. Once real research
    # databases exist, rotating a migration hash stops being free, and
    # the precondition above must be re-verified before anyone repeats
    # it -- not assumed because there is now a precedent for it.
    #
    # Previous value, kept so the rotation is auditable rather than
    # merely asserted:
    #   b7410971fefaaca8eed0285150482ba405c09247e5e9d89a15409724c35e6a7e
    _MIGRATION_019_GOLDEN_SHA256 = (
        "741096a83fc76000a011b8f1ed2904b5c9cf8282ee5c4c796a8fc8ee3e132698"
    )

    def test_script_sha256_matches_golden_hash_019(self) -> None:
        assert (
            schema._script_sha256(schema._MIGRATION_019_SCHEMA_MIGRATIONS_LEDGER)
            == self._MIGRATION_019_GOLDEN_SHA256
        )

    def test_ledger_row_19_cross_checks_against_golden_hash(
        self, conn: sqlite3.Connection
    ) -> None:
        """The ACTUAL ledger row this codebase writes for version 19 on
        a fresh connect (`source='executed'`, per bootstrap honesty),
        not merely the hashing primitive in isolation."""
        row = conn.execute(
            "SELECT script_sha256 FROM schema_migrations WHERE version = 19"
        ).fetchone()
        assert row[0] == self._MIGRATION_019_GOLDEN_SHA256
