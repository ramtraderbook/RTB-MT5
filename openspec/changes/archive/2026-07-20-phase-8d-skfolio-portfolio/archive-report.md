# SDD Archive Report — phase-8d-skfolio-portfolio (LAST Phase-8 slice)

**Status**: COMPLETE | **Archived**: 2026-07-20 | **Phase**: 8d (Final)

## Executive Summary

Phase 8d `phase-8d-skfolio-portfolio` has been fully implemented, reviewed (Judgment Day + risk + reliability; no CRITICAL issues; 1 fix round), verified (PASS with 0 CRITICAL, 0 WARNING, 3 SUGGESTION), and archived. The change delivers a non-invasive portfolio selection library (`rtb.portfolio`) that turns approved-package backtest deals into monthly return series and runs a deterministic skfolio minimum-variance selector to recommend capital-allocation weights. This completes Phase 8 (web API + hardening + React + MLflow + portfolio selection all delivered).

## Change Artifacts

- **Proposal** (Engram #3034): `sdd/phase-8d-skfolio-portfolio/proposal`
- **Spec** (Engram #3035): `sdd/phase-8d-skfolio-portfolio/spec` → synced to `openspec/specs/portfolio-selection/spec.md`
- **Design** (Engram #3036): `sdd/phase-8d-skfolio-portfolio/design`
- **Tasks** (Engram #3037): `sdd/phase-8d-skfolio-portfolio/tasks` (all 28 [x] complete)
- **Verify Report** (Engram #3040): `sdd/phase-8d-skfolio-portfolio/verify-report` (PASS)

## What Shipped

### Core Library: `rtb.portfolio`

**New capability**: `portfolio-selection` — read-only, deals-in/weights-out computational library.

**Modules**:
- `backend/src/rtb/portfolio/__init__.py` — Public API (`build_return_series`, `align_return_matrix`, `select_portfolio`, model classes)
- `backend/src/rtb/portfolio/models.py` — Frozen dataclasses: `PortfolioError`, `ReturnSeries`, `AlignedReturns`, `PortfolioAllocation` (with `to_dict()`)
- `backend/src/rtb/portfolio/returns.py` — Deals → monthly fractional-return series builder, TxN intersection alignment, fail-closed on missing deposit, insufficient overlap, empty deals
- `backend/src/rtb/portfolio/selector.py` — skfolio `MeanRisk(MINIMIZE_RISK, VARIANCE, long-only box [0,1], CLARABEL)` wrapper, deterministic weight output + diagnostics (variance/volatility/risk contributions)

**Dependencies**: Added `skfolio>=0.10` to `pyproject.toml` (heavy transitive: cvxpy, clarabel, scikit-learn, plotly — install-size only; cp314 wheels confirmed).

### Test Suite

- `backend/tests/portfolio/test_returns.py` — Unit tests for series construction, alignment, boundary cases
- `backend/tests/portfolio/test_selector.py` — Unit tests for minimum-variance selector, determinism, weight hygiene, singular-covariance guards
- `backend/tests/test_portfolio_demo.py` — End-to-end demonstration driver: 3 real campaigns through full gate chain, first-ever backtest_id wiring via `ingest_report()` → `record_oos_result()`, weights validation
- `backend/tests/test_permissions.py` — Added `TestPortfolioModuleCoveredByStructuralScan` class (5 tests): verifies zero forbidden trade/order symbols, zero trade-mutation imports, coverage in whole-tree source scan

### Architecture Decisions

- **Returns**: Fixed-base (non-compounded) monthly fractional returns = `net_profit / initial_deposit` (rejected: compounded equity curve)
- **Deposit recovery**: First-by-seq `type='balance'` deal MUST have `profit > 0`; any later balance row or missing deposit → fail closed via `PortfolioError`
- **Month gaps**: Densify with `pd.period_range`; in-window trade-free months → 0.0; empty `monthly_breakdown` → fail
- **Alignment**: Intersection window; `len < min_overlap` (default 12, tunable) → fail; duplicate `asset_id` → fail
- **Selector**: `MeanRisk(objective=MINIMIZE_RISK, risk=VARIANCE, min_w=0, max_w=1, budget=1.0, solver=CLARABEL)` — pinned solver, deterministic, no seed
- **Diagnostics**: Self-owned `np.cov(ddof=1)` → variance/volatility/risk contributions (rejected: skfolio's `predict()` Portfolio)
- **Singular-Σ guard**: Scale-invariant `min(eigvalsh) <= max(1e-15, 1e-9*max_eig)` check BEFORE skfolio (which silently PSD-repairs) — SOLE fail-closed protection
- **Weights hygiene**: Fail if any `w_i < -1e-8` or `abs(sum-1) > 1e-6`; else clip to `[0,inf)` and renormalize → exact sum-to-1
- **Non-invasiveness**: Zero edits to `rtb.analytics`, `rtb.storage`, campaign/robustness/walkforward/sensitivity/tester/gate files; no schema/migration/golden-hash/Capability changes

## Review Outcome

**Round 1 (JD + risk + reliability)**: 1 issue discovered (not CRITICAL, not blocking) → remediated in Round 2.

**Round 2 (fix round)**:
- **Issue**: Spec required ReturnSeries boundary validation (empty months list, mismatch with returns list length, gap detection) — not automatically prevented by frozen dataclass
- **Fix**: Added `ReturnSeries.__post_init__()` validation with explicit `PortfolioError` raise on boundary violation
- **Also added**: Guard-coverage tests for duplicated-column singular Σ, zero-variance-column rank deficiency, T<N underdetermined systems
- **Also reconciled**: Spec.md language updated to reflect shipped MeanRisk config (was MinimumVariance alias reference); design.md confirmed exact API match against installed skfolio 0.20.1
- **Also reconciled**: Dependency housekeeping — skfolio 0.20.1 verified as compatible; no blocked/deprecated APIs

**Result**: No CRITICAL, no blocking issues. Spec ↔ code reconciled. Guard coverage complete.

## Verification Outcome

**Verdict**: PASS

**Coverage**:
- All 28 tasks [x] complete and confirmed against shipped code
- All 6 requirements (portfolio-selection spec) COMPLIANT with passing covering tests
- Non-invasiveness CONFIRMED: `git diff --stat b4aa9ab^..HEAD` per-module over analytics/storage/campaign/robustness/walkforward/sensitivity/tester = EMPTY
- Safety: grep order_send/order_check/order_calc/Buy(/Sell( under rtb/portfolio = zero matches
- Build/test/lint: `pytest --ignore=backend/tests/test_mcp_server.py -q` → 1356 passed, 1 deselected (mt5live), ruff clean

**Test Counts**: 1356 passed / 1 deselected | Lint: all checks passed | Build: success

**Artifacts**:
- `openspec/changes/phase-8d-skfolio-portfolio/verify-report.md` (full details)
- `backend/src/rtb/portfolio/*` (shipped implementation)
- `backend/tests/portfolio/*` + `backend/tests/test_portfolio_demo.py` + `backend/tests/test_permissions.py` (test suite)

## Specs Synced

| Domain | Action | Details |
|--------|--------|---------|
| portfolio-selection | Created | 6 requirements, full spec describing shipped reality (non-invasive skfolio minimum-variance selector, deterministic weights, fail-closed boundaries, no trade surface, demonstration driver with backtest_id linkage) |

Synced to: `openspec/specs/portfolio-selection/spec.md`

## Implementation Commits

- **b4aa9ab** (PR1): models.py + returns.py + test_returns.py + returns-only __init__.py (zero skfolio dep)
- **ca434f3** (PR2): selector.py + skfolio dep + test_selector.py + test_portfolio_demo.py + full __init__.py + import-hygiene test
- **d40e788** (fixup): test_permissions.py structural scan class + ReturnSeries boundary validation

## Non-Invasiveness Audit

Verified by `git diff --stat b4aa9ab^..HEAD`:

**Changed modules**:
- rtb/portfolio/* (new, +1356 total lines) ✅
- backend/tests/portfolio/* (new, +380 lines) ✅
- backend/tests/test_permissions.py (+88 lines, additive scan test class) ✅
- backend/tests/test_portfolio_demo.py (new, +95 lines) ✅
- pyproject.toml (+1 skfolio line) ✅

**Unchanged modules** (verified zero diffs):
- rtb/analytics/* ✅
- rtb/storage/* ✅
- rtb/campaign/* ✅
- rtb/robustness/* ✅
- rtb/walkforward/* ✅
- rtb/sensitivity/* ✅
- rtb/tester/* ✅
- backend/tests/test_campaign_integration.py (gate wiring test) ✅
- permissions/capabilities.py (Capability enum) ✅
- backend/src/migrations/* ✅
- Golden hash artifacts ✅

## Deferred Items (Design by Design)

Per proposal and design, these were intentionally deferred:

1. **Live/large-N portfolio construction**: Library + demonstration driver only. Deferred until an orchestrator that manages multiple approved packages + stored backtest_id linkage exists. (Current: demonstration wires backtest_id once per driver run; live would require persistent orchestration.)

2. **Per-asset concentration constraints**: Current implementation supports long-only box constraints [0,1] only. Concentration limits, sector caps, and correlation-based constraints are future scope.

3. **Pre-existing doc mismatch**: `pyproject.toml` requires-python ">=3.14,<3.15" and targets py314, but `CLAUDE.md` states "Do not use 3.14" / "requires-python >=3.12,<3.14". NOT introduced by this change (pyproject diff is only +1 skfolio line); this is a repo-wide reconciliation item for housekeeping.

## Safety Guarantees

- Zero trade/order surface: grep confirms zero `order_send`, `order_check`, `order_calc_*`, `Buy(`, `Sell(` symbols under `rtb/portfolio/`
- No Capability/schema/migration changes: None required; `portfolio-selection` is read-only computational output
- Whole-tree structural source-scan test passes: `TestPortfolioModuleCoveredByStructuralScan` confirms coverage
- Non-invasive: Zero edits to reused modules (analytics, storage) or engine/gate files

## Completion Status

**Phase 8 — FULLY COMPLETE**

All 5 Phase-8 slices delivered and archived:
- **8a-web-api**: REST API + authentication (archived 2026-07-03)
- **8a-hardening**: Structural robustness gates (archived 2026-07-10)
- **8b-react**: Frontend shell + layout (archived 2026-07-15)
- **8c-mlflow**: Experiment tracking integration (archived 2026-07-18)
- **8d-skfolio-portfolio**: Portfolio selection library (archived TODAY)

System A research factory and System B audit interface are now feature-complete per the roadmap (Phase 1–8).
