# storage-list-queries Specification

## Purpose

Additive, read-only enumeration methods on the existing storage repositories
(`CampaignRepository`, `CandidateRepository`, `ApprovedPackageRepository`,
`AuditResultRepository`) so the web API (and any future consumer) can list
stored rows without introducing a schema change or a new write path.

## Requirements

### Requirement: list_* Methods Are Additive and Read-Only

Each new `list_*` method MUST issue only SELECT statements, MUST NOT alter
`schema.py` or any migration, and MUST NOT change the behavior or signature
of any existing repository method.

#### Scenario: New methods coexist with existing methods unchanged

- GIVEN a repository with an existing `get()`/`create()`/`insert()` method
- WHEN the new `list_*` method is added to the same class
- THEN the existing method's signature and behavior are unchanged and all
  its existing tests still pass

#### Scenario: list_* issues no write statement

- GIVEN any `list_*` method is called
- WHEN its SQL is inspected
- THEN it contains only a `SELECT` statement, with no `INSERT`, `UPDATE`, or
  `DELETE`

### Requirement: CampaignRepository.list_campaigns() Enumerates All Campaigns

`CampaignRepository` MUST expose `list_campaigns()` returning every
persisted `Campaign` row.

#### Scenario: Returns all persisted campaigns

- GIVEN three campaigns have been created
- WHEN `list_campaigns()` is called
- THEN it returns all three as `Campaign` instances

### Requirement: CandidateRepository.list_candidates_for_campaign() Enumerates Candidates by Campaign

`CandidateRepository` MUST expose
`list_candidates_for_campaign(campaign_id)` returning every `Candidate` row
belonging to that campaign and none from other campaigns.

#### Scenario: Returns only the named campaign's candidates

- GIVEN candidates exist under two different campaigns
- WHEN `list_candidates_for_campaign()` is called with one campaign's id
- THEN it returns only that campaign's candidates

### Requirement: ApprovedPackageRepository.list_approved_packages() Enumerates All Approved Packages

`ApprovedPackageRepository` MUST expose `list_approved_packages()`
returning every persisted `ApprovedPackageRecord`.

#### Scenario: Returns all approved packages

- GIVEN two candidates have been frozen into approved packages
- WHEN `list_approved_packages()` is called
- THEN it returns both records

### Requirement: AuditResultRepository.list_audit_results() Enumerates Audit Results

`AuditResultRepository` MUST expose `list_audit_results()` returning every
persisted `AuditResult` row, independent of the existing
`list_for_package()` filtered method.

#### Scenario: Returns all audit results across packages

- GIVEN audit results exist for two different approved packages
- WHEN `list_audit_results()` is called
- THEN it returns results for both packages, unfiltered

#### Scenario: No pagination or filtering required in v1

- GIVEN the single-user, small local database this API serves
- WHEN any `list_*` method is called
- THEN it returns the complete unfiltered, unpaginated result set

### Requirement: Complete interpretation histories

Read repositories MUST return ordered transition, optimization, design, candidate, and report-linkage records, including failed and legacy histories, using SELECT-only operations.

#### Scenario: Failed attempts retained

- GIVEN a candidate has passing and failing historical attempts
- WHEN its histories are listed
- THEN every persisted relevant record is returned deterministically
- AND no row is inserted, updated, or deleted
