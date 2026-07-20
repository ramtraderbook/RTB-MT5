# Delta for Parameter-Sensitivity Robustness

## MODIFIED Requirements

### Requirement: Single-Transaction Gate Atomicity and Guards

The gate MUST validate `candidate.campaign_id == campaign.id` before any write, raising a typed ownership error otherwise. It MUST raise loudly, before touching `conn`, if called while `conn` is already inside an open transaction. It MUST call the standalone `enforce_campaign_limits()` before, and outside, its own atomic block. It MUST then perform, inside exactly ONE `with transaction(conn):` block and in this order, the `sensitivity_results` insert FIRST, then the candidate-state UPDATE (a plain `UPDATE` so the migration-002 OOS-lock trigger and the migration-008 evidence-required trigger both still fire), then `transition_log` append(s); a mid-write failure MUST roll back all of it, leaving the candidate at its prior state with no orphaned rows, and a retried call MUST be safe. The gate MUST NOT insert, update, or delete any `oos_results` row.
(Previously: the candidate-state UPDATE and `transition_log` append preceded the `sensitivity_results` insert within the same transaction.)

#### Scenario: Ownership mismatch rejected before any write
- GIVEN a candidate whose `campaign_id` does not match the target campaign
- WHEN the sensitivity gate is evaluated
- THEN a typed ownership error is raised and no row is written

#### Scenario: Called inside an open transaction fails loudly
- GIVEN `conn` already has an open transaction
- WHEN the sensitivity gate is invoked
- THEN it raises immediately, before any statement executes

#### Scenario: Mid-write failure rolls back completely and retry succeeds
- GIVEN the `sensitivity_results` insert succeeded but the candidate-state UPDATE or `transition_log` append fails before commit
- WHEN the transaction rolls back
- THEN the candidate remains `WALK_FORWARD_PASSED`, no `sensitivity_results` row exists (the earlier insert is rolled back with the rest), and re-invoking the gate with the same inputs succeeds and produces exactly one evidence row

#### Scenario: OOS write-once lock preserved
- GIVEN a candidate in `WALK_FORWARD_PASSED` with an existing same-campaign `passed=1` `oos_results` row
- WHEN the sensitivity gate is evaluated
- THEN it reads that row but never inserts, updates, or deletes any `oos_results` row

#### Scenario: A passed evaluation reaches SENSITIVITY_PASSED with exactly one evidence row
- GIVEN a candidate in `WALK_FORWARD_PASSED` whose grid results pass the configured criterion
- WHEN the gate completes its transaction
- THEN exactly one `sensitivity_results` row exists (inserted before the UPDATE) and the candidate is `SENSITIVITY_PASSED`

#### Scenario: A failed evaluation reaches CANDIDATE_REJECTED with its evidence row
- GIVEN a candidate in `WALK_FORWARD_PASSED` whose grid results fail the configured criterion
- WHEN the gate completes its transaction
- THEN exactly one `sensitivity_results` row exists with `passed=0` (inserted before the UPDATE), the candidate is `CANDIDATE_REJECTED`, and the campaign is `CAMPAIGN_REJECTED`

#### Scenario: Migration-002 OOS-lock trigger still fires on the candidate UPDATE
- GIVEN the gate's plain `UPDATE candidates SET state = 'SENSITIVITY_PASSED'` (or `CANDIDATE_REJECTED`)
- WHEN that statement executes inside the gate's transaction, after the evidence insert
- THEN the existing migration-002 OOS-lock trigger evaluates exactly as it does for any other candidate state UPDATE

## ADDED Requirements

### Requirement: SENSITIVITY_PASSED Is Structurally Locked to Passing Evidence

Reaching `SENSITIVITY_PASSED` MUST be structurally impossible without a corresponding `passed=1` `sensitivity_results` row — enforced by a migration-008 `BEFORE UPDATE` trigger on `candidates` (mirroring the migration-002 OOS lock and the migration-007 approved-package lock), NOT merely by `transition()`'s refusal and the gate's own insert-before-update ordering. Conversely, inserting a `sensitivity_results` row MUST be structurally impossible unless the candidate is in `WALK_FORWARD_PASSED` at insert time — enforced by a migration-008 `BEFORE INSERT` trigger on `sensitivity_results` (mirroring migration-003's `oos_results` INSERT-origin guard). Together the two triggers close both forge directions.

#### Scenario: Raw UPDATE to SENSITIVITY_PASSED without evidence is refused
- GIVEN a candidate in `WALK_FORWARD_PASSED` with no `sensitivity_results` row
- WHEN a raw `UPDATE candidates SET state = 'SENSITIVITY_PASSED'` is issued directly, bypassing the gate
- THEN the migration-008 trigger raises, the statement fails, and the candidate remains `WALK_FORWARD_PASSED`

#### Scenario: Raw INSERT of evidence for a candidate not in the prior state is refused
- GIVEN a candidate NOT in `WALK_FORWARD_PASSED`
- WHEN a raw `INSERT INTO sensitivity_results` references that candidate
- THEN the migration-008 INSERT trigger raises, the statement fails, and no row is written

#### Scenario: The legitimate gate path satisfies both triggers
- GIVEN a candidate in `WALK_FORWARD_PASSED` evaluated through the sensitivity gate
- WHEN the gate's transaction runs (evidence insert, then candidate UPDATE)
- THEN the INSERT trigger finds the candidate in the correct prior state, the UPDATE trigger finds the required passed evidence row, and the candidate reaches `SENSITIVITY_PASSED`
