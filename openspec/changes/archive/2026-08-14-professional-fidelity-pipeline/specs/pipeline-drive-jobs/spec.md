# Delta for Pipeline Drive Jobs

## ADDED Requirements

### Requirement: Attributed Idempotent Admission

Every costly operator job MUST persist the initiating action, exact campaign/candidate/request identity, normalized intent hash, and idempotency key. Re-admission with the same key and intent MUST return the existing job; the same key with different intent MUST be refused.

#### Scenario: Duplicate submission

- GIVEN an admitted drive job and an identical repeated request
- WHEN admission receives the same idempotency key
- THEN the existing job is returned and no second process starts

#### Scenario: Reused key changes candidate

- GIVEN an idempotency key belongs to candidate A
- WHEN it is submitted for candidate B
- THEN admission refuses the conflict before process launch

### Requirement: Job Projection Preserves Origin

Every job response MUST expose the persisted action and target identities rather than deriving them from the current route or form state.

#### Scenario: UI route changes

- GIVEN an active job and a later route change
- WHEN its projection is read
- THEN its original target identity remains unchanged

