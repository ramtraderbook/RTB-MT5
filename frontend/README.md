# frontend

React app shell (Vite + React + TypeScript) consuming the Phase-8a
`rtb.api` FastAPI backend: campaigns, candidates with full robustness
evidence, approved packages, audit results, and an on-demand
audit-trigger form. See `docs/ROADMAP.md` (Phase 8) and
`openspec/changes/phase-8b-react-shell/design.md` for the full design.

## Prerequisites

- Node `>=24` (pinned in `.nvmrc` and `package.json` `engines`; confirmed
  against Node v24.14.1 / npm 11.11.0).
- A running `rtb.api` backend on `127.0.0.1:8010`
  (`python -m rtb.api --db <path> --registry <path>` from `backend/`) —
  only needed for `npm run dev` against live data; `npm run build` and
  `npm test` do not require a backend.

## Commands

```bash
npm ci          # install from the committed lockfile
npm run dev      # start the Vite dev server (proxies /api -> 127.0.0.1:8010)
npm run build    # typecheck (tsc -b) + production bundle (vite build)
npm test         # run the Vitest suite once (non-watch)
npm run lint     # oxlint
```

## Dev proxy (load-bearing, not cosmetic)

The backend's routers are mounted **unprefixed** (`GET /campaigns`, not
`GET /api/campaigns`), and `rtb.api` has no CORS middleware. `vite.config.ts`
therefore proxies every `/api/...` request to `http://127.0.0.1:8010` with
its `/api` prefix rewritten off, and `changeOrigin: false` so the
forwarded `Host` header stays loopback-compliant for the backend's
`TrustedHostMiddleware`. Every client call in `src/api/` is issued as a
relative `/api/...` path — never a direct cross-origin fetch to port 8010.

The port is 8010, not 8000: 8000 belongs permanently to a different
repository on this machine, so `rtb.api` defaults away from it
(`rtb.api.__main__.DEFAULT_PORT`). If that default moves, the proxy
target in `vite.config.ts` must move with it.
