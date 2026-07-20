# strategy-persistence Specification

## Purpose

Provides the SQLite registry's strategy identity layer: schema init/migrations and the `strategies` table (strategy_id, magic_number, symbol, timeframe, version). Forward-compatible substrate for Phase 4-7 tables (campaigns, deployments, audits).

Identity model: `strategy_id` is the STABLE lineage key shared across every version of a strategy (e.g. `EURUSD_H1_0021` for both v1.0.0 and v1.1.0). `(strategy_id, version)` is UNIQUE — exactly one `strategies` row per version. `magic_number` is UNIQUE PER VERSION, globally unique across the table — it is the per-running-EA account-isolation key, so two concurrent versions must never share one (they would collide on the account).

## Requirements

### Requirement: Schema Initialization Is Idempotent and Versioned

The system MUST create the SQLite schema (WAL mode, foreign keys enabled) on first use and MUST track a `schema_version` value. Re-running init against an already-initialized database MUST NOT alter existing data.

#### Scenario: first run creates schema

- GIVEN no database file exists at the configured path
- WHEN the storage layer initializes
- THEN it creates `strategies`, `backtests`, `deals` tables and records the current `schema_version`

#### Scenario: repeated init is a no-op

- GIVEN a database already initialized at the current `schema_version`
- WHEN the storage layer initializes again
- THEN no tables are dropped or recreated and existing rows are unchanged

### Requirement: Migrations Are Additive and Forward-Only

The system MUST apply schema migrations in increasing `schema_version` order and MUST NOT support downgrading a database to an older `schema_version`. Migrations MUST only add columns/tables, never silently drop or repurpose existing ones.

#### Scenario: migration applied on version mismatch

- GIVEN a database at `schema_version` N and code expecting `schema_version` N+1
- WHEN the storage layer initializes
- THEN it applies the N+1 migration additively and updates the stored `schema_version` to N+1

#### Scenario: downgrade attempt is rejected

- GIVEN a database at `schema_version` N+1 and code expecting `schema_version` N
- WHEN the storage layer initializes
- THEN it raises an explicit error and does not modify the database

### Requirement: Migration Failure Leaves the Schema Consistent

Migrations MUST apply per the `storage-transactions` atomicity guarantee. A partial migration failure MUST NOT leave a partial schema; `schema_version` MUST remain at its pre-migration value, and the database MUST remain openable on a subsequent connect, with the migration safely retryable.

#### Scenario: partial migration failure does not brick the database

- GIVEN a database at `schema_version` N
- WHEN the migration to N+1 fails after creating some but not all of its schema objects
- THEN `schema_version` remains N, no partial objects from the failed migration exist, and a subsequent connect reopens the database and can retry the migration without a "table already exists" error

### Requirement: Strategies Are Registered With Identity Fields

The system MUST allow creating a `strategies` row with `strategy_id`, `magic_number`, `symbol`, `timeframe`, and `version`, and MUST allow reading a strategy back by `strategy_id` (returning all versions of that lineage).

#### Scenario: register a new strategy

- GIVEN a strategy_id, magic_number, symbol, timeframe, and version not yet present
- WHEN the caller registers the strategy
- THEN a `strategies` row is created with those fields
- AND reading by `strategy_id` returns that row among the lineage's versions

#### Scenario: duplicate (strategy_id, version) is rejected

- GIVEN a `strategies` row already exists for a given `strategy_id` and `version`
- WHEN the caller attempts to register another strategy with the same `strategy_id` and `version`
- THEN the system raises an explicit error and does not create a second row

#### Scenario: duplicate magic_number is rejected

- GIVEN a `strategies` row already exists with a given `magic_number`
- WHEN the caller attempts to register another strategy (any strategy_id/version) with that same `magic_number`
- THEN the system raises an explicit error and does not create a second row

### Requirement: register() Handles a Concurrent-Duplicate Race With a Typed Error

If a concurrent insert wins a race on `(strategy_id, version)` or `magic_number` uniqueness between the pre-check and the insert (TOCTOU), `register()` MUST catch the resulting database-level constraint violation and raise the same typed domain error used for the non-concurrent duplicate case. It MUST NOT let a raw `IntegrityError` leak to the caller.

#### Scenario: concurrent duplicate insert race raises a typed error

- GIVEN two concurrent `register()` calls for the same `(strategy_id, version)`
- WHEN both proceed past an initial uniqueness check and one insert wins the race
- THEN the losing call raises the same typed duplicate-registration error as a synchronous duplicate attempt, not a raw `IntegrityError`

### Requirement: A New Strategy Version Is a New Row Sharing Strategy-ID Lineage

A strategy version change MUST be persisted as a new `strategies` row that shares the SAME `strategy_id` (stable lineage key) as its predecessor, with an incremented `version` and a NEW, globally unique `magic_number`. The system MUST NOT mutate a previous version's row in place. Baselines MUST NOT carry over automatically to the new version (see `baseline-comparison`).

#### Scenario: new version registered

- GIVEN an existing strategy row with strategy_id S, version 1, and magic_number M1
- WHEN a new version is registered for the same strategy_id S with version 2 and a new magic_number M2 (M2 != M1)
- THEN a new `strategies` row is created for version 2
- AND the version 1 row remains unchanged
- AND both rows share strategy_id S but have distinct magic_numbers

#### Scenario: registering a new version succeeds

- GIVEN an existing strategy row with strategy_id S, version 1
- WHEN the caller registers strategy_id S, version 2, with a magic_number not used by any existing row
- THEN registration succeeds and both versions are readable under strategy_id S

#### Scenario: version lineage is queryable

- GIVEN two or more `strategies` rows sharing the same strategy_id
- WHEN the caller queries by strategy_id
- THEN all versions of that lineage are returned, ordered by version
