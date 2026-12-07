"""SQLite connection/session helper for `rtb.storage`.

`connect()` is the single entry point for obtaining a working
`sqlite3.Connection`: it enables WAL journaling and foreign-key
enforcement, then migrates the schema to the latest version before
returning — so callers never see a connection with an uninitialized or
stale schema (spec `strategy-persistence`, requirement "Schema
Initialization Is Idempotent and Versioned", scenario "first run
creates schema"). Accepts a filesystem path or the special SQLite
literal `":memory:"` for tests.

`transaction()` (change `phase-4b-resilience-hardening`, WU-1, spec
`storage-transactions`) is the ONE shared atomic-transaction primitive
every multi-statement `rtb.storage`/`rtb.campaign` write path composes
inside. It depends on `connect()` opening every connection with
`isolation_level=None` — see that function's docstring for the exact
pinned semantics and the two rejected alternatives.
"""

from __future__ import annotations

import contextlib
import logging
import sqlite3
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

from rtb.storage.errors import TransactionLockError
from rtb.storage.schema import apply_migrations

__all__ = ["connect", "on_commit", "transaction"]

_logger = logging.getLogger(__name__)
_callback_lock = threading.Lock()
_callbacks: dict[sqlite3.Connection, list[Callable[[], None]]] = {}


def _run_callback(callback: Callable[[], None]) -> None:
    try:
        callback()
    except Exception:
        _logger.exception("after-commit callback failed")


def on_commit(conn: sqlite3.Connection, callback: Callable[[], None]) -> None:
    """Run after the helper-owned outer commit, or immediately in autocommit.

    An externally owned transaction cannot notify this helper of its outcome;
    skip the callback rather than interfering with its owner. If a helper body
    manually ends its SQLite transaction, callbacks remain queued until the
    outermost helper exits normally; a failed helper discards its callbacks.
    """
    with _callback_lock:
        pending = _callbacks.get(conn)
        if pending is not None:
            pending.append(callback)
            return
        external = conn.in_transaction
    if external:
        _logger.info(
            "after-commit callback deferred to backfill/compute-on-read: external transaction"
        )
    else:
        _run_callback(callback)


def connect(
    path: str | Path = ":memory:", *, check_same_thread: bool = True
) -> sqlite3.Connection:
    """Open a connection to the SQLite database at `path` (or an
    in-memory database for `":memory:"`), with WAL journaling and
    foreign-key enforcement enabled, migrated to the latest schema
    version.

    `check_same_thread` keeps sqlite3's safe default. The MCP
    composition root disables it because SDK dispatch runs in worker
    threads and `RtbMcpServer` supplies the required per-instance lock.

    `PRAGMA journal_mode = WAL` is a no-op for `":memory:"` databases
    (SQLite keeps them in `memory` journal mode regardless) — it is
    still issued unconditionally so on-disk databases always get WAL.

    `PRAGMA recursive_triggers = ON` (Judgment Day ROUND-2 fix, change
    `phase-4-campaign-state-machine`): OFF is SQLite's default, and with
    it off, `INSERT OR REPLACE`'s internal conflict-resolution DELETE
    does NOT fire `BEFORE DELETE` triggers at all — silently bypassing
    every write-once/append-only/no-reopen DELETE guard in migration 002
    (`campaigns_no_delete_when_rejected`, `oos_results_no_delete`,
    `transition_log_no_delete`) for any caller using `REPLACE` against an
    existing row. Turned ON unconditionally so those guards hold for
    every connection, matching the trigger-level enforcement this schema
    already relies on.

    `PRAGMA busy_timeout = 5000` (change `phase-4b-resilience-hardening`,
    WU-5, spec `storage-transactions`, requirement "busy_timeout PRAGMA
    set on every connect"): set EXPLICITLY, in code, rather than relying
    on `sqlite3.connect()`'s own `timeout` keyword argument (which
    happens to default to `5.0` seconds and would otherwise produce the
    same effective value) — so a concurrent writer that hits a locked
    database (`BEGIN IMMEDIATE` contention under the `transaction()`
    primitive) retries for up to 5 seconds instead of raising `database
    is locked` immediately, and the timeout is documented and enforced
    here regardless of how the underlying connection was opened.

    `isolation_level=None` (change `phase-4b-resilience-hardening`,
    WU-1, spec `storage-transactions`, decision "TRANSACTION SEMANTICS
    (the flagged risk, pinned)"): opens the connection in TRUE sqlite3
    autocommit mode — the `sqlite3` module itself never issues an
    implicit `BEGIN` before a DML/DDL statement, and every statement not
    inside an explicit `BEGIN` commits immediately, on its own. This is
    the ONLY mode in which this module's own explicit `BEGIN
    IMMEDIATE`/`COMMIT`/`ROLLBACK` calls (via `transaction()` below) are
    the SOLE source of transaction boundaries — no accidental,
    undocumented grouping of consecutive statements into one implicit
    transaction (the legacy default, `isolation_level=""`, silently
    opens an implicit transaction before the first DML statement, which
    both makes an explicit `BEGIN IMMEDIATE` inside that implicit
    transaction an error, and was the very mechanism that let
    multi-statement writers commit partial state one statement at a
    time). Two alternatives were explicitly REJECTED: the legacy default
    (implicit isolation) — an explicit `BEGIN` issued while an implicit
    transaction is already open raises `sqlite3.OperationalError:
    cannot start a transaction within a transaction`; and CPython 3.12+'s
    `autocommit=True` keyword — despite the name, it makes
    `Connection.commit()`/`.rollback()` NO-OPS even against an
    explicitly-opened transaction, which would silently defeat
    `transaction()`'s own commit/rollback calls.

    If `apply_migrations()` raises, the connection is closed before the
    exception propagates — a failed migration must never leak an open
    `sqlite3.Connection` (spec `storage-transactions`, requirement
    "Connection is closed on migration-failure path (not leaked)").
    """
    conn = sqlite3.connect(
        str(path), isolation_level=None, check_same_thread=check_same_thread
    )
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA recursive_triggers = ON")
    try:
        apply_migrations(conn)
    except Exception:
        conn.close()
        raise
    return conn


@contextlib.contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """The ONE shared atomic-transaction primitive (change
    `phase-4b-resilience-hardening`, WU-1, spec `storage-transactions`,
    requirement "Transaction context manager").

    Nesting-aware: if `conn` is ALREADY inside an open transaction
    (`conn.in_transaction` is `True` — i.e. this call is nested inside an
    outer `with transaction(conn):` block, or any other code that opened
    one), this call JOINS it — it yields control straight through and
    issues no `BEGIN`/`COMMIT`/`ROLLBACK` of its own; the OWNING
    (outermost) `transaction()` call is the one that ultimately commits
    or rolls back everything, including this nested call's writes. No
    `SAVEPOINT`s are used — a nested call can never partially commit or
    partially roll back independently of its owner.

    Otherwise (this call is the OWNER): issues `BEGIN IMMEDIATE` — the
    write lock is acquired up front, so there is no later "upgrade from
    a read lock to a write lock" `SQLITE_BUSY` mid-transaction; requires
    `conn` to have been opened with `isolation_level=None` (see
    `connect()`'s docstring) — then yields. On normal (no exception)
    exit, commits. On ANY exception (including a non-`Exception`
    `BaseException` such as `KeyboardInterrupt`), rolls back and
    re-raises the original exception unchanged (spec requirement
    "Rollback leaves no partial state — failure on the LAST statement
    still rolls back earlier ones in the same transaction").

    `BEGIN IMMEDIATE` itself (Judgment Day forensic R1 fix, change
    `phase-3-jd-r1-integrity`; detection hardened in forensic R2, change
    `phase-3-jd-r2-followups`) is wrapped in its own `try`, translating
    a lock-timeout `sqlite3.OperationalError` into `TransactionLockError`
    — a raw `sqlite3.OperationalError` escaping from OUTSIDE the body's
    own `try` would otherwise break every other `rtb.storage` failure
    mode's typed-error discipline. Detection is primarily by
    `exc.sqlite_errorcode` (Python 3.14's `sqlite3` module exposes the
    underlying SQLite result code on `OperationalError` instances) being
    `sqlite3.SQLITE_BUSY` or `sqlite3.SQLITE_LOCKED` — the R1 fix's
    original `"locked"`/`"busy"` message-substring check is fragile
    across SQLite versions/locales and can mis-classify a non-lock
    `OperationalError` whose message happens to contain either word; the
    substring check is kept ONLY as a secondary fallback for the rare
    case `sqlite_errorcode` is unavailable (e.g. an older `sqlite3`
    build), never as the primary signal. No `conn.rollback()` runs on
    THIS failure path — `BEGIN IMMEDIATE` itself never opened a
    transaction, so there is nothing to roll back. Any OTHER
    `sqlite3.OperationalError` at this point (neither error code matches
    nor the substring fallback) propagates unchanged, never misclassified
    as a lock timeout. The `yield`/commit/rollback logic for the
    transaction BODY is otherwise unchanged."""
    if conn.in_transaction:
        yield
        return
    try:
        conn.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError as exc:
        error_code = getattr(exc, "sqlite_errorcode", None)
        if error_code is not None:
            # Mask off the extended-result-code high bits before comparing
            # (Judgment Day forensic R2 follow-up): SQLite extended codes
            # are `primary | (subcode << 8)`, so a WAL-recovery/snapshot
            # busy (SQLITE_BUSY_RECOVERY 261, SQLITE_BUSY_SNAPSHOT 517) or
            # a shared-cache lock (SQLITE_LOCKED_SHAREDCACHE 262) all carry
            # primary code 5/6 in their low byte. Matching the primary code
            # keeps those genuine lock timeouts translated to
            # `TransactionLockError` instead of escaping raw when a build
            # (or a future `setconfig`) enables extended result codes.
            primary_code = error_code & 0xFF
            is_lock_error = primary_code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
        else:
            # Fallback only when this sqlite3 build doesn't expose the
            # underlying result code at all -- never the primary signal.
            message = str(exc).lower()
            is_lock_error = "locked" in message or "busy" in message
        if is_lock_error:
            raise TransactionLockError(
                f"could not acquire the write lock (BEGIN IMMEDIATE failed): {exc}"
            ) from exc
        raise
    with _callback_lock:
        owner = conn not in _callbacks
        pending = _callbacks.setdefault(conn, [])
        start = len(pending)
    try:
        try:
            yield
        except BaseException:
            conn.rollback()
            raise
        else:
            conn.commit()
    except BaseException:
        with _callback_lock:
            if owner:
                _callbacks.pop(conn, None)
            else:
                del pending[start:]
        raise
    if owner:
        with _callback_lock:
            pending = _callbacks.pop(conn, [])
        for callback in pending:
            _run_callback(callback)
