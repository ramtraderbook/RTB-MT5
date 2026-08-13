# RTB-MT5 operator UI

React 19 + TypeScript + Vite operator shell for the local `rtb.api` backend.
It presents campaign/candidate lifecycles, complete evaluation dossiers,
optimization attempts, report provenance and search cost, comparisons,
approved packages, audit results, and persisted Monte Carlo fan charts.

## Quick path

From the repository root, prefer the shared launcher:

```powershell
.\.venv\Scripts\python.exe scripts/dev.py
```

Open <http://localhost:5183/>. The launcher also starts the API on
<http://127.0.0.1:8010/> and replaces only processes owned by this checkout.

## Prerequisites

- Node `>=24` (`.nvmrc` and `package.json` `engines`).
- Dependencies installed with `npm ci`.
- For live data only, `rtb.api` running on `127.0.0.1:8010`.

## Commands

```powershell
npm ci
npm run dev      # Vite on localhost:5183
npm test         # Vitest, one non-watch run
npm run lint     # Oxlint
npm run build    # TypeScript project build + Vite bundle
npm run preview
```

Last recorded release evidence on `main` (2026-08-13): 347 tests passed
across 34 files; lint and build passed. Rerun the commands after a change.

## Network boundary

Backend routes are unprefixed (`GET /campaigns`), while browser calls use
relative `/api/...` paths. `vite.config.ts` rewrites `/api` and proxies to
`http://127.0.0.1:8010` with `changeOrigin: false`; this preserves a loopback
`Host` accepted by `TrustedHostMiddleware` and avoids adding CORS.

The ports are pinned: API 8010 and Vite 5183 with `strictPort: true`. Change the
API default, Vite proxy, orchestrator report URL, and MCP report URL together.

## Evidence contract

- Views consume persisted projections; they do not rerun gates to repair UI
  data.
- Candidate dossiers distinguish unavailable, failed, inconclusive, and not
  reached stages instead of reducing all missing values to one state.
- Report search cost is rendered only when trial count, undeflated confidence,
  Deflated Sharpe confidence, and the approximation caveat form a valid set.
- Monte Carlo fan charts validate bounds and provenance before rendering. They
  show the observed realized-balance curve, percentile bands, and 20–25 stored
  representative paths. They never synthesize curves from aggregate ladders.

See the [operator guide](../docs/GUIA_DE_USO.md) for the complete workflow and
[`report/README.md`](report/README.md) for generated self-contained HTML pages.
