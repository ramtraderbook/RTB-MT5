# Delta for In-Sample Optimization

## ADDED Requirements

### Requirement: Immutable Staged Search Plan

For a profile-bound professional candidate, the system MUST freeze before dispatch one canonical plan containing the Model 1 M1-OHLC screening grid/order/window, scoring and selectability policy, normalization bounds, plateau/stability policy and version, diversity distance and version, shortlist size `K`, tie-break order, and the exact Model 4 reevaluation stage. The plan identity MUST be immutable and recomputable. Legacy unprofiled optimization MUST retain existing behavior.

#### Scenario: Plan changes after dispatch
- GIVEN any screening attempt exists
- WHEN a caller changes a plan field or policy version
- THEN resume returns `INCONCLUSIVE` without dispatching another point

#### Scenario: Legacy optimization runs
- GIVEN an unprofiled legacy candidate
- WHEN optimization starts
- THEN the existing deterministic full-grid contract applies

### Requirement: Complete Reproducible Model 1 Screening

Screening MUST execute every planned point exactly once logically through Model 1 M1-OHLC, persist separate non-decisive receipt, metrics, ordinal, status, and attempt identity for every success, failure, and retry, and verify the complete ordered set before promotion. Missing, duplicate, ambiguous claimed-uncommitted, or unauthenticated outcomes MUST yield `INCONCLUSIVE`; they MUST NOT become low scores or a partial shortlist.

#### Scenario: Screening is complete
- GIVEN every planned point has one resolved outcome
- WHEN promotion begins
- THEN the ordered screening evidence reproduces the plan and ranking inputs

#### Scenario: Crash leaves an ambiguous claim
- GIVEN a point is claimed without a committed outcome or authenticated recovery
- WHEN the pipeline resumes
- THEN it refuses redispatch and returns `INCONCLUSIVE`

### Requirement: Deterministic Stable and Diverse Shortlist

Promotion MUST first identify predeclared plateaus/stability from screening metrics, then apply normalized parameter-space diversity using only frozen bounds. It MUST select exactly `K` points when at least `K` eligible points exist, otherwise all eligible points, using the frozen tie-break order. Fixed arithmetic/canonicalization and policy versions MUST make recomputation byte-identical. The single top Model 1 point MUST NOT be promoted alone unless `K=1` was predeclared.

#### Scenario: Scores tie
- GIVEN eligible points tie under stability and diversity criteria
- WHEN the shortlist is computed
- THEN the frozen tie-break order produces one reproducible ordered shortlist

#### Scenario: Too few eligible points
- GIVEN fewer than `K` points satisfy the frozen policy
- WHEN promotion is evaluated
- THEN all eligible points are frozen, or none yields `INCONCLUSIVE`
