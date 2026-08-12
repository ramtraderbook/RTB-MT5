# Tasks: Complete P3 Product Observability

## Review Workload Forecast

| Field | Value |
|---|---|
| Estimated authored changed lines | 1,200-1,700 |
| Delivery strategy | auto-chain |
| Chain strategy | feature-branch-chain |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: feature-branch-chain
400-line budget risk: High

### Suggested Work Units

| Unit | Goal / commit | Base | Focused test | Runtime harness | Rollback boundary |
|---|---|---|---|---|---|
| 1 | Autonomous loop; `feat(orchestrator): run designs through evaluation` | PR1 -> tracker | `pytest -q backend/tests -k "orchestrator_autonomous or orchestrator_launcher or orchestrator_integration"` | Gated `test_orchestrator_live_e2e.py` on approved research; N/A if unavailable, never audit/real | Revert service/claim/tests; driver/data unchanged |
| 2 | Search-cost contract; `feat(reporting): expose search cost in report indexes` | PR2 -> PR1 | `pytest -q backend/tests -k "report_metrics_sidecar or reporting_index_stages or api_reports"` | TestClient + temporary report tree | Revert additive sidecar/parser/API fields; legacy remains valid |
| 3 | Aggregate UI; `feat(frontend): render indexed search cost evidence` | PR3 -> PR2 | `cd frontend; npm test -- report/index/page.test.js src/api` | N/A: static DOM is covered by Vitest/jsdom | Revert frontend contract/renderer/tests |

## Phase 1: Autonomous Work Unit

- [x] 1.1 Add outcome/request/dependency/conflict contracts in `orchestrator/{models,errors,autonomous,handoff}.py`; preserve provider injection and no-trading imports.
- [x] 1.2 Add claim containment/contention/crash-release and lifecycle/race tests in `test_orchestrator_autonomous.py` before wiring.
- [x] 1.3 Extract preparation into `orchestrator/service.py`; reuse from `__main__.py` without changing refusal ordering, staging, cleanup, JSON, or exits.
- [x] 1.4 Compose registration, generation, failure recording, `freeze_and_mint()`, resume, claim, and candidate-only driver call.
- [x] 1.5 Run Unit 1 tests, no-trading source scan, and gated harness or record justified N/A.

## Phase 2: Reporting/API Work Unit

- [x] 2.1 Compute one `SearchCostReport` in `reporting/sink.py`; stamp `search_cost` without changing `METRIC_FIELDS` or provenance.
- [x] 2.2 Add typed fail-soft parsing in `reports_root.py`; test invalid/non-finite fields, shapes, JSON/UTF-8, and legacy survival.
- [x] 2.3 Propagate one nested contract through `reporting/index_page.py` and `api/{models.py,routes/reports.py}`; prove snapshot/API parity.
- [x] 2.4 Independently calculate the fixed-series Deflated Sharpe/trial result; match report, sidecar, snapshot, and API.
- [x] 2.5 Run Unit 2 focused tests and TestClient temporary-tree harness.

## Phase 3: Frontend Work Unit

- [x] 3.1 Extend `frontend/src/api/{types,guards}.ts` and tests for the nullable typed search-cost object.
- [x] 3.2 Render count, paired confidences, and caveat in `frontend/report/index/page.js`; suppress partial pairs and separate profit-factor summary.
- [x] 3.3 Run Unit 3 tests and complete `cd frontend; npm test`.

## Phase 4: Apply Validation

- [x] 4.1 Run focused backend tests, independent metric proof, `./.venv/Scripts/python.exe -m pytest -q`, and `./.venv/Scripts/python.exe -m ruff check backend/src backend/tests`; no type-checker/formatter is configured.

## Delivery Closure Plan

These post-apply lifecycle operations are owned by the parent orchestrator and archive report. They are deliberately not implementation-task checkboxes and remain pending until executed.

4.2 Complete `sdd-verify`; freeze the tree and run Judgment Day with two blind judges, maximum two fix/re-judgment rounds.

4.3 Validate one receipt at post-apply, pre-commit, pre-push, pre-pr, and release; stage paths individually without mutation.

4.4 Commit units with tests, push the chain, archive SDD, review its distinct target, and commit intentionally.

4.5 Merge tracker to main, push/verify remote, remove worktree/branches with `-d`, and prune worktrees/origin.
