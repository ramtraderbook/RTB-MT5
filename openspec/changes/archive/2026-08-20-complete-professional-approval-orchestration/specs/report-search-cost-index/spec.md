# Delta for Report Search-Cost Index

## ADDED Requirements

### Requirement: Staged Search Cost Is Complete and Categorized

Professional search cost MUST count every selection-influencing dispatch, including Model 1 screening, Model 4 shortlist reevaluation, true-WFO training selection, and every retry or failed dispatch. Validation executions, including WFO forward validation and final OOS, MUST be reported in separate typed execution counts and MUST NOT inflate the selection-trial count. Unknown or contradictory category membership MUST suppress deflated-confidence claims.

#### Scenario: Staged optimization and WFO complete
- GIVEN charged screening, decisive, WFO-selection, and validation attempts
- WHEN the report is indexed
- THEN selection cost equals all influencing dispatches and validation counts appear separately

#### Scenario: Failed retry is retained
- GIVEN a selection attempt fails and a new attempt succeeds
- WHEN cost is aggregated
- THEN both dispatches are charged and their statuses remain visible

#### Scenario: Category is ambiguous
- GIVEN an attempt cannot be authenticated as selection or validation
- WHEN confidence is rendered
- THEN cost is unavailable and no deflated-confidence claim appears

### Requirement: Search Cost Binds Immutable Roots

The indexed report MUST bind the staged plan, screening evidence root, shortlist root, decisive reevaluation root, WFO selection-attempt root, and separately reported validation root. A missing, substituted, or uncharged influencing attempt MUST make professional search-cost evidence `INCONCLUSIVE` without hiding the attempt.

#### Scenario: Root is substituted
- GIVEN a summary references a different shortlist or attempt root
- WHEN the report is verified
- THEN professional cost is `INCONCLUSIVE`

#### Scenario: Legacy sidecar is read
- GIVEN a pre-staged sidecar has no stage roots
- WHEN indexed
- THEN existing metrics remain listable and staged fields are labelled legacy/unavailable
