# Pipeline atlas in the operator frontend

## Objective
Open the existing visual pipeline atlas from a separate navigation entry, without mixing it with generated Reports.

## Scope and constraints
- Serve the existing `docs/diagrams/*.html` atlas pages read-only through a dedicated backend route.
- Add a separate **Mapa del pipeline** link in the normal operator navigation; preserve Reports unchanged.
- Do not serve workflow JSON or arbitrary repository files, and do not modify the diagrams.
- Keep existing unrelated worktree changes untouched.
- TDD mode: not configured in the inspected project/session files; use ordinary focused checks. Runners: `pytest` and `npm test` in `frontend/`.

## Tasks
- [x] T1. Add a dedicated, constrained backend HTML route with focused route tests.
- [x] T2. Add the separate navigation link with a focused frontend test.
- [x] T3. Run focused backend/frontend verification and inspect the resulting diff.

## Acceptance criteria
- The operator can open the atlas and follow all its HTML links through the frontend's API prefix.
- Reports remains a separate link to its existing index.
- Non-HTML or unknown atlas paths cannot be served.

## Progress
T1 complete: dedicated `/pipeline-map/{name}` route registered; `python -m pytest backend/tests/test_api_pipeline_map.py -q` passed (3 tests).
T2 complete: independent operator navigation link; `npm test -- --run src/App.test.tsx` passed (13 tests).
T3 complete: `python -m pytest backend/tests/test_api_pipeline_map.py backend/tests/test_api_reports.py -q` passed (64 tests); `npm --prefix frontend test -- --run src/App.test.tsx` passed (13 tests); `npm --prefix frontend run build` passed; targeted `ruff check` and `git diff --check` passed. The backend TestClient route test is the runtime HTTP harness; no separate browser harness was run. Rollback boundary: remove the dedicated route and its registration/test plus the independent nav link/test; Reports and diagram files stay untouched.
