# Replace Results-Source 404 Probe

## Objective

Replace the normal React shell's absence-based `/api/results-source` mode detection with an explicit successful operational-mode response, eliminating expected HTTP/console errors while preserving the isolated read-only results viewer and all final-results behavior.

## Decisions

- Normal API returns `200 {"mode":"operator"}` from GET `/results-source`.
- Isolated viewer keeps its existing `200 {"mode":"read_only", ...}` contract unchanged.
- Frontend uses a discriminated union and enters `ResultsViewerPage` only for `mode === "read_only"`.
- Preserve 404-to-normal-shell as a compatibility fallback for stale backends; current paired frontend/backend uses the explicit 200 path.
- The normal probe opens no database and exposes no filesystem paths.
- Do not add the new normal route to the isolated viewer allowlist, which would shadow its source-specific handler.
- Favicon behavior entered this work unit only after current live verification reproduced automatic `/favicon.ico` 404s on both React and standalone-report origins. Both documents now declare an inert `data:,` icon, avoiding any network request.

## Work units

### 1. Pin the explicit backend contract

- [x] Add a GET-only normal API `/results-source` route returning exactly `{"mode":"operator"}`.
- [x] Prove the route does not open or mutate the database, non-GET methods remain forbidden, and the isolated viewer contract is unchanged. Focused backend verification: 9 route/viewer tests plus 40 API route-policy tests passed.

### 2. Consume explicit application mode

- [x] Model `operator | read_only` as a strict discriminated union. Operator mode accepts exactly the single `mode` key; the viewer component accepts only `ReadOnlyResultsSource` at compile time.
- [x] Route the React shell by explicit mode while retaining the 404 compatibility fallback.
- [x] Update unit tests without weakening malformed/5xx/network failure handling. Focused frontend verification: 39 tests passed and `tsc --noEmit` passed.

### 3. Remove expected-error assumptions

- [x] Update browser contract fixtures/assertions so normal mode is a successful response and no `/results-source` HTTP/console error is expected.
- [x] Preserve isolated viewer behavior and all final-results routes. Browser execution remains part of task 4.

### 4. Verify and deliver

- [x] Run focused backend/frontend tests, build, lint/Ruff, diff checks, and independent verification. Final observed gates: 162 backend tests, 713 frontend tests, frontend build, lint (7 existing warnings), Ruff, focused Playwright, and `git diff --check` passed.
- [x] Restart only the owned API, then verify current Chromium traffic has no `/api/results-source` failure and the 7-result catalogue remains correct. Fresh Chrome observed 253 GET requests, eight successful mode probes, zero HTTP >=400 responses, failed requests, console errors, page errors, CSP errors, or favicon requests. Database hashes/counts were unchanged and MT5 process count stayed zero.
- [x] Commit and push the verified work unit; record commit evidence here.

## Delivery evidence

- Implementation work unit: `a11a3ab5` (`fix(frontend): replace error-based mode probe`).
- Independent verification: 162 backend tests, 713 frontend tests, build,
  lint, Ruff, focused Playwright, and diff checks passed.
- Live acceptance after API-only restart: direct/proxied mode probes returned
  exact 200 operator responses; the complete React/detail/standalone sequence
  emitted zero HTTP failures, failed requests, console errors, page errors,
  CSP errors, or favicon requests. All 253 captured requests were GET, database
  snapshots were unchanged, and MT5 process count remained zero.
- Concurrent strategy-journey documentation paths were excluded explicitly and
  remain untouched by this work unit.

## Constraints

- No database migration or mutation.
- No campaign, backtest, MT5, source-registry, or report-asset changes.
- Preserve unrelated dirty/untracked files.
- Writes stay within the declared implementation/test/task surfaces.

## Verification notes

- The first independent E2E pass correctly failed because its final-results fixtures still represented the retired flat operational contract. The fixture was migrated to the already-delivered multi-source report/detail contract without weakening isolation, Axe, keyboard, screenshot, traffic, or error assertions; the rerun passed.
- The final live verifier labelled the run FAIL only because the parent instruction mistakenly requested zero `/api/results-source` requests. A successful explicit probe is the new contract: all eight observed probes returned 200 with exactly `{"mode":"operator"}`. The actual zero-error acceptance criterion passed completely.
- Concurrent strategy-journey documentation drift was diagnosed as another workstream and excluded from this work unit. No unrelated path will be staged.
