# Proposal: Phase 5 (slice 1) — Monte-Carlo Robustness Engine

## Intent

Phase 4 left `MONTE_CARLO_PASSED` as an occupiable gate state with NO evaluator: nothing yet decides whether a candidate's out-of-sample result is robust or just a lucky trade ordering. A single backtest equity curve is one draw from a distribution; its headline drawdown/profit can flatter an overfit strategy. This slice adds the FIRST robustness evaluator — a deterministic Monte-Carlo engine over the already-produced per-deal trade sequence — so the campaign can distinguish genuinely robust candidates from fragile ones before promotion toward demo. It deliberately re-samples produced deals only; it launches NO new MT5 runs, avoiding the real-terminal-orchestration gap and the recent isolation incident.

## Scope

### In Scope

- `rtb.montecarlo` engine over a candidate's stored per-deal sequence (reuses Phase 3 loaded deals as input). Methods: random reorder (permutation), bootstrap resample-with-replacement, random trade dropout, per-trade P&L perturbation (extra cost/slippage). Configurable simulation count (default 1000).
- Deterministic, JSON-serializable `MonteCarloResult`: equity-curve distribution, max-drawdown percentiles (p50/p80/p90/p95), profit percentiles (p10/p50/p90), longest-losing-streak distribution, risk of ruin (P[hit ruin threshold]), expectancy confidence interval, probability of ending negative.
- Full determinism: reproducible from a per-campaign seed (stored/derived, NO wall-clock, NO unseeded RNG). Same deals + same seed + same config → byte-identical result.
- Integration: wire the engine so the `MONTE_CARLO_PASSED` gate consumes a `MonteCarloResult`; a configurable per-campaign pass criterion (e.g. real DD within MC p90 envelope) decides the transition. Post-gate failure routes to `CANDIDATE_REJECTED` (Phase-4 WARNING-1 follow-up).

### Out of Scope

- Sensitivity engine (needs real-MT5 backtest orchestration — deferred).
- Walk-forward (needs tester OPTIMIZATION support — prerequisite change, does not exist yet).
- OHLC/tick randomization via MT5 custom symbols (advanced).
- Audit-policy thresholds (Phase 7). No real-terminal orchestration in this slice.

## Capabilities

### New Capabilities

- `monte-carlo-robustness`: deterministic simulation over a stored trade sequence, the four resampling methods, and the `MonteCarloResult` output contract with its statistical fields.

### Modified Capabilities

- `campaign-state-machine`: the `MONTE_CARLO_PASSED` transition gains a required evaluator — it now succeeds only when a `MonteCarloResult` satisfies the per-campaign pass criterion; failure rejects the candidate. No new states or edges are added.

## Approach

Pure statistical layer, numpy only (cp314 confirmed). `rtb.montecarlo` reads the candidate's paired/per-deal P&L series from `rtb.analytics`/`rtb.storage`, runs N seeded simulations via a single `numpy.random.Generator(PCG64(seed))`, and reduces to percentile/streak/ruin statistics. Seed is derived deterministically per campaign+candidate (no wall-clock). The engine only computes; a thin gate adapter in `rtb.campaign` applies the per-campaign criterion and calls the existing `transition()`. MT5 remains source of truth — we re-sample produced deals, never invent trades.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/montecarlo/` | New | Engine, resampling methods, `MonteCarloResult` |
| `backend/src/rtb/campaign/service.py` | Modified | MC gate adapter + per-campaign pass criterion |
| `backend/src/rtb/storage/` | Modified (additive) | Persist MC result + per-campaign seed/criterion config |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| Non-determinism creeps in (dict/set order, float reduction) | Med | Single seeded Generator; stable sort keys; byte-identical replay test |
| Pass criterion mis-modeled (over/under-strict) | Med | Criterion is per-campaign config, not hardcoded; JD + 4R review |
| Degraded/unpairable deal sequences (Phase-3 fallback) as input | Med | Define behavior on flagged/degraded runs; fail-closed if unusable |
| Bootstrap/dropout distort path-dependent DD | Low | Document method semantics; expose per-method outputs |

## Rollback Plan

Revert the `rtb.montecarlo` package and the `rtb.campaign` gate adapter; storage additions are additive/forward-only (mark schema_version vacant, ship no-op successor if needed). `MONTE_CARLO_PASSED` returns to an un-evaluated occupiable state. No Phase 1-4 behavior changes.

## Dependencies

- Phase 3 `rtb.storage`/`rtb.analytics` (per-deal sequence) — shipped.
- Phase 4 `rtb.campaign` state machine + `MONTE_CARLO_PASSED` gate — shipped.
- numpy cp314 — confirmed.

## Success Criteria

- [ ] Same deals + same seed + same config → byte-identical `MonteCarloResult` across runs and processes.
- [ ] All four resampling methods and every listed statistic are produced and JSON-serializable.
- [ ] The `MONTE_CARLO_PASSED` gate transitions only when the per-campaign criterion is met; failure rejects the candidate.
- [ ] No MT5 run is launched by any Monte-Carlo code path; input is stored deals only.

## Open Proposal Questions (auto mode — assumptions pending user review)

- Ruin threshold semantics: absolute equity floor vs. % of starting balance vs. relative-to-initial-capital? Assumed configurable per campaign, default % of starting balance.
- Pass criterion default: assumed "real backtest max-DD ≤ MC p90 DD"; may also require risk-of-ruin below a ceiling. Confirm which metrics gate.
- Perturbation model: assumed additive per-trade cost in account currency (configurable), applied before reordering. Confirm cost basis (fixed vs. per-lot).
