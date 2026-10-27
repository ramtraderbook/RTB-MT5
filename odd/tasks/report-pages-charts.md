Professional charts and tables for the vanilla report pages
(`frontend/report/final-results/`, `frontend/report/index/`). Worktree
`C:/Users/Administrator/Desktop/RTB-MT5-report-charts`, branch `feat/report-pages-charts` from `main` @ `1d2014d6`.
Brief: `.rtb-oos-visual-check/report-pages-charts/brief.md` (main checkout, read-only). Specs below quote it verbatim.

## Specs

S1. Where to work and the rules (brief section 1) (verbatim):
> - Worktree: `C:/Users/Administrator/Desktop/RTB-MT5-report-charts`, branch `feat/report-pages-charts`,
>   created from `main` at `1d2014d6`. Work ONLY there. Never touch the main checkout
>   (`C:/Users/Administrator/Desktop/RTB-MT5`, other sessions are active in it) and never touch the
>   operator's servers (vite on `[::1]:5183`, `rtb.api` on `127.0.0.1:8010`). Never kill processes by
>   image name. No `git stash`, no `git reset`, no rebase (a worker stashing in a shared worktree
>   caused incident L10 of `odd/tasks/report-pages-ux-audit.md`; baselines come from `git show` into a
>   temp dir).
> - Conventional commits only, no AI attribution, no `Co-Authored-By`. Do not push, do not merge: the
>   orchestrator integrates.
> - ODD is mandatory: explorer agents for mapping, worker agents for implementation, verify agents
>   for verification, each with the model assigned in your configuration. Do not do inline what
>   belongs to those roles. Create `odd/tasks/report-pages-charts.md` before the first code change.
> - Every artifact (code, CSS, tests, commit messages, ODD document) is in English. The USER-FACING
>   copy of both pages stays in Spanish, neutral register, exactly as today unless a spec below says
>   otherwise.
> - Scope: `frontend/report/final-results/`, `frontend/report/index/`, `frontend/report/shared/`
>   (only if a shared primitive genuinely serves both pages), the asset allowlist in
>   `backend/src/rtb/api/final_results_report.py`, its test
>   `backend/tests/test_api_final_results_report.py`, `backend/src/rtb/reporting/index_page.py`
>   (skeleton/styles only, never copy keys), `frontend/package.json` + `package-lock.json` (section
>   3), and the ODD document. OUT of scope: `frontend/src/` (React shell), every other backend module,
>   the API payloads, the database.
> - No AG Grid, no Plotly, no other new runtime dependency on these pages. The ONLY library admitted
>   is Lightweight Charts 5.2.1 (section 4). Reason: `/reports/final-results.html` is served with
>   `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self'; connect-src
>   'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'`
>   (`backend/src/rtb/api/routes/reports.py:230-234`). Libraries that inject `<style>` elements or
>   inline `style=` attributes are silently broken by it. Lightweight Charts renders to canvas and
>   injects no CSS, so it passes.
> - No inline `style=` attributes anywhere in final-results markup (pinned by `heatmap.test.mjs`).
>   Dynamic values go through classes, data attributes or CSSOM `style.setProperty`.
> - No measured value is recomputed, interpolated or fabricated. Every number, caveat, provenance and
>   honesty text rendered today must survive (section 7). Improve presentation; never remove
>   information.

S2. Operator request (brief section 2) (verbatim):
> > Quiero gráficas, tablas más profesionales, más bonitas, más completas, sin perder o confundir la
> > data que mostramos y que todo quede funcional, sea operativo, sea entendible, tenga mejor
> > estética visual.
> Priority: `http://127.0.0.1:8010/reports/final-results.html` first and foremost;
> `http://127.0.0.1:8010/reports/index.html` second. The operator asked for Lightweight Charts
> (interactive curves: zoom, pan, crosshair, tooltips, clear IS/OOS distinction, light and dark theme).

S3. Dependencies context (brief section 3) (verbatim):
> The main checkout carries UNCOMMITTED edits in `frontend/package.json` and `frontend/package-lock.json`
> adding `ag-grid-community`, `ag-grid-react`, `lightweight-charts`, `plotly.js`, `react-plotly.js`.
> A partial install of them broke vite's rolldown binary once; `npm ci` repaired it. Decision: record
> them exactly as the operator left them, so the clean clone builds and the main checkout converges on
> merge.

S4. D1 (verbatim):
> D1. Copy `C:/Users/Administrator/Desktop/RTB-MT5/frontend/package.json` and
>     `.../frontend/package-lock.json` over the worktree's copies (read the main checkout, never write
>     to it). Run `npm ci` in `<worktree>/frontend`; it must exit 0 with the lock unchanged.

S5. D2 (verbatim):
> D2. Commit as `chore(frontend): record charting and grid dependencies`. Nothing imports AG Grid or
>     Plotly in this branch; they are kept for the React track that the orchestrator will brief later.

S6. Slice 1 baseline facts (verbatim):
> Baseline facts (`frontend/report/final-results/charts.mjs`, 242 lines): `renderRunChart` (`:239`,
> balance pane + drawdown pane), `renderMiniChart` (`:240`, catalogue cards), `renderCombinedChart`
> (`:241`, IS and OOS on one time axis with a `reset-marker` and "Inicio OOS" label). All SVG via
> `createElementNS`. Samples: `run.balance.samples[] = {time_utc, balance, drawdown}`,
> `run.capital.{initial, derived, source}`, options `currencyLabel`, `clockLabel`, `dateFormatter`,
> `phase`. IS/OOS by phase (`is-path`/`oos-path`, `:211`), never by verdict. Colors only from CSS
> tokens: IS `--balance`, OOS `--comparison`, drawdown `--drawdown`, capital `--axis`, reset/crosshair
> `--heading`, grid `--grid`, ticks `--muted` (`page.css:2-26`). Interaction today: pointer/touch
> nearest-sample, synced crosshair across panes, keyboard ←/→ Home/End Esc, `<output aria-live>`
> readout with `dataset.sampleTime` (`inspection()` at `:87`).

S7. C1 (verbatim):
> C1. Vendor `frontend/node_modules/lightweight-charts/dist/lightweight-charts.standalone.production.mjs`
>     (198 KB, bundles `fancy-canvas`; the non-standalone `.mjs` imports `fancy-canvas` externally and
>     is NOT usable) as `frontend/report/final-results/vendor-lightweight-charts.mjs`, byte-identical.
>     Add a header-free copy (do not edit the file). Add `"vendor-lightweight-charts.mjs"` to
>     `FINAL_RESULTS_ASSETS` (`backend/src/rtb/api/final_results_report.py:26-39`). The closure walk in
>     `backend/tests/test_api_final_results_report.py:98-136` must keep passing (every reachable import
>     allowlisted and byte-identical to disk). Add a test that the vendored file's sha256 equals the
>     `node_modules` build's sha256 for version 5.2.1, so a silent edit or version drift is caught.

S8. C2 (verbatim):
> C2. `renderRunChart` and `renderCombinedChart` move to Lightweight Charts. `renderMiniChart` STAYS
>     SVG (25+ cards per page, no interactivity needed; its tests in `charts.test.mjs` and
>     `catalogue.mjs` wiring are unchanged).

S9. C3 (verbatim):
> C3. Dependency injection for testability: `charts.mjs` must not import the vendor module at top
>     level. Export `configureCharts({ createChart, LineSeries, AreaSeries, LineStyle,
>     createSeriesMarkers, ... })` (or an equivalent single setter) that `page.js` calls once with the
>     real exports from `./vendor-lightweight-charts.mjs`. jsdom has no canvas: unit tests inject a
>     fake that records `createChart` options, `addSeries` calls, `setData` payloads, `createPriceLine`,
>     markers and `applyOptions`, and assert on the recorded calls. If the factory was never
>     configured, render the existing "no se fabrica una curva combinada"/unavailable messages and the
>     `<output>` readout from data, never throw.

S10. C4 (verbatim):
> C4. Chart composition (v5 API): one `createChart(container, {autoSize: true, layout, grid,
>     crosshair, timeScale, rightPriceScale, localization})` per run chart; balance as `AreaSeries`
>     (line + faint fill, IS color `--balance`) in pane 0; drawdown as `AreaSeries`/`LineSeries` in pane
>     1 (`--drawdown`, inverted sense kept exactly as today: drawdown is a positive magnitude below the
>     curve, negative values displayed as they are today). Capital initial as a `createPriceLine` on
>     the balance series with the Spanish title used today ("Capital inicial"; keep "derivado" wording
>     rules from `charts.mjs` when `capital.derived`). Time axis in UTC seconds from `time_utc`; when
>     the run uses the wall-clock surrogate (`reportedCalendarInstant`, `:29`) keep the same rule and
>     the same `clockLabel` disclosure.

S11. C5 (verbatim):
> C5. Combined view: IS and OOS are two series on the same chart. OOS uses `lineStyle: LineStyle.Dashed`
>     and `--comparison`; IS solid `--balance`. The "Inicio OOS" boundary is a series marker on the
>     first OOS sample (text "Inicio OOS") plus a vertical reference drawn by the v5 primitives API or
>     an extra one-point series; it must be visible in both themes. `comparableCurveUnits`
>     (`page.js:1310`) and the equal-initial-capital rule decide whether a combined chart is drawn;
>     otherwise two separate charts, exactly as today. Dashes remain reserved for OOS only
>     (`palette.test.mjs` rule).

S12. C6 (verbatim):
> C6. Theme: chart colors are read at render time with
>     `getComputedStyle(document.documentElement).getPropertyValue(...)` from the existing tokens
>     (`--balance`, `--comparison`, `--drawdown`, `--axis`, `--heading`, `--grid`, `--muted`,
>     `--text`, `--paper`). Only tokens whose value is a plain hex literal may feed the chart (the
>     palette test enforces hex for those). A `MutationObserver` on `html[data-theme]` re-applies
>     chart options when the theme toggles, without re-fetching data. Never hardcode a hex in JS.

S13. C7 (verbatim):
> C7. Accessibility parity: canvas has no DOM text, so keep the `<output aria-live>` readout driven by
>     `subscribeCrosshairMove`, keep keyboard ←/→ Home/End Esc moving the crosshair
>     (`chart.setCrosshairPosition`/`clearCrosshairPosition`), keep focusable chart containers with
>     `role="img"` + `aria-label` naming phase, currency and sample count, and keep the Spanish
>     legend (IS solid / OOS dashed / capital / reset) as HTML next to the chart. Add a visually
>     hidden data summary (first/last sample date, final balance, max drawdown) so screen readers
>     get the facts the canvas hides.

S14. C8 (verbatim):
> C8. Interaction the operator asked for: wheel/pinch zoom, drag pan, `fitContent()` on load, a
>     "Restablecer zoom" button, crosshair tooltip with date (via `dateFormatter`/`formatSpanishDate`),
>     balance, drawdown and phase. `handleScale`/`handleScroll` enabled; `kineticScroll` off on touch
>     to not fight page scroll.

S15. C9 (verbatim):
> C9. Sizing: `autoSize: true` replaces the manual `ResizeObserver` re-render. Heights: balance 320,
>     drawdown 150; under 480 px 240/120. Pane separator visible. No horizontal page overflow at 320,
>     390, 768, 1440 px.

S16. C10 (verbatim):
> C10. Tests. Rewrite the SVG-geometry pins that no longer apply (`charts.test.mjs` run-chart cases;
>     `page.test.mjs:1235-1256,1282`; `palette.test.mjs` DOM checks for `.balance-path`,
>     `.chart-marker`, `svg[tabindex]`) into fake-factory assertions: series count and order, IS/OOS
>     colors resolved from the tokens, OOS dashed and IS solid, price line at `capital.initial`,
>     marker text "Inicio OOS" on the first OOS sample, readout text after a simulated crosshair move
>     and after keyboard navigation, theme re-apply on `data-theme` change, unavailable-data message
>     unchanged. The palette validator (`palette.test.mjs`) keeps every contrast/ΔE rule; only its DOM
>     selectors change. Do not delete a test without replacing the behaviour it pinned; record each
>     replacement in the ODD log.

S17. C11 (verbatim):
> C11. `index.html` of final-results keeps `data-theme="dark"` pre-script default, `theme.js` before
>     the stylesheet and no inline script (`refinement.test.mjs:82-85`). The vendor module is loaded
>     only through `page.js` imports (module graph), never a second `<script>` tag.

S18. C12 (verbatim):
> C12. CSS consolidation: `page.css` restates chart rules at `:75`, `:128-133`, `:273`, `:552-553`,
>     `:630-634`. Remove the SVG run-chart rules that no longer apply and keep the mini-chart rules;
>     rerun the regex-based CSS tests after.

S19. Slice 2 baseline anchors (verbatim):
> Baseline anchors: detail render `renderDetail` (`page.js:1407`), `runCard` (`:1294`),
> `primarySummaryCards` (`:1245`), `summaryTablesHtml` (`:1263`, three tables at `:1149`),
> `phaseSnapshotHtml` (`:424`), `comparisonSectionHtml` (`:784`, IS/OOS comparison via
> `comparability.mjs`), phase cards (`:1333`), strategy presentation (`presentation.mjs:386`), journey
> (`presentation.mjs:370`): heatmap `optimization()` (`:84-123`, `bindHeatmapNavigation` `:405-441`,
> CSSOM `--magnitude`), sensitivity `sensitivity()` (`:154`), walk-forward `walkForward()` (`:171`),
> Monte Carlo `monteCarlo()` (`:176-366`, quantile strip `:180-192`, distribution table). Catalogue
> `renderCards`/`card`/`appendCards` (`:1069/:1034/:1084`), mini charts via `catalogue.mjs`.

S20. T1 (verbatim):
> T1. Tables (summary tables, phase snapshot groups, IS/OOS comparison, sensitivity point table,
>     historical records): one shared table idiom in `page.css`: `font-variant-numeric: tabular-nums`,
>     right-aligned numerics, sticky `<thead>` inside an `overflow-x: auto` wrapper (tables may be
>     wider than the viewport; the page body never scrolls horizontally), zebra rows, `<caption>` kept,
>     units in the header not repeated per cell, soft sign tint for money/percent deltas using the
>     existing `--positive-ground`/`--negative-ground` + `--green`/`--red` tokens (text contrast ≥ 4.5
>     on the tint; validator-checked), and a neutral cell for `null`/unavailable with the current
>     Spanish wording. Vanilla JS column sorting for the sensitivity point table and historical records
>     only: header `<button>` with `aria-sort`, numeric-aware, stable, default order unchanged; the
>     sort never reorders the IS/OOS comparison rows (their order is the comparison policy's).

S21. T2 (verbatim):
> T2. IS/OOS comparison section: the two columns side by side with a delta column that states
>     direction with words and sign (more drawdown is worse); honesty rows from `comparability.mjs`
>     (refusals, window overlap, "no equivale a pruebas fallidas", "no hay umbral ni veredicto")
>     rendered as callouts, verbatim. No winner badge, no aggregate verdict.

S22. T3 (verbatim):
> T3. KPI cards (`primarySummaryCards`): 8 cards keep their fields; add unit, sign-aware tint and the
>     source of the value (`snapshot.summary` vs `documented_metrics` vs scalar archive) as a small
>     provenance label, consistent with the current disclosures.

S23. T4 (verbatim):
> T4. Optimization heatmap: keep the HTML table + CSSOM magnitude approach and the single-hue scored
>     tint (`--scored-hue`, 13 % base, pinned). Add: a gradient legend bar with min/max score labels
>     derived from the rendered cells, the cell's net/score shown as text at ≥ 768 px (no inline
>     style), axis titles with parameter names, a distinct outlined marker for the selected cell, and
>     the excluded/unscored/unmeasured legend. Hover and focus evidence card, roving tabindex and the
>     `data-magnitude` contract stay (`heatmap.test.mjs`). The `.optimization-points` fallback for
>     non-2D grids gets the same visual idiom as a list.

S24. T5 (verbatim):
> T5. Monte Carlo: there is NO fan, cone or path data in this payload (`result_json` percentiles and
>     the `distribution` block only) — do not draw one and keep "Percentiles persistidos, no una
>     distribución reconstruida." verbatim. Replace the 400x80 quantile strip by a per-metric SVG
>     ladder: one row per `distribution.value.metrics[]` entry with its quantile levels as dots on a
>     shared normalized axis, `original` as a distinct marker and `worst_observed` as the end marker,
>     labelled; profit p10/p50/p90 and dd p50/p80/p90/p95 from `result_json` drawn the same way; the
>     risk policy and cost stress tables keep every label (their Spanish labels are pinned verbatim
>     against `copy_es.py` by `backend/tests/test_reporting_index_stages.py:173-191`, so do not reword
>     them). Keep `defined/evaluated/unavailable` counts visible. Inline SVG strings are fine; use
>     presentation attributes and classes, never `style=`.

S25. T6 (verbatim):
> T6. Evidence bars (sensitivity, walk-forward): explicit zero line, bars colored by sign
>     (`--green`/`--red` tokens), value label on each bar, baseline marker and `robust_point_fraction`
>     / `profitable_fold_fraction` as a headline next to the chart, fold windows as axis labels in
>     Spanish dates. Bars with `null` metrics are drawn as an explicit "sin dato" slot, never as zero.

S26. T7 (verbatim):
> T7. Catalogue: card redesign with verdict badge, asset/timeframe eyebrow, 4-KPI row (net, return/DD,
>     DD %, opened operations), the SVG mini chart, source label and recorded date; group headers
>     sticky within the catalogue; filter bar as a compact toolbar with the existing selects, search
>     and "Limpiar filtros"; counters as KPI tiles; coverage warnings as a callout. Behaviour pinned
>     by `page.test.mjs` stays: `aria-labelledby` cards, `Reintentar`, `appendCards` merging without
>     rebuilding existing cards, focus to the first new card, whole-card navigation.

S27. T8 (verbatim):
> T8. Detail page layout: section nav sticky at ≥ 1024 px, consistent spacing scale, headings
>     hierarchy h2/h3 only, `max-width` for prose, phase selector as a segmented control
>     (`data-view` buttons stay). Light and dark both verified.

S28. T9 (verbatim):
> T9. Palette: keep the validated tokens; any new color is added to `page.css` as a hex token, covered
>     by `palette.test.mjs` rules (contrast, ΔE, chroma) and verified with the project's dataviz
>     validator in both themes. Pinned dark surfaces (`--ground #0c1520`, `--paper #142131`,
>     `--surface #1a2b3e`, `--navy`, `--positive-ground`, `--negative-ground`) stay as they are.

S29. Slice 3 baseline (verbatim):
> Baseline: generated by `backend/src/rtb/reporting/index_page.py:236-277` with inlined
> `shared/tokens.css`, `shared/base.css`, `index/page.css`, `shared/format.js`, `charts.js`,
> `criteria.js`, `snapshot-renderer.js`, `index/page.js` (930 lines, DOM APIs only, no innerHTML, no
> charts). No CSP on this route, but the page must stay SELF-CONTAINED (works from `file://`) and keep
> the load order of the shared globals; match the existing code style of `shared/*.js`. Copy comes
> from `D.copy` via `F.applyCopy`/`F.label` and is pinned by `test_reporting_index_stages.py`; never
> add or rename a copy key. Rows carry scalar metrics only (`profit_factor`,
> `return_to_max_drawdown`, `max_drawdown_percent`, `max_stagnation_days`, `trade_count`,
> `search_cost`, optional `monte_carlo`), so there is no series to chart.

S30. I1 (verbatim):
> I1. Masthead KPI tiles computed from the rows the page already holds: total reports, pipeline vs
>     exploratory counts, candidates, latest generation time. Counts only; no verdict is invented
>     (rows carry no verdict).

S31. I2 (verbatim):
> I2. Table idiom from T1 (tabular numerics, sticky header, zebra, sign tint on metric columns using
>     `tokens.css` `--good-ink`/`--crit`/washes, `overflow-x` wrapper) applied to every block table.
>     Provenance badge (pipeline/exploratory) as a visible chip, not only a block heading.

S32. I3 (verbatim):
> I3. Vanilla sorting on metric columns within a block (`aria-sort` buttons), default order
>     unchanged (newest first).

S33. I4 (verbatim):
> I4. The stage/origin filters, "Qué mide cada columna" definitions, `aria-describedby`, legend and
>     live refresh behaviour stay; restyle as a toolbar and a collapsible definitions panel.

S34. I5 (verbatim):
> I5. Monte Carlo distribution and cost tables (`page.js:584,631-830`) get the T1 idiom and, where a
>     quantile ladder exists in the row, the same SVG ladder idiom as T5 (shared primitive in
>     `shared/charts.js` is acceptable if both pages use it; otherwise keep it page-local).

S35. I6 (verbatim):
> I6. `frontend/report/index/page.test.js` and the Python index tests stay green; add tests for the
>     KPI tiles and the sort.

S36. Must stay green (brief section 7) (verbatim):
> - Vitest from `<worktree>/frontend`:
>   `RTB_U4B_REOPEN_PROOF_CORE=C:/Users/Administrator/Desktop/RTB-MT5-report-charts/backend/tests/fixtures/reopen_proof/u4b-reopen-proof-core.json npm test`
>   (that FILE PATH; `=1` fails 18 tests). Baseline on main: 1329 passed / 7 skipped (whole suite).
>   `npm run lint` (one known warning at `report/shared/snapshot-renderer.js:283`). `npm run build`.
> - Backend, with the MAIN checkout's interpreter run from the worktree root (the worktree has no
>   `.venv`; `pyproject.toml` `pythonpath` puts the worktree's `backend/src` first):
>   `C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q
>   backend/tests/test_api_final_results_report.py backend/tests/test_reporting_index_stages.py
>   backend/tests/test_backtest_snapshot_read.py` and
>   `C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m ruff check backend`.
>   Two failures are PRE-EXISTING on main (`test_report_metrics_sidecar
>   embedded_row_has_the_api_response_shape`, `test_reporting_variant_wiring
>   row_and_the_response_agree_field_for_field`, extra `monte_carlo` key); do not fix them, say so.
> - Honesty strings verbatim (grep before and after): "Percentiles persistidos, no una distribución
>   reconstruida.", "La comparación requiere ambas series persistidas; no se fabrica una curva
>   combinada.", "Se conservan las métricas disponibles; no se fabrica una curva combinada.", "No hay
>   muestras vinculadas; no se fabrica una curva combinada.", "Solo se muestra la serie disponible; no
>   se reconstruye la fase ausente.", "Distribución no registrada", "Cada columna se resume por
>   separado; una fila no es una simulación conjunta.", "Peor racha observada en las simulaciones
>   registradas; no es un máximo garantizado.", "no equivale a pruebas fallidas", "no hay umbral ni
>   veredicto", "Inicio OOS", "línea fina continua: capital inicial".
> - `theme.js` meta `theme-color` literals `#ffffff`/`#142131` and first-visit `prefers-color-scheme`
>   (`theme.test.mjs`) unchanged. `index_page.py` theme-color `#eef0f2`/`#0e1013` unchanged.
> - Escaping: the page has innerHTML sinks (`page.js:999,1014,1018,1072,1094,1098,1413,1428,1503`;
>   `charts.mjs:177`). Every interpolated string from the API goes through the existing escape
>   helpers; add a test per new template that a `<script>` in `display_name` renders as text.
> - After changing report JS, the operator's `rtb.api` must be restarted to serve it; you never
>   restart it. Your acceptance uses your own API instance (section 8).

S37. Browser acceptance (brief section 8) (verbatim):
> Repeat the L17 recipe of `odd/tasks/report-pages-ux-audit.md`: copy `research.db` to a temp dir and
> open it read-only, start `rtb.api` from the WORKTREE code on port `8011` (`--db <temp copy>
> --registry config/terminals.yaml --reports-root C:/Users/Administrator/Desktop/RTB-MT5/backend/var/reports`,
> read-only use; never the live DB, never port 8010), regenerate the index HTML with the branch code
> into a temp dir and serve it via `route.fulfill` or a static file. Playwright (`PLAYWRIGHT_VITE_PORT`
> not needed here): both themes, widths 320/390/768/1440, `document.documentElement.scrollWidth <=
> clientWidth`, zero console errors and zero CSP violations (listen for `securitypolicyviolation`),
> axe default rules `violations: []`, chart canvas present with non-zero size, wheel zoom changes the
> visible range and "Restablecer zoom" restores it, keyboard navigation updates the readout, theme
> toggle recolors the chart, heatmap 1 tab stop, catalogue "Cargar más" appends. Screenshots under
> `<worktree>/.acceptance-screenshots/<slice>/` (untracked, do not commit). Stop your API and remove
> the temp DB when done.

S38. ODD document, order and deliverable (brief section 9) (verbatim):
> `odd/tasks/report-pages-charts.md` with S-items quoting this brief's spec lines verbatim, the task
> table (ID | specs | route | status | commit) and a log L1..Ln with RED/GREEN evidence per task.
> Order: D1-D2, then slice 1 (C1-C12), then slice 2 (T1-T9), then slice 3 (I1-I6), then a closure
> entry with the full verification of section 7 and 8. Report to the orchestrator after EACH slice
> with: commits, test counts (vitest, backend), lint, palette validator output in both themes, axe
> and CSP results, screenshots path, and anything you could not verify. Do not start slice 2 before
> the orchestrator reviewed slice 1. Commit granularity: `chore(frontend)`, `feat(report)`,
> `style(report)`, `test(report)`, `docs(odd)`, `fix(report)` when acceptance finds something.

S39. C13, orchestrator review of slice 1 (verbatim):
> (3) Eje de tiempo: NO APROBADO como está, y hay un segundo problema relacionado en charts.mjs:304-307: las muestras que comparten el mismo segundo se colapsan en un solo punto dibujado, así que el canvas pierde puntos (y puede ocultar el drawdown más profundo) aunque el teclado los conserve. Corrección C13, acotada, ANTES de la slice 2: usar el ordinal de la muestra como coordenada horizontal (una posición por muestra, sin colapsar ninguna), con timeScale.tickMarkFormatter y localization.timeFormatter que muestren la fecha/hora real de cada muestra con el dateFormatter existente y el reloj conservado; el readout y el crosshair siguen mostrando la marca temporal exacta. Si los formatters no alcanzan, createChartEx con un IHorzScaleBehavior propio es la alternativa aceptada. Agregar un rótulo visible debajo de los títulos de los paneles: 'Eje horizontal: una posición por muestra (operación cerrada); no es proporcional al tiempo calendario.' y la misma idea en el aria-label. En la vista combinada el marcador 'Inicio OOS' va en la primera muestra OOS. Tests RED/GREEN: fixture con dos muestras en el mismo segundo (ambas dibujadas y ambas alcanzables por teclado) y fixture con hueco largo IS a OOS. Mismo flujo ODD: explorer si hace falta, worker, verify (vitest, lint, build, ruff, paleta, axe/CSP en navegador real por los cuatro anchos y dos temas, screenshots en .acceptance-screenshots/slice-1/v3).

S40. C14, slice 1 closure decisions (verbatim):
> Decisiones: (1) Rótulos del eje: SÍ, fecha y hora HH:MM en los ticks, con el reloj conservado que ya figura en el título del panel; ajustá tickMarkMaxCharacterLength para que no se corten. (2) Test de regresión extra del verify: SÍ, agregalo (muestras desordenadas, empates exactos y dentro del mismo segundo, ceros, valores faltantes, orden de fase en el readout). (3) Overflow del índice a 320/390/768: de acuerdo, es previo y queda para la slice 3 como S31. Hacé (1) y (2) como cierre de la slice 1 con RED/GREEN y commit propio, sin otro verify completo: alcanza vitest + lint.

S41. Slice 2 authorization (verbatim):
> Luego AUTORIZO la slice 2, T1 a T9 del brief (sección 5): tablas con el idioma común, callouts de comparación IS/OOS, tarjetas KPI, leyenda y valores del heatmap, escalera Monte Carlo, barras de evidencia, tarjetas del catálogo, layout y paleta. Mismas reglas: ODD con explorer/worker/verify y sus modelos asignados, sin recomputar ni fabricar datos, textos de honestidad intactos con los mismos conteos, cero style= inline, copy de usuario en español neutro, artefactos en inglés, commits convencionales sin atribución de IA, aceptación en navegador real con CSP estricta en los dos temas y los cuatro anchos, axe cero violaciones, screenshots en .acceptance-screenshots/slice-2/. Frená con el reporte de la slice 2; no empieces la slice 3.

S42. F4, detail verdict badge (verbatim):
> (2) CORRECCIÓN F4 (S42) antes de la slice 3: la cabecera del detalle (page.js:1452) sigue llamando badge(payload.verdict), que etiqueta cualquier veredicto no aprobado como 'Rechazada para demo'; el mismo resultado sin veredicto diría 'Veredicto no documentado' en el catálogo y 'Rechazada para demo' en el detalle. Aplicar en el detalle la misma regla que cardBadge (approved/rejected -> badge; otro/ausente -> 'Veredicto no documentado'), test-first (RED con el detalle actual), sin tocar la copy de approved/rejected. Checks: vitest + lint. Commit fix(report).

S43. Extra boundary test and bare zero line decision (verbatim):
> (3) ADOPTAR el test extra del verificador evidence-null-boundaries.test.mjs (baselines 10/-10/0/null), mismo tratamiento que los anteriores; commit test(report). (4) DECISIÓN: la línea cero desnuda cuando no hay métrica finita ni baseline se mantiene dibujada: es una referencia, no un dato, y 'sin dato' ya declara la ausencia. Registrar.

S44. Slice 3 authorization (verbatim):
> (5) AUTORIZADA la slice 3 (I1-I6) con S31 obligatorio: el índice mide 1030 px a 320/390/768; debe quedar sin desborde horizontal en ambos temas y los 4 anchos, con tablas dentro de su propio wrapper overflow-x. Restricciones: copy pinned por test_reporting_index_stages.py intacta, sin reformular textos, assets inlined como hoy, sin atributos style=, sin recomputar métricas, sin inventar veredictos (las filas no traen veredicto), KPI del masthead solo conteos. ODD: explorer -> workers -> verify con navegador real en ambos temas y 4 anchos, capturas en .acceptance-screenshots/slice-3/. Orden: F4, test extra, luego slice 3. Frená con el reporte de la slice 3; no empieces el cierre.

S45. B1 candidates tile, amendment to S29 (verbatim):
> (1) B1 / S45. Enmienda a S29: autorizo exactamente DOS claves de copy nuevas, ambas SOLO en _INDEX_ACCESSIBILITY_COPY (backend/src/rtb/reporting/index_page.py:213), nunca en COPY ni en los dicts de Monte Carlo compartidos con otras páginas. Clave 1: index_kpi_candidates = "Candidatos". El tile cuenta grupos de candidato distintos (los que hoy llevan la insignia de fase "Candidato"; los grupos de diseño NO cuentan), sobre el listado completo, igual que los otros tiles. Resultado: 5 tiles. Test primero: pin en test_reporting_index_stages.py de que la página embebe las dos claves nuevas y de que ninguna clave existente cambió; en page.test.js el test de 5 tiles del verificador (candidate count 2 en la fixture). Ruff + pytest del módulo.

S46. Index ladder axis note (verbatim):
> (2) S46. Clave 2: index_mc_ladder_note = "La posición usa el rango propio de cada fila y solo es dibujo: los valores impresos son los registrados." (idéntica a final-results/presentation.mjs:457). Se muestra como leyenda del grupo de escaleras del índice, una vez por bloque mc-distribution, vía F.label. Test en page.test.js. Mismo commit que (1): feat(report): count candidates and disclose the ladder axis on the index.

S47. Responsive definitions panel (verbatim):
> (3) S47. Panel de definiciones: default responsivo. Abierto por defecto desde 768 px; cerrado por defecto debajo de 768 px (matchMedia en el primer render, una sola vez; el toggle del lector sigue sobreviviendo re-renders como hoy). Debajo de 768 px la descripción llega a AT por el title del th y del botón de orden, que ya existe. Test primero en jsdom (stub de matchMedia para ambos lados) y verificación en Chromium real a 320 (cerrado, title resuelve) y 1440 (abierto, aria-describedby resuelve en el árbol de accesibilidad). Commit fix(report): collapse the index definitions below 768px.

S48. Cost label words test replaces cost-layout test (verbatim):
> (4) S48. Adopto cost-label-words.test.js del verificador y REEMPLAZA a cost-layout.test.js (es superconjunto; no quiero dos tests de Chromium para lo mismo). Condición: si el ejecutable de Chromium de Playwright no existe, el test se marca skipped con el motivo explícito en el mensaje; en esta máquina debe correr. Commit test(report): check every index cost label word in real Chromium.

S49. F5 recorded verdict row (verbatim):
> (5) S49 = F5. final-results/page.js:1365: la fila "Veredicto" de recordedSummary aplica la misma regla que badge(): "approved" -> Aprobada para demo, "rejected" -> Rechazada para demo, cualquier otro valor o ausente -> "Veredicto no documentado". Nunca se deriva. Test primero (approved, rejected, absent, null, "pending"), vitest + lint. Commit fix(report): show undocumented recorded verdicts as such.

S50. Order and V8 (verbatim):
> Orden: (5), (1)+(2), (3), (4), cada uno con su worker ODD y commit propio; después un verify completo V8 (S36, S37 ambos temas y los 4 anchos, copy pinned, honestidad vs main, valores de las 1524 filas, axe, CSP, file:// sin red, screenshots en .acceptance-screenshots/slice-3/v8/). Las capturas siguen SIN trackear; no se commitean PNG. Frená con el reporte de V8; el cierre sigue sin autorizar.

S51. F6 unique summary region names (verbatim):
> (1) S51 = F6, landmark-unique: se corrige ANTES del cierre; S37 pide axe sin violaciones y no acepto deuda en accesibilidad cuando la corrección no requiere copy nueva. Causa confirmada en final-results/page.js:1316: summaryTables() genera role=region con aria-label "<label>: métricas locales" y se invoca para el resumen histórico y para el nativo, así que dos regiones comparten el nombre. Fix: summaryTables() recibe el rótulo del panel anfitrión (el texto del h2 que YA existe en cada panel, histórico y nativo) y compone el nombre accesible con ese contexto, por ejemplo "<h2 anfitrión> · <label>: métricas locales"; alternativa equivalente: aria-labelledby apuntando al heading del panel anfitrión y al h3 propio. Sin claves de copy nuevas, sin cambiar el texto visible, sin tocar valores. Test primero en page.test.mjs: renderizar un detalle con resumen histórico y nativo y afirmar que todos los nombres accesibles de las regiones son distintos (RED con el código actual). Verificación en Chromium real con el artefacto histórico 20260805-xauusd-h4-macd-rsi-c001 en los dos temas: axe [] incluyendo landmark-unique. Commit fix(report): give each summary table region a unique accessible name.

S52. Adopt the V8 verifier test (verbatim):
> (2) S52: adopto v8-verifier.test.mjs tal como está. Commit test(report): pin that the header badge and recorded row read their own verdict.

S53. Closure authorization (verbatim):
> (3) S53, cierre AUTORIZADO después de (1) y (2) y de un verify acotado V9 (vitest completo, lint, build, ruff, pytest de los módulos de reporting, axe en final-results con el artefacto histórico real en los dos temas y 4 anchos, honestidad vs main, copy pinned). Cierre = cerrar el documento ODD (log, tareas, lista final de commits de la rama desde 1d2014d6 con una línea cada uno, evidencia y limitaciones) y un reporte final de la rama para mí. Las capturas .acceptance-screenshots/ quedan SIN trackear: no se commitea ningún PNG. NO hagas merge, NO toques main, NO reinicies ningún servidor: la integración es mía y necesita autorización del operador. Frená con el reporte final.

S55. J1 (verbatim):
> J1 (S55, confirmado por 3 jueces) charts.mjs:553 / page.js:1456,1472: antes de reemplazar innerHTML de #detail y #runview, page.js debe liberar todo chart vivo bajo ese host: exportá desde charts.mjs una función disposeCharts(root) que recorra los elementos con _chartDispose dentro de root y los invoque; llamala en show()/renderDetail y en la ruta de error de 1547. Test: render + reemplazo de host => chart.remove() invocado y observer desconectado, sin esperar cambio de tema. Commit fix(report): dispose charts when their host is replaced.

S56. J2 (verbatim):
> J2 (S56, 2 jueces) index/page.js:177: F.kpis con padTo 8 (llena filas completas a 1, 2 y 4 columnas); test de que el grid no deja celdas vacías con 5 tiles. Commit fix(report): pad the index KPI grid.

S57. J3 (verbatim):
> J3 (S57, 3 jueces, honestidad) charts.mjs:306-356: el total del aria-label cuenta solo las muestras dibujadas (entries con fecha legible) y, si se descartaron muestras, el aria-label y el resumen oculto lo declaran: "N muestras persistidas sin fecha legible excluidas del dibujo y del resumen". Nunca se interpola ni se inventa una fecha. Test con una muestra 'garbage' (caso del juez: 3 persistidas, 2 dibujadas, dd -50 excluido declarado). Commit fix(report): state excluded samples in the chart label and summary.

S58. J4 (verbatim):
> J4 (S58, 2 jueces) page.js:1282 primarySummaryCards: el nivel de encabezado lo decide el caller (h2 en #resultado, h3 dentro de phaseCard 1379 y de la tarjeta histórica 1331 donde el padre es h2/h3 según corresponda); test que recorre los tres contextos y afirma que ningún encabezado salta ni sube de nivel respecto a su contenedor. Commit fix(report): keep summary headings inside their card outline.

S59. J5 (verbatim):
> J5 (S59, verificado por el orquestador) page.js:637 DELTA_JUDGMENT_WORDS y el tinte sign-positive/sign-negative del delta IS/OOS contradicen el aviso previo a la rama "no hay umbral, mejora, ventaja ni veredicto" (page.js:813). Decisión: quitar las palabras y el tinte del delta; la dirección declarada de cada métrica queda SOLO como texto de definición de la columna/métrica (por ejemplo en el title o en la definición ya existente: "para este indicador un valor más alto se lee como favorable"), nunca pegada al delta de una fila. METRIC_DIRECTION/deltaReading pueden quedar como dato sin render de juicio. Actualizá los tests de slice 2 que pineaban las palabras. Commit fix(report): keep IS/OOS deltas descriptive.

S60. J6 (verbatim):
> J6 (S60) index/page.js:928,967: el aria-label de la región Monte Carlo incluye la identidad del reporte (slug del candidato o report.name) además del timestamp; test con dos candidatos en el mismo segundo => nombres distintos. Commit fix(report): name index Monte Carlo regions by report.
> (Sigue en el próximo mensaje: J7 a J12 y el cierre. No empieces hasta recibirlo.)

S61. J7 (verbatim):
> J7 (S61) presentation.mjs:37: empates entre valores ausentes se resuelven por el orden por defecto (data-sort-origin), igual que los empates finitos; test del juez (a,b,c; ID desc luego valor asc => c,a,b). Commit fix(report): break missing-value ties by default order.

S62. J8 (verbatim):
> J8 (S62) presentation.mjs:18-38: comparador consciente del tipo por celda, no por columna: numéricos entre sí por valor, luego cadenas por localeCompare, ausentes al final en ambas direcciones; test del juez (-5,10,-100,9,n/a asc => -100,-5,9,10,n/a). Puede ir en el mismo commit que J7 si tocan la misma función; decilo en el mensaje. Commit fix(report): sort mixed columns numerically first.

S63. J9 (verbatim):
> J9 (S63) final-results/page.css:738: misma regla que el índice, @media (max-width: 480px) .ladder-label font-size 17px (unidades del viewBox); test de CSS como el del índice; verificación en Chromium a 320/390. Commit fix(report): readable ladder labels on phones.

S64. J10 (verbatim):
> J10 (S64) frontend/package.json: declarar playwright como devDependency EXACTA, misma versión que trae @playwright/test (verificá con npm ls playwright); npm install con la opción package-lock-only o npm install, y npm ci limpio; sin otros cambios de dependencias. Commit build(frontend): declare the playwright import the cost label test uses.

S65. J11 (verbatim):
> J11 (S65) charts.mjs:208 AXIS_NOTE: "una posición por muestra registrada: la apertura y cada operación cerrada" (ajustá el test que la pinea; la frase es nota de eje, no cadena de honestidad de la sección 7). Commit fix(report): axis note names the opening sample.

S66. J12 (verbatim):
> J12 (S66) index/page.css:67: actualizar el comentario a la regla real (abierto desde 768 px, cerrado debajo; title como respaldo). Commit docs(report): correct the definitions panel comment.

S67. After J1-J12 (verbatim):
> Después: verify completo V10 (S36, S37 ambos temas y 4 anchos, axe, CSP, file:// sin red, honestidad vs main, 1524 filas idénticas, copy intacta, screenshots .acceptance-screenshots/jd/), registrá todo en el ODD con la lista de commits y frená con el reporte. Sin merge, sin tocar main, sin reiniciar servidores, sin commitear PNG ni .jd/.

S68. D1 (verbatim):
> D1 (J3 singular): SÍ. Con una sola exclusión la frase es "1 muestra persistida sin fecha legible excluida del dibujo y del resumen"; con dos o más queda la forma plural actual. Test con exactamente una muestra excluida pineando la forma singular, y el test plural existente intacto. Commit fix(report): singular wording for one excluded sample.

S69. D2 (verbatim):
> D2 (J4 h4): ACEPTADO tal como está. h4 bajo la tarjeta de fase es el "según corresponda" correcto porque su encabezado ya es h3. Sin cambios.

S70. D3 (verbatim):
> D3 (J11 aria-label del eje): SÍ, alinealo con la nota. En el aria-label del frame la frase pasa a "eje horizontal: una posición por muestra registrada (la apertura y cada operación cerrada), no proporcional al tiempo calendario". Actualizá el pin que la cubre. Commit fix(report): axis label names the opening sample too.

S71. D4 (verbatim):
> D4 (test extra de V10): SÍ, pero NO como archivo nuevo con nombre de ronda. Repartí esos casos en los archivos de test existentes del comportamiento que cubren: exclusiones y liberación en la vista combinada van a charts.test.mjs o page.test.mjs según dónde vive el caso; orden mixto en ambas direcciones con reset va a presentation.test.mjs. Nombres de test que describan el comportamiento, nada de "v10" ni "verifier". Commit test(report): pin combined-view disposal, exclusions and mixed sort reset.

S72. D5 (verbatim):
> D5 (npm ci de J10): CERRADO con mi verificación independiente de arriba. Sin cambios.

S73. D6 (verbatim):
> D6 (LNaN en el minigráfico SVG con fecha inválida): es preexistente en 1d2014d6, así que queda FUERA de esta ronda; no lo toques. Lo anoto como follow-up para el operador en Limitations si no está ya.

S74. Order after D1-D6 (verbatim):
> Orden: D1 y D3 tocan charts.mjs en funciones distintas, un commit cada uno; D4 un commit solo de tests. Test primero en D1 y D3. Después corré vitest completo de frontend (sin instalar nada), registrá L51 y la lista de commits nuevos en la sección de commits del ODD y frená con el reporte corto. Sin merge, sin tocar main, sin reiniciar servidores, sin commitear PNG ni .jd/. Después de tu reporte corro la re-judgment acotada con mis dos jueces sobre el delta de correcciones completo.

S75. K1 (verbatim):
> K1 (ambos jueces) index/page.js:187 + index/page.css: padTo 8 completa la fila de 4 columnas pero deja una fila entera vacía a 2 columnas (351-559 px) y tres filas vacías a 1 columna (350 px o menos), porque cada .kpi de relleno conserva fondo y padding. Un solo número no sirve para los tres anchos. Fix en CSS por breakpoint: por defecto (2 columnas) ocultar los tiles aria-hidden a partir del séptimo; a 350 px o menos ocultar todos los aria-hidden; desde 560 px mostrar los tres. Test de CSS que pinea las tres reglas y chequeo en Chromium a 320, 390, 768 y 1440 sin celdas vacías. Commit fix(report): hide surplus KPI padding below four columns.

S76. K2 (verbatim):
> K2 (ambos) final-results/presentation.mjs:255-275: la regla de 17 px cayó sobre carriles de 11 unidades (LADDER_LANE) y "Original" comparte la línea base y=10 del carril 0, así que a 480 px o menos las etiquetas se pisan y el carril superior sale del viewBox. El gemelo del índice solo tiene dos etiquetas separadas 28 unidades. Fix de geometría en ladderSvg: separación de carril mayor o igual al tamaño máximo de etiqueta (18 o más), carril propio para "Original", primera línea base por debajo del borde superior, altura del viewBox recalculada. Test que afirme separación entre líneas base mayor o igual a 17, y mayor que 0 en la primera, con cuantiles coincidentes. La regla CSS queda. Commit fix(report): ladder lanes fit the phone label size.

S77. K3 (verbatim):
> K3 (juez A, honestidad) charts.mjs:208 y aria-label: "la apertura" es incondicional, pero las ejecuciones con capital derivado no tienen apertura documentada y el propio módulo las llama "primer balance conservado (derivado)" (isDerived, baselineLabelFor, test de charts.test.mjs:131). Fix: la frase del eje sale del mismo predicado isDerived: derivado => "una posición por muestra registrada: el primer balance conservado y cada operación cerrada"; documentado => la frase actual con "la apertura"; combinado mixto => "el primer balance conservado de cada ejecución y cada operación cerrada". Aplica a la nota visible y al aria-label. Tests con ejecución derivada, documentada y combinada mixta. Commit fix(report): axis wording follows the capital provenance.

S78. K4 (verbatim):
> K4 (juez B, honestidad) charts.mjs:333-361: la exclusión de muestras sin fecha legible solo está en el aria-label y en el resumen visually-hidden; un lector vidente ve una nota de eje que afirma una posición por cada muestra registrada. Fix: cuando excluded es mayor que 0, la misma excludedNote se agrega también a la nota de eje visible (figcaption o nota existente, sin elemento nuevo con copy nueva). Test: texto visible contiene la nota con exclusión y no la contiene sin exclusión. Commit fix(report): show excluded samples to sighted readers.

S79. K5 (verbatim):
> K5 (juez A) final-results/page.css:42: la regla h1, h2, h3 da serif y peso 600, y el h4 nuevo del resumen queda en sans por defecto. Fix CSS: incluir h4 en la regla de tipografía de encabezados (o scoped a .primary-summary .snapshot-head). Pin de CSS. Commit fix(report): give the level-four summary heading the heading type.

S80. K6 (verbatim):
> K6 (ambos) index/page.js:928,968: si falta generated_at el heading ya cae a report.name y el nombre de región lo repite. Fix: armar el nombre con partes únicas (título, fecha si existe, slug, nombre) filtrando duplicados. Test con generated_at ausente => report.name una sola vez. Commit fix(report): index Monte Carlo region names without repeats.

S81. K7 (verbatim):
> K7 (ambos) page.js DIRECTION_DEFINITIONS y el title del th de fila: "favorable" sigue siendo una lectura evaluativa y el title no se alcanza por teclado ni táctil, al lado del aviso "no hay umbral, mejora, ventaja ni veredicto". Decisión: quitar el title y DIRECTION_DEFINITIONS; METRIC_DIRECTION y deltaReading quedan como datos sin ningún render. Actualizá el pin. Commit fix(report): drop the direction tooltip.

S82. K8 (verbatim):
> K8 (juez B) presentation.mjs:38: localeCompare sin locale hace que el orden de texto dependa del navegador. Fix: localeCompare(b, "es", { numeric: true }). Test con dos cadenas cuyo orden cambia entre code units y collation es. Commit fix(report): deterministic text collation in sortable tables.

S83. After K1-K8 (verbatim):
> Después: vitest completo de frontend sin instalar nada, pytest de los módulos de reporting como en V10, Chromium en los dos temas y 320/390/768/1440 con axe y CSP (capturas en .acceptance-screenshots/jd2/), honestidad vs main, registrá V11 y la lista de commits en el ODD y frená con el reporte corto. Sin merge, sin tocar main, sin reiniciar servidores, sin commitear PNG ni .jd/. Después corro la segunda y última re-judgment.

## Tasks

| ID | Specs | Route | Status | Commit |
|---|---|---|---|---|
| D1-D2 | S1, S3, S4, S5 | gentle-ai-worker | done | 106ec929 |
| C1 | S1, S7, S36 | gentle-ai-worker | done | 8fb4ba35, 9b8db126 |
| C2-C12 | S1, S2, S6, S8, S9, S10, S11, S12, S13, S14, S15, S16, S17, S18, S36 | gentle-ai-worker | done | d5cb4867, 0cdc21c0, d0d87289, c1084820, b4662c40 |
| V1 | S36, S37, S38 | gentle-ai-verify | done: V1 changes required (L8), fixed 9b8db126, c1084820, b4662c40, V2 PASS (L10) | - |
| C13 | S1, S6, S10, S11, S13, S16, S36, S37, S39 | gentle-ai-worker, then gentle-ai-verify (V3) | done, V3 PASS (L14) | 4dd4ae39 |
| C14 | S39, S40, S36 | gentle-ai-worker (vitest + lint only, per S40) | done | ab60119a, 35354320 |
| T1-T9 | S19-S28, S36, S41 | gentle-ai-explore, gentle-ai-worker, gentle-ai-verify (authorized by S41) | done, V5 PASS (L25) | 07198e55, 0857078f, 243cac29, 6aff5276, 79a741c8, 564f55b3, ebbc5b15, 57244a2d |
| F4 | S42, S36 | gentle-ai-worker (vitest + lint only, per S42) | done | e330c7c9 |
| X1 | S43, S25 | gentle-ai-worker | done | 1ef00794 |
| I1-I6 | S29-S35, S36, S44 | gentle-ai-explore, gentle-ai-worker, gentle-ai-verify (authorized by S44, after F4 and X1) | done: B2 fixed (L35), B1 resolved by K1 (S45, L38), V8/V9 PASS | f25208fe, cb589922, 9d6e59e5, 788fe9b0, db989441, c2696cdb, 6ed19cdf |
| F5 | S49, S36 | gentle-ai-worker (vitest + lint) | done | 3c703429 |
| K1 | S45, S46, S29, S36 | gentle-ai-worker | done | db989441 |
| DP | S47, S33 | gentle-ai-worker | done | c2696cdb |
| W1 | S48, S34 | gentle-ai-worker | done | 6ed19cdf |
| V8 | S36, S37, S50 | gentle-ai-verify | done: no change-caused blocker; pre-existing landmark-unique (L40) | - |
| F6 | S51, S37 | gentle-ai-worker | done | 909da293 |
| X2 | S52, S49 | gentle-ai-worker | done | 8a5b4af1 |
| V9 | S53, S36, S37 | gentle-ai-verify | done: functional PASS (L44) | - |
| CLOSE | S53, S38 | parent | done (L45) | closure commit |
| J1 | S55, S36, L48 rules | gentle-ai-worker | done | 02db8c08 |
| J2 | S56, S36, L48 rules | gentle-ai-worker | done | 4d5a60a7 |
| J3 | S57, S36, L48 rules | gentle-ai-worker | done | 6a4e1795 |
| J4 | S58, S36, L48 rules | gentle-ai-worker | done | c3fe92bd |
| J5 | S59, S36, L48 rules | gentle-ai-worker | done | 4900a285 |
| J6 | S60, S36, L48 rules | gentle-ai-worker | done | d61a91b5 |
| J7 | S61, S36, L48 rules | gentle-ai-worker | done | 8b5bc5a1 |
| J8 | S62, S36, L48 rules | gentle-ai-worker | done | 8b5bc5a1 |
| J9 | S63, S36, L48 rules | gentle-ai-worker | done | 11d6a1fe |
| J10 | S64, S36, L48 rules | gentle-ai-worker | done | 1980d262 |
| J11 | S65, S36, L48 rules | gentle-ai-worker | done | e166d2fd |
| J12 | S66, S36, L48 rules | gentle-ai-worker | done | e5ea0221 |
| V10 | S67, S36, S37 | gentle-ai-verify | done: functional PASS (L50) | - |
| L51-D1 | S68, S57 | gentle-ai-worker | done | ea5ee035 |
| L51-D3 | S70, S65 | gentle-ai-worker | done | a2f8b8b3 |
| L51-D4 | S71, S55, S57, S61, S62 | gentle-ai-worker | done | feb1c772 |
| RJ1-K1 | S75, S36, L54 rules | gentle-ai-worker | pending | - |
| RJ1-K2 | S76, S36, L54 rules | gentle-ai-worker | pending | - |
| RJ1-K3 | S77, S36, L54 rules | gentle-ai-worker | pending | - |
| RJ1-K4 | S78, S36, L54 rules | gentle-ai-worker | pending | - |
| RJ1-K5 | S79, S36, L54 rules | gentle-ai-worker | pending | - |
| RJ1-K6 | S80, S36, L54 rules | gentle-ai-worker | pending | - |
| RJ1-K7 | S81, S36, L54 rules | gentle-ai-worker | pending | - |
| RJ1-K8 | S82, S36, L54 rules | gentle-ai-worker | pending | - |
| V11 | S83, S36, S37 | gentle-ai-verify | pending | - |
| V-close | S36, S37, S38 | gentle-ai-verify | done: V8 (L40) full, V9 (L44) bounded after F6 | - |

Delivery strategy: `ask-on-risk`; push, PR shape and merge belong to the orchestrator (S1), so the oversized-delivery menu is not asked here; slice boundaries are recorded in the Log for the orchestrator. Push and merge belong to the orchestrator. Slice 1 stops after V1 for orchestrator review.

## Log

L1. User request (verbatim):
> Trabajá con ODD el encargo descripto en C:/Users/Administrator/Desktop/RTB-MT5/.rtb-oos-visual-check/report-pages-charts/brief.md. Leelo completo primero: contiene la especificación textual del operador, las decisiones tomadas, los anclajes archivo:línea, las restricciones (CSP, sin estilos inline, sin AG Grid ni Plotly, solo Lightweight Charts 5.2.1 vendorizado), la receta de verificación y la aceptación en navegador. Es OBLIGATORIO usar ODD con los agentes y modelos asignados: explorer para mapear, worker para implementar, verify para verificar; no hagas inline lo que corresponde a esos roles. Trabajá exclusivamente en el worktree C:/Users/Administrator/Desktop/RTB-MT5-report-charts (rama feat/report-pages-charts, creado desde main 1d2014d6); no toques el checkout principal ni los servidores del operador (8010, 5183). Primero D1-D2 (dependencias), después la slice 1 (C1-C12, Lightweight Charts) y frená ahí: reportame commits, conteos de tests, lint, validador de paleta en ambos temas, axe/CSP y la ruta de screenshots antes de empezar la slice 2. Creá odd/tasks/report-pages-charts.md antes del primer cambio de código. Commits por unidad de trabajo, sin push ni merge.

L2. Document created before any code change; specs generated mechanically from the brief text so every S# is verbatim.

L3. D1-D2 (worker mvpg965g-2-0y18, parent recheck): package.json sha256 db1d3a5c... and package-lock.json d070f1da... byte-identical to the main checkout; `npm ci` exit 0, lock unchanged (5 audit vulnerabilities reported, not acted on); lightweight-charts 5.2.1, `dist/lightweight-charts.standalone.production.mjs` 197,827 bytes sha256 1bb1ee79f9d4dd17261b53d930f7a8995748276f80e7ba0e24412b5068062f5f; `npm run build` exit 0. No RED/GREEN: dependency record, not behaviour. Committed 106ec929.

L4. Explore (explorer mvpg965d-1-6pmm): run/combined charts at `charts.mjs:239-241`, `inspection()` `:87-147`, ResizeObserver `watchSize()` `:151-161` (replaced by autoSize), callers `page.js:1424-1447`, combined decision `page.js:1310-1324`, legend HTML `page.js:1306,1325`. Pins to rewrite: `charts.test.mjs:29-248` run-chart cases, `page.test.mjs:1191-1326`, `palette.test.mjs:69-113`. No separate "dataviz validator" script exists: the palette validator is `palette.test.mjs` (contrast >= 4.5 text, >= 3 marks, OKLab dE >= 15, chroma >= 0.1, both themes). Closure walk (`test_api_final_results_report.py:98-136`) follows import-shaped regex matches; a minified bundle with relative `.js/.mjs` import-like literals could trip it. Playwright + @axe-core/playwright are frontend devDependencies.

L5. C1 (worker mvpgbh0z-3-hcbd): vendored `vendor-lightweight-charts.mjs` byte-identical (sha256 1bb1ee79...), added to `FINAL_RESULTS_ASSETS`, sha256/version drift test added; closure walk needed no change (bundle has no import-shaped literals); backend final-results tests 50 passed. Decision (parent): `core.autocrlf=true` and no attribute would rewrite the LF-only vendor file as CRLF on a fresh Windows checkout and break S7 byte identity, so `.gitattributes` gains `frontend/report/final-results/vendor-lightweight-charts.mjs -text` (worker mvpghxm5-4-ek8b; `git check-attr` text unset). This one line is outside the S1 file list, taken because S7 requires byte identity. Committed 8fb4ba35; committed blob sha256 1bb1ee79... rechecked. Branch passed ~400 authored lines here (422, ODD doc included); boundary recorded, no PR action (S1).

L6. Finding (worker mvpgbh0z-3-hcbd, real Chromium smoke; parent confirmed by grep of the vendored build): S1's premise "Lightweight Charts renders to canvas and injects no CSS" does not hold with default options. With the default attribution logo, the build injects a `<style>` element (`a#tv-attr-logo{...}`) plus an `<a id=tv-attr-logo>`; under `style-src 'self'` this is blocked (console errors, `securitypolicyviolation` style-src-elem). Decision (parent, pending operator confirmation): `layout.attributionLogo: false` and an HTML attribution per chart section. The README (`node_modules/lightweight-charts/README.md:129-131`) requires both the NOTICE attribution notice and a link to https://www.tradingview.com/. The npm package ships no NOTICE file, so the notice is taken from the vendored header: "TradingView Lightweight Charts™ Copyright (c) 2026 TradingView, Inc.". It stays in English as a legal notice, after a Spanish lead-in. Vitest pins: notice text, exact href, `attributionLogo === false`. Worker also fixing a null `priceRange` crash in its autoscale provider found by the same smoke (test pin requested).

L7. C2-C12 (worker mvpgbh0z-3-hcbd). `charts.mjs` rewritten behind `configureCharts(...)` DI (page.js imports the vendor module and configures once; `renderMiniChart` stays SVG, its tests unchanged); fake factory `chart-fake.mjs` (test support, not served). RED/GREEN: 29 `charts.test.mjs` cases RED (`configureCharts is not a function`) then GREEN; attribution + null priceRange RED (`attributionLogo` undefined; `Cannot read properties of null (reading 'minValue')`) then GREEN; pristine refit on size change RED (refits 1 vs 2) then GREEN; stretch factors RED while `setHeight` then GREEN; axis legibility RED then GREEN; 22 page/palette tests RED while pinning SVG selectors then GREEN. Test replacements (old -> replacement -> behaviour):
- charts both-pane keyboard/pointer -> readout on crosshair move + Home/End/arrows/Escape -> one readout/selection, setCrosshairPosition/clearCrosshairPosition.
- charts combined baselines/source windows -> combined composition (4 series, 2 price lines) + per-source-window inspection -> series order, one capital line per run, gap hides readout.
- charts derived first balance -> derived labels in title/aria-label/price line/mini -> "derivado" wording.
- charts nearest phase / tap cycling -> segment owns crosshair time + click cycles coincident samples -> phase selection and cycling.
- charts touch pointerdown+touchstart single tap -> single `subscribeClick` cycle -> one tap one cycle.
- charts mobile gutter/endpoint dates -> compact heights and size events -> 240/120 under 480 px.
- charts reported calendar across timezones -> timezone independence -> wall-clock surrogate seconds, no UTC leak.
- page reported calendar labels, unknown USD/UTC -> same names, fake-based -> formatter and unknown labels.
- page synchronized inspection / pointer mapping -> synchronized inspection, readout follows crosshair across panes -> role, tabindex, label, titles, zero line, 320/150.
- page combined paths/reset, nonuniform timestamps -> IS/OOS separate series with marker, observed samples only -> "Inicio OOS" marker, hidden readout in gaps.
- page touch selection -> touch survives finger lift, mouse leave and Escape clear.
- page-shell `.balance-path`/`svg.result-chart`/`.reset-marker` -> `.chart-frame` counts and shell fake series/markers -> same counts in the real page flow.
- palette phase-not-verdict / drawdown distinct / dashed only OOS -> same three plus per-theme tokens from real `page.css` -> OOS dashed, IS solid, capital and zero solid, "Inicio OOS" marker. Contrast/dE/chroma rules untouched.
Worker checks: vitest whole suite 1422 passed / 7 skipped (69 files; baseline 1329/7); build exit 0; ruff passed; backend 3 files 86 passed / 1 failed (`test_backtest_snapshot_read.py::test_the_read_path_module_graph_excludes_the_builder_reporting_and_tester`: subprocess imports `rtb` from the main checkout's editable install; not one of the two pre-existing failures named in S36, V1 to check against main); lint exit 0 but +881 warnings from the vendored bundle (fixed: `.oxlintrc.json` ignorePatterns gains the vendor path, worker mvphy9ya-5-bwcv; lint after: exit 0, only the known `snapshot-renderer.js:283` warning). Honesty strings: all 12 source counts unchanged; "línea fina continua: capital inicial" built at runtime and asserted by tests. Real-Chromium scratch harness (vendor + charts.mjs under the page CSP): 320/390/768/1440 both themes, zero console errors, zero CSP violations, no overflow, wheel zoom + "Restablecer zoom", keyboard readout, theme recolor. New Spanish copy: "Restablecer zoom", "no disponible" (missing value, never a fabricated 0), "Gráfico interactivo no disponible; se conservan la lectura por teclado y el resumen de datos.", "Gráficos:" attribution lead-in, "N muestras"/"fase IS/OOS" in aria-label. Known behaviours to report: the library spaces points by sample index, so an IS->OOS calendar gap is compressed (nothing interpolated); a repeated second plots its last sample on the canvas while keyboard/readout visit every sample; pane heights via `setStretchFactor` (measured 319/150 and 239/120). Not done by the worker: axe and the real `final-results.html` page (V1). Scratch `.rtb-oos-visual-check/` (vitest reports from a run without the env var) removed by the parent. Committed d5cb4867 (feat) and 0cdc21c0 (style: page.css).

L8. V1 (verify mvphzpos-6-maj3, HEAD fe718020 vs extracted 1d2014d6): CHANGES REQUIRED. PASS S8, S9, S10, S12, S13, S14, S15, S16, S17, S18; S36 PASS with baseline failures; FAIL S7, S11, S37. Gates: vitest 1422 passed / 7 skipped / 0 failed (69 files); lint exit 0, only `snapshot-renderer.js:283`; build exit 0; ruff exit 0; backend 86 passed / 1 failed. The failing read-path module-graph test also fails on 1d2014d6: its subprocess imports storage from the main checkout's editable install, so it is environmental and not caused by this branch. The two S36 `monte_carlo`-key failures reproduce on both trees. Palette validator (`palette.test.mjs`, 11 passed) passes both themes: text contrast >= 4.5, chart >= 3, dE >= 15, chroma >= 0.1. Vendor bytes are correct in the working tree, the HEAD blob and node_modules 5.2.1 (1bb1ee79...), and `text` is unset. Honesty-string counts are identical baseline/HEAD (1,1,1,1,1,1,1,1,0,0,2,0).
Browser (API from worktree code on 8011, temp DB copy, real CSP; 24 screenshots in `.acceptance-screenshots/slice-1/`): catalogue and detail in both themes at 320/390/768/1440 show zero overflow, console errors or CSP violations. Catalogue axe returned `[]`. Zoom/reset, keyboard/Escape and theme recolor passed. The attribution is visible. Heatmap has 1 tab stop over 9 cells. Index loads without errors. The real data has 5 cards, so "Cargar más" is unreachable, and no real detail allows a combined curve. A synthetic combined chart with the real vendor passed all 8 cases with "Inicio OOS" visible. Gap compression: equal steps per sample, dates and readouts exact, nothing manufactured. API processes stopped and temp DBs removed; verifier scratch removed by the parent.
Findings:
- F1 (S7): the new vendor hash guard folds CRLF (`test_api_final_results_report.py:148-157`). A CRLF-rewritten vendor file (raw a3b69e91...) still passes.
- F2 (S11): no crosshair style in the theme options (`charts.mjs:232-240`), so the library defaults both crosshair lines to LargeDashed (3) in all 8 real cases. The baseline SVG crosshairs were solid.
- F3 (S37): axe `heading-order` at `#resultado > .primary-summary > .snapshot-head > h3` in all 8 detail cases. It is identical with the baseline assets, so pre-existing, but S37 demands `violations: []`.
Fix worker mvpjlw9p-7-tutt launched for F1-F3 (test-first, one `fix(report)` commit each).

L9. F1-F3 fixed (worker mvpjlw9p-7-tutt). F1: `_lf_sha256` replaced by raw-byte `_raw_sha256` for the pin and the node_modules comparison; `test_vendor_integrity_guard_rejects_crlf_byte_drift` RED with the fold restored (1 failed), GREEN after (file: 51 passed). Committed 9b8db126. F2: `themeOptions` receives the injected `LineStyle` and sets the crosshair line style to `LineStyle.Solid` for both lines at creation and on theme re-apply; test "reserves dashed strokes for OOS, not inspection crosshairs" RED (style undefined) then GREEN, asserting creation and the post-toggle `applyOptions` payload. Committed c1084820. F3: primary summary heading h3 -> h2 (copy unchanged; CSS selectors follow, `letter-spacing: normal` keeps the look) and a second skip found by the new test, "Ventanas temporales del informe" h6 after h4 -> h5 (selector follows); heading-order vitest over captured/native payloads in OOS, IS and combined views RED (h3 after h1; h6 after h4) then GREEN. Committed b4662c40. Worker gates: vitest 1425 passed / 7 skipped; lint only `snapshot-renderer.js:283`; build OK; ruff clean. Not yet verified: axe zero violations and solid crosshairs in a real browser (V2).

L10. V2 (verify mvpk67zo-8-syq5, HEAD c064d98f): PASS, F1-F3 resolved. S7: raw guard fails on a CRLF copy (a3b69e91 vs 1bb1ee79), pristine vendor tests 2 passed; file/blob/node_modules 1bb1ee79... S11: real Chromium, real vendor, crosshair vertLine/horzLine style 0 (Solid) at load and after theme toggle in all 8 theme/width cases; synthetic series styles [0,2,0,2], dashes only on OOS; End-key screenshots inspected. S37: axe default `violations: []` on catalogue and detail, 16 cases; primary heading typography equals baseline 1d2014d6 (16px/600/normal) in all 8. Regression: vitest 1425 passed / 7 skipped (69 files); lint exit 0, only `snapshot-renderer.js:283`; build exit 0; ruff passed; backend 87 passed / 1 failed (known environmental read-path module graph, L8); palette validator 11 passed both themes; zero console/CSP errors, no overflow, zoom/reset, keyboard/Escape, recolor, attribution, heatmap 1 tab stop over 9 cells, synthetic combined with "Inicio OOS" in 8 cases, regenerated index loads; honesty counts unchanged [1,1,1,1,1,1,1,1,0,0,2,0]. API stopped (8011 refuses), temp DB byte-identical, ports 8010/5183 untouched. Screenshots: V1 24 PNG in `.acceptance-screenshots/slice-1/`, V2 24 PNG copied by the parent to `.acceptance-screenshots/slice-1/v2/`; verifier scratch removed by the parent. The verifier's proposed Playwright spec (`frontend/e2e/report-charts-v2.spec.mjs`) is not adopted: `frontend/e2e/` is outside the S1 scope and it needs an owned live API; left to the orchestrator. Slice 1 stops here for orchestrator review (S38).

L11. Orchestrator review of slice 1 (verbatim):
> Revisión del orquestador, slice 1. Verifiqué por mi cuenta: sha256 1bb1ee79... igual en vendor-lightweight-charts.mjs y en node_modules, allowlist con la entrada nueva, cero style= inline en final-results, conteos de textos de honestidad iguales a main, diffs de .gitattributes y .oxlintrc.json. Decisiones: (1) Atribución TradingView: APROBADA tal como está (attributionLogo:false + aviso HTML con link). (2) Textos nuevos en español: APROBADOS. (4) Los dos archivos fuera de la lista: ACEPTADOS, ya quedaron registrados en L5/L7. (5) Spec de Playwright: NO se adopta; frontend/e2e queda fuera de alcance; dejá constancia en el ODD. (3) Eje de tiempo: NO APROBADO como está, y hay un segundo problema relacionado en charts.mjs:304-307: las muestras que comparten el mismo segundo se colapsan en un solo punto dibujado, así que el canvas pierde puntos (y puede ocultar el drawdown más profundo) aunque el teclado los conserve. Corrección C13, acotada, ANTES de la slice 2: usar el ordinal de la muestra como coordenada horizontal (una posición por muestra, sin colapsar ninguna), con timeScale.tickMarkFormatter y localization.timeFormatter que muestren la fecha/hora real de cada muestra con el dateFormatter existente y el reloj conservado; el readout y el crosshair siguen mostrando la marca temporal exacta. Si los formatters no alcanzan, createChartEx con un IHorzScaleBehavior propio es la alternativa aceptada. Agregar un rótulo visible debajo de los títulos de los paneles: 'Eje horizontal: una posición por muestra (operación cerrada); no es proporcional al tiempo calendario.' y la misma idea en el aria-label. En la vista combinada el marcador 'Inicio OOS' va en la primera muestra OOS. Tests RED/GREEN: fixture con dos muestras en el mismo segundo (ambas dibujadas y ambas alcanzables por teclado) y fixture con hueco largo IS a OOS. Mismo flujo ODD: explorer si hace falta, worker, verify (vitest, lint, build, ruff, paleta, axe/CSP en navegador real por los cuatro anchos y dos temas, screenshots en .acceptance-screenshots/slice-1/v3). Log L11 en adelante. Commits convencionales sin atribución de IA. Frená con el reporte de C13; no empieces la slice 2.

L12. Outcome of L11: decisions (1), (2) and (4) approved; (5) recorded: the verifier's Playwright spec in `frontend/e2e/` is not adopted (out of scope). Decision (3) not approved: new task C13 (S39) opened before slice 2; slice 2 stays blocked until the C13 report is reviewed.

L13. C13 (worker mvpkzelv-9-k81i). `buildSegments` gives every sample a global ordinal (order: timestamp, then IS before OOS, then the sample's own run order); the one-point-per-second `byTime`/`plotted`/`seconds` logic and coincident-sample click cycling are removed; series data, the `Inicio OOS` marker and the boundary line use ordinals. `tickMarkFormatter` returns `dateFormatter(sample.time_utc)`; `localization.timeFormatter` returns the formatted date, the exact timestamp and `clockLabel`; an unknown ordinal returns "". Visible caption `p.chart-axis-note` with the S39 text verbatim; aria-label adds "eje horizontal: una posición por muestra, no proporcional al tiempo calendario" keeping phase, currency and sample count. RED: 19 tests (13 charts, 6 page) failed against the old `charts.mjs`; GREEN after implementation (one test corrected because the hidden summary also calls the date formatter). Fixtures: same-second samples at ordinals 1-3 in balance and drawdown `setData`, keyboard-reachable with exact `dataset.sampleTime`; 2020 -> 2025 IS/OOS gap with consecutive ordinals, formatters returning real dates on both sides, marker and boundary at ordinal 3; overlapping windows get distinct ordinals. Replacements (old -> replacement -> behaviour): last sample of a repeated second plotted -> same-second samples at distinct ordinals -> no sample dropped; crosshair-time segment + click cycling -> distinct ordinals + plain click selects -> phase selection without cycling; gap hides readout by calendar second -> ordinal without a sample hides readout; date-formatter assertions -> ordinal formatters + injected formatter/clock test; page.test crosshair/marker arguments moved from seconds to ordinals, behaviours unchanged. Worker gates: vitest 1428 passed / 7 skipped (69 files); palette 11 passed; lint only `snapshot-renderer.js:283`; build OK; ruff not run (no Python changed). Chromium smoke with the real vendor (harness CSP not strict): real dates on tick labels across the gap, exact timestamp on the crosshair label, no console/CSP errors. Notes: ticks land on irregular dates and two adjacent same-day samples can show the same tick date (no invented label); samples with unparseable `time_utc` stay excluded from the drawing as before. Committed 4dd4ae39.

L14. V3 (verify mvpmz0p9-a-kdmv, HEAD 2cd8e7f3): PASS for C13. S39 PASS: `charts.mjs:303-316` total order timestamp -> IS before OOS -> run order with unique ordinals and no second-based collapse; `:368-387` both formatters resolve the original timestamp with the preserved formatter/clock (`reportedCalendarInstant` unchanged); `:208,340-350` exact caption and aria disclosure; `:419` `Inicio OOS` on the first OOS sample; fixtures `charts.test.mjs:206,391,416`. Tests bite: C13 tests against dd857b94 chart code 19 failed; an independent one-point-per-second mutation fails the duplicate-second fixture. Data integrity: all 151 real balance and drawdown samples match the real-vendor series data exactly; shuffled/tied/null/zero probes pass; inputs unchanged; no pinned behaviour dropped without replacement (L13 table checked against the diff). Gates: vitest 1428 passed / 7 skipped; lint only `snapshot-renderer.js:283`; build exit 0; ruff passed; backend 87 passed / 1 failed (environmental read-path failure reproduced on 1d2014d6, L8); palette 11 passed both themes; honesty counts identical to baseline [1,1,1,1,1,1,1,1,0,0,2,0], new caption 0 -> 1. Real CSP browser, both themes x 320/390/768/1440: 16 axe-clean catalogue/detail cases, zero console/CSP errors, no overflow, caption, exact crosshair timestamp, zoom/reset, keyboard/Escape, recolor, Solid crosshairs, attribution, heatmap 1 tab stop. Synthetic combined: series counts [3,2,3,2], both subsecond samples keyboard-reachable, first OOS marker at ordinal 4, styles [0,2,0,2]. What the operator sees: equally spaced sample positions; duplicate `01/01/2020` tick labels, then `02/01/2020` immediately followed by `30/06/2025`; no intervening dates invented; fewer ticks at narrow widths. Advisory, pre-existing: the regenerated report index is 1030 px wide at 320/390/768 in both themes, identical with the 1d2014d6 renderer/assets over 1524 real rows; no C13 index change; recorded for slice 3 (S31). API PID 558316 stopped, port 8011 refuses, temp DB byte-identical (8d064860...). 24 screenshots copied by the parent to `.acceptance-screenshots/slice-1/v3/`; verifier scratch removed by the parent. The verifier proposed an extra regression test (`charts-c13-verifier.test.mjs`: shuffled input, exact and subsecond ties, zero and missing values, phase/readout order); not added, offered to the orchestrator. C13 stops here for orchestrator review.

L15. Orchestrator review of C13 (verbatim):
> Revisión del orquestador: C13 APROBADA (4dd4ae39 + ODD). Verifiqué ordinal por muestra en charts.mjs:312-316, el rótulo textual y el aria-label, y las dos fixtures nuevas. Decisiones: (1) Rótulos del eje: SÍ, fecha y hora HH:MM en los ticks, con el reloj conservado que ya figura en el título del panel; ajustá tickMarkMaxCharacterLength para que no se corten. (2) Test de regresión extra del verify: SÍ, agregalo (muestras desordenadas, empates exactos y dentro del mismo segundo, ceros, valores faltantes, orden de fase en el readout). (3) Overflow del índice a 320/390/768: de acuerdo, es previo y queda para la slice 3 como S31. Hacé (1) y (2) como cierre de la slice 1 con RED/GREEN y commit propio, sin otro verify completo: alcanza vitest + lint. Luego AUTORIZO la slice 2, T1 a T9 del brief (sección 5): tablas con el idioma común, callouts de comparación IS/OOS, tarjetas KPI, leyenda y valores del heatmap, escalera Monte Carlo, barras de evidencia, tarjetas del catálogo, layout y paleta. Mismas reglas: ODD con explorer/worker/verify y sus modelos asignados, sin recomputar ni fabricar datos, textos de honestidad intactos con los mismos conteos, cero style= inline, copy de usuario en español neutro, artefactos en inglés, commits convencionales sin atribución de IA, aceptación en navegador real con CSP estricta en los dos temas y los cuatro anchos, axe cero violaciones, screenshots en .acceptance-screenshots/slice-2/. Frená con el reporte de la slice 2; no empieces la slice 3.

L16. Outcome of L15: C13 approved. C14 (S40) closes slice 1: tick labels with date and HH:MM, `tickMarkMaxCharacterLength` adjusted, the verifier's regression test added; checks are vitest + lint only. Slice 2 (T1-T9) authorized (S41); slice 3 stays blocked; the index overflow advisory stays with S31.

L17. Slice 2 explore (explorer mvpnsab8-c-6qgc, HEAD 31596ca8; the brief's S19 anchors predate slice 1). Map: `primarySummaryCards()` `page.js:1249-1264` (a `<dl>`, 8 `PRIMARY_SUMMARY_FIELDS` at `:1160-1172`, values via `admittedSummary(run, phase)`; per-field provenance not yet traced); `summaryTablesHtml()` `:1267-1285` (3 tables with caption and tbody, no thead); `phaseSnapshotHtml()` `:428-449` (dl/lists); `comparisonSectionHtml()` `:788-809` (caption, thead, grouped tbody; missing values `—` plus a reason; `comparisonDeltaCell()` is a plain signed number with "OOS final − IS seleccionado", no words or tint); historical tables near `documentedRecordsHtml()` `:1360-1406`; catalogue `card()/renderCards()/appendCards()` `:1038-1086`, filters/counters `:990-1020`; detail render/nav `:1411-1428`. `presentation.mjs`: `optimization()` `:84-123`, `bindHeatmapNavigation()` `:405+`, `bars()` `:80+` (SVG rects, no zero line or baseline marker; non-finite nets are filtered out, so missing metrics vanish instead of a "sin dato" slot), `sensitivity()` `:154-158`, walk-forward `:171-174`, `monteCarlo()` `:176-193` (400x80 strips from `result_json` `profit_p10/p50/p90`, `dd_p50/p80/p90/p95`), distribution table `:332-348` (`metrics[]` with levels, original, quantiles, worst_observed, coverage). Escape helpers: `page.js` `escapeText`, `presentation.mjs` `escapeHtml` (alias `e`). Copy pin: `test_reporting_index_stages.py:175-191` compares renderer source text against `MONTE_CARLO_DISTRIBUTION_COPY`/`MONTE_CARLO_COST_COPY` from `copy_es.py`. Finding: the S21/S36 phrases "no equivale a pruebas fallidas" and "no hay umbral ni veredicto" do not exist in any source (count 0 at baseline, matching L14); the shipped wording is "no hay umbral, mejora, ventaja ni veredicto" (`page.js:797-800`) and an objective-only caveat in `presentation.mjs:101-103`. Decision (parent): T2 renders the EXISTING honesty wording verbatim as callouts; it does not introduce the brief's paraphrases, because S1 forbids rewording copy and S36 measures counts against baseline. Split, sequential by file overlap: A = T1 + T2 (table idiom owner), B = T3 + T5, C = T4 + T6, D = T7 + T8 + T9.

L18. C14 (worker mvpnsab5-b-gue3; checks vitest + lint only, per S40). Tick label is `<dateFormatter(time_utc)> HH:MM`, with HH:MM taken from the sample's own `time_utc` text (the same reading the readout prints, no timezone conversion); the clock stays in the pane title, not the tick; a date-only timestamp gets only the date (no invented time). `tickMarkMaxCharacterLength` 11 -> 16; `localization.timeFormatter` unchanged. RED: 6 failures (5 charts, 1 page) before the change; GREEN: affected files 145 passed / 3 skipped. One `page.test.mjs` tick assertion moved to "04/08/2026 00:00" (outside the listed surface; accepted by the parent: it only pins the new tick form). Regression test `charts-ordinal-integrity.test.mjs` (the verifier's, L14): passed on the approved C13 code, kept green after C14 with only the tick assertion changed; bite check: one ordinal per distinct second in `buildSegments` makes it fail (`expected [ …(4) ] to deeply equal [ …(4) ]`), `charts.mjs` restored byte-identical. Whole suite: 1430 passed / 7 skipped (70 files); lint only `snapshot-renderer.js:283`. Committed ab60119a (feat) and 35354320 (test). Scratch and `.rtb-oos-visual-check/` removed by the parent. Slice 1 closed.

L19. Slice 2 unit A, T1 + T2 (worker mvpofx1i-d-ya74). T1: shared table idiom block in `page.css` (`.data-table-wrap` with `overflow-x: auto` and `max-height: min(70vh, 720px)` for the sticky header, `table.data-table`, `.num`, `.sign-positive/-negative`, `.cell-null`, `.sort-button`, `.callout`, `.comparison-direction`). Applied to the summary tables (new thead "Métrica"/"Valor"), the IS/OOS comparison, the sensitivity point table and the historical records (trades and histogram sortable; breakdowns idiom only, no single sortable number). Sorting via `sortHead`/`bindSortableTables` (`presentation.mjs`): header button with `aria-sort`, cycle ascending -> descending -> default, by exact stored `data-sort-value`, missing values last and never zero, stable; the comparison is not sortable. Phase snapshot groups left as `dl`/lists (not tabular). Units were not stripped from cells: that would remove information and change pinned text. T2: `METRIC_DIRECTION` + `deltaReading` (`comparability.mjs`) declare higher-is-better for `profit_factor`, `win_rate_percent`, `net_win_rate_percent`, the only metrics whose delta is shown (pinned against the non-cumulative registry); undeclared metrics get only the sign and "OOS mayor/menor que IS"; "more drawdown is worse" proven with an injected `lower_is_better`. Comparison tint follows the declared judgement, never the raw sign. Existing caveat paragraphs keep text and position, gaining `class="callout" role="note"`; they stay inside the collapsed `details` (surfacing them would duplicate strings and change honesty counts). No winner badge, no aggregate verdict. New copy: "Valor"; "OOS mayor que IS", "OOS menor que IS", "Sin diferencia"; " · mejor para este indicador" / " · peor para este indicador". RED: comparability 4, presentation 7 of 8, palette idiom 1, page 4 of 5 comparison and 3 of 3 historical; GREEN all. Tint contrast >= 4.5 already held with existing tokens in both themes (guard test, no new color). Gates: vitest 1453 passed / 7 skipped; lint only `snapshot-renderer.js:283`; build exit 0; backend index-stages + final-results-report 60 passed; honesty counts unchanged [1,1,1,1,1,1,1,1,0,0,2,0] + caption 1; no `style=`, no hex in JS. No pins replaced. Not browser-checked yet (verifier). Committed 07198e55 (directions) and 0857078f (idiom, sorting, delta words, callouts; page.js held hunks of both tasks, so they share one commit).

L20. Slice 2 unit B, T3 + T5 (worker mvppt6cu-e-co4p). T3: `admittedSummary` delegates to new `admittedSummarySource` (`page.js` ~1204), returning the summary and its container from the same branch that selects it (reusing `ownRunScalarDetail` :338, `snapshotAdmission` :326). Per-card source: the 7 summary fields come from `snapshot.summary` (snapshot accepted), `documented_metrics.summary` (no snapshot), persisted scalars (`recorded_detail`) or the verified native archive (`archive_detail`); `opened_operation_count` comes from `run.opened_operations` (`operationMetric` -> `publishedOpening` :1243), and when it is undocumented the card shows "No documentado" with no provenance and no unit (no guess). Unit chip only when the value is available (% / × / días / operaciones / currency or "divisa no documentada"). Tint: existing tone logic, now with `--positive-ground`/`--negative-ground` backgrounds. New copy: "Fuente: detalle ampliado retenido", "Fuente: métricas históricas documentadas", "Fuente: resultados registrados de esta ejecución", "Fuente: archivo nativo verificado", "Fuente: aperturas registradas de la ejecución", "Unidad: …". T5: per-metric `figure.mc-ladder` SVG (`role="img"`, aria-label with every persisted value): levels as dots, `original` as a rotated square, `worst_observed` as an end bar, `result_json` profit/dd percentiles drawn the same way; axis = each row's own min..max (drawing transform only; printed values use the table formatter; SVG positions rounded to 2 decimals); counts "Simulaciones definidas / evaluadas: … · No disponibles: N" kept; a missing level has no dot and is listed as "Niveles no disponibles: …", a row without values shows "No disponible" and no SVG, a missing `result_json` percentile shows a "No disponible" slot; no path/polygon/polyline/fan/cone. Risk policy, cost stress and distribution tables use the shared idiom with unchanged labels (`test_reporting_index_stages.py` copy pin passes). New copy: legend "Nivel de la distribución · Secuencia original · Peor observado. La posición usa el rango propio de cada fila y solo es dibujo: los valores impresos son los registrados.", "Original", "Niveles no disponibles: …", headers "Criterio", "Concepto", "Valor". Pins replaced (old -> replacement -> behaviour): `.quantile-plot` in presentation/page/palette tests -> `.ladder-plot` (named aria-label, one plot per measure, dot counts kept); `refinement.test` `.quantile-plot [data-quantile]` x5 -> `.ladder-plot [data-quantile]` x5 (authorised by the parent for that pin only); "dodges coincident labels" -> "keeps coincident quantiles on one position, each key on its own lane" (positions as measured, labels do not overlap); cost helper `dt`/`dd` -> `th[scope=row]`/`td` (record is now a table); distribution selectors scoped to `.mc-distribution-table`. RED: T3 4 KPI + 1 CSS failing, T5 15 failing (including renamed pins); GREEN all. Gates: vitest 1468 passed / 7 skipped; lint only `snapshot-renderer.js:283`; build exit 0; backend 60 passed; honesty counts unchanged; no `style=`, no hex in JS, no new color. Not browser-checked (ladder label size 10px in a 360 viewBox, card tints and tables at 320/390 px: verifier). Committed 243cac29 (T3 and T5 share hunks in page.css and the tests, so one commit). Leftover `.rtb-oos-visual-check/` and worker scratch removed by the parent.

L21. Slice 2 unit C, T4 + T6 (worker mvprb4ta-f-px10). T4: `.heatmap-scale` (only when a cell is scored) prints the lowest/highest scored cell values with the cell formatter over a CSS `linear-gradient` on `--scored-hue` (8 %-28 %, no inline style); `.cell-figures` "Neto …"/"Puntuación …" in each cell, hidden below 768 px by a media query, score also in the cell aria-label; escaped axis titles (`data-axis` x/y, hostile-name test); `.is-selected` 3 px outline beside the existing `data-selected`; `.heatmap-key` state legend (scored, excluded, unscored, unmeasured, selected) using `data-key-state` so the `refinement.test.mjs` `[data-state="excluded"]` count (25) stays pinned; roving tabindex and `data-magnitude` unchanged; `.optimization-point` fallback gets the same tint (CSSOM), marker, scale and key. T6: `bars()` keeps every entry (the `isFinite` filters in the sensitivity and walk-forward callers are removed); missing metric = "sin dato" label, `data-state="no-data"`, no fill, `data-sign="none"`; real zero = `data-sign="zero"` zero-width bar; explicit zero line; `--green`/`--red` fills; one shared domain (finite values, baseline, zero), positions rounded to 2 decimals; value labels are the persisted values; sensitivity baseline marker from persisted `baseline_net_profit`; headline `robust_point_fraction`/`profitable_fold_fraction` ("No disponible" when null); fold windows as axis labels via `formatSpanishDate`; `.evidence-bars` is one grid with `display: contents` rows so zero lines align. New copy: "Eje horizontal:", "Eje vertical:", "Escala de puntuación", "Leyenda de estados", "Puntuada", "Excluida de la selección", "Medida sin puntuación", "Sin medición", "★ Seleccionada", "Neto …", "Puntuación …", "sin dato", "Fracción robusta"/"Fracción rentable" (existing labels as headlines), " · base" via CSS `::after` (aria-label carries "Configuración base"). Pins replaced: sensitivity with one non-finite point `.evidence-bar` length 1 -> length 2 + one `[data-state="no-data"]` (missing point keeps its slot); `.bar-track rect:not(.bar-ground)` widths ["50","100"] -> `.bar-fill` widths ["33.33","66.67"] (bars diverge from a shared zero line); `.evidence-bars` role="group" -> role="img" with an aria-label listing every value (S25). RED: T4 8 failing, T6 7 of 8 (escape test a guard); GREEN after two test-side corrections (CSS rule grouping, `style=` check moved before the CSSOM binder). Gates: vitest 1486 passed / 7 skipped; lint only `snapshot-renderer.js:283`; build exit 0; backend 60 passed; honesty counts unchanged; no `style=`, no hex in JS, no new color. For the verifier: two-line cell figures in 49 px cells at 768-900 px, bar grid at 320 px, long aria-labels on large sensitivity grids, `--green`/`--red` fills on `--surface` contrast. Committed 6aff5276 (shared hunks in presentation.mjs and page.css, one commit). `.rtb-oos-visual-check/` removed by the parent (it reappears after test runs).

L22. Slice 2 unit D, T7 + T8 + T9 (worker mvprwuws-g-5jyu; reset label follow-up worker mvpsi1eq-h-afun). T7: catalogue cards keep their class names and gain an asset/timeframe eyebrow, a 4-KPI `.card-stats` row (net, return/DD, DD %, opened operations; the net moved from `.card-middle`, which keeps the mini chart and `.metric`), source and recorded date; a new `cardBadge` shows the documented verdict or "Veredicto no documentado" (the old `badge()` labelled any non-approved verdict "Rechazada"; the detail `badge()` is unchanged); sticky `.group-heading`; filter toolbar; counter tiles; coverage warnings as `.callout role="note"`. The reset button label is static markup in `index.html` ("Limpiar" -> "Limpiar filtros", the existing empty-state wording, per S26); the unit D runtime rewrite in page.js was replaced; a test parses the real `index.html` (RED `expected 'Limpiar' to be 'Limpiar filtros'`, then GREEN); the rest of index.html is byte-identical. T8: spacing tokens `--space-1..6`, `--prose-width`, section nav sticky only at >= 1024 px, phase selector as a `.segmented` control (`data-view` and `aria-pressed` unchanged); section titles h2; the existing `h4` sub-titles under `h3` are kept because tests pin them (no level skips). T9: no new color, no pinned value changed; validator extended to evidence-bar fills (non-text >= 3:1): dark green/surface 8.30, green/paper 9.37, red/surface 7.43, red/paper 8.39; light 6.27, 6.74, 5.91, 6.36; existing text 4.5, mark 3 and dE rules still pass (closes the L21 open check). Pins replaced: `.catalogue-columns` header texts -> per-KPI `dt` labels (header row removed; the empty-state test still expects it absent); `.card-middle .metric` -> `.card-stats .metric` (no-currency-leak assertion unchanged). New copy: "Fuente: …" on the card footer, "Veredicto no documentado", "Limpiar filtros" on the toolbar reset. RED: 10 DOM tests (8 new, 2 replaced pins) and the CSS-rule tests failed before the change; a scratch mutation of the sticky rules made both stickiness tests fail; GREEN all; palette fill checks are guards. Gates: vitest 1505 passed / 7 skipped (70 files); lint only `snapshot-renderer.js:283`; build exit 0; backend 60 passed (final-results-report 51 after the index.html change); honesty counts unchanged; no `style=`, no hex in JS; escaping covered by hostile display_name/symbol/source. Worker Chromium smoke with the real CSP header (both themes, 4 widths): no horizontal overflow, zero console/CSP errors; it caught and fixed two card layout bugs (flex children shrinking under `align-items: center`, badge clipped by a long unbreakable title). Committed 79a741c8 (T9 palette guard) and 564f55b3 (T7 + T8 share one CSS block, one commit). Worker scratch removed by the parent.

L23. V4 (verify mvpt9mwd-i-ne92, HEAD ac3ec18e): FAIL, two blockers. PASS S19, S20, S21, S22, S23, S24, S26, S27, S36 (with the L8 environmental exception); FAIL S25, S28, S37, S41. B1 (S28/S37, change-caused): in light theme the small labels (`#506070` muted) on the maximum score tint (`#c3d9f4`) measure 4.47:1 (unrounded 4.48748) < 4.5; axe color-contrast fails on the optimization points list (mission candidate `20261023-xauusd-h4-macd-rsi-candidate-003`, every width) and on the heatmap cell figures (`20260805-xauusd-h4-macd-rsi-c001`, 768/1440); `page.css:181,273,287`; both views pass with fde401d2 assets; the palette validator missed it because it does not check label ink on the maximum rendered tint. B2 (S25): with `baseline_net_profit: 10` and only null `net_profit` metrics, the two "sin dato" slots render but no zero line and no baseline marker (early return `presentation.mjs:143`). Gates: vitest 1505 passed / 7 skipped; lint only `snapshot-renderer.js:283`; build and ruff passed; backend 87 passed / 1 known environmental failure; palette 19 passed both themes; no pinned token changed vs 1d2014d6; no JS hex; no inline style; honesty counts unchanged [1,1,1,1,1,1,1,1,0,0,2,0], C13 caption 1; replaced pins of L19-L22 keep their behaviours. Browser (real API, real CSP): 32 page cases, both themes x 4 widths, 48 axe scans (26 clean; 22 non-empty = B1 plus a pre-existing synthetic duplicate-landmark advisory reproduced on both baselines); zero console errors, zero CSP violations, zero page overflow; sticky headers, sorting, heatmap focus/hover, cell figures by width, sticky nav at 1440 only, segmented control, synthetic 26-card "Cargar más" pagination, theme toggle; slice 1 charts still pass (all samples retained [30,30,30,30], styles [0,2,0,2], first OOS ordinal 31). Real data lacked retained MC distributions and historical record tables (covered synthetically). Advisories: duplicate landmark labels with simultaneous historical/native summaries (pre-existing); index 1030 px at narrow widths (S31). API PID 345732 stopped, temp DB byte-identical. 60 screenshots copied by the parent to `.acceptance-screenshots/slice-2/`; verifier scratch removed by the parent. The verifier's regression file `slice2-verifier.test.mjs` (5 tests: 3 pass, 2 fail on B1/B2) is handed to the fix worker.

L24. B1/B2 fixes (worker mvpu6hl4-j-kbjg). RED: the verifier's regression file, kept as `slice2-integrity.test.mjs` with every assertion, ran 3 passed / 2 failed (S25: 0 zero lines, expected 2; S28/S37: light/list 4.4875 < 4.5). B1: labels on a scored tint use `--text` instead of `--muted` (`.optimization-point[data-state="scored"] :is(span, small, p, dt)` and `.heatmap-cell[data-state="scored"] .cell-figures`); no new color, no pinned token changed, tint range unchanged. Label ink on tint, before (`--muted`) -> after (`--text`): light 28 % 4.49 -> 7.90, light 8 % 5.85 -> 10.30, dark 28 % 5.22 -> 7.44, dark 8 % 8.15 -> 11.61. Validator gap closed: `palette.test.mjs` "score tint label ink" (4 tests) applies the real `page.css` to real markup and checks computed ink at the 8/13/28 % tints for grid figures and list labels in both themes; mutation (removing the two CSS lines) fails `light/grid/maximum` and `light/list/maximum` at 4.4875. B2: removed the early return in `bars()` `track()`; every slot draws ground, zero line and the evidenced baseline marker over the domain of finite values + zero + baseline (zero + baseline when no metric is finite; bare zero line at 50 when there is no baseline either); fills only for finite values, "sin dato" unchanged. GREEN: regression file 5/5; vitest 1514 passed / 7 skipped (71 files); lint only `snapshot-renderer.js:283`; build exit 0; honesty counts and caption unchanged; no `style=`, no JS hex, no new copy. Real-browser axe contrast not run by the worker (V5). Committed ebbc5b15 (B1) and 57244a2d (B2 + regression file, after B1 because the file also asserts B1).

L25. V5 (verify mvpum2t8-k-dqvv, HEAD e6e7c63d): PASS, B1 and B2 resolved, no new blockers. PASS S19-S28, S36 (L8 environmental exception), S37, S41. B1: both named candidates axe-clean in Chromium 151.0.7922.34, both themes x 320/390/768/1440 (fix `page.css:291-292`); removing those rules in scratch gives 3 failing assertions (light grid/list maximum tint 4.4874836:1); corrected maximum-tint contrast dark 7.44, light 7.90. B2: `presentation.mjs:139-145` keeps references independent of fills; 8 strict-CSP browser cases show two "sin dato" slots, two zero lines, two baseline markers, zero fills; extra positive/negative/zero/absent-baseline probes GREEN, all RED with the early return restored. Gates: vitest 1514 passed / 7 skipped; lint only `snapshot-renderer.js:283`; build exit 0; ruff clean; backend 87 passed / 1 known environmental failure; palette validator 23 passed (min categorical dE dark 21.98 / light 24.26, min chroma 0.113 / 0.105, evidence-fill contrast 7.43-9.37 / 5.91-6.74); honesty counts identical to 1d2014d6 [1,1,1,1,1,1,1,1,0,0,2,0], caption 0 -> 1; no inline style, no chart-JS hex, theme literals unchanged. Browser: 32 real + 26 synthetic cases, 58 axe scans, 410 checks; zero axe violations, console errors, page errors, CSP violations or overflow; slice 1 charts (canvas, zoom/reset, keyboard, Solid crosshair, recolor, attribution, caption) pass. API PID 298952 stopped (8011 refuses), temp DB byte-identical, ports 8010/5183 untouched. 78 screenshots copied by the parent to `.acceptance-screenshots/slice-2/v5/`; verifier scratch removed by the parent. Open: the verifier offers an extra S25 boundary test (`evidence-null-boundaries.test.mjs`, baselines 10/-10/0/null), not added; and the decision whether a bare zero line should be drawn when there is no finite metric and no baseline. Slice 2 stops here for orchestrator review; slice 3 not started.

L26. Orchestrator review of slice 2 (verbatim):
> Revisión del orquestador de la slice 2 (registrar verbatim en el ODD como L26): verifiqué f1e18e6c, status limpio salvo .acceptance-screenshots/, 9 archivos desde 6fe934d7, cero style= en fuentes finales, recuentos de honestidad idénticos a 1d2014d6 en ambos árboles. Decisiones: (1) APROBADO: copy 'Fuente: …' en el pie de tarjeta, 'Veredicto no documentado' en cardBadge, h4 bajo h3 sin saltos. (2) CORRECCIÓN F4 (S42) antes de la slice 3: la cabecera del detalle (page.js:1452) sigue llamando badge(payload.verdict), que etiqueta cualquier veredicto no aprobado como 'Rechazada para demo'; el mismo resultado sin veredicto diría 'Veredicto no documentado' en el catálogo y 'Rechazada para demo' en el detalle. Aplicar en el detalle la misma regla que cardBadge (approved/rejected -> badge; otro/ausente -> 'Veredicto no documentado'), test-first (RED con el detalle actual), sin tocar la copy de approved/rejected. Checks: vitest + lint. Commit fix(report). (3) ADOPTAR el test extra del verificador evidence-null-boundaries.test.mjs (baselines 10/-10/0/null), mismo tratamiento que los anteriores; commit test(report). (4) DECISIÓN: la línea cero desnuda cuando no hay métrica finita ni baseline se mantiene dibujada: es una referencia, no un dato, y 'sin dato' ya declara la ausencia. Registrar. (5) AUTORIZADA la slice 3 (I1-I6) con S31 obligatorio: el índice mide 1030 px a 320/390/768; debe quedar sin desborde horizontal en ambos temas y los 4 anchos, con tablas dentro de su propio wrapper overflow-x. Restricciones: copy pinned por test_reporting_index_stages.py intacta, sin reformular textos, assets inlined como hoy, sin atributos style=, sin recomputar métricas, sin inventar veredictos (las filas no traen veredicto), KPI del masthead solo conteos. ODD: explorer -> workers -> verify con navegador real en ambos temas y 4 anchos, capturas en .acceptance-screenshots/slice-3/. Orden: F4, test extra, luego slice 3. Frená con el reporte de la slice 3; no empieces el cierre.

L27. Outcome of L26: decision (1) approved. F4 (S42) opened: the detail header must apply the cardBadge rule. X1 (S43) adopts the verifier's `evidence-null-boundaries.test.mjs`. Decision (4) recorded: the bare zero line stays drawn when there is no finite metric and no baseline; it is a reference, not a datum, and "sin dato" already declares the absence. Slice 3 (I1-I6) authorized with S31 mandatory (S44), after F4 and X1; the closure is not authorized.

L28. F4 + X1 (worker mvpvhm71-l-qwe3; checks vitest + lint, per S42). F4: `badge()` now carries the former `cardBadge` rule (approved/rejected -> existing badge, copy and class unchanged; any other value or absent -> "Veredicto no documentado"); `cardBadge` removed, the catalogue calls `badge(item.verdict)` with unchanged output; only callers are the catalogue card (`page.js:1059`) and the detail header (`:1452`). Test "F4 verdict badge" renders the real detail header and catalogue card for approved, rejected, absent, null and "pending" and asserts identical text and class: RED for absent/null/"pending" (detail said "Rechazada para demo"), GREEN 5/5. Not touched (outside S42): `page.js:1365` still prints a "Veredicto: Aprobada/Rechazada para demo" text row from `recorded_summary.verdict`, so a missing or unknown verdict there still reads "Rechazada para demo" (open question for the orchestrator). X1: `evidence-null-boundaries.test.mjs` exactly as given, 4/4 on current code; restoring the early return in `bars()` `track()` (isolated scratch root) fails all 4. Gates: vitest 1523 passed / 7 skipped (72 files); lint only `snapshot-renderer.js:283`; honesty and verdict copy unchanged; no new copy, no `style=`, no JS hex. Committed e330c7c9 (F4) and 1ef00794 (X1). The worker's scratch held a `node_modules` junction to the worktree; the parent removed the junction non-recursively first (worktree `node_modules` intact, 304 entries) and then the scratch; `.rtb-oos-visual-check/` (vitest gate-capture reports) removed.

L29. Slice 3 explore (explorer mvpvhm74-m-217n, HEAD bba67714). Generator `render_index_page()` `backend/src/rtb/reporting/index_page.py:168-207`, skeleton `:235-277` (theme-color `#eef0f2`/`#0e1013`), copy merged from `COPY` + MC copy + index accessibility copy (`:185-195`); asset order from `backend/src/rtb/reporting/assets.py:52-62,125-151` (tokens.css, base.css, index/page.css; format.js, charts.js, criteria.js, snapshot-renderer.js, index/page.js). Read-only regeneration for acceptance: `render_index_page(scan_reports(<main reports root>), generated_at=..., root_label=...)` written to a temp dir, never the writer's `_refresh_index()` (`sink.py:1006-1030`), which writes into the reports root. `index/page.js`: IIFE using `RTBFormat` (F) and `RTBCharts`, `F.applyCopy(D.copy)` at `:101`, DOM/textContent only; masthead `:105-119,154-174`; refresh `:121-150`; newest-first groups `:220-253`; pipeline/exploratory blocks `:275-320` (provenance only as block headings, no per-row chip); `renderBlock` `:408-587` with tables in `.scroll` (`:528-529`); `aria-describedby` `:560-568`; MC distribution/cost `:584-830` (distribution in `.scroll` `:668-670`); filters `:340-400`; definitions `:830-870`. `.scroll` in `shared/base.css:719-760` already gives `overflow-x` with nowrap cells; the cause of the 1030 px width is NOT yet established (candidates: flex children of `.panel`/`.wrap` without `min-width: 0` `shared/base.css:20-34,50-66`, long unbreakable identity/stage/search-cost text, the definitions grid `max-content` term column in `index/page.css`), so it must be measured per element in a browser before fixing. Tokens: `shared/tokens.css:16-18,55-60` light, `:76-104,107-135` dark (`--good-ink`, `--crit`, `--crit-wash`, `--good-wash`). No quantile ladder exists in index rows besides the MC distribution levels table (`page.js:654-667`); `shared/charts.js:1491-1627` has `percentileLadder()` (fit to be assessed). Tests: `frontend/report/index/page.test.js` (jsdom behaviour), `backend/tests/test_reporting_index_stages.py` (stage literal, MC copy, required copy keys in page source, theme-color), `test_reporting.py:1005-1088`, `test_report_search_cost_index.py`. Risk noted by the parent: I1 tiles and the I2 chip need visible labels while S29 forbids adding or renaming copy keys; labels must come from existing keys or the work stops for a decision. Split, sequential: U1 = I1 + I2 + S31 overflow; U2 = I3 + I4; U3 = I5 + I6.

L30. Slice 3 U1, I1 + I2 + S31 (worker mvpvy3p3-n-4feq). S31 culprit measured in Chromium on the read-only regenerated index: the `<dd>` values of the retained cost record inside `details.mc-distribution` (a 64-character hash `scrollWidth` 498 and a one-line JSON string 945, both in a 260 px box); the boxes fit, so only `scrollWidth` vs `clientWidth` found it; the listing tables already scroll inside `.scroll` (1725 in 298 px). Fix: `.mc-distribution dt, dd { min-width: 0; overflow-wrap: anywhere }` in `index/page.css` (no shared file). `scrollWidth` before -> after, both themes: 320: 1030 -> 320; 390: 1030 -> 390; 768: 1030 -> 768; 1440: 1440 -> 1440; zero console errors; axe color-contrast `[]` light/dark at 320 and 1440. I1: count-only tiles in `#index-kpis` over the whole listing (not the filtered view), labels from existing copy: total `index_count_one/many` without `{n}` ("informe(s)"), pipeline `index_block_pipeline` ("Del pipeline"), exploratory `index_block_exploratory` ("Exploración"), latest `index_col_generated` ("Generado", newest `generated_at` or "—"); real data 1524 / 1269 / 255; tiles hidden on an empty listing. Missing label: a "candidates" tile has no plural key (`index_phase_candidate`/`foot_candidate` "Candidato" are a phase badge for groups that also include designs), so the tile is not built (open question). I2: tables get `data-table` in their `.scroll` wrapper, `num` and `cell-null` cells, zebra `--panel-2`, hover `--ground`; per-row chip `tag prov-pipeline`/`prov-exploratory` in the stage cell reusing `index_block_*` (no new column, column heads are pinned). Tint rule: only columns declaring `tint` in `METRIC_COLUMNS`: `return_to_max_drawdown` by sign around 0, `profit_factor` around its break-even 1; drawdown, stagnation, trades and size are magnitudes, never tinted; break-even, null and non-finite neutral. Contrast: `--crit` on `--crit-wash` is 4.35:1 in light, so light uses `--sign-negative-ink: color-mix(in srgb, var(--crit) 85%, var(--ink))` (existing tokens, no new hex), dark `--red`; every pair tested in both themes by parsing `tokens.css`. RED: 21 of 23 new tests failed (hostile stage text and untinted magnitudes passed as guards); GREEN `page.test.js` 106/106; no pins replaced. Gates: vitest 1571 passed / 7 skipped; lint only `snapshot-renderer.js:283`; build exit 0; pytest `test_reporting_index_stages.py` + `test_reporting.py` + `test_report_search_cost_index.py` 224 passed; no Python changed; no `style=`, no JS hex, no new copy keys, theme-color unchanged. Committed f25208fe (one commit: page.js and page.css mix the three parts). Worker scratch and stray /tmp helpers removed by the parent.

L31. Slice 3 U2, I3 + I4 (worker mvpwss4v-o-8hze). I3: sort buttons only on the five metric heads; header text, `title` and `aria-describedby` stay on the `th`; `aria-sort` on the `th`; cycle ascending -> descending -> default; ordering by stored `data-sort-value`, missing/non-finite last in both directions, ties keep default order. Decision (worker): sort state per block (`sortState` keyed by candidate and block) re-applied on every render, so filters and live refresh keep the order and the header claim; the state is dropped when the column disappears (tests: filter, refresh, refresh removing the column). I4: filters as a toolbar with the existing selects and summary in the same order, `role="region"` labelled by the existing "Filtrar" label (axe `region` flagged the strip outside every landmark, pre-existing at HEAD; now fixed). Definitions were already a `<details>`; restyled as a panel. Decision (worker, per the parent's condition): default OPEN, because in Chromium a closed `<details>` removes its content from the accessibility tree and `aria-describedby` stops resolving; it opens once and a reader's collapse survives re-renders; when collapsed, the description still reaches AT via `title` (also on the sort button); verified in the accessibility tree. Cost: the open panel is 525 px tall at 320 px. Labels: only existing keys via `F.label`; none added, renamed or missing; sort glyphs are CSS generated content with empty alt text. RED: 19 of 25 new tests (6 guards); GREEN `page.test.js` 133 (106 + 27); pins replaced: none. Gates: vitest 1598 passed / 7 skipped; lint only `snapshot-renderer.js:283`; build exit 0; pytest 224 passed; no `style=`, no JS hex, no innerHTML. Chromium (read-only regenerated index, light/dark, 320 and 1440): page `scrollWidth` = `clientWidth`; sort cycle and default restore correct; sort survives a filter change; zero console errors; axe leaves one violation, `scrollable-region-focusable` on `.mc-distribution > .scroll`, identical at HEAD on a `git archive` baseline (pre-existing), handed to U3 (I5). Screenshots `.acceptance-screenshots/slice-3/u2/`. Committed cb589922 (one commit; files shared). Worker scratch removed by the parent.

L32. Slice 3 U3, I5 + I6 (worker mvpxkz71-p-mz08). I5: distribution table in the U1 idiom; its `.scroll` wrapper gets `tabindex="0"`, `role="region"` and an `aria-label` equal to its summary text (includes the run timestamp, so names are unique), clearing the pre-existing `scrollable-region-focusable` (L31). Context, policy and cost `dl` lists become `table.data-table.mc-facts` with `th[scope=row]` and an `aria-label` from the existing h4 label; no header row (no index copy keys for "Concepto"/"Valor"); value cells override the shared nowrap with `white-space: normal; overflow-wrap: anywhere` so 64-char hashes and one-line JSON wrap (keeps the S31 fix, L30). Ladder: page-local `figure.mc-ladder` per stored metric (levels as dots, original as a rotated square, worst observed as an end bar; each row's own min..max axis as a drawing transform, positions rounded to 2 decimals; `role="img"` aria-label with every persisted value as printed; visible readout with first/last levels and every unavailable level, e.g. "Nivel 60 %: No disponible"; a row with no values shows "No disponible" and no SVG; no path/polygon/fan; label font 17 units under 480 px, plot capped at 480 px). Shared `RTBCharts.percentileLadder` not used: host-id based, one series, a single observed marker, no end marker and no per-row axis; adapting it would change a shared file. Labels via `F.label` only: `mc_dist_level`, `mc_dist_row_original`, `mc_dist_row_worst`, `mc_dist_row_coverage`, `mc_dist_unavailable`, `mc_dist_context`, `mc_dist_policy`, `mc_dist_cost`; none added or renamed. Missing: the sentence "La posición usa el rango propio de cada fila y solo es dibujo: los valores impresos son los registrados." has no index copy key, so it is omitted (the per-row axis is not disclosed in prose on the index; open question). Pins replaced (old -> replacement -> behaviour): two `dt`/`dd` helpers -> `th[scope=row]`/`td` (same capital-label and cost-fact assertions); S31 CSS guard `.mc-distribution dt/dd { overflow-wrap: anywhere }` -> `.mc-distribution .mc-facts th/td` plus a `white-space: normal` guard on `td` (long tokens still wrap); distribution row selector scoped to `.mc-distribution-table tbody tr`; policy labels added to the test's local copy fixture. RED 19 (16 new tests + replaced pins); GREEN `page.test.js` 147/147. Chromium on the read-only regenerated index (real MC row `20261025-xauusd-h1-macd-rsi-candidate-002`, 10 ladders) and a scratch variant (synthetic row with null levels, an all-null metric and a 300-char JSON value, 19 ladders), 320/390/768/1440 x light/dark: `scrollWidth == clientWidth` everywhere, axe `[]` everywhere, 0 console errors, no zero-size plot, scroll region focusable, key/value tables fit. Screenshots `.acceptance-screenshots/slice-3/u3/`. Gates: vitest 1612 passed / 7 skipped; lint only `snapshot-renderer.js:283`; build exit 0; pytest 224 passed; no Python changed; no `style=`, no JS hex, no innerHTML. Worker scratch removed by the parent.

L33. V6 (verify mvq0le2q-q-avnm, HEAD 80cb8a2d): FAIL, two blockers. PASS S29, S31, S32, S33, S35, S36 (L8 environmental exception), S42, S43, S44; FAIL S30, S34. B1 (S30, required but not implemented): the masthead has four tiles (`index/page.js:151-180`); the candidate count is missing (real listing: 28 distinct candidate groups, separate from design groups); L30 recorded the label question but nothing waives S30. Root conflict: S30 requires the tile, S29/S44 forbid adding copy keys, and no existing key labels it — needs an orchestrator decision. B2 (S34, change-caused by U3): the auto-sized key/value cost tables (`index/page.css:134-148`, `page.js:808-825`) squeeze the label column to 21.52 px at 320 and 26.08 px at 390; "Swap adicional por lote…" is 502 px tall at 320 and even "Fuente" wraps; the baseline `dl` labels were readable (screenshots `index-cost-320.png` vs `baseline-index-cost-320.png`). Gates: vitest 1612 passed / 7 skipped; lint only `snapshot-renderer.js:283`; build and ruff clean; backend five modules 302 passed / 1 known L8 failure (baseline reproduces it). S29: Python copy dicts unchanged vs 1d2014d6, every `F.label` key resolves, asset order unchanged, `file://` makes zero network requests. Chromium 151.0.7922.34: 16 index axe scans (real + long-token, 8 combinations each) `[]`, no document overflow, tables scroll internally, hashes/JSON wrap; 8 final-results regression scans `[]`, charts non-zero, no overflow/CSP errors; zero console/page errors; rendered tint contrast min 5.49 light / 5.00 dark; real tiles 1524 / 1269 / 255 / 2026-10-25 22:52:56; sort by stored value with nulls last survives filters and deferred refresh; default order and all 1,524 rows' cell values unchanged; definitions open with five button descriptions resolving in the accessibility tree. F4: restoring pre-F4 code 3 failed / 2 passed, current 5 passed. X1: restoring the early return fails 4/4. Honesty counts unchanged, caption 1. Facts: `final-results/page.js:1365` still maps an absent/unknown `recorded_summary.verdict` to "Rechazada para demo" (pre-existing, L28); the index ladder lacks the per-row-axis prose (no copy key, L32). 31 screenshots copied by the parent to `.acceptance-screenshots/slice-3/v6/`; API stopped, temp DB unchanged; verifier scratch removed by the parent (247 reparse points from pytest deleted non-recursively first; worktree `node_modules` intact). The verifier supplied regressions for B1 (five tiles, candidate count 2 on a fixture) and B2 (Playwright layout test at 320/390).

L34. B2 fix (worker mvq1gz0i-r-f72f). Cause: with automatic layout, `overflow-wrap: anywhere` on `th` made the label's minimum width one glyph, so 64-char hash values took the space. Fix (CSS only): `table.mc-facts` `table-layout: fixed`; `th` `width: 46%` below 768 px and `16rem` from 768 px, `text-align: left`, `overflow-wrap: break-word` (breaks between words; only a word that cannot fit alone is split); `td` keeps `white-space: normal; overflow-wrap: anywhere`. 40 % still split "Multiplicadores" at 320, so 46 % was measured; `clamp()` was ignored by the cell; stacking would have rebuilt the markup. Measured on the read-only regenerated real index, before -> after (light = dark; dark 1440 "before" timed out): label column 320 21.5 -> 105.8 px, 390 26.1 -> 138, 768 50.8 -> 256, 1440 77.7 -> 256; "Fuente" lines 3 -> 1 (320), 2 -> 1 (390); swap label 25 lines/502 px -> 4/82 (320), 17/342 -> 3/62 (390), 9 -> 2 (768), 6 -> 2 (1440); `scrollWidth == clientWidth` at all 8 combinations before and after; axe `[]` at 320/1440 both themes; zero console errors. RED/GREEN: the verifier's Playwright test runs reliably inside `npm test` (3/3 passes), added as `frontend/report/index/cost-layout.test.js` (60 s launch/test timeout; it adds a real-Chromium dependency to the unit run); with the old CSS it failed ("Fuente" 3 lines at 320, 2 at 390), green with the fix. Pins replaced: S31 `overflow-wrap: anywhere` guard now on `td` only; `white-space: normal` guard matches the shared `th, td` rule; the `th … anywhere` pin removed (labels use `break-word`); new S34 pin for `table-layout: fixed`, percentage label width, `break-word` on labels and `16rem` from 768 px. Gates: vitest 1615 passed / 7 skipped; lint only `snapshot-renderer.js:283`; build exit 0; pytest 224 passed; no copy, no `style=`, no shared files; B1 untouched. Committed 788fe9b0. Worker scratch removed by the parent.

L35. V7 (verify mvq2ho37-s-equ9, HEAD 2bf48f78): B2 resolved, B1 still open. PASS S29 (all 823 copy keys and values match 1d2014d6; `file://` zero network), S31, S32, S33, S34, S35, S36 (L8 exception reproduced at baseline), S42, S43, S44; FAIL S30 (B1: four tiles, 28 candidate groups without a count tile; `index/page.js:151-180`; awaits the orchestrator's decision). B2: real and long-token index, both themes x 320/390/768/1440: label column 21.52 -> 105.80 px (320), 26.08 -> 138 (390), 50.78 -> 256 (768), 77.72 -> 256 (1440); "Fuente" one line everywhere; 34 label cells per case checked character by character, zero mid-word splits; hashes/JSON wrap inside value cells; no overflow; swap label at 320 25 lines/502 px -> 4/82. 16 index + 8 final-results axe scans `[]`; final-results catalogue/detail charts render, no overflow, console/page errors or CSP violations; all 1,524 default rows and scalar cells equal baseline; tint contrast min 5.49 light / 5.00 dark. Gates: full `npm test` twice 1615 passed / 7 skipped (177.22 s / 157.40 s); `cost-layout.test.js` alone three times 2/2 (~0.96 s), no flake; lint only `snapshot-renderer.js:283`; build passed; ruff passed; backend 302 passed / 1 known L8 failure; honesty counts unchanged, caption 1. Advisory: `cost-layout.test.js` checks only "Fuente"; the verifier offers `cost-label-words.test.js` (every label word intact and values wrapping, both themes x 4 widths; 8 GREEN, 8 RED with V6 CSS), not added. 34 screenshots copied by the parent to `.acceptance-screenshots/slice-3/v7/`; API stopped, temp DB byte-identical, ports 8010/5183 untouched; verifier scratch removed by the parent (225 pytest reparse points deleted non-recursively first; worktree `node_modules` intact). Slice 3 stops here for orchestrator review with B1 open; closure not started.

L36. Orchestrator review of slice 3 (verbatim):
> Revisión del orquestador de la slice 3 (HEAD d777053e). Registrá este mensaje verbatim como L36 y las decisiones como S45-S49. Verifiqué por mi cuenta: 14 commits desde f1e18e6c, status limpio salvo .acceptance-screenshots/, cero style= en frontend/report (sin vendor/tests), recuentos de honestidad idénticos a main [1,1,1,1,1,2,1,1,0,0,2,0], backend solo tocado en final_results_report.py y su test. Aprobado: S31 (la causa eran los hashes/JSON, bien medido), I2, I3, I4, I5, el fix B2 y la regla de tinte (solo columnas con signo o break-even; magnitudes nunca). Decisiones:
>
> (1) B1 / S45. Enmienda a S29: autorizo exactamente DOS claves de copy nuevas, ambas SOLO en _INDEX_ACCESSIBILITY_COPY (backend/src/rtb/reporting/index_page.py:213), nunca en COPY ni en los dicts de Monte Carlo compartidos con otras páginas. Clave 1: index_kpi_candidates = "Candidatos". El tile cuenta grupos de candidato distintos (los que hoy llevan la insignia de fase "Candidato"; los grupos de diseño NO cuentan), sobre el listado completo, igual que los otros tiles. Resultado: 5 tiles. Test primero: pin en test_reporting_index_stages.py de que la página embebe las dos claves nuevas y de que ninguna clave existente cambió; en page.test.js el test de 5 tiles del verificador (candidate count 2 en la fixture). Ruff + pytest del módulo.
>
> (2) S46. Clave 2: index_mc_ladder_note = "La posición usa el rango propio de cada fila y solo es dibujo: los valores impresos son los registrados." (idéntica a final-results/presentation.mjs:457). Se muestra como leyenda del grupo de escaleras del índice, una vez por bloque mc-distribution, vía F.label. Test en page.test.js. Mismo commit que (1): feat(report): count candidates and disclose the ladder axis on the index.
>
> (3) S47. Panel de definiciones: default responsivo. Abierto por defecto desde 768 px; cerrado por defecto debajo de 768 px (matchMedia en el primer render, una sola vez; el toggle del lector sigue sobreviviendo re-renders como hoy). Debajo de 768 px la descripción llega a AT por el title del th y del botón de orden, que ya existe. Test primero en jsdom (stub de matchMedia para ambos lados) y verificación en Chromium real a 320 (cerrado, title resuelve) y 1440 (abierto, aria-describedby resuelve en el árbol de accesibilidad). Commit fix(report): collapse the index definitions below 768px.
>
> (4) S48. Adopto cost-label-words.test.js del verificador y REEMPLAZA a cost-layout.test.js (es superconjunto; no quiero dos tests de Chromium para lo mismo). Condición: si el ejecutable de Chromium de Playwright no existe, el test se marca skipped con el motivo explícito en el mensaje; en esta máquina debe correr. Commit test(report): check every index cost label word in real Chromium.
>
> (5) S49 = F5. final-results/page.js:1365: la fila "Veredicto" de recordedSummary aplica la misma regla que badge(): "approved" -> Aprobada para demo, "rejected" -> Rechazada para demo, cualquier otro valor o ausente -> "Veredicto no documentado". Nunca se deriva. Test primero (approved, rejected, absent, null, "pending"), vitest + lint. Commit fix(report): show undocumented recorded verdicts as such.
>
> Orden: (5), (1)+(2), (3), (4), cada uno con su worker ODD y commit propio; después un verify completo V8 (S36, S37 ambos temas y los 4 anchos, copy pinned, honestidad vs main, valores de las 1524 filas, axe, CSP, file:// sin red, screenshots en .acceptance-screenshots/slice-3/v8/). Las capturas siguen SIN trackear; no se commitean PNG. Frená con el reporte de V8; el cierre sigue sin autorizar.

L37. Outcome of L36: S31, I2-I5, the B2 fix and the tint rule approved. S29 amended by S45: exactly two new copy keys, only in `_INDEX_ACCESSIBILITY_COPY`. Tasks: F5 (S49) and K1 (S45 + S46) run first (disjoint files; commits land in the ordered sequence F5, K1), then DP (S47) and W1 (S48), then V8 (S50). Screenshots stay untracked; closure not authorized.

L38. F5 + K1. F5 (worker mvq3zyn2-t-9454): new `verdictText(verdict)` ("approved" -> "Aprobada para demo", "rejected" -> "Rechazada para demo", anything else including absent/null -> "Veredicto no documentado"); `badge()` uses it with unchanged markup and class; the recorded-summary "Veredicto" row (`page.js:1370`) uses `verdictText(summary?.verdict)`; nothing derived, no new copy. Test "F5 recorded summary verdict row follows the badge rule": RED 3 failed (absent, null, "pending" showed "Rechazada para demo") / 2 passed, GREEN 5/5; F4 tests still 5/5; the only verdict readers are this row, the detail badge and the catalogue `badge(item.verdict)`. final-results folder 498 passed / 3 skipped. Committed 3c703429. K1 (worker mvq3zyn5-u-s6uj): `index_kpi_candidates` = "Candidatos" and `index_mc_ladder_note` (byte-identical to `presentation.mjs:457`, pinned by a second test) added only to `_INDEX_ACCESSIBILITY_COPY`; the fifth tile counts distinct slugs whose first row has `phase === "candidate"` (the rule behind the "Candidato" badge; design-only groups excluded), over the full listing, placed before "Generado"; the note is a `p.note.ladder-note` after the ladder legend, once per `mc-distribution` block that has ladders (separate paragraph keeps the legend's exact-text pin). Python pin: exact values, only in the index dict, absent from shared dicts, embedded copy equals shipped dicts, index dict keys = the nine existing + two new. RED 5 JS + 1 Python (`KeyError: 'index_kpi_candidates'`), GREEN `report/index` 153/153 and the pins. Pins changed: "states the totals" and "shows a dash" expect the fifth tile (totals: `["Candidatos", "0"]` on the phase-less fixture). Real index: informes 1524, Del pipeline 1269, Exploración 255, Candidatos 28, Generado 2026-10-25 22:52:56; Chromium 320/1440 both themes: 5 tiles, no overflow, axe `[]`, zero console errors; note visible in the one block with a recorded distribution (of 226 `mc-distribution` blocks). Gates (both workers' changes present): vitest 1623 passed / 7 skipped (73 files); lint only `snapshot-renderer.js:283`; build OK; ruff clean; backend three modules 226 passed. Committed db989441. Scratch removed by the parent.

L39. DP + W1. DP (worker mvq4w70v-v-1z5b): `applyDefinitions` (`index/page.js:1161`) sets `box.open = !window.matchMedia || window.matchMedia("(min-width: 768px)").matches` in the create-once branch, so only the first render decides; the reused element keeps the reader's toggle across re-renders; no `matchMedia` -> open. Seven tests (S47) with a counting `matchMedia` stub: open at 768/1440, closed at 767/320, re-render at 320 keeps the reader's choice with one `matchMedia` call, later media change does not override, `title` on all 5 `th` and sort buttons with the same text, no `matchMedia` -> open. RED 3 of 7 (closed below 768, first render only, no override; 4 already held), GREEN `report/index` 166/166. Chromium on the read-only regenerated index via `file://`, light = dark: 320 panel closed, "F. GANANCIA" header and sort button describe "Factor de ganancia: bruto ganado / bruto perdido" and "RR/DD MÁX" "Retorno sobre drawdown máximo: cuánto rindió por unidad de la peor caída" from `title`; 1440 panel open, same descriptions via `aria-describedby` (identical text, so the source is not separable; describedby takes precedence); no overflow, axe `[]`, no console errors. Committed c2696cdb. W1 (worker mvq4w70x-w-ht8m): `cost-label-words.test.js` = the verifier's test plus a guard `available = existsSync(chromium.executablePath())`; when missing, each test is skipped with "skipped: Playwright Chromium executable not found at <path>" in its name and a `console.warn`, and `beforeAll` launches only when available; `cost-layout.test.js` deleted (its "Fuente on one line" check is covered: no label word may split). Current CSS 8/8 (1.20/1.18/1.17 s); 9d6e59e5's pre-B2 `page.css` in scratch fails 8/8 (split "Fuente", "Perfil", "Multiplicadores", "Swap"); skip branch with `PLAYWRIGHT_BROWSERS_PATH=C:/nonexistent-pw-w1` prints the reason, 8 skipped, exit 0. Gates (both): vitest 1636 passed / 7 skipped (73 files); lint only `snapshot-renderer.js:283`; build exit 0. Scratch removed (W1's junction removed non-recursively by the worker; worktree `node_modules` intact).

L40. V8 (verify mvq5d7uw-x-83u3, HEAD 156a9c10): no change-caused blocker; strict S37/S41 FAIL only for a pre-existing axe `landmark-unique`. PASS S1, S2, S7-S18, S20-S36 (S36 with the documented baseline exceptions), S39, S40, S42-S50; context S3-S6, S19, S38. Finding (advisory, pre-existing): on real detail pages with historical artifacts (e.g. candidate `20260805-xauusd-h4-macd-rsi-c001`) the historical and native summary regions reuse accessible names (`frontend/report/final-results/page.js:1316-1318`); all 16 current detail scans report `landmark-unique` and four 1d2014d6 controls (320/1440, both themes) reproduce it; this was the L23 advisory, previously seen only synthetically. Browser: 72 current axe scans, 56 clean, 16 = that violation; zero console/page errors, CSP violations or document overflow. Index: both themes x 4 widths x real/long-token clean, zero `file://` network requests, all 1,524 rendered scalar rows and default order equal baseline, tiles 1,524 / 1,269 / 255 / 28 / 2026-10-25 22:52:56; 823 existing copy keys unchanged plus exactly the two authorized keys. S45-S49 pass (AX title/describedby, real cost labels, five verdict values). Gates: frontend 1,636 passed / 7 skipped; focused palette/cost 31 passed; missing-browser branch 8 skipped with reason; lint only `snapshot-renderer.js:283`; build and ruff passed; backend five modules 304 passed / 1 known L8 failure; the two S36 shape failures reproduce (current 58 passed / 2 failed; baseline controls 85 passed / 3 known failures). Honesty counts unchanged [1,1,1,1,1,1,1,1,0,0,2,0], C13 caption and ladder note verified; zero literal `style=`; no new JS hex; vendor and node_modules sha256 1bb1ee79.... 124 screenshots copied by the parent to `.acceptance-screenshots/slice-3/v8/` (untracked); API stopped (8011 refuses), temp DB unchanged (8d064860...), ports 8010/5183 untouched; verifier scratch removed by the parent (359 pytest reparse points deleted non-recursively first; worktree `node_modules` intact). The verifier offers `v8-verifier.test.mjs` (S49: header badge and recorded row stay independent; 3 passed, 1 failed with the pre-F5 expression), not added. Stops here for orchestrator review; closure not authorized.

L41. Orchestrator review of V8 (verbatim):
> Revisión del orquestador de V8 (HEAD eb231925). Registrá este mensaje verbatim como L41 y las decisiones como S51-S53. Verifiqué: 4 commits desde f701c812 (c2696cdb, 6ed19cdf, 156a9c10, eb231925), status limpio salvo .acceptance-screenshots/ sin trackear. Aprobado todo lo reportado en V8.
>
> (1) S51 = F6, landmark-unique: se corrige ANTES del cierre; S37 pide axe sin violaciones y no acepto deuda en accesibilidad cuando la corrección no requiere copy nueva. Causa confirmada en final-results/page.js:1316: summaryTables() genera role=region con aria-label "<label>: métricas locales" y se invoca para el resumen histórico y para el nativo, así que dos regiones comparten el nombre. Fix: summaryTables() recibe el rótulo del panel anfitrión (el texto del h2 que YA existe en cada panel, histórico y nativo) y compone el nombre accesible con ese contexto, por ejemplo "<h2 anfitrión> · <label>: métricas locales"; alternativa equivalente: aria-labelledby apuntando al heading del panel anfitrión y al h3 propio. Sin claves de copy nuevas, sin cambiar el texto visible, sin tocar valores. Test primero en page.test.mjs: renderizar un detalle con resumen histórico y nativo y afirmar que todos los nombres accesibles de las regiones son distintos (RED con el código actual). Verificación en Chromium real con el artefacto histórico 20260805-xauusd-h4-macd-rsi-c001 en los dos temas: axe [] incluyendo landmark-unique. Commit fix(report): give each summary table region a unique accessible name.
>
> (2) S52: adopto v8-verifier.test.mjs tal como está. Commit test(report): pin that the header badge and recorded row read their own verdict.
>
> (3) S53, cierre AUTORIZADO después de (1) y (2) y de un verify acotado V9 (vitest completo, lint, build, ruff, pytest de los módulos de reporting, axe en final-results con el artefacto histórico real en los dos temas y 4 anchos, honestidad vs main, copy pinned). Cierre = cerrar el documento ODD (log, tareas, lista final de commits de la rama desde 1d2014d6 con una línea cada uno, evidencia y limitaciones) y un reporte final de la rama para mí. Las capturas .acceptance-screenshots/ quedan SIN trackear: no se commitea ningún PNG. NO hagas merge, NO toques main, NO reinicies ningún servidor: la integración es mía y necesita autorización del operador. Frená con el reporte final.

L42. Outcome of L41: V8 approved. F6 (S51) and X2 (S52) run in parallel (disjoint: page.js/page.test.mjs vs a new test file; commits land F6 then X2), then V9 (S53), then the closure (S53): ODD log, tasks, one-line commit list since 1d2014d6, evidence and limitations, and a final branch report. Screenshots stay untracked; no merge, no main, no server restarts.

L43. F6 + X2. F6 (worker mvq6ii7v-y-18bw): `summaryTablesHtml(run, phase, host)` takes the host panel label; group regions are named "<host> · <label>: métricas locales" and the `.summary-tables` wrapper section (also a landmark with the same duplicate) "Detalle resumido de métricas · <host>", through `escapeText`; the three callers pass the historical card h2 title ("OOS histórico documentado"/"IS histórico documentado"), the native `runCard` title (the text of its "Resumen principal · …" h2) and `phaseCard` "IS exploratorio M1"; no copy keys, h3 and caption unchanged. Other regions checked and already distinct ("Resumen principal · <title>", "<title>: registros históricos", "desglose histórico" by key, "Mapa de configuraciones medidas", "Detalle de puntos de sensibilidad", "Ubicación", "Secciones del informe"). Before: "Rentabilidad/Riesgo/Operaciones y duración: métricas locales" and "Detalle resumido de métricas" twice each; after, distinct per host (e.g. "OOS histórico documentado · Rentabilidad: métricas locales" vs "OOS final · autenticación no disponible · Rentabilidad: métricas locales"). Test "gives every summary region of a detail with historical and native summaries its own accessible name": RED `expected [ Array(4) ] to deeply equal []`, GREEN; visible headings unchanged and the names never appear in textContent. Chromium with the real historical artifact of `20260805-xauusd-h4-macd-rsi-c001` (API from worktree code on 8011, temp DB copy; the artifact directory copied temporarily into the gitignored worktree `backend/var/reports/` and removed afterwards), light/dark x 320/1440: axe `[]` including `landmark-unique`, 21 landmarks with unique names, zero console/CSP errors, no overflow; API PID 358100 stopped. Committed 909da293. X2 (worker mvq6ii7y-z-ff94): `v8-verifier.test.mjs` exactly as given, 3 passed; scratch copy with the pre-F5 row expression fails 1 ("keeps header approved separate from recorded verdict pending": `expected 'Rechazada para demo' to be 'Veredicto no documentado'`) / 2 passed. Committed 8a5b4af1. Gates: final-results 502 passed / 3 skipped (12 files); full vitest 1640 passed / 7 skipped (74 files); lint only `snapshot-renderer.js:283` (rechecked by the parent after both workers). Scratch removed.

L44. V9 (verify mvq6zhir-10-otyd, HEAD 4708e97b): functional PASS. Vitest 1640 passed / 7 skipped; lint only `snapshot-renderer.js:283`; build and ruff OK; pytest over the seven reporting modules 362 passed / 3 known failures (L8 environmental read-path + the two S36 `monte_carlo`-key failures), baseline 358 passed / the same 3. Chromium, real CSP, API from worktree code on 8011 with a temp DB copy: detail of `20260805-xauusd-h4-macd-rsi-c001` with its real historical artifact plus the catalogue, both themes x 320/390/768/1440: 16/16 axe `[]` (incl. `landmark-unique`), zero console/CSP errors, no overflow. Honesty counts vs 1d2014d6 identical [1,1,1,1,1,1,1,1,0,0,2,0]; 823 existing copy keys intact plus exactly the two S45 keys; 112 `F.label` keys executed over the 1,524 real reports, none missing. S51 resolved (`page.js:1303-1347`), S52 green. API stopped (8011 refuses), temp DB byte-identical (8d064860...), worktree untouched. Confinement incident (verifier harness, not the branch): a missing `decodeURIComponent` on `import.meta.url` wrote 8 PNG and `browser-results.json` to a literal `C:/Users/ADMINI%7E1/AppData/Local/Temp/2/rtb-v9-0cYVnB/` tree (created 23:41, 16 entries, no reparse points) outside the real scratch; nothing in the repo, main checkout or protected ports was touched; the parent removed that tree and the real scratch (553 pytest reparse points deleted non-recursively first; worktree `node_modules` intact, 304 entries). 16 screenshots copied to `.acceptance-screenshots/slice-3/v9/`. The verifier offers `backend/tests/test_report_v9_copy_integrity.py` (copy hash of the 823 keys and honesty counts); not added.

L45. Closure (S53, parent). All tracked tasks are done; push, merge, main and server restarts are the orchestrator's (S1, S53). The operator's `rtb.api` on 8010 still serves the old report JS until it is restarted by the orchestrator; it was not restarted. Screenshots under `.acceptance-screenshots/` (slice-1/{,v2,v3}, slice-2/{,v5}, slice-3/{u2,u3,v6,v7,v8,v9}) stay untracked; no PNG is committed.

L46. Orchestrator closure acknowledgement (verbatim):
> Cierre recibido y verificado (HEAD 09999824, status limpio salvo capturas, honestidad idéntica a main, cero style=). Decisión S54 sobre test_report_v9_copy_integrity.py: NO se adopta. Un hash de las 823 claves rompe ante cualquier cambio legítimo de copy y las claves ya están pineadas por test_reporting_index_stages.py; los conteos de honestidad son una verificación del orquestador, no un test de regresión. Registralo como L46 (este mensaje verbatim) en un único commit docs(odd) y frená. La rama queda cerrada; la integración a main y el reinicio de la API son míos con autorización del operador. Gracias por el trabajo.

L47. Judgment Day (read-only, Pi judges jd-judge-a/jd-judge-b) over 1d2014d6..853603ea: report at `.jd/pi-judgment-report.md` (untracked).

L48. Orchestrator's consolidated Judgment Day result and authorized corrections (verbatim, two messages):
> Día del Juicio, resultado consolidado y correcciones AUTORIZADAS por el operador. Registrá este mensaje verbatim como L48 y las correcciones como S55-S66. Veredicto consolidado de las dos corridas (tus 2 jueces + mis 2: Fable 5.1 y Opus 5.5): 0 CRITICAL, 0 contradicciones, APPROVED; 12 hallazgos WARNING/SUGGESTION que el operador decidió corregir todos. Tu informe .jd/pi-judgment-report.md queda como referencia; copiá su ledger al ODD (sección nueva "Judgment Day") antes de empezar. Reglas: test primero (RED con el código actual, GREEN con el fix) en cada ítem; un commit por ítem, agrupando SOLO cuando dos ítems tocan la misma función (indicalo en el mensaje del commit); sin claves de copy nuevas; sin style= ni hex en JS; cadenas de honestidad intactas y con los mismos conteos que main; ningún valor recomputado. Workers ODD secuenciales por archivo compartido. Las 12:
>
> J1 (S55, confirmado por 3 jueces) charts.mjs:553 / page.js:1456,1472: antes de reemplazar innerHTML de #detail y #runview, page.js debe liberar todo chart vivo bajo ese host: exportá desde charts.mjs una función disposeCharts(root) que recorra los elementos con _chartDispose dentro de root y los invoque; llamala en show()/renderDetail y en la ruta de error de 1547. Test: render + reemplazo de host => chart.remove() invocado y observer desconectado, sin esperar cambio de tema. Commit fix(report): dispose charts when their host is replaced.
>
> J2 (S56, 2 jueces) index/page.js:177: F.kpis con padTo 8 (llena filas completas a 1, 2 y 4 columnas); test de que el grid no deja celdas vacías con 5 tiles. Commit fix(report): pad the index KPI grid.
>
> J3 (S57, 3 jueces, honestidad) charts.mjs:306-356: el total del aria-label cuenta solo las muestras dibujadas (entries con fecha legible) y, si se descartaron muestras, el aria-label y el resumen oculto lo declaran: "N muestras persistidas sin fecha legible excluidas del dibujo y del resumen". Nunca se interpola ni se inventa una fecha. Test con una muestra 'garbage' (caso del juez: 3 persistidas, 2 dibujadas, dd -50 excluido declarado). Commit fix(report): state excluded samples in the chart label and summary.
>
> J4 (S58, 2 jueces) page.js:1282 primarySummaryCards: el nivel de encabezado lo decide el caller (h2 en #resultado, h3 dentro de phaseCard 1379 y de la tarjeta histórica 1331 donde el padre es h2/h3 según corresponda); test que recorre los tres contextos y afirma que ningún encabezado salta ni sube de nivel respecto a su contenedor. Commit fix(report): keep summary headings inside their card outline.
>
> J5 (S59, verificado por el orquestador) page.js:637 DELTA_JUDGMENT_WORDS y el tinte sign-positive/sign-negative del delta IS/OOS contradicen el aviso previo a la rama "no hay umbral, mejora, ventaja ni veredicto" (page.js:813). Decisión: quitar las palabras y el tinte del delta; la dirección declarada de cada métrica queda SOLO como texto de definición de la columna/métrica (por ejemplo en el title o en la definición ya existente: "para este indicador un valor más alto se lee como favorable"), nunca pegada al delta de una fila. METRIC_DIRECTION/deltaReading pueden quedar como dato sin render de juicio. Actualizá los tests de slice 2 que pineaban las palabras. Commit fix(report): keep IS/OOS deltas descriptive.
>
> J6 (S60) index/page.js:928,967: el aria-label de la región Monte Carlo incluye la identidad del reporte (slug del candidato o report.name) además del timestamp; test con dos candidatos en el mismo segundo => nombres distintos. Commit fix(report): name index Monte Carlo regions by report.
> (Sigue en el próximo mensaje: J7 a J12 y el cierre. No empieces hasta recibirlo.)
>
> Segunda parte del mensaje L48 (continuación verbatim):
> J7 (S61) presentation.mjs:37: empates entre valores ausentes se resuelven por el orden por defecto (data-sort-origin), igual que los empates finitos; test del juez (a,b,c; ID desc luego valor asc => c,a,b). Commit fix(report): break missing-value ties by default order.
>
> J8 (S62) presentation.mjs:18-38: comparador consciente del tipo por celda, no por columna: numéricos entre sí por valor, luego cadenas por localeCompare, ausentes al final en ambas direcciones; test del juez (-5,10,-100,9,n/a asc => -100,-5,9,10,n/a). Puede ir en el mismo commit que J7 si tocan la misma función; decilo en el mensaje. Commit fix(report): sort mixed columns numerically first.
>
> J9 (S63) final-results/page.css:738: misma regla que el índice, @media (max-width: 480px) .ladder-label font-size 17px (unidades del viewBox); test de CSS como el del índice; verificación en Chromium a 320/390. Commit fix(report): readable ladder labels on phones.
>
> J10 (S64) frontend/package.json: declarar playwright como devDependency EXACTA, misma versión que trae @playwright/test (verificá con npm ls playwright); npm install con la opción package-lock-only o npm install, y npm ci limpio; sin otros cambios de dependencias. Commit build(frontend): declare the playwright import the cost label test uses.
>
> J11 (S65) charts.mjs:208 AXIS_NOTE: "una posición por muestra registrada: la apertura y cada operación cerrada" (ajustá el test que la pinea; la frase es nota de eje, no cadena de honestidad de la sección 7). Commit fix(report): axis note names the opening sample.
>
> J12 (S66) index/page.css:67: actualizar el comentario a la regla real (abierto desde 768 px, cerrado debajo; title como respaldo). Commit docs(report): correct the definitions panel comment.
>
> Después: verify completo V10 (S36, S37 ambos temas y 4 anchos, axe, CSP, file:// sin red, honestidad vs main, 1524 filas idénticas, copy intacta, screenshots .acceptance-screenshots/jd/), registrá todo en el ODD con la lista de commits y frená con el reporte. Sin merge, sin tocar main, sin reiniciar servidores, sin commitear PNG ni .jd/.

L49. Judgment Day corrections J1-J12 (three parallel tracks by file; one worker item at a time, committed by the parent after each). J1 (02db8c08): `disposeCharts(root)` exported from charts.mjs and called before replacing #detail (renderDetail), #runview (show) and in the error path; charts test RED `disposeCharts is not a function`; page-level test switches phase, renders a second candidate and the error path with no theme change and asserts `removed` and disconnected observers; removing each call fails its step (page.test.mjs:659/666/672). Noted for V10: in those RED runs vitest also reported an unhandled `TypeError: Cannot set properties of null (setting 'hidden')` at page.js:1549 in the error-path catch (absent in GREEN runs). J2 (4d5a60a7): `F.kpis(..., 8)` pads 5 tiles with 3 aria-hidden cells; RED `cells.length % 4` = 1; the `tiles()` helper excludes padding. J3 (6a4e1795): the label counts only drawn samples; when samples are excluded the label and the hidden summary state "N muestras persistidas sin fecha legible excluidas del dibujo y del resumen"; judge case RED (label said 3), GREEN (2 drawn, exclusion declared, -50 absent, the real -8 kept); with one exclusion the decided wording reads "1 muestras …" (singular form is an open question). J4 (c3fe92bd): `primarySummaryCards(..., headingLevel)`: h2 in #resultado, h3 under the historical card h2, h4 under the phase card h3 (S58 "según corresponda"; a literal h3 would equal its parent); CSS selectors `:is(h2, h3, h4)`; RED 4 mismatches. J5 (4900a285): the judgment suffix and the sign tint removed from IS/OOS delta cells (signed number, "OOS mayor/menor que IS"/"Sin diferencia", unit and "OOS final − IS seleccionado" stay); the decided sentence "para este indicador un valor más alto se lee como favorable" is only the `title` of the declared metric row header; METRIC_DIRECTION/deltaReading kept as data; "no hay umbral, mejora, ventaja ni veredicto" verbatim; pins in the test "states each delta's sign and direction in words only from the declared direction table" replaced. J6 (d61a91b5): index MC region name = summary + report slug + report name (slug alone misses two runs of one candidate in the same second; name alone misses equal file names across candidates); judge case RED (1 name), GREEN (2); one label pin replaced (the summary is now a prefix). J7+J8 (8b5bc5a1, one comparator): per-cell typing number/text/absent, absent last in both directions, every tie by default order; RED c,b,a and 10 before 9; GREEN c,a,b and -100,-5,9,10,n/a. J9 (11d6a1fe): final-results `@media (max-width: 480px) { .ladder-label { font-size: 17px } }`; palette test RED/GREEN; Chromium label 15.1 px at 320 and 18.4 at 390 (about 8.9 before). J10 (1980d262): `"playwright": "1.62.1"` exact devDependency (same as @playwright/test); the lock adds only that root line, no version changes; clean `npm ci`; `npm ls` deduped; command-level RED/GREEN. J11 (e166d2fd): AXIS_NOTE "Eje horizontal: una posición por muestra registrada: la apertura y cada operación cerrada; no es proporcional al tiempo calendario."; two pins updated; the aria-label axis sentence is unchanged (S65 names only AXIS_NOTE). J12 (e5ea0221): the index definitions comment states the real rule (comment only, no RED). Gates after J10: vitest 1650 passed / 7 skipped (74 files); lint only `snapshot-renderer.js:283`; build exit 0. No copy keys added, no `style=`, no JS hex. Leftover `.rtb-oos-visual-check/` and stray /tmp files removed by the parent.

L50. V10 (verify mvqi6unc-1f-hyvu, HEAD f02d0bce): functional PASS, no branch-code blocker. Gates: vitest 1650 passed / 7 skipped; lint only `snapshot-renderer.js:283`; build and ruff pass; seven reporting pytest modules 362 passed / 3 known failures (baseline 1d2014d6: 358 / the same 3); `npm ls playwright` 1.62.1 deduped. S55-S66 met: J1 immediate disposal with bounded live charts on repeated phase switches and a clean real error replacement; the L49 null-`hidden` TypeError did not reproduce on the real error flow (`page.js:1549`); J2 eight cells, five tiles, complete 1/2/4-column rows; J3 drawn counts and exact exclusion declaration, no fabricated dates; J4 h2/h3/h4 by context, outline and axe clean; J5 descriptive deltas, direction only in the metric title, caveat intact; J6 distinct names for three same-second candidate/file combinations; J7/J8 default-order ties, number/text/absent partition, both directions and reset; J9 labels about 11.6 px at 320 and 14.9 px at 390 in the real page; J10 exact 1.62.1 and a one-line lock delta (the verifier's no-install rule prevented an independent `npm ci`; the clean `npm ci` evidence is the J10 worker's, L49); J11 exact axis note; J12 comment matches behaviour. Browser (real CSP, API from worktree code on 8011, temp DB): 695 primary + 58 controlled checks, 72 axe scans `[]` in both themes x 320/390/768/1440, no overflow, no unexpected console/page errors (only deliberate 404 probes), no CSP violations; zoom/reset, keyboard readout, Solid crosshair, recolour, attribution and axis note pass; real comparison DTOs lack comparable retained metrics, so positive-delta and combined cases used controlled inputs. Index via `file://`: zero network requests, 1,524 scalar rows and default order identical to the baseline renderer, tiles 1524 / 1269 / 255 / 28 / 2026-10-25 22:52:56. Honesty counts identical to main [1,1,1,1,1,1,1,1,0,0,2,0]; 823 copy entries unchanged plus the two S45 keys; 112 `F.label` keys resolve; zero literal `style=`; no chart-JS hex; vendor sha256 1bb1ee79.... Advisory, pre-existing: malformed dates produce `LNaN` in SVG mini-chart paths, byte-identical at baseline (run and combined charts disclose exclusions). Verifier incident (harness, not branch): a wrong relative depth wrote 24 PNG outside its scratch child under `C:/Users/Administrator/AppData/Local/Temp/2/gpNeWKGI/ga9PzBVk/` (its manifest also listed three JSON files, not present at that path); the parent removed the 24 listed files and the empty directory, and the scratch (553 test-created reparse points deleted non-recursively first; worktree `node_modules` intact). API stopped (8011 refuses), temp DB unchanged (8d064860...), 2,623 main report files byte-identical, ports 8010/5183 untouched. 51 screenshots copied to `.acceptance-screenshots/jd/` (untracked). The verifier offers `v10-verifier.test.mjs` (S55/S57 combined exclusions and disposal, S61/S62 mixed sort both directions and reset; 2 passed), not added.

L51. Orchestrator review of J1-J12 + V10 (verbatim):
> Revisión del orquestador de J1-J12 + V10 (HEAD 199d82b2). Registrá este mensaje verbatim como L51 y las decisiones como specs nuevas (numeración siguiente a la última usada). Verifiqué por mi cuenta: 14 commits desde 853603ea, status limpio salvo .acceptance-screenshots/ y .jd/, cadenas de honestidad con los mismos conteos que main, cero style= en fuentes, sin atribución en commits, delta de package.json y lock de una línea cada uno, npm ls deduplicado a 1.62.1 y npm ci en modo dry run responde up to date. Decisiones sobre tus seis preguntas:
>
> D1 (J3 singular): SÍ. Con una sola exclusión la frase es "1 muestra persistida sin fecha legible excluida del dibujo y del resumen"; con dos o más queda la forma plural actual. Test con exactamente una muestra excluida pineando la forma singular, y el test plural existente intacto. Commit fix(report): singular wording for one excluded sample.
>
> D2 (J4 h4): ACEPTADO tal como está. h4 bajo la tarjeta de fase es el "según corresponda" correcto porque su encabezado ya es h3. Sin cambios.
>
> D3 (J11 aria-label del eje): SÍ, alinealo con la nota. En el aria-label del frame la frase pasa a "eje horizontal: una posición por muestra registrada (la apertura y cada operación cerrada), no proporcional al tiempo calendario". Actualizá el pin que la cubre. Commit fix(report): axis label names the opening sample too.
>
> D4 (test extra de V10): SÍ, pero NO como archivo nuevo con nombre de ronda. Repartí esos casos en los archivos de test existentes del comportamiento que cubren: exclusiones y liberación en la vista combinada van a charts.test.mjs o page.test.mjs según dónde vive el caso; orden mixto en ambas direcciones con reset va a presentation.test.mjs. Nombres de test que describan el comportamiento, nada de "v10" ni "verifier". Commit test(report): pin combined-view disposal, exclusions and mixed sort reset.
>
> D5 (npm ci de J10): CERRADO con mi verificación independiente de arriba. Sin cambios.
>
> D6 (LNaN en el minigráfico SVG con fecha inválida): es preexistente en 1d2014d6, así que queda FUERA de esta ronda; no lo toques. Lo anoto como follow-up para el operador en Limitations si no está ya.
>
> Orden: D1 y D3 tocan charts.mjs en funciones distintas, un commit cada uno; D4 un commit solo de tests. Test primero en D1 y D3. Después corré vitest completo de frontend (sin instalar nada), registrá L51 y la lista de commits nuevos en la sección de commits del ODD y frená con el reporte corto. Sin merge, sin tocar main, sin reiniciar servidores, sin commitear PNG ni .jd/. Después de tu reporte corro la re-judgment acotada con mis dos jueces sobre el delta de correcciones completo.

L52. Outcome of L51: decisions recorded as S68-S73 and the order as S74. D2 (S69) and D5 (S72) need no change; D6 (S73) stays out of this round. D1, D3 and D4 run sequentially in one worker (D1 and D3 share charts.mjs), one commit each, test first for D1 and D3.

L53. L51 decisions applied (one worker, sequential, committed by the parent after each). D1 (ea5ee035): one excluded sample reads "1 muestra persistida sin fecha legible excluida del dibujo y del resumen", two or more keep the plural, zero gives no note (label and hidden summary share the string); the J3 test (one exclusion) now pins the singular and the absence of "1 muestras…"; new test "keeps the plural declaration when two or more samples are excluded"; RED `expected … not to contain '1 muestras persistidas sin fecha legi…'`, GREEN. D3 (a2f8b8b3): frame aria-label axis sentence "eje horizontal: una posición por muestra registrada (la apertura y cada operación cerrada), no proporcional al tiempo calendario"; AXIS_NOTE unchanged; pins at charts.test.mjs:245/249 updated; RED 1 failed ("states in a visible caption and in the label that the horizontal axis is one position per sample"), GREEN; no old form left in report/. D4 (feb1c772, tests only): "declares unreadable-date samples excluded from a combined chart, keeps the inputs intact and stops observing after disposal" in charts.test.mjs (existing withFakeAsync/frameOf helpers) and "mixed numeric, text and absent cells restore default-order ties in both directions and on reset" in presentation.test.mjs (existing table/names/press helpers); every verifier assertion kept; both pass on current code (131 passed in the two files). Full frontend vitest (no installs): 74 files, 1653 passed / 7 skipped; final-results 511 passed / 3 skipped after D1 and D3; lint only `snapshot-renderer.js:283`. No copy keys, no `style=`, no JS hex; honesty strings and counts unchanged. An empty `.rtb-oos-visual-check/delivery-commits-01` reappeared after the full run even with the proof-core variable set and was removed (not traced). Stops here for the orchestrator's scoped re-judgment.

L54. Orchestrator's round-1 scoped re-judgment result and authorized corrections (verbatim):
> Re-judgment acotada ronda 1 (mis dos jueces, Fable 5.1 y Opus 5.5, sobre el delta 853603ea..e31478bc): 0 CRITICAL, las 12 atendidas, APROBADO formal, pero 8 hallazgos causados por los fixes que verifiqué uno por uno y el operador AUTORIZÓ corregir todos. Registrá este mensaje verbatim como log nuevo y los ítems como specs nuevas. Reglas iguales: test primero (RED/GREEN), un commit por ítem, sin claves de copy nuevas, sin style= ni hex en JS, honestidad intacta, nada recomputado. Workers secuenciales por archivo compartido.
>
> K1 (ambos jueces) index/page.js:187 + index/page.css: padTo 8 completa la fila de 4 columnas pero deja una fila entera vacía a 2 columnas (351-559 px) y tres filas vacías a 1 columna (350 px o menos), porque cada .kpi de relleno conserva fondo y padding. Un solo número no sirve para los tres anchos. Fix en CSS por breakpoint: por defecto (2 columnas) ocultar los tiles aria-hidden a partir del séptimo; a 350 px o menos ocultar todos los aria-hidden; desde 560 px mostrar los tres. Test de CSS que pinea las tres reglas y chequeo en Chromium a 320, 390, 768 y 1440 sin celdas vacías. Commit fix(report): hide surplus KPI padding below four columns.
>
> K2 (ambos) final-results/presentation.mjs:255-275: la regla de 17 px cayó sobre carriles de 11 unidades (LADDER_LANE) y "Original" comparte la línea base y=10 del carril 0, así que a 480 px o menos las etiquetas se pisan y el carril superior sale del viewBox. El gemelo del índice solo tiene dos etiquetas separadas 28 unidades. Fix de geometría en ladderSvg: separación de carril mayor o igual al tamaño máximo de etiqueta (18 o más), carril propio para "Original", primera línea base por debajo del borde superior, altura del viewBox recalculada. Test que afirme separación entre líneas base mayor o igual a 17, y mayor que 0 en la primera, con cuantiles coincidentes. La regla CSS queda. Commit fix(report): ladder lanes fit the phone label size.
>
> K3 (juez A, honestidad) charts.mjs:208 y aria-label: "la apertura" es incondicional, pero las ejecuciones con capital derivado no tienen apertura documentada y el propio módulo las llama "primer balance conservado (derivado)" (isDerived, baselineLabelFor, test de charts.test.mjs:131). Fix: la frase del eje sale del mismo predicado isDerived: derivado => "una posición por muestra registrada: el primer balance conservado y cada operación cerrada"; documentado => la frase actual con "la apertura"; combinado mixto => "el primer balance conservado de cada ejecución y cada operación cerrada". Aplica a la nota visible y al aria-label. Tests con ejecución derivada, documentada y combinada mixta. Commit fix(report): axis wording follows the capital provenance.
>
> K4 (juez B, honestidad) charts.mjs:333-361: la exclusión de muestras sin fecha legible solo está en el aria-label y en el resumen visually-hidden; un lector vidente ve una nota de eje que afirma una posición por cada muestra registrada. Fix: cuando excluded es mayor que 0, la misma excludedNote se agrega también a la nota de eje visible (figcaption o nota existente, sin elemento nuevo con copy nueva). Test: texto visible contiene la nota con exclusión y no la contiene sin exclusión. Commit fix(report): show excluded samples to sighted readers.
>
> K5 (juez A) final-results/page.css:42: la regla h1, h2, h3 da serif y peso 600, y el h4 nuevo del resumen queda en sans por defecto. Fix CSS: incluir h4 en la regla de tipografía de encabezados (o scoped a .primary-summary .snapshot-head). Pin de CSS. Commit fix(report): give the level-four summary heading the heading type.
>
> K6 (ambos) index/page.js:928,968: si falta generated_at el heading ya cae a report.name y el nombre de región lo repite. Fix: armar el nombre con partes únicas (título, fecha si existe, slug, nombre) filtrando duplicados. Test con generated_at ausente => report.name una sola vez. Commit fix(report): index Monte Carlo region names without repeats.
>
> K7 (ambos) page.js DIRECTION_DEFINITIONS y el title del th de fila: "favorable" sigue siendo una lectura evaluativa y el title no se alcanza por teclado ni táctil, al lado del aviso "no hay umbral, mejora, ventaja ni veredicto". Decisión: quitar el title y DIRECTION_DEFINITIONS; METRIC_DIRECTION y deltaReading quedan como datos sin ningún render. Actualizá el pin. Commit fix(report): drop the direction tooltip.
>
> K8 (juez B) presentation.mjs:38: localeCompare sin locale hace que el orden de texto dependa del navegador. Fix: localeCompare(b, "es", { numeric: true }). Test con dos cadenas cuyo orden cambia entre code units y collation es. Commit fix(report): deterministic text collation in sortable tables.
>
> Después: vitest completo de frontend sin instalar nada, pytest de los módulos de reporting como en V10, Chromium en los dos temas y 320/390/768/1440 con axe y CSP (capturas en .acceptance-screenshots/jd2/), honestidad vs main, registrá V11 y la lista de commits en el ODD y frená con el reporte corto. Sin merge, sin tocar main, sin reiniciar servidores, sin commitear PNG ni .jd/. Después corro la segunda y última re-judgment.

L55. Outcome of L54: K1-K8 recorded as S75-S82 and the closing step as S83 (tasks RJ1-K1..RJ1-K8, V11). Four parallel tracks by file, each item one at a time: index (K1, K6: index/page.js, index/page.css, index/page.test.js); charts (K3, K4: charts.mjs, charts.test.mjs); presentation (K2, K8: presentation.mjs, presentation.test.mjs); page (K5, K7: page.css, page.js, page.test.mjs, palette.test.mjs).

## Judgment Day

Read-only run of L47 over `1d2014d6..853603ea` (frozen diff sha256 `ba4bb963909ddbcdf2cd3692283c7508198e351e1cc154fde5f87b496fa98f5f`), Pi judges `jd-judge-a` and `jd-judge-b`; full report `.jd/pi-judgment-report.md` (untracked). Frozen ledger (sha256 `f042551d43a77e9799f9cf833ed59760ee123b42200cdcf0ed0495c52d037472`), verbatim:

```jsonl
{"id":"JD-A-001","lens":"judgment-day","location":"frontend/report/final-results/charts.mjs:553","severity":"WARNING","status_at_freeze":"open","evidence_class":"deterministic","evidence_claim":"Switching phases retains discarded chart instances until the user changes theme, allowing chart resources to accumulate. page.js:1472 replaces the chart hosts without calling _chartDispose; the observer here checks detachment only when data-theme changes. Ran `node --input-type=module` against the archived tree with jsdom and createFakeCharts: rendering and removing ten hosts produced `charts removed: 0 / 10`; changing data-theme then produced `charts removed: 10 / 10`. Verify disposal after repeated real phase switches without toggling theme."}
{"id":"JD-A-002","lens":"judgment-day","location":"frontend/report/index/page.js:967","severity":"WARNING","status_at_freeze":"open","evidence_class":"deterministic","evidence_claim":"Monte Carlo reports from different candidates generated in the same second receive identical region names, making screen-reader landmark navigation ambiguous. The name uses only the heading constructed at line 928, omitting candidate and report identity. Ran `node --input-type=module` against the archived index using jsdom with candidates a and b, both timestamped 2026-01-01 12:00:00: both regions were named `Distribución simulada de métricas · 2026-01-01 12:00:00`. Verify with an accessibility test containing simultaneous reports from distinct candidates."}
{"id":"JD-A-003","lens":"judgment-day","location":"frontend/report/final-results/presentation.mjs:37","severity":"WARNING","status_at_freeze":"open","evidence_class":"deterministic","evidence_claim":"Missing-value ties retain the previous column's ordering instead of their default relative order, unlike finite-value ties at line 39. Ran `node --input-type=module` against the archived tree with jsdom and bindSortableTables: default rows a,b,c had IDs 1,2,3 and values absent,absent,10. Sorting ID descending and then value ascending produced `c,b,a`, rather than `c,a,b`. Verify cross-column sorting with multiple missing values; current tests cover only one missing row."}
{"id":"JD-B-001","lens":"judgment-day","location":"frontend/report/final-results/charts.mjs:330","severity":"WARNING","status_at_freeze":"open","evidence_class":"deterministic","evidence_claim":"(a) A run chart can tell screen-reader users it has more samples than it actually shows, and its hidden data summary can understate the deepest drawdown without saying so. If a persisted sample has a time_utc that cannot be parsed, buildSegments (charts.mjs:306-307) leaves it out of the series data, keyboard navigation and the data summary. But `total` (charts.mjs:330) counts every raw sample, and the frame aria-label (charts.mjs:348) prints that count. Nothing discloses that a persisted sample was left out. The 'drawdown monetario más profundo' line (charts.mjs:355-356) is computed only over the kept entries. (b) Proof: in a scratch vitest run with the fake factory, renderRunChart got 3 samples [2024-01-01 10:00 bal 100 dd 0; 'garbage' bal 50 dd -50; 2024-01-02 10:00 bal 90 dd -10]. Output: ARIA '...; 3 muestras'; series data [[{time:1,value:100},{time:2,value:90}],...] (2 points); SUMMARY '...drawdown monetario más profundo entre las muestras -10 divisa no documentada', although a persisted sample has drawdown -50. The sample count in the label was added on this branch (C7). The baseline SVG label had no count."}
{"id":"JD-B-002","lens":"judgment-day","location":"frontend/report/final-results/presentation.mjs:35","severity":"WARNING","status_at_freeze":"open","evidence_class":"deterministic","evidence_claim":"(a) In a sortable final-results table, one non-numeric stored value in a column makes the whole column sort as text, so numbers come out in the wrong order (10 before 9). T1 asks for a 'numeric-aware' sort by stored value. comparableValues (presentation.mjs:18-21) switches the entire column to string comparison (presentation.mjs:38) as soon as any present data-sort-value is not numeric. Historical record cells put any non-empty string, or a boolean, into data-sort-value (page.js recordCell, around line 1402). Sensitivity parameter cells put JSON-stringified objects there (presentation.mjs:226). So any column that mixes types orders its numeric values lexicographically. (b) Proof: scratch vitest with bindSortableTables on a data-sortable table with data-sort-value '-5','10','-100','9','n/a', clicking the header once (ascending), printed 'ORDER: -100,-5,10,9,n/a'. That puts 10 before 9 under an aria-sort='ascending' header."}
{"id":"JD-B-003","lens":"judgment-day","location":"frontend/report/final-results/page.js:1472","severity":"WARNING","status_at_freeze":"open","evidence_class":"inferential","evidence_claim":"(a) Each phase switch (OOS / IS / combined), and each opening of a detail, leaves the previous Lightweight Charts instance alive: its canvases, its internal autoSize observer and a MutationObserver on <html>. They are only cleaned up at the next theme toggle, so repeated toggling builds up live chart instances. The baseline SVG charts were plain DOM with no library instance. (b) Proof by trace: show() replaces #runview through innerHTML (page.js:1472), which detaches the old .run-chart-host or .combined-chart-host. container._chartDispose is only called when renderLightweight re-renders the SAME container (charts.mjs:320). That never happens here, because each switch creates a new host element. The only other cleanup path is the data-theme MutationObserver callback, which checks container.isConnected (charts.mjs:553). Until that fires, the observer closure keeps the chart reachable, and chart.remove() is never called."}
{"id":"JD-B-004","lens":"judgment-day","location":"frontend/report/final-results/page.js:1301","severity":"SUGGESTION","status_at_freeze":"open","evidence_class":"static","evidence_claim":"(a) The heading outline breaks in the exploratory-IS phase card. Commit b4662c40 changed primarySummaryCards to emit an <h2>, and phaseCard reuses it inside 'Ver resultados propios del IS exploratorio' (page.js:1379), under the card's own <h3>. That inserts an h2 ('Resumen principal · IS exploratorio M1') in the middle of section 01 'Ejecuciones documentadas'. Heading navigation then files the following 'IS seleccionado' and 'OOS final' phase-card h3s under that summary instead of under section 01. The historical card does the same thing (page.js:1331), where the summary h2 becomes a sibling of the card's own h2 'OOS/IS histórico documentado' instead of a child. axe heading-order does not catch this because the level goes up rather than skipping. (b) Proof by trace: page.js:1301 returns `<h2>Resumen principal · ${title}</h2>` for every caller; phaseCard puts it after `<h3>${historicalAmount(...)}</h3>` inside the card's <details>. The heading-order test added in b4662c40 only covers the #resultado views."}
```

Classification: 0 CRITICAL, 0 contradictions; JD-A-001 = JD-B-003 confirmed by both; the other five findings single-judge. The orchestrator's consolidated verdict (two runs, four judges) is in L48.

## Branch commits

One line per commit from 1d2014d6, oldest first; the closure commit that adds this section follows them.

- b047fe58 docs(odd): open the report pages charts feature
- 106ec929 chore(frontend): record charting and grid dependencies
- 82236172 docs(odd): record report charts dependencies and slice 1 map
- 8fb4ba35 feat(report): vendor lightweight charts for the final results page
- d5cb4867 feat(report): draw run curves with lightweight charts
- 0cdc21c0 style(report): drop obsolete svg run chart rules
- d0d87289 chore(frontend): exclude the vendored chart bundle from lint
- fe718020 docs(odd): record report charts slice 1 implementation
- 9b8db126 fix(report): hash the vendored chart bundle as raw bytes
- c1084820 fix(report): keep inspection crosshairs solid
- b4662c40 fix(report): stop result detail headings from skipping levels
- c064d98f docs(odd): record report charts slice 1 verification fixes
- dd857b94 docs(odd): close report charts slice 1 verification
- fc9730ea docs(odd): open task C13 for the sample-ordinal chart axis
- 4dd4ae39 fix(report): give every chart sample its own axis position
- 2cd8e7f3 docs(odd): record task C13 implementation
- dae5a2e3 docs(odd): record task C13 verification
- 31596ca8 docs(odd): record C13 approval and authorize slice 2
- 06b09c89 docs(odd): map report charts slice 2
- ab60119a feat(report): show the time of day on chart axis ticks
- 35354320 test(report): pin ordinal axis measurement integrity
- fde401d2 docs(odd): close report charts slice 1
- 07198e55 feat(report): declare comparison metric directions
- 0857078f feat(report): shared table idiom, sortable tables and comparison delta words
- d3a8025d docs(odd): record slice 2 unit A
- 243cac29 feat(report): KPI card provenance and Monte Carlo ladders
- b1d549db docs(odd): record slice 2 unit B
- 6aff5276 feat(report): heatmap legend and evidence bar idiom
- 6fe934d7 docs(odd): record slice 2 unit C
- 79a741c8 test(report): close the palette checks for evidence-bar fills
- 564f55b3 feat(report): redesign catalogue cards and detail layout
- ac3ec18e docs(odd): record slice 2 unit D
- 51913e65 docs(odd): record slice 2 verification blockers
- ebbc5b15 fix(report): keep score-tint labels legible in the light theme
- 57244a2d fix(report): draw evidence bar references when every metric is missing
- e6e7c63d docs(odd): record slice 2 blocker fixes
- f1e18e6c docs(odd): close report charts slice 2 verification
- bba67714 docs(odd): record slice 2 approval, F4 and slice 3 authorization
- e330c7c9 fix(report): show undocumented verdicts as such in the result detail
- 1ef00794 test(report): pin evidence bar references for all-null metrics
- 106fc1b6 docs(odd): record F4, X1 and the slice 3 map
- f25208fe feat(report): index masthead tiles, provenance chips and table idiom
- 7889a26a docs(odd): record slice 3 unit 1
- cb589922 feat(report): sortable index metric columns and filter toolbar
- 239c15f8 docs(odd): record slice 3 unit 2
- 9d6e59e5 feat(report): index Monte Carlo tables in the shared idiom with a ladder per metric
- 80cb8a2d docs(odd): record slice 3 unit 3
- 86e6b2fe docs(odd): record slice 3 verification blockers
- 788fe9b0 fix(report): keep index cost labels readable on narrow screens
- 2bf48f78 docs(odd): record the index cost layout fix
- d777053e docs(odd): record slice 3 re-verification
- cdaea7e4 docs(odd): record slice 3 review and decisions S45-S49
- 3c703429 fix(report): show undocumented recorded verdicts as such
- db989441 feat(report): count candidates and disclose the ladder axis on the index
- f701c812 docs(odd): record F5 and K1
- c2696cdb fix(report): collapse the index definitions below 768px
- 6ed19cdf test(report): check every index cost label word in real Chromium
- 156a9c10 docs(odd): record DP and W1
- eb231925 docs(odd): record V8 verification
- 87061d0d docs(odd): record V8 review and decisions S51-S53
- 909da293 fix(report): give each summary table region a unique accessible name
- 8a5b4af1 test(report): pin that the header badge and recorded row read their own verdict
- 4708e97b docs(odd): record F6 and X2

### Commits after the first closure (Judgment Day corrections)

The first closure commit is 09999824 (docs(odd): close the report pages charts feature). Then, oldest first:

- 853603ea docs(odd): record the closure acknowledgement
- 21a52202 docs(odd): record the judgment day ledger and corrections S55-S66
- 4d5a60a7 fix(report): pad the index KPI grid
- 8b5bc5a1 fix(report): sort mixed columns numerically first and break missing-value ties by default order
- d61a91b5 fix(report): name index Monte Carlo regions by report
- e5ea0221 docs(report): correct the definitions panel comment
- 02db8c08 fix(report): dispose charts when their host is replaced
- 6a4e1795 fix(report): state excluded samples in the chart label and summary
- e166d2fd fix(report): axis note names the opening sample
- c3fe92bd fix(report): keep summary headings inside their card outline
- 4900a285 fix(report): keep IS/OOS deltas descriptive
- 11d6a1fe fix(report): readable ladder labels on phones
- 1980d262 build(frontend): declare the playwright import the cost label test uses
- f02d0bce docs(odd): record judgment day corrections J1-J12

This list's own recording commit follows them.

### Commits after V10 (L51 decisions)

Oldest first; this list's own recording commit follows them.

- 199d82b2 docs(odd): record V10 verification of the judgment day corrections
- 45c39f85 docs(odd): record the J1-J12 review and decisions S68-S74
- ea5ee035 fix(report): singular wording for one excluded sample
- a2f8b8b3 fix(report): axis label names the opening sample too
- feb1c772 test(report): pin combined-view disposal, exclusions and mixed sort reset

## Evidence summary

- Final gates (V9, 4708e97b): vitest 1640 passed / 7 skipped (74 files; main baseline 1329 / 7); lint only the known `report/shared/snapshot-renderer.js:283` warning; build exit 0; ruff clean; reporting pytest 362 passed with the 3 documented baseline failures.
- Browser acceptance with the real CSP: slice 1 V3 (L14), slice 2 V5 (L25), slice 3 V8 (L40) and V9 (L44); final state 16/16 axe-clean final-results cases with the real historical artifact, index axe-clean at 8 combinations (V8), no page overflow at 320/390/768/1440 in both themes, zero console errors and CSP violations, `file://` index with zero network requests.
- Data integrity: no value recomputed or fabricated; all 1,524 index rows and default order equal the 1d2014d6 renderer (V7, V8); honesty strings identical to main; copy keys unchanged except the two authorized by S45; vendored Lightweight Charts 5.2.1 byte-identical (sha256 1bb1ee79...).

## Limitations

- Pre-existing backend failures kept as the brief requires: the L8 environmental read-path module-graph test (its subprocess imports `rtb` from the main checkout's editable install) and the two S36 `monte_carlo`-key failures; all reproduce on 1d2014d6.
- Real data could not reach every branch: no real result allows a combined IS/OOS curve (covered synthetically, L8/L14); the real catalogue has 5-6 cards, so "Cargar más" was covered with synthetic pagination; only one real candidate retains a Monte Carlo distribution; historical record tables were covered synthetically.
- The run-chart horizontal axis is one position per sample (S39), disclosed by the caption; it is not proportional to calendar time.
- `cost-label-words.test.js` needs Playwright's Chromium; without it the 8 cases skip with an explicit reason (S48).
- The definitions panel starts closed below 768 px; there, column descriptions reach assistive technology through `title` (S47).
- AG Grid and Plotly are recorded in `frontend/package.json` (D1-D2) but unused on these pages; `npm ci` reported 5 audit vulnerabilities that were not acted on.
- Test runs without the proof-core environment variable create an untracked `.rtb-oos-visual-check/` gate-capture directory; it was removed before every commit and is not part of the branch.
- Offered verifier regressions not adopted: V9 copy-integrity test (L44).
- The orchestrator must restart the operator's `rtb.api` (8010) for it to serve the new report assets; integration needs operator authorization.
- Follow-up for the operator (S73, pre-existing at 1d2014d6): a malformed sample date produces `LNaN` in the SVG mini-chart path of the catalogue cards; the run and combined charts already disclose excluded samples.
