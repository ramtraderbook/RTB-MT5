# Report README history
Frozen at 1.0.0 (2026-11-30).
Historical design and delivery notes.
# `frontend/report` — presentation layer for generated report pages

> Relative links in this copy resolve from `frontend/report/`, where the text originally lived.

This is the source of truth for how a generated RTB-MT5 report **looks**.
It is deliberately separate from `frontend/src` (the React + Vite operator
shell): those are two different frontends with two different runtimes.

| | `frontend/src` | `frontend/report` |
|---|---|---|
| Runtime | React 19 + Vite dev/build | none — plain CSS + ES5-compatible JS |
| Served by | `npm run dev` / a built bundle | nothing; it is **inlined** into a static `.html` file |
| Consumer | a browser talking to `rtb.api` | a single self-contained file on disk, opened with `file://` |
| Tests | Vitest | Python golden-file tests, **plus** Vitest for every page |

### Testing: every page is EXECUTED

The pages here render into a document the Python side assembles, so for
most of them a test can only assert that the renderer NAMES a field —
`backend/tests/test_reporting.py::TestThePageAndTheTerminalAgree` is the
established shape, and it catches the class it was written for (a field
counted on one surface and never drawn on the other).

It does not catch a page that throws. On 2026-08-04 a `var` declared
below the `render()` call that read it shipped an index that drew its
heading, its report count and one group header and then stopped — while
the source-text test asserting `"METRIC_KEYS.some"` appears in the file
passed, because it does appear. **Naming a symbol is not running it.**

`index/page.test.js` therefore runs `index/page.js` for real, under the
jsdom environment `vite.config.ts` already configures, against the same
`RTBFormat` global the generated document inlines.

`comparison/page.test.js` does the same, and it earns the cost even
though that page DOES draw charts. jsdom has no layout, so the SVG comes
out with zero measured size — which turns out not to matter, because
every geometry read in the chart kit happens inside a pointer handler and
a test that moves no pointer never reaches one. What the test is actually
for is the rule that page exists to enforce: a delta is coloured by its
metric's DECLARED DIRECTION, never by its sign. That rule is one helper
away from silently inverting, and a page painting a deepened drawdown
green would render perfectly.

`grid/page.test.js` and `backtest/page.test.js` followed, each after a
blind review round asked for the same thing about the same class of
change. Every page in this directory now has one, and the criterion for
the next page is not "is it easy to test" but the same one that produced
these three: control flow a reader cannot verify by eye.

Two of them earn it immediately rather than in principle. The grid test
pins a colour scale that shipped WRONG in a screenshot — derived from the
scored cells while filling every measured one — and the backtest test
caught eight missing copy keys in its own fixture on the first run.

The three robustness pages ship with their own, and they share
`shared/robustness-fixture.js` — the skeleton head, the copy table and
one `renderPage()`. Three copies of that skeleton would drift the moment
one page gained a field, and a drifted fixture is a test that passes
against a document the generator no longer emits. Each still owns the one
rule its own page cannot be eyeballed for:

| Page | The rule the test exists for |
|---|---|
| `walkforward/` | folds stay in WINDOW order, never sorted by result — time is the subject, and a table ranked by net destroys it |
| `sensitivity/` | the degradation column's tone is INVERTED — a fall is positive, so the sign that paints every neighbouring column green has to be flipped for that one |
| `montecarlo/` | the drawdown panel warns past **p90**, the rung `default_monte_carlo_criterion` actually refuses on — and the expectancy panel branches THREE ways, because an interval entirely below zero does not contain zero either |

Note what the fixture is NOT: it does not parse the skeleton out of
`rtb.reporting.html_robustness`. If the two drift, these fail with a
null-node error, which is the correct outcome — the page would be equally
broken in a browser.

**The panels are checked against the gates, not trusted to restate them.**
`backend/tests/test_reporting_gate_agreement.py` runs the REAL gate
criterion the driver installs and the panel's own tally over the same
result, and asserts they agree — on both sides of every boundary. It
exists because all three panels shipped a wrong restatement in the first
review round, each one rendering a green page for a candidate the
pipeline had rejected. Correcting three thresholds would have left the
same restatement, one round younger.

Backend-side, `backend/tests/test_reporting_robustness_assembly.py` is the
other half. Those three views read their inputs by `getattr`, and a
namespace answers every attribute you ask it for — including the ones the
real dataclass spells differently. So the assembly test builds the ACTUAL
`WalkForwardResult` / `SensitivityResult` / `MonteCarloResult` and asserts
on the fields only a real model can supply. It caught the one that
matters: a perturbed parameter's value lives on `GridPoint.params`, one
model away from the `GridPointResult` every other column comes from.

## Why the assets are files here instead of strings in Python

Three reasons, in order of weight:

1. **One place for everything frontend.** A stylesheet living as a 400-line
   string literal inside a Python module is not reviewable, not editable
   with syntax highlighting, and not findable by anyone looking for "the
   frontend".
2. **A shared design system.** `shared/` holds the tokens, layout
   primitives and chart kit. Every page reuses them, so a colour or a bar
   chart is defined once. That is what makes the pages look like one
   product rather than five unrelated documents.
3. **Room for the pages that are coming.** `comparison/` was the first to
   arrive that way, and it reused `shared/` unchanged except for two
   additions it genuinely needed: a second categorical series hue and a
   two-series overlay primitive. Robustness analysis and a
   backtest-vs-paper-vs-live view land the same way.

## The constraint every page must respect

The generated file is **self-contained**: no CDN, no webfonts, no `fetch`,
no external image. A strict CSP blocks all of it and the fallback is
silent. So everything in this directory is inlined at generation time by
`rtb.reporting.assets`, and the page's data is embedded in a
`<script type="application/json">` block.

Practical consequences:

- No `import` / `export`. Each `page.js` is one IIFE and reads the globals
  `shared/` defines (`RTBFormat`, `RTBCharts`).
- No build step, no transpiler, no `node_modules`. What is written here is
  what ships.
- Fonts are system stacks only (`shared/tokens.css`).

## Layout

```
shared/
  tokens.css   design tokens — colour, type, spacing. Light + dark.
  base.css     layout primitives — masthead, panel, kpi, table, chart frame.
  format.js    es-AR number/date formatting. Exposes `RTBFormat`.
  charts.js    the chart kit. Exposes `RTBCharts`.
  criteria.js  the pass/fail criteria table shared by the three
               robustness pages. Exposes `RTBCriteria`.
  robustness-fixture.js
               test-only: the skeleton, copy table and `renderPage()`
               the three robustness page tests share. NOT a `.test.js`,
               so Vitest does not try to run it.
backtest/
  page.js      the single-run backtest report.
comparison/
  page.js      two complete backtests side by side. Declares no winner.
  page.test.js executed under jsdom; see above.
grid/
  page.js      the aggregate report for a structure of backtests.
index/
  page.js      the overview of every generated report, with older runs on demand.
  page.test.js executed under jsdom; see above.
walkforward/
  page.js      folds on a real time axis, plus the concentration fold.
  page.test.js executed under jsdom; see above.
sensitivity/
  page.js      one degradation curve per swept parameter.
  page.test.js executed under jsdom; see above.
montecarlo/
  page.js      the percentile ladders and the expectancy interval.
  page.test.js executed under jsdom; see above.
```

### The index is an overview, not a stage report

The index keeps stage links, dates and headline metrics. Within each pipeline or
exploratory block, the newest timestamp per stage is visible initially; **Ver
historial** reveals the older rows in the same sortable table. Counts and filters
still cover every retained report. Search-cost text wraps without dropping the
trial count, paired confidence figures or approximation caveat.

Full Monte Carlo distributions, charts, policy and cost explanations belong to
the linked Monte Carlo report, not repeated panels in the index. Missing legacy
distributions are explained there too. Saved sidecars and results are unchanged;
refreshing the index never recomputes a measurement or reruns the pipeline.

### Robustness pages and the separate persisted fan chart

`walkforward/`, `sensitivity/` and `montecarlo/` cover the stages after
`OUT_OF_SAMPLE_PASSED`. They replaced the generic aggregate `grid/` page
for the first two: that page draws a structure of backtests as an
undifferentiated point cloud, and neither stage's reading survives it — a
fold's subject is TIME, a perturbation's is DISTANCE FROM THE CENTRE.

The self-contained Monte Carlo **report page** draws no equity cone and no
outcome histogram. Its input is `MonteCarloResult`, which carries aggregate
percentiles only (`dd_p50/p80/p90/p95`, `profit_p10/p50/p90`, and streak
rungs), not the simulation matrix or the visualization artifact. A cone drawn
from those aggregates would be interpolation presented as measurement, so the
page states the limit instead.

This does not mean the product has no Monte Carlo curve. New evaluations also
persist a separate versioned artifact in
`monte_carlo_visualization_artifacts`, derived from the original seeded matrix
before it is discarded. The React candidate dossier fetches it through
`GET /candidates/{candidate_id}/monte-carlo-visualization` and renders observed
realized balance, seven percentile bands, and 20–25 representative paths. The
generated report remains aggregate-only because its renderer is passed only a
`MonteCarloResult`; readers must not reconstruct the artifact later or imply
that representative paths are every simulation.

For the same reason `observed_percentile_label` is a LABEL, not a
percentile: with four rungs, a real drawdown of 215.10 against
`p90 = 208` and `p95 = 241` is reported as "past p90", never as a
computed 92nd percentile.

## Search cost in report sidecars and indexes

Backtest `.metrics.json` sidecars carry a separate typed `search_cost` object
beside headline metrics and provenance. Approval sidecars reuse the already
persisted out-of-sample `SearchCostReport` when it is available; they never
recompute search breadth after the fact. Optimization-grid sidecars intentionally
carry selected-point headline metrics and provenance without `search_cost`, and
robustness/comparison reports do not emit metric sidecars.

`rtb.reports_root` validates each field independently. A legacy, malformed, or
unreadable sidecar keeps the report listable and makes only the unavailable
search-cost fields null. The generated snapshot and `GET /reports` share this
projection. The index displays Deflated Sharpe only when the trial count,
undeflated confidence, corrected confidence, and approximation caveat are all
present and valid; it never combines a partial pair into a stronger claim.

## Every page links back

Each generated page opens with a `.crumbs` bar carrying a RELATIVE link
to `../index.html`. Relative because the identical file is opened two
ways — `file://<root>/<slug>/<name>.html` from disk and
`http://host/reports/<slug>/<name>.html` through `rtb.api` — and that one
path resolves correctly in both. An absolute path works in exactly one.

The comparison page goes further and links to the two reports it
compares. Those URLs are computed by `ReportWriter.emit_comparison()`,
the only layer that knows where all three files landed, and are passed
into the renderer as data so it stays a pure function of its arguments.
A comparison whose rows an operator cannot drill into is a summary, and
the question a delta raises is almost always "show me the trades".

## One look, and how to propose another

There is a single design. A selectable-theme axis briefly existed here so
a proposed redesign could be rendered beside the approved one on
identical data — the same run, the same numbers, the same DOM, differing
only in a stylesheet, which is the only honest way to judge two designs
against each other rather than describe them. The operator compared them
and kept the approved design, so the axis came out with the rejected
theme: a one-value selector is machinery that reads like a choice and
offers none.

To propose a redesign again, do the same thing: split `shared/`'s
`tokens.css` and `base.css` into `themes/<name>/`, thread a `theme`
argument through `load_page_assets` and the three renderers, render the
same run twice, and collapse the split again once a decision is made.
The point of the exercise is the side-by-side, not the machinery.

The composition roots resolve the presentation assets at STARTUP rather
than at emission time. Every emission point deliberately swallows its own
exceptions, so a rendering failure can never fail a pipeline run — which
also means a missing stylesheet would otherwise surface as a completed
run that wrote no reports, with the reason only in a log line.

`index/page.js` is the ONE page here allowed to reach the network, and
the exception is principled. A report is an archival artefact: it must
show the same numbers in a year, from a copied directory, with no server
anywhere — so it embeds everything and fetches nothing. An index is a
view of a directory, and a view that cannot refresh is wrong the moment
the next report is written. It therefore refreshes from `GET /reports`
when `rtb.api` is serving it, and falls back to the snapshot embedded at
generation time when opened from `file://`.

`rtb.reporting.assets.load_page_assets(page)` resolves `shared/` plus
`<page>/`, and fails loudly with every path it looked in — a page that
silently rendered without its stylesheet would still be a valid HTML
file, just an unreadable one, which is exactly the failure an operator
cannot diagnose from the file itself.

## A column that may not exist is not a column full of dashes

`grid/page.js` draws the per-point metric detail (expectancy, hit rate,
stagnation) only when the payload says `has_detail`. That is not an
optimisation — it is the difference between two statements the operator
must not confuse.

An empty cell means "measured, and there is nothing there". A structure
that does not supply the field at all would render five columns of
dashes, which reads as five measurements that came back blank. Dropping
the columns says the honest thing: this report never had them.

Today only the optimization grid supplies them, so walk-forward and
sensitivity reports render without those columns. Note the flag is
all-or-nothing across the five, which is why it cannot simply be widened:
a structure supplying one of the five would light the other four as full
columns of dashes. See `docs/ROADMAP.md`, the reporting follow-ups, for
what closing that properly requires.

The same rule governs every individual value inside those columns. `null`
in the payload means NOT MEASURABLE and renders as an em dash, never as
zero. `RTBFormat` is what enforces it; do not format a number by hand in
a `page.js`.

## Colour

The palette in `tokens.css` passes the `dataviz` skill's validator on all
six checks in both light and dark. If you change a colour, re-run that
validator — do not eyeball it.

`--amber` is the SECOND categorical series hue, added for the comparison
page's two-curve overlay and validated as a pair with `--blue` against
both surfaces: worst colour-vision separation ΔE 26, normal-vision 29.
Blue-versus-orange is the canonical colour-vision-safe pair, which is why
it beat the violet and teal candidates measured alongside it — both of
those FAILED the adjacent-pair check against blue. It is **not** a status
colour: `--warn` is `#fab219` and means caution; this means "series two".

Chart rules that are not negotiable, because each one has already gone
wrong here: one axis only (never a second scale — `multiSeries()` draws
two curves on ONE shared scale, which is why it exists instead of a dual
axis), each bar's value in its **own right-hand column** (never at the
bar's tip, where it collides with the category label), thin marks,
recessive grid, and a legend whenever there are two or more series —
paired with a second, non-colour encoding, which for the overlay is a
dashed stroke on the base series.

A value printed ON a filled cell wears `.cell-value`, which paints a
panel-coloured halo behind the glyphs. Without it the STRONGEST cells —
the extremes, the ones a reader is hunting for — were the only
illegible ones.


## The index draws two kinds of claim, not one list

A candidate's reports are split into **PIPELINE** and **EXPLORACIÓN**,
and the split is the most load-bearing thing on that page.

A pipeline stage was emitted by `run_candidate_pipeline()` after a gate
ran. An exploratory run is a hand-driven backtest whose stage name the
operator chose, which gated nothing and can advance nothing. On this
machine one candidate accumulated **66 reports of which exactly ONE was a
pipeline stage** — and the index drew all 66 identically, so 65 tanteos
and one gated measurement looked like the same kind of evidence. The
operator could not tell which was which, and asked.

### Two layers, in this order

`rtb.reports_root.classify_report(stage, provenance)` decides, and the
order matters:

1. **Recorded provenance wins.** The `.metrics.json` sidecar carries a
   `provenance` key written from `RunIdentity.driven`, which
   `rtb.orchestrator.driver._report_identity()` is the only place in the
   codebase to set. Only the emitter can know this.
2. **The reserved name set is the fallback.** `PIPELINE_STAGES` holds the
   seven names the driver emits. It classifies every report ALREADY ON
   DISK without re-running anything, which recorded provenance by
   definition cannot.

Neither layer alone is enough. The name rule cannot see a hand-driven run
that BORROWED a reserved name (`--stage in-sample` on a loose backtest
reads as a pipeline stage while no gate ran). Provenance cannot see the
past. An unknown stage with no provenance is `exploratory`, which is the
fail-safe direction: calling a hand-driven run a pipeline stage lends it
authority it never earned.

A refusal was considered for the shadowing case and REJECTED. Compared by
equality it misses `optimization-long-only`; compared by prefix it
refuses `in-sample-long-only`, which is an honest and useful name — and a
refusal that fires on healthy inputs is an outage, not caution.

### The exploratory block states its own search cost

`{n} corridas a mano. Mejor {best}, MEDIANO {median}, {above} de
{measured} por encima de 1.`

A best-of-N is a **maximum over N draws** and rises with N alone, so a
profit factor chosen from 66 variants is half a fact. On the sweep that
prompted this: best **2,91**, median **1,03**, 37 of 65 above 1 — half
the search sitting in the noise, which the maximum alone hides
completely. The optimization surface page already reports exactly this
pair for a driven grid; this brings the same reading to a sweep driven by
hand, which is where it is easiest to fool yourself.

`measured` is deliberately not `n`: a block of five runs where two carry
no sidecar is a search of five whose shape is known for three, and
"2 de 5" would understate the share.

Each copy placeholder appears ONCE. The page substitutes with a plain
`String.replace`, which replaces only the first occurrence — a first
draft used `{n}` three times and the last two reached the page verbatim.

## Final-results page: presentation decisions (2026-11 redesign)

`final-results/` is the dynamic catalogue and detail page served at
`/reports/final-results.html` (and `/api/reports/final-results.html` through Vite).
Its 2026-11 redesign changed presentation only; the specification and evidence are in
`odd/tasks/final-results-visual-redesign.md`.

- **Catalogue views.** Cards are the default; the optional table uses the same loaded results, links and formatting. The view is stored locally, never in the API query. Column sorting is local to loaded results, stable on ties, and keeps unavailable values last in either direction; it does not change evidence or the catalogue's API order.
- **Verdict badges.** `badge()` adds one of `verdict-approved`, `verdict-rejected`,
  `verdict-positive_inconclusive` or `verdict-undocumented`, so the four readings differ by
  text, outline and colour. The text still comes from `verdictText()` only.
- **Stage strip.** `recordedStages()` in `presentation.mjs` lists every journey row in its
  recorded order. A row with a stored boolean `passed` (optimization passes, robustness, the true
  walk-forward) uses the journey's own labels: "Criterio superado", "Criterio no superado", or
  "No evaluado" when no boolean is stored. Several optimization passes are listed as "Pasada N".
  Recorded runs read "Ejecución registrada", and a row with an attempts list reads "N ejecuciones
  registradas". An attempt's `PASS` certifies that the execution ran, not that the OOS gate
  passed, so the strip never shows it as "superado". A row with no record is shown dashed: it
  reads "No alcanzada" only when the row says the evaluation stopped after the OOS rejection, and
  "Sin registro disponible" otherwise. An absent stage is never shown as a failure.
- **Selector placement.** The OOS / IS / period selector stays above the KPI row because it
  scopes the KPIs as well as the chart.
- **No new data.** Every number, curve, percentile and label comes from the payload. Walk-forward
  windows keep their recorded order. Monte Carlo shows stored levels only.

### Browser E2E

For the `F3 controlled` tests, start the read-only fixture server from the repository root:
`python frontend/e2e/support/final-results-preview/server.py --port <n>`. For `FRC-05`,
point at a real read-only API with the expected pilot data instead. Set
`RTB_FINAL_RESULTS_BASE_URL` to that server and `RTB_FINAL_RESULTS_EVIDENCE_DIR` to an
external evidence directory. `RTB_FINAL_RESULTS_EXPECTED_TOTAL` defaults to 5 and
`RTB_FINAL_RESULTS_EXPECTED_SOURCES` defaults to 2; override them for the source registry.
From `frontend/`, run `npx playwright test -c playwright.final-results.config.ts`;
use `--grep "F3 controlled"` or `--grep "FRC-05"` to select the matching environment.

To check a change to these files visually against the live API without restarting the
servers, use `design/final-results-redesign/capture-routed.cjs`. It serves this checkout's page
assets with the live response's headers, so the page runs under its real Content-Security-Policy.
The data comes read-only from the running API. Then compare its output with
`compare-semantic.cjs`. It checks number tokens, critical phrases (verdicts and their order,
warnings, authentication wording), links, ids and horizontal overflow at six widths.
`qa-checks.cjs` adds checks for clipped content, keyboard use of the selector, theme
persistence and axe.

These scripts are local verification tools, not part of the product, and they assume this
machine:

- a Chromium executable: set `RTB_FR_CHROMIUM`, or keep the default path of this machine;
- a running API with Vite on `http://localhost:5183`;
- a baseline captured beforehand (`targets.json` and `semantic.json`, untracked): set
  `RTB_FR_BASELINE` to its directory, or keep the default
  `<REPO>/.odd-baseline/before/`.

A requested asset that is not in the served directory answers 404; it is never fetched from the
live API. `compose-comparison.cjs` takes the before/after labels and the data note as arguments.
