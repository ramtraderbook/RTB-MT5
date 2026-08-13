# Delta for Frontend Shell

## ADDED Requirements

### Requirement: Accessible honest fan chart

The shell MUST render persisted observed balance, percentile bands, and representative curves by trade step with units, provenance, sampling disclosure, accessible text/table equivalence, and responsive legibility. It MUST distinguish loading, error, partial, unavailable, and legacy states and MUST NOT interpolate, synthesize, or recalculate.

#### Scenario: Complete artifact renders accessibly

- GIVEN complete validated evidence
- WHEN the dossier renders
- THEN chart and text alternative identify axes, units, bands, sampling, and provenance

#### Scenario: Partial evidence remains honest

- GIVEN validated evidence omits an optional curve or the artifact is unavailable
- WHEN the dossier renders
- THEN only persisted curves appear with a partial or unavailable explanation and aggregate metrics remain visible
