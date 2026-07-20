# baseline-comparison Specification

## Purpose

Stores an explicitly approved baseline metric set per strategy and compares newly-ingested run analytics against it, reporting raw and percentage deviations. No pass/fail thresholds are applied in this phase.

## Requirements

### Requirement: Approve Is Atomic (Demote + Promote)

Approving a new baseline MUST demote the previous active baseline (if any) and promote the new run's analytics within a single transaction (see `storage-transactions`). A failure during promote MUST roll back the demote as well — a strategy MUST NEVER be left with zero active baselines as a side effect of a failed approval.

#### Scenario: promote failure rolls back the demote

- GIVEN strategy_id S has an active baseline from run A
- WHEN the caller approves run B as the new baseline and the promote step fails mid-sequence
- THEN the transaction rolls back, run A remains the active baseline, and the strategy is never left with no active baseline

#### Scenario: successful approve leaves exactly one active baseline

- GIVEN strategy_id S has an active baseline from run A
- WHEN the caller approves run B and both demote and promote succeed
- THEN run B is the sole active baseline for strategy_id S and run A's baseline is no longer active

### Requirement: Exactly One Active Baseline Per Strategy, Set by Manual Approval Only

The system MUST allow a caller to explicitly approve a `backtests` run's analytics as the active baseline for a `strategy_id`. At most one baseline MUST be active per `strategy_id` at any time. The system MUST NOT auto-promote the best-performing run as a baseline; approval MUST always be an explicit caller action.

#### Scenario: approve a baseline

- GIVEN a `backtests` run with computed analytics for strategy_id S
- AND strategy_id S has no active baseline
- WHEN the caller explicitly approves that run as the baseline
- THEN the run's analytics are stored as the active baseline for strategy_id S

#### Scenario: approving a new baseline replaces the previous one

- GIVEN strategy_id S already has an active baseline from run A
- WHEN the caller explicitly approves run B's analytics as the new baseline
- THEN run B's analytics become the active baseline for strategy_id S
- AND run A's baseline is no longer active (at most one active baseline remains)

#### Scenario: no automatic promotion

- GIVEN multiple runs exist for strategy_id S with varying performance
- WHEN no caller has explicitly approved a baseline
- THEN strategy_id S has no active baseline, regardless of which run performed best

### Requirement: Baseline Does Not Carry Over Across Strategy Versions Automatically

Since a new strategy version is a new `strategies` row (see `strategy-persistence`), the new version MUST start with no active baseline. A baseline from a prior version MUST only apply to the new version through an explicit re-approval action.

#### Scenario: new version starts without a baseline

- GIVEN a strategy version 1 with an active baseline
- WHEN a new strategy version 2 is registered sharing the same strategy_id lineage (with its own new magic_number)
- THEN version 2 has no active baseline until explicitly approved

### Requirement: Comparison Reports Raw and Percentage Deviation Without Thresholds

The system MUST compare a run's analytics against the strategy's active baseline and produce, per metric, both the raw value difference and the percentage deviation from baseline. The comparison MUST NOT classify results as pass/fail or apply any threshold; threshold-based judgment is out of scope for this phase.

#### Scenario: compare run to baseline

- GIVEN strategy_id S has an active baseline
- AND a new run's analytics have been computed for strategy_id S
- WHEN the caller requests a comparison
- THEN the result includes, for each shared metric, the baseline value, the run value, the raw difference, and the percentage deviation
- AND the result contains no pass/fail classification or threshold field

#### Scenario: comparison without a baseline is explicit

- GIVEN strategy_id S has no active baseline
- WHEN the caller requests a comparison for a run under strategy_id S
- THEN the system raises an explicit error or returns an explicit "no baseline" result rather than a silent zero-deviation comparison
