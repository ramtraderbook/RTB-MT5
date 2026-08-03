# `frontend/report` — presentation layer for generated report pages

This is the source of truth for how a generated RTB-MT5 report **looks**.
It is deliberately separate from `frontend/src` (the React + Vite operator
shell): those are two different frontends with two different runtimes.

| | `frontend/src` | `frontend/report` |
|---|---|---|
| Runtime | React 19 + Vite dev/build | none — plain CSS + ES5-compatible JS |
| Served by | `npm run dev` / a built bundle | nothing; it is **inlined** into a static `.html` file |
| Consumer | a browser talking to `rtb.api` | a single self-contained file on disk, opened with `file://` |
| Tests | Vitest | the Python golden-file tests in `backend/tests` |

## Why the assets are files here instead of strings in Python

Three reasons, in order of weight:

1. **One place for everything frontend.** A stylesheet living as a 400-line
   string literal inside a Python module is not reviewable, not editable
   with syntax highlighting, and not findable by anyone looking for "the
   frontend".
2. **A shared design system.** `themes/<name>/` holds the tokens and
   layout primitives; `shared/` holds the theme-independent kit
   (formatting, charts). Every page reuses both, so a colour or a bar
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
- Fonts are system stacks only (`themes/<name>/tokens.css`).

## Layout

```
shared/
  format.js    es-AR number/date formatting. Exposes `RTBFormat`.
  charts.js    the chart kit. Exposes `RTBCharts`.
themes/
  classic/     tokens.css, base.css   the approved editorial look
  instrument/  tokens.css, base.css   a second look, for comparison
  <theme>/     <page>.css             optional per-page rules
backtest/
  page.js      the single-run backtest report.
grid/
  page.js      the aggregate report for a structure of backtests.
index/
  page.js      the index of every generated report.
```

## Pages and themes are two different axes

A PAGE decides what is on screen: which sections exist, which numbers go
in them, how a chart is drawn. A THEME decides how it looks: colour,
type, spacing, the visual weight of a section. They live in separate
directories because they change for unrelated reasons — adding a section
should not touch a stylesheet, and restyling everything should not touch
a line of rendering logic.

That separation is also what makes two designs comparable rather than
merely different: the same run, the same numbers, the same DOM, rendered
twice. Render one with `--report-theme classic` and one with
`--report-theme instrument` and the two files sit side by side under the
same candidate in the index.

`classic` is the approved design and stays the default. A new theme
earns the default by being chosen, not by being added. An unknown theme
name is a hard failure, never a silent fallback — otherwise "I rendered
with the new theme" and "the new theme does not exist" produce identical
output, which defeats the comparison entirely.

`index/page.js` is the ONE page here allowed to reach the network, and
the exception is principled. A report is an archival artefact: it must
show the same numbers in a year, from a copied directory, with no server
anywhere — so it embeds everything and fetches nothing. An index is a
view of a directory, and a view that cannot refresh is wrong the moment
the next report is written. It therefore refreshes from `GET /reports`
when `rtb.api` is serving it, and falls back to the snapshot embedded at
generation time when opened from `file://`.

`rtb.reporting.assets.load_page_assets(page, theme)` resolves
`themes/<theme>/` plus `shared/` plus `<page>/`, and fails loudly with
every path it looked in and every theme installed — a page that silently
rendered without its stylesheet would still be a valid HTML file, just an
unreadable one, and a theme name that silently fell back to the default
would make "rendered with the new theme" and "the new theme does not
exist" produce identical output.

## Colour

The palette in `tokens.css` passes the `dataviz` skill's validator on all
six checks in both light and dark. If you change a colour, re-run that
validator — do not eyeball it. Chart rules that are not negotiable, because
each one has already gone wrong here: one axis only (never a second scale),
each bar's value in its **own right-hand column** (never at the bar's tip,
where it collides with the category label), thin marks, recessive grid, and
a legend only when there are two or more series.
