# MCP Boundary Contract Specification

## Purpose

Define client-safe RTB-Flow MCP adapter failures without widening dispatch validation or suppressing unrelated faults.

## Requirements

### Requirement: Authoring Storage Failure Envelope

Every authoring MCP tool handler MUST return one structured error text result for a `StorageError`, including `TransactionLockError`. The JSON payload MUST contain `status: "error"`, the concrete error type name, and its message; no partial success result SHALL be returned.

#### Scenario: Transaction lock during authoring

- GIVEN an authoring operation raises `TransactionLockError`
- WHEN its MCP handler is dispatched
- THEN it returns the structured error envelope with `error` set to `TransactionLockError`

#### Scenario: Other typed storage failure

- GIVEN an authoring operation raises another `StorageError`
- WHEN its MCP handler is dispatched
- THEN it returns the same envelope with that concrete error type and message

### Requirement: Malformed Nested Value Envelope

Authoring and verification MCP tool handlers MUST return the structured error envelope when malformed nested or scalar direct-dispatch values cause `TypeError` or `AttributeError`. This requirement SHALL NOT add recursive argument-schema validation to server dispatch.

#### Scenario: Malformed authoring nested value

- GIVEN mapping arguments contain a nested or scalar value invalid for an authoring operation
- WHEN that value causes `TypeError` or `AttributeError`
- THEN the authoring handler returns the structured error envelope

#### Scenario: Malformed verification nested value

- GIVEN mapping arguments contain a nested or scalar value invalid for a verification operation
- WHEN that value causes `TypeError` or `AttributeError`
- THEN the verification handler returns the structured error envelope

### Requirement: Narrow Failure Normalization

The adapters MUST NOT catch arbitrary exceptions. `AssertionError`, `RuntimeError`, and tester failures not explicitly designated for structured handling MUST propagate unchanged. `CompileLaunchError` MUST remain normalized into the structured MCP error envelope.

#### Scenario: Programmer failure propagates

- GIVEN an authoring or verification delegated operation raises `AssertionError` or `RuntimeError`
- WHEN its MCP handler is dispatched
- THEN the original exception propagates rather than becoming an error envelope

#### Scenario: Unlisted tester failure propagates

- GIVEN a verification delegated operation raises an unlisted tester failure
- WHEN its MCP handler is dispatched
- THEN the original failure propagates unchanged

#### Scenario: Compile launch failure is structured

- GIVEN compilation raises `CompileLaunchError`
- WHEN the verification handler is dispatched
- THEN it returns the structured error envelope with `error` set to `CompileLaunchError`

### Requirement: Closed Dispatch and Existing Result Semantics

Server dispatch MUST continue to accept a top-level mapping argument container — treating `None` as an empty argument object, per spec `rtb-mcp`, requirement "Direct Dispatch Rejects Malformed Argument Containers" — and return `InvalidArgumentsError` data for any other container. Unknown tool names MUST continue to raise `ToolNotFoundError`, and verification verdicts MUST remain returned as data.

#### Scenario: Non-mapping arguments

- GIVEN a registered tool is dispatched with a non-mapping argument container
- WHEN dispatch evaluates the arguments
- THEN it returns the existing `InvalidArgumentsError` structured result

#### Scenario: Unknown tool remains closed

- GIVEN a tool name is not registered
- WHEN it is dispatched
- THEN dispatch raises `ToolNotFoundError`

### Requirement: Compile Launch Documentation Accuracy

Verification adapter documentation MUST state that `CompileLaunchError` is normalized into the structured MCP error envelope.

#### Scenario: Documented compile-launch behavior

- GIVEN a maintainer reads the verification adapter documentation
- WHEN it describes `CompileLaunchError`
- THEN it states the same structured-result behavior required by this specification

### Requirement: Authoring Write-Base Symlink Rejection

`write_project_file` MUST reject a symlinked `Experts/` write base before any project-file write, including a dangling directory symlink. Existing path-shape, realpath containment, traversal, kernel-integrity, and no-terminal-write behavior MUST remain unchanged.

#### Scenario: Dangling Experts symlink

- GIVEN a registered design whose `Experts/` path is a dangling directory symlink
- WHEN `write_project_file` is invoked
- THEN it raises `WorkspacePathError` before creating the symlink target or writing a project file

### Requirement: Capability-Name Trade Tripwire

The test-only forbidden capability-name tripwire MUST reject `position`, `delete_position`, `place_position`, `hedge`, and `close_all`, without changing runtime capabilities or dispatch.

#### Scenario: Alternate trade capability spelling

- GIVEN one of the prohibited alternate spellings is scanned as a capability name
- WHEN the structural tripwire runs
- THEN it reports that name as forbidden

### Requirement: Post-Commit Strategy-Design Reload Error

If a `strategy_designs` row vanishes after a successful `draft`, `finalize_generated`, or `finalize_failed` transaction but before the repository reload, the repository MUST raise `StrategyDesignStateError`, not bare `KeyError`. Populated authoring and verification MCP calls MUST map that typed storage error to the existing structured envelope, not `MissingArgumentError`.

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

#### Scenario: Compile launch error crosses layers

- GIVEN verification compilation raises `CompileLaunchError`
- WHEN called through the pure flow
- THEN the same error propagates; WHEN dispatched through the MCP adapter, it returns the structured envelope
