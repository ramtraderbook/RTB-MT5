# Archive Report: Phase 9b — Candidate Optimization (System A)

**Date**: 2026-07-21  
**Change**: phase-9b-candidate-optimization  
**Mode**: hybrid (openspec filesystem + Engram persistence)  
**Status**: ARCHIVED — fully implemented, reviewed, and verified

## Executive Summary

Phase 9b transforms the bare `OPTIMIZED` state stamp (Phase 9a) into an earned, evidence-backed, gate-guarded capability. The in-sample optimization engine (`rtb.optimization`), migration 010 (`optimization_results` table), and sole-path-enforcement mechanism (`optimization_gate` + state-machine guard 2.9) are fully implemented, reviewed under full Judgment Day + 4R (1 CRITICAL fixed), and verified as PASS-WITH-NOTES. All 59 tasks complete, suite 1483 passed / 3 deselected / 0 failed, ruff clean. Safety boundaries and OOS anti-overfitting confinement remain structurally intact. This fill closes the 9b-optimization slice.

## Shipped Capabilities

### New Capabilities
1. **in-sample-optimization** — grid generation, ceiling, objective + fail-closed selection, runner determinism, in-sample confinement  
2. **optimization-gate** — sole-path OPTIMIZED lock, evidence-before-UPDATE atomicity, pass counting, migration-010 triggers

### Modified Capabilities
1. **campaign-state-machine** — guard 2.9 unconditionally refuses `transition()` to OPTIMIZED (only `evaluate_optimization_gate()` allowed)
2. **storage-transactions** — migration 010 additive, 001-009 byte-identical golden-hash pinned
3. **research-orchestrator-driver** — `_step_backtested` runs optimizer + gate; `_resolve_effective_params()` fixes stale-params capture-once bug

## Implementation Summary

### PR1: `rtb.optimization` Engine Foundation (~350-420 LOC)
- `errors.py`: typed error hierarchy (OptimizationError, OptimizationGridError, OptimizationPointExecutionError, NoSelectablePointError)
- `config.py`: OptimizationAxis + OptimizationConfig with fail-closed `__post_init__`, MAX_GRID_POINTS=100
- `grid.py`: cross-product generator with ceiling check BEFORE generation, per-axis pre-flight validation, deterministic offset iteration
- `objective.py`: MAR-style `net_profit/max_drawdown` with 4 fail-closed guards (trades, profit, drawdown, non-finite), injectable default
- `runner.py`: `run_optimization()` with required keyword-only `from_date`/`to_date` (structural OOS confinement), per-point cwd isolation, per-point error handling → INCONCLUSIVE
- `models.py`: OptimizationGridPoint, OptimizationResult, build_optimization_result pure aggregation
- Unit + structural-scan tests: grid cross-product arithmetic, ceiling enforcement, bounds/type refusals, objective guards, per-point isolation, determinism, trade-symbol scan

### PR2: Migration 010 + Gate + State-Machine Guard + Driver Wiring (~600-730 LOC)
- **Migration 010 (additive)**: `optimization_results` STRICT table, 4 triggers (no_update/no_delete, insert-origin BACKTESTED/OPTIMIZED guard, one_per_pass REPLACE-guard, evidence-required UPDATE-to-OPTIMIZED); 001-009 golden-hash unchanged
- **optimization_gate.py**: sole OPTIMIZED writer; ownership guard → evidence-guard (regen-grid + recompute-best via trusted objective) → aggregate guard → fresh-snapshot concurrent-pass check → max-passes enforcement → atomic transaction: INSERT evidence BEFORE UPDATE params_json + state → append transition_log
- **machine.py guard 2.9**: refuse `target is OPTIMIZED` unconditionally, before table lookup, same RobustnessGateWriteOnceViolationError family as robustness gates
- **driver.py `_step_backtested`**: replace bare stamp with grid generation → `run_optimization()` + `evaluate_optimization_gate()` (train window only)
- **driver.py `_resolve_effective_params()`**: fresh per-iteration re-read of latest `passed=1` `optimization_results.best_params_json`, fall back to `params_json`; fixes L500 capture-once bug for OOS + downstream steps
- **orchestrator/models.py**: PipelineConfigs gains `optimization: OptimizationConfig`; RETRYABLE += OptimizationPointExecutionError; NONRETRYABLE_INCONCLUSIVE += OptimizationGridError, NoSelectablePointError
- Gate + migration + state-machine + driver tests: ownership/window/pass-limit guards, evidence atomicity + rollback, regen-grid + aggregate-recompute validation, stale-params regression, OOS-leakage prevention, INCONCLUSIVE classification, live E2E test (gated)

### Task Completeness
- **PR1**: 25/25 tasks complete (1.1–1.25)
- **PR2**: 33/33 tasks complete (2.1–2.33)
- **Documentation**: 1/1 task complete (3.1)
- **Total**: 59/59 ✓

## Review Outcome

**Orchestrator**: Full Judgment Day + 4R lens reviews  
**Verdict**: Full suite passed; 1 CRITICAL issue identified → FIXED + re-judge confirmed CLOSED

### CRITICAL Issue Fixed (Judgment Day, Risk lens)
**Issue**: `_reconstruct_base_params()` would crash on fractional parameters (dict-of-dicts, float-valued fields) when attempting float inversion arithmetic.  
**Root Cause**: Gate did not validate that base_params could be losslessly round-tripped through the orchestrator's param-modification pipeline.  
**Fix (Judgment Day FIX-2)**: Removed `_reconstruct_base_params()` entirely. Gate now passes `base_params` verbatim from result to candidate.params_json UPDATE, and `_resolve_effective_params()` reads the same column. No reconstruction, no arithmetic crash — structural closure of the float-inversion gap.

### Residual Findings (Non-blocking, Documented Follow-ups)
1. **Gate-evidence-error classification asymmetry**: only OptimizationEvidenceError classified as NONRETRYABLE_INCONCLUSIVE; AggregateMismatchError remains unclassified (shared across all gates, harmonization deferred)
2. **scores_json non-finite tokens**: custom injected objective may produce non-finite objective scores; selection excludes them as expected, but raw scores persisted as evidence (documented behavior; impacts only custom objectives)
3. **Per-pass migration-trigger gap**: REPLACE-guard on (candidate_id, pass_number) with multiple passes per candidate deferred until multi-pass wiring fully validated in production
4. **Raw IntegrityError vs typed on post-OOS params_json freeze**: raw DB error propagation when freeze attempt encounters integrity violation (deferred, non-critical path)
5. **9b-generation (IDEA → candidate)**: greenfield, product-gated, deferred to later initiative

**4R Coverage**: 
- **review-risk** (security/auth/permissions/data exposure): OOS confinement structural, no trade surface, migration triggers load-bearing ✓
- **review-resilience** (process integration, partial failure recovery): per-point failure handling, gate rollback semantics, retry classification ✓
- **review-readability** (naming, structure, maintainability): clear module hierarchy, deterministic logic, reused patterns from sensitivity ✓
- **review-reliability** (behavior, state, tests, determinism, regressions): full grid determinism test, stale-params regression test, OOS-window-never-touched structural assertion ✓

## Verification Report Summary

**Mode**: hybrid  
**Status**: PASS-WITH-NOTES (0 CRITICAL, 0 WARNING, 5 documented residual follow-ups)

### Task Completeness
- PR1 tasks 1.1–1.25: 25/25 ✓
- PR2 tasks 2.1–2.33: 33/33 ✓
- Docs 3.1: 1/1 ✓
- **Total**: 59/59 ✓

### Spec Conformance (5 Capabilities)
| Capability | Result | Evidence |
|---|---|---|
| in-sample-optimization | PASS | Cross-product via `itertools.product`; ceiling before generation; MAR objective with 4 fail-closed guards; base_params verbatim; required no-default window kwargs; OOS never referenced; NoSelectablePointError → stay BACKTESTED |
| optimization-gate | PASS | Sole OPTIMIZED writer; evidence INSERT before UPDATE inside ONE transaction; regenerate-and-recompute aggregate trust; ownership + window-confinement + fresh-snapshot concurrent-pass + max-passes guards; sanctioned params_json UPDATE (FIX-7) |
| campaign-state-machine (guard 2.9) | PASS | `transition()` refuses OPTIMIZED unconditionally incl. self-loop, before limits/transition; RobustnessGateWriteOnceViolationError |
| storage-transactions (migration 010) | PASS | Additive; 001-009 untouched; 4 triggers (no_update/no_delete, insert-origin, one_per_pass REPLACE-guard, candidates_optimized_requires_passed_result); single-literal RAISE; UNIQUE(candidate_id, pass_number) multi-pass intentional |
| research-orchestrator-driver | PASS | `_step_backtested` runs grid + run_optimization() + gate, bound to train_start/train_end; `_resolve_effective_params()` reads latest_passed fresh each iteration; threaded into every step's params= |

### Safety Boundary + Anti-Overfitting Confinement (Load-Bearing)
- **OOS-leakage structurally impossible**: rtb.optimization never references oos_start_utc/oos_end_utc; required no-default window kwargs; gate window-confinement guard rejects eval_to >= oos_start
- **OPTIMIZED reachable only via gate**: three layers of enforcement (state-machine guard 2.9, gate insert-before-update, DB trigger candidates_optimized_requires_passed_result)
- **No trade surface**: optimizer reaches tester only via injected run_backtest_fn; no subprocess import
- **Structural scans green**: TestOptimizationModuleCoveredByStructuralScan + TestNoTradeCapabilityExists pass (1483 total)
- **No Capability/MODE_CAPABILITIES change**

### Build/Test/Lint Evidence
- **Test Suite**: `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q`  
  Result: **1483 passed, 3 deselected, 0 failed** (28.75s)  
  3 deselected = `@mt5live` + `@real_terminal`-gated live tests (excluded by default, collectible)

- **Lint**: `./.venv/Scripts/python.exe -m ruff check backend/`  
  Result: **All checks passed!**

- **Migration Integrity**:  
  - schema.py HEAD = apply commit `4c301aa`
  - JD doc-only fix `7a51b8b` did not touch schema.py (git-verified)
  - Golden hashes 001-009 byte-identical; 010 golden-hash test pass

## Merged Specifications

Five capabilities defined in `openspec/specs/`:
1. **in-sample-optimization/spec.md** — NEW, full spec with 8 requirements (cross-product grid, ceiling, confinement, objective, zero-selectable handling, backtest failure handling, determinism, no trade surface)
2. **optimization-gate/spec.md** — NEW, full spec with 6 requirements (sole path, atomicity + params write, ownership + window guards, pass-count enforcement, ground-truth recomputation, migration-010 contract)
3. **campaign-state-machine/spec.md** — MODIFIED, merged guard 2.9 (OPTIMIZED now 6th unconditionally-refused target, same RobustnessGateWriteOnceViolationError family; self-loop scenario added)
4. **storage-transactions/spec.md** — MODIFIED, merged migration-010 requirement (additive, 001-009 golden-pinned, RAISE-lint coverage)
5. **research-orchestrator-driver/spec.md** — MODIFIED, merged full gate-chain sequencing (now includes optimization step + effective-params re-read requirement) with scenarios

## Commits Included in Archive

1. **0a23054**: PR1 foundation — rtb.optimization package complete (config/grid/objective/runner/models + unit tests + structural scan)
2. **4c301aa**: PR2 implementation — migration 010 + optimization_gate + machine.py guard 2.9 + driver wiring + stale-params fix
3. **7a51b8b**: Judgment Day FIX-2 — remove `_reconstruct_base_params()`, pass base_params verbatim, classify OptimizationEvidenceError fail-closed; doc-accuracy corrections
4. **78b0b0e**: Final verification — all 1483 tests pass, ruff clean, full spec conformance confirmed

## Rollback Plan

Revert commits in order: `78b0b0e`, `7a51b8b`, `4c301aa`, `0a23054`.  
Migration 010 is additive — pre-010 databases unaffected; reverting restores the bare-stamp edge and removes guard 2.9 together (no torn state).

## Next Phase

Phase 9b-optimization-slice complete. Follow-ups documented above are non-blocking. Ready for Phase 10 or next planned work.
