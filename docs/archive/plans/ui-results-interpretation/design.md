# Design: understand an outcome before inspecting its lineage

The operator should identify what was evaluated, what the persisted outcome means, and what evidence is missing without scanning hashes first. This is a reading-oriented evolution of the current UI, not a new dashboard platform.

## Evidence boundary and current architecture

Source-inspected only; no running browser, database, pipeline, or server was inspected for this handoff. Paths below are repository-relative.

| Surface / source | Verified contract | Design consequence |
|---|---|---|
| `frontend/src/api/types.ts`: `CampaignResponse` | ID, state, creation time, three date windows, opaque `spec`/`limits`, screening and optional activation fields | Show identity/state/dates. Do not infer typed strategy fields from opaque maps or label state as analytical approval. |
| `frontend/src/pages/CampaignsListPage.tsx` | `useCampaigns()` plus independent `ResearchBinding` | Preserve binding wording and degraded behavior. Do not add per-campaign dossier/report requests. |
| `frontend/src/App.tsx` | Campaigns and Evaluation both link `/`; Reports is an API-prefixed external anchor | Keep one root link labelled `Campaigns`; remove only the duplicate Evaluation link. Preserve every route and other navigation item, especially Reports and operational controls. |
| `frontend/src/components/EvaluationDossier.tsx` | Professional summary and raw lineage precede candidate header; limitations currently follow reports | Reorder existing presentation, not calculation. Keep full summary and stage evidence. |
| `frontend/src/api/types.ts`: `MetricProjection` | Value is number/string/boolean/null, plus unit, provenance and unavailable reason | No blanket numeric coercion. Missing is not zero. Units and provenance remain attached to each value. |
| `frontend/src/components/CampaignComparison.tsx` | Persisted row order; columns selected from first row; catalogue fetched once by component; exact slug matching | Local filters preserve relative order. Freeze column definitions before filtering, so visible filters cannot change metric meaning. Preserve source/unit per cell. |
| `frontend/src/api/reports.ts` | `reportHref()` applies API prefix; catalogue is global; `ReportResponse` contains slug/name/stage/kind/url but no explicit comparison pair | Use returned URLs only. Exact candidate/design slugs are valid linkage; never manufacture paired report paths or infer ownership from similar names. |
| `frontend/src/components/MonteCarloFanChart.tsx`, `frontend/src/api/guards.ts` | Aligned finite step-axis arrays; 1-4096 integer slots starting at 0, 20-25 paths, bounded total points; fallback paginates 100 rows | Preserve guard and existing scale domain including representative paths. Add axes/legend to existing geometry, not new simulations. |
| `frontend/report/README.md`, `frontend/report/shared/charts.js` | Self-contained IIFE assets, embedded data, strict CSP; only report index refreshes catalogue | Improve existing SVG/text access without React, fetches, libraries, or generator/backend changes. Existing reports on disk are not retroactively changed. |

## Requirements (acceptance authority)

| ID | Required observable outcome |
|---|---|
| R1 | A campaign list shows campaign identity, operational state, creation UTC and validation/OOS date context from the list response. A labelled identity search and state filter operate locally; all defaults preserve response order. Empty source and no filter matches are distinct. No new per-row network requests or unsupported aggregate cards. |
| R2 | Candidate identity, persisted outcome/reason, campaign/design links or explicit missing lineage, all professional-summary dimensions/blockers, and all analytical limitation explanations appear before long raw lineage. Integrity, staged-search integrity, next action, operational OOS status, and total search cost remain visible when evidence exists; raw hashes/profile records/attempt lists are discoverable through labelled disclosure. |
| R3 | The Monte Carlo chart has labelled numerical axes, artifact units, and a keyed legend distinguishing observed/median/bands/representative paths without color alone. Its caption continues to explain realized balance, flat trade slots and representative sampling. All persisted data remain reachable through existing numeric pagination/path selection, including the last partial page. |
| R4 | Campaign comparison allows identity and outcome filtering only, shows visible/total counts and clear reset, preserves original relative row order and metrics, and distinguishes report loading, error, empty catalogue and no matching report. Available reports use existing exact slug joins and `reportHref`, with kind clearly distinguishable. No ranking or inferred winner. |
| R5 | Changed React metric tables use one conservative formatter, retain units/provenance and keyboard-accessible exact original values whenever rounded, and never render null/invalid values as zero. Wide tables scroll locally rather than widening the page; large comparison/trial tables paginate without data loss. |
| R6 | Existing generated chart primitives have an accessible name and keyboard-equivalent access to the values currently available only through pointers. Use a bounded data table where thousands of focusable SVG marks would be impractical. Existing Spanish copy, units, report links, embedded-data semantics, chart scales and offline behavior remain intact. |
| R7 | Changes remain presentation-only: no API contract/guard weakening, dependencies, backend/schema writes, new run controls, statistical transformations, report-generation workflow changes, or operational/economic-validity conflation. All verification uses synthetic fixtures and records actual evidence. |

## Layout and interactions

### Campaign overview (R1)

```text
Campaigns
Browse persisted campaign context. Open a campaign to inspect its results.
[Campaign ID search                  ] [State: All] [Clear filters]
Showing 1-25 of N matching campaigns (M loaded)
Campaign ID / open details | Operational state | Created (UTC) | Validation / OOS windows
... locally paginated rows, original relative order ...
[Previous] Page 1 of ... [Next]
Research binding context (existing exact semantics, independent failure)
```

The example count describes loaded campaign records only. It is not candidate coverage, a report count, or a pass rate. Keep the training window accessible in row details if omitted for width. Search is case-insensitive substring on the business ID, not an opaque `spec` dump. State choices come from loaded states; unfamiliar states remain text, not errors. Clearing filters restores the full loaded order and page one. Keep the existing binding component and its exact meaning; placing it after results is optional only if its tests and independent error visibility remain intact.

### Candidate dossier (R2)

```text
Candidate <exact business ID>
Outcome <persisted> / Reason <persisted>
Campaign -> ...   Design -> ...  [or lineage unavailable]

Decision summary [existing professional status + five dimensions + blockers]
Analytical limitations [each persisted title and full explanation, not hidden]
Evidence overview: Integrity / Staged-search integrity / Next action / OOS / Search cost

Evaluation timeline [each persisted status/reason/source/time; metrics; MC where available]
Reports [Pipeline] [Exploratory and auxiliary]
Optimization attempts [existing semantics, including failed/unselectable]
Optimization trials [25 rows/page]
> Technical evidence and lineage [keyboard-operable native details/summary]
  staged category counts, validation counts, roots, execution profile,
  causality/WF references, summary hash, attempts and checkpoints
```

Do not hide cautionary integrity states inside disclosure. Preserve every currently rendered technical fact and all limitation text. `professional_summary.status` is not a replacement for `dossier.outcome`; display both with their existing meanings even if they appear inconsistent. `oos_status` remains operational evidence, never a new profitability endorsement. A missing professional summary is not PASS and does not prevent reading the candidate. Changing candidate props resets/clamps local pagination so evidence is never stranded off-page.

### Monte Carlo chart (R3)

Use the current 760x300 SVG coordinate system with a larger reserved label gutter if necessary; calculate tick/plot geometry together. X: `Persisted trade slot` from `step_axis`, using integer tick positions including first/last. Y: `Realized balance (<artifact.unit>)`, from the same finite domain currently used for paths/bands. Draw 3-6 legible ticks, no financial conversion, zero-basing requirement, or axis rescaling on path-toggle. For one step or a constant series, use a finite padded viewport without adding evidence points. No smoothing or filling missing samples; connected segments remain a display of aligned persisted slots.

Legend keys: observed solid thicker stroke; p50 dashed stroke; labelled p05-p95 / p10-p90 / p25-p75 band swatches with non-color keys (outline/hatch or equivalent distinct marks); thin representative-path key only when enabled. Caption states these are percentile envelopes, not an inferred confidence claim. Use SVG title/description IDs unique per mounted instance. Keep current precise data tables rather than making all sample points tab stops.

### Comparison and report discovery (R4)

One labelled query for candidate/design ID and an outcome select; no sort control or metric filter. Page size 25; filter changes reset page. Compute columns from the unfiltered comparison contract before deriving visible rows; do not change the first-row column policy in this scope. If live contracts expose heterogeneous columns that would lose data, report that separately rather than silently unioning/redefining metrics.

Load the catalogue once per comparison component, not per row. Show its loading/error once near the report column, keeping comparison data usable. On success, distinguish a globally empty catalogue from a row with no matching reports. Display exact matches with title/stage/name fallback and kind, retaining pipeline vs exploratory/auxiliary distinctions. Existing Reports navigation is the fallback for unrelated or old slugs. Selecting a pair and locating its generated comparison is deferred: the inspected API does not carry an explicit pair relation. Do not invent that relation from filenames.

## Presentation primitives and visual specification

React currently has **no CSS custom-property token layer**: `frontend/src/styles/app.css` uses literal colors and existing `.page-stack`, `.decision-summary`, `.status-badge`, `.job-table-wrap` and `.job-table` primitives. Reuse the patterns with results-scoped classes; do not globally restyle monitoring/authoring tables or rewrite all CSS.

| Decision | Concrete baseline / new scoped rule |
|---|---|
| React palette | Preserve text `#162234`, background `#f4f7fb`, panel white, rule `#d9e2ec`, link `#075985`, focus `#fbbf24`; no palette redesign. |
| Width / spacing | Preserve `main` max 1120px and existing 720px breakpoint; use 1rem cell/panel gaps and 1.5rem section gaps from current patterns. At <=720px stack controls; at 360px retain local table overflow. |
| Data density | Right-align numeric values with tabular numerals; keep reason/provenance left-aligned; wrap long business IDs and hashes with `overflow-wrap: anywhere`. Do not hide evidence columns solely because the screen is narrow. |
| Tables | Semantic caption, scoped row/column headers, accessible name on focusable overflow region where needed, 25 rows/page for campaigns/comparison/trials; retain MC's 100-row page size. Announce visible range politely, disable boundary controls, clamp pages on data changes. |
| Metric formatter | Add one React-only helper/component. Finite noninteger display may use `Intl.NumberFormat('en-US', {maximumFractionDigits: 4})`; keep integers exact, strings/booleans uncoerced. Do not multiply ratios or percentages. If nonzero would display as zero, use raw value instead. If rounded, expose `String(value)` + unit through native disclosure or a labelled keyboard action, never title-only. Thresholds remain exact; rounding cannot suggest a changed gate. |
| Generated reports | Reuse real tokens in `frontend/report/shared/tokens.css`: `--ground`, `--panel`, `--ink`, `--ink-2`, `--rule`, `--blue`, `--amber`, `--f-body`, `--f-data`, `--s1` through `--s5`. Keep palette and light/dark behavior unchanged. Generated `RTBFormat` stays `es-AR`; do not import it into React or change localization in this scope. |

For generated charts, derive accessible names from their existing labelled section/heading or already-supplied options. Reuse existing copy and `RTBFormat` output for accessible equivalents; do not hardcode English strings into Spanish reports. Prefer a single focused chart with keyboard navigation reusing its pointer description, or a bounded table using the same underlying input and existing labels. A nearby summary that omits pointer-only values is not equivalent. If a primitive cannot provide adequate labels from existing copy, stop that primitive and report a scoped follow-up rather than modifying backend copy/schema without authorization.

## State rules and preservation

- **Loading:** maintain existing shared `Loading`/`ErrorMessage` conventions; auxiliary report or binding failures cannot replace healthy primary results.
- **Empty:** no campaigns/rows is different from no matches; provide filter reset only in the latter. Missing stage, malformed/unsupported/legacy MC, absent professional data and unavailable values retain specific persisted explanations.
- **Errors:** show existing sanitized API errors; no hidden retries that mutate backend state; no success styling on absent measurements.
- **Accessibility:** native labels, details/summary, visible focus, logical headings, screen-reader names, text status plus color, keyboard-equivalent data. At 200% zoom and 360px width, no document-wide horizontal overflow; preserve scrollable evidence tables.
- **Large data:** filter in memory once, paginate rows, avoid one request or one tab stop per datum; no new virtualization library or backend pagination. Preserve all MC guard bounds and the final partial page.
- **Security:** continue React escaping and report DOM text helpers; do not use untrusted HTML for labels, raw JSON or identifiers. Retain encoded route IDs, `reportHref`, and external-link protections.

## Deferred, not part of core

Campaign candidate/result/blocked counts require an explicitly designed aggregate contract; paired generated comparison discovery requires real typed relationship evidence. URL filter persistence, audit-results raw-summary redesign, cross-surface theme/localization migration, extra statistical charts and multi-candidate scoring are deferred. These need separate scope and cannot be slipped into a formatting slice.

## Tradeoffs

Local filters and pagination improve scanability without new API load, but do not reduce payload size. Reusing reports avoids conflicting analytics, but preserves a separate-page navigation boundary. Progressive disclosure reduces technical clutter while keeping all evidence available, at the cost of one extra interaction for hashes. Conservative formatting improves comparison without claiming extra precision, but exact-value access adds a small UI affordance. No new dependencies minimizes operational risk; it requires focused tests for the existing SVG primitives.
