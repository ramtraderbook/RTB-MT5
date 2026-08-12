# Report Search-Cost Index Specification

## Purpose

Expose report search cost consistently through sidecars and aggregates.

## Requirements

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
