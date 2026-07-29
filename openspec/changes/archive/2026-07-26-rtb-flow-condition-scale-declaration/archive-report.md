# Archive Report: Condition Scale Declaration for Explicit Tolerance Ceilings

**Change**: `rtb-flow-condition-scale-declaration`  
**Status**: ARCHIVED  
**Archived Date**: 2026-07-27  
**Original Landing Date**: 2026-07-26 17:50  

## Executive Summary

Change archived after implementation, verification, and spec merge. All implementation tasks complete (26/26 checked). Spec delta was merged into `openspec/specs/` on 2026-07-27; change folder remains OPEN in `openspec/changes/` at that time due to unresolved escalation points (indicator ceiling being flat vs proportional, and `REFUTED -> VERIFIED` monotonicity question), but is now moved to archive following archival of subsequent resolving changes.

## Artifacts and Traceability

- **Proposal**: Engram #3355 (`sdd/rtb-flow-condition-scale-declaration/proposal`)
- **Spec**: Engram #3356 (`sdd/rtb-flow-condition-scale-declaration/spec`)
- **Implementation**: On `main`, verified 2026-07-26 17:50
- **Tasks**: All 26 tasks complete in `openspec/changes/rtb-flow-condition-scale-declaration/tasks.md`

## What Changed

### Specs Merged (2026-07-27)
Both delta specs from this change were merged into the main spec registry:

| Domain | Delta | Destination | Kind | Status |
|--------|-------|-------------|------|--------|
| rtb-flow-authoring | `specs/rtb-flow-authoring/spec.md` | `openspec/specs/rtb-flow-authoring/spec.md` | 3 ADDED | Merged 2026-07-27 |
| rtb-flow-verification | `specs/rtb-flow-verification/spec.md` | `openspec/specs/rtb-flow-verification/spec.md` | 2 ADDED | Merged 2026-07-27 |

**Note on Spec Merge Quality**: The spec-merge-report.md in the change folder documents six material corrections applied during the merge to align the delta text with the actual shipped implementation. Read that report before accepting the merged registry text as canon. Key corrections:

1. `indicator` scale ceiling documented as flat (1.0), not proportional
2. Undeclared ceiling formula stated explicitly (not as synonym for `price`)
3. Two enforced shape rules for `condition_scales` (non-empty, requires `conditions`) added
4. `schema_version == 2` registration gate stated as a requirement with scenario
5. Drift-guard requirement expanded to cover branch structure, not just constants
6. After review round 1: magnitude-selection claim scoped correctly (undeclared exception stated explicitly)

Three aspects remain escalated and unresolved (documented in CLAUDE.md):

1. **Indicator ceiling is flat 1.0, not proportional** (Judgment Day split CRITICAL/WARNING)
2. **`REFUTED -> VERIFIED` transition allowed under stricter clamp** (incomplete monotonicity proof)
3. **Undeclared branch not fail-closed near zero** (100,000x wider window than declared price at 0.0005)

## Task Completion

All 26 tasks marked complete:
- Phase 1 (Slice A — Schema): 7 tasks ✓
- Phase 2 (Slice B — Enforcement): 19 tasks ✓
- Both slices verified: full pytest suite green, ruff clean

Tasks were completed under stacked-to-main delivery strategy with auto-chain across two PRs (Slice A schema-only, Slice B enforcement-only).

## Scope Coverage

### Requirements Archived
**RTB Flow Authoring**:
- Design Contract Supports Optional Per-Key Condition Scale Declaration
- Registration Enforces Scale-Aware Explicit-Tolerance Ceilings, First Registration Only
- Pre-Change Stored Designs Remain Constructible on Read-Back

**RTB Flow Verification**:
- Semantic Evaluator Clamps Explicit Tolerance by Declared Scale
- Evaluator and Registration Gate Ceilings Stay Numerically Identical

### Code Changes (Verified Against)
- `backend/src/rtb/flow/models.py`: `ConditionScale` StrEnum (PRICE, INDICATOR, ZERO_CENTERED), `AcceptanceExample.condition_scales` field, `StrategyDesign.schema_version: Literal[1, 2]`
- `backend/src/rtb/flow/semantics.py`: `_explicit_condition_tolerance_ceiling()` with scale-keyed branches, constants mirrored
- `backend/src/rtb/flow/validator.py`: mirrored ceiling formula, registration-time scale requirement
- Tests: 60 new/modified cases across three test files, drift guard extended

## Escalation Points (Carry Forward to Change 2)

This change deliberately left two escalation points unresolved for maintainer decision:

1. **Flat indicator ceiling (Judgment Day P0-1, panel split CRITICAL/WARNING)**
   - Current: `_INDICATOR_SCALE_CEILING = 1.0` (flat, never reads the expected value)
   - Panel divergence: one judge CRITICAL, one judge WARNING
   - Requires explicit scope decision

2. **Verdict monotonicity (`REFUTED -> VERIFIED` allowed)**
   - Current: stricter ceiling can drop contradicting bar, allowing design to flip from REFUTED to VERIFIED
   - Incomplete proof: the forward direction (never create refutation) holds; backward direction (verdict can improve) was left open
   - Requires explicit scope decision

**Resolution Path**: Change `rtb-flow-indicator-domain-declaration` (landed 2026-07-27 12:29) resolves both points by retiring the flat indicator ceiling in favor of domain-declared scales (`percent_0_100`, `unit_interval`, `correlation`). When that change is archived, these escalation points are superseded.

## Why This Report Was Delayed

The change's specs were merged into the registry on 2026-07-27, but the change folder was NOT archived at that time because the two escalation points remained open and unresolved. Archiving would have overstated what was decided. The registry now accurately reflects the implementation, and the change can be safely moved to archive once the escalations are addressed by subsequent changes.

## Rollback / Revert Boundary

If reverted:
- Remove `condition_scales` optional field from `AcceptanceExample` (additive field, no migration)
- Restore the retired `_CONDITION_MAX_RELATIVE_TOLERANCE = 0.02` constant to both modules
- Simplify `_explicit_condition_tolerance_ceiling()` to drop all scale-keyed logic
- Restore older test cases to pre-change ceiling expectations
- No database migration required (field never persisted in any design row)

Revert boundary is clean — nothing in `strategy_designs` rows depends on this change.

## Verification Evidence

- Implementation: `main` branch, verified 2026-07-26 17:50
- Test suite: 3400+ tests passing, baseline maintained
- Linting: `ruff check` clean across all modified files
- Spec merge: 6 corrections applied and documented in `spec-merge-report.md`
- Escalation review: bounded review (lineage ee089a9d8c501714) confirmed all merged text against shipped code, found no new contradictions

## Related Changes

- **Depends on**: Nothing (Phase 4 foundation capability)
- **Superseded by**: `rtb-flow-indicator-domain-declaration` (lands 2026-07-27 12:29, resolves escalations)
- **Prerequisite for**: `rtb-flow-earned-ceiling-and-evidence-floor` (lands 2026-07-27 13:44, adds earned-width term and evidence floor)

---

**Archive Report Created**: 2026-07-28  
**Observation IDs**: proposal #3355, spec #3356  
**Reviewer**: automatic archive phase (SDD executor)
