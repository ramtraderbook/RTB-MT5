## MODIFIED Requirements

### Requirement: Operator-readable evaluation views

The shell MUST render dossier, timeline, lineage, reports, optimization attempts,
and comparison with readable labels, units, thresholds, verdicts, unavailable
explanations, and limitations. Report catalogues MUST distinguish pipeline
reports from exploratory or auxiliary reports and MUST expose truthful loading,
error, and empty states. Comparison provenance MUST be visible in the rendered
body. Drawdown labels MUST identify balance, equity, or intratrade measurements
as the available data supports. Enum-like design and status values containing
underscores MUST be normalized for display without changing their raw values.

#### Scenario: Evidence is incomplete

- GIVEN a candidate has partial or failed evidence
- WHEN its view renders
- THEN persisted results and failure reasons remain interpretable without raw JSON
- AND each missing stage is labelled by its truthful status

#### Scenario: Report catalogue request states and grouping

- GIVEN the report catalogue is loading, fails, resolves empty, or contains mixed report kinds
- WHEN the dossier renders
- THEN the view exposes the matching truthful request state
- AND populated reports are visibly grouped as pipeline or exploratory and auxiliary reports

#### Scenario: Comparison and metric provenance

- GIVEN comparison metrics include provenance and drawdown measurements
- WHEN the comparison renders
- THEN provenance is readable in the page body without relying on a title tooltip
- AND each drawdown label names the series actually measured

#### Scenario: Raw enum semantics remain stable

- GIVEN a design or status value contains underscores
- WHEN it is displayed to the operator
- THEN the visible label uses normalized spacing
- AND application logic and API values retain the original raw value
