"""SQLite connection/session helper for `rtb.storage`.

`connect()` is the single entry point for obtaining a working
`sqlite3.Connection`: it enables WAL journaling and foreign-key
enforcement, then migrates the schema to the latest version before
returning — so callers never see a connection with an uninitialized or
stale schema (spec `strategy-persistence`, requirement "Schema
Initialization Is Idempotent and Versioned", scenario "first run
creates schema"). Accepts a filesystem path or the special SQLite
literal `":memory:"` for tests.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from rtb.storage.schema import apply_migrations

__all__ = ["connect"]


def connect(path: str | Path = ":memory:") -> sqlite3.Connection:
    """Open a connection to the SQLite database at `path` (or an
    in-memory database for `":memory:"`), with WAL journaling and
    foreign-key enforcement enabled, migrated to the latest schema
    version.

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
    """
    conn = sqlite3.connect(str(path))
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA recursive_triggers = ON")
    apply_migrations(conn)
    return conn
