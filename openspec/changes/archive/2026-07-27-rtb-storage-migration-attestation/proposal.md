# Proposal: Storage Migration Attestation (R2-C7)

## Intent

Close audit finding R2-C7 (MEDIUM): `PRAGMA user_version` asserts, but does not attest, which migration bytes a database actually executed. A hand-edited schema, a version bump whose DDL never ran, or a database built by a different `MIGRATIONS` revision are indistinguishable from a correct v18 database. Add a per-database, tamper-EVIDENT record of applied migrations plus a verification path.

Honest limit: SQLite offers no cryptographic root of trust — a writer with full DB access can rewrite the ledger too. This is tamper-evidence against drift, partial application, and revision mismatch; NOT tamper-proof against a privileged adversary. The trust root remains the codebase plus the existing test-side golden hashes (pinned since `test_storage_schema_migration_006.py`).

## Scope

### In Scope
- Migration 019: `schema_migrations` ledger (`version`, `script_sha256`, `schema_sha256`, `applied_at`, `source`), write-once triggers per house convention.
- `apply_migrations()` appends the ledger INSERT into each migration's existing `BEGIN IMMEDIATE…COMMIT` script — atomic with the DDL, so recorded == executed and the Judgment Day R1 cold-start race handling is unchanged.
- Canonical schema hashing over ordered `sqlite_master` rows.
- Adoption path for existing v18 databases (below).
- Explicit `verify_migration_attestation(conn)` audit function + typed errors; structural and unit tests.

### Out of Scope
- Verification on every connect (hot-path cost; SQLite-version `sqlite_master` text drift could fail-closed falsely).
- MCP tools or any `Capability` change — safety invariant untouched.
- Signatures/HMAC (key would live beside the DB; false security).
- Data-row attestation; any change to existing write-once triggers.

## Capabilities

### New Capabilities
- `storage-migration-attestation`: ledger, hashing, adoption, and audit verification.

### Modified Capabilities
- `storage-transactions`: "Migrations Apply Atomically" extends to the ledger row.

## Approach

Two hashes close different threats: `script_sha256` proves the executed bytes match this codebase's `MIGRATIONS` (revision mismatch); `schema_sha256` proves the live schema matches the recorded result (post-hoc edits, caught at audit time). Expected values come from replaying `MIGRATIONS` into an in-memory DB in-process — no runtime golden constants, same SQLite build on both sides. Verification runs at migration completion and on explicit audit call only.

**Adoption (the hard question)** — recommended: verify-then-adopt. When 019 meets a ledger-less DB: replay 1..18 in memory, compare canonical schema hashes. Match → backfill rows with `source='backfilled'` (schema equivalence proven; execution history NOT proven — the row says so). Mismatch → typed error; operator repairs or explicitly blesses via documented override. Rejected: pure adopt-on-first-contact (silently blesses drift); fail-closed refusal (breaks every existing environment for zero forensic gain). Bootstrap honesty: 019's own row is self-reported by the transaction creating the ledger; a ledger cannot attest its own genesis.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/storage/schema.py` | Modified | Migration 019, ledger writes, hashing, verify function |
| `backend/tests/` | New | Migration 019, adoption, and attestation tests |
| `openspec/specs/` | New/Modified | New capability spec; `storage-transactions` delta |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| `sqlite_master` text varies across SQLite builds | Med | Compare only same-process replay vs live; never persisted-hash across builds without audit context |
| Backfill misread as historical proof | Low | `source` column + explicit spec language |
| Exceeds 400-line budget | High | Auto-chain two PRs (below) |

## Rollback Plan

Migration 019 is additive. Revert the change commits; pre-019 DBs are unaffected, post-019 DBs keep an inert extra table (forward-only policy already refuses downgrades).

## Dependencies

None external. Builds on `apply_migrations()` transaction structure and existing golden-hash test conventions.

## Size Estimate

~500–700 changed lines at house test density — does NOT fit one 400-line PR. Chain: PR1 = migration 019 + ledger writes + adoption; PR2 = verify function + structural tests + spec deltas.

## Success Criteria

- [ ] Fresh DB: every migration ≥019 gets a ledger row atomically; 1..18 backfilled with honest `source`.
- [ ] Existing v18 DB with matching schema adopts cleanly; drifted schema is refused with a typed error.
- [ ] `verify_migration_attestation()` distinguishes clean / backfilled / mismatched states.
- [ ] Structural scan confirms no trade symbols introduced; existing write-once triggers untouched.
