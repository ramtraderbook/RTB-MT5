# Design: Phase 8d — skfolio Portfolio Selection over Approved Packages

## Technical Approach

New non-invasive package `backend/src/rtb/portfolio/` (mirrors `rtb.tracking`'s shape): pure computational library, deals-in/weights-out, zero SQL of its own, zero edits to `rtb.analytics`/`rtb.storage`/engines/gates. Three layers: `returns.py` (deals → monthly fractional return series, then TxN intersection alignment), `selector.py` (skfolio minimum-variance wrapper), `models.py` (frozen slots dataclasses with fixed `to_dict()` order, matching `rtb.analytics.models`). Everything fail-closed via one `PortfolioError(ValueError)`.

## Architecture Decisions

| Decision | Choice | Rejected | Rationale |
|---|---|---|---|
| Returns base | Fixed-base: `MonthlyMetrics.net_profit / initial_deposit`, reusing `compute_deal_analytics().monthly_breakdown` | Compounded equity returns | Deterministic, reuses existing tested code, deposit is unambiguous |
| Deposit recovery | First-by-`seq` deal MUST be `type='balance'` with `profit > 0` → deposit = `profit`. ANY later `type='balance'` row → fail (breaks fixed-base). No balance row → fail | `balance` column of first row | `profit` is the deposit amount by MT5 convention (see `test_robustness_golden.py:88`); mid-run deposits/withdrawals invalidate the formula |
| Month gaps | Densify each series over its own `[first, last]` calendar range via `pd.period_range`; missing months → `0.0`. Empty `monthly_breakdown` → fail | Sparse series | Confirmed decision; contiguous ranges make alignment a window intersection |
| Alignment | Shared window = `[max(firsts), min(lasts)]`; `len < min_overlap` (default `12`, tunable param) → fail; duplicate `asset_id` → fail; column order = input order | Union + NaN | Intersection avoids imputation; 12 months keeps covariance meaningful for N=2-3 |
| Estimator | `MeanRisk(objective_function=ObjectiveFunction.MINIMIZE_RISK, risk_measure=RiskMeasure.VARIANCE, min_weights=0.0, max_weights=1.0, budget=1.0, solver="CLARABEL", solver_params={})` | `MinimumVariance` alias | skfolio is not yet installed in `.venv` (only pip-resolved during explore); explicit `MeanRisk` config is the documented stable API and does not bet on an alias existing. Wrapper isolates it to one construction site |
| Diagnostics | Computed in numpy from our own sample covariance `Σ = np.cov(matrix, rowvar=False, ddof=1)`: `variance = wᵀΣw`, `volatility = sqrt`, `risk_contributions_i = w_i(Σw)_i / variance` | `model.predict()` Portfolio object | Self-owned formulas are documented, cheap, and immune to skfolio internal estimator/ddof conventions |
| Weights hygiene | Fail if any `w_i < -1e-8` or `abs(sum(w)-1) > 1e-6`; else clip to `[0, inf)` and renormalize `w /= w.sum()` → exact sum-to-1 | Trust solver output raw | Success criterion "weights sum to 1" made exact, solver tolerance absorbed |
| Degenerate inputs | Fail-closed: `N < 2`; `T < 2`; `min(eigvalsh(Σ)) <= 1e-12 * max(1.0, max_eig)` (covers singular/zero-variance/duplicated series and `T <= N`); non-optimal solver status wrapped in `PortfolioError` | Pseudo-inverse fallback | Singular Σ makes the QP solution non-unique → nondeterminism |

## Data Flow

    deals (DealRepository.list_for_backtest, caller-side)
      → build_return_series(asset_id, deals)     [returns.py]
      → align_return_matrix(series, min_overlap) [returns.py]
      → select_portfolio(aligned)                [selector.py: DataFrame(matrix, index=months, columns=asset_ids) → fit → weights_]
      → PortfolioAllocation                      [models.py]

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/portfolio/__init__.py` | Create | Re-exports public API |
| `backend/src/rtb/portfolio/models.py` | Create | `PortfolioError`, `ReturnSeries(asset_id, months, returns)`, `AlignedReturns(asset_ids, months, matrix)`, `PortfolioAllocation(asset_ids, weights, variance, volatility, risk_contributions, n_observations, months)` + `to_dict()` |
| `backend/src/rtb/portfolio/returns.py` | Create | `build_return_series`, `align_return_matrix` |
| `backend/src/rtb/portfolio/selector.py` | Create | `select_portfolio` (sole skfolio import site) |
| `backend/tests/portfolio/test_returns.py` | Create | Returns math + alignment units |
| `backend/tests/portfolio/test_selector.py` | Create | Selector units (skfolio real, tiny matrices) |
| `backend/tests/portfolio/test_portfolio_e2e.py` | Create | Demo driver |
| `pyproject.toml` | Modify | Add `"skfolio>=0.10"` to `dependencies` (heavy transitive: cvxpy/clarabel/scikit-learn/plotly — install-size only, cp314 wheels confirmed) |

## Testing Strategy

| Layer | What | Approach |
|---|---|---|
| Unit (returns) | Known deals → known series; gap month → 0.0; no/late/misplaced balance row → `PortfolioError`; overlap < min → `PortfolioError` | Hand-built `Deal` tuples (pattern: `test_robustness_golden.py`) |
| Unit (selector) | 2-asset analytic minimum-variance weights (known Σ → closed-form check within tol); N=1, T<2, duplicated-column singular Σ → `PortfolioError`; double-fit exact `np.array_equal` determinism | Direct `AlignedReturns` construction |
| Integration (demo driver) | 2-3 campaigns (one candidate each, OOS lock), gates chained per `test_campaign_integration.py::test_full_happy_path`; per candidate a DISTINCT in-memory `BacktestReport` (pattern: `test_storage_ingest.py::_report`, varied months/profits — identical fixture reports would produce a singular Σ) is persisted via real `ingest_report()` and its `IngestResult.backtest_id` passed to `record_oos_result()` (first non-`None` wiring ever); then `list_approved_packages()` → `OOSResultRepository.get(campaign.id).backtest_id` → `list_for_backtest()` → build/align/select → weights sum to 1, double-run equal | tmp SQLite, no fakes beyond existing tester fakes if needed |

Note: `record_backtest_result()` does NOT call `ingest_report()` — the driver must ingest explicitly; that is the point of the wiring demonstration.

## Threat Matrix

N/A — no routing, shell, subprocess, VCS/PR automation, executable-file classification, or process-integration boundary. Pure in-process computation.

## Safety Restatement

Weights/diagnostics output only — no trade surface, no `Capability`/schema/migration/golden-hash change, zero engine/gate/analytics/storage edits. New package is auto-covered by the whole-tree forbidden-symbol source scan.

## Migration / Rollout

No migration. Rollback: delete `rtb/portfolio/` + `tests/portfolio/`, revert the `pyproject.toml` line. If the 400-line budget is threatened: PR1 `models.py`+`returns.py`+returns tests; PR2 `selector.py`+selector tests+demo driver+dep.

## Open Questions

None blocking. Verify at apply time (skfolio not yet installed): exact import paths `from skfolio.optimization import MeanRisk, ObjectiveFunction` / `from skfolio import RiskMeasure` — confined to `selector.py`.
