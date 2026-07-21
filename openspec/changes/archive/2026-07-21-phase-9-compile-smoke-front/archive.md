# Archive Report: Phase 9 — Compile + Smoke-Test Pipeline Front

**Date Archived**: 2026-07-21  
**Change Name**: `phase-9-compile-smoke-front`  
**Status**: ARCHIVED AND CLOSED  
**Verification**: PASSED (1541 passed, 5 deselected; ruff clean)

## Artifact Traceability

All SDD artifacts preserved for audit trail:

| Artifact | Engram ID | Topic | Type | Status |
|----------|-----------|-------|------|--------|
| Proposal | #3069 | sdd/phase-9-compile-smoke-front/proposal | architecture | active |
| Specification | #3070 | sdd/phase-9-compile-smoke-front/spec | architecture | active |
| Design | #3071 | sdd/phase-9-compile-smoke-front/design | architecture | active |
| Tasks | #3073 | sdd/phase-9-compile-smoke-front/tasks | architecture | active |
| Verification Report | #3076 | sdd/phase-9-compile-smoke-front/verify-report | architecture | active |
| Archive Report (this document) | — | sdd/phase-9-compile-smoke-front/archive-report | architecture | [pending save] |

## Merged Specs into Main Repository

### 1. research-orchestrator-driver/spec.md
**Location**: `openspec/specs/research-orchestrator-driver/spec.md`  
**Merge Operation**: ADDITIVE + MODIFY

**ADDED** (3 new requirements):
1. Entry Contract Extended to GENERATED and COMPILED
   - New entry states for the front pipeline
   - `CandidateArtifacts.mq5_path` caller-supplied contract
   - Fail-closed suffix-matching validation

2. Compile Step Drives GENERATED → COMPILED
   - `_step_generated` dispatch arm
   - Success path → COMPILED transition
   - Genuine compile error (base) → CANDIDATE_REJECTED, no retry
   - Launch hiccup (subclass) → retry → INCONCLUSIVE

3. Smoke-Test Step Drives COMPILED → SMOKE_TEST_PASSED
   - `_step_compiled` dispatch arm
   - In-sample-only window (clamped prefix, never OOS)
   - Pass on trades >= min_smoke_trades → SMOKE_TEST_PASSED
   - Dud → CANDIDATE_REJECTED
   - Execution hiccup → INCONCLUSIVE

**MODIFIED** (2 requirements updated for front coverage):
1. Failure Model — Gate Rejection vs. Execution Error
   - Extended to cover compile-defect and dud-smoke as terminal rejects
   - Now distinguishes compile-launch hiccups (retryable) vs terminal defects

2. Safety Invariant — Guarded Entry Points Only
   - Extended to include compile spawning via same choke-point
   - Added scenario: compile step never bypasses guarded choke-point
   - Confirmed: GENERATED/COMPILED remain plain edges (no Capability/schema change)

### 2. ea-compilation/spec.md
**Location**: `openspec/specs/ea-compilation/spec.md`  
**Merge Operation**: ADDITIVE

**ADDED** (1 new requirement):
1. Launch Failures Are Distinguishable From Genuine Compile Errors
   - New `CompileLaunchError(CompileError)` subclass
   - Genuine log-reported error ONLY → base `CompileError` (terminal)
   - Environment faults (launch timeout, no log, missing .ex5, unreadable log, undeletable stale) → `CompileLaunchError` (retryable)
   - Non-.mq5 source → `ValueError` before any filesystem mutation
   - Rationale: malformed strategy ALWAYS yields a log WITH error lines; "no log" or "clean log but no artifact" cannot be candidate defects
   - 5 detailed scenarios covering all paths

**Post-Apply Correction** (already applied):
The verify-report noted pre-fix wording claiming "missing .ex5 → base CompileError", but the shipped code and the delta spec now correctly classify it as `CompileLaunchError`. The delta spec text (above) reflects the post-Judgment-Day correction applied during the implement phase.

## Changes Archived

**Archive Location**: `openspec/changes/archive/2026-07-21-phase-9-compile-smoke-front/`

**Contents**:
- proposal.md — statement of intent, scope, capabilities, approach, rollback plan
- design.md — technical approach, architecture decisions, interfaces, data flow, testing strategy, threat matrix
- tasks.md — work unit breakdown (7 phases); all implementation tasks marked complete ([x])
- specs/research-orchestrator-driver/spec.md — delta spec (merged into main)
- specs/ea-compilation/spec.md — delta spec (merged into main)
- archive.md — this report

## Verification Outcome

**Verdict**: PASS WITH WARNINGS  
**Status**: 0 CRITICAL, 1 WARNING, 2 SUGGESTION

**Test Results**:
- Full suite: 1541 passed, 5 deselected (mt5live/real_terminal)
- Focused slices: test_orchestrator_driver_front.py (20 passed), test_tester_compile.py, test_campaign_pipeline.py, test_permissions.py
- Structural guard: TestOrchestratorModuleCoveredByStructuralScan (18 passed) — green, no new spawn symbols
- Ruff linting: All checks passed

**Spec Compliance**:
- research-orchestrator-driver: 6 requirements / 12 scenarios — ALL COMPLIANT
- ea-compilation: 1 ADDED requirement / 5 scenarios — ALL COMPLIANT

**Safety Verification**:
- Compile spawns ONLY via `compile_ea()` → research-only `ApprovedTarget` → `process.launch()` choke-point
- Driver never mints `ApprovedTarget`, never imports `subprocess`
- Smoke backtest clamped to in-sample prefix (never OOS)
- No Capability/schema/migration changes; COMPILED/SMOKE_TEST_PASSED remain plain edges
- Structural scan unchanged/green — no forbidden symbols, no new spawn imports

**WARNING-1 (Archive Precondition)**: 
The verify-report identified that the ea-compilation delta spec scenario 3 ("missing .ex5") initially had pre-fix wording claiming "base CompileError" when the shipped code (post-Judgment-Day CRITICAL fix #3075) correctly raises `CompileLaunchError`. The delta spec text provided above reflects the corrected post-apply behavior and has been merged into the main spec accordingly. Pre-fix wording did not survive into the archive.

**SUGGESTION-1** (Pre-existing): Log-spoof residual in log-based success detection; now bounded by missing .ex5 → CompileLaunchError classification. Follow-up item, not a blocker.

**SUGGESTION-2** (Doc nit): tasks.md deviation note on min_smoke_trades boundary; code implements fail-closed < 1, tasks note says == 0 accepted. Clarified in design doc.

## Task Completion Status

**All implementation tasks complete**: 7 phases, 28 checkboxes, 27 marked [x], 1 marked [ ] (Phase 7 review, reserved for orchestrator post-apply step).

**Phase Breakdown**:
1. Tester error split — 4/4 complete
2. Campaign boundary writers — 3/3 complete
3. Orchestrator config/artifacts — 6/6 complete
4. Driver steps — 5/5 complete
5. Tests — 8/8 complete (includes structural guard verification)
6. Docs — 1/1 complete (ROADMAP.md updated)
7. Review — 0/1 (deferred to orchestrator review step)

## ROADMAP Status Update

**Phase 9 Status**:
- 9a (single-candidate driver): Done (live E2E gated, unexecuted)
- 9b (optimization engine): Done (live E2E gated, unexecuted)
- 9-front (compile + smoke): **DONE** (live E2E gated, unexecuted); candidate generation (IDEA → GENERATED) remains deferred/product-gated

Confirmed in `docs/ROADMAP.md` line 19.

## Rollback Boundary

Revert the single PR that shipped this work. No schema/migration touched; COMPILED/SMOKE_TEST_PASSED remain plain state-table edges. Persisted candidates remain valid; a mid-front candidate simply requires manual advancement via a retry of this phase.

## Closing Notes

This SDD change successfully wires the compile + smoke-test pipeline front, enabling PROVIDED candidates to run end-to-end from GENERATED through APPROVED_FOR_DEMO. The implementation:

- Mirrors 9a/9b exactly (state-dispatched steps, fresh re-reads, retry classification)
- Preserves the guarded spawn choke-point (no new surface)
- Adds load-bearing correctness: distinguishes transient launch faults from terminal candidate defects
- Introduces no new capability, schema, or migration
- Passes full verification (1541 tests, structural scan, ruff)

Generation (IDEA → GENERATED) remains a deferred, product-gated item outside this change's scope.

## Archive Closure

**SDD Cycle Status**: COMPLETE  
**Artifact Store**: Hybrid (filesystem archive + Engram persistence)  
**Next Change**: Pending orchestrator dispatch

The change has been fully planned (proposal), specified (spec), designed (design), tasked (tasks), implemented (apply), verified (verify), and archived (this report).
