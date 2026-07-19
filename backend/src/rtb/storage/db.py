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
    """
    conn = sqlite3.connect(str(path))
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    apply_migrations(conn)
    return conn
