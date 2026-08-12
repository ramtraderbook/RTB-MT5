# Delta for storage-list-queries

## ADDED Requirements

### Requirement: Complete interpretation histories

Read repositories MUST return ordered transition, optimization, design, candidate, and report-linkage records, including failed and legacy histories, using SELECT-only operations.

#### Scenario: Failed attempts retained

- GIVEN a candidate has passing and failing historical attempts
- WHEN its histories are listed
- THEN every persisted relevant record is returned deterministically
- AND no row is inserted, updated, or deleted
