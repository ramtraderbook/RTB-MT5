# Delta for web-api

## ADDED Requirements

### Requirement: Read-only interpretation projections

The API MUST expose stage histories, outcome explanations, design-to-candidate/report lineage, and campaign comparison projections without mutation or inferred evidence.

#### Scenario: Partial and legacy records

- GIVEN partial, rejected, or legacy persisted data
- WHEN an interpretation endpoint responds
- THEN explicit status and nullable provenance-preserving values are returned
- AND absent evidence is not reported as success or failure
