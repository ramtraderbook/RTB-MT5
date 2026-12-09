# Report presentation assets

`frontend/report/` contains the presentation assets for generated reports and the
separate final-results browser page. It is not the React operator shell in
`frontend/src/`.

## Layout

- `shared/`: `tokens.css` and `base.css` define the shared design; `format.js`,
  `charts.js`, `criteria.js` and `snapshot-renderer.js` provide shared globals.
  `profile-evidence.css` and `profile-evidence.js` support profile evidence;
  `robustness-fixture.js` is shared test scaffolding.
- `backtest/`, `approval/`, `comparison/`, `grid/` and `index/` contain the
  single-run, approval, comparison, grid and report-index pages respectively.
- `walkforward/`, `sensitivity/` and `montecarlo/` contain the robustness pages.
- `final-results/` contains the separately served catalogue and detail page,
  its modules, styles, HTML and tests.

Page folders contain their JavaScript and tests; some also have page-specific
CSS. Shared components also have tests.

## Generated pages and data

`rtb.reporting.assets.load_page_assets(page)` loads the shared styles and
scripts in dependency order, followed by optional page CSS and the required
`page.js`. Grid and sensitivity additionally load the profile-evidence assets.
It prefers the working-tree assets over the packaged `_assets` copy, caches
results for the process, and raises `AssetsUnavailableError` if required assets
are missing. Restart the generator to pick up edits. The Python renderers inline
the assets and embed data in a `report-data` JSON script element; generated
reports do not require a frontend build or a network connection. Page scripts
use shared globals rather than module imports.

There is one shared report design, not a selectable report theme. The shared
CSS supports light and dark colour schemes; this is not a choice between report
designs. The final-results page is separately served and uses its own modules.

The index can refresh its embedded snapshot from `GET /reports` when served by
the API; when opened from disk it falls back to the snapshot. It distinguishes
pipeline from exploratory reports and keeps older rows available through history.
The grid records availability independently for each detailed metric column.
Unavailable values render as dashes; measured zero remains zero. Comparison links are supplied
by the report writer. Robustness pages use their corresponding result views;
the generated Monte Carlo page shows aggregate results, not a reconstructed
simulation distribution. Final-results loads its catalogue and details from the
API and displays recorded evidence without inventing missing measurements. The sensitivity
and Monte Carlo stage panels also load descriptive reference tables on opening a detail;
Monte Carlo includes percentile balance bands. These references are not gates or verdicts.

## Tests

From `frontend/`, run the report unit tests:

```sh
npx vitest run report
```

Page tests execute the scripts under jsdom; source-text checks alone do not prove
that a page runs. Backend reporting tests also exercise renderer assembly and
gate agreement. Historical design and delivery notes are preserved in the
[archived README](../../docs/archive/report-readme-history.md).

### Final-results browser suites

- **F3 controlled** uses the tracked read-only preview server
  `e2e/support/final-results-preview/server.py`. Start it independently, set
  `RTB_F3_BASE_URL` to its URL, and from `frontend/` run
  `npx playwright test final-results-report.spec.ts --grep "F3 controlled"`.
  The default Playwright configuration uses that URL without starting Vite.
- **FRC-05** uses an independently started isolated API with the expected
  registered pilot data. Set `RTB_FINAL_RESULTS_BASE_URL` and an external
  `RTB_FINAL_RESULTS_EVIDENCE_DIR`, then from `frontend/` run
  `npx playwright test -c playwright.final-results.config.ts --grep "FRC-05"`.
  Set `RTB_FINAL_RESULTS_EXPECTED_TOTAL` and
  `RTB_FINAL_RESULTS_EXPECTED_SOURCES` to match the isolated source registry.
  The spec expects every result on the first catalogue page, which loads 25 items,
  so the isolated registry must hold at most 25 results.

The default `npm run test:e2e` excludes `final-results-report.spec.ts` unless
`RTB_F3_BASE_URL` is set. Select the appropriate suite for its server; the
controlled preview is not the isolated API used by FRC-05.
