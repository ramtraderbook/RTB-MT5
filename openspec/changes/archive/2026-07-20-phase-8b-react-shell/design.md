# Design: Phase 8b — React App Shell over the Phase 8a API

## Technical Approach

Greenfield Vite + React + TypeScript app under `frontend/`, fully outside the Python package (`pyproject.toml`, `pytest` untouched — `testpaths=["backend/tests"]` already excludes it). Layering: typed API client (`src/api/`) → per-endpoint hooks → page components (`src/pages/`) → shared presentational pieces (`src/components/`). Vitest + RTL is the frontend's own runner; tests mock global `fetch` at the client boundary. Two stacked PRs per proposal.

## Architecture Decisions

| Decision | Choice | Alternatives / tradeoff | Rationale |
|---|---|---|---|
| Proxy path | `/api` prefix rewritten off | Prefix routers server-side (rejected: backend frozen) | Backend routers are mounted **unprefixed** (`/campaigns`, not `/api/campaigns`); Vite proxy does not strip prefixes by default → `rewrite` is mandatory |
| Routing | `react-router-dom` v7 (`BrowserRouter`) | Hand-rolled hash router (more code to review) | 6 param-bearing views; standard, minimal API |
| Result type | Discriminated union `ApiResult<T>` (below) | Throwing errors (rejected: forces try/catch per view) | Exhaustive `switch` per view; taxonomy encoded once |
| Candidate IDs | Navigate by **string** `candidate_id`; audit form takes **numeric** `id` | Single id (impossible — API uses both) | `GET /candidates/{id}` resolves the string business id; `AuditRunRequest.candidate_id: int` is the numeric row id. Pre-fill via `/audits/run?candidate_id={numeric id}` link from candidate detail (clean: detail response carries `id`) |
| Types | Hand-written `src/api/types.ts`, field-for-field mirror of `models.py` | Codegen (deferred per proposal) | Rule: `X | None` → `X \| null`; `dict[str, Any]` → `Record<string, unknown>`; `list[Any]` → `unknown[]`; exact snake_case names |
| Evidence render | Per-block section: scalar fields as a key/value table, dict/list fields via `<JsonBlock>` (`<pre>{JSON.stringify(v, null, 2)}</pre>`); null block → "not reached" | Charts (deferred) | Nested shapes are untyped by design; JSON is faithful |
| Fetch mocking | `vi.stubGlobal("fetch", …)` helper | MSW (extra dep) | Client is the only fetch caller; a tiny helper suffices |
| BLOCKED verdict | 200 → `ok`; render as a normal result with badge + `blocked_reason` | Treat as error (rejected — contract says valid result) | Matches taxonomy |

## Data Flow

    Page ──useX() hook──▶ src/api/{campaigns,packages,audits}.ts ──▶ apiFetch("/api/…")
      ▲                                                                   │ Vite proxy (rewrite /api→"")
      └── ApiResult<T> ◀── status/error mapping ◀── FastAPI 127.0.0.1:8000

## Interfaces / Contracts

`vite.config.ts` (verbatim; Vitest config co-located, `/// <reference types="vitest/config" />`):

```ts
server: {
  proxy: {
    "/api": {
      target: "http://127.0.0.1:8000",
      changeOrigin: false,
      rewrite: (path) => path.replace(/^\/api/, ""),
    },
  },
},
test: { environment: "jsdom", setupFiles: "./src/test/setup.ts", globals: true },
```

`src/api/client.ts`:

```ts
export type ApiResult<T> =
  | { kind: "ok"; data: T }
  | { kind: "notFound"; detail: string }
  | { kind: "validationError"; fieldErrors: { field: string; message: string }[] }
  | { kind: "backendError"; status: number; error?: string; message: string };
```

Mapping in `apiFetch<T>(path, init?)`: 2xx → `ok`; 404 → `notFound(body.detail)`; 422 → `validationError` (stock pydantic `detail[]`, `field = loc[loc.length-1]`); 403 → `backendError` with body `detail` (4xx detail is descriptive/safe) and `error`; 5xx → `backendError` with **client-side constant** by status (503 "Audit terminal unavailable", 502 "Audit account information unavailable", else "Backend error") — server 5xx `detail` never displayed/parsed; fetch throw / unparsable body → `backendError{status: 0}`. Hooks: generic `useApi<T>` (`loading | ApiResult`) + thin `useCampaigns()`, `useCampaign(id)`, `useCandidates(id)`, `useCandidate(id)`, `usePackages()`, `usePackageAudits(id)`, `useAuditResults()`; `runAudit(req)` is an imperative call from the form.

## File Changes

| File | Action | Description |
|---|---|---|
| `frontend/package.json` | Create | name `rtb-mt5-frontend`, private, `engines.node ">=24"`; scripts `dev`/`build` (`tsc -b && vite build`)/`test` (`vitest run`)/`lint` (eslint) |
| `frontend/.nvmrc` | Create | `24` |
| `frontend/index.html`, `tsconfig*.json`, `eslint.config.js`, `vite.config.ts` | Create | create-vite react-ts template + proxy/test blocks above |
| `frontend/src/main.tsx`, `App.tsx` | Create | Router + nav shell; routes: `/` campaigns, `/campaigns/:campaignId`, `/candidates/:candidateId`, `/packages`, `/packages/:approvedPackageId/audits`, `/audit-results`, `/audits/run` |
| `frontend/src/api/{types,client,campaigns,packages,audits,hooks}.ts` | Create | Types, wrapper, per-resource modules, hooks |
| `frontend/src/pages/*` (7) | Create | 6 read views + `AuditRunPage` form |
| `frontend/src/components/{Loading,ErrorMessage,EmptyState,JsonBlock,KeyValueTable}.tsx` | Create | Shared states: loading text, error per `ApiResult` kind, empty = "No data" |
| `frontend/src/test/{setup,mockFetch}.ts` | Create | jest-dom setup; `mockFetch(status, body)` / `mockFetchReject()` |
| `frontend/src/**/*.test.tsx?` | Create | See testing strategy |
| `frontend/README.md` | Modify | Replace placeholder: prereqs, `npm ci/dev/build/test`, proxy note |

## Testing Strategy

| Layer | What | Approach |
|---|---|---|
| Client unit | Every mapping row above incl. status 0 | Call `apiFetch` against `mockFetch`; assert `kind` + payload |
| View unit (each read view) | loading (pending promise) · data render · empty list "No data" · 404 detail · 5xx constant message | RTL render with stubbed fetch |
| Audit form | submit → OK verdict; **BLOCKED 200 renders as result** with `blocked_reason`; 422 inline field errors; 403/404/503 messages; numeric `candidate_id` pre-fill from query param | RTL + user-event |
| Build smoke | `npm run build` green on bare scaffold (Node 24/Vite risk) | First PR1 commit |

Verify/reviewer command: `cd frontend && npm ci && npm run build && npm test`; then `pytest` from repo root proves zero Python impact.

## Threat Matrix

N/A — no server routing, shell, subprocess, VCS/PR automation, executable-file classification, or process-integration boundary. Frontend-only; the Python safety invariant is structurally unreachable. Review focus: contract fidelity, correctness, build integrity.

## Migration / Rollout

No migration. PR1: scaffold + API client + hooks + 5 read views (campaigns list/detail, packages, package audits, global audit results) + their tests. PR2: candidate evidence detail + audit-trigger form + their tests. `package-lock.json` is generated (excluded from authored-line risk, included in snapshot identity); PR1 authored lines may still exceed 400 — `auto-chain` delivery already caches this.

## Open Questions

None.
