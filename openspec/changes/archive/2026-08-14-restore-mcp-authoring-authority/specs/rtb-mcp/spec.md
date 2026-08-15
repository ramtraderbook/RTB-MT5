# Delta for RTB MCP

## ADDED Requirements

### Requirement: Research Request Lifecycle Is an MCP Authoring Surface

Research MCP MUST expose `submit`, `get`, `list`, and `advance` request tools. Inputs MUST carry the bound campaign, typed request/design artifacts, assumptions, ambiguities, execution mode, and idempotency identity as applicable. The server MUST validate rather than interpret them, scope reads and writes to the bound campaign, preserve append-only checkpoints, and admit only the next valid transition.

#### Scenario: Submit and retrieve

- GIVEN a valid typed request for the bound campaign
- WHEN the client submits then gets or lists it
- THEN the exact persisted request and current checkpoint are returned

#### Scenario: Idempotent replay

- GIVEN a committed submission or advance
- WHEN identical intent repeats with the same idempotency key
- THEN the original result returns without duplicate effects

#### Scenario: Key conflict

- GIVEN an idempotency key already names different intent
- WHEN it is reused
- THEN a typed conflict returns and persisted state is unchanged

#### Scenario: Campaign mismatch

- GIVEN an artifact belongs to another campaign
- WHEN any lifecycle tool receives it
- THEN the call fails closed without disclosure or mutation

#### Scenario: Concurrent advance

- GIVEN two clients advance one checkpoint concurrently
- WHEN admission races
- THEN at most one transition commits and the loser re-reads or receives a typed conflict

#### Scenario: Invalid typed design

- GIVEN an advance supplies a malformed or attribution-mismatched design
- WHEN deterministic validation runs
- THEN no checkpoint or request-to-design link commits
