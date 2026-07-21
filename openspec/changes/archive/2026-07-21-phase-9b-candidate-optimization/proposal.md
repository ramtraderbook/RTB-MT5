# Proposal: Phase 9b — Candidate Optimization (System A)

## Intent

`BACKTESTED → OPTIMIZED` is a bare stamp (`driver.py:239-256`, "no optimizer engine; 9b"): no search, no evidence, and `optimization_passes` / `max_optimization_passes` scaffolding nothing writes. Build the in-sample parameter-optimization engine that makes OPTIMIZED an earned, evidence-backed, gate-guarded state — and fix the 9a `driver.py:500` params capture-once bug it would otherwise activate (OOS would validate stale params).

## Scope

### In Scope
- New `rtb.optimization` package: axis declarations (reuse `ParameterPerturbation` shape), a NEW full cross-product grid generator (NOT sensitivity's OAT) with hard ceiling `MAX_GRID_POINTS` (proposed 100) fail-closed BEFORE any backtest; `run_optimization(...)` looping guarded `run_backtest()` over the grid, mirroring `sensitivity/runner.py` (per-point failure = typed INCONCLUSIVE, zero mutation, no native MT5 optimizer).
- **In-sample confinement (highest severity, structural)**: `run_optimization` takes required keyword-only `from_date`/`to_date` with NO defaults; the driver binds them ONLY to `train_start_utc`/`train_end_utc`. The optimizer never receives the OOS window.
- **Injectable objective** (like `oos_criterion`); default risk-adjusted MAR-style: `score = total_net_profit / max_drawdown` over `BacktestMetrics`. Fail-closed guards — a point is NOT selectable if `total_trades < min_trades_per_point`, `total_net_profit <= 0`, `max_drawdown <= 0`, or any metric non-finite (never divide-by-zero, never a spurious "best"). Zero selectable points → optimization fails closed, no transition.
- **Migration 010 (additive; 001-009 byte-identical, golden-hash-pinned)**: `optimization_results` table mirroring `sensitivity_results` (per-row write-once: no UPDATE/DELETE; multiple rows per candidate — one per pass, supporting the `OPTIMIZED → OPTIMIZED` self-loop); triggers: INSERT requires owned candidate in BACKTESTED/OPTIMIZED; candidate UPDATE to OPTIMIZED requires a `passed=1` row (mirrors 002/008).
- **`rtb.campaign.optimization_gate.evaluate_optimization_gate(...)`**: mirrors robustness gates — evidence INSERT before candidate UPDATE, one atomic transaction, ownership/window-confinement guards, increments `optimization_passes` (enforced against `max_optimization_passes`). `machine.transition()` refuses OPTIMIZED unconditionally (guard 2.9) — the gate is the SOLE path. The SAME transaction also updates `candidates.params_json` to the selected best in-sample params — NORMATIVE, not a side-effect (Judgment Day FIX-2): once a candidate is `OPTIMIZED`, its canonical declared parameters ARE the selected best point; downstream OOS/walk-forward/sensitivity gates validate a later result's `base_params` against this SAME column, and `_resolve_effective_params()` (see below) depends on it. The full pass history — including the ORIGINAL pre-optimization params at `pass_number=1`'s own `base_params_json` — remains queryable via `optimization_results`, never lost; the pre-optimization `BACKTESTED`/smoke-test evidence already persisted (`backtests`/`deals` rows) was produced under those original params and is not retroactively rewritten. `params_json` is only DB-frozen (immutable) after the campaign's single OOS look is consumed.
- **Driver**: `_step_backtested` runs grid + optimizer + gate (replacing the stamp). Driver resolves `effective_params` fresh each iteration (latest `passed=1` `optimization_results` best-params, else `params_json`) — fixing the L500 capture-once bug for OOS and all downstream steps.
- **Safety**: guarded choke-point only (`ApprovedTarget` caller-minted, forwarded), no `subprocess`, no trade surface; `TestOptimizationModuleCoveredByStructuralScan`; FAKE-based tests + `mt5live`-gated path; deterministic (full grid, no randomness, injected `now_fn`).

### Out of Scope
- **9b-generation (IDEA → candidate)** — greenfield, product-direction-gated; explicitly DEFERRED.
- Coarse-to-fine/random search; native MT5 optimizer; mutating candidate rows.

## Capabilities

### New Capabilities
- `in-sample-optimization`: grid generation, ceiling, objective + fail-closed selection, runner determinism, in-sample confinement.
- `optimization-gate`: sole-path OPTIMIZED lock, evidence-before-UPDATE atomicity, pass counting, migration-010 triggers.

### Modified Capabilities
- `campaign-state-machine`: `transition()` refuses OPTIMIZED (guard 2.9).
- `research-orchestrator-driver`: `_step_backtested` runs the optimizer; effective-params re-read replaces capture-once.
- `storage-transactions`: migration 010 additive; 001-009 golden-hash unchanged.

## Approach

Mirror proven patterns end-to-end: sensitivity's config/grid/runner shape (joint grid instead of OAT), robustness-gate atomicity, migration 002/008 trigger discipline. Two stacked PRs:
- **PR1**: `rtb.optimization` (config/axes, cross-product grid + ceiling, objective + guards, runner) against fakes + structural-scan test.
- **PR2**: migration 010 + repository + `evaluate_optimization_gate` + `transition()` guard 2.9 + driver wiring + effective-params fix + gated live test.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/optimization/` | New | config, grid, objective, runner, errors |
| `backend/src/rtb/campaign/optimization_gate.py` | New | sole sanctioned OPTIMIZED writer |
| `backend/src/rtb/campaign/machine.py` | Modified | guard 2.9 refusal |
| `backend/src/rtb/storage/schema.py` | Modified | migration 010 (additive) |
| `backend/src/rtb/orchestrator/driver.py` | Modified | `_step_backtested` + effective-params re-read |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| OOS-window leakage | Low (structural) | required no-default window kwargs; driver binds train window only; tests assert |
| Migration 010 breaks golden hashes | Low | additive-only; golden-hash test pins 001-009 |
| Driver stale-params regression | Med | effective-params re-read + explicit regression test |
| Combinatorial blowup | Med | ceiling checked from axis formula before generation |

## Rollback Plan

Revert PR2 then PR1. Migration 010 is additive — pre-010 databases unaffected; reverting restores the bare-stamp edge and removes guard 2.9 together (no torn state).

## Dependencies

- Phase 9a driver (merged); migrations 001-009 frozen.

## Success Criteria

- [ ] OPTIMIZED unreachable via `transition()`; only `evaluate_optimization_gate` writes it, evidence-first, atomically.
- [ ] Optimizer runs exclusively on the train window; OOS window unreferenced in `rtb.optimization`.
- [ ] Default objective never divides by zero and never selects an unguarded point; zero-selectable → fail-closed.
- [ ] OOS and downstream steps consume optimized effective params (stale-params regression test passes).
- [ ] `optimization_passes` counted and limit-enforced; structural scan covers the new package; full suite green.

## Proposal question round

Decisions above are user/orchestrator-confirmed and not re-opened. Residual assumptions for review at spec/design: (1) optimization `MAX_GRID_POINTS = 100` (vs sensitivity's 50); (2) `min_trades_per_point` default 10 (mirrors sensitivity); (3) zero-selectable-points outcome leaves the candidate in BACKTESTED (retryable) rather than auto-rejecting.
