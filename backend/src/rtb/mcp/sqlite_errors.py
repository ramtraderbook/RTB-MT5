"""Narrow SQLite failures that may safely cross an MCP boundary."""

import sqlite3

_OPERATIONAL_CODES = frozenset(
    {
        sqlite3.SQLITE_BUSY,
        sqlite3.SQLITE_LOCKED,
        sqlite3.SQLITE_READONLY,
        sqlite3.SQLITE_IOERR,
        sqlite3.SQLITE_FULL,
        sqlite3.SQLITE_CANTOPEN,
        sqlite3.SQLITE_CORRUPT,
        sqlite3.SQLITE_NOTADB,
    }
)
_CONSTRAINT_MESSAGES = frozenset(
    {
        "strategy_designs are append-only: a row with this identity already exists",
        "strategy_designs insert requires the referenced campaign to be ACTIVE",
        "campaign OOS closed: no new candidates",
        "candidates are append-only: a row with this identity already exists",
    }
)


def is_expected_sqlite_error(exc: sqlite3.Error) -> bool:
    """Only known operational primary codes and trigger messages are mapped."""
    if isinstance(exc, sqlite3.OperationalError):
        code = exc.sqlite_errorcode if "sqlite_errorcode" in dir(exc) else 0
        return (code & 0xFF) in _OPERATIONAL_CODES
    return isinstance(exc, sqlite3.IntegrityError) and str(exc) in _CONSTRAINT_MESSAGES
