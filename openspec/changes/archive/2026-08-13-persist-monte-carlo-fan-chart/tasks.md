# Tasks: Persist Monte Carlo Fan-Chart Evidence

## Review Workload Forecast

| Field | Value |
|---|---|
| Estimated changed lines | 1,200–1,700 authored |
| 400-line budget risk | High |
| Chained PRs recommended | Yes |
| Suggested split | Domain → persistence → API → UI → closure |
| Delivery strategy | auto-chain |
| Chain strategy | feature-branch-chain |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: feature-branch-chain
400-line budget risk: High

### Suggested Work Units

| Unit | Goal / PR base | Focused test | Runtime | Rollback |
|---|---|---|---|---|
| 1 | Domain/engine; PR 1→tracker | `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_robustness_monte_carlo.py` | N/A: pure seeded computation | Revert robustness code/tests |
| 2 | Persistence/gate; PR 2→PR 1 | `./.venv/Scripts/python.exe -m pytest -q backend/tests -k "migration_030 or monte_carlo_gate or visualization_artifact"` | SQLite gate; real MT5 N/A: persisted OOS evidence, unchanged harness | Revert migration/repository/gate/driver/tests; retain inert table |
| 3 | SELECT API; PR 3→PR 2 | `./.venv/Scripts/python.exe -m pytest -q backend/tests -k "api and monte_carlo_visualization"` | FastAPI `TestClient` | Revert API/read tests |
| 4 | Client/UI; PR 4→PR 3 | `cd frontend && npm test -- --run src/api/candidates.test.ts src/components/MonteCarloFanChart.test.tsx src/pages/CandidateDetailPage.test.tsx` | Vitest/jsdom API-hook states; real MT5 N/A | Revert client/chart/dossier/tests |
| 5 | Closure; PR 5→PR 4 | `./.venv/Scripts/python.exe -m pytest -q && cd frontend && npm test -- --run` | API/UI regression; real MT5 N/A | Revert docs/evidence |

## Phase 1: Domain Model and Engine TDD

- [x] 1.1 RED: test byte identity, unchanged aggregates, percentile oracle, rank/tie selection, flat dropout, bounds, non-finite rejection, and matrix usage.
- [x] 1.2 GREEN: add frozen `MonteCarloVisualizationV1` and `run_monte_carlo_with_visualization()` in `backend/src/rtb/robustness/{models,engine}.py`; retain aggregate compatibility.
- [x] 1.3 REFACTOR: centralize canonical JSON/input hashes and prove limits (4,096 steps, 25 paths, 135,168 points, 2 MiB).

## Phase 2: Migration and Repository Atomicity

- [x] 2.1 RED: test 029→030, legacy absence, SHA/version mismatch, triggers, retry, and rollback leaving neither verdict nor artifact.
- [x] 2.2 GREEN: add migration 030 and artifact record/repository methods in `backend/src/rtb/storage/{schema,campaigns}.py`.
- [x] 2.3 GREEN: wire `orchestrator/driver.py`; add exact pre-transaction rerun validation and atomic gate insert ordering.

## Phase 3: API and Projection

- [x] 3.1 RED: test public-candidate binding, verbatim supported payload, SELECT-only/no-engine behavior, and typed legacy/malformed/unsupported/hash-mismatch outcomes.
- [x] 3.2 GREEN: implement API models, projection, repository read, and `GET /candidates/{candidate_id}/monte-carlo-visualization` without repair or derivation.

## Phase 4: Typed Client and UI

- [x] 4.1 RED: test version/finite/aligned/bounded guards; UI states, responsive SVG, units/provenance, disclosure, and accessible table.
- [x] 4.2 GREEN: add typed API contract/guard/fetch/hook and `MonteCarloFanChart.tsx`; wire `EvaluationDossier.tsx` while preserving aggregate fallback.

## Phase 5: Regression, Documentation, Archive Preparation

- [x] 5.1 Run full pytest/Ruff/Vitest/lint/build/diff checks; independently recalculate fixed-seed evidence and record hashes/counts.
- [x] 5.2 Update architecture/roadmap/API documentation, tasks/apply-progress, rollback notes, and archive-ready evidence without claiming legacy backfill or live MT5 coverage.
