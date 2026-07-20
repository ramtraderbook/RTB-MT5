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

Migration 002 (`user_version` 1->2, change `phase-4-campaign-state-machine`,
PR1) is additive on top of migration 001 — it does not modify
`_MIGRATION_001_INITIAL_SCHEMA` in any way. It adds four new STRICT
tables: `campaigns`, `candidates`, `oos_results` (write-once — the
locked out-of-sample evaluation result, at most one row per campaign,
ever), and `transition_log` (append-only audit trail), plus the RAISE
triggers that enforce the OOS write-once lock and the log's
append-only-ness structurally, at the database layer, independent of
and in addition to the `rtb.campaign` state machine and repository
guards (design decision "Enforcement depth: 4 layers"; spec
`oos-write-once-lock`, requirement "OOS Result Rows Are Write-Once at
the Database Layer").

Reserved table names for later phases (Phase 6-7) — intentionally NOT
created by any migration through PR1 of Phase 4: `deployments`,
`accounts`, `demo_reviews`, `live_reviews`, `audit_decisions`.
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

_MIGRATION_002_CAMPAIGNS = """
CREATE TABLE campaigns (
    id INTEGER PRIMARY KEY,
    campaign_id TEXT NOT NULL UNIQUE,
    spec_json TEXT NOT NULL,
    limits_json TEXT NOT NULL,          -- all 6 limits required; repo validates presence
    train_start_utc TEXT NOT NULL, train_end_utc TEXT NOT NULL,
    validation_start_utc TEXT NOT NULL, validation_end_utc TEXT NOT NULL,
    oos_start_utc TEXT NOT NULL, oos_end_utc TEXT NOT NULL,   -- fixed at creation, shared
    state TEXT NOT NULL DEFAULT 'ACTIVE'
        CHECK (state IN ('ACTIVE','CAMPAIGN_REJECTED','COMPLETED')),
    created_at_utc TEXT NOT NULL
) STRICT;

CREATE TABLE candidates (
    id INTEGER PRIMARY KEY,
    campaign_id INTEGER NOT NULL REFERENCES campaigns (id),
    candidate_id TEXT NOT NULL UNIQUE,
    state TEXT NOT NULL DEFAULT 'IDEA'
        CHECK (state IN ('IDEA','GENERATED','COMPILED','SMOKE_TEST_PASSED','BACKTESTED',
                         'OPTIMIZED','OUT_OF_SAMPLE_PASSED','WALK_FORWARD_PASSED',
                         'SENSITIVITY_PASSED','MONTE_CARLO_PASSED','APPROVED_FOR_DEMO',
                         'CANDIDATE_REJECTED')),
    params_json TEXT NOT NULL,
    lineage_strategy_id TEXT,           -- joins strategies.strategy_id once registered
    generation INTEGER NOT NULL,
    optimization_passes INTEGER NOT NULL DEFAULT 0,
    parameter_count INTEGER NOT NULL,
    complexity_score REAL NOT NULL,
    created_at_utc TEXT NOT NULL
) STRICT;

CREATE TABLE oos_results (              -- THE write-once table: one per campaign, ever
    id INTEGER PRIMARY KEY,
    campaign_id INTEGER NOT NULL UNIQUE REFERENCES campaigns (id),
    candidate_id INTEGER NOT NULL REFERENCES candidates (id),
    backtest_id INTEGER REFERENCES backtests (id),
    passed INTEGER NOT NULL CHECK (passed IN (0, 1)),
    metrics_json TEXT NOT NULL,
    recorded_at_utc TEXT NOT NULL
) STRICT;

CREATE TABLE transition_log (           -- append-only audit
    id INTEGER PRIMARY KEY,
    campaign_id INTEGER NOT NULL REFERENCES campaigns (id),
    candidate_id INTEGER REFERENCES candidates (id),   -- NULL for campaign-level events
    from_state TEXT NOT NULL,
    to_state TEXT NOT NULL,
    reason TEXT NOT NULL,               -- e.g. 'limit:max_candidates', 'oos:failed'
    occurred_at_utc TEXT NOT NULL
) STRICT;

-- Structural bind: CAMPAIGN_REJECTED is terminal at the DB layer, not
-- just in rtb.campaign.states -- blocks a raw UPDATE from reopening a
-- rejected campaign.
CREATE TRIGGER campaigns_no_reopen_after_rejected BEFORE UPDATE ON campaigns
WHEN OLD.state = 'CAMPAIGN_REJECTED' AND NEW.state <> 'CAMPAIGN_REJECTED'
BEGIN SELECT RAISE(ABORT, 'campaign is CAMPAIGN_REJECTED: cannot transition out of it'); END;

-- Judgment Day ROUND-2 FIX 3 (both judges CONFIRMED): the UPDATE guard
-- above does not stop `INSERT OR REPLACE INTO campaigns (...)` against
-- an existing campaign_id/id, which is DELETE+INSERT under the hood --
-- deleting the CAMPAIGN_REJECTED row first, then re-inserting it at any
-- state the caller likes. Repositories never delete a campaign row
-- (immutable by omission, append-only); this trigger blocks the DELETE
-- half specifically for CAMPAIGN_REJECTED rows, so REPLACE's own
-- statement-level RAISE(ABORT) backs out the whole statement (its
-- DELETE half included) and the rejected row survives untouched.
CREATE TRIGGER campaigns_no_delete_when_rejected BEFORE DELETE ON campaigns
WHEN OLD.state = 'CAMPAIGN_REJECTED'
BEGIN SELECT RAISE(ABORT, 'campaign is CAMPAIGN_REJECTED: cannot be deleted'); END;

CREATE TRIGGER oos_results_no_update BEFORE UPDATE ON oos_results
BEGIN SELECT RAISE(ABORT, 'oos_results is write-once: UPDATE forbidden'); END;

CREATE TRIGGER oos_results_no_delete BEFORE DELETE ON oos_results
BEGIN SELECT RAISE(ABORT, 'oos_results is write-once: DELETE forbidden'); END;

-- second insert already blocked by UNIQUE(campaign_id); explicit trigger adds a clear message
CREATE TRIGGER oos_results_one_per_campaign BEFORE INSERT ON oos_results
WHEN EXISTS (SELECT 1 FROM oos_results WHERE campaign_id = NEW.campaign_id)
BEGIN SELECT RAISE(ABORT, 'oos_results is write-once: campaign OOS already recorded'); END;

CREATE TRIGGER candidates_no_insert_after_campaign_oos BEFORE INSERT ON candidates
WHEN EXISTS (SELECT 1 FROM oos_results WHERE campaign_id = NEW.campaign_id)
BEGIN SELECT RAISE(ABORT, 'campaign OOS closed: no new candidates'); END;

-- Judgment Day ROUND-2 FIX 1 (both judges CONFIRMED): the round-1
-- state-binding triggers below are BEFORE UPDATE only, so a raw
-- `INSERT INTO candidates (... state='OUT_OF_SAMPLE_PASSED' ...)` --
-- and `INSERT OR REPLACE`, which is DELETE+INSERT, so the re-insert
-- hits this same trigger -- could still fabricate a candidate that
-- starts life already passed/approved. `IDEA` is the only legitimate
-- initial candidate state (`CandidateRepository.create()`'s default);
-- every other state is reached only via `rtb.campaign.machine.transition()`
-- or `rtb.campaign.service.record_oos_result()`, both of which only
-- ever UPDATE an existing row, never INSERT one.
CREATE TRIGGER candidates_insert_must_be_initial_state BEFORE INSERT ON candidates
WHEN NEW.state <> 'IDEA'
BEGIN SELECT RAISE(ABORT, 'candidates must be created in IDEA state'); END;

-- Structural bind: NEW.state may only become a post-OOS state
-- (OUT_OF_SAMPLE_PASSED and every state after it in the chain) if a
-- passed=1 oos_results row already exists for THIS candidate AND THIS
-- candidate's own campaign (blocks a raw UPDATE from fabricating a pass
-- with no/failed OOS evaluation, from skipping straight to a LATER
-- post-OOS state to dodge the check entirely, and from being satisfied
-- by a passed=1 row recorded against a DIFFERENT campaign -- Judgment
-- Day ROUND-2 FIX 4, both judges CONFIRMED: the round-1 version of this
-- trigger only checked NEW.state = 'OUT_OF_SAMPLE_PASSED' and only
-- matched on candidate_id). The legitimate
-- rtb.campaign.service.record_oos_result() path inserts the passed=1
-- oos_results row FIRST, in the same transaction, before ever UPDATEing
-- candidate state -- so it (and every later machine.transition() call
-- advancing the SAME candidate through WALK_FORWARD_PASSED ->
-- SENSITIVITY_PASSED -> MONTE_CARLO_PASSED -> APPROVED_FOR_DEMO,
-- validated against that SAME row) is unaffected.
CREATE TRIGGER candidates_oos_passed_requires_passed_result BEFORE UPDATE ON candidates
WHEN NEW.state IN ('OUT_OF_SAMPLE_PASSED', 'WALK_FORWARD_PASSED', 'SENSITIVITY_PASSED',
                    'MONTE_CARLO_PASSED', 'APPROVED_FOR_DEMO')
 AND NOT EXISTS (
     SELECT 1 FROM oos_results
     WHERE candidate_id = NEW.id AND campaign_id = NEW.campaign_id AND passed = 1
 )
BEGIN SELECT RAISE(ABORT,
    'candidate needs a same-campaign passed=1 oos_results row to enter a post-OOS state');
END;

CREATE TRIGGER candidates_freeze_after_campaign_oos BEFORE UPDATE ON candidates
WHEN EXISTS (SELECT 1 FROM oos_results WHERE campaign_id = OLD.campaign_id)
 AND (NEW.params_json IS NOT OLD.params_json
      OR NEW.campaign_id IS NOT OLD.campaign_id
      OR NEW.candidate_id IS NOT OLD.candidate_id
      OR NEW.generation IS NOT OLD.generation
      OR NEW.optimization_passes IS NOT OLD.optimization_passes
      OR NEW.parameter_count IS NOT OLD.parameter_count
      OR NEW.complexity_score IS NOT OLD.complexity_score
      OR NEW.lineage_strategy_id IS NOT OLD.lineage_strategy_id
      OR NEW.created_at_utc IS NOT OLD.created_at_utc)
BEGIN SELECT RAISE(ABORT, 'campaign OOS closed: candidate logic is immutable'); END;

CREATE TRIGGER candidates_no_regression_after_own_oos BEFORE UPDATE OF state ON candidates
WHEN EXISTS (SELECT 1 FROM oos_results WHERE candidate_id = OLD.id)
 AND NEW.state IN ('IDEA','GENERATED','COMPILED','SMOKE_TEST_PASSED','BACKTESTED','OPTIMIZED')
BEGIN SELECT RAISE(ABORT, 'candidate has recorded OOS result: pre-OOS states unreachable'); END;

CREATE TRIGGER transition_log_no_update BEFORE UPDATE ON transition_log
BEGIN SELECT RAISE(ABORT, 'transition_log is append-only'); END;

CREATE TRIGGER transition_log_no_delete BEFORE DELETE ON transition_log
BEGIN SELECT RAISE(ABORT, 'transition_log is append-only'); END;
"""

MIGRATIONS: tuple[tuple[int, str], ...] = (
    (1, _MIGRATION_001_INITIAL_SCHEMA),
    (2, _MIGRATION_002_CAMPAIGNS),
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
