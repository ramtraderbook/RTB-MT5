# Verification: closure evidence for reading fidelity without running research

**Current outcome: implementation scope is closed by explicit user acceptance of one verification limitation.** R5 remains **PARTIAL** because real browser-menu zoom at 200% was not successfully exercised. The unavailable check does **not** prove the UI fails at 200%. No commit, push, or merge was authorized.

**Historical baseline (pre-implementation): NOT RUN.** The sections below retain the original planned matrix. The execution log records only checks actually run; it does not convert unrun checks into evidence.

## Safety gate before execution

1. Confirm target ownership and isolate the implementation/test checkout or agreed work area. Never reset, stash, clean, format, stage or overwrite someone else's changes.
2. Confirm installed tooling without installing automatically. `frontend/package.json` requires Node >=24; existing scripts are listed below. Missing tools are a blocker to that check, not a reason to mutate the shared environment.
3. Unit tests must use the existing mocked-fetch/fixture patterns (`frontend/src/test/mockFetch.ts`, `fixtures.ts`, `setup.ts`). Generated-report tests execute embedded synthetic payloads in jsdom; no backend/MT5/DB is needed.
4. Browser tests must block unmatched API/network requests before navigation and fulfill only synthetic fixture requests. Reject/log non-GET requests for reading journeys. Never navigate a live results endpoint or run an actual campaign.
5. Do not launch the existing browser command until its port is proven free and owned: current `frontend/playwright.config.ts` starts Vite on **5183**, sets `reuseExistingServer: false`, and Vite proxies `/api` to **8010**. Never reuse or stop an existing service. Either use an isolated checkout/config with a coordinated free port and complete request interception, or record browser checks BLOCKED. Do not edit shared configuration merely to seize a port.

## Verified commands (run later, from `frontend/`)

These commands match scripts and current file names. They have **not** been executed by the documentation author. `npm run test` runs Vitest under jsdom; its configuration excludes `e2e`, `node_modules`, and `dist`, but includes report `*.test.js` files. The configuration has one worker.

| When | Command | Proof / side effect |
|---|---|---|
| W1 | `npm run test -- src/pages/CampaignsListPage.test.tsx src/App.test.tsx` | List/navigation regressions; fixture-only |
| W2 | `npm run test -- src/components/EvaluationDossier.test.tsx src/pages/CandidateDetailPage.test.tsx` | Dossier order, preservation and page regressions |
| W3 | `npm run test -- src/components/MonteCarloFanChart.test.tsx src/components/MonteCarloDrawdownChart.test.tsx src/api/guards.test.ts` | Bounded aligned artifact and existing summary chart semantics |
| W4 | `npm run test -- src/pages/CampaignDetailPage.test.tsx src/api/reports.test.ts` | Existing comparison/report contracts; additionally run the new W4 test once created |
| W4 new | `npm run test -- src/components/CampaignComparison.test.tsx` | Proposed new file; NOT available in documentation baseline |
| W5 new | `npm run test -- src/components/MetricValue.test.tsx src/components/EvaluationDossier.test.tsx src/components/CampaignComparison.test.tsx` | New formatter plus consumer regressions; run after files exist |
| W6 | `npm run test -- report` | Existing generated report suite plus proposed `report/shared/charts.test.js` once added |
| Final | `npm run test` | Full frontend/report regression suite; record unexpected network attempts as failures |
| Final | `npm run lint` | Existing oxlint check; do not add autofix flags |
| Final | `npm run build` | Existing `tsc -b && vite build`; emits build artifacts/cache. Only in owned isolation, never overwrite a shared served `dist` |
| Browser, gated | `npm run test:e2e -- e2e/professional-workflow.spec.ts --project=chromium` | Existing Playwright suite; launches a server and writes test artifacts. Inspect every route fixture for unmatched requests first |

Proposed new browser test location: `frontend/e2e/results-interpretation.spec.ts`. It belongs with the slice being verified, not as a separate untested follow-up. Command after creation and port/isolation gate: `npm run test:e2e -- e2e/results-interpretation.spec.ts --project=chromium`. Do not run backend test suites as part of this UI plan: fixture report-rendering behavior is testable in existing JS suites. If generator integration evidence becomes necessary, seek a separately bounded fixture-only scope rather than using production artifacts.

## Acceptance matrix

| Requirement | Automated evidence | Browser / visual evidence |
|---|---|---|
| R1 | Search/state/reset, stable order, counts of loaded records only, dates/IDs, source-empty vs filter-empty, request count independent of campaign count | Overview readable at desktop/narrow widths, long identifiers, filter keyboard order, no duplicated root destination label |
| R2 | Identity/outcome/reason before raw lineage; all summary dimensions/blockers and limitations preserved; native disclosure; missing professional/legacy cases; no control/API changes | First reading viewport prioritizes identity and decision; material cautions visible before technical expansion; expanded hashes fully readable |
| R3 | Numerical tick/unit labels, same arrays/domain, single-step/constant/negative/max-size fixtures, non-color legend keys, bounds and fallback page coverage | Actual plotted ticks not clipped; observed/p50/bands distinguishable without color; numeric tables and path selector keyboard usable |
| R4 | Filtering does not reorder or redefine columns; missing/provenance retained; exact slug matches/URLs; report failure separate from rows; no N+1 | Clear matching count, reset, report kinds and failure states; old/unrelated reports still reachable through existing Reports menu |
| R5 | Null/zero/string/bool/tiny/negative/unavailable cases, unchanged raw values/units, exact-value keyboard access, pagination/clamp and no lost rows | Local horizontal table scroll, readable header/cell relationships, no whole-page overflow at 360px or 200% zoom |
| R6 | Every touched chart primitive has a meaningful name and equivalent pointer data; all report page tests remain green; no new fetch/import/external asset | Light/dark report fixtures, keyboard-only series/matrix exploration or equivalent table; no reliance on tooltip hover; offline file behavior retained |
| R7 | Review diff for no backend/types/guards/package edits or new mutation calls; test reading requests are GET only; persisted outcome fields never recomputed | No new run/approve/retry controls; unchanged existing controls/routes outside scope; operational OOS never presented as economic-validation claim |

## Fixture scenarios

- **Campaigns:** 0, 1, 26 and 250 records; long/encoded business IDs; unfamiliar states; no filter matches; binding failure while campaign request succeeds. Do not add fake aggregate properties to fixtures.
- **Dossier:** summary PASS/FAIL/INCONCLUSIVE/LEGACY where supported, with deliberately differing operational outcome; no summary; missing design; long blockers/limitations and hashes; many trials; failed optimization highest-observed result remains unselectable.
- **Monte Carlo:** use valid existing artifact fixture shape and keep 20-25 paths; 1-slot constant and 4096-slot bound, negative balances, tiny/large units and flat dropout slots. Unsupported, malformed and legacy-absent envelopes must not synthesize a chart. Verify last partial numeric page and selected path after artifact change.
- **Comparison:** zero/26/250 mixed rows, orphan design/candidate, unsupported/missing metric with unavailable reason, same label with differing provenance, catalogue pending/error/empty/no matching slug/near-matching slug. Filter to a later row and verify original header meaning/order remains stable.
- **Generated reports:** existing synthetic fixtures for every primitive used by backtest/comparison/grid/walkforward/sensitivity/montecarlo. Test absent cells, negative bins/values when supported, long labels, two differently named series on one scale and unchanged report gate labels. Assert no injected HTML from identifiers. Existing Spanish copy and period/unit semantics remain unchanged.

## Browser procedure (synthetic evidence only)

Use 1440x900 and 360x800 viewports, 200% browser zoom, light/dark where supported, and keyboard only. Keep the existing `@axe-core/playwright` dependency; no new accessibility package. A zero-axe result is necessary evidence but not proof that charts are interpretable.

Before `page.goto`, install a catch-all API rejection/logging route, then scoped fixture handlers with the framework's route precedence accounted for; prove an unexpected API URL is blocked. Keep real report URLs intercepted too. Unmatched external requests must fail, not fall through the dev proxy. Attach page-error and request logs.

Capture overview default/filtered/empty, dossier collapsed/expanded, MC observed+legend+numeric fallback, comparison with mixed report kinds/no-match, and each touched generated chart access mechanism. Store synthetic screenshots/traces only in the applicator's owned test-output location; do not capture operational campaign names, DB content or other agents' windows. Record viewport and fixture revision/hash. Screenshots alone do not prove exact metric fidelity: pair them with numeric assertions.

For archived/offline compatibility use a synthetic self-contained report fixture, not a live emitted report. Confirm no added module scripts, network fonts, fetches or external assets in modified report sources; the existing index refresh exception remains unchanged. If a full emitted-file fixture cannot be produced safely without extending scope, mark that integration check NOT RUN and explain; do not claim offline rendering verified from jsdom alone.

## Evidence log (fill with facts, per work unit)

| Field | Entry |
|---|---|
| Work unit / requirements | ... |
| Files / owned candidate revision | ... |
| Fixture IDs and isolation | ... |
| Command, working directory, time | ... |
| Exit code and pass/fail counts | NOT RUN until executed |
| Browser viewport / keyboard / accessibility findings | NOT RUN until inspected |
| Screenshot / trace / test evidence path | ... |
| Persisted-value regression evidence | ... |
| Unexpected requests or unrelated mutations | ... |
| Remaining blockers / waived checks and explicit owner | ... |
| Rollback boundary | From tasks.md, updated for actual diff |

**Completion rule:** all core requirements have actual passing applicable evidence, or the delivery is explicitly partial with outstanding checks/blocked primitives named. Documentation existence, source readback, a build alone, or an old audit is never a passing visual-verification result.



## Successor evidence set (post-overflow source)

The canonical fresh evidence set is
`frontend/test-results/ui-results-interpretation-successor-evidence/`.
It is bound to baseline HEAD `c61f93cdfd0f7629743f7877c35f93d732a4de95` and
`tested_source_identity` `f3936070844780851eb92669d49e98288804b78cd0a8e7d31e1da58adba3acb8`.
`source-manifest-before.json` and `source-manifest-after.json` enumerate the
same sorted frontend source/test paths and hashes; the after manifest records
that they are byte-identical.

- `npm run test`: PASS — 42 files and 601 tests.
- `npm run lint`: exit 0; four existing `no-unsafe-optional-chaining` warnings
  in `src/pages/CandidateDetailPage.test.tsx` (189, 190, 729, 732).
- Isolated build: PASS — TypeScript checked `tsconfig.app.json` and
  `tsconfig.node.json` with build-info files under successor evidence, then Vite
  built 60 modules into `build-output/vite-dist/`. This is not labelled
  `npm run build`, because it deliberately preserves `frontend/dist/`.
- Port precondition: `04b-port-5183-listener-probe.log` records
  `NO_LISTENER_ON_5183`; it neither killed nor reused a listener.
- E2E after that precondition: PASS — one Chromium fixture-only test. The final
  request-routing and page-error logs, plus the overflow JSON, are copied under
  `fresh-e2e/` with provenance and SHA-256 in the canonical manifest.
- Narrow overflow GREEN: document `360 / 360`; dossier `328 / 328`; the chart
  and values regions each retain local horizontal scroll at `608 / 288` with
  `tabIndex: 0`.
- True browser-zoom shortcut probe: Chromium `151.0.7922.34`, `Control++`, no
  CDP, CSS zoom, or device emulation. DPR, layout viewport, and visual viewport
  measurements did not change, so its truthful status is **pending**. This does
  not claim physical 200% zoom.

### Preserved RED predecessor evidence

The successor copies the immutable predecessor `TARGET_ID.json`,
`MANIFEST.sha256`, and narrow screenshot without moving or editing the source
artifacts. `predecessor-provenance.json` preserves the prior target content
SHA-256 prefix `56992abf`, verdict `ESCALATED`, the source viewport `360x800`
before its full-page screenshot, and the copied PNG hash/dimensions. The
predecessor screenshot is RED evidence; the fresh `fresh-e2e/` overflow JSON is
its GREEN counterpart with the precise local-scroll measurements above.

### Closure checklist

| Category | Status | Evidence / boundary |
|---|---|---|
| Completed | Complete | The [successor evidence directory](../../../frontend/test-results/ui-results-interpretation-successor-evidence/) is bound to baseline HEAD `c61f93cdfd0f7629743f7877c35f93d732a4de95` and `tested_source_identity` `f3936070844780851eb92669d49e98288804b78cd0a8e7d31e1da58adba3acb8`; its `evidence-manifest.json` inventories the retained logs. The separately frozen successor target is `C:/Users/ADMINI~1/AppData/Local/Temp/2/rtb-mt5-ui-successor-i05a880z/successor_review_tree`, content SHA-256 `7653f9c60aeda5adcd475a66571e087c2f360e75807a5d6dbc9290639c634eb3`, bundle SHA-256 `5c85006b1f5cc0c4f269bf660d8ecafc2ce9243541eee582e9e7d5b10ea127ff`. |
| Completed | Complete | 360px overflow RED/GREEN is preserved: predecessor screenshot RED evidence and successor `fresh-e2e/` overflow JSON GREEN evidence record document `360 / 360`, dossier `328 / 328`, and local chart/value scroll `608 / 288`. |
| Automated zoom evidence | Complete, limited | [Physical-zoom evidence](../../../frontend/test-results/ui-results-interpretation-physical-zoom/) records the automated shortcut probe. It did not establish real 200% browser-menu zoom and is not a substitute for it. |
| R5 physical zoom | Partial, accepted | The real browser-menu zoom check at 200% was not successfully exercised. The [manual attempt](../../../frontend/test-results/ui-results-interpretation-manual-zoom/attempt-20260914120658/) is pending with exit 2; it did not pass. This unavailable check does not prove the UI fails at 200%. The user explicitly accepted this limitation for closure. |
| Historical verdict | Historical, unchanged | `JUDGMENT: ESCALATED` remains exactly the historical review verdict. No later APPROVED/pass verdict exists; successor evidence is separate and does not mutate that review. |
| Future improvement | Non-blocking | Monte Carlo tick precision remains unresolved and is not claimed fixed. |
| Future improvement | Non-blocking | Comparison-table header `scope` remains unresolved and is not claimed fixed. |
| Delivery boundary | Closed | No commit, push, or merge was authorized. |

See `evidence-manifest.json` in the successor directory for every command,
working directory, UTC start/end, exit sidecar, complete stdout/stderr log, and
SHA-256.
