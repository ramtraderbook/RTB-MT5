# Delta for Storage Transactions

## ADDED Requirements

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
