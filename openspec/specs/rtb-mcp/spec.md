# RTB MCP Specification

## Purpose

Provide stable structured results for expected RTB Flow operational failures while keeping direct dispatch closed and minimal.

## Requirements

### Requirement: Expected RTB Flow Operational Failures Use the Structured Envelope

Authoring and verification MCP handlers MUST normalize expected typed tester infrastructure failures — covering the compile-launch and backtest/process families — and expected SQLite operational or constraint failures from delegated DB workflows into the established envelope:

```json
{"status":"error","error":"<TypedError>","message":"..."}
```

`freeze_and_mint` MUST continue to normalize `FlowError`, `CampaignError`, and `StorageError` through the same envelope. Candidate compile failures and verification verdicts that are already result data MUST remain result data. Broad `Exception` catches are forbidden; programming defects and unrecognized integrity errors MUST remain visible.

This requirement states the OBLIGATION, not its extent. The exact set of tester failures that qualifies is a CLOSED, enumerated list fixed by spec `mcp-boundary-contract`, requirement "Narrow Failure Normalization Over a Closed Type List". This requirement MUST NOT be read as a floor permitting a wider catch: a tester failure outside that list is required to propagate unchanged, and widening the catch here would violate that specification.

#### Scenario: Tester infrastructure failure is structured

- GIVEN a verification handler encounters a typed compile-launch, backtest, or process infrastructure failure
- WHEN the handler returns through MCP
- THEN the client receives the structured error envelope
- AND no raw tester exception escapes

#### Scenario: Expected delegated SQLite failure is structured

- GIVEN an authoring or verification handler encounters an expected SQLite operational or constraint failure from its DB workflow
- WHEN the handler returns through MCP
- THEN the client receives the structured error envelope

#### Scenario: Product verdict remains result data

- GIVEN compile or verification produces a normal product-level failure verdict
- WHEN its MCP handler returns
- THEN the verdict retains its existing result-data representation
- AND it is not reclassified as infrastructure failure

#### Scenario: Unknown defect remains visible

- GIVEN a handler encounters an assertion failure, impossible-state defect, or unrecognized integrity error
- WHEN the handler executes
- THEN it does not convert the defect into the structured error envelope

### Requirement: Direct Dispatch Rejects Malformed Argument Containers

`RtbMcpServer.dispatch` MUST treat `None` as an empty argument object. Before invoking a selected handler, it MUST return a structured invalid-arguments result when the supplied argument container is not a mapping/dict. Handler-level missing keys MUST retain the existing structured `MissingArgumentError` behavior. Dispatch MUST NOT implement a duplicate JSON Schema engine or per-tool type/range validator.

#### Scenario: None arguments are accepted as empty

- GIVEN a direct caller invokes a registered tool through `dispatch` with `None` arguments
- WHEN dispatch selects the handler
- THEN the handler receives an empty argument object

#### Scenario: Non-mapping arguments are rejected before handler invocation

- GIVEN a direct caller invokes a registered tool through `dispatch` with a list, scalar, or other non-mapping argument container
- WHEN dispatch processes the request
- THEN it returns a structured invalid-arguments result
- AND the selected handler is not invoked

#### Scenario: Missing handler key remains structured

- GIVEN a direct caller supplies a mapping that omits an argument required by the handler
- WHEN the handler accesses the missing argument
- THEN the caller receives the existing structured `MissingArgumentError` result

### Requirement: Dispatch Remains Closed for Unknown Tools

Dispatch MUST preserve closed registered-tool lookup. An unknown tool name MUST raise `ToolNotFoundError` and MUST NOT be converted to an invalid-arguments result.

#### Scenario: Unknown tool retains structural non-registration semantics

- GIVEN a direct caller supplies an unregistered tool name
- WHEN `dispatch` performs tool lookup
- THEN it raises `ToolNotFoundError`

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
