# Delta for Optimization Gate

## MODIFIED Requirements

### Requirement: Pass-Count Enforcement

For staged professional optimization, screening, shortlist promotion, and exact Model 4 reevaluation MUST constitute one logical optimization pass. The gate MUST refuse a second successful logical pass when `usage.optimization_passes >= limits.max_optimization_passes`, increment the counter exactly once only after the complete staged result passes, and MUST NOT count its internal stages separately. Legacy pass counting MUST remain unchanged.

(Previously: each accepted grid result incremented the pass counter without staged internal phases.)

#### Scenario: Pass limit reached refuses the write
- GIVEN logical optimization passes equal the configured maximum
- WHEN another staged result is evaluated
- THEN no stage dispatches, no evidence row is written, and the candidate is unchanged

#### Scenario: Passing write increments the counter
- GIVEN screening, promotion, and Model 4 reevaluation are complete
- WHEN the gate commits the winner
- THEN `optimization_passes` increments by exactly one

### Requirement: Gate Recomputes Ground Truth From Raw Per-Point Results

For a staged plan, the gate MUST recompute screening completeness, the frozen shortlist, and exact shortlist membership before accepting every Model 4 reevaluation. It MUST select the winner solely from complete authenticated Model 4 metrics using the frozen decisive objective and tie-breaks; Model 1 score or order MUST NOT decide the winner. Legacy results MUST retain their trusted-config full-grid recomputation.

(Previously: the gate recomputed one full-grid winner without separate screening and decisive stages.)

#### Scenario: Model 1 leader loses under ticks
- GIVEN another shortlisted point has the best Model 4 objective
- WHEN the gate recomputes selection
- THEN that Model 4 winner becomes canonical

#### Scenario: Inflated self-reported best is rejected
- GIVEN supplied selection differs from recomputed Model 4 ground truth
- WHEN the gate evaluates
- THEN it refuses without transition or evidence write

#### Scenario: Shortlist reevaluation is incomplete
- GIVEN any frozen shortlist member lacks a resolved Model 4 outcome
- WHEN the gate evaluates
- THEN the result is `INCONCLUSIVE` and no winner is accepted

### Requirement: Write-Once Per-Trial Evidence

Every screening and decisive parameter attempt MUST persist canonical stage, parameters, window, metrics/status, receipt, ordinal, retry lineage, and search-cost charge before promotion or selection. Validation-only executions MUST persist separately and MUST NOT be misclassified as selection trials. The gate MUST fail closed on missing, duplicate, non-finite, foreign-profile, or ambiguous evidence.

(Previously: every evaluated point required one decisive-style record without staged fidelity or separate validation reporting.)

#### Scenario: Complete search evidence
- GIVEN all planned screening and shortlisted decisive attempts are resolved
- WHEN the gate selects
- THEN shortlist and winner reproduce from write-once evidence

#### Scenario: Trial evidence is incomplete
- GIVEN a dispatch is missing, duplicated, ambiguous, or unauthenticated
- WHEN the gate evaluates
- THEN no winner is accepted and every known dispatch remains visible
