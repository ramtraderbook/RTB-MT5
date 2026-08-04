# `frontend/report` — presentation layer for generated report pages

This is the source of truth for how a generated RTB-MT5 report **looks**.
It is deliberately separate from `frontend/src` (the React + Vite operator
shell): those are two different frontends with two different runtimes.

| | `frontend/src` | `frontend/report` |
|---|---|---|
| Runtime | React 19 + Vite dev/build | none — plain CSS + ES5-compatible JS |
| Served by | `npm run dev` / a built bundle | nothing; it is **inlined** into a static `.html` file |
| Consumer | a browser talking to `rtb.api` | a single self-contained file on disk, opened with `file://` |
| Tests | Vitest | Python golden-file tests, **plus** Vitest for `index/` |

### Testing: the index page is EXECUTED, the rest are read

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
`RTBFormat` global the generated document inlines. This page can be
executed honestly because it needs no SVG layout, no chart geometry and
no measured element sizes — `backtest/` and `grid/` do, which is why
they are still read rather than run. Add a runtime test here for any
page that acquires control flow a reader cannot verify by eye.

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
3. **Room for the pages that are coming.** Optimization results,
   sensitivity and robustness analysis, backtest-vs-paper-vs-live
   comparison — each lands as a new folder next to `backtest/` and `grid/`,
   reusing `shared/` unchanged.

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
backtest/
  page.js      the single-run backtest report.
grid/
  page.js      the aggregate report for a structure of backtests.
index/
  page.js      the index of every generated report.
```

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
validator — do not eyeball it. Chart rules that are not negotiable, because
each one has already gone wrong here: one axis only (never a second scale),
each bar's value in its **own right-hand column** (never at the bar's tip,
where it collides with the category label), thin marks, recessive grid, and
a legend only when there are two or more series.
