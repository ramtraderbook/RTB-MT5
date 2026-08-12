# Delta for Frontend Shell

## ADDED Requirements

### Requirement: Operator-readable evaluation views

The shell MUST render dossier, timeline, lineage, reports, optimization attempts, and comparison with readable labels, units, thresholds, verdicts, unavailable explanations, and limitations.

#### Scenario: Evidence is incomplete

- GIVEN a candidate has partial or failed evidence
- WHEN its view renders
- THEN persisted results and failure reasons remain interpretable without raw JSON
- AND each missing stage is labelled by its truthful status
