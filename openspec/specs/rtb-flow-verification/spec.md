# RTB Flow Verification Specification

## Purpose

Provide fail-closed verification evidence for authored strategy artifacts while preserving the author-to-verify-to-mint workflow.

## Requirements

### Requirement: Trusted Compile Receipt Binds Current Source and Binary

After a successful `compile_project`, the system MUST compute SHA-256 digests for the authored `.mq5` source and produced `.ex5` binary and persist a deterministic receipt that binds the design/strategy identity and both digests. The receipt MUST be stored in verification-owned metadata outside the authoring-writable `Experts/` subtree and MUST be written or replaced only after successful compile artifact verification.

#### Scenario: Successful compile creates trusted evidence

- GIVEN a valid DRAFTED design with authored source
- WHEN `compile_project` succeeds and its output is verified
- THEN verification-owned metadata contains a receipt binding that design/strategy identity to the current source and binary digests
- AND the receipt is outside `Experts/`

### Requirement: Mint Requires a Current Trusted Compile Receipt

`freeze_and_mint` MUST require a trusted receipt and recompute the current source and binary digests. It MUST mint only when both digests and the bound design/strategy identity match the receipt. A missing receipt or any binding mismatch MUST raise the existing stale-artifact failure family and MUST create no mint state.

#### Scenario: Source replacement after compile fails closed

- GIVEN a design has a trusted receipt from a successful compile
- WHEN its `.mq5` source is replaced before `freeze_and_mint`
- THEN minting returns the stale-artifact failure
- AND no candidate or finalized design state is created

#### Scenario: Binary replacement after compile fails closed

- GIVEN a design has a trusted receipt from a successful compile
- WHEN its `.ex5` binary is replaced before `freeze_and_mint`
- THEN minting returns the stale-artifact failure
- AND no candidate or finalized design state is created

#### Scenario: Legacy sidecar cannot authorize minting

- GIVEN a DRAFTED design has no trusted receipt
- AND an authoring caller creates or modifies `Experts/*.ex5.srcsha256` to match current artifacts
- WHEN `freeze_and_mint` is requested
- THEN minting returns the stale-artifact failure
- AND no mint state is created

#### Scenario: Existing drafted work compiles without migration

- GIVEN an existing DRAFTED workspace with only legacy compile sidecar evidence
- WHEN `compile_project` successfully compiles and verifies its current artifacts
- THEN it receives a trusted receipt and may proceed through normal verification and minting
- AND no schema migration or automatic conversion of legacy sidecars occurs

### Requirement: Final Code Digest Uses Verified Binary Bytes

The final `code_sha256` MUST be derived from the `.ex5` bytes that match the trusted receipt. Existing bounded streaming and hash checks MUST be retained.

#### Scenario: Verified binary determines final code digest

- GIVEN the current source and binary both match a trusted receipt
- WHEN the design is frozen and minted
- THEN its final `code_sha256` is derived from the verified current `.ex5` bytes

### Requirement: Per-Design Root Symlinks Are Rejected

Every verification path that resolves a design root, including compile, static, smoke, semantic, and freeze paths, MUST reject a lexical `workspace_root/<design_id>` entry that is a symlink, even if its target resolves within the workspace. Safe-slug validation and resolved containment checks MUST remain independent defenses. A configured parent workspace junction or symlink MUST remain permitted.

#### Scenario: In-tree symlinked design root is refused

- GIVEN `workspace_root/<design_id>` is a symlink whose target is inside `workspace_root`
- WHEN a verification operation resolves that design
- THEN the operation rejects the design root
- AND it performs no design-file or database mutation

### Requirement: Verification Preserves No-Trade and Execution Exclusions

Verification changes MUST NOT add trade or order-mutation capability, live MT5 or MetaEditor end-to-end execution, schema migration, candidate lifecycle change, or terminal registry change.

#### Scenario: Verification repair remains non-trading

- GIVEN the repaired verification flow is inspected or exercised with unit-test fakes
- WHEN compile evidence and failure handling are evaluated
- THEN no trade/order-mutation interface or live terminal end-to-end execution is required or exposed
