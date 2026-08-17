# Delta for Candidate Evaluation Dossier

## MODIFIED Requirements

### Requirement: Professional Decision Summary

The dossier MUST lead with current state, next action, blockers, OOS status, immutable profile identity and field provenance, causal verdict, statistical sufficiency, true walk-forward result, total search cost, and reproducibility. Each item MUST link to its persisted lineage. Legacy, missing, malformed, drifted, and inconclusive evidence MUST remain distinct, and the API/frontend MUST project it without editing or recomputing approval evidence.

(Previously: the summary exposed professional status without field provenance, total search cost, true-forward lineage, or an explicit read-only projection boundary.)

#### Scenario: Approval blocked by fidelity
- GIVEN profitability passes but effective profile evidence mismatches
- WHEN the dossier is rendered
- THEN approval is blocked with the fidelity reason before profitability detail

#### Scenario: Legacy candidate
- GIVEN a candidate predates professional evidence
- WHEN the dossier is rendered
- THEN missing fields are labelled legacy/unavailable and no pass is inferred

#### Scenario: Summary lineage is incomplete
- GIVEN a summary references absent or contradictory evidence
- WHEN the dossier is projected
- THEN it reports malformed or inconclusive rather than reconstructing a PASS

### Requirement: Trial and Forward Evidence

The dossier MUST expose every dispatched optimization and walk-forward trial, including failures and unselectable outcomes, total search cost, train-select-freeze-next-validation lineage, and stitched forward-only metrics. It MUST distinguish legacy temporal stability from true walk-forward.

(Previously: trial and forward evidence was required without explicitly covering every dispatched outcome or separating legacy temporal stability.)

#### Scenario: Forward chain review
- GIVEN true walk-forward evidence exists
- WHEN the operator opens it
- THEN training trials, frozen selection, next validation, search cost, and stitched metrics are traceable

#### Scenario: Failed trial is retained
- GIVEN a dispatched trial failed or produced no selectable point
- WHEN the dossier is rendered
- THEN the attempt remains visible and is included in search-cost accounting
