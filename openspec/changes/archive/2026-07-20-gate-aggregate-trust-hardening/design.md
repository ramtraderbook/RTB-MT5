# Design: Gate Aggregate-Trust Hardening

## Technical Approach

One new pure `_validate_*_aggregates` guard per gate, in the existing "step 0.5" defense-in-depth slot (after ownership + existing evidence guards, before the `conn.in_transaction` fail-loud check, before `enforce_campaign_limits()` and the atomic block): recompute the ground-truth result from the per-unit data already in hand — WF/sensitivity via the existing pure builders, MC by re-running the seeded engine — and reject with a typed `CampaignError` on ANY inequality. No mutation, no DB access, never auto-correct. Success path (persistence, criterion, transitions) is byte-for-byte unchanged.

## Architecture Decisions

| # | Decision | Choice | Rejected | Rationale |
|---|---|---|---|---|
| 1 | MC gate shape | VERIFY-THEN-REJECT: gate gains keyword-only `series: PnLSeries` + `config: MonteCarloConfig`; guard runs `fresh = run_monte_carlo(series, config)` and raises on `fresh != result` | Recompute-and-use (silently gate on the fresh result) | An upstream disagreement must fail LOUD, uniform with WF/sensitivity; recompute-and-use would silently persist a result the caller never saw. **Seed reproduction — resolved, no blocker**: the seed lives on `config.seed` (the engine hard-requires non-`None`; the honest path resolved it via `derive_seed(campaign_id, candidate_id)` or explicitly). The gate re-runs with the caller-supplied config → identical PCG64 stream → byte-identical result. The gate must NOT call `derive_seed()` itself: the seed is config-overridable by design, and re-derivation would false-reject legitimate explicit-seed runs. A forged `result.seed` differing from `config.seed` mismatches on the `seed` field → rejected. `config.seed is None` → engine `ValueError`, laundered to the typed error (never leaks). |
| 2 | Sensitivity trusted threshold | Keyword-only raw float `max_neighbor_profit_degradation: float = DEFAULT_MAX_NEIGHBOR_PROFIT_DEGRADATION`; guard validates `(0, 1]` fail-closed, then recomputes `build_sensitivity_result(result.base_params, result.grid_points, result.point_results, max_neighbor_profit_degradation=<trusted>)` — NEVER `result.neighbor_degradation_threshold` | Whole `SensitivityConfig` | Minimal trust boundary: the gate reads exactly one config field; taking the whole config couples it to perturbation-spec/cap fields it never consumes. Mirrors `sensitivity_criterion(min_robust_fraction)` taking the raw float (callers with a config pass `config.max_neighbor_profit_degradation`); default single-sources the same named constant as config/criterion (no literal drift). Because the recomputed `neighbor_degradation_threshold` IS the trusted value, the equality check simultaneously closes the forged-threshold gap. |
| 3 | Error type | ONE shared `AggregateMismatchError(CampaignError)` in `errors.py`; message names the gate + the first mismatching field (declared-field order) + both values | Three per-gate errors | The per-gate convention (`FoldConfinementError`, `SensitivityEvidenceError`) exists because each encodes a DISTINCT invariant; here the invariant is one concept across three gates ("self-reported aggregates ≠ recomputed ground truth"), only the recompute mechanism differs. One type, message-parameterized by gate, is simpler for callers catching `CampaignError`. Type-laundering rule applies: builder/engine errors (`FoldWindowError`, `GridSpecError`, `ValueError`) re-raise as `AggregateMismatchError`. |
| 4 | Comparison | Exact frozen-dataclass `==` (`fresh != result` → reject), NO tolerance | Float tolerance | WF/sensitivity recompute is the SAME pure Python arithmetic over the SAME floats in the SAME order → bit-identical; MC re-run is the same seeded PCG64 stream + pinned `method="linear"` percentiles → byte-identical within the pinned numpy (golden fixture already guards version drift). No non-deterministic field exists on any result model — `recorded_at_utc` is a DB column fed from `now_utc`, NOT a dataclass field — so ALL fields are compared, NONE excluded. NaN edge: `NaN != NaN` → reject; fail-closed and acceptable (a NaN metric is never valid evidence). A tolerance would reopen exactly the fabrication window this change closes. |

**Compared fields (all; excluded: none).** MC (19): `n_simulations, seed, methods, starting_balance, dd_p50/p80/p90/p95, profit_p10/p50/p90, losing_streak_p50/p90/max, risk_of_ruin, expectancy_ci_low/mid/high, prob_end_negative`. WF (7): `n_folds, fold_windows, fold_results, total_net_profit, profitable_fold_fraction, max_fold_profit_share, worst_fold_net_profit` (windows/results are echoed inputs — trivially equal, kept for `==` simplicity). Sensitivity (8): `n_points, base_params, grid_points, point_results, baseline_net_profit, robust_point_fraction, neighbor_degradation_threshold, worst_point_net_profit`.

## Data Flow

    evaluate_*_gate(): ownership → existing evidence guard (WF/sens) →
        _validate_*_aggregates(...)  [pure; recompute → `!=` → AggregateMismatchError, no mutation]
        → in_transaction fail-loud → criterion → enforce_campaign_limits() → atomic block (UNCHANGED)

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/campaign/errors.py` | Modify (additive) | `AggregateMismatchError(CampaignError)` |
| `backend/src/rtb/campaign/montecarlo_gate.py` | Modify | `_validate_monte_carlo_aggregates(candidate, result, series, config)`; signature + params |
| `backend/src/rtb/campaign/walk_forward_gate.py` | Modify | `_validate_walk_forward_aggregates(candidate, result)`; signature unchanged |
| `backend/src/rtb/campaign/sensitivity_gate.py` | Modify | `_validate_sensitivity_aggregates(candidate, result, max_neighbor_profit_degradation)`; signature + param |
| `backend/tests/test_{montecarlo,walk_forward,sensitivity}_gate.py` | Modify | New params on existing calls; tamper-rejection + no-false-reject tests |

## Interfaces / Contracts

```python
def evaluate_monte_carlo_gate(conn, *, campaign, candidate, result, real_max_drawdown,
    series: PnLSeries, config: MonteCarloConfig,          # NEW, required
    usage, now_utc, criterion=default_monte_carlo_criterion,
    reason="", backtest_id=None) -> Candidate

def evaluate_walk_forward_gate(...)                        # signature UNCHANGED

def evaluate_sensitivity_gate(conn, *, campaign, candidate, result,
    evaluation_from_utc, evaluation_to_utc, usage, now_utc,
    criterion=default_sensitivity_criterion,
    max_neighbor_profit_degradation: float = DEFAULT_MAX_NEIGHBOR_PROFIT_DEGRADATION,  # NEW
    reason="") -> Candidate
```

WF recompute: `build_walk_forward_result(result.fold_windows, result.fold_results)`. No production caller exists (gates referenced only by their own tests + `__init__` re-exports) → no caller migration; gate tests updated in place.

## Testing Strategy

| Layer | What to Test | Approach |
|---|---|---|
| Unit (guards, independent) | Each guard pure-tested directly | Per gate: tamper EACH aggregate field individually → `AggregateMismatchError`; honest builder/engine output accepted (no false-reject) |
| Unit | Launder rule | `config.seed=None`, empty/mismatched-length tuples → `AggregateMismatchError`, never `ValueError`/`FoldWindowError`/`GridSpecError` |
| Unit | Sensitivity threshold | Forged `result.neighbor_degradation_threshold` rejected; out-of-range trusted param rejected fail-closed |
| Integration | Gate paths | Tampered result → typed error, candidate/campaign state untouched, zero evidence rows; honest pass/fail paths byte-identical to before |
| Structural | Safety | MT5 source-scan stays green |

## Threat Matrix

N/A — no routing, shell, subprocess, VCS/PR automation, executable-file classification, or process-integration boundary.

## Migration / Rollout

No migration. Rollback = revert guards, error type, and signature additions; no schema/state to unwind.

## Open Questions

- [ ] Residual (accepted, out of scope): verify-then-reject proves internal consistency of `(result, series, config)`; it does not bind `series` to the candidate's persisted deals nor `config` to campaign policy — that binding belongs to the future Phase 6/7 orchestrator that constructs both.
