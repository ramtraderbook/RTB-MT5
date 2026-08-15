# Candidate Evaluation Dossier Specification

## Purpose

Provide a truthful evaluation account.

## Requirements

### Requirement: Honest lifecycle outcome

The dossier MUST expose outcome, reason, and timeline. It MUST distinguish passed, failed, inconclusive, unavailable, and genuinely not-reached stages for approved, rejected, active, partial, and legacy records.

#### Scenario: Rejected partial candidate

- GIVEN a candidate rejected after a failed optimization attempt
- WHEN its dossier is requested
- THEN optimization is shown as failed with its persisted reason
- AND later stages are shown as not reached, never optimization itself

### Requirement: Interpretable evidence and attempts

The dossier MUST present every optimization attempt and result with labels, units, thresholds, verdicts, and unavailable explanations; raw JSON MUST NOT be the primary interpretation surface.

#### Scenario: Unselectable optimization history

- GIVEN multiple optimization attempts with no selectable point
- WHEN evidence is displayed
- THEN every attempt and its source verdict is visible
- AND no best point is invented

### Requirement: Complete lineage and reports

The dossier MUST link campaign, design, generation, compilation, smoke, semantics, minting, evaluation, and reports, including designs without a candidate.

#### Scenario: Pre-candidate failure

- GIVEN compilation failed before minting
- WHEN the design lineage is opened
- THEN the failure and available reports are reachable
- AND no candidate is fabricated

### Requirement: Honest campaign comparison

Campaign comparison MUST show metrics, provenance, outcome, and unavailable values without ranking or substituting missing values.

#### Scenario: Mixed legacy comparison

- GIVEN candidates at different stages and a legacy candidate
- WHEN they are compared
- THEN each value retains its source and nullability
- AND unavailable metrics do not affect an implicit ordering

### Requirement: Unavoidable analytical limitations

Evidence views MUST disclose that realized balance is not intratrade equity,
aggregate Monte Carlo percentiles are summaries, and persisted representative
paths are a deterministic sample rather than every simulation.

#### Scenario: Risk evidence displayed

- GIVEN balance or Monte Carlo evidence is rendered
- WHEN the operator reads it
- THEN the applicable limitation appears with the evidence
- AND unavailable equity curves or simulation paths are not synthesized

### Requirement: Truthful visualization availability

The dossier MUST distinguish available, partial, malformed, unsupported, and absent legacy visualization evidence while preserving aggregate metrics and limitations.

#### Scenario: Visualization cannot be trusted

- GIVEN visualization evidence is absent or invalid
- WHEN the dossier is projected
- THEN it exposes an explicit unavailable reason and does not infer curves from aggregates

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
