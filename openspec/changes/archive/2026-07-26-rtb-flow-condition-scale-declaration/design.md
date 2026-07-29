# Design: Condition Scale Declaration for Explicit Tolerance Ceilings

## Technical Approach

Add an optional per-key `AcceptanceExample.condition_scales` map (`price` | `indicator` | `zero_centered`) and make the explicit-tolerance ceiling a function of the DECLARED scale kind, never of the reading's magnitude (magnitude discrimination is refuted — obs #3352). Undeclared keys fail closed to the strict price-grade ceiling. The tightened rule gates FIRST registration only; read-back of every pre-change stored design constructs unchanged.

## Architecture Decisions

### Decision 1: The constants (arithmetic in domain units)

| Constant | Value | Arithmetic check |
|---|---|---|
| `_PRICE_SCALE_MAX_RELATIVE_TOLERANCE` | `0.002` (0.2%) | EURUSD 1.085: 0.002 × 1.085 = **0.00217** = 21.7 pips (pip = 0.0001) — matches the ~22-pip intent the shipped 2% missed by 10x. USDJPY 150.25: 0.3005 = 30.05 pips (pip = 0.01). XAUUSD 2000.0: 4.00 USD. BTCUSD 60000: 120 USD. All exactly 0.2% — unit-invariant, which is the refutation lesson applied |
| `_INDICATOR_SCALE_CEILING` | `1.0` (flat) | One oscillator unit on the 0–100 family: at RSI 27.0 that is 1.0/27.0 = 3.70% relative; at RSI 70.0, 1.43%. Flat by design — "one unit" does not scale with the reading, and any relative form would be a magnitude function |
| `zero_centered` ceiling | `_ZERO_SCALE_CEILING` = `0.1` (existing) | Reuses R2-C's declared fallback verbatim — declared `zero_centered` and the R2-C near-zero fallback are the same number on purpose (both are "bounded window for a scale-free reading"); no new constant |
| Undeclared (fail-closed) | strict price-grade | `max(1e-6, min(0.002 × |expected|, _CONDITION_MAXIMUM_TOLERANCE))`, R2-C near-zero fallback unchanged. At 1.085: **0.00217** (was 0.0217 — the R2-S2 fix). Keeps the 1.0 outer clamp: undeclared must be the strictest plausible reading |
| `_CONDITION_MAX_RELATIVE_TOLERANCE` = 0.02 | **retired** from both modules | Its one job (explicit-branch ceiling) is replaced by the scale-keyed function; drift-guard rows updated |

Declared `price` has NO 1.0 outer clamp (0.2% of BTCUSD 60000 = 120 is the declared semantic; an absolute clamp would reintroduce a quote-unit accident — the USDJPY-class bug). Declared `price` near zero floors at 1e-6 (proportionality has nothing to work with; the author's remedy is `zero_centered`) — documented in the rejection message.

### Decision 2: Ceiling function shape (mirrored verbatim in both siblings)

`ConditionScale` (StrEnum: `PRICE`/`INDICATOR`/`ZERO_CENTERED`) lives in `models.py`; both `semantics.py` and `validator.py` import it from there (ancestor, legal — they still never import each other). Each keeps its own constant copies per the module-local convention; the identical function in both files:

```python
def _explicit_condition_tolerance_ceiling(
    expected: float, *, scale: ConditionScale | None
) -> float:
    if scale is ConditionScale.INDICATOR:
        return _INDICATOR_SCALE_CEILING                      # 1.0, flat
    if scale is ConditionScale.ZERO_CENTERED:
        return _ZERO_SCALE_CEILING                           # 0.1, flat
    if scale is ConditionScale.PRICE:
        return max(_CONDITION_ABSOLUTE_TOLERANCE,
                   _PRICE_SCALE_MAX_RELATIVE_TOLERANCE * abs(expected))
    # scale is None -> undeclared: fail-closed strict price-grade,
    # R2-C near-zero fallback unchanged (explicitly out of scope).
    if abs(expected) < _ZERO_SCALE_THRESHOLD:
        return _ZERO_SCALE_CEILING
    return max(_CONDITION_ABSOLUTE_TOLERANCE,
               min(_PRICE_SCALE_MAX_RELATIVE_TOLERANCE * abs(expected),
                   _CONDITION_MAXIMUM_TOLERANCE))
```

`scale` is keyword-required with no default so every call site must decide explicitly. Drift guard (`test_flow_semantics.py:886`) is extended two ways: constant equality for the new/kept constants, plus a functional sweep asserting `validator._explicit_condition_tolerance_ceiling(e, scale=s) == semantics....(e, scale=s)` over `s in (None, *ConditionScale)` × `e in (0.0, 1e-4, 0.5, 1.085, 27.0, 70.0, 150.25, 2000.0, 60000.0)` — stronger than constant equality alone because it pins the branch structure, not just the numbers.

### Decision 3: `extra="forbid"` rollback — two-slice delivery with a revert contract

Verified real: `models.py:124` is `ConfigDict(extra="forbid", ...)`, so a design registered WITH `condition_scales` becomes unconstructible under reverted code. Chosen handling: split delivery into two commits/PRs and state the revert contract.

| Option | Tradeoff | Decision |
|---|---|---|
| Relax `extra="forbid"` for `AcceptanceExample` | Destroys the shape discipline the whole contract is built on | Rejected |
| Single commit, "just don't revert" | Leaves rollback undefined — the exact gap the proposal flagged | Rejected |
| **Two slices: A = schema (field + enum + `Literal[1,2]`, behavior-inert), B = enforcement (ceilings + gate + evaluator)** | Slice B is freely revertible forever (scales become inert; old 2% ceiling returns; every stored design still constructs). Slice A revert is forbidden once any `strategy_designs.design_json` contains `condition_scales` — check `SELECT COUNT(*) FROM strategy_designs WHERE design_json LIKE '%condition_scales%'` before reverting A | **Chosen** — also resolves the 400-line budget (see estimate) |

### Decision 4: The three proposal questions (auto mode — decided)

1. **Undeclared fails closed to the strict price ceiling, no grace path.** A grace path preserves the 217-pip hole for exactly the designs most likely to exploit it. In-flight UNREGISTERED designs re-author with a declaration — the registration error names the per-key ceiling AND the remedy (`declare condition_scales["<key>"]`), following the R3-7 message precedent. In-flight REGISTERED designs are handled by Decision 5's monotonicity argument.
2. **Fourth scale kind (unbounded volume/ATR) deferred.** Adding a StrEnum member + one ceiling arm + drift rows later is purely additive and read-back-safe (old designs never carry the new member). Speculating a ceiling now, with no consumer, would be an unchecked constant — the R2-S2 failure mode.
3. **`schema_version: Literal[1, 2]` documents; it never gates evaluator behavior.** Evaluator strictness keys off declaration presence only (a version-keyed fork would need read-back to honor version semantics forever). One small ADMISSION-only rule keeps the version honest: registration requires `schema_version == 2` when any example declares `condition_scales` (v2 without scales is legal). Lives in `validate_strategy_design_for_registration()` only — never re-fires on read-back.

### Decision 5: Re-verification callers — the proposal's assumption is WRONG, and it is handled

Verified against code: the ADMISSION gate never re-fires on stored designs (`minting.py:73-90` — defensive re-check deliberately uses structural `validate_strategy_design()` only). But `verify_semantic`/`freeze_and_mint` (`verification.py:787, 917`) DO re-run `evaluate_semantics` on designs loaded from storage — so an in-flight registered design meets the stricter undeclared clamp at verify/mint time.

This cannot newly REFUTE: a stricter tolerance shrinks the match window, so matching bars under the new clamp are a **subset** of the old matches; `REFUTED` requires a matching bar with a contradicting signal, and a subset cannot contain a contradicting bar the superset lacked. Possible transitions: `VERIFIED → NOT_OBSERVED` (overall `INCONCLUSIVE`) and `REFUTED → NOT_OBSERVED` — never `* → REFUTED`. An in-flight design that loses `VERIFIED` was verified by the dishonest 217-pip window; losing that verdict is the fix working. The hard constraint ("never unconstructible or newly-refuted on read-back") holds; a dedicated test pins the no-new-REFUTED property.

### Decision 6: Fingerprint — excluded, zero change

Verified: `fingerprint.py` hashes exactly six structural inputs (symbol, timeframe, `evaluate_on`, sizing mode, capability names, parameter name+type pairs). `acceptance_examples` never enter the payload, so `condition_scales` is excluded by construction. No code change, no `FINGERPRINT_VERSION` bump.

## File Changes

| File | Slice | Action | Est. lines |
|---|---|---|---|
| `backend/src/rtb/flow/models.py` | A | `ConditionScale` enum; `condition_scales` field; shape checks (non-empty when present; requires `conditions`; keys ⊆ `conditions` — same read-back-safe class as the existing `condition_tolerances` subset check: established at first construction, round-trips losslessly, never tightened); `schema_version: Literal[1, 2]` | ~60 |
| `backend/tests/test_flow_models.py` | A | New shape cases + legacy-JSON read-back case; re-pin :125,788,806 | ~80 |
| `backend/src/rtb/flow/semantics.py` | B | Constants; scale-keyed ceiling; thread `example.condition_scales` through `_matching_bars` → `_bar_matches` → `_condition_matches(..., scale=...)` (explicit branch only; default branch and `_LOT_RELATIVE_TOLERANCE` caller untouched) | ~70 |
| `backend/src/rtb/flow/validator.py` | B | Mirrored constants + ceiling; scale-aware `_check_condition_tolerance_ceiling` (message names ceiling + remedy); `schema_version==2`-when-scales admission rule | ~65 |
| `backend/tests/test_flow_semantics.py` | B | Re-pin :620,818,845; drift-guard functional sweep; no-new-REFUTED monotonicity test; per-scale match cases | ~95 |
| `backend/tests/test_flow_validator.py` | B | Re-pin :647,664,684,708,730; per-scale ceiling cases; v2 rule | ~75 |

**Estimate: Slice A ~140, Slice B ~305, total ~445 changed lines.** A single PR does not fit the 400-line budget; the two-slice chain (each well under 400, and required anyway by Decision 3's rollback contract) does. Stated plainly: one PR cannot fit without cutting tests, which is the wrong cut.

## Testing Strategy

| Layer | What | Approach |
|---|---|---|
| Unit (models) | Enum, subset/consistency checks, legacy read-back | Construct pre-change JSON (no field) → `model_validate_json` succeeds; scales-without-conditions and unknown-key rejection |
| Unit (validator) | Success criterion 1 and 2 | Undeclared `{"close": 0.02}` @ 1.085 rejected; `price`-declared caps at 0.00217; `indicator`-declared 1.0 accepted at RSI 27; `zero_centered` 0.1; `schema_version` rule |
| Unit (semantics) | 100-pip miss dead; monotonicity | Bar at 1.095 vs example 1.085, explicit 0.02, undeclared → no match (`NOT_OBSERVED`, never `REFUTED`); one-RSI-unit still matches under `indicator` |
| Drift | Both modules identical | Constant equality + functional sweep (Decision 2) |
| Structural | Safety invariant | Existing whole-tree source scan — no new surface, verification-side only |

## Threat Matrix

N/A — no routing, shell, subprocess, VCS/PR automation, executable-file classification, or process-integration boundary. Verification-side pure functions only; the safety invariant surface (no trade/order-mutation symbol) is untouched and the existing structural scan covers regression.

## Migration / Rollout

No DB migration (field lives inside `design_json` of NEW rows only; write-once triggers unaffected). Rollout = the two-slice chain; rollback = Decision 3's revert contract.

## Residual Risk (accepted, documented)

A design may dishonestly declare `indicator` on a price key to buy a 1.0 window. Unlike the R2-S2 bug this is an explicit, auditable, attributable declaration in write-once `design_json` — the same trust model as the `conditions` values themselves — and every magnitude-based second-guess is refuted (#3352). Follow-up lever if abused: reviewer-side lint, never an evaluator heuristic.

## Open Questions

None — all three proposal questions closed (Decision 4); both flagged verifications performed (Decisions 5, 6).
