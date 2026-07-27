# RTB Flow Authoring Specification

## Purpose

Safely manage DRAFTED design workspaces without allowing path indirection or expected operational failures to cause unstructured behavior.

## Requirements

### Requirement: Authoring Rejects Per-Design Root Symlinks

All authoring paths that resolve a design root, including registration or re-entry, list, read, and write operations, MUST reject a lexical `workspace_root/<design_id>` entry that is itself a symlink, even when the target resolves within the workspace. Safe-slug validation and resolved containment checks MUST remain in force. This rule MUST NOT reject a configured parent workspace junction or symlink.

#### Scenario: Authoring refuses an in-tree symlink root

- GIVEN `workspace_root/<design_id>` is a symlink to a location inside the workspace
- WHEN an authoring operation attempts to register, list, read, or write that design
- THEN the operation rejects the design root
- AND no design file or database record is mutated

### Requirement: Authoring Rejects a Symlinked `Experts/` Write Base

`write_project_file` MUST reject a symlinked `Experts/` write base before any project-file write, INCLUDING a dangling directory symlink — the containment check MUST NOT be conditioned on the base existing, because a dangling link resolves as non-existent while still redirecting the write. Existing path-shape, realpath containment, traversal, kernel-integrity, and no-terminal-write behavior MUST remain unchanged.

This is the per-design-root rule above applied one level deeper: that requirement governs `workspace_root/<design_id>`, this one governs `<design_root>/Experts`.

#### Scenario: Dangling Experts symlink

- GIVEN a registered design whose `Experts/` path is a dangling directory symlink
- WHEN `write_project_file` is invoked
- THEN it raises `WorkspacePathError` before creating the symlink target or writing a project file

### Requirement: Authoring Preserves Expected SQLite Failure Semantics

Authoring workflows MUST expose expected SQLite operational and constraint failures through the established structured MCP error envelope at their MCP boundary. Known DB guard outcomes SHOULD be translated to the most specific existing domain or storage error when practical. The implementation MUST NOT use a broad `Exception` catch; assertion failures, impossible states, and programming defects MUST remain visible.

The trigger is the typed `StorageError` hierarchy, `TransactionLockError` included — not merely a raw `sqlite3` failure. EVERY authoring MCP tool handler MUST be covered, and the envelope MUST carry `status: "error"`, the CONCRETE error type name, and its message. No partial-success result SHALL be returned alongside it.

#### Scenario: Expected authoring database failure is structured

- GIVEN an authoring workflow encounters an expected SQLite operational or constraint failure
- WHEN its MCP handler returns
- THEN the client receives `{"status":"error","error":"<TypedError>","message":"..."}`
- AND no raw SQLite exception escapes

#### Scenario: Transaction lock during authoring

- GIVEN an authoring operation raises `TransactionLockError`
- WHEN its MCP handler is dispatched
- THEN it returns the structured error envelope with `error` set to `TransactionLockError`

#### Scenario: Other typed storage failure

- GIVEN an authoring operation raises another `StorageError`
- WHEN its MCP handler is dispatched
- THEN it returns the same envelope with that concrete error type and message

#### Scenario: Authoring programming defect remains loud

- GIVEN an authoring workflow encounters an assertion failure or other programming defect
- WHEN its MCP handler executes
- THEN the defect is not converted into the structured operational-error envelope

### Requirement: Authoring Write Scope Does Not Establish Compile Trust

Permitted authoring writes within `Experts/` MUST NOT by themselves establish authority for a source-to-binary compile binding. In particular, authoring of source, binary, or a legacy `.ex5.srcsha256` sidecar MUST not make a design eligible to mint without a fresh trusted compile receipt.

#### Scenario: Forged authoring artifacts do not create compile evidence

- GIVEN an authoring caller can write files in a DRAFTED design's `Experts/` subtree
- WHEN it replaces the source or binary and writes a matching legacy sidecar
- THEN the design has no trusted compile evidence from those writes alone

### Requirement: Design Contract Supports Optional Per-Key Condition Scale Declaration

The `AcceptanceExample` contract MUST accept an optional `condition_scales` field mapping condition keys to a declared scale kind: `price`, `indicator`, or `zero_centered`. When the field is present it MUST be a non-empty mapping, the same example's `conditions` MUST NOT be absent, and every key present in `condition_scales` MUST also be a key of that same example's `conditions`. When `condition_scales` is absent, none of those shape rules apply to that example.

`StrategyDesign.schema_version` MUST widen to `Literal[1, 2]`. `schema_version` documents intent only: it MUST NOT itself gate evaluator or validator behavior, both of which key off the presence of a `condition_scales` declaration alone.

#### Scenario: Declaration accepted for a subset of condition keys

- GIVEN an acceptance example whose `conditions` include "close" and "rsi_14"
- WHEN the design declares `condition_scales={"close": "price"}`
- THEN contract validation accepts the design

#### Scenario: Declaration for a key outside conditions is rejected

- GIVEN an acceptance example whose `conditions` include only "close"
- WHEN the design declares `condition_scales={"rsi_14": "indicator"}`
- THEN contract validation rejects the design and identifies the unknown key

#### Scenario: Empty declaration is rejected

- GIVEN an acceptance example declares `condition_scales={}`
- WHEN the design is validated
- THEN contract validation rejects the design, because a present declaration must be non-empty

#### Scenario: Declaration without conditions is rejected

- GIVEN an acceptance example declares `condition_scales` but carries no `conditions`
- WHEN the design is validated
- THEN contract validation rejects the design

#### Scenario: Absent declaration triggers no consistency rule

- GIVEN an acceptance example has no `condition_scales` field
- WHEN the design is validated
- THEN no `condition_scales` shape rule is evaluated for that example

### Requirement: Registration Enforces Scale-Aware Explicit-Tolerance Ceilings, First Registration Only

`validate_strategy_design_for_registration()` MUST reject any `condition_tolerances` entry that exceeds the ceiling computed for its condition key's DECLARED scale kind, using the ceiling formula defined by the `rtb-flow-verification` capability's evaluator and mirrored numerically in the registration validator. A key with no `condition_scales` entry MUST be evaluated against the undeclared ceiling defined there. The rejection message MUST name the offending value, the computed ceiling, the declared (or undeclared) scale kind, and the remedy.

The same gate MUST require `StrategyDesign.schema_version == 2` when any acceptance example declares `condition_scales`. `schema_version == 2` with no declared scales MUST remain legal.

Both rules are ADMISSION-only: they MUST run during first registration of a new design and MUST NOT run when an already-registered design is read back from storage.

#### Scenario: Undeclared wide explicit tolerance is rejected at registration (R2-S2 regression)

- GIVEN a new design declares `condition_tolerances={"close": 0.02}` for an example expecting `close=1.085`, with no `condition_scales` entry for "close"
- WHEN the design is submitted for first registration
- THEN registration is rejected, identifying the undeclared, over-ceiling key

#### Scenario: Declared price scale still enforces the price ceiling

- GIVEN the same design instead declares `condition_scales={"close": "price"}` and `schema_version=2`
- WHEN the design is submitted for first registration
- THEN registration is still rejected, because 0.02 exceeds the price ceiling of 0.00217 at a reading of 1.085

#### Scenario: Declared indicator scale within its ceiling is accepted

- GIVEN a new design declares `condition_tolerances={"rsi_14": 0.9}`, `condition_scales={"rsi_14": "indicator"}` and `schema_version=2` for an example expecting `rsi_14=70.0`
- WHEN the design is submitted for first registration
- THEN registration succeeds, because 0.9 does not exceed the flat indicator ceiling of 1.0

#### Scenario: Declared scales without schema_version 2 are rejected

- GIVEN a new design declares `condition_scales` in any acceptance example but carries `schema_version=1`
- WHEN the design is submitted for first registration
- THEN registration is rejected, naming `schema_version` and the required value 2

#### Scenario: Gate does not re-run on read-back of a registered design

- GIVEN a design is already registered in storage
- WHEN that design is read back rather than re-registered
- THEN neither the scale-aware ceiling gate nor the `schema_version` gate is evaluated

### Requirement: Pre-Change Stored Designs Remain Constructible on Read-Back

Every `strategy_designs` row persisted before this capability existed MUST continue to construct successfully via `StrategyDesign.model_validate_json`, because `condition_scales` is optional and absent from all such rows, and no `condition_scales` shape rule fires when the field is absent.

#### Scenario: Legacy design without condition_scales still constructs

- GIVEN a stored design's `design_json` predates the `condition_scales` field
- WHEN it is loaded via `StrategyDesign.model_validate_json`
- THEN construction succeeds and no scale-declaration validator raises
