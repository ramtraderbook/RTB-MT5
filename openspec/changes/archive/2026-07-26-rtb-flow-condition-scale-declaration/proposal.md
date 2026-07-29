# Proposal: Condition Scale Declaration for Explicit Tolerance Ceilings

## Intent

Close audit finding **R2-S2** (MEDIUM, open on `main` @ `57da560c`). The explicit-tolerance ceiling `_CONDITION_MAX_RELATIVE_TOLERANCE = 0.02` grants **217 pips** at EURUSD scale (0.02 x 1.085 = 0.0217; pip = 0.0001) while its own justification intended **~22 pips** — 10x looser than designed. Measured end to end: a design declaring `condition_tolerances={"close": 0.02}` passes registration, then `evaluate_semantics` returns `VERIFIED` for a bar at 1.095 against an acceptance example stating 1.085 — a 100-pip miss verified. The verdict lattice exists to prevent exactly this.

One factor cannot fix it: ~0.2% buys the intended FX window, ~3.7% buys the "one RSI unit" that is the field's documented purpose — 18x apart. Magnitude bands are **refuted** (USDJPY 150.25 and RSI 70.0 are indistinguishable by size). The discriminator must be **declared by the design**: what kind of reading each `conditions` key is.

## Scope

### In Scope
- New OPTIONAL per-key field `AcceptanceExample.condition_scales` mapping condition keys to a scale kind: `price` | `indicator` | `zero_centered` (mirrors `condition_tolerances`' shape; subset-of-`conditions` consistency applies only when the field is present).
- Scale-aware explicit-tolerance ceilings, intent (exact constants are design-phase): `price` -> ~0.2% relative (~22 pips at 1.085); `indicator` -> relative factor clamped to 1.0 absolute (~one oscillator unit); `zero_centered` -> flat 0.1 (declared, not magnitude-inferred); **undeclared keys -> fail-closed to the strict price-grade ceiling**.
- `validate_strategy_design_for_registration()` requires a scale declaration for any key whose explicit tolerance exceeds the strict ceiling — FIRST registration only.
- `semantics.py` + `validator.py` updated TOGETHER; drift guard (`test_flow_semantics.py:886`) extended to the scale-keyed formula.
- Revisit tests pinning 2%: `test_flow_semantics.py:620,818,845`, `test_flow_validator.py:647,664,684,708,730`, `test_flow_models.py:125,788,806`.
- Widen `StrategyDesign.schema_version` to `Literal[1, 2]`; designs using `condition_scales` declare v2.

### Out of Scope
- Default-branch tolerance (`_CONDITION_RELATIVE_TOLERANCE = 0.001`) — unchanged.
- R2-C near-zero fallback for undeclared keys — unchanged.
- R2-C7 (migration ledger), lot-sizing tolerance (R2-E), any trade/order capability (safety invariant untouchable).
- Rewriting stored `strategy_designs` rows (write-once; never touched).

## Capabilities

### New Capabilities
- None.

### Modified Capabilities
- `rtb-flow-authoring`: design contract gains optional `condition_scales`; registration gate enforces scale-aware explicit-tolerance ceilings.
- `rtb-flow-verification`: semantic evaluator clamps explicit tolerances by declared scale, fail-closed for undeclared keys.

## Approach

Per-key optional map on `AcceptanceExample` — the established shape (`condition_tolerances` already mirrors `conditions` per example). Fail-closed: no declaration means strict price-grade ceiling.

**Considered alternative**: deriving scale from `required_capabilities`. Rejected — condition keys are free-form strings with no reliable mapping to `CapabilityDefinition`; inference from a side signal is the magnitude heuristic's mistake in a different coat. A design-level map was also considered (less repetition) but breaks the per-example shape convention and can declare keys no example uses.

**Read-back compatibility (R2-B lesson)**: the field is optional, so `StrategyDesign.model_validate_json` on every stored design succeeds unchanged; new consistency validators fire only when the new field is present (no stored design has it). The tightened rule lives ONLY in `validate_strategy_design_for_registration()`. Evaluator strictness keys off declaration presence, not `schema_version`.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/flow/models.py` | Modified | `condition_scales` field + consistency validators; `schema_version` widened |
| `backend/src/rtb/flow/semantics.py` | Modified | Scale-keyed explicit-ceiling function |
| `backend/src/rtb/flow/validator.py` | Modified | Mirrored ceiling + registration-time scale requirement |
| `backend/tests/test_flow_*.py` | Modified | Re-pin ceilings; extend drift guard; new scale cases |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| Legacy design re-verified post-change flips VERIFIED -> REFUTED (stricter undeclared ceiling) | Low | Verification is one-shot pre-mint; stored designs are not re-evaluated by the registration path. Document; design phase confirms no re-verification caller exists |
| Ceiling copies drift | Low | Extend the existing numeric drift guard to every scale kind |
| Fingerprint (migration 017, advisory) canonicalization sees the new field | Low | Advisory-only; design phase decides include/exclude |
| Exceeds 400-line review budget | Medium | See size estimate; `auto-chain` may split schema+gate vs evaluator+tests |

## Rollback Plan

Revert the commit(s). Field is optional and additive; no DB migration, no stored-row rewrites, nothing to unwind. Any design registered with `condition_scales` during the window remains constructible (unknown-field handling per `_MODEL_CONFIG` must be checked in design phase; if `extra="forbid"`, rollback windows matter — flag for design).

## Dependencies

- None external. No DB migration expected (field lives inside `design_json` of NEW rows only).

## Success Criteria

- [ ] `condition_tolerances={"close": 0.02}` WITHOUT a scale declaration is rejected at registration; the 100-pip miss can no longer verify.
- [ ] A `price`-declared key caps at ~22 pips at 1.085; an `indicator`-declared key still gets ~one RSI unit.
- [ ] Every pre-change stored design read back via `model_validate_json` constructs successfully.
- [ ] Drift guard proves semantics/validator ceilings identical for all scale kinds; full suite green.
- [ ] Structural safety scan unchanged (no trade symbols).

## Proposal question round

Execution mode is `auto`, so these assumptions proceed unless corrected:
1. Undeclared keys fail closed to the STRICT price ceiling (not the legacy 2%) — is a grace path for in-flight unregistered designs needed?
2. `indicator` means bounded-oscillator scale (~one unit); is a fourth kind (e.g., unbounded volume/ATR) needed now, or later?
3. `schema_version` 2 documents the extension but does not gate evaluator behavior — acceptable?
