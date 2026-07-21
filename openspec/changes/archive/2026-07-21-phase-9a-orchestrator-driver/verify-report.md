# Verification Report — phase-9a-orchestrator-driver

**Change**: phase-9a-orchestrator-driver (SAFETY-CRITICAL)
**Mode**: hybrid (Engram + OpenSpec) · Standard verify (strict_tdd disabled)
**Verdict**: PASS
**Status**: done

## Executive summary
Independent requirements/runtime verification of the System-A single-candidate
research-factory driver. All 41 tasks `[x]`; all 6 spec requirements / 7 scenarios
backed by passing runtime tests; safety boundary genuine and green; the whole
change is provably non-invasive (zero engine/gate/schema/Capability edits).
0 CRITICAL, 0 WARNING, 0 new SUGGESTION. Ready for archive.

## Build / Test / Lint evidence
| Command | Result |
|---|---|
| `python -m pytest --ignore=backend/tests/test_mcp_server.py -q` | **1389 passed, 2 deselected** in 27.92s (exit 0) |
| `python -m ruff check backend/` | **All checks passed!** (exit 0) |
| Orchestrator + permissions subset (`-rs`) | 72 passed, 1 deselected |
| `test_orchestrator_live_e2e.py` alone | 1 deselected (gated by `@pytest.mark.real_terminal`) |
| `-m "real_terminal or mt5live"` collect | 3 selected / 1409 deselected — both markers excluded by default `addopts` |

The 2 default-run deselections are exactly the `mt5live` and `real_terminal`
gated tests; no live terminal is required for the default suite.

## Task completeness
All 41 tasks (Phases 1-8) marked `[x]`, consistent with both JD fix rounds.
Two deviations are documented in the task checkboxes themselves and remain
acceptable (see Residual follow-ups).

## Spec conformance (research-orchestrator-driver)
| Requirement | Evidence | Status |
|---|---|---|
| Full Gate-Chain Sequencing | `driver.py` dispatch loop L510-668 drives SMOKE_TEST_PASSED→…→MONTE_CARLO_PASSED via the exact sanctioned writers/gates; integration full-happy-path test reaches APPROVED | PASS |
| Input-Binding — real persisted inputs | `_step_optimized` threads `ingest.backtest_id` into `record_oos_result`; `_step_sensitivity_passed` reads real deals via `DealRepository.list_for_backtest(oos.backtest_id)` → `extract_pnl_series` → MC. Integration test asserts `oos.backtest_id == mc.backtest_id == outcome.oos_backtest_id` (non-null), `oos.backtest_id != is_backtest.id` (discriminating), and byte-identical MC `to_json()` recomputed from real deals | PASS — follow-up (b) CLOSED |
| Failure Model (gate FAIL vs exec error) | `_run_with_retry` 3-way classification; gate-FAIL→REJECTED_BY_GATE no override; exhausted RETRYABLE→INCONCLUSIVE, prior state unchanged, never CANDIDATE_REJECTED; NONRETRYABLE→immediate INCONCLUSIVE; unclassified propagates. Covered by driver + integration retry/reject tests | PASS |
| Resume-on-Restart Idempotent | Fresh `CandidateRepository.get()` per iteration; fresh `oos_repo.get()` populates `oos_backtest_id` on resumed entry (JD FIX-1). Integration resume test proves re-ingest `created=False`, same `backtest_id`, OOS not re-run | PASS |
| Safety Invariant — guarded entry only | `TestOrchestratorModuleCoveredByStructuralScan` (5 genuine tests) + `TestNoTradeCapabilityExists`, all green — see below | PASS |
| Deterministic | Injected `now_fn` (no wall clock), `derive_seed` sha256, pure criteria, idempotent ingest. Determinism test + fresh-usage recompute never persisted | PASS |
| Tested against fakes; live gated | Full logic on fake-tester DI in default pytest; live E2E behind `@pytest.mark.real_terminal`, excluded via addopts | PASS |

## Safety boundary (load-bearing)
- Structural scan class genuine + green: (a) orchestrator files ⊆ scanned set;
  (b) no `_FORBIDDEN_MT5_PATTERNS` under `rtb/orchestrator/`; (c) no
  Capability/MODE_CAPABILITIES diff after import; (d) no `subprocess` import;
  (e) no direct `rtb.tester.process` import (guarded-entry-point-only).
- Driver spawns ONLY via `run_backtest`/`run_walk_forward`/`run_sensitivity`
  with a caller-minted `ApprovedTarget`; never mints one, never `subprocess`,
  no trade surface, never a foreign/`audit_readonly` terminal, no image-name kill.
- `TestNoTradeCapabilityExists` green. No Capability/MODE_CAPABILITIES/schema/
  migration/golden-hash change.

## Non-invasiveness (whole change, all 4 commits 1f7c15a→8c4b2b3)
`git diff --stat 49d5d8d..HEAD`: 9 files, 2774 insertions(+), 6 deletions(-):
only `rtb/orchestrator/{__init__,driver,errors,models}.py`, the 3 new
`test_orchestrator_*.py`, additive `test_permissions.py` (+86), and
`docs/ROADMAP.md`. ZERO engine/gate/schema/migration/Capability file touched.

## Residual follow-ups (documented — non-blocking)
- Task 5.1 deviation: integration uses TesterDeps-level fake seam (not
  ProcessRunner-level HTML parsing) — the checked-in `real_backtest_report.htm`
  (-5.06/1 trade) fails downstream min-trades/profitability if reused; real
  `run_walk_forward`/`run_sensitivity`/`run_monte_carlo` still exercised. Accepted.
- Line-count risk: ~2774 changed lines vs ~650-750 forecast — driven by this
  codebase's per-module documentation convention; SAFETY-CRITICAL already
  mandated full JD+4R regardless of size. Disclosed, not scope creep.
- Out of scope (deferred by design): 9b candidate generation/optimization;
  9c unattended job/queue; walk-forward/sensitivity `backtest_id` junction
  table (migration 010); live E2E gated/unexecuted in this environment.
- Pre-existing: CLAUDE.md Python-3.14 doc mismatch — predates this change, untouched.

## Prior review lineage (context — not re-flagged)
Cleared full Judgment Day + 4R (risk lens zero findings, SAFETY BOUNDARY CLEAN).
Round 1: 1 CRITICAL (resumed `oos_backtest_id`=None) + 8 WARNING/cheap fixed.
Round 2: doc+test hygiene only (driver.py unchanged). Focused re-judge confirmed
all CLOSED, no new CRITICAL/WARNING, fresh-usage recompute never persisted.

## Verdict
**PASS** — 0 CRITICAL / 0 WARNING / 0 new SUGGESTION. Next: sdd-archive.
