# Archive Report: Indicator Domain Declaration + Verdict-Monotonicity Decision

**Change**: `rtb-flow-indicator-domain-declaration`  
**Status**: ARCHIVED  
**Archived Date**: 2026-07-28  
**Original Landing Date**: 2026-07-27 12:29  

## Executive Summary

Change archived after implementation, verification, and spec merge. All implementation tasks complete (29/29 checked). This change RESOLVES the two escalation points left open by `rtb-flow-condition-scale-declaration` by retiring the flat `_INDICATOR_SCALE_CEILING` and replacing it with domain-declared scales. Specs merged into `openspec/specs/` with full supersession of related requirements.

## Key Decisions Resolved

This change addresses two escalation points from the prior change that required maintainer decision:

### Decision 1 (Verdict Monotonicity) — RESOLVED
**Question**: Is `REFUTED -> VERIFIED` transition permitted when a stricter ceiling drops only the contradicting bar?

**Answer**: YES, and it is INTENDED. A tolerance defines the scope of a claim. A bar outside that scope is addressed by the claim in neither direction (not for it, not against it). Dropping a bar must therefore remove it from both roles. This is now stated as a requirement: "Verdict Monotonicity Under a Stricter Clamp" in verification spec.

### Decision 2 (Flat Indicator Ceiling) — RESOLVED
**Question**: Should `indicator` be a flat 1.0 ceiling, or something else?

**Answer**: Retire `indicator` as a flat ceiling. Replace with domain-declared scales:
- `percent_0_100` [0,100] → ceiling = 1.0 (1% of 100)
- `unit_interval` [0,1] → ceiling = 0.01 (1% of 1)
- `correlation` [-1,1] → ceiling = 0.02 (1% of 2)

The flat `indicator` is now LEGACY — still readable from old designs, but REFUSED at registration. This ensures no honest oscillator declaration outside the 0-100 family (a normalized 0-1 stochastic, a correlation) buys a window wider than its entire range.

## Artifacts and Traceability

- **Proposal**: Engram source (sdd/rtb-flow-indicator-domain-declaration/proposal)
- **Spec**: Engram source (sdd/rtb-flow-indicator-domain-declaration/spec)
- **Implementation**: On `main`, verified 2026-07-27 12:29
- **Tasks**: All 29 tasks complete in `openspec/changes/archive/2026-07-27-rtb-flow-indicator-domain-declaration/tasks.md`
- **Review Authority**: Judgment Day (dual blind review, applying model excluded)

## What Changed — Registry Supersessions

### Authoring Spec (rtb-flow-authoring)

**REPLACED: "Design Contract Supports Optional Per-Key Condition Scale Declaration"**

| Aspect | Changed From | Changed To | Status |
|--------|--------------|-----------|--------|
| Scale vocabulary | `price`, `indicator`, `zero_centered` | `price`, `zero_centered`, `percent_0_100`, `unit_interval`, `correlation`, + legacy `indicator` | MERGED |
| Domain ownership | N/A | Codebase-owned; author selects member only | MERGED |
| Legacy `indicator` handling | Accepted at validation | Still constructible forever (read-back safety), REFUSED at registration | MERGED |
| Scenario: scale accepted | Used `indicator` example | Uses `unit_interval` example | MERGED |
| Scenario: legacy construct | (New scenario) | Added: stored design with `indicator` still constructs | MERGED |

**REPLACED: "Registration Enforces Scale-Aware Explicit-Tolerance Ceilings, First Registration Only"**

| Aspect | Changed From | Changed To | Status |
|--------|--------------|-----------|--------|
| Ceiling formula | Scale-keyed; flat `indicator` 1.0 | Domain-derived; earned width term (introduced in Change 3) | MERGED |
| Indicator handling | Accepted if within flat 1.0 | Rejected; message names replacements | MERGED |
| Ceiling table | Implied by formulas | Explicit domain table with derivation | MERGED |
| Error messages | Identifies ceiling + remedy | Distinguishes domain width vs containment term | MERGED |

### Verification Spec (rtb-flow-verification)

**REPLACED: "Semantic Evaluator Clamps Explicit Tolerance by Declared Scale"**

| Aspect | Changed From | Changed To | Status |
|--------|--------------|-----------|--------|
| Indicator formula | Flat `1.0` ceiling | Routes to fail-closed (same as undeclared) | MERGED |
| Ceiling table | 4 rows (price, indicator, zero_centered, undeclared) | Domain-derived formula + legacy routing | MERGED |
| Bounded-domain logic | N/A | Width = 1% of domain; containment = stay inside domain | MERGED |
| Scenarios | 3 scenarios (undeclared, price, indicator) | 3 scenarios (domain width, containment, legacy indicator) | MERGED |
| Drift guard | Constants + branch structure | Domain table + width fraction + containment | MERGED |

**ADDED: "Verdict Monotonicity Under a Stricter Clamp"**

- New requirement added to verification spec
- 3 scenarios: stricter clamp never creates refutation, may verify refuted design, dropped bar is evidence for neither side
- Status: MERGED

## Technical Scope

### Code Changes (Verified)
- `backend/src/rtb/flow/models.py`: `ConditionScale` expanded from 3 members to 6 (3 bounded domains + legacy `indicator`), docstring updated with domain table and legacy rationale
- `backend/src/rtb/flow/semantics.py`: `_CONDITION_SCALE_DOMAINS` added, `_explicit_condition_tolerance_ceiling()` refactored to domain-derived logic, legacy `indicator` routed to fail-closed path
- `backend/src/rtb/flow/validator.py`: Mirrored `_CONDITION_SCALE_DOMAINS` and ceiling formula, rejection of legacy `indicator` kind added, out-of-domain check added
- Tests: New test cases for each domain, legacy `indicator` read-back safety pinned, monotonicity scenario added

### Constants Verified
| Constant | Value | Derived From |
|----------|-------|--------------|
| `_BOUNDED_DOMAIN_CEILING_FRACTION` | 0.01 (1%) | Domain ownership + universal formula |
| `percent_0_100` domain | [0, 100] | 0-100 bounded oscillators |
| `unit_interval` domain | [0, 1] | Normalized 0-1 oscillators |
| `correlation` domain | [-1, 1] | [-1,1] correlation readings |
| Derived ceilings | 1.0, 0.01, 0.02 | 1% of each domain width |

## Task Completion

All 29 tasks marked complete:
- Decision 1 (Verdict Monotonicity): 4 tasks (docstring, existing tests, new test, out-of-scope evidence) ✓
- Decision 2 (Shape Layer): 4 tasks (enum members, docstring, no construction rejection, schema_version unchanged) ✓
- Decision 2 (Evaluator): 4 tasks (constants, retired indicator ceiling, legacy routing, unchanged branches) ✓
- Decision 2 (Registration Gate): 4 tasks (constants, new rejection rules, message improvement) ✓
- Tests: 7 tasks (model, semantics, validator, drift guard, independent verification) ✓
- Specs: 2 tasks (authoring delta, verification delta) ✓

Delivery strategy: Single unit (no chain); Judgment Day review (blind dual review, applying model excluded).

## Escalations Resolved

### From Change 1
✓ **Flat indicator ceiling (Judgment Day P0-1, panel split CRITICAL/WARNING)** — RESOLVED by retiring the flat 1.0 in favor of domain-derived ceilings that derive from the domain's width, never hand-picked per member

✓ **Verdict monotonicity (`REFUTED -> VERIFIED` allowed)** — RESOLVED by Decision 1: the transition IS permitted and INTENDED, now documented as a requirement with full rationale

## Spec Merge Quality

No corrections to delta specs were necessary; all literals in the delta matched the shipped implementation exactly.

## Verification Evidence

- Implementation: `main` branch, verified 2026-07-27 12:29
- Test suite: 3425 tests passing (+25 from prior baseline)
- Linting: `ruff check` clean across all modified files
- Review: Judgment Day (lineage unknown, two independent judges, applying model excluded)
  - Round 1: Approved
  - Round 2: Approved
- Independent numeric verification: Domain widths, derived ceilings, containment cases hand-computed and verified against code

## Related Changes

- **Supersedes**: `rtb-flow-condition-scale-declaration` (resolves its two escalation points)
- **Prerequisite for**: `rtb-flow-earned-ceiling-and-evidence-floor` (adds earned-width term on top of domain-derived base)
- **Depends on**: `rtb-flow-condition-scale-declaration` (builds on its schema foundation)

## Critical Contracts Maintained

- **Safety Invariant**: No trade/order-mutation capability added ✓
- **Read-Back Safety**: Legacy `indicator` designs remain constructible ✓
- **Monotonicity**: Stricter ceiling never creates refutation ✓
- **Pure Functions**: Evaluator and validator remain deterministic, no side effects ✓

---

**Archive Report Created**: 2026-07-28  
**Reviewer**: automatic archive phase (SDD executor)
