# Delta for Web API

## ADDED Requirements

### Requirement: Candidate visualization read contract

The API MUST expose a typed candidate-scoped SELECT-only artifact projection. Reads MUST perform no simulation, mutation, interpolation, or repair.

#### Scenario: Valid artifact is returned verbatim

- GIVEN a valid supported candidate artifact
- WHEN its visualization endpoint is read
- THEN stored curves, units, bounds, and provenance return without recomputation

#### Scenario: Invalid or legacy artifact fails closed

- GIVEN evidence is absent, malformed, or unsupported
- WHEN the endpoint is read
- THEN a typed unavailable result is returned and aggregate evidence remains unaffected
