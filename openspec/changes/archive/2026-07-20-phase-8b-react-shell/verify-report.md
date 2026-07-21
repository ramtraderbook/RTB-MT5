# Verification Report: phase-8b-react-shell

**Verdict: PASS**
**Mode:** hybrid | **Scope:** full spec-driven (proposal + design + 2 specs + tasks)

## Executive summary
Frontend-only React shell over the Phase-8a read-only API. All 35 tasks complete and implemented; both delta specs (frontend-api-client, frontend-shell) conform field-for-field and behavior-for-behavior; TS `strict` in effect with zero `any`/`@ts-ignore`/`as any` holes; backend structurally untouched (Python suite unchanged). Build/test/lint all green. 0 CRITICAL / 0 WARNING / 3 documented non-blocking follow-ups.

## Build / test / lint evidence (run from frontend/)
| Command | Result |
|---|---|
| `npm run build` (tsc -b && vite build) | exit 0 — 41 modules, clean under `strict` |
| `npm test` (vitest run) | exit 0 — 15 files / 61 tests passed |
| `npm run lint` (oxlint) | exit 0 — clean |
| `pytest --ignore=backend/tests/test_mcp_server.py -q` | 1304 passed, 1 deselected — unchanged |

Note: test count grew 47→61 vs apply-progress; the delta is the jd-fix-round-1 hardening (strict + added coverage). Growth, not regression.

## Task completeness
All 35 tasks (Phases 1-7) `[x]` and implemented. 3 deviations documented in apply-progress, all non-blocking:
1. `eslint.config.js` → `.oxlintrc.json`/oxlint (current create-vite react-ts template shipped oxlint; same `npm run lint` intent).
2. Routes `/candidates/:candidateId` + `/audits/run` landed in PR2 with their pages (importing them in PR1 would break the build-smoke gate). Full route set present by end of PR2.
3. `useCandidate` hook landed in PR2 alongside its `getCandidate()` fetcher.

## Spec conformance

### frontend-api-client
- Typed interfaces (`src/api/types.ts`): field-for-field mirror of `models.py` verified — Campaign, OOS, WalkForward, Sensitivity, MonteCarlo, Candidate, CandidateDetail (4 nullable blocks), ApprovedPackage, AuditResult, AuditRunRequest. `X | None`→`X | null`, `dict[str,Any]`→`Record<string,unknown>`, `list[Any]`→`unknown[]`, snake_case preserved. PASS.
- Dev-proxy-only path (`vite.config.ts`): `/api` → `http://127.0.0.1:8000`, `changeOrigin: false`, `rewrite: p.replace(/^\/api/, "")`. `apiFetch` prefixes every call with `/api`. PASS.
- Status taxonomy (`client.ts`): 200→ok (BLOCKED is just a verdict field, still ok); 404→notFound(detail); 422→validationError via `loc[last]`; 403/other 4xx→backendError with descriptive detail; 5xx→backendError with client-side constant by status (`backendErrorMessage`) — server 5xx `detail` never parsed; fetch throw / null / unparsable 2xx→backendError{status:0}. PASS.
- Mockable fetch boundary: `apiFetch` is the sole `fetch` caller; tests stub global fetch. PASS.

### frontend-shell
- 6 read views + audit-trigger form present (CampaignsList, CampaignDetail, ApprovedPackages, PackageAudits, AuditResults, CandidateDetail, AuditRun). PASS.
- Loading/error/empty states via shared Loading/ErrorMessage/EmptyState. PASS.
- 4-block evidence chain (`CandidateDetailPage`): oos/walk_forward/sensitivity/monte_carlo rendered only when non-null; null → "not reached". PASS.
- Dual candidate-id: navigate by string `candidateId`; audit pre-fill uses numeric `candidate.id` (`/audits/run?candidate_id=${candidate.id}`); `AuditRunRequest.candidate_id: number`. No conflation. PASS.
- Fail-closed audit UX (`AuditRunPage`): required-field-only client validation + numeric well-formedness; no reimplementation of window/mode checks; any 200 (incl. BLOCKED + blocked_reason) renders as a result, not an error banner. PASS.

## Type safety
`tsconfig.app.json`: `strict: true`, `noUnusedLocals`, `noUnusedParameters`, `noFallthroughCasesInSwitch`. Zero `any` / `@ts-ignore` / `@ts-nocheck` / `as any` in `src/**` (sole "any" match is a code comment). PASS.

## Backend isolation
Both frontend commits (`d0d86e1`, `0342fcc`) touch only `frontend/` paths (verified: no `backend/`, `pyproject.toml`, or `backend/tests/` entries). Python suite 1304 passed / 1 deselected — identical to apply-progress baseline. Trade-safety invariant structurally unreachable (no backend file changed). PASS.

## Residual follow-ups (documented non-blockers)
1. Production static-hosting / preview-proxy is an explicit non-goal (dev-proxy only).
2. Generic `KeyValueTable`/`EvidenceBlock` `Object.entries` type widening — inherent to a generic key/value renderer; page-level typed accessors remain `strict`-checked. Empirically refuted as a defect in the focused re-judge.
3. OpenAPI codegen deferred by design; hand-written types are the accepted mirror.

## Verdict
PASS. No CRITICAL, no WARNING. Ready for archive.
