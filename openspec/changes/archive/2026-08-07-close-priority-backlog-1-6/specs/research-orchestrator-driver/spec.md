# Delta for Research Orchestrator Driver
## ADDED Requirements
### Requirement: Dispatch and Resume Are Safe
The driver MUST preflight processes and reuse interrupted evidence.
#### Scenario: Closed
- GIVEN a closed campaign
- WHEN dispatch is reached
- THEN nothing launches
#### Scenario: Interrupted
- GIVEN committed stage evidence
- WHEN driving resumes
- THEN evidence is reused

## MODIFIED Requirements
### Requirement: The Driver Pins a Campaign's Tick Dataset When a Terminal Directory Is Declared
`run_candidate_pipeline()` MUST verify declared tick data before dispatch; failure MUST preserve state.
(Previously: optional.)
#### Scenario: Omitted
- GIVEN no source declaration
- WHEN the pipeline starts
- THEN it fails before dispatch
#### Scenario: Identical
- GIVEN unchanged source
- WHEN driven again
- THEN exactly one matching pin exists
#### Scenario: Moved
- GIVEN pinned data changed
- WHEN driving starts
- THEN mismatch prevents mutation
