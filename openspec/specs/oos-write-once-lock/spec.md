# OOS Write-Once Lock Specification

## Purpose

Structurally enforces the single-look out-of-sample (OOS) invariant: the locked OOS window is evaluated at most once per campaign, that evaluation permanently closes candidate generation, and neither the OOS result nor the evaluated candidate can ever be altered. Enforcement is layered — state-machine guard AND SQL write-once triggers — so no application code path, direct DB access, or process restart can bypass it.

## State Closure Definition

A campaign is considered "OOS-closed" (generation permanently closed) when an `oos_results` row exists for that campaign. This is derived from row existence, not a persisted state flag. The derivation is unambiguous, audit-proof, and restart-safe: the row is source of truth.

## Requirements

### Requirement: OOS Window Is Fixed Per-Campaign at Creation
Train, validation, locked-OOS, and walk-forward date windows MUST be set once at campaign creation and MUST be identical for every candidate in that campaign. Candidate generation/optimization MUST NOT be informed by data inside the locked-OOS window.

#### Scenario: Windows shared across candidates
- GIVEN a campaign created with train/validation/OOS/walk-forward windows
- WHEN multiple candidates are generated afterward
- THEN all of them are assigned the same windows

#### Scenario: Window change rejected
- GIVEN an existing campaign
- WHEN a request attempts to change its OOS window
- THEN it is rejected with an explicit error

### Requirement: Candidates Are Generated and Optimized Using Only Train+Validation Data
#### Scenario: OOS data referenced during generation
- GIVEN a candidate generation/optimization request
- WHEN it references the locked-OOS window as a data source
- THEN it is rejected with an explicit error and no candidate is created or mutated

### Requirement: The Locked OOS May Be Evaluated At Most Once Per Campaign
An OOS evaluation (pass or fail) MUST be recorded for at most one candidate per campaign. Any second attempt, for the same or a different candidate, MUST be rejected once an `oos_results` row exists for that campaign. Recording an OOS evaluation — the `oos_results` insert together with the associated candidate/campaign state transition and transition-log write — MUST occur atomically: any failure mid-sequence MUST roll back the entire recording, leaving no `oos_results` row and no partial candidate/campaign state change.

#### Scenario: First OOS evaluation succeeds
- GIVEN a campaign with no recorded OOS result
- WHEN the selected candidate's OOS evaluation is recorded
- THEN the transition succeeds, the `oos_results` row is inserted (marking campaign OOS-closed), and the campaign transitions to `CAMPAIGN_REJECTED` (if failed) or remains relevant-state (if passed)

#### Scenario: Second OOS evaluation rejected — different candidate
- GIVEN a campaign already has an `oos_results` row recorded
- WHEN a different candidate's OOS evaluation is attempted
- THEN it is rejected with an explicit error and no second `oos_results` row is written

#### Scenario: Retry of same candidate rejected
- GIVEN a candidate's OOS result is already recorded
- WHEN the same evaluation is retried with identical inputs
- THEN it is rejected identically — identical inputs grant no exception

#### Scenario: Mid-sequence failure during recording rolls back completely
- GIVEN a campaign with no recorded OOS result
- WHEN the transition-log write fails after the `oos_results` insert succeeded, but before the transaction commits
- THEN the whole recording rolls back — no `oos_results` row exists, candidate/campaign state is unchanged, and a subsequent correctly-formed attempt is still treated as the campaign's first OOS evaluation

### Requirement: Touching the OOS Closes Candidate Generation for the Campaign
Once an `oos_results` row exists for a campaign, any request to generate a new candidate MUST be rejected, regardless of whether the recorded OOS outcome was pass or fail.

#### Scenario: Generation blocked after OOS pass
- GIVEN a campaign's OOS evaluation passed
- WHEN a request to generate another candidate is made
- THEN it is rejected and the campaign remains OOS-closed (an `oos_results` row still exists)

#### Scenario: Generation blocked after OOS fail
- GIVEN a campaign's OOS evaluation failed (campaign now `CAMPAIGN_REJECTED`)
- WHEN a request to generate another candidate is made
- THEN it is rejected

### Requirement: An Evaluated Candidate Is Immutable
Once a candidate has an associated `oos_results` row, its parameters, compiled artifact, and prior-state history MUST NOT be modified by any code path.

#### Scenario: Re-optimization of an OOS-evaluated candidate rejected
- GIVEN a candidate already has a recorded OOS result
- WHEN a request attempts to re-optimize or re-parameterize it
- THEN it is rejected with an explicit error and the candidate row is unchanged

### Requirement: OOS Result Rows Are Write-Once at the Database Layer
The schema MUST enforce write-once at the SQL level (triggers rejecting `UPDATE`/`DELETE` on `oos_results` rows), independent of and in addition to state-machine/application guards.

#### Scenario: Direct UPDATE blocked
- GIVEN an existing `oos_results` row
- WHEN an `UPDATE` statement is issued directly against it, bypassing the application
- THEN a SQLite trigger raises, the statement fails, and the row is unchanged

#### Scenario: Direct DELETE blocked
- GIVEN an existing `oos_results` row
- WHEN a `DELETE` statement is issued directly against it
- THEN a trigger raises, the statement fails, and the row remains

#### Scenario: First INSERT succeeds
- GIVEN a campaign with no `oos_results` row yet
- WHEN the first OOS evaluation is inserted
- THEN it succeeds normally (write-once permits exactly one write, not zero)

#### Scenario: Restart cannot bypass the lock
- GIVEN a process restarts between candidate optimization and OOS evaluation
- WHEN the repository resumes work
- THEN it reads `oos_results` presence from the DB (source of truth) and correctly refuses further candidate generation or a second OOS evaluation

### Requirement: record_oos_result Validates Candidate-Campaign Ownership With a Typed Error

`record_oos_result` MUST validate that the candidate's `campaign_id` equals the target campaign's `id` before recording. A mismatch MUST raise a typed domain error (not a raw `IntegrityError`) and MUST NOT write any row.

#### Scenario: candidate belongs to a different campaign

- GIVEN a candidate whose `campaign_id` does not match the campaign passed to `record_oos_result`
- WHEN recording is attempted
- THEN a typed ownership error is raised, no `oos_results` row is written, and no raw database error leaks to the caller

### Requirement: oos_results INSERT Is Validated at the Database Layer

The schema MUST enforce, via an INSERT-side trigger on `oos_results`, that the referenced `candidate_id` belongs to the referenced `campaign_id` AND that the candidate is in the `OPTIMIZED` state at insert time. This closes the raw-SQL bypass where a direct two-statement sequence (insert `passed=1` evidence, then update state) could fabricate a pass outside the application layer.

#### Scenario: raw INSERT with mismatched campaign_id is blocked

- GIVEN a candidate belonging to campaign A
- WHEN a raw `INSERT INTO oos_results` references campaign B with that candidate's id
- THEN the trigger raises, the statement fails, and no row is written

#### Scenario: raw INSERT for a non-OPTIMIZED candidate is blocked

- GIVEN a candidate not in `OPTIMIZED` state
- WHEN a raw `INSERT INTO oos_results` references that candidate
- THEN the trigger raises, the statement fails, and no row is written

### Requirement: Migration Is Additive and Forward-Only
New tables (`campaigns`, `candidates`, `data_windows`, `oos_results`) and triggers MUST be added via an additive, forward-only migration consistent with the `strategy-persistence` schema-versioning rules; existing Phase 1-3 tables and data MUST remain untouched.

#### Scenario: Migration applied on top of Phase 3 schema
- GIVEN the Phase 3 schema is present
- WHEN the Phase 4 migration runs
- THEN `schema_version` increments and existing `strategies`/`backtests`/`deals` tables and rows are unchanged

### Requirement: Statistical OOS Promotion Is Fail-Closed

An OOS pass MUST require campaign-pinned thresholds for minimum trades, cost-stressed net expectancy, drawdown, profit concentration, subperiod/regime stability, in-sample degradation, and deflated Sharpe using total search cost. An uncomputable or insufficient metric MUST produce `INCONCLUSIVE`, not pass or economic failure.

#### Scenario: Marginal positive profit

- GIVEN OOS net profit is positive but trade count or stressed expectancy is insufficient
- WHEN the promotion rule runs
- THEN the candidate does not pass and the insufficiency is persisted

#### Scenario: Metric cannot be computed

- GIVEN required search cost or subperiod evidence is unavailable
- WHEN the promotion rule runs
- THEN the result is `INCONCLUSIVE` without fabricating a threshold pass

### Requirement: OOS Is Spent Only After Preconditions

Causality, profile conformance, dataset readiness, and all non-OOS gates that do not require OOS MUST complete before the single OOS look begins.

#### Scenario: Failed causal preflight

- GIVEN causal validation is not conclusively passing
- WHEN OOS dispatch is requested
- THEN no OOS process launches and the campaign remains open to a valid first look
