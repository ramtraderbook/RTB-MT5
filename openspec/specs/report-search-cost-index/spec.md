# Report Search-Cost Index Specification

## Purpose

Expose report search cost consistently through sidecars and aggregates.

## Requirements

### Requirement: Funnel Trial Count Is Informational

`funnel_search_cost` MUST expose the measured funnel trial count in the candidate dossier and reports index/API, with approximate undeflated and deflated significance where available. It MUST remain report-only and MUST NOT alter the OOS promotion `search_cost` input or introduce a gate. Missing evidence MUST NOT be invented.

#### Scenario: Funnel count is available
- GIVEN measured funnel trial-count evidence
- WHEN the dossier or report index is read
- THEN it is displayed as approximate search-cost evidence, not an approval gate

### Requirement: Sidecars Persist Typed Search Cost

A sidecar MUST copy `SearchCostReport` into distinct `search_cost` fields: verdict, trial count, per-trade Sharpe, undeflated confidence, selection bar, deflated confidence, and approximation/status flags. Writers MUST NOT query attempts or recompute breadth; metrics/provenance MUST remain unchanged. Readers MUST accept only mappings, exact booleans, integer-or-null count, allowed verdicts, and finite-number-or-null metrics.

#### Scenario: Charged and unknown breadth are stamped
- GIVEN a measurable report with supplied or unknown trial count
- WHEN written
- THEN sidecar values MUST equal the report, preserving unknown count as null rather than one

#### Scenario: Invalid field is isolated
- GIVEN one invalid confidence beside valid siblings
- WHEN read
- THEN only that field MUST become unavailable

### Requirement: Legacy and Corruption Fail Soft

Absent, non-object, unreadable, or malformed search cost MUST become unavailable without hiding valid report metrics. Invalid fields MUST be dropped independently.

#### Scenario: Legacy or corrupt sidecar remains listable
- GIVEN a legacy sidecar, invalid UTF-8, malformed JSON, or wrong shape
- WHEN an index scans
- THEN the report MUST remain listed with search cost unavailable

### Requirement: Aggregates Preserve Parity and Meaning

Snapshots and `GET /reports` MUST expose identical values/nulls. They MUST NOT present deflated confidence without valid trial count, undeflated confidence, and its approximation caveat. Partial pairs MUST suppress the claim. Profit-factor summaries MUST remain distinct.

#### Scenario: Snapshot and API agree
- GIVEN one readable sidecar
- WHEN snapshot and API payloads are produced
- THEN count, confidences, verdict, flags, and nulls MUST match

#### Scenario: Confidence is paired and caveated
- GIVEN valid charged evidence
- WHEN rendered
- THEN count and both confidences MUST appear with the caveat

#### Scenario: Partial evidence cannot overclaim
- GIVEN deflated confidence without valid count or undeflated confidence
- WHEN rendered
- THEN the deflated claim MUST NOT appear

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
