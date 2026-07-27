# storage-migration-attestation Specification

## Purpose

Provides a per-database, tamper-EVIDENT record of which migration bytes actually executed and whether the live schema still matches that record — closing the gap where `PRAGMA user_version` alone cannot distinguish a correctly-migrated database from a hand-edited or partially-applied one. Tamper-evident, not tamper-proof: a writer with full database access can rewrite the ledger too. The trust root remains the codebase plus the existing test-side golden hashes (`test_storage_schema_migration_006.py`).

## Requirements

### Requirement: Ledger Records Each Applied Migration Atomically

Migration 019 MUST create a `schema_migrations` table with columns `version` (PK), `script_sha256`, `schema_sha256`, `applied_at`, and `source`. Every migration from 019 onward MUST insert exactly one ledger row inside the SAME `BEGIN IMMEDIATE…COMMIT` script that applies that migration's DDL and bumps `PRAGMA user_version` — never a separate transaction.

#### Scenario: ledger row commits atomically with its migration

- GIVEN a database applying migration N (N >= 19)
- WHEN the migration's script executes successfully
- THEN a single `COMMIT` persists the DDL, the `user_version` bump, AND the ledger row for N together

#### Scenario: failed migration leaves no ledger row

- GIVEN a database applying migration N (N >= 19)
- WHEN the script fails partway through
- THEN the transaction rolls back and no row for N exists in `schema_migrations` — spec `storage-transactions`, requirement "Migrations Apply Atomically"

### Requirement: Two Hashes Attest Two Distinct Threats

`script_sha256` MUST be the SHA-256 of the exact SQL script text applied for that migration (proves executed bytes match this codebase's `MIGRATIONS` revision). `schema_sha256` MUST be a canonical SHA-256 over the ordered `sqlite_master` rows immediately after that migration completes (proves the live schema matches the recorded result). Both MUST be computed in-process from an in-memory replay of `MIGRATIONS` — never from runtime golden constants.

#### Scenario: script hash detects a revision mismatch

- GIVEN a database whose ledger row for version N records `script_sha256` = H
- WHEN `MIGRATIONS[N]`'s script text in this codebase hashes to a different value
- THEN verification (below) reports a mismatch for version N

#### Scenario: schema hash detects a post-hoc edit

- GIVEN a database whose ledger row for version N records `schema_sha256` = H
- WHEN the live schema is hand-edited after migration N so its canonical hash no longer equals H
- THEN verification reports a mismatch for version N

### Requirement: Verify-Then-Adopt For a Pre-Ledger Database

When migration 019 runs against a database at `user_version` 18 with no `schema_migrations` table, it MUST replay migrations 1..18 in an in-memory database and compare the canonical schema hash of that replay against the live database's canonical schema hash before mutating anything.

#### Scenario: matching schema backfills honestly

- GIVEN a v18 database with no ledger and a schema hash matching the in-memory replay of 1..18
- WHEN migration 019 runs
- THEN rows for versions 1..18 are backfilled with `source='backfilled'`, proving schema equivalence only — NOT that those exact scripts executed historically — and migration 019 proceeds to create its own row

#### Scenario: mismatched schema fails closed with no mutation

- GIVEN a v18 database whose live schema hash does NOT match the in-memory replay of 1..18
- WHEN migration 019 runs
- THEN a typed schema-attestation-mismatch error is raised, no ledger row is written, no DDL is executed, and `user_version` and the existing schema are left exactly as they were

### Requirement: Migration 019's Own Row Is Self-Reported

The ledger row for version 019 MUST use `source='self'` (or an equivalent explicit value distinct from `'backfilled'`), documenting that the transaction which creates the ledger cannot independently attest its own genesis.

#### Scenario: self-reported source is distinguishable from backfilled rows

- GIVEN migration 019 completes on any database
- WHEN its own ledger row is inspected
- THEN `source` is `'self'`, distinct from the `'backfilled'` value used for rows 1..18

### Requirement: Explicit Verification Entry Point

The system MUST provide `verify_migration_attestation(conn)`, callable only at migration completion or by explicit operator/audit request — never on plain connect. It MUST distinguish at least three outcomes: all rows match their expected hashes; rows are present but include `source='backfilled'` entries; or the `schema_migrations` table is absent entirely.

#### Scenario: clean attestation reports match

- GIVEN a database where every ledger row's `script_sha256` and `schema_sha256` match the in-process replay
- WHEN `verify_migration_attestation(conn)` runs
- THEN it reports a fully-attested match with no error

#### Scenario: mismatch is reported, not silently accepted

- GIVEN a database with a ledger row whose recorded hash no longer matches the current codebase or live schema
- WHEN `verify_migration_attestation(conn)` runs
- THEN it raises/returns a typed mismatch result identifying the offending version

#### Scenario: absent ledger is reported as unattested, not as an error

- GIVEN a pre-019 database opened without ever running migration 019
- WHEN `verify_migration_attestation(conn)` runs
- THEN it reports an explicit "no ledger present" outcome distinct from both match and mismatch

### Requirement: Ledger Rows Are Write-Once

`schema_migrations` rows MUST be protected by a write-once trigger, per the project's existing write-once convention, so no row can be updated or deleted after insertion.

#### Scenario: update attempt is refused

- GIVEN a `schema_migrations` row already committed
- WHEN an `UPDATE` targeting that row is attempted
- THEN it is refused with an explicit `RAISE(...)` message and the row is unchanged

#### Scenario: delete attempt is refused

- GIVEN a `schema_migrations` row already committed
- WHEN a `DELETE` targeting that row is attempted
- THEN it is refused and the row remains

### Requirement: Existing Write-Once Triggers Remain Unweakened

Migration 019 MUST NOT modify, relax, or remove any trigger created by migrations 001-018 (including `strategy_designs_design_json_immutable`, `strategy_designs_terminal_immutable`, and `strategy_designs_fingerprint_immutable`).

#### Scenario: golden hashes for 001-018 are unaffected

- GIVEN the golden-hash tests pinning migrations 001-006 and the structural checks covering 007-018
- WHEN migration 019 is added
- THEN every prior migration's script text and hash are unchanged
