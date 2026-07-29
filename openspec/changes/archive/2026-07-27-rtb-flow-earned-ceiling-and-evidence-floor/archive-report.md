# Archive Report: Earned-Domain Ceiling + Minting Evidence Floor

**Change**: `rtb-flow-earned-ceiling-and-evidence-floor`  
**Status**: ARCHIVED  
**Archived Date**: 2026-07-28  
**Original Landing Date**: 2026-07-27 13:44  

## Executive Summary

Change archived after implementation, verification, and spec merge. All implementation tasks complete (26/26 checked). This change adds an earned-domain width term to the ceiling formula (narrowing it further for misdeclared readings) and a minting evidence floor requiring 2+ distinct bars per `VERIFIED` example. Specs merged into `openspec/specs/` with full supersession of Change 2's ceiling requirements.

## Key Additions

### Feature 1 (Earned-Domain Width Term)
Refines the bounded-domain ceiling formula. Instead of using only the declared domain's width, the formula now uses the width of the NARROWEST codebase-owned domain that CONTAINS the reading, falling back to the declared domain's width if no narrower domain contains it.

**Example**: A 0.99 reading misdeclared as `percent_0_100` [0,100] (width=1.0) but also contained by `unit_interval` [0,1] (width=0.01) will use the earned width of 0.01, yielding a ceiling of 0.01, not 1.0.

**Structural Property**: Earned width ≤ declared width always, so ceilings can only shrink or stay equal — never widen.

### Feature 2 (Minting Evidence Floor)
Adds a gate in `freeze_and_mint()` (and mirrored in `rtb.flow.generation`'s semantic stage) requiring at least one `VERIFIED` acceptance example to rest on ≥2 DISTINCT matching bars.

**Rationale**: One bar cannot distinguish "the declared rule fired" from "coincidence on a single bar"; two bars is the minimum requiring the declared behaviour to repeat.

**Match Counting**: Distinct `bar_time` values, not raw `SIGNAL_EVAL` records. A `TICK`-mode design can emit multiple records for the same bar; we count distinct bars.

## Artifacts and Traceability

- **Proposal**: Engram source (sdd/rtb-flow-earned-ceiling-and-evidence-floor/proposal)
- **Spec**: Engram source (sdd/rtb-flow-earned-ceiling-and-evidence-floor/spec)
- **Implementation**: On `main`, verified 2026-07-27 13:44
- **Tasks**: All 26 tasks complete in `openspec/changes/archive/2026-07-27-rtb-flow-earned-ceiling-and-evidence-floor/tasks.md`
- **Review Authority**: Judgment Day (dual blind review, applying model excluded)

## What Changed — Registry Supersessions

### Authoring Spec (rtb-flow-authoring)

**MODIFIED: "Registration Enforces Domain-Derived Explicit-Tolerance Ceilings, Fail-Closed, First Registration Only"**

| Aspect | Changed From | Changed To | Status |
|--------|--------------|-----------|--------|
| Width term | Declared domain width alone | Earned domain width (narrowest containing domain, fallback to declared) | MERGED |
| Error messages | Names "domain width" or "containment" | Distinguishes "declared width", "earned width", "containment" | MERGED |
| Unbounded guidance | N/A | Messages route unbounded reads to `price` (away from zero) or `zero_centered` (crosses zero) | MERGED |
| Scenarios | Honest RSI 70.0 @ 1.0 tolerance | Same; adds misdeclared 0.99 @ 0.99 (earned narrower) | MERGED |

**MODIFIED: "Design Contract Supports Optional Per-Key Condition Scale Declaration"**

| Aspect | Changed From | Changed To | Status |
|--------|--------------|-----------|--------|
| Documentation | Describes domain table | Adds guidance: `price` for unbounded away-from-zero, `zero_centered` for crosses-zero; no CCI/MACD member added (would be codebase false declaration) | MERGED |
| Scenarios | 3 scenarios | 1 scenario: guidance discoverable | MERGED |

### Verification Spec (rtb-flow-verification)

**MODIFIED: "Evaluator Clamps Explicit Tolerances by Declared Scale, Fail-Closed"**

| Aspect | Changed From | Changed To | Status |
|--------|--------------|-----------|--------|
| Width term | Declared domain width | Earned domain width; falling back to declared when no domain contains the reading | MERGED |
| Formula logic | Width only | Width + containment; proven never to widen ceiling | MERGED |
| Drift guard | Domain table + fraction | Adds earned term coverage | MERGED |
| Scenarios | 3 scenarios | 6 scenarios: domain overlap, outside overlap, negative correlation, never-widens proof | MERGED |

**ADDED: "Minting Requires Non-Singleton Positive Evidence"**

- New requirement in verification spec
- Gate in `freeze_and_mint()` and `rtb.flow.generation`'s semantic stage
- Threshold: ≥2 DISTINCT matching bars for at least one `VERIFIED` example
- Match counting: Distinct `bar_time` values, not records; dropped unresolvable sequences
- 9 scenarios covering all paths and edge cases
- Status: MERGED

## Technical Scope

### Code Changes (Verified)
- `backend/src/rtb/flow/semantics.py`: Earned width term added to `_explicit_condition_tolerance_ceiling()`, calculating min of widths for domains containing the reading
- `backend/src/rtb/flow/validator.py`: Mirrored earned width logic, refusal messages enhanced to distinguish three binding terms
- `backend/src/rtb/flow/models.py`: `ConditionScale` docstring updated with routing guidance (price for unbounded away-from-zero, zero_centered for crosses-zero)
- `backend/src/rtb/flow/verification.py`: `freeze_and_mint()` adds evidence floor gate after outcome checks
- `backend/src/rtb/flow/generation.py`: Bounded-generation loop's semantic stage mirrors the mint gate
- `backend/src/rtb/flow/semantics.py`: Helper functions for distinct bar counting, exported for shared use
- Tests: 60+ new/modified cases across four test files, independent numeric verification

### Constants Verified
| Constant | Value | Usage |
|----------|-------|-------|
| `MINIMUM_VERIFIED_MATCHING_BARS` | 2 | Evidence floor threshold |
| `_BOUNDED_DOMAIN_CEILING_FRACTION` | 0.01 | Unchanged; applies to earned width |
| Earned width algorithm | min(containing widths) | Selects narrowest domain; guarantees non-widening |

## Task Completion

All 26 tasks marked complete:
- F1 (Earned-domain width term): 4 tasks (semantics, validator, comment, unchanged rules) ✓
- F1 mirror (validator): 2 tasks (mirror verbatim, distinguish three binding terms) ✓
- F3 (Guidance): 2 tasks (ConditionScale docstring, error message routing) ✓
- F2 (Evidence floor): 4 tasks (constant, mint gate placement, payload extension, rule location) ✓
- Tests: 7 tasks (earned ceiling table, never-widens proof, drift guard, validator rejection, floor cases, generation loop agreement, independent verification) ✓
- Specs: 2 tasks (authoring delta: earned width + guidance; verification delta: earned width + evidence floor) ✓

Delivery strategy: Single unit (no chain); Judgment Day review (blind dual review, applying model excluded).

## Spec Merge Quality

No corrections to delta specs were necessary; all literals matched the shipped implementation exactly.

## Verification Evidence

- Implementation: `main` branch, verified 2026-07-27 13:44
- Test suite: Full pytest passing (was 3425 from prior; total now 3456 with new cases)
- Linting: `ruff check` clean across all modified files
- Review: Judgment Day (two independent judges, applying model excluded)
  - Round 1: Approved after bounded fix round (three fixes for match counting semantics)
  - Round 2: Approved after full round (Judgment Day rules)
- Independent numeric verification: Hand-computed all earned ceilings from design.md § 1.4, verified against code, cross-checked with standalone interpreter

## Related Changes

- **Depends on**: `rtb-flow-indicator-domain-declaration` (uses its domain-derived ceilings as base)
- **Supersedes**: Change 2's ceiling formula (refines with earned-width term)
- **Prerequisite for**: None currently; completes the three-change domain/evidence hardening series

## Residual (Out of Scope, Disclosed)

Change 3 identified but deferred one open question (design decision, not a defect):

**Scenario**: Misdeclaration just outside the domain overlap earns nothing
- Reading of 1.01 declared as `percent_0_100` (no narrower domain contains 1.01)
- Earned width falls back to declared domain's own width (1.0)
- Ceiling stays 1.0, not tightened further

This is NOT a defect in this change; it is a disclosed residual. The stated reading (1.01) is itself a declaration (from an author), and nothing checks it against reality. Closing it further would require inferring the reading's true family from magnitude alone — the heuristic obs #3352 already refuted. Documented in spec scenario for transparency.

## Critical Contracts Maintained

- **Safety Invariant**: No trade/order-mutation capability added ✓
- **Read-Back Safety**: Evaluation is deterministic, no design becomes unconstructible ✓
- **Monotonicity**: Earned-width narrowing only shrinks or maintains ceilings ✓
- **Pure Functions**: Evaluator, validator, and match-counting remain deterministic ✓
- **Payload Compatibility**: New `example_match_counts` field is additive; no existing payload key changed ✓

## Judgment Day Rounds

### Round 1 (Fix Cycle)
- **Finding FIX 1**: Match counting was record-based, not bar-based; `TICK` designs could clear floor on repeated ticks of one bar
  - **Fix**: Count distinct `bar_time` values instead of raw records
- **Finding FIX 2**: Evidence floor gate was only in `freeze_and_mint`; generation loop had different logic
  - **Fix**: Move shared predicate to `semantics.py`, both gates call it
- **Finding FIX 3**: Unresolvable sequences over-counted
  - **Fix**: Drop unresolvable sequences from count (under-counting is fail-closed for a floor gate)

### Round 2 (Full Review)
- **Approved**: All fixes confirmed, verdicts stable

## Completeness

This change concludes the three-change domain/evidence hardening series:
1. `rtb-flow-condition-scale-declaration`: Per-key scale vocabulary + explicit-tolerance ceilings
2. `rtb-flow-indicator-domain-declaration`: Domain-declared scales (retires flat indicator)
3. `rtb-flow-earned-ceiling-and-evidence-floor`: Earned-width refinement + evidence floor

Together they close audit findings R2-S2 (misdeclared explicit tolerance), P0-1 (flat indicator for all oscillators), F2 (singleton evidence), and establish the final ceiling formula + evidence policy.

---

**Archive Report Created**: 2026-07-28  
**Reviewer**: automatic archive phase (SDD executor)
