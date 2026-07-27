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

### Requirement: Semantic Evaluator Clamps Explicit Tolerance by Declared Scale

`evaluate_semantics` MUST thread each acceptance example's `condition_scales` declaration through to per-condition matching, and MUST clamp any condition key's explicit `condition_tolerances` entry to a ceiling determined by that key's declared scale kind. The applied tolerance MUST be the explicit value bounded above by that ceiling and below by the absolute floor of `1e-6`, so an explicit entry may TIGHTEN matching but never loosen it past the ceiling.

WHICH ceiling formula applies MUST be selected by the declared scale kind alone and MUST NOT be inferred from the reading's numeric magnitude. Within a selected formula the ceiling MAY still be proportional to the reading. The formulas, for an expected reading `e`, are:

| Scale kind | Ceiling |
|---|---|
| `price` | `max(1e-6, 0.002 * abs(e))` — 0.2% relative, floored at the absolute tolerance, with NO outer absolute clamp |
| `indicator` | flat `1.0` absolute — one oscillator unit, never proportional to `e` |
| `zero_centered` | flat `0.1` absolute |
| undeclared (no `condition_scales` entry) | `0.1` when `abs(e) < 1e-3`, otherwise `max(1e-6, min(0.002 * abs(e), 1.0))` |

The undeclared row is the one exception to the selection rule above, and it is deliberate: with no declaration to key off, that branch alone switches on magnitude at the `1e-3` near-zero threshold. It is therefore NOT a synonym for `price` — it is stricter above a reading of 500 (the `1.0` outer clamp, which `price` drops) and looser below `1e-3` (the `0.1` near-zero fallback, which `price` does not get). See `openspec/changes/rtb-flow-condition-scale-declaration/spec-merge-report.md` for the escalation on that second divergence.

The ceiling MUST NOT vary by `schema_version`. The evaluator MUST apply this clamp independently of the registration gate, because `_condition_matches` is a pure function any caller may reach with a value that bypassed registration.

#### Scenario: Undeclared explicit tolerance cannot verify a 100-pip miss (R2-S2 regression)

- GIVEN an acceptance example expects `close=1.085` with `condition_tolerances={"close": 0.02}` and no `condition_scales` entry for "close"
- WHEN `evaluate_semantics` checks a backtest bar with `close=1.095`
- THEN the applied tolerance is the undeclared ceiling of 0.00217, not the declared 0.02
- AND the evaluator does not treat that condition as verified
- AND the resulting verdict is not `VERIFIED`

#### Scenario: Declared price scale caps at the price ceiling

- GIVEN the same example instead declares `condition_scales={"close": "price"}`
- WHEN `evaluate_semantics` checks the `close=1.095` bar
- THEN the evaluator still does not treat the condition as verified, because 0.02 exceeds the 0.00217 price ceiling at that reading

#### Scenario: Declared indicator scale verifies within one oscillator unit

- GIVEN an acceptance example expects `rsi_14=70.0` with `condition_tolerances={"rsi_14": 0.9}` and `condition_scales={"rsi_14": "indicator"}`
- WHEN `evaluate_semantics` checks a bar with `rsi_14=70.8`
- THEN the evaluator treats the condition as verified, because 0.9 is within the flat indicator ceiling of 1.0 and the 0.8 deviation is within 0.9

#### Scenario: Declared kind, not magnitude, selects the formula

- GIVEN two conditions with the same numeric reading but different declared scale kinds
- WHEN their ceilings are computed
- THEN the ceilings differ by declared kind alone
- AND no declared kind is ever inferred from the reading's magnitude

### Requirement: Evaluator and Registration Gate Ceilings Stay Numerically Identical

The scale-keyed ceiling formula in the semantic evaluator (`semantics.py`) and the registration validator (`validator.py`) are two independently maintained copies and MUST compute numerically identical ceiling values for every scale kind, including the undeclared case. An automated drift guard MUST enforce this invariant over both the shared constants AND the branch structure that selects between them, by comparing the two ceiling functions' outputs directly.

#### Scenario: Drift guard proves constant agreement

- GIVEN the condition-tolerance constants held separately by both modules
- WHEN the drift guard test compares them
- THEN each constant is numerically identical in both modules

#### Scenario: Drift guard proves ceiling agreement across all scale kinds

- GIVEN the `price`, `indicator`, `zero_centered`, and undeclared ceiling branches in both modules
- WHEN the drift guard test sweeps both ceiling functions across every scale kind and a representative spread of expected readings spanning zero, the near-zero threshold, FX, oscillator, and large-magnitude scales
- THEN every combination produces a numerically identical ceiling in both modules
