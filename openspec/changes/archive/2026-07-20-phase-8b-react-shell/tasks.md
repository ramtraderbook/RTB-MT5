# Tasks: Phase 8b — React App Shell over the Phase 8a API

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | PR1 ~550-750 (excl. `package-lock.json`); PR2 ~250-350 |
| 400-line budget risk | High (PR1) |
| Chained PRs recommended | Yes |
| Suggested split | PR1 (scaffold+client+read views) → PR2 (candidate detail+audit form) |
| Delivery strategy | auto-chain |
| Chain strategy | stacked-to-main |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | Scaffold + typed client + 5 read views | PR 1 | `cd frontend && npm test -- client campaigns packages audits` | `npm run build` (Node 24/Vite/proxy smoke) then manual `npm run dev` against a running `uvicorn rtb.api...:8000` hitting `/api/campaigns` | Delete `frontend/` entirely; zero backend/Python impact |
| 2 | Candidate evidence detail + audit-trigger form | PR 2 | `cd frontend && npm test -- CandidateDetail AuditRunPage` | `npm run dev`, navigate candidate detail → "Run audit" link, submit against live backend | Revert PR2 commits only; PR1 read views unaffected |

## Phase 1: Scaffold & Tooling (PR1)

- [x] 1.1 Create `frontend/package.json` — name `rtb-mt5-frontend`, private, `engines.node ">=24"`, scripts `dev`, `build` (`tsc -b && vite build`), `test` (`vitest run`), `lint`
- [x] 1.2 Create `frontend/.nvmrc` with `24`
- [x] 1.3 Create `frontend/index.html`, `tsconfig.json`, `tsconfig.app.json`, `tsconfig.node.json`, `eslint.config.js` (create-vite react-ts template)
- [x] 1.4 Create `frontend/vite.config.ts`: `server.proxy["/api"]` → `target: "http://127.0.0.1:8000"`, `changeOrigin: false`, `rewrite: (p) => p.replace(/^\/api/, "")`; `test: { environment: "jsdom", setupFiles: "./src/test/setup.ts", globals: true }`
- [x] 1.5 Create `frontend/src/test/setup.ts` (jest-dom) and `frontend/src/test/mockFetch.ts` (`mockFetch(status, body)`, `mockFetchReject()`)
- [x] 1.6 Create `frontend/src/main.tsx`, `frontend/src/App.tsx` — `BrowserRouter`, nav shell, routes: `/`, `/campaigns/:campaignId`, `/candidates/:candidateId`, `/packages`, `/packages/:approvedPackageId/audits`, `/audit-results`, `/audits/run`
- [x] 1.7 BUILD SMOKE: run `cd frontend && npm ci && npm run build` on the bare scaffold — proves Node 24/Vite compile before any client code exists

## Phase 2: Typed API Client (PR1)

- [x] 2.1 Create `frontend/src/api/types.ts` — `CampaignResponse`, `CandidateResponse`, `CandidateDetailResponse` (4 nullable evidence blocks), `ApprovedPackageResponse`, `AuditResultResponse`, `AuditRunRequest`; field-for-field mirror of `models.py`
- [x] 2.2 RED `frontend/src/api/client.test.ts` — cases: 2xx→`ok`, 404→`notFound(detail)`, 422→`validationError` (pydantic `detail[]`, `field=loc[loc.length-1]`), 403→`backendError{detail,error}`, 502/503/other 5xx→`backendError` constant message by status (never reads `detail`), fetch throw→`backendError{status:0}`
- [x] 2.3 GREEN `frontend/src/api/client.ts` — `ApiResult<T>` union + `apiFetch<T>(path, init?)` implementing the mapping in 2.2
- [x] 2.4 RED+GREEN `frontend/src/api/campaigns.ts` + `campaigns.test.ts` — `getCampaigns()`, `getCampaign(id)`, `getCampaignCandidates(id)`
- [x] 2.5 RED+GREEN `frontend/src/api/packages.ts` + `packages.test.ts` — `getPackages()`, `getPackageAudits(id)`
- [x] 2.6 RED+GREEN `frontend/src/api/audits.ts` + `audits.test.ts` — `getAuditResults()`, `runAudit(req: AuditRunRequest)`
- [x] 2.7 Create `frontend/src/api/hooks.ts` — generic `useApi<T>` (`loading | ApiResult`) + `useCampaigns`, `useCampaign`, `useCandidates`, `useCandidate`, `usePackages`, `usePackageAudits`, `useAuditResults`
- [x] 2.8 RED+GREEN proxy-contract test in `client.test.ts` — asserts a call to `/api/campaigns` is issued with the `/api` prefix rewritten off (mock verifies fetched URL resolves to backend path `/campaigns`)

## Phase 3: Read Views (PR1)

- [x] 3.1 Create `frontend/src/components/{Loading,ErrorMessage,EmptyState,JsonBlock,KeyValueTable}.tsx`
- [x] 3.2 RED+GREEN `frontend/src/pages/CampaignsListPage.tsx` + `.test.tsx` — loading, populated, empty ("No data"), 5xx error states
- [x] 3.3 RED+GREEN `frontend/src/pages/CampaignDetailPage.tsx` + `.test.tsx` — detail+candidates render; 404 shows not-found, no partial candidate data
- [x] 3.4 RED+GREEN `frontend/src/pages/ApprovedPackagesPage.tsx` + `.test.tsx` — loading, empty, 5xx error
- [x] 3.5 RED+GREEN `frontend/src/pages/PackageAuditsPage.tsx` + `.test.tsx` — 404 unknown package
- [x] 3.6 RED+GREEN `frontend/src/pages/AuditResultsPage.tsx` + `.test.tsx` — global list; loading/empty/error

## Phase 4: PR1 Close-out

- [x] 4.1 Update `frontend/README.md` — prereqs, `npm ci/dev/build/test`, proxy note
- [x] 4.2 Verify: `cd frontend && npm ci && npm run build && npm test` all green; `tsc -b` typecheck clean
- [x] 4.3 Confirm diff touches no file under `backend/src/rtb/` or `pyproject.toml`; run `pytest` from repo root — unaffected
- [x] 4.4 PR1 closing checklist: build green / tests green / typecheck clean / authored changed-line count recorded (excl. `package-lock.json`, flagged >400 per forecast)

**PR1 evidence**: commit `d0d86e1` "feat(frontend): scaffold React shell with typed API client and read views". `npm run build` green (tsc -b + vite build). `npm test` → 9 test files, 32 tests, all passing. `npm run lint` → 0 errors (1 benign `exhaustive-deps` warning on the generic `useApi` hook, expected — deps list is dynamic by design). Authored changed lines (excl. `package-lock.json`): 1168 insertions / 6 deletions across 39 files — exceeds the 400-line budget as forecast (`400-line budget risk: High`); `auto-chain`/`stacked-to-main` delivery already accepted this. No file under `backend/src/rtb/` or `pyproject.toml` touched.
**Deviation**: `eslint.config.js` named in 1.3 does not exist — the current `create-vite react-ts` template (npm registry, verified live) ships `oxlint` (`.oxlintrc.json`) instead of ESLint; functionally equivalent (`npm run lint` script, same intent), just an upstream tooling change since the design was written.
**Deviation**: task 1.6's full 7-route list is not all wired in PR1's `App.tsx` — `/candidates/:candidateId` and `/audits/run` are added in PR2 alongside the `CandidateDetailPage`/`AuditRunPage` components they route to (avoids importing not-yet-created modules and breaking the PR1 build-smoke gate in task 1.7/4.2). Full 7-route set lands by the end of PR2.
**Deviation**: task 2.7 lists `useCandidate` among PR1's `hooks.ts` exports, but its underlying fetcher `getCandidate()` is a PR2 deliverable (`candidates.ts`, task 5.2) — `useCandidate` is added to `hooks.ts` in PR2 alongside `candidates.ts`, not in PR1, for the same reason as above.

## Phase 5: Candidate Evidence Detail (PR2)

- [x] 5.1 RED `frontend/src/api/candidates.test.ts` — `getCandidate(id: string)` mapping (200/404/5xx)
- [x] 5.2 GREEN `frontend/src/api/candidates.ts` — `getCandidate(id: string): Promise<ApiResult<CandidateDetailResponse>>`
- [x] 5.3 RED+GREEN `frontend/src/pages/CandidateDetailPage.tsx` + `.test.tsx` — 4 blocks (`oos_result`, `walk_forward_result`, `sensitivity_result`, `monte_carlo_result`) each rendered via `KeyValueTable`/`JsonBlock` when non-null else "not reached"; partial-chain scenario (one null, three populated)

## Phase 6: Audit-Trigger Form (PR2)

- [x] 6.1 Create `frontend/src/pages/AuditRunPage.tsx` — fields `terminal_id`, `candidate_id` (numeric), `window_start_utc`, `window_end_utc`; required-field-only client validation (no window/mode logic duplicated); pre-fill `candidate_id` from `?candidate_id=` query param
- [x] 6.2 Wire link from `CandidateDetailPage` (string `candidateId` route param) to `/audits/run?candidate_id={numeric id from detail response}` — never conflate the string business id with the numeric row id
- [x] 6.3 RED+GREEN `frontend/src/pages/AuditRunPage.test.tsx` — submit renders OK verdict result; 200 `BLOCKED` renders as normal result with `blocked_reason` (no error banner); 422 renders inline per-field errors from `detail[]`; 403/404/503 render distinct messages; query-param pre-fill populates numeric `candidate_id` field
- [x] 6.4 Dedicated test asserting `runAudit()` POST body carries the numeric `candidate_id` while the page's route param / nav id remains the string `candidateId` — proves no id conflation

## Phase 7: PR2 Close-out

- [x] 7.1 Verify: `cd frontend && npm ci && npm run build && npm test` all green; `tsc -b` typecheck clean
- [x] 7.2 Confirm diff touches no file under `backend/src/rtb/` or `pyproject.toml`; `pytest` unaffected
- [x] 7.3 PR2 closing checklist: build green / tests green / typecheck clean / authored changed-line count recorded

**PR2 evidence**: `npm run build` green (tsc -b + vite build). `npm test` → 12 test files, 47 tests total, all passing (15 new tests added: 3 `candidates.test.ts`, 3 `CandidateDetailPage.test.tsx`, 9 `AuditRunPage.test.tsx`). `npm run lint` → 0 errors (same benign pre-existing `exhaustive-deps` warning). Authored changed lines: 409 insertions across 8 files (6 new, 2 modified: `App.tsx`, `hooks.ts`) — slightly above the ~250-350 forecast but the stacked-PR delivery strategy already accepted budget risk for this change. No file under `backend/src/rtb/` or `pyproject.toml` touched.
