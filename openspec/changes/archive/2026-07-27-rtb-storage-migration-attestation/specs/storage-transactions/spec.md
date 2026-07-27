# Delta for storage-transactions

## MODIFIED Requirements

### Requirement: Migrations Apply Atomically

Each migration step's DDL changes, the corresponding `user_version` bump, and (from migration 019 onward) its `schema_migrations` ledger row MUST be applied within a single transaction. A failure partway through a migration MUST leave the schema, `user_version`, and the ledger exactly as they were before the migration started — never a partially-applied schema and never a DDL change recorded without its matching ledger row, or vice versa.
(Previously: covered only DDL + `user_version` — extended to include the migration-019+ ledger row as an inseparable part of the same atomic unit.)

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
