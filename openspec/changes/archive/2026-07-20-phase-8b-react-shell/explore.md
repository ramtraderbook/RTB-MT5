# Exploration — Phase 8b: React app shell (consuming the Phase 8a API)

Read-only exploration. No implementation. Grounded in the real Phase 8a API.

## Purpose

Phase 8b is the React app shell consuming the Phase-8a FastAPI backend
(`rtb.api`, archived, runs on `127.0.0.1`). Environment confirmed: Node
v24.14.1, npm 11.11.0, Windows. `frontend/` is a placeholder README only
(greenfield). 8b touches NO file under `backend/src/rtb/` and does NOT alter
the Python test suite / safety scan.

## Current state

- `frontend/` — only `README.md` (no `package.json`, no tooling, no source).
- Phase 8a entrypoint: `python -m rtb.api --db <path> --registry <path>
  [--port 8000]` (`backend/src/rtb/api/__main__.py`), hardcoded `127.0.0.1`,
  no auth, wrapped in `TrustedHostMiddleware(allowed_hosts=["127.0.0.1",
  "localhost"])` (`app.py:158-162`).
- **No CORS middleware exists** in `app.py`. A React dev server on another
  port cannot call the API cross-origin from the browser — the only viable
  path is a same-origin **Vite dev-proxy** forwarding `/api` to
  `http://127.0.0.1:8000` with `changeOrigin: false` (omitted) so the proxied
  `Host` header stays loopback-compliant for `TrustedHostMiddleware`.

## API contract (the surface 8b binds to)

Routers (`app.py:164-166`): campaigns, packages, audits. No pagination
(explicit v1 non-goal), no auth.

**campaigns.py**
- `GET /campaigns` → `list[CampaignResponse]`
- `GET /campaigns/{campaign_id}` → `CampaignResponse` (404 unknown)
- `GET /campaigns/{campaign_id}/candidates` → `list[CandidateResponse]` (404 if campaign unknown)
- `GET /candidates/{candidate_id}` → `CandidateDetailResponse` (404 unknown)

`CampaignResponse` (`models.py:49-78`): id, campaign_id, spec, limits, the six
train/validation/oos bounds, state, created_at_utc.
`CandidateResponse` (`models.py:179-206`): id, campaign_id, candidate_id, state,
params, lineage_strategy_id?, generation, optimization_passes, parameter_count,
complexity_score, created_at_utc.
`CandidateDetailResponse` (`models.py:209-218`) adds 4 independently-nullable
evidence blocks: `oos_result` (one-row-per-campaign, handler-guarded against
sibling leakage), `walk_forward_result`, `sensitivity_result`,
`monte_carlo_result` (field lists in `models.py:81-176`).

**packages.py**
- `GET /approved-packages` → `list[ApprovedPackageResponse]` (`models.py:221-238`)
- `GET /approved-packages/{approved_package_id}/audits` → `list[AuditResultResponse]` (404 unknown package)
- `GET /audit-results` → `list[AuditResultResponse]` (global)

**audits.py**
- `POST /audits/run` — body `AuditRunRequest` (`models.py:281-317`):
  `terminal_id:str, candidate_id:int, window_start_utc:str, window_end_utc:str`
  (window bounds pydantic-validated → 422 before handler, no row persisted).
  Response `AuditResultResponse`. Unknown terminal → 404; wrong-mode → 403
  (before connect); connect failure → 503; a persisted BLOCKED verdict → 200.

`AuditResultResponse` (`models.py:241-278`): id, approved_package_id,
audit_hash, deals_sha256, terminal_id, account_login, account_kind, window
bounds, verdict, blocked_reason?, comparison?, threshold_config, deal_count,
recorded_at_utc.

**Status taxonomy** (`app.py:168-181`): 200 (all reads; any audit verdict incl.
BLOCKED) · 403 wrong-mode · 404 unknown id · 422 validation · 502/503 connection
failures with GENERIC `detail`. Handled-exception body: `{"detail", "error"}`.
**5xx `detail` is intentionally generic** — the client branches on
status/`error`, never parses `detail` for structured info.

## Recommendation

- **Toolchain**: Vite + React + TypeScript (`create vite --template react-ts`),
  **Vitest + React Testing Library** as the frontend's OWN test runner, kept
  separate from `pytest` (`pyproject.toml` `testpaths` untouched). Pin Node via
  `engines`/`.nvmrc` mirroring the `.python-version` convention.
- **Layout**: `frontend/src/{api,pages,components}` + `vite.config.ts` with
  `server.proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin:
  false } }`.
- **Typing**: hand-written TS interfaces matching the pydantic models (contract
  is small and fully enumerated above). OpenAPI codegen deferred — revisit if
  8c/8d grow the contract.
- **Shell MVP scope**: campaigns list → campaign detail + candidates → candidate
  detail with the full evidence chain → approved packages → audit results (per
  package + global) → an audit-trigger form (`POST /audits/run`). Render
  evidence as tables/JSON first.
- **Deferred**: charts/visualizations, polling/real-time, pagination UI, any
  write beyond `POST /audits/run`, auth UI, production static-hosting story.

## Forks (resolved by recommendation, proposal confirms)

1. Types: hand-written (now) vs OpenAPI codegen (deferred).
2. Audit-trigger form: IN the MVP (its shapes are fully typed; it's the one
   write-adjacent action the shell exists to expose) — the form only invokes the
   already-validated 8a endpoint, never duplicates/bypasses server-side checks.
3. UI polish: minimal (tables/JSON), charts deferred.

## Risks

- No backend CORS → dev proxy is MANDATORY; a misconfigured proxy fails opaquely
  at `TrustedHostMiddleware`.
- Node 24 is newer than Vite's most-tested LTS matrix — low risk, verify with an
  early scaffold smoke test.
- Hand-written types can drift if 8c/8d add endpoints — accepted MVP tradeoff.
- No production frontend-serving story exists yet (no static-file mount on
  `rtb.api`) — flag for a later slice.
- The audit-trigger form invokes live server-side MT5 execution via 8a — it must
  never duplicate/bypass the server-side validation client-side.

## Review focus for 8b

Correctness / API-contract fidelity / build + test integrity — NOT the Python
trade-safety invariant, which 8b structurally cannot reach.

## Next

`sdd-propose`.
