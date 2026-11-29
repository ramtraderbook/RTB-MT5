# Ordered work units for PI

Apply **core only**, preserving [design requirements](design.md#requirements-acceptance-authority). Estimates count authored additions plus deletions, including tests: they are planning ranges, not permission to exceed scope. No commit/PR action is requested.

## W0 - Verify ownership and live contracts (no UI edits)

- Read all four handoff files and the live target files below. Inspect `git status --short` and targeted diffs; do not treat uncommitted content as yours.
- Establish whether another agent owns any target, especially `App.tsx`, `app.css`, dossier/comparison files, or report chart kit. If uncertain or overlapping, stop that slice, keep others untouched, and ask the coordinating owner for isolation.
- Recheck package scripts, report architecture, API guards, current tests and filenames. Contracts or tests changed since 2026-09-13 outrank this snapshot; record drift before applying a different design.
- Record baseline verification as NOT RUN until actually executed. Do not access DBs, operational artifacts, MT5, or shared services.

## W1 - Campaign context and unambiguous root navigation

**Depends on:** W0. **Covers:** R1, R7. **Estimate:** 180-320 lines.

Existing targets: `frontend/src/pages/CampaignsListPage.tsx`, its `CampaignsListPage.test.tsx`, `frontend/src/App.tsx`, `frontend/src/App.test.tsx`, `frontend/src/styles/app.css`.

- Implement the campaign wireframe with supported identity/state/dates only; search/state filters and 25-row pagination preserve relative response order.
- Retain independent binding wording and failure behavior. No extra per-row endpoints, result counters, or `spec` type assumptions.
- Remove only the duplicate root Evaluation navigation entry. Preserve Campaigns `/`, Reports API anchor, all routes and other menu items; do not touch execution controls.
- Tests: fixture list ordering, zero/many/missing matches, state changes/reset/clamping, long encoded IDs, dates labelled UTC, loading/error distinction, binding independence, unchanged route reachability. Assert request paths/counts do not grow with row count.

**Rollback boundary:** campaign presentation and duplicate menu entry plus their scoped styles/tests; no API rollback. Keep existing binding implementation intact.

## W2 - Outcome-first dossier, with visible caveats

**Depends on:** W1 (ownership already established; no data dependency). **Covers:** R2, R7. **Estimate:** 180-320 lines.

Existing targets: `frontend/src/components/EvaluationDossier.tsx`, `frontend/src/components/EvaluationDossier.test.tsx`, `frontend/src/pages/CandidateDetailPage.test.tsx`, `frontend/src/styles/app.css`.

- Reorder the dossier exactly as the design describes. Keep all professional-summary dimensions and blockers visible, analytical limitation explanations visible, and critical integrity/OOS/search-cost context outside raw disclosure.
- Use native disclosure for raw technical lineage. Retain every currently rendered root/reference/profile/count/attempt/checkpoint and all report groups; no rewrite of `CandidateDetailPage` controls.
- Tests: DOM order, keyboard disclosure, absent summary/evidence/design, conflicting persisted status retained, full limitations before raw hashes, optimization failed/unselectable wording preserved, report catalogue states retained.

**Rollback boundary:** dossier presentation order/disclosure/styles and focused tests. Do not alter or revert other candidate-page behavior.

## W3 - Readable, faithful Monte Carlo axes and legend

**Depends on:** W2. **Covers:** R3, R7. **Estimate:** 220-360 lines.

Existing targets: `frontend/src/components/MonteCarloFanChart.tsx`, its `MonteCarloFanChart.test.tsx`, `frontend/src/styles/app.css`. Read-only contracts: `frontend/src/api/guards.ts`, `frontend/src/api/types.ts`.

- Extend existing geometry with finite x/y ticks and units, unique SVG names/descriptions, and non-color legend keys. Retain existing path-toggle domain, shapes/data and guard validation.
- Preserve current 100-row numeric pagination and path selector, provenance, flat dropout slots and captions; do not replace the numeric equivalent with tooltip-only reading.
- Tests: observed/median styles and band keys, endpoint tick values, artifact unit, negative/constant/single-step fixtures, no axis jump on path toggle, unchanged arrays, maximum 4096-slot fixture, last partial page, all legacy/malformed/unsupported states and transport errors. Do not relax existing guards to accept invalid test fixtures.

**Rollback boundary:** chart annotations/style/legend only and their tests; retain existing persisted fan/chart fallback implementation.

## W4 - Comparison filters and honest report discovery

**Depends on:** W3 (linear execution to avoid parallel writers). **Covers:** R4, R7. **Estimate:** 240-380 lines.

Existing targets: `frontend/src/components/CampaignComparison.tsx`, `frontend/src/pages/CampaignDetailPage.test.tsx`, `frontend/src/styles/app.css`. Proposed new test: `frontend/src/components/CampaignComparison.test.tsx`. Read-only: `frontend/src/api/reports.ts`, `frontend/src/api/types.ts`.

- Add ID/outcome filters, count/reset and 25-row pagination. Derive columns before filtering; preserve original order, missing-value reasons, provenance and units.
- Keep one catalogue fetch per component. Improve loading/error/empty/no-match states without blocking rows. Exact slug matches use `reportHref` and human-readable kind/title.
- Do not add paired selection/link construction; existing row links and global Reports entry remain the supported journey.
- Tests: heterogeneous headers preserved under filters, missing values never imputed, filtered order stable, report loading/error separate from comparison, slug near-match rejected, API-prefixed URL retained, no per-row fetches, pagination/reset/clamp. Keep existing persisted-order regression assertions.

**Rollback boundary:** comparison controls/catalogue presentation/scoped tests/styles; no service or route change.

## W5 - Consistent values and bounded evidence tables

**Depends on:** W2 and W4. **Covers:** R5, R7. **Estimate:** 260-390 lines; split presentation primitive and consumer integration if live diff exceeds this range.

Existing targets: `frontend/src/components/EvaluationDossier.tsx`, its test, `frontend/src/components/CampaignComparison.tsx`, its W4 test, `frontend/src/styles/app.css`. Proposed new files: `frontend/src/components/MetricValue.tsx`, `frontend/src/components/MetricValue.test.tsx`. Keep `frontend/src/components/display.ts` semantic label mappings unchanged unless an additive helper genuinely belongs there.

- Introduce conservative number display with keyboard-accessible raw values, then integrate in dossier metric tables and comparison; preserve thresholds exactly and leave MC's already exact numeric table untouched.
- Add local overflow semantics to changed tables and 25-row pagination to dossier optimization trials. Native markup is preferred; do not create a generic table framework.
- Tests: zero/null/false/string distinction, finite/non-finite defensive display, tiny nonzero and negative values, unknown units, no fraction-to-percent conversion, source and unavailable reasons, exact-value disclosure by keyboard, full trial pagination and prop-change clamping.

**Rollback boundary:** first remove integrations, then remove new helper; scoped CSS/tests only. Do not revert W2/W4 behavior or generated formatting.

## W6 - Generated-report chart accessibility, fixture-verified

**Depends on:** W5. **Covers:** R6, R7. **Estimate:** 500-850 lines total, explicitly divided below. No chart redesign or report data recomputation.

Read existing shared kit, callers and fixtures before each sub-slice. Existing targets: `frontend/report/shared/charts.js`, `frontend/report/shared/base.css`; report callers/tests in `frontend/report/backtest/`, `comparison/`, `grid/`, `walkforward/`, `sensitivity/`, `montecarlo/` (each has `page.js` and `page.test.js`). Proposed new test: `frontend/report/shared/charts.test.js`.

1. **W6a (160-280 lines): names and simple chart access.** Name each SVG from existing heading/copy/options, never a raw host ID. Cover bars/histograms/percentile ladders with existing data and keyboard-description access or bounded equivalent tables. Tests pin values, labels and focus behavior.
2. **W6b (180-300 lines): series and folds.** Cover time series, underwater, paired series and fold timelines through the same access primitive. Keep one shared scale, each series identity, dates/order and original units. Reuse pointer formatting, not a separate metric calculation.
3. **W6c (160-270 lines): matrix/scatter/sensitivity.** Cover monthly/parameter matrices, scatter and degradation curves. Reuse existing DOM table if it exposes every pointer value; otherwise provide equivalent bounded access without thousands of tab stops. Verify missing cells stay missing and visual encodings are unchanged.

Each sub-slice includes its relevant page tests and shared-kit tests, and can stop independently. If existing copy cannot label a value adequately without backend changes, report the blocked primitive rather than adding a new copy contract. Do not regenerate live reports: modified assets affect future generation, while historical files remain unchanged.

**Rollback boundary:** revert each primitive's additive accessible affordance, related callers and tests; preserve existing SVG geometry, palette, formatter and generator. Apply reverse order if the shared affordance has dependents.

## Completion and delivery boundary

Run the applicable checks in [verification.md](verification.md), record actual results per work unit, and report incomplete checks honestly. W6 is not complete if any primitive is still blocked; partial useful delivery may be reported explicitly, not declared full success.

**Forecast:** approximately 1,580-2,620 authored lines including tests, high risk of exceeding a single 400-line review unit. This is not an SDD run and does not authorize PR creation. Keep the named work units independently reviewable; if commits/PRs are later requested, agree their delivery shape before publishing. Conventional commits only, no AI attribution. Do not auto-commit, push, enable reviews, or alter another agent's work to satisfy this plan.
