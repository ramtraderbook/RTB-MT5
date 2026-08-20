# Delta for Candidate Evaluation Dossier

## MODIFIED Requirements

### Requirement: Professional Decision Summary

The dossier MUST lead with state, next action, blockers, OOS status, profile provenance, causality, statistical sufficiency, true WFO, categorized search cost, and reproducibility. It MUST label each attempt as `screening_model1_m1_ohlc`, `decisive_model4`, `wfo_selection_model4`, or validation with its actual fidelity; show the frozen shortlist and selection policy/version; and link staged-plan, screening, shortlist, decisive, WFO, validation, summary, and freeze roots. Legacy, missing, malformed, drifted, and inconclusive evidence MUST remain distinct; projections MUST NOT recompute PASS.

(Previously: the summary did not expose staged fidelity, shortlist policy, categorized cost, or all optimization roots.)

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

#### Scenario: Model 1 evidence is displayed
- GIVEN complete screening evidence exists
- WHEN the dossier renders it
- THEN it is labelled non-decisive and cannot appear as a professional PASS

### Requirement: Trial and Forward Evidence

The dossier MUST expose every screening, decisive, and WFO selection dispatch, including retries, failures, and unselectable outcomes, while reporting forward-validation/OOS executions separately. It MUST distinguish legacy temporal stability from Model 4 true WFO.

(Previously: trial and forward evidence was required without explicitly covering every dispatched outcome or separating legacy temporal stability.)

#### Scenario: Forward chain review
- GIVEN true walk-forward evidence exists
- WHEN the operator opens it
- THEN training trials, frozen selection, next validation, search cost, and stitched metrics are traceable

#### Scenario: Failed trial is retained
- GIVEN a dispatched trial failed or produced no selectable point
- WHEN the dossier is rendered
- THEN the attempt remains visible and is included in search-cost accounting
