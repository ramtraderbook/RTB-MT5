# Delta for Candidate Evaluation Dossier

## ADDED Requirements

### Requirement: Professional Decision Summary

The dossier MUST lead with current state, next action, blockers, OOS status, tester-profile conformance, causality, statistical sufficiency, and reproducibility. Technical detail MUST remain reachable and legacy, missing, malformed, and inconclusive evidence MUST stay distinct.

#### Scenario: Approval blocked by fidelity

- GIVEN profitability passes but the effective tester profile mismatches
- WHEN the dossier is rendered
- THEN approval is blocked with the fidelity reason before profitability detail

#### Scenario: Legacy candidate

- GIVEN a candidate predates professional evidence
- WHEN the dossier is rendered
- THEN missing fields are labelled legacy/unavailable and no pass is inferred

### Requirement: Trial and Forward Evidence

The dossier MUST expose every optimization trial, total search cost, chained forward-only results, and the selection provenance for each validation window.

#### Scenario: Forward chain review

- GIVEN rolling walk-forward evidence exists
- WHEN the operator opens it
- THEN training, frozen selection, next validation, and stitched forward metrics are traceable

