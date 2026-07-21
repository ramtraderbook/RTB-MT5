# Proposal: Phase 8b — React App Shell over the Phase 8a API

## Intent

Phase 8a shipped a validated read-only FastAPI surface (`rtb.api`), but the only client is manual HTTP. Operators cannot browse campaigns, candidate robustness evidence, approved packages, or audit results, nor trigger an on-demand audit, without hand-crafting requests. 8b delivers the minimal React shell that makes the 8a contract usable by a human.

## Scope

### In Scope
- Vite + React + TypeScript scaffold under `frontend/` (greenfield; Node 24 / npm 11 confirmed).
- Vitest + React Testing Library as the frontend's OWN test runner — `pyproject.toml` `testpaths` untouched.
- `vite.config.ts` dev proxy: `/api → http://127.0.0.1:8000`, `changeOrigin: false` so the proxied `Host` stays loopback-compliant for `TrustedHostMiddleware`. The backend has NO CORS; the proxy is MANDATORY.
- Hand-written TS interfaces mirroring the pydantic models; thin typed API client (`frontend/src/api/`) with mockable fetch.
- Views: campaigns list → campaign detail + candidates → candidate detail with the full 4-block robustness-evidence chain (tables/JSON) → approved packages → audit results (per-package + global).
- Audit-trigger form (`POST /audits/run`) that only invokes the already-validated 8a endpoint — never duplicates or bypasses server-side checks client-side.
- Error/loading states for every fetch, branching on status/`error` per the taxonomy: 200 (incl. BLOCKED verdict — a valid result to display, not an error), 403 wrong-mode, 404 unknown id, 422 → inline field errors, 502/503 generic "terminal unavailable" (5xx `detail` is opaque; never parsed).

### Out of Scope
- Charts/visualizations; polling/real-time; pagination UI; any write beyond `POST /audits/run`; auth UI; production static-hosting/serving story; OpenAPI codegen (deferred).
- Any file under `backend/src/rtb/` — Python safety scan/suite unaffected.

## Capabilities

### New Capabilities
- `frontend-api-client`: typed TS client for the 8a contract — dev proxy, hand-written interfaces, HTTP-status-taxonomy handling.
- `frontend-shell`: React views for campaigns/candidates/evidence/packages/audits plus the fail-closed audit-trigger form.

### Modified Capabilities
- None (`web-api` is consumed, not changed).

## Approach

Scaffold via `create vite` (react-ts), pin Node via `engines`/`.nvmrc`. Layout `frontend/src/{api,pages,components}`. Client-first: typed fetch wrapper, per-resource modules, then pages composing them. Evidence blocks render conditionally on non-null. Tests mock fetch at the client boundary.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `frontend/` | New | Entire app: config, src, tests |
| `frontend/README.md` | Modified | Replace placeholder |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| Proxy misconfig → opaque TrustedHost 400/403 | Med | Early smoke test; proxy config spec'd exactly |
| Node 24 vs Vite tested matrix | Low | Scaffold smoke test first |
| Hand-written type drift (8c/8d) | Low | Accepted; revisit codegen later |

## Rollback Plan

Delete/revert `frontend/` changes; zero backend or Python-test impact.

## Dependencies

- Phase 8a API (archived, done); Node 24 / npm 11 installed.

## Success Criteria

- [ ] `npm run build` and `vitest run` pass; `pytest` unaffected.
- [ ] All six views render live 8a data through the proxy.
- [ ] Audit form surfaces 403/404/422/5xx clearly; BLOCKED renders as a 200 result.

## Delivery

Two stacked PRs: (1) scaffold + typed client + read views; (2) audit-trigger form + candidate evidence detail.
