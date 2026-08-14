# Tasks: Operator Job Ownership and Recovery

## Review Workload Forecast

| Field | Value |
|---|---|
| Estimated changed lines | 1,300-1,700 |
| 400-line budget risk | High |
| Chained PRs recommended | Yes |
| Suggested split | Storage -> ownership -> integration/UI |
| Delivery strategy | exception-ok |
| Chain strategy | size-exception |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: size-exception
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|---|---|---|---|---|---|
| 1 | v32 storage/recovery | PR 1 | `pytest -q backend/tests/test_storage_* backend/tests/test_operator_job_recovery.py` | `python -m rtb.api --recover-operator-jobs --db <fixture>` | storage/recovery |
| 2 | Win32 ownership | PR 2 | `pytest -q backend/tests/test_owned_process.py backend/tests/test_professional_operator_flow.py` | fake adapter; MT5 gated | adapter/supervisor |
| 3 | API/UI/guards | PR 3 | `pytest -q backend/tests/test_api_operator_workflow.py && npm test` | API + React | routes/UI/docs |

## Phase 1: Preserve Baseline and Add RED Proofs

- [x] 1.1 Preserve the staged delta as the baseline; never reset or discard it.
- [x] 1.2 Add RED `test_owned_process.py` cases for closed argv, suspend->assign->persist->resume, fast exit, collision, setup failure, pipes, shutdown, and handle closure.
- [x] 1.3 Add RED storage tests for conflicted v31 preservation, owner tagging, concurrent insert/update overlap refusal, and inherited queued->running->terminal transitions.
- [x] 1.4 Add RED recovery tests for dead proof and queued/live/foreign/ambiguous/not-offline atomic refusal, unchanged evidence, and zero signals.
- [x] 1.5 Extend API/structural RED tests for fast exit, restart, shutdown, OOS, five roots, no trade/image/PID kill, and closed grammar.

## Phase 2: Storage and Offline Recovery

- [x] 2.1 Add Windows-only `pywin32` to `pyproject.toml`; update OpenSpec config to SQLite v32 and measured baselines.
- [x] 2.2 Replace migration 032 unique scopes in `storage/schema.py` with owner columns, legacy tagging, and overlap-tolerant `BEFORE INSERT/UPDATE` triggers.
- [x] 2.3 Extend the operator-job repository/exports/errors for owner identity, transactional admission, terminal CAS, and evidence-preserving recovery.
- [x] 2.4 Create `operator_jobs/recovery.py` with file-identity DB mutex, read-only pre-migration preflight, reboot-boundary/command/terminal proof, and atomic blockers.
- [x] 2.5 Wire mutually exclusive `rtb.api --recover-operator-jobs` in `api/__main__.py` without adding a composition root.

## Phase 3: Owned Execution and Integration

- [x] 3.1 Rewrite `owned_process.py` behind injectable pywin32: named kill-on-close Job, redirected suspended child, assign, metadata, resume, tree wait/terminate, cleanup.
- [x] 3.2 Refactor `operator_jobs/supervisor.py` to register owners, persist running before resume, derive fast-exit results from handles, reconcile restart absence to lost, and close owned Jobs on shutdown.
- [x] 3.3 Wire API lifespan/routes to mutex and supervisor shutdown; preserve drive/export validation, idempotency, and refusal mapping.
- [x] 3.4 Reconcile the staged React/API follow-ups: top-level symbol/timeframe, immutable preview invalidation, visible errors, bounded polling/retry, refresh, and APPROVED export behavior.

## Phase 4: Verification and Documentation

- [x] 4.1 Run focused RED->GREEN suites, Ruff, all backend tests, frontend Vitest/Oxlint/typecheck/build, and structural guards.
- [x] 4.2 Document offline proof, v31-backup rollback, next-session binding/OOS warnings, and no-kill invariants.
- [x] 4.3 Record exact SDD verification evidence; confirm reviewed scope and that real-terminal tests remain gated.
