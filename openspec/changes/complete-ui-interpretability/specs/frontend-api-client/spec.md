# Delta for Frontend API Client

## ADDED Requirements

### Requirement: Typed interpretation contracts

The client MUST type and validate dossier, attempt history, lineage, comparison, limitations, provenance, and stage-status projections, preserving nullability and legacy fields safely.

#### Scenario: Legacy response

- GIVEN a valid projection with unavailable fields
- WHEN the client validates it
- THEN nulls and explicit statuses are preserved
- AND malformed status or provenance values are rejected
