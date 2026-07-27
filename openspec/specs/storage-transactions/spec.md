# storage-transactions Specification

## Purpose

Provides the shared atomic-transaction primitive used by all multi-statement storage operations and schema migrations in `rtb.storage.db`. Guarantees all-or-nothing persistence: a multi-statement operation either fully commits or leaves zero trace of its partial effects, even under a mid-sequence failure such as "database is locked" or a crash.

## Requirements

### Requirement: Transaction Context Manager Wraps Multi-Statement Operations

The system MUST provide a transaction context manager that issues `BEGIN` on entry, `COMMIT` on normal exit, and `ROLLBACK` on any exception (re-raising the exception after rollback).

#### Scenario: successful multi-statement operation commits

- GIVEN a caller opens the transaction context and issues multiple statements
- WHEN all statements succeed and the context exits normally
- THEN a single `COMMIT` persists every statement's effect together

#### Scenario: exception mid-sequence rolls back

- GIVEN a caller opens the transaction context and issues multiple statements
- WHEN an exception (e.g. simulated "database is locked") occurs after the first statement but before the last
- THEN the context issues `ROLLBACK`, no statement's effect is persisted, and the exception propagates to the caller

### Requirement: Rollback Leaves No Partial State

Any storage operation composed inside the transaction context MUST leave zero rows or side effects from that operation when it fails partway, regardless of which statement in the sequence failed.

#### Scenario: failure on the last statement still rolls back earlier ones

- GIVEN a sequence of three statements inside one transaction context
- WHEN the third statement raises after the first two succeeded
- THEN all three statements' effects are rolled back — none of the first two remain committed

### Requirement: busy_timeout Is Set On Connect

Every connection MUST set `PRAGMA busy_timeout` to a nonzero value at connect time, so transient lock contention retries within SQLite instead of immediately raising "database is locked".

#### Scenario: transient lock contention retries instead of failing immediately

- GIVEN a connection with `busy_timeout` configured
- AND another connection briefly holds a write lock
- WHEN a statement is issued on the first connection
- THEN it waits up to the configured timeout before either succeeding or failing, rather than failing instantly

### Requirement: Migrations Apply Atomically

Each migration step's DDL changes, the corresponding `user_version` bump, and (from migration 019 onward) its `schema_migrations` ledger row MUST be applied within a single transaction. A failure partway through a migration MUST leave the schema, `user_version`, and the ledger exactly as they were before the migration started — never a partially-applied schema and never a DDL change recorded without its matching ledger row, or vice versa.

#### Scenario: migration failure leaves schema and version unchanged

- GIVEN a database at `user_version` N
- WHEN a migration to N+1 fails after creating some but not all of its objects
- THEN the transaction rolls back, `user_version` remains N, and none of the migration's new objects exist

#### Scenario: reconnect after a failed migration is still possible

- GIVEN a migration previously failed and rolled back
- WHEN a new connection opens against the same database
- THEN it reads `user_version` N (unchanged), does not encounter "already exists" errors, and can retry the migration

#### Scenario: migration failure leaves no orphaned ledger row

- GIVEN a database applying migration N (N >= 19) whose script includes both the DDL and the `schema_migrations` INSERT
- WHEN the script fails after the DDL executes but before the script's `COMMIT`
- THEN the rollback removes the DDL's effects AND no ledger row for N exists — DDL and ledger row commit or roll back together, never independently

#### Scenario: concurrent cold-start race still resolves without ledger drift

- GIVEN two processes both read `user_version` 18 and both attempt migration 019 concurrently
- WHEN the losing process's `executescript()` fails because the winner already committed migration 019 (DDL, version bump, and ledger row together)
- THEN the loser re-reads `user_version`, observes it has already reached 19, treats the migration as a no-op rather than raising, and no duplicate or missing ledger row results — the existing Judgment Day R1 cold-start race handling is unchanged by the ledger's addition

### Requirement: Connection Is Closed on Migration-Failure Path

If migration fails, the connection MUST be closed before the error propagates to the caller; it MUST NOT be leaked open.

#### Scenario: migration raises and connection is closed

- GIVEN a connection is opened and migration begins
- WHEN the migration raises an error
- THEN the connection object is closed before the error surfaces to the caller

### Requirement: Migration 010 Is Additive and Forward-Only

Migration 010 (`user_version` 9→10) MUST add only the new `optimization_results` table and its INSERT-origin/evidence-required triggers — no changes to existing tables/columns. Migrations 001-009 MUST remain byte-identical (009 golden-hash-pinned). Every `RAISE(...)` message introduced by migration 010 MUST be a single string literal (no `||`), per the existing schema-wide RAISE-lint scan.

#### Scenario: Migration applied on top of migration 009
- GIVEN the migration-009 schema is present
- WHEN migration 010 runs
- THEN `user_version` becomes 10, `optimization_results` and its triggers exist, and all prior tables, columns, and rows are unchanged

#### Scenario: Golden hash of 001-009 is unaffected
- GIVEN the golden-hash test pinning migrations 001-009
- WHEN migration 010 is applied
- THEN the golden hash for 001-009 still matches — migration 010 adds nothing to their DDL

#### Scenario: RAISE-lint scan covers migration 010
- GIVEN the RAISE-lint structural test scanning `schema.py`
- WHEN it runs after migration 010 is added
- THEN it finds zero `||` concatenations in migration 010's new trigger messages
