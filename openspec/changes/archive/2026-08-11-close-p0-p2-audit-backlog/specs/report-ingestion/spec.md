# Delta for Report Ingestion

## MODIFIED Requirements

### Requirement: Per-Deal Granularity Is Fully Preserved

Ingestion MUST retain every deal field and clock provenance. A timestamp without a verified offset MUST remain broker/server-naive with unknown timezone; it MUST NOT be labeled or converted as UTC.
(Previously: Timestamps lacked provenance.)

#### Scenario: Unknown tester timezone remains unknown

- GIVEN a tester timestamp without an offset
- WHEN it round-trips
- THEN its value is unchanged and timezone explicitly unknown

#### Scenario: Strategy linkage is preserved

- GIVEN deals without magic
- WHEN ingested under strategy S and magic M
- THEN every deal remains linked to S and M
