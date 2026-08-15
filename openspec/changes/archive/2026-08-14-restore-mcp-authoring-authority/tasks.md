# Tasks: Restore MCP Authoring Authority

## Review Workload Forecast

| Field | Value |
|---|---|
| Estimated changed lines | 900–1,300 |
| 400-line budget risk | High |
| Chained PRs recommended | Yes |
| Suggested split | PR 1 domain/MCP → PR 2 API removal → PR 3 monitoring/docs |
| Delivery strategy | auto-chain |
| Chain strategy | feature-branch-chain |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: feature-branch-chain
400-line budget risk: High

### Suggested Work Units

| Unit | Goal / base | Focused test command | Runtime harness | Rollback boundary |
|---|---|---|---|---|
| 1 | Canonical domain, MCP lifecycle, atomic attribution; PR 1 base = feature/tracker | `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_research_requests.py backend/tests/test_mcp_requests.py backend/tests/test_mcp_server.py backend/tests/test_mcp_launcher.py backend/tests/test_flow_authoring.py backend/tests/test_production_path_integration.py` | Construct research/audit servers and dispatch submit→advance→register; no MT5 | Revert request/MCP/authoring adapters; schema-36 rows untouched |
| 2 | Provider-free API/projections; PR 2 base = PR 1 branch | `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_api_research_requests.py backend/tests/test_api_read.py backend/tests/test_dev_script.py backend/tests/test_orchestrator_autonomous.py` | Start API without provider flags; GET projections; POSTs resolve 404 | Revert API/orchestrator/dev-script adapters; no data rollback |
| 3 | Monitoring-only React and docs; PR 3 base = PR 2 branch | `cd frontend; npm test -- researchRequests ResearchRequestsPage` | `npm run test:e2e -- e2e/professional-workflow.spec.ts` against fake API | Revert frontend/docs only; backend contract remains valid |

## Phase 1: Canonical Domain and Research MCP

- [x] 1.1 RED: extend `test_research_requests.py`, new `test_mcp_requests.py`, and `test_flow_authoring.py` for exact hash/artifacts, AUTOMATIC/STAGED pauses, scoped reads, replay/key conflict, malformed/missing context, audit/mismatched campaign, invalid design, concurrent advance, atomic attribution race/rollback, and legacy absence.
- [x] 1.2 GREEN: refactor `rtb/requests/{models,service,repository,__init__}.py` to remove interpreter/server continuation and add typed submission, scoped projections, next-transition admission, and transaction-safe immutable attribution without migration.
- [x] 1.3 GREEN: create `rtb/mcp/requests.py`; wire four lifecycle tools through `mcp/{server,__main__,authoring}.py` under existing `AUTHOR_STRATEGY`, preserving unchanged capabilities, audit structural absence, legacy registration, and no-trade source scan.
- [x] 1.4 REFACTOR: cover every registered research tool through real `dispatch()` in `test_production_path_integration.py`; run Unit 1 command and runtime harness.

### Work Unit Evidence — Unit 1

| Evidence | Result |
|---|---|
| Focused tests | `pytest -q test_research_requests.py test_mcp_requests.py test_mcp_server.py test_mcp_launcher.py test_flow_authoring.py test_production_path_integration.py` — 188 passed, 1 deselected |
| Runtime/structural harness | Real `_bootstrap()` plus `RtbMcpServer.dispatch()` covers every research tool; audit server and no-trade scan included — 117 passed |
| Relevant regression | MCP authoring and current API request compatibility — 62 passed, 1 upstream Starlette warning |
| Lint/diff | Scoped Ruff clean; `git diff --check` clean |
| Rollback boundary | Revert request domain/MCP adapters, optional authoring attribution, and their tests; schema-36 rows and capability declarations are unchanged |

## Phase 2: Provider-Free API and Orchestration

- [x] 2.1 RED: update API/launcher tests for provider-free startup, campaign-scoped list/detail including nullable legacy lineage, absent HTTP mutations, and no hidden LLM invocation.
- [x] 2.2 GREEN: remove `ResearchPipelineComposition`, `--research-composition`, loaders, and POST handlers from `api/{deps,__main__,routes/requests}.py` and `scripts/dev.py`; retain only projection GETs.
- [x] 2.3 GREEN: remove instruction/provider sequencing from `orchestrator/autonomous.py`; make request/recipe/missing-prerequisite guidance name external MCP continuation; run Unit 2 command and startup harness.

### Work Unit Evidence — Unit 2

| Evidence | Result |
|---|---|
| Focused tests | `pytest -q test_api_research_requests.py test_api_read.py test_dev_script.py test_orchestrator_autonomous.py test_research_requests.py` — 71 passed, 1 upstream Starlette warning |
| Runtime harness | Real FastAPI `TestClient` GET list/detail and mutation refusal plus `api.main()` with mocked server boundary; `python -m rtb.api --help` exposes provider-free startup and no provider flags |
| Relevant regression | API, MCP, orchestrator, permissions, production-path, request, and dev-script selection — 866 passed, 4 gated tests deselected, 1 upstream Starlette warning |
| Lint/diff | Scoped Ruff clean; `git diff --check` clean |
| Rollback boundary | Revert API projection/startup, autonomous compatibility removal, request interpreter compatibility types, dev script, and their tests; MCP Unit 1, schema-36 rows, existing sanctioned API mutations, and capabilities remain unchanged |

## Phase 3: Monitoring UI, E2E, and Documentation

- [x] 3.1 RED: update `researchRequests.test.ts` and `ResearchRequestsPage.test.tsx` for closed lifecycle parsing, nullable attribution, no mutations, MCP guidance, refusal, causal refresh failure, wrong-candidate dossier, truthful export, ambiguity, and lineage.
- [x] 3.2 GREEN: make `api/researchRequests.ts` and `pages/ResearchRequestsPage.tsx` projection-only; preserve truthful async states and accessibility.
- [x] 3.3 REFACTOR: update Playwright fake-API coverage plus `README.md`, `CLAUDE.md`, `docs/{ARCHITECTURE,GUIA_DE_USO,ROADMAP}.md`; remove provider/browser-authoring claims, run Unit 3 harness, full backend/frontend regressions, Ruff, Pyright, build, and no-trade scan.

### Work Unit Evidence — Unit 3

| Evidence | Result |
|---|---|
| RED / focused tests | New projection-only client/page tests failed 7/12 before implementation, then `npm test -- researchRequests ResearchRequestsPage` passed 12/12 |
| Runtime harness | Playwright fake API served only GET projections; one MCP-created request changed from `REQUEST_VALIDATED` to `READY_FOR_AUTHORING`; 2/2 E2E tests and axe passed with zero browser mutations |
| Full regression | Backend 5715 passed, 9 gated deselected; frontend 384 passed across 38 files |
| Static/build/audit | Ruff, scoped Pyright, Oxlint, TypeScript/Vite build, `npm audit --audit-level=high`, provider/browser-authoring scans, and `git diff --check` passed |
| Rollback boundary | Revert frontend request client/page/navigation/style/tests, E2E fixture, public documentation, and OpenSpec context only; Units 1-2 backend/domain behavior and schema-36 data remain valid |
