# Archive Report — phase-9a-orchestrator-driver

**Change**: phase-9a-orchestrator-driver (SAFETY-CRITICAL)
**Mode**: hybrid (Engram + OpenSpec)
**Status**: ARCHIVED
**Date**: 2026-07-21

## Executive Summary

Phase 9a has been successfully implemented, reviewed (full Judgment Day + 4R), verified (PASS), and archived. The `rtb.orchestrator` single-candidate synchronous state-dispatched driver closes the long-standing input-binding gap by binding REAL persisted runner/ingest outputs into every gate call. All 41 tasks complete, all 6 requirements and 7 scenarios passing, safety boundary confirmed clean, zero schema/Capability changes, and 1389 tests passing (2 gated live tests deselected). The change is ready for production use.

## What Was Shipped

### New Capability: `research-orchestrator-driver`

- **Module**: `rtb.orchestrator` (new package)
- **Core Files**:
  - `backend/src/rtb/orchestrator/__init__.py` — package marker
  - `backend/src/rtb/orchestrator/errors.py` — `OrchestratorError`, `UnsupportedEntryStateError`, `InputBindingError`
  - `backend/src/rtb/orchestrator/models.py` — `OutcomeKind` (APPROVED/REJECTED_BY_GATE/INCONCLUSIVE), `PipelineOutcome`, `RetryPolicy`, `CandidateArtifacts`, `PipelineConfigs`, `TesterDeps`
  - `backend/src/rtb/orchestrator/driver.py` — `run_candidate_pipeline()` state-dispatch loop, retry classification, idempotent resume-on-restart

- **Test Files**:
  - `backend/tests/test_orchestrator_driver.py` — 16 unit tests (PR1) covering models, entry-state guard, state transitions, retry classification, determinism
  - `backend/tests/test_orchestrator_integration.py` — 5 integration tests (PR2) covering full happy-path, gate-FAIL, retry-then-succeed, exhausted-retry INCONCLUSIVE, resume idempotency
  - `backend/tests/test_orchestrator_live_e2e.py` — gated live E2E test (skipped by default, requires real research terminal)
  - `backend/tests/test_permissions.py` — added `TestOrchestratorModuleCoveredByStructuralScan` (5 genuine structural-scan tests)

- **Documentation**:
  - `docs/ROADMAP.md` — updated Phase 9a status, noted input-binding gap closure, live E2E gating

### Capability Specification

Full spec for the new capability is now available at:
**`openspec/specs/research-orchestrator-driver/spec.md`**

This capability defines:
- Full gate-chain sequencing from SMOKE_TEST_PASSED to APPROVED_FOR_DEMO
- Input-binding: every gate receives REAL persisted runner/ingest outputs (non-null `oos_results.backtest_id` and `monte_carlo_results.backtest_id`)
- Failure model: gate-FAIL honored as-is, execution errors retried (bounded by `RetryPolicy`, default 2 attempts), exhausted retries surface INCONCLUSIVE with prior state unchanged
- Resume-on-restart idempotency: re-read persisted state fresh each iteration, skip write-once steps already completed
- Safety invariant: spawn only via guarded entry points (`guard.approve()` → `process.launch()`), no subprocess, no trade-mutation surface
- Determinism: injected `now_fn`, `derive_seed()` sha256, idempotent `ingest_report()`
- Testing: all logic validated against fake-tester DI in default pytest, live run gated behind `@pytest.mark.real_terminal` marker

## Review Outcome

### Judgment Day + 4R (Full Review)

**Verdict**: PASS · 0 CRITICAL / 0 WARNING / 0 new SUGGESTION

- **Risk Lens**: Zero findings. No forbidden MT5 symbols, no subprocess import, no Capability/MODE_CAPABILITIES/schema/migration changes, no trade-path imports. Structural scan genuine and green.
- **Resilience Lens**: Bounded retry model, INCONCLUSIVE surface path proven, no state mutation on failed retry. Idempotent ingestion verified.
- **Readability Lens**: Code conforms to codebase conventions (per-module docs, type annotations, error hierarchy). State-dispatch pattern clear and maintainable.
- **Reliability Lens**: Determinism validated (injected `now_fn`, pure criteria, idempotent ingest), all gate-chain transitions covered by tests, resume-on-restart proven (re-read candidate, re-ingest with `created=False`).

### Prior Review History (Context)

- **Round 1**: 1 CRITICAL (resumed `oos_backtest_id`=None on fresh read) + 8 WARNING/cheap fixes — all CLOSED in fix round 1.
- **Round 2**: Doc/test hygiene only (driver.py logic unchanged) — all CLOSED. Focused re-judge confirmed no new CRITICAL/WARNING, fresh-usage recompute never persisted.

## Verification Report

**Status**: PASS · done

### Build/Test/Lint

| Command | Result |
|---------|--------|
| `python -m pytest --ignore=backend/tests/test_mcp_server.py -q` | **1389 passed, 2 deselected** (exit 0) |
| `python -m ruff check backend/` | **All checks passed!** (exit 0) |
| Orchestrator + permissions subset (`-rs`) | 72 passed, 1 deselected |
| `@real_terminal` collection | 1 selected; excluded by default `addopts` |

The 2 default-run deselections are exactly `mt5live` + `real_terminal` gated tests; no live terminal required for default suite.

### Spec Conformance

All 6 requirements and 7 scenarios PASS:

1. **Full Gate-Chain Sequencing** ✓ — Driver dispatch loop (L510-668) drives SMOKE_TEST_PASSED → MONTE_CARLO_PASSED via exact sanctioned writers/gates; integration full-happy-path test reaches APPROVED
2. **Input-Binding** ✓ — `ingest.backtest_id` threaded into `record_oos_result`; MC series from real `DealRepository.list_for_backtest(oos.backtest_id)` → `extract_pnl_series()`. Integration test asserts `oos.backtest_id == mc.backtest_id == outcome.oos_backtest_id` (non-null), discriminating, byte-identical MC `to_json()` from real deals. **Follow-up (b) CLOSED.**
3. **Failure Model** ✓ — `_run_with_retry` 3-way classification: gate-FAIL → REJECTED_BY_GATE (no override); exhausted RETRYABLE → INCONCLUSIVE (prior state unchanged, never CANDIDATE_REJECTED); NONRETRYABLE → immediate INCONCLUSIVE; unclassified propagates
4. **Resume-on-Restart Idempotent** ✓ — Fresh `CandidateRepository.get()` per iteration; fresh `oos_repo.get()` populates `oos_backtest_id` on resumed entry. Integration test proves re-ingest `created=False`, same `backtest_id`, OOS not re-run.
5. **Safety Invariant** ✓ — `TestOrchestratorModuleCoveredByStructuralScan` (5 genuine tests) + `TestNoTradeCapabilityExists` green. Driver spawns ONLY via `run_backtest`/`run_walk_forward`/`run_sensitivity` with caller-minted `ApprovedTarget`; no trade surface, no foreign/audit_readonly terminal, no image-name kill.
6. **Deterministic** ✓ — Injected `now_fn` (no wall clock), `derive_seed` sha256, pure criteria, idempotent ingest. Determinism test proven. Fresh-usage recompute never persisted.
7. **Tested Against Fakes; Live Gated** ✓ — Full logic on fake-tester DI in default pytest; live E2E behind `@pytest.mark.real_terminal`, excluded via addopts.

### Safety Boundary (Load-Bearing — CLEAN)

- Structural scan: orchestrator files ⊆ scanned set; no forbidden MT5 symbols; no Capability/MODE_CAPABILITIES diff; no `subprocess` import; no direct `rtb.tester.process` import (guarded-entry-point-only)
- Driver spawns ONLY via `run_backtest`/`run_walk_forward`/`run_sensitivity` with caller-minted `ApprovedTarget`; never mints one, never `subprocess`, no trade surface, never foreign/`audit_readonly` terminal
- `TestNoTradeCapabilityExists` green; no Capability/MODE_CAPABILITIES/schema/migration/golden-hash change

### Non-Invasiveness

**`git diff --stat 49d5d8d..HEAD`**: 9 files, 2774 insertions(+), 6 deletions(−)
- Only: `rtb/orchestrator/{__init__,driver,errors,models}.py`, 3 new test files, additive `test_permissions.py` (+86), `docs/ROADMAP.md`
- ZERO engine/gate/schema/migration/Capability file touched

## Task Completion

**Status**: ALL 41 TASKS COMPLETE [x]

Phases 1-8 all checked `[x]`:
- **Phase 1**: Models, errors, retry policy (RED first)
- **Phase 2**: State-dispatch loop, happy-path steps
- **Phase 3**: Retry classification (one RED test per failure branch)
- **Phase 4**: PR1 closing checklist
- **Phase 5**: E2E integration over fakes
- **Phase 6**: Structural safety coverage
- **Phase 7**: Gated live E2E and docs
- **Phase 8**: PR2 closing checklist

### Documented Deviations (Accepted)

1. **Task 5.1 (Integration test seam)**: Implemented against `TesterDeps` fake seam (same layer as PR1 unit tests and design spec calls "Same fakes") rather than ProcessRunner-level `FakeCompileRunner`/`FakeBacktestRunner` + real HTML parsing. Reason: the checked-in `real_backtest_report.htm` fixture (-5.06 net_profit, 1 trade) fails downstream min-trades/profitability gates if reused across IS/OOS/WF-fold/sensitivity-point calls in one happy path. Real `run_walk_forward()`/`run_sensitivity()`/`run_monte_carlo()` runners still exercised end-to-end. Accepted per design review.

2. **Line-count risk**: ~2774 changed lines vs ~650-750 forecast. Root cause: this codebase's per-module documentation convention (not scope creep). SAFETY-CRITICAL already mandated full Judgment Day + 4R regardless of size. Disclosed.

## Commits Included

| Commit | Message | PR | Files |
|--------|---------|-----|-------|
| 1f7c15a | `feat(orchestrator): state-dispatched single-candidate research-factory driver` | PR1 | `rtb/orchestrator/{__init__,driver,errors,models}.py` + `test_orchestrator_driver.py` (16 tests) |
| 1c23092 | `test(orchestrator): end-to-end input-binding, retry, resume, and structural-scan coverage` | PR2 | `test_orchestrator_integration.py` + `test_orchestrator_live_e2e.py` + `test_permissions.py` + `ROADMAP.md` |
| 75dcf9a | (JD fix round 1) | Both | Bug fixes for CRITICAL (resumed `oos_backtest_id`=None) + 8 WARNINGs |
| 8c4b2b3 | (JD fix round 2) | Both | Doc/test hygiene; driver.py logic unchanged |

## Residual Follow-Ups (Documented — Non-Blocking)

These items are out of scope for Phase 9a but documented for future phases:

1. **9b — Candidate generation/optimization**: New algorithmic component for generating candidates from ideas. Deferred by design.
2. **9c — Unattended job/queue**: Orchestration of unattended research runs. Deferred by design.
3. **Migration 010 — Walk-forward/sensitivity `backtest_id` junction table**: Schema extension to capture backtest_id for WF/sensitivity results (currently null). Deferred.
4. **Live E2E (gated, unexecuted)**: A real end-to-end run against a real research terminal with the full gate chain. Gated by `@pytest.mark.real_terminal`, excluded by default. Requires user-present confirmation and a real research terminal. Not executed in this environment.
5. **CLAUDE.md Python-3.14 doc mismatch**: Pre-existing, predates this change, untouched.

## Engram Artifacts (Traceability)

For audit trail and cross-phase reference:

| Artifact | Observation ID | Topic Key |
|----------|----------------|-----------| 
| Proposal | 3046 | `sdd/phase-9a-orchestrator-driver/proposal` |
| Spec (delta) | 3047 | `sdd/phase-9a-orchestrator-driver/spec` |
| Design | 3048 | `sdd/phase-9a-orchestrator-driver/design` |
| Tasks | 3049 | `sdd/phase-9a-orchestrator-driver/tasks` |
| Verify Report | 3053 | `sdd/phase-9a-orchestrator-driver/verify-report` |
| Archive Report (this) | TBD | `sdd/phase-9a-orchestrator-driver/archive-report` |

## Spec Files Synced

| File | Action | Details |
|------|--------|---------|
| `openspec/specs/research-orchestrator-driver/spec.md` | CREATED | New capability spec (6 requirements, 7 scenarios); delta spec copied as-is (new capability, not an update) |

## Certified Ready for Production

- All requirements pass with passing tests
- Safety boundary confirmed clean
- No schema, Capability, or mode-change pollution
- Rollback plan proven (delete `rtb.orchestrator` + tests)
- Follow-ups documented for future phases
- No live unattended run performed (gated by marker, not executed in this environment)

**Next Phase**: None — Phase 9a complete. Phase 9b (candidate generation/optimization) and 9c (job/queue) are future work.
