# Proposal: Phase 8d — skfolio Portfolio Selection over Approved Packages

## Intent

System A produces approved packages one at a time; nothing answers "given N approved strategies, how should capital be split across them?" Phase 8d adds a computational library that turns each package's backtest deals into a monthly return series and runs a deterministic skfolio optimizer to output recommended WEIGHTS + diagnostics. It recommends; it never executes.

## Scope

### In Scope
- New non-invasive package `rtb.portfolio` (mirrors `rtb.tracking`; zero edits to `rtb.analytics`/`rtb.storage`, which are reused as libraries):
  - `returns.py` — read-only deals→monthly-returns builder + N-asset return-matrix aligner.
  - `selector.py` — thin `skfolio.optimization.MinimumVariance` wrapper (pinned solver) → weights + diagnostics.
- `skfolio` added to `pyproject.toml` (cp314 wheels confirmed).
- Tests + fixtures, including a demonstration driver that builds 2-3 approved packages via REAL gate calls + real `ingest_report()`, explicitly wiring `backtest_id` through `record_oos_result()` — a path no existing test exercises — so the builder has genuine data.

### Out of Scope
- Live/large-N portfolio construction (no orchestrator; no stored approved-package→deals linkage today — this is a library + demo driver, NOT a live pipeline).
- Any trade execution of the allocation; skfolio plotting/UI; walk-forward rebalancing; schema/migration/`Capability`/golden-hash/engine/gate changes.

## Capabilities

### New Capabilities
- `portfolio-selection`: deals→monthly-return-series construction, return-matrix alignment, and deterministic minimum-variance weight recommendation over approved packages.

### Modified Capabilities
- None.

## Approach

- **Returns**: monthly fractional returns = `monthly_breakdown` `net_profit` / initial deposit, recovered from the backtest's ingested `type="balance"` initial-deposit deal row (fail-closed if absent). Fixed-base (non-compounded), deterministic.
- **Alignment**: shared month index = intersection of assets' covered ranges; in-window months with no trades → 0.0; fail-closed below a minimum overlap length.
- **Determinism**: MinimumVariance is a convex QP — deterministic over fixed inputs with a pinned solver; no seed.
- **PR breakdown**: 1 PR (returns + selector + tests + demo driver + dep). If the 400-line budget is threatened, auto-chain: PR1 `returns.py` + tests, PR2 `selector.py` + demo driver + dep.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/portfolio/` | New | returns builder, aligner, selector |
| `pyproject.toml` | Modified | add `skfolio` |
| `backend/tests/portfolio/` | New | unit tests, fixtures, demo driver |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| Without the demo driver's real `backtest_id` wiring, only synthetic data exists | High | Demo driver is in-scope, explicit deliverable |
| Heavy transitive deps (cvxpy, scikit-learn, plotly) | Low | Install-size only; wheels confirmed |
| Future orchestrator wires linkage differently | Med | Builder takes deals, not linkage — decoupled |

## Rollback Plan

Delete `backend/src/rtb/portfolio/` + its tests; revert the `pyproject.toml` line. No schema, data, or engine surface to unwind.

## Dependencies

- `skfolio` (PyPI, cp314 wheels verified in exploration).

## Success Criteria

- [ ] Weights sum to 1, reproducible across runs on fixed inputs.
- [ ] Demo driver produces real deals-backed returns via `backtest_id` wiring.
- [ ] Source-scan test passes over the new package; zero edits to analytics/storage/engine/gate files.
- [ ] `pytest` green with no `mt5live` requirement for unit tests.
