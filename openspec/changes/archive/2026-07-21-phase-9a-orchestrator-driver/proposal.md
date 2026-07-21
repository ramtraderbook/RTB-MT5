# Proposal: Phase 9a — Single-Candidate Orchestrator Driver (input-binding)

## Intent

The IDEA → APPROVED_FOR_DEMO chain is driven only by `backend/tests/test_campaign_integration.py`, which fabricates self-consistent gate evidence. Gates prove internal consistency of whatever they receive — a fabricated triple still passes. Ship `rtb.orchestrator`: a synchronous single-candidate driver that feeds every gate the candidate's REAL stored inputs, closing the input-binding gap the ROADMAP flags.

## Scope

### In Scope

- New `rtb.orchestrator` package. Public API: `run_candidate_pipeline(conn, approved, candidate, …, deps, configs, retry_policy) -> PipelineOutcome` where outcome is `APPROVED | REJECTED_BY_GATE | INCONCLUSIVE`.
- Sequence: (in-sample backtest →) `ingest_report()` → OOS backtest → `ingest_report()` → `record_oos_result(backtest_id=…)` → real `run_walk_forward()` → walk-forward gate → real `run_sensitivity()` → sensitivity gate → `extract_pnl_series()` from the ingested OOS deals → `run_monte_carlo()` → `evaluate_monte_carlo_gate(backtest_id=…)` → `freeze_approved_package()`.
- Input-binding: every gate input comes from real runner results or real ingested deals — never fabricated.
- `backtest_id` threaded through the existing nullable `oos_results`/`monte_carlo_results` columns; wires `ingest_report()` (never called from `rtb.campaign` today). No migration.
- Failure model: gate FAIL → the gate's own abort-and-record rejection stands. Execution errors (`FoldExecutionError`, `GridPointExecutionError`, tester failures) → bounded auto-retry (orchestrator-owned `RetryPolicy`, default 2 attempts); if still failing → `INCONCLUSIVE`, candidate left in prior persisted state (never `CANDIDATE_REJECTED`). Resume-on-restart re-reads persisted `state`; write-once steps never re-done.
- Tests against existing fake-tester DI; `TestOrchestratorModuleCoveredByStructuralScan` (audit/api/portfolio precedent); live E2E test gated behind a real-terminal marker (mirrors `mt5live`).

### Out of Scope

- 9b candidate generation/optimization; 9c unattended job/queue; walk-forward/sensitivity `backtest_id` junction table (migration 010); any schema, `Capability`, or `MODE_CAPABILITIES` change; a live run in this environment; new dependencies.

## Capabilities

### New Capabilities
- `research-orchestrator-driver`: synchronous single-candidate pipeline driver, input-binding guarantees, backtest_id threading, failure/retry model, structural-scan coverage.

### Modified Capabilities
- None — the driver composes existing capabilities without changing their requirements.

## Approach

Pure composition of existing sanctioned entry points; spawns only via `guard.approve()` → `process.launch()` (through `run_backtest`/`run_research_pipeline`); never `subprocess`, never a foreign/`audit_readonly` terminal, never image-name kill. Determinism from `derive_seed()`, idempotent `ingest_report()`, and write-once gates. Honest claim: logic fully built and tested against fakes; live unattended run is gated, not performed here.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/orchestrator/` | New | Driver, outcome, retry policy |
| `backend/tests/test_orchestrator_*.py` | New | Unit + integration (fakes), structural scan, gated live E2E |
| `docs/ROADMAP.md` | Modified | Phase 9a status |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| Input-binding gap relocates into driver | Med | Tests assert non-null `backtest_id`, gate inputs traced to runner/ingest outputs |
| Safety-boundary violation via new spawn path | Low | Whole-tree structural scans + explicit coverage test |
| Retry masks persistent misconfiguration | Low | Bounded attempts, INCONCLUSIVE surfaced, no state mutation |
| Live behavior unverified here | High | Honest gating; user-present first live run |

## Rollback Plan

Delete `rtb.orchestrator` + its tests. No schema change, no existing production module modified — revert is a clean package removal.

## Dependencies

None new. Requires an already-generated candidate (compiled `.ex5` + params supplied externally, as the integration test does).

## Success Criteria

- [ ] Driver takes a fake-tester candidate to `APPROVED_FOR_DEMO` with zero fabricated gate inputs.
- [ ] `oos_results.backtest_id` and `monte_carlo_results.backtest_id` are non-null on the driver path.
- [ ] Execution error → `INCONCLUSIVE`, state unchanged; re-run resumes from persisted state.
- [ ] Structural scans provably cover `rtb.orchestrator`; default `pytest` passes with no live terminal.

## PR Breakdown (auto-chain, 400-line budget)

1. **PR1**: `rtb.orchestrator` core (driver + `PipelineOutcome` + `RetryPolicy`) + unit tests against fakes.
2. **PR2** (stacked): end-to-end integration test (real runners over fake tester, backtest_id + resume/INCONCLUSIVE assertions), structural-scan test, gated live E2E, ROADMAP update.
