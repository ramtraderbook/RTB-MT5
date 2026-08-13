# Delta for Frontend API Client

## ADDED Requirements

### Requirement: Validated visualization contract

The client MUST validate typed version, axes, curves, units, bounds, and provenance, rejecting non-finite, misaligned, oversized, malformed, or unsupported payloads without transformation.

#### Scenario: Invalid payload is unavailable

- GIVEN a payload violates any artifact invariant
- WHEN the client validates it
- THEN validation fails closed and no chart-ready values are produced
