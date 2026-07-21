# Verification Report — phase-8d-skfolio-portfolio

**Verdict**: PASS
**Status**: done
**Mode**: hybrid (Engram `sdd/phase-8d-skfolio-portfolio/verify-report` + this file)
**Date**: 2026-07-20

## Executive summary

Independent requirements/runtime verification of the LAST Phase-8 slice
(`rtb.portfolio`, non-invasive skfolio minimum-variance selection over
approved packages). 0 CRITICAL, 0 WARNING, 3 SUGGESTION (all pre-existing
or deferred-by-design). Full suite 1356 passed / 1 deselected, ruff clean,
zero edits outside portfolio scope. PASS → sdd-archive.

## Task completeness

All 28 tasks across 9 groups marked `[x]` in `tasks.md` and confirmed
against shipped code:
- Group 1 (skfolio API verify): confirmed real 0.20.1 API in selector.py.
- Group 2 (models): `PortfolioError`, frozen-slots `ReturnSeries`/
  `AlignedReturns`/`PortfolioAllocation` with fixed-order `to_dict()`.
- Group 3 (returns): `build_return_series` + `align_return_matrix` present,
  tested (16 tests in test_returns.py incl. fix-round boundary tests).
- Group 4 (pyproject sanity): `skfolio>=0.20,<0.21` present.
- Group 5 (selector): `select_portfolio` present, tested (12 tests).
- Group 6 (demo driver): test_portfolio_demo.py — 3 real gate chains + real
  ingest_report/record_oos_result wiring; 2 tests + __main__ entry.
- Group 7 (import hygiene): TestPortfolioModuleCoveredByStructuralScan (5 tests).
- Group 8 (zero-edit guardrail): confirmed by git diff below.
- Group 9 (closing): suite + ruff green.

No unchecked tasks. No incomplete core task.

## Spec compliance matrix (portfolio-selection)

| Requirement | Evidence | Covering test (passed) | Status |
|---|---|---|---|
| Monthly return series construction (net_profit/deposit; fail-closed if deposit absent) | returns.py:26-79 (first-by-seq balance row, fixed-base, non-positive-deposit guard, empty-breakdown guard, pd.period_range densify) | TestBuildReturnSeriesKnownDeals, TestBuildReturnSeriesDepositRowFailClosed, TestBuildReturnSeriesDensifiesGapMonths | COMPLIANT |
| N-asset return-matrix alignment (intersection, 0.0 fill, min_overlap fail-closed) | returns.py:82-121 (intersection window, empty/duplicate/no-overlap/min_overlap guards) | TestAlignReturnMatrix (incl. disjoint + short-overlap) | COMPLIANT |
| Deterministic minimum-variance selection (MeanRisk MINIMIZE_RISK/VARIANCE/CLARABEL, weights+diagnostics, sum-to-1, no seed) | selector.py:53-153 (pinned CLARABEL, no seed, own np.cov diagnostics, clip+renormalize) | TestSelectPortfolioClosedForm, TestSelectPortfolioDeterminism | COMPLIANT |
| No trade surface (weights only; no Capability/MODE_CAPABILITIES/schema/migration/golden change; source-scan covers portfolio) | grep: zero forbidden symbols; git diff: no capability/migration/golden edits | TestPortfolioModuleCoveredByStructuralScan, TestNoTradeCapabilityExists | COMPLIANT |
| Non-invasive dependency on analytics/storage (zero edits to reused modules/gates) | git diff --stat b4aa9ab^..HEAD over analytics/storage/campaign/robustness/walkforward/sensitivity/tester = empty | test_portfolio_never_imports_engine_or_gate_mutation_modules | COMPLIANT |
| Demonstration driver with real linkage (2-3 packages, real gates + ingest_report + record_oos_result backtest_id wiring) | test_portfolio_demo.py:268-433 (3 campaigns through full gate chain, first backtest_id wiring in codebase) | TestPortfolioDemoDriver (2 tests) | COMPLIANT |

Spec↔code agree on the estimator: spec.md now specifies the shipped
long-only box-constrained `MeanRisk(MINIMIZE_RISK/VARIANCE, min=0/max=1/
budget=1, CLARABEL)`; selector.py matches exactly.

## Singular-Σ sole-guard verification

Confirmed selector computes its OWN `np.cov(ddof=1)` + `eigvalsh`
scale-invariant guard (`min_eig <= max(1e-15, 1e-9*max_eig)`) BEFORE
skfolio is ever called — required because skfolio silently PSD-repairs a
non-PSD covariance. Covered by TestSelectPortfolioDegenerateFailClosed
(duplicated column, zero-variance column) and TestSelectPortfolioRankDeficientFailClosed (T<N).

## Non-invasiveness (load-bearing)

`git diff --stat b4aa9ab^..HEAD` (all 3 commits b4aa9ab/ca434f3/d40e788)
touches ONLY: portfolio src (4 new files), portfolio tests (3 new files),
test_permissions.py (+88 additive test class), test_portfolio_demo.py (new),
the change spec.md + tasks.md, and pyproject.toml (+1 skfolio line).
Explicit per-module diff over analytics/storage/campaign/robustness/
walkforward/sensitivity/tester = EMPTY. No migration, golden-hash, or
Capability/MODE_CAPABILITIES edit.

## Build / test / lint evidence

- `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q`
  → **1356 passed, 1 deselected** (mt5live), 1383 warnings (pre-existing
  mlflow/pytest-collection deprecations, unrelated), 28.28s, exit 0.
- `./.venv/Scripts/python.exe -m ruff check backend/` → **All checks passed!**

## Issues

CRITICAL: none.
WARNING: none.

SUGGESTION (documented residual follow-ups, non-blocking):
1. Live/large-N portfolio pipeline deferred until an orchestrator + stored
   backtest_id linkage exist (spec explicitly scopes this slice as demo-only).
2. Weight constraints: this slice is long-only box `[0,1]` sum-to-1 only;
   per-asset concentration/turnover constraints are future scope.
3. Pre-existing doc mismatch: `pyproject.toml` pins `requires-python =
   ">=3.14,<3.15"` / `target-version = "py314"` while `CLAUDE.md` says
   "not 3.14" (pin 3.12). NOT introduced by this change (diff shows only the
   +1 skfolio dependency line in pyproject); a repo-wide doc/config
   reconciliation item, out of this change's scope.

## Verdict

**PASS** — every spec requirement has a passing covering test, all tasks
complete and consistent with the JD fix round, safety invariant intact,
non-invasiveness proven. Recommend **sdd-archive**.
