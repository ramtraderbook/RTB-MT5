# Delta for Storage Migration Attestation

## ADDED Requirements

### Requirement: Operator Migration Is Backed Up, Verified, and Restorable

The workflow MUST verify a backup before offline mutation. Success MUST require version 29, attestation, integrity, and rowid audit. Failure MUST retain the database and atomically restore the backup, never down-migrate.

#### Scenario: Verified migration completes

- GIVEN a backed-up schema-26 database
- WHEN migration succeeds
- THEN version 29 and all checks pass

#### Scenario: Failure restores exact bytes

- GIVEN migration or verification fails
- WHEN rollback runs
- THEN exact prior bytes are restored and the failed database retained
