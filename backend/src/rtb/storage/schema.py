"""Append-only SQLite migrations for `rtb.storage`, applied via
`PRAGMA user_version`.

`MIGRATIONS` is an append-only tuple of `(version, sql_script)` pairs —
each entry is only ever additive (new tables/columns/indexes), never a
`DROP`/`ALTER ... RENAME` of existing structure (design decision "PRAGMA
user_version + append-only MIGRATIONS scripts"). `apply_migrations()`
reads the database's current `PRAGMA user_version`, compares it against
the requested `target_version` (defaulting to `latest_version()`), and
either applies every pending migration script in order or raises
`SchemaDowngradeError`/`UnknownSchemaVersionError` BEFORE touching the
database at all (spec `strategy-persistence`, requirement "Migrations
Are Additive and Forward-Only").

Migration 001 creates the four Phase 3 tables as STRICT tables
(CPython 3.14 bundles SQLite >= 3.45, which supports `STRICT`):
`strategies`, `backtests`, `deals`, `baselines` — plus the partial
unique index enforcing exactly one active (`approved = 1`) baseline per
`strategy_id` (design decision "One active baseline per strategy via
partial unique index").

Strategy identity model (corrected — see design decision "strategy_id
is the STABLE lineage key..."): `strategy_id` is the stable lineage key
shared across every version of one strategy; `(strategy_id, version)`
is UNIQUE (exactly one row per version); `magic_number` is UNIQUE
per version, globally unique across the table — it is the
per-running-EA account-isolation key, never a shared lineage key.

Reserved table names for later phases (Phase 4-7) — intentionally NOT
created by any migration in this PR1 slice: `deployments`, `accounts`,
`demo_reviews`, `live_reviews`, `audit_decisions`, `campaigns`,
`oos_locks`.
"""

from __future__ import annotations

import sqlite3

from rtb.storage.errors import SchemaDowngradeError, UnknownSchemaVersionError

__all__ = ["MIGRATIONS", "apply_migrations", "current_version", "latest_version"]

_MIGRATION_001_INITIAL_SCHEMA = """
CREATE TABLE strategies (
    id INTEGER PRIMARY KEY,
    strategy_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    magic_number INTEGER NOT NULL,
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    created_at_utc TEXT NOT NULL,
    UNIQUE (strategy_id, version),
    UNIQUE (magic_number)
) STRICT;

CREATE TABLE backtests (
    id INTEGER PRIMARY KEY,
    run_hash TEXT NOT NULL UNIQUE,
    strategy_id TEXT NOT NULL,
    strategy_version INTEGER NOT NULL,
    magic_number INTEGER NOT NULL,
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    ingested_at_utc TEXT NOT NULL,
    total_net_profit REAL NOT NULL,
    gross_profit REAL NOT NULL,
    gross_loss REAL NOT NULL,
    profit_factor REAL,
    expected_payoff REAL,
    total_trades INTEGER NOT NULL,
    max_drawdown REAL,
    max_drawdown_percent REAL,
    FOREIGN KEY (strategy_id, strategy_version)
        REFERENCES strategies (strategy_id, version)
) STRICT;

CREATE TABLE deals (
    id INTEGER PRIMARY KEY,
    backtest_id INTEGER NOT NULL REFERENCES backtests (id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    time_utc TEXT NOT NULL,
    deal_ticket INTEGER NOT NULL,
    symbol TEXT NOT NULL,
    type TEXT NOT NULL,
    direction TEXT,
    volume REAL NOT NULL,
    price REAL NOT NULL,
    order_ticket INTEGER,
    commission REAL NOT NULL,
    swap REAL NOT NULL,
    profit REAL NOT NULL,
    balance REAL,
    comment TEXT,
    UNIQUE (backtest_id, seq)
) STRICT;

CREATE TABLE baselines (
    id INTEGER PRIMARY KEY,
    strategy_id TEXT NOT NULL,
    backtest_id INTEGER NOT NULL REFERENCES backtests (id),
    analytics_json TEXT NOT NULL,
    approved INTEGER NOT NULL DEFAULT 0 CHECK (approved IN (0, 1)),
    created_at_utc TEXT NOT NULL
) STRICT;

CREATE UNIQUE INDEX idx_baselines_one_active_per_strategy
    ON baselines (strategy_id) WHERE approved = 1;
"""

MIGRATIONS: tuple[tuple[int, str], ...] = (
    (1, _MIGRATION_001_INITIAL_SCHEMA),
)


def latest_version() -> int:
    """The newest schema version this codebase's `MIGRATIONS` tuple
    knows how to reach. `0` if `MIGRATIONS` is empty."""
    return MIGRATIONS[-1][0] if MIGRATIONS else 0


def current_version(conn: sqlite3.Connection) -> int:
    """The database's current `PRAGMA user_version`."""
    row = conn.execute("PRAGMA user_version").fetchone()
    return int(row[0])


def apply_migrations(conn: sqlite3.Connection, *, target_version: int | None = None) -> int:
    """Apply every pending migration up to `target_version` (default:
    `latest_version()`), in increasing version order.

    Returns the resulting `PRAGMA user_version`. A no-op (returns the
    current version unchanged) when the database is already at
    `target_version`.

    Raises `SchemaDowngradeError` — WITHOUT executing any SQL that
    could mutate the database — when `target_version` is lower than
    the database's current `PRAGMA user_version` (spec
    `strategy-persistence`, scenario "downgrade attempt raises explicit
    error, no mutation"). Raises `UnknownSchemaVersionError` when
    `target_version` is higher than `latest_version()`.
    """
    current = current_version(conn)
    target = latest_version() if target_version is None else target_version

    if target > latest_version():
        raise UnknownSchemaVersionError(
            f"target_version {target} is newer than the latest known migration "
            f"({latest_version()}); this codebase cannot reach it"
        )
    if target < current:
        raise SchemaDowngradeError(
            f"refusing to downgrade schema from version {current} to {target}"
        )
    if target == current:
        return current

    for version, sql_script in MIGRATIONS:
        if current < version <= target:
            conn.executescript(sql_script)
            conn.execute(f"PRAGMA user_version = {version}")
    conn.commit()
    return target
