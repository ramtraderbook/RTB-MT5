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
