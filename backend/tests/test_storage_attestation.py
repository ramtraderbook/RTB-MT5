"""Tests for `rtb.storage.attestation.verify_migration_attestation()`
(change `rtb-storage-migration-attestation`, audit finding R2-C7, PR2).

Covers: clean-match verdict on a freshly migrated database (task 9.1),
the `'verified-blessed-genesis'` verdict against a database adopted via
`adopt_mismatched_schema=True` (task 9.2), post-commit tamper detection
via `MigrationLedgerMismatchError` (task 9.3), the ledger-absent
pre-019 outcome reported distinctly rather than conflated with
`'verified'` (task 9.4), and the structural guarantee that this
function is never called implicitly from `db.connect()` or
`schema.apply_migrations()` (task 9.5). Migration-019 ledger/backfill/
bless machinery itself is PR1a/PR1b's own scope
(`test_storage_schema_migration_019.py`) -- this file exercises only
the explicit audit entry point built on top of it.
"""

from __future__ import annotations

import dataclasses
import inspect
import sqlite3

import pytest

from rtb.storage import db, schema
from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.errors import MigrationLedgerMismatchError


def _build_raw_v18_database() -> sqlite3.Connection:
    """A raw connection at `PRAGMA user_version` 18, built by replaying
    migrations 1..18 exactly like a genuine pre-ledger production
    database would look -- mirrors `test_storage_schema_migration_019.
    py::_build_raw_v18_database` exactly, duplicated locally per this
    codebase's own cross-test-module-import-avoidance convention (see
    that file's golden-hash comment for the precedent), deliberately
    NOT going through `apply_migrations()`/`db.connect()` so migration
    019 is still genuinely pending."""
    raw_conn = sqlite3.connect(":memory:")
    for version, sql_script in schema.MIGRATIONS:
        if version > 18:
            break
        raw_conn.executescript(sql_script)
        raw_conn.execute(f"PRAGMA user_version = {version}")
    raw_conn.commit()
    return raw_conn


def _build_tampered_v18_database() -> sqlite3.Connection:
    """A v18 database whose live schema deliberately diverges from a
    clean 1..18 replay -- mirrors `test_storage_schema_migration_019.
    py::TestBlessOverridePath._build_tampered_v18_database` exactly."""
    tampered_conn = _build_raw_v18_database()
    tampered_conn.execute("CREATE INDEX idx_r2c7_pr2_tamper ON strategies (strategy_id)")
    tampered_conn.commit()
    return tampered_conn


def _build_ledger_table_only_v0_database() -> sqlite3.Connection:
    """A connection where `schema_migrations` exists (created via the
    exact migration-019 DDL constant, never through `apply_migrations()`)
    but carries zero rows, and `PRAGMA user_version` is still its
    default of 0 -- the incoherent shape JD-R2 exercises: the
    ledger-absent early return is skipped (the table exists), the
    coverage gate passes vacuously (`versions_present == [] ==
    expected_versions == list(range(1, 1))`), and the subsequent replay
    call used to crash with a bare `IndexError` instead of raising
    `MigrationLedgerMismatchError`."""
    conn = sqlite3.connect(":memory:")
    conn.executescript(schema._MIGRATION_019_SCHEMA_MIGRATIONS_LEDGER)
    conn.commit()
    assert schema.current_version(conn) == 0
    return conn


class TestVerifiedCleanMatch:
    """Task 9.1: clean-match verdict on a freshly migrated database."""

    def test_freshly_migrated_database_reports_verified(self) -> None:
        conn = db.connect(":memory:")

        report = verify_migration_attestation(conn)

        assert report.verdict == "verified"
        # Forward-compatible (change `campaign-tick-data-pinning`, migration
        # 020): `db.connect()` always migrates to `latest_version()`, and
        # `_build_ledgered_migration_script()`'s own docstring states the
        # ledger INSERT is appended generically for EVERY version >= 19,
        # not special-cased to 19 -- so `executed_count` is one row per
        # version from 19 through `latest_version()` inclusive, and
        # `backfilled_count` stays pinned at 18 (versions 1..18, which
        # migration 019's one-shot adoption always backfills regardless of
        # how many later migrations have since landed).
        assert report.schema_version == schema.latest_version()
        assert report.executed_count == schema.latest_version() - 18
        assert report.backfilled_count == 18
        assert report.blessed_count == 0

    def test_report_is_frozen(self) -> None:
        conn = db.connect(":memory:")
        report = verify_migration_attestation(conn)

        with pytest.raises(dataclasses.FrozenInstanceError):
            report.verdict = "verified-blessed-genesis"  # type: ignore[misc]


class TestVerifiedBlessedGenesis:
    """Task 9.2: the `'verified-blessed-genesis'` verdict against a
    database adopted via `adopt_mismatched_schema=True`."""

    def test_bless_adopted_database_reports_verified_blessed_genesis(self) -> None:
        tampered_conn = _build_tampered_v18_database()
        # `target_version=19` explicit (change `campaign-tick-data-
        # pinning`): this test is specifically about the blessed-genesis
        # verdict at migration 019's own adoption boundary -- an unbounded
        # call would now continue on to 20 (migration 020), which is a
        # different, unrelated scenario this test does not cover.
        adopted_version = schema.apply_migrations(
            tampered_conn, adopt_mismatched_schema=True, target_version=19
        )
        assert adopted_version == 19

        report = verify_migration_attestation(tampered_conn)

        assert report.verdict == "verified-blessed-genesis"
        assert report.schema_version == 19
        assert report.blessed_count == 1
        assert report.backfilled_count == 17
        assert report.executed_count == 1

    def test_verified_blessed_genesis_is_distinguishable_from_plain_verified(self) -> None:
        clean_conn = db.connect(":memory:")
        clean_report = verify_migration_attestation(clean_conn)

        tampered_conn = _build_tampered_v18_database()
        # `target_version=19` explicit -- same reasoning as
        # `test_bless_adopted_database_reports_verified_blessed_genesis`
        # above.
        schema.apply_migrations(tampered_conn, adopt_mismatched_schema=True, target_version=19)
        blessed_report = verify_migration_attestation(tampered_conn)

        assert clean_report.verdict == "verified"
        assert blessed_report.verdict == "verified-blessed-genesis"
        assert clean_report.verdict != blessed_report.verdict


class TestBlessedGenesisScopedToRecordedDeviation:
    """JD1 (Judgment Day round 1, `rtb-storage-attestation-pr2`): a
    blessed genesis must excuse ONLY the specific, acknowledged
    deviation recorded on the ledger's version-19 row at adoption time
    -- never an arbitrary LATER one. Before this fix,
    `verify_migration_attestation()` decided `'verified-blessed-
    genesis'` on a bare `blessed_count > 0` row count, so ANY later
    live-schema corruption on an already-blessed database passed
    silently as `'verified-blessed-genesis'` instead of raising."""

    def test_blessed_database_drifted_after_adoption_raises(self) -> None:
        tampered_conn = _build_tampered_v18_database()
        schema.apply_migrations(tampered_conn, adopt_mismatched_schema=True)

        # A SECOND, LATER, unacknowledged drift -- distinct from the
        # one `adopt_mismatched_schema=True` blessed above. Reproduces
        # the JD1 finding exactly: dropping a write-once trigger
        # installed by migration 018 must still be caught even though
        # this database already carries a `source='blessed'` row.
        tampered_conn.execute("DROP TRIGGER strategy_designs_fingerprint_immutable")
        tampered_conn.commit()

        with pytest.raises(MigrationLedgerMismatchError):
            verify_migration_attestation(tampered_conn)

    def test_undrifted_blessed_database_still_reports_verified_blessed_genesis(
        self,
    ) -> None:
        tampered_conn = _build_tampered_v18_database()
        # `target_version=19` explicit -- same reasoning as
        # `TestVerifiedBlessedGenesis` above (change
        # `campaign-tick-data-pinning`).
        schema.apply_migrations(tampered_conn, adopt_mismatched_schema=True, target_version=19)

        report = verify_migration_attestation(tampered_conn)

        assert report.verdict == "verified-blessed-genesis"
        assert report.blessed_count == 1

    def test_same_drift_on_non_blessed_database_also_raises(self) -> None:
        """Sanity control: the same DROP as above, on a database that
        was NEVER blessed, already raised before this fix and must
        keep doing so -- this fix must not weaken that path."""
        conn = db.connect(":memory:")
        conn.execute("DROP TRIGGER strategy_designs_fingerprint_immutable")
        conn.commit()

        with pytest.raises(MigrationLedgerMismatchError):
            verify_migration_attestation(conn)


class TestBlessedDatabaseMissingVersion19Row:
    """JD-R1 (Judgment Day round 2, `rtb-storage-attestation-pr2`,
    R2-C7): the version-19 lookup on the blessed path used to be a bare
    `next(...)` generator with no `default=`, so a blessed ledger
    missing its version-19 row raised an untyped `StopIteration`
    instead of the documented `MigrationLedgerMismatchError`. Reachable
    through exactly the tamper class this module exists to report: drop
    `schema_migrations_no_delete`, delete row 19, set `PRAGMA
    user_version = 18` -- the coverage gate then computes
    `expected_versions = range(1, 19)` and passes (row 19 is simply no
    longer expected), `blessed_count` stays > 0 (row 18's own
    `source='blessed'` value), and the version-19 lookup finds
    nothing."""

    def test_blessed_ledger_missing_version_19_row_raises_typed_error(self) -> None:
        tampered_conn = _build_tampered_v18_database()
        # `target_version=19` explicit (change `campaign-tick-data-
        # pinning`): this test deliberately engineers a ledger missing
        # EXACTLY its version-19 row with `PRAGMA user_version` rolled
        # back to 18 -- an unbounded call would leave a version-20 row
        # behind too, which would make the coverage gate raise for an
        # unrelated reason (a version-20 row present on an 18-reporting
        # database) before ever reaching the version-19-specific check
        # this test targets.
        schema.apply_migrations(tampered_conn, adopt_mismatched_schema=True, target_version=19)
        assert schema.current_version(tampered_conn) == 19

        tampered_conn.execute("DROP TRIGGER schema_migrations_no_delete")
        tampered_conn.execute("DELETE FROM schema_migrations WHERE version = 19")
        tampered_conn.execute("PRAGMA user_version = 18")
        tampered_conn.commit()

        with pytest.raises(MigrationLedgerMismatchError) as exc_info:
            verify_migration_attestation(tampered_conn)

        assert "19" in str(exc_info.value)


class TestPostCommitTamperDetection:
    """Task 9.3: `MigrationLedgerMismatchError` is raised when a schema
    is tampered with post-migration, and the error communicates
    POST-COMMIT detection, not prevention."""

    def test_post_migration_alter_raises_migration_ledger_mismatch(self) -> None:
        conn = db.connect(":memory:")
        # This ALTER runs strictly AFTER apply_migrations() already
        # returned -- simulating a hand edit an audit call discovers
        # only later, not something apply_migrations() itself ever sees.
        conn.execute("CREATE INDEX idx_r2c7_pr2_post_commit_tamper ON strategies (strategy_id)")
        conn.commit()

        with pytest.raises(MigrationLedgerMismatchError):
            verify_migration_attestation(conn)

    def test_error_message_states_detection_not_prevention(self) -> None:
        conn = db.connect(":memory:")
        conn.execute("DROP INDEX idx_baselines_one_active_per_strategy")
        conn.commit()

        with pytest.raises(MigrationLedgerMismatchError) as exc_info:
            verify_migration_attestation(conn)

        message = str(exc_info.value)
        assert "already committed" in message
        assert "cannot undo" in message

    def test_error_docstring_also_states_post_commit_detection(self) -> None:
        """The typed error's own docstring (`errors.py`) must plainly
        say the same thing the message above says at the instance
        level -- a reader catching the type alone, without printing the
        message, must still learn this is detection, not prevention."""
        normalized = " ".join((MigrationLedgerMismatchError.__doc__ or "").split())
        assert "POST-COMMIT" in normalized
        assert "not prevention" in normalized


class TestLedgerAbsentOutcome:
    """Task 9.4: the ledger-absent outcome is reported distinctly, not
    conflated with `'verified'`."""

    def test_pre_019_database_reports_ledger_absent_not_verified(self) -> None:
        raw_conn = _build_raw_v18_database()

        report = verify_migration_attestation(raw_conn)

        assert report.verdict == "ledger-absent-pre-019"
        assert report.verdict != "verified"
        assert report.schema_version == 18
        assert report.executed_count == 0
        assert report.backfilled_count == 0
        assert report.blessed_count == 0

    def test_ledger_table_dropped_after_019_raises_instead_of_silent_ok(self) -> None:
        """A `user_version >= 19` database with NO ledger table at all
        should never happen through legitimate use (019 always creates
        the table atomically with the version bump) -- this simulates
        the table being dropped afterward and asserts the audit call
        raises rather than silently treating a missing ledger as fine
        just because `PRAGMA user_version` still reads 19."""
        conn = db.connect(":memory:")
        # `>=`, not `==`: a fresh connection now migrates past 19 (to 20,
        # change `campaign-tick-data-pinning`) -- this expectation
        # legitimately changed when migration 020 was appended. Still
        # `>= 19`, which is all this test's own scenario requires.
        assert schema.current_version(conn) >= 19
        conn.execute("DROP TABLE schema_migrations")
        conn.commit()

        with pytest.raises(MigrationLedgerMismatchError):
            verify_migration_attestation(conn)


class TestReplayThroughVersionBelowOne:
    """JD-R2 (Judgment Day round 2, `rtb-storage-attestation-pr2`,
    R2-C7): `_replay_canonical_hash_through(target_version)` delegates
    to `schema._replay_migrations_1_through(target_version)[-1]`, which
    is an EMPTY tuple whenever `target_version < 1` -- indexing `[-1]`
    on it used to raise a bare `IndexError` instead of the documented
    `MigrationLedgerMismatchError`. Reachable through a
    `schema_migrations` table present with zero rows on a `PRAGMA
    user_version == 0` database: the ledger-absent early return is
    guarded on `not ledger_exists` and is skipped, and the coverage
    gate compares two empty lists and passes."""

    def test_ledger_table_present_with_zero_rows_at_version_zero_raises(self) -> None:
        conn = _build_ledger_table_only_v0_database()

        with pytest.raises(MigrationLedgerMismatchError):
            verify_migration_attestation(conn)


class TestNeverCalledImplicitly:
    """Task 9.5: `verify_migration_attestation()` is never called
    implicitly from `db.connect()` or `schema.apply_migrations()`."""

    def test_db_connect_source_never_calls_verify_migration_attestation(self) -> None:
        source = inspect.getsource(db.connect)
        assert "verify_migration_attestation" not in source
        assert "attestation" not in source

    def test_db_module_never_imports_attestation(self) -> None:
        source = inspect.getsource(db)
        assert "attestation" not in source

    def test_apply_migrations_source_never_calls_verify_migration_attestation(self) -> None:
        """Design decision 6: `apply_migrations()`'s own internal
        live-vs-replay check (`SchemaAttestationMismatchError`, PR1a) is
        a SEPARATE mechanism from this explicit audit entry point --
        `apply_migrations()` never calls it either."""
        source = inspect.getsource(schema.apply_migrations)
        assert "verify_migration_attestation" not in source
