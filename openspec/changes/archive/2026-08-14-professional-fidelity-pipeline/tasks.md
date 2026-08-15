# Tasks: Professional Fidelity Pipeline

## Review Workload Forecast

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: feature-branch-chain
400-line budget risk: High
Estimated changed lines: 3,000–5,000
Delivery strategy: auto-chain; six sequential feature-branch PRs.

### Suggested Work Units

| Unit | Goal/base | Focused tests | Runtime | Rollback |
|---|---|---|---|---|
| 1 | Profiles/schema; tracker | `pytest -q backend/tests/test_storage_schema.py backend/tests/test_tester_profile.py` | Scratch v30/v32 migration | Code/repos; retain migrations |
| 2 | Receipts/gates/manifest; PR1 | `pytest -q backend/tests/test_tester_backtest.py backend/tests/test_optimization_gate.py backend/tests/test_approval_gate.py` | Fake-MT5 approval | Gates; retain evidence |
| 3 | Causality/WFO; PR2 | `pytest -q backend/tests/test_causality.py backend/tests/test_walkforward_runner.py` | Fake anchored run | Modules; retain rows |
| 4 | Requests/API/jobs; PR3 | `pytest -q backend/tests/test_research_requests.py backend/tests/test_api_operator_workflow.py` | TestClient staged journey | Services; retain rows |
| 5 | Professional UI; PR4 | `cd frontend; npm test` | `npx playwright test` fake API | Frontend only |
| 6 | CI/types/telemetry; PR5 | `pytest -q backend/tests/test_tracking.py; cd frontend; npm run build` | Windows CI; MT5 opt-in | Config/telemetry |

## Phase 1: Profiles and Additive Storage

- [x] 1.1 RED: test drift, mutation, decisive Model 1, and v30/v32 migration in `test_tester_profile.py`/`test_storage_schema.py`.
- [x] 1.2 Create `tester/profile.py`; add migrations 33+ and repositories in `storage/schema.py`, `storage/campaigns.py`, and `storage/`.
- [x] 1.3 Bind profiles at campaign creation; project old approvals as `LEGACY`/`INCONCLUSIVE`.

### Phase 1 Work Unit Evidence

| Evidence | Result |
|---|---|
| RED | `pytest -q backend/tests/test_tester_profile.py` failed during collection because `CampaignExecutionProfileInput` did not exist. |
| Focused tests | `pytest -q backend/tests/test_storage_schema.py backend/tests/test_tester_profile.py` -> `17 passed in 1.51s`. |
| Schema regression | All `test_storage_schema*.py` plus `test_tester_profile.py` -> `620 passed in 27.80s`. |
| Runtime harness | Scratch in-memory migrations printed `scratch-v30->v33: PASS` and `scratch-v32->v33: PASS`; no live database was opened. |
| Safety regression | `test_storage_campaigns.py`, `test_storage_campaign_config_at_creation.py`, and `test_permissions.py` -> `196 passed in 7.32s`. |
| Lint | Ruff over every Slice 1 source and test path -> `All checks passed!`. |
| Rollback boundary | Revert `tester/profile.py`, migration 033, execution-profile repositories/exports, their tests, and this evidence section; retain migration 033 in any database that has already applied it. |

## Phase 2: Receipts, Trials, Promotion, Manifest

- [x] 2.1 RED: test mutated ticks, effective-config mismatch, missing report attestation, safe typed failure, incomplete/duplicate/non-finite trials, and missing freeze evidence.
- [x] 2.2 Update `tester/{backtest,config_gen,tickdata}.py` for Model 4 receipts and pre/consumed/post dataset proof.
- [x] 2.3 Persist trials/search cost; strengthen optimization/OOS/approval gates and `campaign/manifest.py` with pinned policy and lineage.
- [x] 2.4 Extend `tracking/` and API dossier projections without making tracking authoritative.

### Phase 2 Work Unit Evidence

| Evidence | Result |
|---|---|
| RED | `pytest -q backend/tests/test_professional_evidence.py backend/tests/test_professional_manifest.py` failed collection because the receipt, professional gate, and lineage contracts did not exist. |
| Focused tests | Receipt/trial/manifest/schema plus tester, optimization, approval, tracking, dossier, API, and safety tests -> `328 passed in 21.49s`. |
| Schema regression | `pytest -q backend/tests -k "storage_schema"` -> `611 passed, 5045 deselected in 30.65s`. |
| Relevant regression | Campaign/safety/evidence/API/tracking selection -> `363 passed in 25.46s`; earlier focused selection -> `219 passed in 18.05s`. |
| Runtime harness | Fake persistence/approval paths and FastAPI dossier reads are covered by the focused integration selection; real MT5 was not invoked because it is an opt-in external boundary. |
| Lint | `ruff check backend/src backend/tests` -> `All checks passed!`. |
| Full suite note | A full `pytest -q` attempt exceeded the 120-second command bound and was terminated without a result; all Slice 2 focused, schema, safety, API, tracking, and campaign regressions completed green. |
| Rollback boundary | Revert receipt/gate/evidence repositories, migration 034, manifest/tracking/dossier projections, tests, and this evidence section; retain migration 034 in databases where it has already been applied. No live database was opened. |

## Phase 3: Causality and Walk-Forward

- [x] 3.1 RED: test future reads, absent warm-up metadata, future-informed selection, anchored windows, and legacy stability exclusion.
- [x] 3.2 Create `causality/`; gate OOS before launch and persist typed reject/inconclusive evidence.
- [x] 3.3 Add rolling/anchored train-select-freeze-forward in `walkforward/`; relabel old folds `temporal_stability`.

### Phase 3 Work Unit Evidence

| Evidence | Result |
|---|---|
| RED | `pytest -q backend/tests/test_causality.py backend/tests/test_walkforward_runner.py` failed collection because `rtb.causality` and `rtb.walkforward.professional` did not exist. |
| Focused tests | `pytest -q backend/tests/test_causality.py backend/tests/test_walkforward_runner.py` -> `20 passed in 1.00s`. |
| Relevant regression | Causality/WFO, legacy folds/gate, campaign service/machine, approval/professional evidence/manifest, API projections, schema/migration 034, and tester-profile selection -> `346 passed, 1 upstream warning in 13.03s`. |
| Runtime harness | Injected fake anchored and rolling select/freeze/forward runs are covered by the focused suite; scratch in-memory `v34 -> v35` migration printed `scratch-v34->v35 causal/WFO migration: PASS`. No live database or MT5 terminal was opened. |
| Lint | `ruff check backend/src backend/tests` -> `All checks passed!`. |
| Rollback boundary | Revert `causality/`, `walkforward/professional.py`, migration 035, OOS/freeze preconditions, temporal-stability projection, their tests, and this evidence section; retain migration 035 in databases where it has already been applied. |

## Phase 4: Natural-Language Workflow

- [x] 4.1 RED: test ambiguity pause, provider equivalence, staged resume, audit-readonly refusal, duplicate admission, key/subject conflict, attribution, and invalid advance.
- [x] 4.2 Create `requests/` contracts/interpreter protocol/repository; preserve instruction hash, assumptions, ambiguities, mode, and checkpoints.
- [x] 4.3 Wire `orchestrator/autonomous.py`, jobs, API, and MCP guidance for automatic/staged idempotent progression.

### Phase 4 Work Unit Evidence

| Evidence | Result |
|---|---|
| RED | `pytest -q backend/tests/test_research_requests.py` failed collection with `ModuleNotFoundError: No module named 'rtb.requests'` before production code existed. |
| Focused tests | Request contracts/API/jobs/schema: `pytest -q backend/tests/test_research_requests.py backend/tests/test_api_research_requests.py backend/tests/test_api_operator_workflow.py backend/tests/test_storage_schema_migration_036.py` -> `28 passed, 1 upstream Starlette warning in 4.17s`. |
| Schema regression | `pytest -q backend/tests -k "storage_schema"` -> `617 passed, 5068 deselected, 1 upstream warning in 35.73s`. |
| API/MCP/safety regression | All `test_api*.py` plus `test_mcp_authoring.py` and `test_permissions.py` -> `405 passed, 1 upstream warning in 27.11s`. |
| Operator/autonomous regression | Recovery, professional operator flow, request/API workflow, and autonomous orchestration -> `90 passed, 1 upstream warning in 10.34s`. |
| Runtime harness | FastAPI `TestClient` staged journey proved create -> persisted `REQUEST_VALIDATED` -> one-step `READY_FOR_AUTHORING`, stable retry job attribution, key/subject conflict refusal, and guidance projection; included in the 28-test focused result. Scratch in-memory v35 -> v36 migration and attestation passed. No live database or MT5 terminal was opened. |
| Lint | `ruff check backend/src backend/tests` -> `All checks passed!`. |
| Rollback boundary | Revert `rtb.requests`, request API/orchestrator/MCP guidance, operator-job attribution columns, migration 036, schema expectation updates, and Phase 4 tests/evidence; retain migration 036 in any database where it has already applied. |

## Phase 5: Frontend and E2E

- [x] 5.1 RED: test route/form attribution, duplicate clicks, retries, invalid lifecycle, `BLOCKED`, typed errors, keyboard flow, and legacy dossier.
- [x] 5.2 Update `frontend/src/api/`, `AuditRunPage.tsx`, and costly actions with attribution, stable idempotency, and busy exclusion.
- [x] 5.3 Build workflow shell, summary/timeline, accessible landmarks; add Playwright/axe fake-API journey.

### Phase 5 Work Unit Evidence

| Evidence | Result |
|---|---|
| RED | Focused Vitest initially failed with 5 files red: missing research-request client/page, wrong AuditRun attribution/busy label, absent professional summary, and absent semantic shell landmarks. |
| Unit/regression | `npm test` -> `38 passed` files, `378 passed` tests in `52.49s`. |
| Lint | `npm run lint` -> Oxlint exit 0 with no findings. |
| Type/build | `npm run build` -> TypeScript and Vite exit 0; production assets emitted successfully. |
| Browser journey | `npm run test:e2e` -> `2 passed` Chromium Playwright tests in `3.1s`, covering staged create/resume, duplicate exclusion, axe, `BLOCKED`, and exact edited-candidate audit attribution against fake API routes. |
| Dependency setup | `npm install -D @playwright/test @axe-core/playwright` -> 128 packages audited, 0 vulnerabilities; `npx playwright install chromium` completed. |
| Safety/runtime | Tests use injected/fake HTTP responses only. No real MT5 terminal, capital, secrets, or live `research.db` was accessed. Browser/UI actions remain orchestration-only and do not mutate trades. |
| Rollback boundary | Revert Phase 5 frontend client/page/shell/styles, attribution and busy/idempotency changes, Playwright config/tests/dependencies, and this evidence section. Backend storage, evidence, jobs, and request APIs remain intact. |

## Phase 6: Reproducible Engineering Gates

- [x] 6.1 Add hashed Python lock and drift test; configure scoped Pyright in `pyproject.toml` without Ruff formatting.
- [x] 6.2 Create `telemetry/` structured secret-safe events and tests for typed refusal context.
- [x] 6.3 Add Windows CI for migrations, package install, Ruff, scoped typing, frontend gates, and isolated opt-in MT5.

### Phase 6 Work Unit Evidence

| Evidence | Result |
|---|---|
| RED | `pytest -q backend/tests/test_telemetry.py backend/tests/test_engineering_gates.py backend/tests/test_ci_migrations.py` failed collection with `ModuleNotFoundError: No module named 'rtb.telemetry'` before the telemetry and quality-gate implementation existed. |
| Lock/install/drift | Pinned `uv==0.12.5`; `uv lock --python 3.14` resolved 120 packages with artifact SHA-256 hashes; `uv sync --locked --all-extras` installed the exact environment; `uv lock --check` -> resolved 120 packages with no drift. |
| Focused tests | Telemetry/config/migration/operator recovery: `python -m pytest -q backend/tests/test_telemetry.py backend/tests/test_engineering_gates.py backend/tests/test_ci_migrations.py backend/tests/test_operator_job_recovery.py` -> `36 passed in 6.03s`. |
| Relevant regression | Telemetry/config/migrations plus operator recovery, autonomous/launcher/integration, tracking, and permissions -> `248 passed, 1271 upstream MLflow warnings in 21.06s`. Cumulative schema-test repairs discovered by the locked full gate -> `101 passed in 8.25s`. |
| Full backend regression | `uv run --locked --all-extras python -m pytest -q` -> `5689 passed, 9 real-terminal tests deselected, 1629 upstream warnings in 201.55s`. The first truthful locked run exposed eight stale cumulative assertions (schema 32 hard-codes, table inventory, WFO trigger identity); minimal test repairs preserved the assertions and the rerun passed. |
| Static gates | Full `ruff check backend/src backend/tests` -> `All checks passed!`; scoped `pyright --project pyproject.toml` -> `0 errors, 0 warnings, 0 informations`. No Ruff formatter was configured or run. |
| Package/runtime harness | Built `dist/rtb-0.1.0-py3-none-any.whl`, exported locked runtime requirements with hashes, installed them into a clean package venv with `--require-hashes`, installed the wheel `--no-deps`, and imported `rtb` from the wheel successfully. Scratch schema matrix `0/30/32 -> 36` passed integrity, migration attestation, and rowid audit in the focused tests. |
| Frontend/committed E2E | `npm test` -> `38 files / 378 tests passed`; `npm run lint` -> exit 0; `npm run build` -> TypeScript/Vite exit 0; `npm run test:e2e` -> `2 passed` Chromium fake-API journeys. |
| CI safety | Workflow YAML parsed successfully. Ordinary Windows CI uses Python 3.14, Node 24, pinned action SHAs, native lock drift, locked sync, backend/frontend/package/migration gates, and committed E2E. Real MT5 is a visibly skipped-by-default `workflow_dispatch` job restricted to `[self-hosted, Windows, rtb-mt5-demo]`, protected environment and serialized concurrency; its explicit marker overrides default deselection. It was not run locally. |
| Rollback boundary | Revert `uv.lock`, Phase 6 `pyproject.toml` tooling config, `.github/workflows/ci.yml`, `rtb.telemetry`, narrow orchestrator/job emissions, Phase 6 tests, cumulative stale-test repairs, and this evidence section. No schema, persisted evidence, live database, terminal configuration, credentials, or MT5 state changed. |
