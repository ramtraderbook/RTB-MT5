# Delta for Candidate Evaluation Dossier

## ADDED Requirements

### Requirement: Truthful visualization availability

The dossier MUST distinguish available, partial, malformed, unsupported, and absent legacy visualization evidence while preserving aggregate metrics and limitations.

#### Scenario: Visualization cannot be trusted

- GIVEN visualization evidence is absent or invalid
- WHEN the dossier is projected
- THEN it exposes an explicit unavailable reason and does not infer curves from aggregates
