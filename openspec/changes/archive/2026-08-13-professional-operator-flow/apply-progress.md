# Apply Progress: Professional Operator Flow

**Status:** Complete
**Applied:** 2026-08-13
**Delivery strategy:** stacked-to-main work units, implemented in one isolated worktree without commits during apply

## Work units

| Unit | Delivered behavior | Focused evidence |
|---|---|---|
| P0a | Campaign creation distinguishes file activation from the immutable open MCP session and gives the next action. | `frontend: npm test -- CampaignCreatePage` (included in final Vitest suite) |
| P0b | `scripts/dev.py` checks `npm.cmd` and `frontend/node_modules` before stopping any service. | `pytest -q backend/tests/test_dev_script.py` — 3 passed |
| P1a | Backend-derived campaign creation schema covers limits and all pinned robustness sections while campaign creation remains the validation authority. | `pytest -q backend/tests/test_api_campaign_create.py backend/tests/test_professional_operator_flow.py` — covered by final backend suite |
| P1b | Schema-driven guided controls, date inputs, immutable-axis preview, and explicit confirmation replace raw pinned JSON entry. | `frontend: npm test -- CampaignCreatePage CampaignGuidedConfig` — covered by final Vitest suite |
| P2 | Read-only MT5 inventory, readiness blockers, binding/state display, compatible terminal profiles, and server-composed orchestrator command. Detection never kills a discovered process. | `pytest -q backend/tests/test_api_operator_workflow.py backend/tests/test_professional_operator_flow.py` — 17 passed during focused apply |
| P3 | Atomic next-start campaign binding reuses `rtb.research_binding`; response explicitly states that an open MCP session is unchanged. | `test_bind_campaign_is_truthful_about_open_session` — passed |
| P4a | Additive schema 31 durable jobs, closed dispatch grammar, PID creation identity/fingerprint, terminal exclusivity, output capture, refusal mapping, and lost-process reconciliation. | `backend/tests/test_professional_operator_flow.py` — 11 passed |
| P4b | Sanctioned asynchronous drive mutation, mandatory pre-OOS confirmation, duplicate idempotence, startup reconciliation, and UI polling. | `test_drive_requires_oos_confirmation_and_is_idempotent` plus supervisor tests — passed |
| P5 | Approved-only confined export job, identical bundle reuse without writes, divergent conflict refusal, and copyable result path. | `pytest -q backend/tests/test_approved_export.py` — 38 passed during focused apply |
| P6 | Prerequisite checklist and three bounded idea recipes emit copyable briefs only; they create neither candidates nor MQL5 artifacts. | `test_authoring_guidance_has_bounded_recipes_and_no_writes` — passed |

## Final validation

- `python -m ruff check backend/src backend/tests scripts` — **All checks passed**.
- `python -m pytest -q` — **5563 passed, 9 deselected, 1596 warnings in 152.81s**.
- No-trade/process containment: `pytest -q backend/tests/test_permissions.py backend/tests/test_process_kill_isolation_guard.py backend/tests/test_tester_structural_guard.py backend/tests/test_tester_write_containment_structural.py` — **150 passed in 15.62s**.
- `frontend: npm test -- --run` — **35 files passed, 353 tests passed**.
- `frontend: npm run lint` — **Oxlint passed**.
- `frontend: npm run build` — **TypeScript and Vite passed; 55 modules transformed**.
- `git diff --check` — **passed** before final documentation update; generated documentation uses repository line endings.

The first complete-suite retry exposed an environment compatibility issue: the unconstrained `mcp>=1.28.1` dependency installed MCP 2.0, whose low-level server API is incompatible with RTB. The dependency is now bounded to `mcp>=1.28.1,<2`; validation above ran with MCP 1.28.1.

## Safety and rollback notes

- No order method, trading mutation, API-to-tester dependency, or kill-by-image behavior was added.
- Process discovery is report-only. The supervisor may act only on a PID it spawned and whose recorded creation identity still matches.
- Job commands are closed argument arrays and use `shell=False`; caller-controlled paths and extra flags are rejected.
- OOS confirmation remains mandatory before a drive can cross the irreversible boundary.
- Campaign robustness pins remain write-once and backend validated.
- Migration 31 is additive and its rollback is operationally inert: older code may ignore the new table; no downgrade or destructive migration is performed.

## Deferred runtime validation

The nine deselected tests require real MT5/runtime resources and remain explicitly deferred to the repository's gated real-terminal validation environment. No real terminal was started, stopped, or killed during apply.

## Remaining failures

None in the executable offline validation surface.

## Verification remediation — 2026-08-13

| Finding | Correction | Focused evidence | Rollback boundary |
|---|---|---|---|
| Collection descriptors were omitted and collection parents used JSON textareas. | The wizard now renders repeatable rows from each backend `parent[]` child descriptor, including backend-owned defaults and typed scalar controls. No collection JSON parser or textarea remains. | `frontend: npm test -- --run src/components/CampaignGuidedConfig.test.tsx src/pages/CampaignCreatePage.test.tsx` — **2 files, 14 tests passed**. Runtime harness: add sensitivity and optimization rows through rendered controls and assert emitted objects. | `CampaignGuidedConfig.tsx` and its test only. |
| Unknown persisted job state lacked runtime API coverage. | The job projection validates the closed kind/state domain and returns a fail-closed HTTP 500 for an invalid record. | Included in `python -m pytest -q backend/tests/test_api_operator_workflow.py backend/tests/test_professional_operator_flow.py` — **20 passed in 3.47s**. Runtime harness bypasses the SQLite CHECK to simulate a future/corrupt state and calls `GET /operator-jobs/{id}`. | `_job` projection and API integration test. |
| Missing authoring prerequisites were only implied. | Runtime API coverage now asserts that the unrestartable open-session prerequisite appears incomplete. | Same focused backend command — **20 passed**. | Authoring API test assertion only. |
| Relative server settings produced arguments rejected by the absolute-path grammar. | DB, registry, terminal directory, and job launch paths are resolved by the server before persistence and launch; caller-controlled profile containment remains unchanged. | Same focused backend command — **20 passed**. Runtime harness starts the API with documented relative settings and asserts every closed path argument is absolute. | `api/routes/jobs.py`, `api/routes/workflow.py`, and integration test. |
| A crash before `mark_running` could leave a queued row blocking the active-job unique index forever. | Startup reconciliation marks inherited queued work `lost`, releases the index, and never performs process lookup or signalling for that row. | Same focused backend command — **20 passed**. Runtime harness persists queued work, reconciles after simulated restart, verifies `lost`, creates replacement work, and asserts zero process lookups. | `storage/operator_jobs.py`, `operator_jobs/supervisor.py`, and focused test. |

Post-remediation static validation:

- `python -m ruff check backend/src backend/tests scripts` — **All checks passed**.
- `frontend: npm run lint` — **Oxlint passed**.
- `frontend: npm run build` — **TypeScript/Vite passed; 55 modules transformed**.
- `git diff --check` — run after persistence; expected clean.

### Frontend API client fail-closed proof

The existing closed `JOB_STATES` parser needed no production change. A new runtime Vitest injects a successful HTTP response carrying the unsupported state `paused` through `getOperatorJob` and proves it becomes `{ kind: "backendError", status: 0, message: "Invalid response body" }` before any UI can consume it.

- Focused: `npm test -- --run src/api/workflow.test.ts` — **1 file, 1 test passed**.
- Complete frontend: `npm test -- --run` — **36 files, 355 tests passed**.
- `npm run lint` — **Oxlint passed**.
- `npm run build` — **TypeScript/Vite passed; 55 modules transformed**.
- Rollback boundary: `frontend/src/api/workflow.test.ts` only; production parser unchanged.
