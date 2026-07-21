# Exploration — Phase 8d: skfolio portfolio selection

Read-only exploration. No implementation. Grounded in the real data model.

## Dependency gate — CLEARED

`pip install --only-binary=:all: skfolio` resolves fully on the 3.14 venv —
cp314 wheels exist for skfolio + cvxpy-base/clarabel/qdldl/scikit-learn/scipy/
plotly. `skfolio` is not yet a `pyproject.toml` dependency. skfolio is
scikit-learn-compatible portfolio optimization over ASSET RETURN SERIES.

## The honest central finding (mirrors + sharpens 8c's)

**There is currently no reliable stored linkage between an `approved_packages`
row and any `deals` rows** — a wiring gap, not a data-shape gap:

- `oos_results.backtest_id` is nullable and caller-supplied
  (`campaign/service.py:140,594`); EVERY existing caller, incl. the full E2E
  integration test, passes `backtest_id=None`
  (`test_campaign_integration.py:440,572,753,900`).
- `walk_forward_results` / `sensitivity_results` have NO `backtest_id` FK at all,
  by explicit design (`schema.py:509-521,538-549`) — the per-fold/per-point
  backtests are never `ingest_report()`-ed, so their deals are never persisted.
- `campaign/manifest.py:44-47`'s `build_manifest()` deliberately EXCLUDES every
  backtest_id/FK ("database-instance artifacts, not portable package identity").

Net: given only an `approved_packages` row today, there is no supported path to
recover a real return series. This is a stronger version of 8c's "no
orchestrator" finding — 8d additionally lacks the storage linkage an
orchestrator would need.

## What data DOES exist

- `deals` (`schema.py:263-281`) — real per-deal rows, populated only by
  `rtb.storage.ingest.ingest_report()`.
- `rtb.analytics.deals.compute_deal_analytics()` already derives a
  `monthly_breakdown: tuple[MonthlyMetrics(month, net_profit, trade_count)]` — a
  ready-made periodic return series — and per-trade `Trade` records via
  `pair_deals()`.
- `ApprovedPackageRepository.list_approved_packages()`/`get()` — the read entry
  points for the "assets".

## Recommendation — new `rtb.portfolio` package (honest, bounded)

Mirror `rtb.tracking`'s shape:
- `returns.py` — read-only `build_return_series(deals) → periodic returns` +
  `align_return_matrix(series...) → TxN matrix` (reuses
  `compute_deal_analytics`/`pair_deals` as a LIBRARY, zero edits to
  `rtb.analytics`).
- `selector.py` — a thin skfolio estimator wrapper producing weights +
  diagnostics over N approved packages.
- A demonstration driver / test that builds 2-3 approved packages via REAL gate
  calls + real `ingest_report()` calls, explicitly wiring `backtest_id` through
  `record_oos_result()` (a path NO existing test exercises — new fixture
  territory) so the returns builder has genuine data.

**Defaults (design decisions):**
- Returns grain: **monthly-resampled** (`monthly_breakdown`-shaped) — already
  computed, aligns naturally across assets with uneven trade counts. (vs
  per-trade.)
- Estimator: **`skfolio.optimization.MinimumVariance`** (or `MeanRisk` minimizing
  risk) — a deterministic convex QP given fixed inputs, no seed needed, safer
  than max-Sharpe over short/noisy strategy histories. Pin the solver for
  reproducibility.
- Builder location: in the new `rtb.portfolio` (zero edits to `rtb.analytics`).

**Deferred (non-goals):** live/large-N multi-strategy portfolio construction
(needs an orchestrator + gates that persist/link `backtest_id` deals — neither
exists); any trade execution of the allocation (it only OUTPUTS recommended
weights — no trade surface, ever); skfolio's plotting/UI; walk-forward
portfolio rebalancing.

## Safety / constraints

- Read-only / computational: reads `approved_packages` + their backtest `deals`,
  runs skfolio, OUTPUTS an allocation (weights + diagnostics). It does NOT
  execute or place anything. NO trade surface, NO `Capability`/schema/migration/
  golden-hash change, NO edits to any engine/gate file. New package auto-covered
  by the whole-tree source-scan.
- Determinism: pin skfolio's solver; a convex QP over fixed inputs is
  deterministic.

## Forks for sdd-propose
1. Returns grain — monthly (recommended) vs per-trade.
2. skfolio estimator — `MinimumVariance`/`MeanRisk` (recommended) vs `MaxDiversification`.
3. Deals→returns builder location — `rtb.portfolio` (recommended) vs `rtb.analytics`.
4. Demo driver wiring a REAL `backtest_id` through `record_oos_result()` — new
   territory, call it out explicitly.

## Risks
- Without the demo driver's explicit real `backtest_id` wiring, `rtb.portfolio`
  has NO real data beyond synthetic fixtures — state this plainly.
- skfolio's transitive deps (cvxpy, clarabel, scikit-learn, scipy, plotly) are
  heavy — install-size only (wheels confirmed).
- A future orchestrator may wire backtest linkage differently — keep the returns
  builder decoupled from any one linkage choice.

## Next

`sdd-propose` (scoped to the `rtb.portfolio` library + fixtures + demo driver;
live/large-N deferred).
