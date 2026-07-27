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
