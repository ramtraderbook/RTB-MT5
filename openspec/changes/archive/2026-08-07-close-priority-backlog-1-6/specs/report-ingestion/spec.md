# Delta for Report Ingestion
## ADDED Requirements
### Requirement: Execution Provenance Is Atomic
Ingestion MUST atomically bind context and stage; conflicts MUST fail closed.
#### Scenario: Failure
- GIVEN report provenance
- WHEN writing fails
- THEN nothing commits
#### Scenario: Reuse
- GIVEN an identical run
- WHEN binding an empty stage
- THEN evidence is reused
