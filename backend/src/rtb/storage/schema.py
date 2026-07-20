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

Migration 003 (`user_version` 2->3, change `phase-4b-resilience-hardening`,
WU-4) is additive on top of migration 002 — it does not modify
`_MIGRATION_001_INITIAL_SCHEMA` or `_MIGRATION_002_CAMPAIGNS` in any
way. It adds ONE new trigger,
`oos_results_insert_requires_owned_optimized_candidate`, closing a
folded-in Phase 4 Judgment Day residual (Engram
`rtb-mt5/phase4-judgment-day`, residual #1): migration 002's triggers
bind candidate/campaign STATE against an `oos_results` row once one
exists, but nothing on the `oos_results` INSERT itself checked that the
referenced candidate genuinely belongs to the referenced campaign and is
still `OPTIMIZED` — a raw 2-statement sequence (INSERT a `passed=1`
evidence row for a foreign or non-`OPTIMIZED` candidate, then UPDATE its
state) could still fabricate a pass. This migration closes that
fabrication at its origin.

Migration 004 (`user_version` 3->4, change `phase-5-monte-carlo-robustness`,
PR2) is additive on top of migration 003 — it does not modify any prior
migration script in any way. It adds ONE new STRICT table,
`monte_carlo_results`, persisting the JSON-serialized
`rtb.robustness.models.MonteCarloResult` (PR1's pure-statistical engine
output) linked to the candidate it was computed for, plus the real
observed max-drawdown and the gate's pass/fail outcome that
`rtb.campaign.montecarlo_gate.evaluate_monte_carlo_gate()` records
alongside its (unchanged) call to `rtb.campaign.machine.transition()`.
`candidate_id` is `UNIQUE` — at most one persisted Monte-Carlo result
per candidate, matching the fact that the sanctioned gate path can only
ever reach `SENSITIVITY_PASSED`'s `MONTE_CARLO_PASSED`/
`CANDIDATE_REJECTED` edge once per candidate (the table has no
additional write-once RAISE triggers beyond that `UNIQUE` column — this
migration does not touch, and is not required to touch, the OOS
write-once invariant, which lives entirely in `oos_results` and remains
untouched by this migration).

Migration 005 (`user_version` 4->5, change `campaign-walk-forward`) is
additive on top of migration 004 — it does not modify any prior
migration script in any way. It adds ONE new STRICT table,
`walk_forward_results`, persisting the JSON-serialized fold windows and
per-fold metrics of `rtb.walkforward.models.WalkForwardResult` (the
walk-forward runner's output) linked to the candidate it was computed
for, plus the aggregate stability metrics and the gate's pass/fail
outcome that `rtb.campaign.walk_forward_gate.
evaluate_walk_forward_gate()` records alongside its own guarded
candidate/campaign state write. `candidate_id` is `UNIQUE`, mirroring
migration 004's reasoning exactly — no new RAISE triggers beyond that
`UNIQUE` column, and no changes to the OOS write-once invariant.

Migration 006 (`user_version` 5->6, change `campaign-sensitivity`, the
FINAL Phase 5 slice) is additive on top of migration 005 — it does not
modify any prior migration script in any way. It adds ONE new STRICT
table, `sensitivity_results`, persisting the JSON-serialized OAT
perturbation grid and per-point metrics of `rtb.sensitivity.models.
SensitivityResult` (the sensitivity runner's output) linked to the
candidate it was computed for, plus the aggregate stability metrics, the
`evaluation_from_utc`/`evaluation_to_utc` in-sample window every grid
point in the row was backtested over (unlike `walk_forward_results`'s
per-fold windows, sensitivity shares ONE window across the whole grid --
mirrors `oos_results`, `montecarlo_gate`'s own audit-window reasoning),
and the gate's pass/fail outcome that `rtb.campaign.sensitivity_gate.
evaluate_sensitivity_gate()` records alongside its own guarded
candidate/campaign state write. `candidate_id` is `UNIQUE`, mirroring
migrations 004/005's reasoning exactly — no new RAISE triggers beyond
that `UNIQUE` column, and no changes to the OOS write-once invariant.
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

_MIGRATION_003_OOS_INSERT_OWNERSHIP_GUARD = """
-- Judgment Day residual hardening (change `phase-4b-resilience-hardening`,
-- WU-4, folded-in Phase 4 Judgment Day residual #1, Engram
-- `rtb-mt5/phase4-judgment-day`): migration 002's round-2 triggers close
-- every UPDATE/INSERT/INSERT-OR-REPLACE path that could fabricate a
-- candidate/campaign STATE once an `oos_results` row exists, but
-- `oos_results` itself had no INSERT-side check that the referenced
-- candidate actually belongs to the referenced campaign and is still
-- OPTIMIZED at insert time. Without this trigger, a raw 2-statement
-- sequence -- INSERT a passed=1 oos_results row for a candidate
-- belonging to a DIFFERENT campaign (or one that is not OPTIMIZED), then
-- UPDATE that candidate's state -- could still fabricate a pass, because
-- `candidates_oos_passed_requires_passed_result` only checks that SOME
-- passed=1 row exists for (candidate_id, campaign_id); it does not
-- constrain how that row got there. This trigger closes the fabrication
-- at its origin: the oos_results INSERT itself.
--
-- The legitimate path (`rtb.campaign.service.record_oos_result()`)
-- inserts the oos_results row FIRST, in the same transaction, BEFORE it
-- ever updates the candidate's state to a post-OOS value -- so at INSERT
-- time the candidate is still OPTIMIZED and this check passes exactly as
-- today. Ordering is unaffected; this only rejects the raw-SQL bypass.
CREATE TRIGGER oos_results_insert_requires_owned_optimized_candidate
BEFORE INSERT ON oos_results
WHEN NOT EXISTS (
    SELECT 1 FROM candidates
    WHERE id = NEW.candidate_id
      AND campaign_id = NEW.campaign_id
      AND state = 'OPTIMIZED'
)
BEGIN
    SELECT RAISE(ABORT,
        'oos_results insert requires candidate owned by campaign, in OPTIMIZED state');
END;
"""

_MIGRATION_004_MONTE_CARLO_RESULTS = """
-- Phase 5 PR2 (change `phase-5-monte-carlo-robustness`): additive
-- persistence for `rtb.robustness.models.MonteCarloResult`, linked to
-- the candidate the Monte-Carlo gate evaluated. `candidate_id` is
-- UNIQUE -- the sanctioned write path
-- (`rtb.campaign.montecarlo_gate.evaluate_monte_carlo_gate()`) inserts
-- at most one row per candidate, since it only runs once the candidate
-- leaves SENSITIVITY_PASSED. No new triggers on `candidates`,
-- `campaigns`, `oos_results`, or `transition_log` -- this migration
-- does not touch the OOS write-once invariant or any prior migration.
CREATE TABLE monte_carlo_results (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL UNIQUE REFERENCES candidates (id),
    backtest_id INTEGER REFERENCES backtests (id),
    passed INTEGER NOT NULL CHECK (passed IN (0, 1)),
    real_max_drawdown REAL NOT NULL,
    result_json TEXT NOT NULL,      -- rtb.robustness.models.MonteCarloResult.to_json()
    recorded_at_utc TEXT NOT NULL
) STRICT;
"""

_MIGRATION_005_WALK_FORWARD_RESULTS = """
-- change `campaign-walk-forward`: additive persistence for
-- `rtb.walkforward.models.WalkForwardResult`, linked to the candidate
-- the walk-forward gate evaluated. `candidate_id` is UNIQUE -- the
-- sanctioned write path
-- (`rtb.campaign.walk_forward_gate.evaluate_walk_forward_gate()`)
-- inserts at most one row per candidate, since it only runs once the
-- candidate leaves OUT_OF_SAMPLE_PASSED. Fold windows and per-fold
-- metrics are stored as separate JSON columns (not one nested blob)
-- so each can be queried/inspected independently. No `backtest_id` FK
-- -- N fold backtests exist per row; the evidence is self-contained in
-- the JSON columns (design decision, "No backtest_id FK"). No new
-- triggers on `candidates`, `campaigns`, `oos_results`, or
-- `transition_log` -- this migration does not touch the OOS
-- write-once invariant or any prior migration, mirroring migration
-- 004's reasoning exactly.
CREATE TABLE walk_forward_results (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL UNIQUE REFERENCES candidates (id),
    fold_windows_json TEXT NOT NULL,    -- list of rtb.walkforward.models.FoldWindow.to_dict()
    fold_metrics_json TEXT NOT NULL,    -- list of rtb.walkforward.models.FoldResult.to_dict()
    profitable_fold_fraction REAL NOT NULL,
    max_fold_profit_share REAL NOT NULL,
    passed INTEGER NOT NULL CHECK (passed IN (0, 1)),
    recorded_at_utc TEXT NOT NULL
) STRICT;
"""

_MIGRATION_006_SENSITIVITY_RESULTS = """
-- change `campaign-sensitivity` (Phase 5, FINAL slice): additive
-- persistence for `rtb.sensitivity.models.SensitivityResult`, linked to
-- the candidate the sensitivity gate evaluated. `candidate_id` is
-- UNIQUE -- the sanctioned write path
-- (`rtb.campaign.sensitivity_gate.evaluate_sensitivity_gate()`) inserts
-- at most one row per candidate, since it only runs once the candidate
-- leaves WALK_FORWARD_PASSED. The base params this grid was bound to,
-- the grid points, and per-point metrics are stored as separate JSON
-- columns (not one nested blob) so each can be queried/inspected
-- independently, mirroring migration 005's shape. No `backtest_id` FK
-- -- N grid-point backtests exist per row; the evidence is
-- self-contained in the JSON columns. No new triggers on `candidates`,
-- `campaigns`, `oos_results`, or `transition_log` -- this migration does
-- not touch the OOS write-once invariant or any prior migration,
-- mirroring migrations 004/005's reasoning exactly.
CREATE TABLE sensitivity_results (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL UNIQUE REFERENCES candidates (id),
    base_params_json TEXT NOT NULL,     -- rtb.sensitivity.models.SensitivityResult.base_params
    grid_points_json TEXT NOT NULL,     -- list of rtb.sensitivity.models.GridPoint.to_dict()
    grid_metrics_json TEXT NOT NULL,    -- list of rtb.sensitivity.models.GridPointResult.to_dict()
    robust_point_fraction REAL NOT NULL,
    baseline_net_profit REAL NOT NULL,
    evaluation_from_utc TEXT NOT NULL,  -- the shared in-sample window every grid point ran over
    evaluation_to_utc TEXT NOT NULL,
    passed INTEGER NOT NULL CHECK (passed IN (0, 1)),
    recorded_at_utc TEXT NOT NULL
) STRICT;
"""

MIGRATIONS: tuple[tuple[int, str], ...] = (
    (1, _MIGRATION_001_INITIAL_SCHEMA),
    (2, _MIGRATION_002_CAMPAIGNS),
    (3, _MIGRATION_003_OOS_INSERT_OWNERSHIP_GUARD),
    (4, _MIGRATION_004_MONTE_CARLO_RESULTS),
    (5, _MIGRATION_005_WALK_FORWARD_RESULTS),
    (6, _MIGRATION_006_SENSITIVITY_RESULTS),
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
            # `executescript()` bypasses the connection's own transaction
            # management entirely — it runs the raw SQL text as-is, so
            # under `isolation_level=None` (true autocommit,
            # `phase-4b-resilience-hardening` WU-1) each statement in the
            # script would otherwise commit individually, one at a time.
            # Transaction control MUST therefore live inside the script
            # text itself: `BEGIN IMMEDIATE` up front, the migration's own
            # DDL, the `PRAGMA user_version` bump (transactional along
            # with the DDL — both are part of the database header/schema
            # and are rolled back together on failure), then `COMMIT` —
            # spec `storage-transactions`, requirement "Migrations apply
            # atomically". A failure partway through leaves an explicit
            # open transaction on `conn`; `conn.rollback()` restores both
            # the schema AND `user_version` to their pre-migration state
            # before the exception propagates, so a partial migration
            # never leaves a half-applied schema or a stale-but-advanced
            # version number behind (`db.connect()` closes the connection
            # on top of this, per its own docstring).
            script = f"BEGIN IMMEDIATE;\n{sql_script}\nPRAGMA user_version = {version};\nCOMMIT;"
            try:
                conn.executescript(script)
            except Exception:
                conn.rollback()
                raise
    return target
