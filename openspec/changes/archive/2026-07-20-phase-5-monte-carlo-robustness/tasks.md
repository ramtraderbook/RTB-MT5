# Tasks: Phase 5 (slice 1) — Monte-Carlo Robustness Engine

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | PR1 ~550-700 (engine+tests), PR2 ~250-350 (gate+storage+tests) |
| 400-line budget risk | High |
| Chained PRs recommended | Yes |
| Suggested split | PR1 → PR2 (PR1 itself may need 1a/1b stacking if diff exceeds 400) |
| Delivery strategy | auto-chain |
| Chain strategy | stacked-to-main |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | `rtb.robustness` engine: config, errors, input, models, 4 seeded methods, metrics, fail-closed | PR 1 | `pytest backend/tests/robustness -q` | N/A — pure numpy over fixture deals, no MT5/process | Revert `backend/src/rtb/robustness/` — no other package depends on it yet |
| 2 | Campaign MC gate adapter + additive storage (migration 004, repo) | PR 2 | `pytest backend/tests/campaign/test_montecarlo_gate.py -q` | N/A — SQLite only, no MT5 | Revert `montecarlo_gate.py` + migration 004; `MONTE_CARLO_PASSED` returns to un-evaluated occupiable state |

If PR1 exceeds budget, split further as feature-branch-chain: PR1a (engine core, base=tracker) → PR1b (RED test suite + golden fixture, base=PR1a) → PR2 (base=tracker, after PR1 merges).

## Phase 1: Foundation Types (PR1)
- [x] 1.1 Create `backend/src/rtb/robustness/errors.py`: `RobustnessError`, `DegradedInputError`, `EmptyInputError`, `InsufficientTradesError`
- [x] 1.2 Create `backend/src/rtb/robustness/config.py`: frozen `MonteCarloConfig` (n_simulations=1000, methods=("cost","reorder","bootstrap","dropout") fixed order, dropout_rate, per_trade_cost, slippage_max, ruin_threshold_pct=50.0 (% starting_balance), starting_balance, min_trades=30, seed)
- [x] 1.3 Create `backend/src/rtb/robustness/models.py` skeleton: frozen/slots `MonteCarloResult` fields per design contract, `to_dict()` fixed key order, `to_json()` compact separators

## Phase 2: RED Tests — Input, Determinism, Methods, Golden Fixture (PR1)
- [x] 2.1 RED `test_input.py`: `pairing_ok=False` → `DegradedInputError`, no partial result
- [x] 2.2 RED: empty deals → `EmptyInputError`
- [x] 2.3 RED: trades < `min_trades` → `InsufficientTradesError`
- [x] 2.4 RED `test_engine.py`: byte-identical replay — same deals+seed+config, run twice (same process) → equal `to_json()`
- [x] 2.5 RED: cross-process determinism — `derive_seed` uses `hashlib.sha256` (assert not builtin `hash()`); subprocess run vs in-process run → identical seed/result
- [x] 2.6 RED: locked method draw order — reordering `config.methods` tuple changes output bytes (order is fixed, not config-driven)
- [x] 2.7 RED: reorder preserves trade multiset (sorted P&L equal, sum unchanged); dropout reduces count deterministically per rate; bootstrap allows repeats at length T; cost perturbs P&L before reorder/resample/dropout
- [x] 2.8 RED: different seed, same deals/config → percentiles differ (non-degenerate)
- [x] 2.9 RED golden-fixture: fixed deals + fixed seed + `np.percentile(method="linear")` → pinned expected dd_p50/p80/p90/p95, profit_p10/p50/p90, losing-streak distribution, risk_of_ruin, expectancy CI, prob_end_negative

## Phase 3: GREEN — Engine Implementation (PR1)
- [x] 3.1 Implement `backend/src/rtb/robustness/input.py`: `extract_pnl_series(deals)` via `pair_deals()`, `PnLSeries`, `derive_seed(campaign_id, candidate_id)` — satisfies 2.1-2.3, 2.5
- [x] 3.2 Create `backend/src/rtb/robustness/engine.py`: `run_monte_carlo(series, config)` — single `numpy.random.Generator(PCG64(seed))`, methods applied in fixed order cost→reorder→bootstrap→dropout, vectorized (N,T) — satisfies 2.4, 2.6, 2.7, 2.8
- [x] 3.3 Implement metrics reduction (dd via `maximum.accumulate`, profit/streak/ruin/CI, `np.percentile(method="linear")` explicit) into `MonteCarloResult` — satisfies 2.9
- [x] 3.4 Create `backend/src/rtb/robustness/__init__.py` public exports

## Phase 4: Verify + Refactor (PR1)
- [x] 4.1 Run `pytest backend/tests/robustness -q` — all Phase 2 RED tests green
- [x] 4.2 Refactor for clarity/vectorization only — no behavior/byte-output change; re-run 4.1

## Phase 5: Foundation — Storage (PR2)
- [x] 5.1 Modify `backend/src/rtb/storage/schema.py`: additive migration 004 — new `monte_carlo_results` STRICT table only, no edits to existing tables
- [x] 5.2 Modify `backend/src/rtb/storage/campaigns.py`: add `MonteCarloResultRepository` (insert/get), no changes to existing repos

## Phase 6: RED Tests — Gate (PR2)
- [x] 6.1 RED `test_montecarlo_gate.py`: candidate in `SENSITIVITY_PASSED`, real_max_dd ≤ result.dd_p90, no override → `transition()` to `MONTE_CARLO_PASSED`
- [x] 6.2 RED: real_max_dd > result.dd_p90 → `CANDIDATE_REJECTED` + `CAMPAIGN_REJECTED`
- [x] 6.3 RED: optional configured risk-of-ruin ceiling exceeded → `CANDIDATE_REJECTED` (off unless configured)
- [x] 6.4 RED: same inputs evaluated twice → identical outcome (deterministic, per-campaign configurable criterion)
- [x] 6.5 RED: OOS-lock/state-binding/atomicity preserved — no new states/edges introduced, `oos_results` write-once immutability unaffected, gate reuses `machine.transition()` unchanged
- [x] 6.6 RED: fail-loud when invoked inside an already-open transaction (e.g. limits) — raises, no partial write, no state change

## Phase 7: GREEN — Gate Implementation (PR2)
- [x] 7.1 Create `backend/src/rtb/campaign/montecarlo_gate.py`: `evaluate_monte_carlo_gate(conn, *, campaign, candidate, result, real_max_drawdown, usage, now_utc, criterion=default, reason="")` — guards `SENSITIVITY_PASSED`, default criterion `real_max_drawdown <= result.dd_p90` (+ optional ruin ceiling), calls `transition()` — satisfies 6.1-6.6

## Phase 8: Verify + Cleanup (PR2)
- [x] 8.1 Run `pytest backend/tests/campaign/test_montecarlo_gate.py backend/tests/storage -q` — all green
- [x] 8.2 Confirm no Phase 1-4 files modified except additive `schema.py`/`campaigns.py`; no `rtb.robustness`/gate code launches MT5

## Phase 9: Judgment Day + full-4R fix round on the PR1 engine (PR3)
- [x] 9.1 Fix dropout math bug: losing_streak/expectancy computed over kept trades only (keep-mask propagated through reorder/bootstrap in lockstep, zero extra RNG draws); equity/drawdown/risk_of_ruin path left unchanged by design
- [x] 9.2 Add independent oracle tests (TestReductionOracle) over a tiny known RNG-bypassed matrix, including a dropout-aware streak/expectancy case and the zero-kept-trades edge case; re-captured golden fixture's losing_streak_*/expectancy_ci_* values
- [x] 9.3 Add fail-closed MonteCarloConfig.__post_init__ validation (n_simulations incl. new MAX_N_SIMULATIONS=100_000 OOM ceiling, dropout_rate, ruin_threshold_pct, min_trades, cost/slippage non-negativity) — one rejection test per branch
- [x] 9.4 Fix derive_seed() colon-join collision via length-prefixed component hashing (kept sha256) — collision-resistance test added
- [x] 9.5 Nits: named percentile-level constants, removed dead `t` var in _apply_cost, added cost-before-resampling end-to-end test, tightened determinism docstring claim to "within a pinned numpy version"
- [x] 9.6 Verify: pytest tests/test_robustness_engine.py tests/test_robustness_golden.py tests/test_robustness_input.py -q (41/41), full backend suite (764/764, 2 deselected), ruff check clean on all scoped files

## PHASE 5 COMPLETE
PR1 (engine), PR2 (gate + storage), and PR3 (Judgment Day + 4R fix round on the engine) are all now implemented. 27/27 tasks complete across all three slices. Full suite: 764/764 passed (741 pre-PR3 baseline + 23 new), 2 deselected (mt5live/real_terminal, unrelated), ruff clean. No git commit created (no git repo detected in this environment) — ready for sdd-verify.
