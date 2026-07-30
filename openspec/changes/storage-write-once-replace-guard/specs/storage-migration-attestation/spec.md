# storage-migration-attestation (delta)

## MODIFIED Requirements

### Requirement: Ledger Rows Are Write-Once

`schema_migrations` rows MUST be protected such that no committed row can be updated, deleted, **or overwritten by re-inserting its own identity**, and this protection MUST hold irrespective of the connection's `recursive_triggers` setting.

A `BEFORE UPDATE` + `BEFORE DELETE` trigger pair alone does NOT satisfy this requirement. `INSERT OR REPLACE` is DELETE+INSERT, and with `recursive_triggers` OFF — SQLite's default, and therefore the setting of every connection this codebase did not open — REPLACE's internal conflict-resolution DELETE does not fire `BEFORE DELETE` triggers. A `BEFORE INSERT ... WHEN EXISTS` guard is therefore REQUIRED as well: it fires while the prior row is still present, before REPLACE's DELETE, and so does not depend on the PRAGMA.

(Previously: defined write-once as "no row can be updated or deleted after insertion", with UPDATE and DELETE as its only two scenarios. A `REPLACE` is neither of those from the caller's side and rewrote the row anyway — the requirement's own definition was the origin of the gap, so restating it is part of closing it.)

#### Scenario: update attempt is refused

- GIVEN a `schema_migrations` row already committed
- WHEN an `UPDATE` targeting that row is attempted
- THEN it is refused with an explicit `RAISE(...)` message and the row is unchanged

#### Scenario: delete attempt is refused

- GIVEN a `schema_migrations` row already committed
- WHEN a `DELETE` targeting that row is attempted
- THEN it is refused and the row remains

#### Scenario: re-inserting a committed version is refused on a default connection

- GIVEN a `schema_migrations` row already committed for version N
- AND a raw connection whose `recursive_triggers` is at SQLite's default (OFF)
- WHEN an `INSERT OR REPLACE` supplying version N is attempted
- THEN it is refused with an explicit `RAISE(...)` message naming the write-once violation
- AND that row's `script_sha256` and `schema_sha256` are unchanged

#### Scenario: verification still reports verified after the guard is added

- GIVEN a database migrated to the version that adds the guard
- WHEN `verify_migration_attestation()` is called
- THEN it returns `verified`, and the guard's own migration appears in the ledger as `executed` with its true script hash

## ADDED Requirements

### Requirement: Every Self-Declared Write-Once Table Resists Identity Re-Insertion

Every table this schema declares write-once or append-only MUST carry a `BEFORE INSERT` guard refusing an insert whose identity already exists, in addition to any `BEFORE UPDATE` / `BEFORE DELETE` triggers. The guard MUST cover the table's primary key **and every UNIQUE constraint**, because `INSERT OR REPLACE` overwrites on any uniqueness conflict — a guard covering only the primary key leaves the bypass open through the other constraints.

This requirement governs `schema_migrations`, `backtests`, `strategies` and `transition_log`. It does NOT govern `deals` or `baselines`, which carry no triggers and have never declared themselves write-once; constraining those is a separate mutability decision.

#### Scenario: a forged evidence row is refused

- GIVEN a committed `backtests` row
- AND a raw connection with `recursive_triggers` at its default (OFF)
- WHEN an `INSERT OR REPLACE` re-supplies that row's `id` or its `run_hash` with a different `total_net_profit`
- THEN it is refused and the stored metrics are unchanged

#### Scenario: a UNIQUE constraint other than the primary key is also covered

- GIVEN a committed `strategies` row
- WHEN an `INSERT OR REPLACE` conflicts on `(strategy_id, version)` or on `magic_number` rather than on `id`
- THEN it is refused

#### Scenario: the append-only audit trail cannot be rewritten

- GIVEN a committed `transition_log` row recording a state transition
- WHEN an `INSERT OR REPLACE` re-supplies that row's `id` with a different `to_state`
- THEN it is refused and the recorded transition is unchanged

#### Scenario: legitimate appends are unaffected

- GIVEN any of these four tables
- WHEN a row is inserted the way production inserts it — a plain `INSERT INTO` that omits the rowid, carrying a fresh identity
- THEN the insert succeeds

#### Scenario: a duplicate plain insert still raises the same class of error

- GIVEN a committed row
- WHEN a plain `INSERT INTO` duplicates a UNIQUE constraint
- THEN an integrity error is raised, as it was before the guard existed
- AND callers that classify such a race by re-reading, rather than by matching the message text, behave identically
