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

The `AcceptanceExample` contract MUST accept an optional `condition_scales` field mapping condition keys to a declared scale kind, with the vocabulary and codebase-owned domains established by change `rtb-flow-indicator-domain-declaration`, unchanged by this change.

The legacy value `indicator` MUST remain a constructible enum value permanently for read-back compatibility. The shape layer MUST NOT reject it at construction time.

The `ConditionScale` documentation MUST state where an UNBOUNDED reading belongs — `price` for a reading that stays away from zero, `zero_centered` for one that crosses zero — and MUST state that no member is added for unbounded oscillators such as CCI or the MACD line, because a fabricated domain would be a false declaration made by the codebase itself and a hand-picked flat ceiling would reintroduce the retired flat-ceiling defect.

#### Scenario: Unbounded-reading guidance is discoverable

- GIVEN an author with a CCI reading and no bounded domain that fits it
- WHEN they consult the `ConditionScale` documentation
- THEN it routes them to `price` or `zero_centered` and explains why no CCI member exists

### Requirement: Registration Enforces Domain-Derived Explicit-Tolerance Ceilings, Fail-Closed, First Registration Only

`validate_strategy_design_for_registration()` MUST reject any `condition_tolerances` entry that exceeds the ceiling for its key's declared scale kind, using the ceiling formula mirrored EXACTLY from the `rtb-flow-verification` capability's evaluator — including the EARNED width term, which is one percent of the width of the narrowest codebase-owned domain containing the reading.

When the earned width is narrower than the declared domain's own width, the rejection message MUST name the narrower kind the reading is also consistent with, so an author who misdeclared can see why the ceiling is tighter than the declared domain suggests. The message MUST identify which term bound the ceiling, distinguishing the declared domain width, the earned domain width, and window containment.

Registration MUST continue to reject the LEGACY `indicator` kind and a reading falling outside its own declared domain. Both of those messages MUST additionally route an UNBOUNDED reading to the correct existing kind: `price` when the reading stays away from zero, `zero_centered` when it crosses zero.

Every rule in this requirement MUST run only during first registration and MUST NOT re-run on read-back.

#### Scenario: Misdeclared narrow-range reading refused by the earned width

- GIVEN a condition key with a reading of 0.99 declared as `percent_0_100`
- WHEN the design declares a tolerance of 0.99
- THEN registration rejects it because the earned ceiling is 0.01
- AND the message names `unit_interval` as the narrower kind the reading is consistent with

#### Scenario: Honest bounded-oscillator tolerance still accepted

- GIVEN a condition key with a reading of 70.0 declared as `percent_0_100`
- WHEN the design declares a tolerance of 1.0
- THEN registration accepts the design

#### Scenario: Refusal messages route unbounded readings

- GIVEN a design refused for declaring the legacy `indicator` kind, or for a reading outside its declared domain
- WHEN the rejection message is produced
- THEN it names `price` for unbounded readings away from zero and `zero_centered` for unbounded readings crossing zero

### Requirement: Pre-Change Stored Designs Remain Constructible on Read-Back

Every `strategy_designs` row persisted before this capability existed MUST continue to construct successfully via `StrategyDesign.model_validate_json`, because `condition_scales` is optional and absent from all such rows, and no `condition_scales` shape rule fires when the field is absent.

#### Scenario: Legacy design without condition_scales still constructs

- GIVEN a stored design's `design_json` predates the `condition_scales` field
- WHEN it is loaded via `StrategyDesign.model_validate_json`
- THEN construction succeeds and no scale-declaration validator raises

### Requirement: The `zero_centered` Ceiling Consults the Reading

The tolerance ceiling for a declared `zero_centered` condition scale MUST depend on the reading, and MUST NOT be a flat value applied at every magnitude.

It MUST equal the ceiling applied to an UNDECLARED condition: the flat near-zero ceiling where the reading is too close to zero for proportionality to mean anything, and the price-grade proportional ceiling above that, subject to the same outer clamp.

Consequently, declaring `zero_centered` MUST NEVER buy a wider acceptance window than declaring no scale at all. This is the same safety property the demotion of the LEGACY `indicator` kind established.

(Previously: `zero_centered` returned the near-zero constant unconditionally — the only scale branch that never consulted the reading, which is the property that retired `_INDICATOR_SCALE_CEILING`. Measured, declaring it bought up to 5000x more tolerance than failing closed for readings in roughly [1e-3, 50). The constant was justified for the near-zero regime and applied at every magnitude; the SCOPE was wrong, not the constant. Near zero the two ceilings were already identical, so the regime the scale exists for is unchanged.)

#### Scenario: away from zero the declared ceiling equals failing closed

- GIVEN an acceptance example whose condition reading is not near zero
- AND `zero_centered` declared for that condition
- WHEN the tolerance ceiling is computed
- THEN it equals the ceiling computed for the same reading with no scale declared

#### Scenario: the near-zero regime is unchanged

- GIVEN a condition reading close enough to zero that proportionality is meaningless
- AND `zero_centered` declared for it
- THEN the ceiling is the flat near-zero ceiling, as before

#### Scenario: a declaration never buys more than failing closed

- GIVEN any condition reading
- WHEN the `zero_centered` ceiling and the undeclared ceiling are compared
- THEN the declared ceiling is never greater than the undeclared one

#### Scenario: registration and verification agree exactly

- GIVEN any condition reading with `zero_centered` declared
- WHEN the ceiling used at REGISTRATION and the ceiling used at VERIFICATION are compared
- THEN they are numerically identical, so no design can be admitted that then cannot verify

#### Scenario: an already-registered design remains evaluable

- GIVEN a design already registered with a `zero_centered` tolerance wider than the new ceiling
- WHEN it is read back and evaluated
- THEN it remains constructible, its tolerance is clamped rather than refused, and no previously non-refuted example becomes REFUTED
