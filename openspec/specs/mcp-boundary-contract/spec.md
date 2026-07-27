# MCP Boundary Contract Specification

## Purpose

Define client-safe RTB-Flow MCP adapter failures without widening dispatch validation or suppressing unrelated faults.

This capability holds only what is specific to the ADAPTER BOUNDARY — which exception types cross it as structured data, which cross it unchanged, and which layer owns that conversion. The general rules it depends on live elsewhere and are deliberately NOT restated here: the envelope shape and the "programming defects stay loud" rule in `rtb-mcp`; dispatch's argument-container and unknown-tool contract in `rtb-mcp`, requirements "Direct Dispatch Rejects Malformed Argument Containers" and "Dispatch Remains Closed for Unknown Tools"; authoring's storage-failure envelope and its `Experts/` write-base symlink rejection in `rtb-flow-authoring`; the capability-name trade tripwire in `terminal-permissions`.

## Requirements

### Requirement: Malformed Nested Value Envelope

Authoring and verification MCP tool handlers MUST return the structured error envelope when malformed nested or scalar direct-dispatch values cause `TypeError` or `AttributeError`. Coverage is per-handler and MUST include every authoring and every verification tool.

This normalization is deliberately located in the handlers, NOT in dispatch. It SHALL NOT add recursive argument-schema validation to server dispatch, which is already forbidden from carrying a duplicate JSON Schema engine or per-tool type/range validator by spec `rtb-mcp`, requirement "Direct Dispatch Rejects Malformed Argument Containers".

#### Scenario: Malformed authoring nested value

- GIVEN mapping arguments contain a nested or scalar value invalid for an authoring operation
- WHEN that value causes `TypeError` or `AttributeError`
- THEN the authoring handler returns the structured error envelope

#### Scenario: Malformed verification nested value

- GIVEN mapping arguments contain a nested or scalar value invalid for a verification operation
- WHEN that value causes `TypeError` or `AttributeError`
- THEN the verification handler returns the structured error envelope

### Requirement: Narrow Failure Normalization Over a Closed Type List

The adapters MUST NOT catch arbitrary exceptions. `AssertionError` and `RuntimeError` MUST propagate unchanged.

The set of tester failures normalized into the structured error envelope MUST be a CLOSED, enumerated list: `CompileLaunchError`, `GuardRefusal`, `ProcessLaunchError`, `BacktestError`, `ReportParseError`. Any tester failure outside that list — including the base `TesterError`, the base `CompileError`, and `ConfigError` — MUST propagate unchanged.

Enumerating the list is load-bearing, not decoration. Spec `rtb-mcp`, requirement "Expected RTB Flow Operational Failures Use the Structured Envelope", states the general obligation with an open-ended "including"; read as a floor, that wording would permit widening the catch and thereby violating this requirement. The closed list is the authoritative resolution: `rtb-mcp` says such failures must be structured, and this requirement says exactly which ones qualify.

#### Scenario: Programmer failure propagates

- GIVEN an authoring or verification delegated operation raises `AssertionError` or `RuntimeError`
- WHEN its MCP handler is dispatched
- THEN the original exception propagates rather than becoming an error envelope

#### Scenario: Unlisted tester failure propagates

- GIVEN a verification delegated operation raises a tester failure outside the enumerated list, such as `ConfigError`
- WHEN its MCP handler is dispatched
- THEN the original failure propagates unchanged

#### Scenario: Compile launch failure is structured

- GIVEN compilation raises `CompileLaunchError`
- WHEN the verification handler is dispatched
- THEN it returns the structured error envelope with `error` set to `CompileLaunchError`

### Requirement: Compile Launch Documentation Accuracy

Verification adapter documentation MUST state that `CompileLaunchError` is normalized into the structured MCP error envelope.

#### Scenario: Documented compile-launch behavior

- GIVEN a maintainer reads the verification adapter documentation
- WHEN it describes `CompileLaunchError`
- THEN it states the same structured-result behavior required by this specification

### Requirement: Post-Commit Strategy-Design Reload Error

If a `strategy_designs` row vanishes after a successful `draft`, `finalize_generated`, or `finalize_failed` transaction but before the repository reload, the repository MUST raise `StrategyDesignStateError`, not bare `KeyError`. Populated authoring and verification MCP calls MUST map that typed storage error to the existing structured envelope, not `MissingArgumentError` — a post-commit state fault MUST NOT be misreported to the client as a caller argument fault.

#### Scenario: Post-commit reload loses row

- GIVEN `draft`, `finalize_generated`, or `finalize_failed` has committed and its reload cannot find the row
- WHEN the repository returns control to its caller
- THEN it raises `StrategyDesignStateError`

#### Scenario: Storage error reaches the MCP boundary

- GIVEN populated `register_strategy_design` or `freeze_and_mint` arguments and a `StrategyDesignStateError`
- WHEN the corresponding MCP handler dispatches the call
- THEN it returns the structured storage envelope with `error` set to `StrategyDesignStateError`

### Requirement: Compile Launch Layer Ownership

The pure verification flow MUST re-raise `CompileLaunchError` unchanged; only the MCP adapter MUST convert it to the structured MCP error envelope.

#### Scenario: Compile launch error propagates through the pure flow

- GIVEN verification compilation raises `CompileLaunchError`
- WHEN it is called through the pure flow
- THEN the same error propagates unchanged

#### Scenario: The adapter is the layer that converts it

- GIVEN the same `CompileLaunchError`
- WHEN it is dispatched through the MCP adapter instead
- THEN it returns the structured error envelope
