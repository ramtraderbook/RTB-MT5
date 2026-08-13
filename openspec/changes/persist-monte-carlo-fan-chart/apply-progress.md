# Apply Progress: Persist Monte Carlo Fan-Chart Evidence

## Completed Tasks

- [x] 1.1 RED coverage for deterministic output, aggregate compatibility, percentile/rank/dropout semantics, bounds, validation, and single-matrix usage.
- [x] 1.2 Frozen V1 artifact and companion engine API implemented without changing aggregate bytes.
- [x] 1.3 Canonical artifact/input serialization and V1 limits centralized and tested.
- [x] 2.1 Migration, trigger, legacy, mismatch, retry, and rollback tests added RED-first.
- [x] 2.2 Additive migration 030 and bounded/hash-validating artifact repository implemented.
- [x] 2.3 Driver generation, exact out-of-transaction rerun validation, and atomic result → artifact → transition ordering implemented.
- [x] 3.1 Candidate-bound TestClient coverage for available, legacy, malformed, unsupported, hash-mismatch, 404, SELECT-only, and no-engine states.
- [x] 3.2 Typed read model/projection and candidate visualization endpoint implemented without repair or derivation.
- [x] 4.1 Strict contract/guard and UI/page tests cover finite, aligned, bounded, typed-state, disclosure, responsive SVG, provenance, and textual-table behavior.
- [x] 4.2 Candidate-specific fetch/hook and accessible persisted fan chart integrated while retaining the aggregate drawdown ladder.

## RED / GREEN Evidence

| Cycle | Command | Exact result |
|---|---|---|
| RED | `python -m pytest backend/tests/test_robustness_visualization.py -q` | Exit 2; collection failed because `MAX_VISUALIZATION_STEPS` / visualization model did not exist. |
| GREEN | `python -m pytest backend/tests/test_robustness_visualization.py backend/tests/test_robustness_engine.py backend/tests/test_robustness_golden.py -q` | Exit 0; 77 passed in 1.05s. |
| REFACTOR | `python -m ruff check backend/src/rtb/robustness/__init__.py backend/src/rtb/robustness/models.py backend/src/rtb/robustness/engine.py backend/tests/test_robustness_visualization.py` | Exit 0; all checks passed. |
| Phase 2 RED | `python -m pytest backend/tests/test_monte_carlo_visualization_persistence.py -q` | Exit 2; collection failed because the artifact repository did not exist. |
| Phase 2 GREEN | `python -m pytest backend/tests/test_monte_carlo_visualization_persistence.py backend/tests/test_montecarlo_gate.py backend/tests/test_orchestrator_driver.py -q` | Exit 0; 125 passed in 5.53s. |
| Migration regression | PowerShell-expanded `test_storage_schema_migration_*.py` plus `test_storage_migration_cli.py` | Exit 0; 613 passed in 27.02s. |
| Phase 2 Ruff | `python -m ruff check` over every modified Python path | Exit 0; all checks passed. |
| Phase 3 RED | `python -m pytest backend/tests/test_api_monte_carlo_visualization.py -q` | Exit 1; 6 route cases returned 404 before the endpoint existed. |
| Phase 3 GREEN | `python -m pytest backend/tests/test_api_monte_carlo_visualization.py backend/tests/test_api_read.py backend/tests/test_api_projections.py -q` | Exit 0; 55 passed in 4.21s. |
| Phase 3 Ruff | `python -m ruff check backend/src/rtb/api/{models,projections}.py backend/src/rtb/api/routes/campaigns.py backend/src/rtb/storage/campaigns.py backend/tests/test_api_monte_carlo_visualization.py` | Exit 0; all checks passed. |
| Phase 4 RED | Focused Vitest files were authored first; initial command exited 1 because `node_modules` was absent and `vitest` was not recognized. | Runner setup blocked behavioral RED; `npm ci` restored the lockfile-pinned toolchain without source changes. |
| Phase 4 GREEN | `npm test -- --run src/components/MonteCarloFanChart.test.tsx src/components/EvaluationDossier.test.tsx src/pages/CandidateDetailPage.test.tsx src/api/candidates.test.ts src/api/guards.test.ts` | Exit 0; 5 files and 58 tests passed in 4.26s. |
| Phase 4 lint/build | `npm run lint` then `npm run build` | Exit 0; oxlint clean; TypeScript/Vite built 53 modules in 129ms. |

## Work Unit Evidence

| Evidence | Result |
|---|---|
| Focused tests | 77 passed, including existing aggregate/golden compatibility tests. |
| Runtime harness | N/A — Phase 1 is a pure seeded computation boundary with no persistence, API, UI, or live MT5 integration. |
| Rollback boundary | Revert robustness model/engine/public exports and `test_robustness_visualization.py`; no later persistence/API/UI behavior is present. |
| Phase 2 focused tests | 125 gate/driver/persistence tests and 613 migration regressions passed. |
| Phase 2 runtime harness | SQLite in-memory migration 029→030, gate transaction failure injection, rollback, and retry all exercised; live MT5 is N/A. |
| Phase 2 rollback boundary | Revert migration 030 declaration, artifact repository, gate/driver wiring, and Phase 2 tests; Phase 1 domain artifact remains independently usable. |
| Phase 3 focused tests | 55 endpoint and API regression tests passed. |
| Phase 3 runtime harness | FastAPI TestClient over file SQLite; trace callback proved every executed statement was SELECT and an engine monkeypatch proved no recomputation. |
| Phase 3 rollback boundary | Revert visualization response/projection/route and `test_api_monte_carlo_visualization.py`; persisted Phase 2 evidence remains inert. |
| Phase 4 focused tests | 58 client, guard, dossier, and page tests passed. |
| Phase 4 runtime harness | Vitest/jsdom exercised fetch, typed hook states, accessible SVG/table rendering, and legacy fallback; live browser and MT5 are N/A. |
| Phase 4 rollback boundary | Revert the visualization TS contract/guard/fetch/hook, `MonteCarloFanChart` and tests, and dossier integration; Phase 3 endpoint and the existing aggregate ladder remain usable. |

## Remaining

Tasks 5.1–5.2 remain pending and were not touched in this work unit.
