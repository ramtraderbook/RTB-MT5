# Delta for RTB MCP
## ADDED Requirements
### Requirement: Async Dispatch Does Not Block
SDK handlers MUST offload synchronous dispatch and preserve outcomes.
#### Scenario: Concurrent
- GIVEN blocking dispatch
- WHEN another request arrives
- THEN it progresses
#### Scenario: Parity
- GIVEN any outcome
- WHEN dispatched asynchronously
- THEN its envelope is unchanged
