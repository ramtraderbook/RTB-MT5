# Apply Progress: Complete Professional Approval Orchestration

**Change**: complete-professional-approval-orchestration
**Mode**: Standard (strict TDD disabled; mapped process threats used RED-first tests)
**Status**: PR 1b guided stored-profile selection complete; ready for independent verification/review.

## Completed Tasks

- [x] 1.1 Nine process/profile safety cases were introduced RED-first and are GREEN.
- [x] 1.2 Migration 037, the ownership-contained read-only profile probe, and doctor CLI are implemented.
- [x] 1.2a All 13 repository-wide regressions introduced by PR 1a are corrected without weakening the no-trade boundary.
- [x] 1.2b Doctor and campaign authority now require semantically valid provenance-bound schema-v2 Model-4 profiles; malformed history remains bound but cannot become decisive.
- [x] 1.3 API/React reject raw profile JSON, project provenance/blockers, and keep creation separate from activation.
- [x] 1.3a Legacy operator/research API harnesses now seed a READY schema-v2 Model-4 profile through `ExecutionProfileRepository` and select its immutable ID; the intentional raw-JSON rejection coverage remains unchanged.
- [x] 1.4 Campaign creation selects a compatible stored immutable profile; the user guide covers doctor declarations, confirmation, explicit binding, and MCP/TUI restart.

## RED / GREEN Evidence

| Task | RED | GREEN | Refactor / normalization |
|---|---|---|---|
| 1.1 | `pytest backend/tests/test_profile_capture.py -q` failed collection with `ModuleNotFoundError: rtb.tester.profile_probe`. | Focused profile/doctor suite: `10 passed in 1.53s`; expanded migration/operator suite: `55 passed in 5.10s`. | Ruff import normalization applied before final read-only checks; final Ruff and diff checks are clean. |
| 1.2 | The RED cases proved there was no capture boundary or doctor entrypoint. | Scratch migration 036→037 reports version 37, integrity `ok`, attestation `verified`, rowids `clean`; scratch doctor harness reports `ready: true`, schema 37. | Kept the operation boundary additive and below the 400-line review budget. |

## Work Unit Evidence

| Evidence | Result |
|---|---|
| Focused tests | `C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest backend/tests/test_profile_capture.py backend/tests/test_doctor.py backend/tests/test_storage_schema_migration_027.py backend/tests/test_storage_schema_migration_028.py backend/tests/test_professional_operator_flow.py -q` → `55 passed in 5.10s`. |
| Runtime harness | Scratch-only v36 database migrated with `python -m rtb.storage.migration_cli migrate --db <temp>` → version 37, integrity/attestation/rowids clean. `python -m rtb.doctor --json --registry config/terminals.yaml --database <temp>/scratch.db --pipeline <temp>/pipeline.yaml` → `ready: true`, zero blockers. No live `research.db` or credentials were read. |
| Structural safety | `pytest backend/tests/test_tester_structural_guard.py backend/tests/test_tester_write_containment_structural.py backend/tests/test_flow_staticcheck.py -q` → `344 passed in 2.82s`; foreign processes are inventory-only and never signalled. |
| Normalization / static checks | `python -m ruff check backend/src backend/tests` → clean; `git diff --check` → clean. |
| Rollback boundary | Revert migration 037 declaration, ownership-evidence accessor, `tester/profile_probe.py`, `doctor/`, the two focused tests, and schema-version assertion updates. Existing profile/binding rows and all prior behavior remain untouched. |

## Corrective Work Unit 1a-R Evidence

| Evidence | Result |
|---|---|
| Focused regressions | The exact 13 formerly failing test nodes now report `13 passed in 3.03s`. |
| Full backend regression | `python -m pytest -q` with bytecode and pytest cache disabled reports `5741 passed, 9 deselected in 226.76s`. The only warnings are the documented upstream Starlette/httpx and MLflow deprecations. |
| Static checks | Full Ruff reports `All checks passed!`; full Pyright reports `0 errors, 0 warnings, 0 informations`; `git diff --check` reports no whitespace errors (Git only reports the repository's expected LF-to-CRLF checkout notices). |
| Runtime harness | N/A: this corrective unit changes structural allowlists, migration inventory assertions, and SQLite insert guards only. It has no MT5/runtime process boundary, and the full scratch-database migration/attestation paths are covered by the green backend suite. No live database, terminal, credentials, or order capability was touched. |
| Rollback boundary | Revert only the 13 regression-test compatibility edits plus the migration-037 rowid/guard additions in `schema.py`; the underlying PR 1a profile capture implementation and all earlier migrations remain intact. |

## Independent Corrective Work Unit 1a-A Evidence

| Evidence | Result |
|---|---|
| RED tests | The initial authority scenarios reported `3 failed, 6 passed`: negative-deposit v2 input was persisted and its historical projection was `CURRENT`; the first Model-1 fixture also exposed that fresh v2 acceptance already rejects it. Reproducing Model-1 as a valid historical v2 row then reported `1 failed`, proving doctor incorrectly returned ready. |
| Focused tests | The corrected authority nodes report `9 passed in 1.62s`; the profile/doctor/operator regression set reports `67 passed in 6.95s`. Fresh negative-deposit input leaves `tester_execution_profiles` empty, while malformed historical bindings retain their profile ID and project `LEGACY`/`INCONCLUSIVE`. |
| Full backend regression | Canonical Python 3.14 environment with bytecode/cache disabled reports `5757 passed, 9 deselected in 244.33s`. Warnings are the documented upstream Starlette/httpx and MLflow deprecations. |
| Static checks | Full Ruff reports `All checks passed!`; full Pyright reports `0 errors, 0 warnings, 0 informations`; `git diff --check` reports no whitespace errors, only expected LF-to-CRLF checkout notices. |
| Runtime harness | N/A: this unit validates pure SQLite readiness and immutable profile authority only. It does not cross an MT5 process/runtime boundary and did not read a live database, terminal, credentials, or order capability. |
| Rollback boundary | Revert only the Model-4 doctor guard, lazy canonical v2 value hydration in `storage/campaigns.py`, the three focused regression scenarios, and this 1.2b evidence. Existing profile identities and campaign bindings remain intact. |

## Workload / PR Boundary

- Mode: stacked-to-main, auto-chain.
- Current work unit: PR 1b, guided selection/API/React/docs.
- Boundary: starts with doctor-produced immutable profiles; ends with read-only list/detail projections, stored-ID campaign binding, explicit activation, and updated operator guidance.
- Authored review delta: exactly 400 additions plus deletions, excluding already-reviewed SDD planning artifacts per the forecast convention.
- Independent 1.2b corrective delta: 71 authored changed lines (68 additions, 3 deletions), within the 400-line limit.
- PR 1b authored implementation/tests/docs delta: 396 additions plus deletions; SDD evidence artifacts are tracked separately.

## Work Unit 1b Evidence

| Evidence | Result |
|---|---|
| RED tests | Before production changes, `test_api_campaign_create.py` reported `16 failed, 43 passed`: stored IDs were rejected, profile projection routes were absent, and creation still required raw JSON. |
| Focused tests | Canonical Python: `pytest backend/tests/test_api_campaign_create.py -q` -> `58 passed`; focused React/API Vitest -> `36 passed` across 2 files. |
| Relevant regression | Campaign/API/read/operator/structural selection -> `146 passed`; this includes the sanctioned mutation-route guard, preserving exactly five POST actions. |
| Full frontend | Vitest `393 passed` across 38 files; Oxlint clean; TypeScript/Vite production build succeeded. |
| Runtime harness | `npm --prefix frontend run test:e2e -- professional-workflow.spec.ts` -> `2 passed` in Chromium against route-fulfilled fake API; no live MT5/database/order boundary. |
| Static checks | Full Ruff and `git diff --check` clean. Scoped changed API Pyright: `0 errors, 0 warnings, 0 informations`. Full Pyright reports the same environment baseline on both `origin/main` and this worktree: `1744 errors, 3 warnings`; no delta. |
| Rollback boundary | Revert the profile list/detail projection, stored-ID creation binding, React picker/tests, and guide edits. Doctor-created profiles and PR 1a storage remain intact. |

## Corrective Work Unit 1b-R Evidence

| Evidence | Result |
|---|---|
| RED regression | The first full backend run reported `26 failed, 5741 passed, 9 deselected`: 19 operator/research API failures were caused by legacy fixtures still sending removed raw `execution_profile` JSON; 7 unrelated process/subprocess failures came from an overlapping timed-out pytest process and did not reproduce after isolation. |
| Focused tests | `python -m pytest backend/tests/test_api_operator_workflow.py backend/tests/test_api_research_requests.py -q` -> `20 passed`; the relevant campaign/operator/research API set -> `81 passed`. |
| Full backend regression | Canonical Python with bytecode and pytest cache disabled -> `5767 passed, 9 deselected in 245.80s`. Only documented upstream Starlette/httpx and MLflow deprecation warnings remain. |
| Static checks | Full Ruff -> `All checks passed!`; scoped Pyright for the affected API harnesses -> `0 errors, 0 warnings, 0 informations`; `git diff --check` -> clean apart from expected LF-to-CRLF checkout notices. |
| Runtime harness | N/A: this correction changes only test fixture setup. TestClient covers the real FastAPI/SQLite integration boundary; no live MT5 process, database, credential, or order capability is involved. |
| Rollback boundary | Revert only `backend/tests/test_api_operator_workflow.py` and this 1.3a evidence. The production stored-profile selection behavior and its intentional raw-JSON rejection tests remain intact. |
| Incremental review delta | `55 additions, 4 deletions` in one test harness, below the 400-line budget. |

## Environment Note

The worktree-local `.venv` is a junction to the canonical project environment. Tests that deliberately compare the literal executable path against `os.path.realpath(sys.executable)` must be invoked through the canonical target path; the same expanded suite passes there. This is a harness-path identity issue, not a product failure.

## Remaining Tasks

- [ ] Phases 2–5 receipts/statistics, causality, WFO/coordinator, projection/proof/docs.
