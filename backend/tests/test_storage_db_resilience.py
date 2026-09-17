"""RED tests for WU-5 (busy_timeout + migration-failure connection leak)
of `phase-4b-resilience-hardening` (Engram
`sdd/phase-4b-resilience-hardening/design` #2880, decision 4).

`rtb.storage.db.connect()` previously (a) never set `PRAGMA
busy_timeout`, so a concurrent writer hitting a locked database raised
`sqlite3.OperationalError: database is locked` immediately instead of
waiting a bounded amount of time for the lock to clear, and (b) leaked
the underlying `sqlite3.Connection` if `apply_migrations()` raised —
the connection was never closed on that failure path, so a failed
migration left an open file handle/lock behind.

These tests were written BEFORE the fix and are expected to FAIL (RED):
the busy_timeout test fails because the default `PRAGMA busy_timeout`
is `0`; the close-on-failure test fails because the pre-fix `connect()`
never closes the connection on the `apply_migrations()` exception path,
so operating on it afterward does NOT raise
`sqlite3.ProgrammingError`. Once `connect()` sets `PRAGMA busy_timeout`
and wraps `apply_migrations()` in `try/except: conn.close(); raise`,
both pass (GREEN).
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

import pytest

from rtb.storage import db, schema
from rtb.storage.errors import TransactionLockError


class TestBusyTimeoutIsSetOnConnect:
    """Spec `storage-transactions`, requirement "busy_timeout PRAGMA set
    on every connect" — transient lock contention retries instead of
    failing instantly.

    NOTE on RED-ness: `sqlite3.connect()`'s own `timeout` KEYWORD
    ARGUMENT defaults to `5.0` seconds and ALSO calls
    `sqlite3_busy_timeout()` internally, so `PRAGMA busy_timeout` reads
    back `5000` even without `connect()` issuing an explicit `PRAGMA
    busy_timeout = 5000` statement — the two simple checks below are
    therefore NOT a true RED/GREEN flip by themselves (they pass either
    way) and exist only to lock in the observable contract. The THIRD
    test below (`..._even_if_the_underlying_default_changes`) is the
    MANDATORY RED test: it forces the underlying `sqlite3.connect()`
    call to `timeout=0` (simulating any future/alternate code path that
    does not rely on the stdlib default) and asserts `db.connect()`
    still EXPLICITLY re-asserts `busy_timeout = 5000` — this fails
    (RED) against the pre-fix `connect()`, which never issues the
    PRAGMA itself and only ever inherited the stdlib default."""

    def test_connect_sets_busy_timeout_to_a_positive_value(self, tmp_path: Path) -> None:
        conn = db.connect(tmp_path / "busy_timeout_check.sqlite3")

        timeout_ms = conn.execute("PRAGMA busy_timeout").fetchone()[0]

        assert timeout_ms == 5000

    def test_connect_sets_busy_timeout_for_in_memory_connections_too(self) -> None:
        conn = db.connect(":memory:")

        timeout_ms = conn.execute("PRAGMA busy_timeout").fetchone()[0]

        assert timeout_ms == 5000

    def test_connect_explicitly_sets_busy_timeout_even_if_the_underlying_default_changes(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        original_connect = db.sqlite3.connect

        def zero_timeout_connect(path: str, **kwargs: object) -> sqlite3.Connection:
            # Simulate an underlying connection opened WITHOUT the
            # stdlib's default `timeout=5.0` kwarg contributing a
            # busy_timeout — forces `db.connect()`'s OWN behavior
            # (explicit PRAGMA or not) to be what determines the
            # outcome, isolating it from the stdlib default. `**kwargs`
            # forwards whatever else `db.connect()` passes (e.g.
            # `isolation_level=None`, change `phase-4b-resilience-hardening`
            # WU-1) unchanged — only `timeout` is forced to `0` here.
            return original_connect(path, timeout=0, **kwargs)

        monkeypatch.setattr(db.sqlite3, "connect", zero_timeout_connect)

        conn = db.connect(tmp_path / "explicit_busy_timeout_override.sqlite3")

        timeout_ms = conn.execute("PRAGMA busy_timeout").fetchone()[0]
        assert timeout_ms == 5000


class TestBusyTimeoutActuallyMakesAConcurrentWriterWait:
    """Runtime/behavioral proof (task 0.1's "transient lock contention
    retries, doesn't fail instantly") that the `busy_timeout` PRAGMA is
    not just SET but FUNCTIONALLY EFFECTIVE: a second connection
    attempting `BEGIN IMMEDIATE` while a first connection holds the
    write lock BLOCKS (retries internally) for approximately its
    configured `busy_timeout` window before raising
    `sqlite3.OperationalError: database is locked` — it does not fail
    immediately on the first lock check."""

    def test_locked_write_waits_close_to_its_busy_timeout_before_failing(
        self, tmp_path: Path
    ) -> None:
        db_path = tmp_path / "contention_check.sqlite3"
        holder = db.connect(db_path)
        waiter = db.connect(db_path)
        # Shorten the waiter's busy_timeout so the test is fast and
        # deterministic while still proving the wait-then-fail shape.
        waiter.execute("PRAGMA busy_timeout = 300")

        holder.execute("BEGIN IMMEDIATE")
        try:
            start = time.monotonic()
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                waiter.execute("BEGIN IMMEDIATE")
            elapsed = time.monotonic() - start
        finally:
            holder.rollback()

        # A busy_timeout=0 (or unset) connection fails in well under
        # 50ms; waiting close to the configured 300ms proves SQLite
        # actually retried instead of failing on the first check.
        assert elapsed >= 0.25


class TestConnectionClosedOnMigrationFailure:
    """Spec `storage-transactions`, requirement "Connection is closed on
    migration-failure path (not leaked)"."""

    def test_connect_closes_the_connection_when_apply_migrations_raises(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        captured: dict[str, sqlite3.Connection] = {}
        original_connect = db.sqlite3.connect

        def spy_connect(path: str, **kwargs: object) -> sqlite3.Connection:
            # `**kwargs` forwards whatever `db.connect()` passes (e.g.
            # `isolation_level=None`, change `phase-4b-resilience-hardening`
            # WU-1) unchanged — this spy only observes/captures the
            # resulting connection, it doesn't alter how it's opened.
            conn = original_connect(path, **kwargs)
            captured["conn"] = conn
            return conn

        monkeypatch.setattr(db.sqlite3, "connect", spy_connect)

        def failing_apply_migrations(conn: sqlite3.Connection) -> int:
            raise RuntimeError("simulated migration failure")

        monkeypatch.setattr(db, "apply_migrations", failing_apply_migrations)

        with pytest.raises(RuntimeError, match="simulated migration failure"):
            db.connect(tmp_path / "migration_fail_check.sqlite3")

        leaked_conn = captured["conn"]
        with pytest.raises(sqlite3.ProgrammingError):
            leaked_conn.execute("SELECT 1")

    def test_migration_failure_still_propagates_the_original_exception(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        def failing_apply_migrations(conn: sqlite3.Connection) -> int:
            raise RuntimeError("simulated migration failure")

        monkeypatch.setattr(db, "apply_migrations", failing_apply_migrations)

        with pytest.raises(RuntimeError, match="simulated migration failure"):
            db.connect(tmp_path / "migration_fail_propagate_check.sqlite3")


class TestTransactionLockTranslatedToTypedError:
    """Judgment Day forensic R1 fix (change `phase-3-jd-r1-integrity`,
    task FIX-6): `transaction()`'s own `BEGIN IMMEDIATE` previously sat
    OUTSIDE its `try` block, so a lock-timeout escaped as a raw
    `sqlite3.OperationalError` instead of the same typed-error
    discipline every other `rtb.storage` failure mode follows.

    Detection hardened in Judgment Day forensic R2 (change
    `phase-3-jd-r2-followups`, FIX-4): primary detection is now
    `exc.sqlite_errorcode` being `sqlite3.SQLITE_BUSY`/`SQLITE_LOCKED`
    rather than a fragile `"locked"`/`"busy"` message substring."""

    def test_locked_database_error_carries_the_expected_sqlite_errorcode(
        self, tmp_path: Path
    ) -> None:
        """Pins the assumption `transaction()`'s error-code detection
        relies on: a genuine lock-timeout `OperationalError` really does
        carry `sqlite_errorcode in (SQLITE_BUSY, SQLITE_LOCKED)` on this
        pinned Python/SQLite build."""
        db_path = tmp_path / "transaction_lock_errorcode_check.sqlite3"
        holder = db.connect(db_path)
        waiter = db.connect(db_path)
        waiter.execute("PRAGMA busy_timeout = 200")

        holder.execute("BEGIN IMMEDIATE")
        try:
            with pytest.raises(sqlite3.OperationalError) as excinfo:
                waiter.execute("BEGIN IMMEDIATE")
        finally:
            holder.rollback()

        assert excinfo.value.sqlite_errorcode in (
            sqlite3.SQLITE_BUSY,
            sqlite3.SQLITE_LOCKED,
        )

    def test_non_lock_operational_error_is_not_translated(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """A genuine, non-lock `sqlite3.OperationalError` (e.g. a
        malformed statement) raised from `BEGIN IMMEDIATE` must propagate
        unchanged -- never misclassified as `TransactionLockError` just
        because it happens to be an `OperationalError` at that call site.

        `sqlite3.Connection` is an immutable C type -- neither its
        `execute` method nor the class itself can be monkeypatched
        directly. A `Connection` subclass overriding `execute()` only for
        the exact `"BEGIN IMMEDIATE"` statement (passed to `sqlite3
        .connect()` as its `factory`) reproduces a non-lock
        `OperationalError` at that exact call site without disturbing any
        other statement `db.connect()`/`apply_migrations()` issues."""

        class _BrokenBeginImmediateConnection(sqlite3.Connection):
            def execute(self, sql: str, *args: object) -> sqlite3.Cursor:
                if sql == "BEGIN IMMEDIATE":
                    raise sqlite3.OperationalError('near "IMMEDIATE": syntax error')
                return super().execute(sql, *args)

        db_path = tmp_path / "non_lock_operational_error_check.sqlite3"
        seeded = db.connect(db_path)
        seeded.close()
        original_connect = db.sqlite3.connect

        def factory_connect(path: str, **kwargs: object) -> sqlite3.Connection:
            return original_connect(path, factory=_BrokenBeginImmediateConnection, **kwargs)

        monkeypatch.setattr(db.sqlite3, "connect", factory_connect)

        conn = db.connect(db_path)

        with pytest.raises(sqlite3.OperationalError, match="syntax error"):
            with db.transaction(conn):
                pass

    def test_non_lock_error_with_a_real_errorcode_is_not_translated(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Primary-detection branch: an `OperationalError` carrying a
        genuine, NON-lock `sqlite_errorcode` (e.g. `SQLITE_ERROR`) must
        propagate unchanged -- it must NOT reach the message-substring
        fallback (that path runs only when `sqlite_errorcode` is absent),
        and its non-lock primary code must never be mistaken for a lock."""

        class _NonLockCodeBeginImmediateConnection(sqlite3.Connection):
            def execute(self, sql: str, *args: object) -> sqlite3.Cursor:
                if sql == "BEGIN IMMEDIATE":
                    exc = sqlite3.OperationalError("database is busy locked")  # decoy words
                    exc.sqlite_errorcode = sqlite3.SQLITE_ERROR  # primary code 1, not a lock
                    raise exc
                return super().execute(sql, *args)

        db_path = tmp_path / "non_lock_errorcode_check.sqlite3"
        seeded = db.connect(db_path)
        seeded.close()
        original_connect = db.sqlite3.connect

        def factory_connect(path: str, **kwargs: object) -> sqlite3.Connection:
            return original_connect(
                path, factory=_NonLockCodeBeginImmediateConnection, **kwargs
            )

        monkeypatch.setattr(db.sqlite3, "connect", factory_connect)

        conn = db.connect(db_path)

        # Even though the message contains 'busy'/'locked', the real
        # non-lock error code wins and the substring fallback is skipped.
        with pytest.raises(sqlite3.OperationalError) as excinfo:
            with db.transaction(conn):
                pass
        assert not isinstance(excinfo.value, TransactionLockError)

    def test_locked_database_surfaces_typed_lock_error(self, tmp_path: Path) -> None:
        db_path = tmp_path / "transaction_lock_check.sqlite3"
        holder = db.connect(db_path)
        waiter = db.connect(db_path)
        waiter.execute("PRAGMA busy_timeout = 200")

        holder.execute("BEGIN IMMEDIATE")
        try:
            with pytest.raises(TransactionLockError):
                with db.transaction(waiter):
                    pass
        finally:
            holder.rollback()

        # BEGIN IMMEDIATE itself never opened a transaction on `waiter` --
        # nothing left half-open by the failed acquisition.
        assert waiter.in_transaction is False

    def test_connection_recovers_and_runs_a_normal_transaction_after_lock_clears(
        self, tmp_path: Path
    ) -> None:
        db_path = tmp_path / "transaction_lock_recovery_check.sqlite3"
        holder = db.connect(db_path)
        waiter = db.connect(db_path)
        waiter.execute("PRAGMA busy_timeout = 200")

        holder.execute("BEGIN IMMEDIATE")
        try:
            with pytest.raises(TransactionLockError):
                with db.transaction(waiter):
                    pass
        finally:
            holder.rollback()

        with db.transaction(waiter):
            waiter.execute(
                "INSERT INTO strategies (strategy_id, version, magic_number, symbol, "
                "timeframe, created_at_utc) VALUES (?, ?, ?, ?, ?, ?)",
                ("ea_after_lock", 1, 700001, "EURUSD", "H1", "2026-01-01T00:00:00Z"),
            )

        rows = waiter.execute(
            "SELECT strategy_id FROM strategies WHERE strategy_id = ?", ("ea_after_lock",)
        ).fetchall()
        assert rows == [("ea_after_lock",)]


class TestConcurrentColdStartMigrationRace:
    """Judgment Day forensic R1 fix (change `phase-3-jd-r1-integrity`,
    task FIX-8): two fresh processes both reading `user_version = 0`
    and both attempting migration 001 -- the LOSER's own
    `executescript()` fails ("table already exists"), purely because a
    CONCURRENT writer already committed it in the window between the
    loser's own `current_version()` read and this attempt. That must
    no-op to the latest applied version rather than raise.

    A faithful two-PROCESS reproduction is impractical in a unit test;
    this drives the except-branch re-check logic directly instead:
    migration 001 is applied OUT-OF-BAND first (simulating exactly what
    a concurrent winner would have left behind), then
    `schema.current_version()`'s very FIRST read inside
    `apply_migrations()` is forced stale (`0`) via monkeypatch --
    reproducing the loser's exact belief at the moment it decided to
    attempt migration 001 itself."""

    def test_loser_path_no_ops_to_latest_version_instead_of_raising(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conn = sqlite3.connect(":memory:", isolation_level=None)
        conn.execute("PRAGMA foreign_keys = ON")

        # Simulate the CONCURRENT WINNER: apply migration 001's own
        # script out-of-band, exactly the way apply_migrations() itself
        # builds and runs it.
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
                # The LOSER's own pre-loop read: stale, believes
                # nothing has been applied yet.
                return 0
            return real_current_version(c)

        monkeypatch.setattr(schema, "current_version", stale_first_read)

        result = schema.apply_migrations(conn, target_version=1)

        assert result == 1
        assert real_current_version(conn) == 1
        # No mutation lost or duplicated -- exactly migration 001's own
        # tables exist, none re-created, none dropped.
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        assert tables == {"strategies", "backtests", "deals", "baselines"}

    def test_genuine_failure_still_raises_when_version_does_not_advance(self) -> None:
        """The re-check only swallows the race case -- a REAL failure
        (the version genuinely never advanced) still propagates."""
        conn = sqlite3.connect(":memory:", isolation_level=None)
        conn.execute("PRAGMA foreign_keys = ON")
        # Break migration 001 itself so it always fails and NEVER
        # commits (no concurrent winner exists in this scenario).
        conn.execute("CREATE TABLE strategies (bogus_pre_existing_table INTEGER)")

        with pytest.raises(sqlite3.OperationalError):
            schema.apply_migrations(conn, target_version=1)

        assert schema.current_version(conn) == 0
