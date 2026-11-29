# Independent visual review of final-results.html (2026-11-18)

Three independent screenshot reviewers covered dark 1440 (21 findings), dark 390 (25) and
light 1440 (21) over 140 captures of the live page (catalogue cards and table, approved and
rejected detail in OOS/IS/period views, every section). Captures:
`shots/visual-review/` (local). This file merges the three reports into one list per area.
Reviewer IDs are kept so each item can be traced back.

Constraint for every fix (spec §0.1 rule 9): nothing is deleted. Repeated provenance or long
technical text may move into a disclosure; values, labels, population qualifiers and critical
warnings stay visible. No new data, no rounding of stored values.

## B1 Catalogue

| ID | Sev | Problem | Fix | Source |
|---|---|---|---|---|
| C1 | high | Sparse asset groups (1 or 2 cards) leave half or two thirds of the group empty | Count-aware layout: a lone card spans the row as a compact horizontal card; two cards use two equal columns; keep grouping and order | V1440d-03, Vlight-03 |
| C2 | high | Table view is tall and cramped (~2000px for 19 rows): badges, dates and links wrap; identity/source/qualifier text dominates each row | Deliberate column widths, nowrap for badges/dates/short values, right-aligned numbers; candidate id, source and the operation qualifier in a compact secondary line or per-row disclosure (kept accessible) | V1440d-06, Vlight-06, V390-18 |
| C3 | high | Mobile table: ~400px per evaluation; caption squeezed into a narrow strip | Caption full width above the controls; each row a compact two-column metric grid with identity expandable; keep both operation populations | V390-01, V390-06 |
| C4 | medium | Card footers change composition with source length | One footer grid for every card: phase, source, action + identity disclosure | V1440d-15, Vlight-18, V390-17 |
| C5 | medium | Secondary labels, source strings and mini-chart dates are tiny; unmatched last statistic leaves an empty cell | Larger secondary text; the odd last statistic spans the row | V1440d-16, V390-17 |
| C6 | low | Group headings "USDJPY · USDJPY"; result count floats above the heading; Temporalidad select truncated on mobile | Show the label once when identical; count beside the view toggle; filter select full width on mobile | V1440d-21, V390-24, V390-25, Vlight-20 |

## B2 Detail header, KPIs, executions, metric tables

| ID | Sev | Problem | Fix | Source |
|---|---|---|---|---|
| D1 | high | KPI strip: nine narrow columns turned into micro-essays (repeated "resultado documentado", units, italic sources); first chart below the fold; last KPI alone with an empty neighbour | Compact KPI grid (value + label + population qualifier visible); repeated provenance moved into one shared "Procedencia de las cifras" disclosure; last item spans the row | V1440d-05, Vlight-05, V390-05 |
| D2 | high | Execution cards: middle/right cards stretched to the first card's height, half empty | Cards align to the top with intrinsic height | V1440d-04, Vlight-04 |
| D3 | medium | Metric tables below the chart: per-row explanations make tall ragged tables | Keep value and label on the row; recurring explanations once per group (disclosure); row-specific qualifiers stay | V1440d-14, Vlight-13, V390-13 |
| D4 | medium | Period view: capital stranded on a lower row; on mobile five figures stacked per card | Five-item compact grid (two columns on mobile) | V1440d-18, Vlight-14, V390-08 |
| D5 | medium | Source identity shown twice before the title; back link wraps on mobile; advisory English text tiny, glued to the number ("54Estimate…") | One compact source line (full identity in a disclosure); back link on its own row on mobile; advisory explanation as its own paragraph | V1440d-17, Vlight-15, V390-09, V390-10 |
| D6 | medium | Comparison panel heading squeezed by its qualifier on mobile | Stack the qualifier below the heading on narrow screens | V390-19 |

## B3 Charts

| ID | Sev | Problem | Fix | Source |
|---|---|---|---|---|
| G1 | medium | Text wall above each plot (phase, balance type, capital, line meanings, axis note) | Keep the one-line legend; move the longer reading notes into a "Cómo leer el gráfico" disclosure | V390-12 |
| G2 | medium | Mobile time axis: long date-time ticks crowd or leave one lonely label | Shorter tick labels on narrow charts only if achievable through existing chart options; full timestamp stays in the inspection readout | V390-11 |

## B4 Analytic sections

| ID | Sev | Problem | Fix | Source |
|---|---|---|---|---|
| A1 | high | Monte Carlo distribution: ten tall single-column metric cards ("infinite section"), oversized "Original/Peor observado" labels | Two-column grid of compact ladders at desktop; smaller end labels; shared simulation-count context shown once where identical, per-metric exceptions kept | V1440d-01, Vlight-02, V390-14 |
| A2 | high | Monte Carlo opening: short introduction beside two tall percentile diagrams, big blank column | Introduction full width on top, benefit and drawdown diagrams side by side below | V1440d-07, Vlight-07 |
| A3 | high | Cost-stress table: rows cut at the container edge, source paragraph runs off the right; mobile values beyond view | Content-height container, wrapped prose; mobile stacks label above value | V1440d-02, Vlight-01, V390-03 |
| A4 | high | Mobile drawdown percentile tiles split numbers inside decimals ("343,7 / 4") | 2x2 grid with nowrap numbers | V390-02 |
| A5 | high | "Configuración común" (sensitivity) is another tall parameter list | Compact grid like "Configuración seleccionada"; collapsed by default as secondary configuration | V390-04 |
| A6 | high/med | Cost "Fuente" provenance paragraph dominates the cost settings | Complete source text inside a labelled disclosure; observation/validity fields stay visible | V1440d-08, Vlight-08 |
| A7 | medium | Percentile dots on the ladders have no level labels | Label markers with their existing retained levels (or adjacent keyed legend); no new statistics | V1440d-09, Vlight-17 |
| A8 | medium | Optimization: score printed twice per cell, axis names twice, legend competes with a tiny map; empty area under the summary | Score once per cell; one axis-label pair; extended instructions in a disclosure; smaller cells; legend beneath both columns | V1440d-10, Vlight-10, Vlight-11 |
| A9 | medium | Sensitivity: bars, common parameters, warnings, glossary, explanation and full table all open | Bars and essential context open; common parameters and detailed table separately expandable | V1440d-11, Vlight-16 |
| A10 | medium | Long stored floats (2.5999999999999996) crowd values and chart labels | Exact value kept, in its own monospace line/field, not inline with the label; never rounded | V1440d-12, Vlight-12, V390-16 |
| A11 | medium | Policy/cost tables: heading repeated as caption; centred labels far from values; inconsistent label widths | Visually hide the redundant caption (still accessible); left-aligned label/value grid | V1440d-19, Vlight-09, Vlight-21, V390-22 |
| A12 | medium | Distribution table overflows on mobile with no scroll cue | Visible horizontal-scroll affordance and sticky first column | V390-15 |
| A13 | medium | Light theme heatmap: "Puntuada / Medida sin puntuación / Sin medición" fills too similar | Stronger outlines plus distinct patterns | Vlight-19 |
| A14 | low | "Fracción robusta / rentable 100%" shown twice in the same panel | Keep one prominent figure | V390-21 |

## B5 Strategy and evidence

| ID | Sev | Problem | Fix | Source |
|---|---|---|---|---|
| E1 | medium | "Configuración seleccionada" still taller than the rules card at desktop; tall rows on mobile | Up to three columns where readable; tighter rows on mobile | V1440d-13, V390-07 |
| E2 | low | "Balance realizado, no equity flotante" twice in the same evidence card | Show it once, keep the other caveats | V1440d-20, Vlight-21, V390-23 |
| E3 | medium | "Saltar al contenido" overlaid on section content in captures | Verify whether it is a focus-state artifact; if reachable at rest, reserve its own top area | V390-20 |

## Rated fine by all reviewers

Main balance/drawdown plots, separate IS/OOS panels, verdict badges, walk-forward windows,
recorded-stage strip, evidence disclosures, filters and phase selector, palette and typography.
