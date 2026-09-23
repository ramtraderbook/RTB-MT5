# Unify React Final Results Catalogue

## Objective

Make the React `/final-results` experience expose the same authoritative multi-source completed-strategy catalogue as the standalone `/reports/final-results.html` report, including isolated pilots discovered under configured roots. Preserve source identity, correct detail routing, verdicts, metrics, read-only behavior, and operational-database compatibility without copying pilot rows into `research.db`.

## Problem evidence

- Live `/final-results-report` exposes 7 results, including USDJPY H1, XTIUSD H1, and XAUUSD H1 pilot 006.
- Live `/final-results?limit=100&offset=0` exposes only 4 operational-database results.
- React `/final-results` consumes `/api/final-results`, so the application and standalone report present different catalogues under the same product name.

## Work units

### 1. Reconcile contracts and identity

- [x] Map backend operational and multi-source catalogue/detail schemas, source collision behavior, pagination/filtering, and API allow-listing. The report catalogue already preserves duplicates with `result_key=<source_id>:<candidate_id>`, confines sources read-only, and exposes source-aware narrative detail.
- [x] Map React list/detail type guards, URLs, hooks, and tests. React currently uses the flat operational-only family and couples detail to operational dossier endpoints.
- [x] Select one canonical source-aware contract that does not fabricate uniqueness or duplicate database rows. React will consume `/final-results-report` for membership, use `result_key` as identity, and add a typed `/final-results/sources/{source_id}/{candidate_id}` detail route while preserving legacy operational URLs and the standalone report contract.

### 2. Implement source-aware React catalogue

- [x] Expose the canonical multi-source catalogue through the React API surface.
      React now reads `GET /final-results-report` (`getFinalResultsReport` /
      `useFinalResultsReport`) and validates it with its own guard
      (`isFinalResultsReportResponse`), so a body missing `result_key`, `source`
      or `source_coverage` is a localized error instead of a crash.
- [x] Preserve source identity in list keys and detail navigation.
      `result_key` is the React row key and the link is
      `/final-results/<source_id>/<candidate_id>`, so two sources holding the
      same candidate id render as two distinct rows.
- [x] Render the existing headline metrics and explicit provenance without weakening validation.
      The table keeps net profit / return-to-max-DD / max DD (money and %%) /
      profit factor / trades, adds a Source column with the source label, and
      warns about every `source_coverage` entry with `available: false`.
- [x] Keep legacy operational links and direct URLs truthful or redirect them deterministically.
      `/final-results/<candidate_id>` still resolves, is rendered by the same
      page with `sourceId` defaulting to `operational`, and fetches
      `/final-results/sources/operational/<candidate_id>`; the operational
      dossier behavior is retained for that source only.

New typed backend route: `GET /final-results/sources/{source_id}/{candidate_id}`
(`FinalResultDetailResponse`, from `get_source_final_evaluation`, mode=ro,
no migration). An unknown source, an unavailable source, a candidate outside
the source's declared campaign scope and an absent candidate all return the
same closed 404. `GET /final-results` and `GET /final-results/{candidate_id}`
stay operational-only and unchanged.

### 3. Verify behavior

- [x] Add backend and frontend regression tests for discovered isolated pilots, source collisions, filters/pagination, and detail routing.
      Backend: confinement/unknown-source/missing-candidate/collision in
      `test_source_scoped_typed_detail_is_confined_and_keeps_operational_endpoints`,
      every unusable source class in
      `test_source_scoped_typed_detail_refuses_every_unusable_source`, and
      viewer allowlist/route parity in
      `test_results_viewer_serves_only_the_declared_source_scoped_typed_detail`.
      Frontend: catalogue fetch contract, row keys/links/provenance/coverage,
      filters/pagination and metric rendering in `FinalResultsPage.test.tsx`;
      source-aware request with no operational dossier request in
      `FinalResultDetailPage.test.tsx`; route parity in
      `ResultsViewerPage.test.tsx`; guards and URL builders in
      `guards.test.ts` / `finalResults.test.ts`.
- [x] Run focused backend/frontend suites, type checking, lint/build gates, and diff validation.
      Final correction state: `pytest` on the three final-results/viewer modules:
      36 passed. Frontend focused run: 5 files / 95 tests passed. After the live
      duplicate-key correction, the full frontend suite passed with 53 files /
      698 tests. `npm run build` (`tsc -b && vite build`) passed. `ruff check`
      on the five backend files and `git diff --check` passed.
- [x] Independently verify the live catalogue includes all configured/discovered results and that detail pages resolve the selected source.
      Chromium and direct GET verification against the restarted owned API found
      7 unique source-qualified rows in React and the standalone report: USDJPY
      rejected at -438.54, XTIUSD rejected at +903.73, XAUUSD pilot 006 approved
      at +867.32, and four operational results. USDJPY loaded source provenance
      and its narrative without dossier/Monte-Carlo calls; an operational result
      retained its dossier. Every browser request was GET, selected-row database
      counts/hash were unchanged, and zero MT5 processes were present.

## Correction round (independent verifier findings)

### C1. Frontend cross-source identity

- `guards.ts`: `isFinalResultsReportResponse` now rejects, before any render, a
  row whose `result_key` is not exactly `<source.id>:<candidate_id>`, and a
  response that repeats a `result_key`. A candidate id appearing twice under
  DIFFERENT source ids stays valid -- that is the collision the contract
  exists to keep visible, and a positive test pins it.
- `finalResults.ts`: `getFinalResultSourceDetail` validates the body with
  `matchesRequestedCandidate(candidateId)`, so a typed response whose
  `candidate_id` is not the one the route asked for is refused instead of
  rendered. `FinalResultDetailResponse` carries no source id, so the candidate
  id is the only identity the body can be checked against.
- RED: `guards.test.ts` 4 new tests failed before the guard change
  (`result_key` contradicting source/candidate, a bare candidate id, a wrong
  candidate id, and a repeated key), and `finalResults.test.ts`
  "refuses a source detail that answered for a different candidate than
  requested" failed. The two positive controls (two-source collision accepted,
  matching candidate accepted) passed before and after, which is what keeps the
  rule from over-rejecting.
- Route-param change: `FinalResultDetailPage.test.tsx`
  "keys the source-aware request on the route params and never renders a
  superseded response" drives a real in-place param change
  (`/final-results/pilot/cand` -> `/final-results/second/cand`), asserts the
  request key changes to the new source AND candidate, resolves the superseded
  response last, and asserts it never renders. It PASSED on first run, so its
  teeth were proven by a temporary mutation of the hook (removing the
  `if (!cancelled)` guard in `hooks.ts`): the test then failed. The file was
  restored byte-identically (sha256 `6d4f2e4d...f924c` before and after).

### C2. Backend connection safety

- `_readonly_source()` now transfers ownership only on success: every failure
  after `sqlite3.connect()` -- the `query_only` pragma, the schema probe query,
  the `user_version` conversion, the campaign-scope probe, and every
  `_SourceUnavailable` it raises itself -- closes the handle in a `finally`
  guarded by a `handed_over` flag. A successful call returns an open connection
  the caller closes exactly once. All existing `_SourceUnavailable` causes and
  `schema_version` values are unchanged.
- RED: `test_readonly_source_closes_the_connection_on_every_post_connect_failure`
  failed with `assert 0 == 1` (`close_calls`) on the injected PRAGMA failure --
  the pre-fix leak. GREEN after the refactor: tracked close count is exactly 1
  for the pragma, query and conversion failures, 0 before and 1 after the
  caller closes on the success path.
- `test_readonly_source_preserves_declared_causes_and_never_connects_before_them`
  pins `missing` / `not_sqlite` (connect never reached) and
  `missing_schema` (with its `latest_version()`) / `incompatible_schema`
  (`latest_version() - 1`) / `missing_campaign`, each closing exactly once.

### C3. Re-verification

- `pytest` on the three final-results/viewer modules: 36 passed.
- Frontend focused run: 5 files / 95 tests passed.
- `npm run build` (`tsc -b && vite build`): passed (it also caught a real
  type error the Vitest run could not: the candidate-matching guard needed an
  explicit `value is ...` predicate).
- `ruff check` on the five backend files and `git diff --check`: passed.
- Full frontend suite: 53 files / 696 tests passed.

### C4. Resolved fixture identity

The strengthened guard correctly exposed one stale pagination fixture in
`frontend/src/pages/FinalResultsPage.test.tsx`: it overrode `candidate_id`
without overriding `result_key`. The two fixture rows now carry
`operational:first-page` and `operational:second-page` respectively. This is a
test-fixture correction only; no production behavior changed. RED was the
single failing focused/full-frontend test; GREEN is the 95-test focused run.

### C5. Live React key integrity

Live Chromium reached the operational dossier through the unified catalogue and
exposed duplicate React keys for two legitimate same-label metrics:
`in_sample-Maximum drawdown` and `oos-Maximum drawdown`.
`ResultsStageTimeline` now keys stateless metric rows by their canonical array
position inside the stage rather than assuming labels are unique; it preserves
all rows and their order. The regression reproduces both live warnings, asserts
no duplicate-key error, and separately proves identical metrics are not
collapsed. RED reproduced both warnings; GREEN is 3 dedicated tests and the
53-file / 698-test full frontend suite. Final live verification observed no
duplicate-key or page-JavaScript errors.

## Delivery evidence

- Implementation work unit: `bf75dcdc` (`feat(final-results): unify multi-source React catalogue`).
- Native RDD review was unavailable because the repository switch is off; the
  mandated high-risk fallback was satisfied by writer self-verification plus an
  independent verifier. The independent verifier passed current code, focused
  tests, live browser/API behavior, database immutability, and zero MT5 process
  checks.

## Constraints

- Read-only presentation only; no campaign, MT5, backtest, database migration, or research-data mutation.
- Do not copy isolated pilot records into `research.db`.
- Do not remove the standalone report; both surfaces must agree on catalogue membership.
- Preserve existing API security, source confinement, and source-aware ambiguity handling.
- Commit and push the verified work-unit after final review, as authorized by the user.
