# Pipeline Drive Jobs Specification

## Requirements

### Requirement: Durable exclusive drive

The system SHALL persist normalized requests, owned identity, output, exit result, and one of `queued`, `running`, `succeeded`, `refused`, `failed`, or `lost`. It MUST reconcile restarts; prevent active terminal, campaign, or candidate overlaps; require applicable OOS confirmation without bypassing ownership, pin, state, terminal, or write-once guards; and release locks only after known tree completion. Completion MUST use the launch handle even when discovery misses the process. Restart MUST NOT infer success or resume work.
When shutdown races natural completion of an already-owned payload, it MUST
map `INVOKED_AFFECTED` or `INDETERMINATE` tree evidence to `lost`.
`NOT_INVOKED_NATURAL` and `INVOKED_NO_EFFECT` MUST preserve the composition
root's terminal outcome and evidence. A request alone is not termination proof.
Pre-ownership shutdown and restart reconciliation after kill-on-close remain
separate valid `lost` outcomes.
(Previously: exclusivity was terminal-only and restart depended on discovered identity.)

#### Scenario: Unconfirmed drive
- GIVEN required OOS confirmation is absent
- WHEN admission runs
- THEN no process starts or OOS evidence is spent

#### Scenario: Immediate exit completes
- GIVEN an owned payload exits before discovery
- WHEN its handle reports completion
- THEN output, exit code, result path, and terminal state persist and locks release

#### Scenario: Overlapping drive is refused
- GIVEN an active job shares any exclusive scope
- WHEN another drive is admitted
- THEN it is refused without a process

#### Scenario: API restarts after ownership loss
- GIVEN a prior owner closed on active work
- WHEN restart proves its tree absent
- THEN the job becomes `lost`, never succeeds or resumes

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
