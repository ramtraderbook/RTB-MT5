# Proposal: Phase 5 (slice 3, FINAL) — Parameter-Sensitivity Robustness Gate

## Intent

`WALK_FORWARD_PASSED -> {SENSITIVITY_PASSED, CANDIDATE_REJECTED}` is the last occupiable-only edge with NO evaluator (`backend/src/rtb/campaign/states.py`) — the same pre-gate state Monte-Carlo and walk-forward were in before their slices. A candidate can survive OOS, MC, and walk-forward yet still be a knife-edge fit: only the exact optimized parameters work. Sensitivity perturbs the optimum across a deterministic grid, re-runs a backtest per point, and checks the neighborhood is a PLATEAU (robust) rather than an ISOLATED PEAK (overfit). This is change 3 of 3; **Phase 5 is declared COMPLETE when this lands.**

## Scope

### In Scope

- New `rtb.sensitivity` package: pure perturbation-grid generator; frozen config with fail-closed validation, including a hard cap on total grid points (mirror `WalkForwardConfig`'s `MAX_N_FOLDS`); result models; runner looping existing `run_backtest()` (`backend/src/rtb/tester/backtest.py`) once per grid point; typed errors. Determinism: deterministic orchestration over N individually-deterministic backtests — same story as walk-forward, no native MT5 optimizer.
- `backend/src/rtb/campaign/sensitivity_gate.py` mirroring post-review `walk_forward_gate.py`: candidate-ownership guard, `conn.in_transaction` fail-loud guard, pure criterion outside transactions, standalone `enforce_campaign_limits()`, then ONE atomic `with transaction(conn):` block writing candidate state + `transition_log` + evidence row together (retry-safe), plus a `_validate_fold_confinement`-style defense-in-depth guard on the grid.
- Configurable, deterministic, pure stability criterion `(grid_results) -> passed` with a documented default targeting the isolated-peak failure mode.
- Migration 006: `sensitivity_results` STRICT table (`UNIQUE(candidate_id)`) + `SensitivityResultRepository`, mirroring migration 005.
- Wire the `SENSITIVITY_PASSED`/`CANDIDATE_REJECTED` transition; public API additions.

### Out of Scope

- Native MT5 optimization sweep (separate optional `tester-optimization` change, gated on a real fixture).
- Real-terminal E2E (built against fakes; behind `@real_terminal`/`mt5live`).
- No new campaign states or edges.

## Capabilities

### New Capabilities

- `parameter-sensitivity-robustness`: perturbation-grid generation, per-point backtest orchestration, stability criterion, result persistence.

### Modified Capabilities

- `campaign-state-machine`: the `SENSITIVITY_PASSED` transition gains a required evaluator; failure rejects. No new states/edges.

## Approach

Mirror `walk_forward_gate.py` structurally; reuse Phase 2 `run_backtest()` per grid point; persist via migration 006 + repository. Safety preserved: OOS write-once lock already trigger-enforced for this edge (migration-002 `candidates_oos_passed_requires_passed_result` covers `SENSITIVITY_PASSED`); no trade/order-mutation symbols (structural scan); research-terminal isolation via unchanged `guard.approve()`/`process.launch()` choke point.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/sensitivity/` | New | Grid generator, config, runner, models, errors |
| `backend/src/rtb/campaign/sensitivity_gate.py` | New | Gate mirroring walk-forward gate |
| `backend/src/rtb/storage/` | Modified (additive) | Migration 006, repository |
| `backend/src/rtb/campaign/states.py` | Unchanged | Edge already exists |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| Grid explosion (cross-product k^d backtests) | High | Fail-closed hard cap on total points; grid shape is a design decision |
| Stability criterion mis-modeled | Med | Configurable per campaign; pure function; review |
| Per-point backtest failure mid-loop | Med | Reuse walk-forward's abort-and-raise-no-mutation rule; transient failure is INCONCLUSIVE, never rejects |
| Non-perturbable params in `params_json` | Med | Fail-closed perturbation-spec validation; design decides declaration |

## Rollback Plan

Revert gate + `rtb.sensitivity` modules; migration 006 is additive/forward-only. Edge returns to un-evaluated occupiable state. No Phase 1-4 or earlier Phase-5 behavior changes.

## Dependencies

- Phase 2 `run_backtest()` — shipped.
- Phase 4 state machine + OOS lock trigger — shipped.
- Phase 5 walk-forward gate pattern (post-review) — shipped.

## Success Criteria

- [ ] Gate reaches `SENSITIVITY_PASSED` only via the atomic single-transaction pattern with a same-campaign `passed=1 oos_results` row (trigger holds).
- [ ] Same params + same config → identical grid, identical per-point results, identical criterion outcome.
- [ ] Total grid points can never exceed the fail-closed cap.
- [ ] Failure routes to `CANDIDATE_REJECTED` with `sensitivity_results.passed=0`; transient tester failure raises without any state mutation.
- [ ] No new MT5 symbols; structural source-scan test stays green.
- [ ] Phase 5 marked COMPLETE in `docs/ROADMAP.md` alignment follow-up.

## Open Proposal Questions (auto mode — flagged for design phase)

1. Perturbable-parameter declaration: candidate stores `params_json` — how are numeric/perturbable params and their step sizes declared (config-declared perturbation spec vs. discovery)? Do NOT silently resolve.
2. Grid shape: one-parameter-at-a-time (OAT) vs. full cross-product — cross-product multiplies backtest count (k^d), a real cost + fail-closed-bound concern.
3. Default stability criterion: dispersion bound on the key metric across the grid, and/or "optimum within X% of grid best" to detect an off-center peak — which metric(s) gate.
4. Per-point failure semantics: confirm reuse of walk-forward's settled abort-and-raise-no-mutation rule.
5. Exact value of the hard grid-point cap and whether it is per-campaign configurable below the ceiling.
