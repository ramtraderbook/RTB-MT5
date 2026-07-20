# Proposal: Gate Aggregate-Trust Hardening

## Intent

All three robustness gates decide PASS by reading AGGREGATE scalars off the caller-supplied result object instead of recomputing them from the raw per-unit results the object also carries: `montecarlo_gate.py` (`dd_p90`, `risk_of_ruin`), `walk_forward_gate.py` (`profitable_fold_fraction`, `total_net_profit`, `max_fold_profit_share`), `sensitivity_gate.py` (`baseline_net_profit`, `robust_point_fraction`). A structurally honest result (passes evidence-binding/confinement guards) with fabricated aggregates could drive a PASS. Honest threat model: the gates are called only from their own tests today — no production System-A orchestrator exists (Phase 6/7 undesigned) — so this path is not reachable by any real caller now. This is (a) defense-in-depth for the anti-overfitting integrity chain, and (b) done now because it is cheapest: MC's gate-signature change has zero production callers to migrate.

## Scope

### In Scope

- Recompute-and-verify-then-reject-on-mismatch, applied uniformly to all three gates, following the existing fail-closed pure-guard idiom (`_validate_fold_confinement`, `_validate_sensitivity_evidence`): raise typed `CampaignError` subtype(s), never auto-correct, run BEFORE the transaction.
- Walk-forward: recompute via existing pure `build_walk_forward_result(result.fold_windows, result.fold_results)`; reject if `!=` supplied result (frozen-dataclass equality). No formula reimplementation.
- Sensitivity: recompute via `build_sensitivity_result(...)` with a TRUSTED `max_neighbor_profit_degradation` threaded from `SensitivityConfig` — never from self-reported `result.neighbor_degradation_threshold` (currently unvalidated; attacker sets 1.0 to inflate `robust_point_fraction` — incidentally closed here).
- Monte-Carlo: raw simulation matrix is not persisted, so the gate gains `series: PnLSeries` + `config: MonteCarloConfig` and re-runs `run_monte_carlo(series, config)` for ground truth. Doubles MC engine cost per gate call — acceptable: gating runs once per candidate, not hot-path.
- New typed error(s) under `CampaignError`; gate tests with mismatch-rejection cases mirroring existing `_validate_*` test patterns.

### Out of Scope

- No persistence/schema/migration change (passing guard proves `result.*` equals recomputed ground truth; evidence rows unchanged).
- No new campaign states/edges; existing evidence-binding/confinement guards' behavior untouched (only ADDING the aggregate check).
- Real-terminal E2E stays fake-tested/gated.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `monte-carlo-robustness`: gate requires recomputed-ground-truth verification; signature gains `series` + `config`.
- `walk-forward-robustness`: gate rejects on builder-recompute mismatch.
- `parameter-sensitivity-robustness`: gate rejects on recompute mismatch; trusted threshold threaded from config.

## Approach

One pure `_validate_*_aggregates`-style consistency guard per gate, reusing existing builders (WF/sensitivity) or re-running the engine (MC), placed alongside the sibling guards before any mutation.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/campaign/walk_forward_gate.py` | Modified | Aggregate consistency guard |
| `backend/src/rtb/campaign/sensitivity_gate.py` | Modified | Guard + trusted-threshold parameter |
| `backend/src/rtb/campaign/montecarlo_gate.py` | Modified | Guard + `series`/`config` parameters |
| `backend/src/rtb/campaign/errors.py` | Modified | New typed error(s) |
| `backend/tests/` | Modified | Mismatch-rejection tests |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| MC recompute cost doubles per gate call | High (certain) | Accepted: once-per-candidate, last gate before APPROVED_FOR_DEMO |
| Float compare of recomputed vs stored aggregates | Low | Deterministic recompute should be byte-identical; design must argue exactness or pick tolerance |
| MC signature change churn | Low | Zero production callers today |

## Rollback Plan

Revert the guard functions, error types, and signature additions; no schema/state changes to unwind. Gates return to prior behavior.

## Dependencies

- Phase 5 gates + pure builders (`build_walk_forward_result`, `build_sensitivity_result`, `run_monte_carlo`) — shipped.

## Success Criteria

- [ ] Each gate rejects (typed error, no state mutation) when any aggregate differs from the recomputed ground truth.
- [ ] Honest results built by the existing builders pass unchanged; persisted evidence rows identical to before.
- [ ] Sensitivity criterion never trusts `result.neighbor_degradation_threshold`.
- [ ] OOS write-once lock, single-transaction atomicity, ownership + confinement guards unchanged; structural MT5 source-scan stays green.

## Open Proposal Questions (auto mode — flagged for design phase)

1. MC gate shape: verify-then-reject vs recompute-and-use, and the exact new signature (does the gate own calling `run_monte_carlo`, or verify a caller-supplied result against caller-supplied `series`/`config`)?
2. Sensitivity: pass the raw trusted float vs the whole `SensitivityConfig` (mirror the existing `criterion` / `sensitivity_criterion_from_config` split)?
3. One shared `AggregateMismatchError` vs three per-gate errors?
4. Equality: is exact `==` safe (deterministic recompute → byte-identical) or is a tolerance needed? Argue exactness; do not silently pick a tolerance.
