# Tasks: Phase 8d — skfolio Portfolio Selection over Approved Packages

Delivery: the 400-line budget WAS exceeded (~1.3k changed lines across
implementation + tests) -- auto-chain split applied, stacked-to-main:
PR1 = `models.py` + `returns.py` + `test_returns.py` (no `skfolio`
dependency yet); PR2 = `selector.py` (the sole `skfolio` import site) +
the `skfolio` `pyproject.toml` dependency + `test_selector.py` +
`test_portfolio_demo.py` + the import-hygiene addition to
`test_permissions.py`.

Ordering is sequential unless marked `[parallel]`. All file paths are
relative to the repo root.

## 1. Install and verify the real skfolio API (BLOCKING — do this before writing selector.py)

Requirement: Deterministic minimum-variance weight selection (spec
`portfolio-selection`).

- [x] 1.1 Add `"skfolio>=0.10"` to `dependencies` in `pyproject.toml`.
- [x] 1.2 Run `./.venv/Scripts/python.exe -m pip install skfolio` and confirm
      a clean install (record the resolved version). Resolved: `skfolio
      0.20.1` (+ `clarabel 0.11.1`, `cvxpy-base 1.9.2`, `qdldl 0.1.9.post1`,
      `sparsediffpy 0.3.0`, `plotly 6.9.0`) -- clean install, no conflicts.
- [x] 1.3 In a scratch/interactive check (not committed), verify against the
      **installed** package — not the design's assumption — the exact:
      - import path for the estimator (`from skfolio.optimization import
        MeanRisk`) and whether `ObjectiveFunction`/`RiskMeasure` live under
        `skfolio.optimization` or top-level `skfolio`,
      - the `objective_function=ObjectiveFunction.MINIMIZE_RISK` and
        `risk_measure=RiskMeasure.VARIANCE` enum member names,
      - the `solver="CLARABEL"` kwarg name and that `solver_params={}` is
        accepted,
      - the fitted estimator's weights attribute name (`weights_`) and
        shape/order guarantee relative to `DataFrame` column order.
      Fail closed and flag back to design if any of these differ from
      `design.md`'s `MeanRisk(...)` construction — do not silently adapt
      `selector.py` around a mismatch without recording the deviation.
      **Verified, zero deviation from design.md**: `from skfolio.optimization
      import MeanRisk, ObjectiveFunction`; `from skfolio import RiskMeasure`;
      `ObjectiveFunction.MINIMIZE_RISK`/`RiskMeasure.VARIANCE` exist exactly
      as named; `solver="CLARABEL"` (already the estimator's own default) and
      `solver_params={}` both accepted; `min_weights=0.0`/`max_weights=1.0`/
      `budget=1.0` are also the estimator's own defaults; fitted
      `model.weights_` is a `numpy.ndarray` in the same column order as the
      input `DataFrame` (confirmed via an asymmetric-variance probe). One
      operationally-relevant discovery not in design.md: skfolio's own prior
      estimator SILENTLY repairs a non-positive-definite sample covariance
      (nearest-PSD clipping, `UserWarning`) instead of raising -- confirming
      `selector.py` must never rely on skfolio itself to detect a singular
      covariance; the design's own `np.cov`+`eigvalsh` guard (already planned
      for task 5.2) is not just a redundant belt-and-braces check, it is the
      ONLY thing that fails closed on that case.

## 2. `models.py` — result and error dataclasses [parallel with 3]

Requirement: No trade surface; non-invasive dependency (spec
`portfolio-selection`).

- [x] 2.1 Create `backend/src/rtb/portfolio/models.py`:
      `PortfolioError(ValueError)`; frozen slots dataclasses
      `ReturnSeries(asset_id, months, returns)`,
      `AlignedReturns(asset_ids, months, matrix)`,
      `PortfolioAllocation(asset_ids, weights, variance, volatility,
      risk_contributions, n_observations, months)`, each with a fixed-order
      `to_dict()` (pattern: `rtb.analytics.models`).
- [x] 2.2 Create `backend/src/rtb/portfolio/__init__.py` re-exporting the
      public API (`build_return_series`, `align_return_matrix`,
      `select_portfolio`, the models, `PortfolioError`). PR1 lands
      `build_return_series`/`align_return_matrix`/the models/
      `PortfolioError`; `select_portfolio` is added to the re-export in
      PR2, alongside `selector.py` itself.

## 3. `returns.py` — deals to monthly return series and alignment [parallel with 2]

Requirement: Monthly return series construction; N-asset return-matrix
alignment (spec `portfolio-selection`).

- [x] 3.1 Write `backend/tests/portfolio/test_returns.py` (RED first):
      - known deals (incl. one `type="balance"`, `profit=<deposit>` row
        first-by-`seq`) → known monthly fractional-return series
        (`net_profit / deposit`, via `compute_deal_analytics().
        monthly_breakdown`);
      - no `type="balance"` row → `PortfolioError`;
      - `type="balance"` row present but not first-by-`seq`, or a second
        later `type="balance"` row → `PortfolioError`;
      - empty `monthly_breakdown` → `PortfolioError`;
      - gap month inside `[first, last]` → densified to `0.0`;
      - alignment: 2-3 series with overlapping ranges, one asset with an
        in-window trade-free month → intersection matrix with that month
        `0.0`, column order = input order;
      - alignment: intersection shorter than `min_overlap` (default 12) →
        `PortfolioError`;
      - alignment: duplicate `asset_id` → `PortfolioError`.
      Use hand-built `Deal`/`TesterDeal` tuples (pattern:
      `test_robustness_golden.py::_deal`).
- [x] 3.2 Implement `backend/src/rtb/portfolio/returns.py`:
      `build_return_series(asset_id, deals) -> ReturnSeries` (deposit
      recovery + fixed-base fractional returns + `pd.period_range`
      densification) and `align_return_matrix(series, min_overlap=12) ->
      AlignedReturns` (intersection window, `0.0`-fill, fail-closed guards).
      Run 3.1 to green.

## 4. `pyproject.toml` sanity checkpoint

- [x] 4.1 Confirm `pyproject.toml`'s new dependency line and re-run
      `./.venv/Scripts/python.exe -m pip install -e .` to lock the editable
      install against the updated dependency list before continuing.

## 5. `selector.py` — skfolio minimum-variance wrapper

Requirement: Deterministic minimum-variance weight selection (spec
`portfolio-selection`).

- [x] 5.1 Write `backend/tests/portfolio/test_selector.py` (RED first):
      - 2-asset case with a known covariance → closed-form minimum-variance
        weights, checked within tolerance;
      - weights sum to 1 (post sum-to-1 hygiene/clip/renormalize);
      - double-fit on the identical `AlignedReturns` → exact
        `np.array_equal` determinism (no seed);
      - `N < 2` (single asset) → degenerate case handled per design
        (either `PortfolioError` or the trivial single-asset 100% weight —
        match whatever `design.md`'s "degenerate single-asset case" line
        specifies; if ambiguous, fail closed and record the resolution).
        **Resolution**: `design.md`'s own "Degenerate fail-closed" bullet
        lists `N < 2` explicitly alongside `T < 2`, so this selector fails
        closed even though skfolio itself happily returns a trivial
        single-asset weight of `1.0` when probed directly — design's
        explicit guard list overrides skfolio's own permissive behavior;
      - `T < 2` → `PortfolioError`;
      - singular/duplicated-column Σ → `PortfolioError` via the
        `min(eigvalsh(Σ)) <= 1e-12 * max(1.0, max_eig)` guard;
      - non-optimal solver status → wrapped as `PortfolioError` (proven via
        `monkeypatch` on `MeanRisk.fit` -- the box-constrained
        `MeanRisk(..., min_weights=0.0, max_weights=1.0, budget=1.0)`
        problem is always feasible for any covariance that passes the
        eigenvalue guard, so no organic solver failure exists to trigger;
        this proves the wrapping behavior directly instead).
- [x] 5.2 Implement `backend/src/rtb/portfolio/selector.py`:
      `select_portfolio(aligned: AlignedReturns) -> PortfolioAllocation`,
      sole skfolio import site, using the exact API confirmed in task 1.3
      (`MeanRisk(objective_function=..., risk_measure=..., min_weights=0.0,
      max_weights=1.0, budget=1.0, solver="CLARABEL", solver_params={})`);
      own `np.cov(matrix, rowvar=False, ddof=1)` for variance/volatility/
      per-asset risk contribution (not `model.predict()`); weights hygiene
      (fail `w_i < -1e-8`, else clip + renormalize); eigenvalue singular-Σ
      guard; wrap solver status. Run 5.1 to green.

## 6. Demo driver — real end-to-end wiring

Requirement: Demonstration driver with real linkage (spec
`portfolio-selection`).

- [x] 6.1 Write `backend/tests/test_portfolio_demo.py` chaining REAL gates
      (pattern: `test_campaign_integration.py::test_full_happy_path`) for
      2-3 campaigns, each producing one OOS-locked approved package. Used
      3 campaigns/candidates. `record_backtest_result()`'s only requirement
      is a genuine `isinstance(report, BacktestReport)` check, so the
      driver builds hand-built `BacktestReport`/`TesterDeal` objects
      directly rather than driving the fake-compile/fake-backtest-runner
      pipeline `test_campaign_integration.py` uses for its own coverage of
      that same edge -- both are legitimate `BacktestReport` sources.
- [x] 6.2 For each candidate, build a DISTINCT `BacktestReport` (NOT the
      shared `test_storage_ingest.py::_report` fixture reused verbatim —
      identical series across candidates would produce a singular Σ and
      fail closed by design). Vary months/profits per candidate deal set,
      including each report's own leading `type="balance"` deposit deal.
      3 distinct, non-proportional 12-month profit patterns used so the
      3x3 sample covariance is non-singular.
- [x] 6.3 Persist each report via a real `ingest_report()` call and wire
      the resulting non-`None` `IngestResult.backtest_id` through
      `record_oos_result()` — the first test in this codebase to exercise
      that wiring (per design.md note: `record_backtest_result()` does not
      call `ingest_report()` itself).
- [x] 6.4 Drive `list_approved_packages()` →
      `OOSResultRepository.get(campaign.id).backtest_id` →
      `DealRepository.list_for_backtest()` → `build_return_series` per
      candidate → `align_return_matrix` → `select_portfolio`; assert
      weights sum to 1 and a repeat run produces identical weights.
- [x] 6.5 Add a `__main__` entry point to the same test module (or a
      thin sibling script) for a manual, human-readable run of the same
      driver against a tmp SQLite DB. Manually run and verified: prints
      per-asset weight/risk_contribution plus variance/volatility for a
      real tmp-file SQLite DB (`./.venv/Scripts/python.exe
      backend/tests/test_portfolio_demo.py`).

## 7. Import-hygiene / safety-surface test

Requirement: No trade surface; non-invasive dependency (spec
`portfolio-selection`).

- [x] 7.1 Add (or extend, if one exists) a `rtb.portfolio` import-hygiene
      test asserting: no forbidden trade/order symbol
      (`order_send`/`order_check`/`order_calc_*`/`Buy(`/`Sell(`) anywhere
      under `backend/src/rtb/portfolio/`; no import of any
      engine/gate-mutation module; no import of any order-placement path.
      Confirm this is genuinely covered by the existing whole-tree
      forbidden-symbol source-scan test rather than duplicating it — if
      the existing scan already walks the whole tree, this task is a
      targeted assertion that `rtb/portfolio` is included, not a new scan.
      Added `TestPortfolioModuleCoveredByStructuralScan` to
      `test_permissions.py`, mirroring `TestAuditModuleCoveredByStructuralScan`/
      `TestApiModuleCoveredByStructuralScan`: proves `rtb/portfolio` files
      are among the whole-tree-scanned set (not a duplicate scan), proves
      zero forbidden symbols within them, proves no `Capability`/
      `MODE_CAPABILITIES` diff, and proves no import of
      `rtb.campaign`/`rtb.robustness`/`rtb.walkforward`/`rtb.sensitivity`/
      `rtb.tester`/`rtb.permissions`/`rtb.mcp`/`rtb.mt5client`.

## 8. Zero-edit guardrail check

- [x] 8.1 Diff-review (no code change) confirming zero edits touched
      `rtb/analytics/`, `rtb/storage/`, or any engine/gate file; zero
      schema/migration/golden-hash/`Capability` changes were introduced.
      Confirmed: `git diff --stat` for this change touches only
      `pyproject.toml` (dependency line), `backend/tests/test_permissions.py`
      (additive import-hygiene test class), and new files under
      `backend/src/rtb/portfolio/`, `backend/tests/portfolio/`, and
      `backend/tests/test_portfolio_demo.py`. Zero migration files, zero
      `Capability`/`MODE_CAPABILITIES` edits.

## 9. Closing checklist

- [x] 9.1 Full suite green:
      `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q`.
      1348 passed, 1 deselected.
- [x] 9.2 `ruff` clean on all new/changed files. `./.venv/Scripts/python.exe
      -m ruff check backend/` -> All checks passed.
- [x] 9.3 Record changed-line count against the 400-line budget; if
      exceeded, apply the PR1/PR2 split from `design.md`. Exceeded
      significantly (~1.3k changed lines total, dominated by
      `test_portfolio_demo.py`'s real gate-chain wiring) — PR1/PR2
      stacked-to-main split applied (see `Delivery` note above); PR1 alone
      is ~680 lines (models+returns+tests+init), still above the 400-line
      single-PR guideline but matches the pre-declared design.md boundary
      and is the smallest coherent, independently testable slice (returns/
      alignment has zero `skfolio` dependency and is fully unit-tested on
      its own).
- [x] 9.4 Confirm the whole-tree source-scan test and golden-hash tests
      (`test_robustness_golden.py` et al.) are still green and unmodified.
      Both confirmed green in the 9.1 full-suite run; neither file was
      touched by this change (only `test_permissions.py` gained a new,
      additive test class).

## Review Workload Forecast

- Expected diff: ~5-7 new files (`portfolio/__init__.py`, `models.py`,
  `returns.py`, `selector.py`, 3 test files + 1 demo-driver test),
  1 modified line in `pyproject.toml`. Estimated in the ~250-400 line
  range depending on diagnostics/docstring density — within the single-PR
  budget but close enough to the edge that the auto-chain split
  (PR1: models+returns+tests, PR2: selector+demo+dep) should be treated
  as live, not hypothetical.
  **Actual**: ~1.3k changed lines total — the forecast underestimated the
  demo driver's size (`test_portfolio_demo.py` alone is ~550 lines to
  genuinely chain 3 campaigns through every real gate). Auto-chain split
  applied as planned; PR1 shipped standalone at ~680 lines, PR2 (selector +
  demo + dependency + import-hygiene test) is the larger remaining slice.
- Dominant risk signal: **behavior, state, determinism** (deterministic
  QP solver output, fail-closed numeric guards, real gate/ingest wiring)
  → standard-tier review should select `review-reliability` as the
  single dominant lens. No security/auth/payments/shell-integration
  surface is touched, so this does not qualify for hot-path/4R escalation
  by itself — reclassify to 4R only if the final diff exceeds 400 lines.
- No trade/order/Capability/schema/migration/golden-hash change is in
  scope; the import-hygiene task (7) and zero-edit guardrail (8) are the
  cheapest, highest-value checks a reviewer should verify first.
