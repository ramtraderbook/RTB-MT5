# Campaign Limits Specification

## Purpose

Enforces mandatory per-campaign resource budgets so unbounded search ("keep trying until one passes") is structurally impossible. Exhausting any budget deterministically produces `CAMPAIGN_REJECTED` — a valid, first-class terminal outcome, never a system error.

## Requirements

### Requirement: Every Campaign MUST Declare All Six Limits at Creation
`max_candidates`, `max_generations`, `max_optimization_passes`, `max_campaign_runtime`, `max_parameter_count`, `max_strategy_complexity_score` MUST all be present and strictly positive at campaign creation. No "unlimited" sentinel is accepted; creation MUST be rejected if any limit is missing, null, zero, or negative.

#### Scenario: Valid campaign creation
- GIVEN all six limits are provided as positive values
- WHEN the campaign is created
- THEN the campaign is persisted with state `ACTIVE`

#### Scenario: Missing limit rejected
- GIVEN a campaign creation request omitting `max_candidates`
- WHEN creation is attempted
- THEN it is rejected with an explicit error and no campaign row is persisted

#### Scenario: Zero-value limit rejected
- GIVEN `max_optimization_passes = 0`
- WHEN creation is attempted
- THEN it is rejected with an explicit error

### Requirement: CAMPAIGN_REJECTED and Its Audit Row Are Written Atomically

When a limit breach moves a campaign to `CAMPAIGN_REJECTED`, the state transition and the recorded audit/reason row MUST be written within a single transaction (see `storage-transactions`). A failure mid-sequence MUST roll back both, leaving the campaign in its prior state with no orphaned audit row.

#### Scenario: audit-row write failure rolls back the rejection

- GIVEN a campaign that has exhausted `max_candidates`
- WHEN the `CAMPAIGN_REJECTED` transition succeeds but the audit-row write fails before commit
- THEN the transaction rolls back — the campaign remains in its prior state (not `CAMPAIGN_REJECTED`) and no orphaned audit row exists

#### Scenario: retry after rollback produces a consistent outcome

- GIVEN the rejection+audit write rolled back due to a transient failure
- WHEN the limit check is retried
- THEN the campaign transitions to `CAMPAIGN_REJECTED` with exactly one matching audit row, never a duplicate or partial one

### Requirement: Exceeding Any Limit Deterministically Rejects the Campaign
The system MUST check the relevant limit before performing the action that would exceed it, and MUST transition the campaign to `CAMPAIGN_REJECTED` (with a recorded reason) instead of performing that action.

#### Scenario: max_candidates exhausted
- GIVEN a campaign with `max_candidates=10` and 10 candidates already `GENERATED`
- WHEN an 11th candidate-generation request is made
- THEN it is rejected, the campaign moves to `CAMPAIGN_REJECTED`, reason `"max_candidates exceeded"`

#### Scenario: max_generations exhausted
- GIVEN a campaign has reached `max_generations`
- WHEN a further generation cycle is requested
- THEN it is rejected and the campaign moves to `CAMPAIGN_REJECTED`

#### Scenario: max_optimization_passes exhausted mid-run
- GIVEN an optimization run reaches `max_optimization_passes`
- WHEN a further pass would be started
- THEN optimization halts and the campaign moves to `CAMPAIGN_REJECTED`

#### Scenario: max_campaign_runtime exceeded
- GIVEN elapsed campaign time >= `max_campaign_runtime`
- WHEN any further state transition is attempted
- THEN it is rejected and the campaign moves to `CAMPAIGN_REJECTED`, reason `"runtime budget exceeded"`

#### Scenario: max_parameter_count exceeded at generation
- GIVEN a candidate's parameter count exceeds `max_parameter_count`
- WHEN that candidate is generated
- THEN the candidate moves to `CANDIDATE_REJECTED`; the campaign only moves to `CAMPAIGN_REJECTED` if this exhausts `max_candidates`/`max_generations`

#### Scenario: max_strategy_complexity_score exceeded at generation
- GIVEN a candidate's complexity score exceeds `max_strategy_complexity_score`
- WHEN that candidate is generated
- THEN the candidate moves to `CANDIDATE_REJECTED` under the same rule as above

### Requirement: Limit-Triggered CAMPAIGN_REJECTED Is a Valid, Non-Error Outcome
A limit-triggered rejection MUST be recorded identically to any other `CAMPAIGN_REJECTED` (same terminal state, queryable reason) and MUST NOT be surfaced to callers as a system error/exception.

#### Scenario: Budget-exhausted campaign queried
- GIVEN a campaign rejected for exhausting `max_candidates` with no candidate reaching `APPROVED_FOR_DEMO`
- WHEN campaign status is queried
- THEN it returns `CAMPAIGN_REJECTED` with a reason, a success-level response (not an error/5xx), and a full audit trail of attempted candidates

### Requirement: Limits Are Immutable Once the Campaign Exists
(Reason: mutable limits would allow retroactively legitimizing an over-budget search — the same anti-overfitting concern the OOS lock addresses.)

#### Scenario: Attempt to raise a limit post-creation
- GIVEN an `ACTIVE` campaign with `max_candidates=10`
- WHEN a request attempts to raise `max_candidates` to 20
- THEN it is rejected with an explicit error and the limit is unchanged
