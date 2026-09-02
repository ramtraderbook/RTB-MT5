# Apply Progress: One-Session Research Flow

## Cumulative history retained from prior apply records

- Work Unit 1 is complete: profile selection and profile-bound creation, required explicit screening/fidelity coupling, instant-accurate past-only OOS validation, unchanged HTTP defaults, and focused API/MCP coverage.
- Work Unit 2 is complete: immutable live-session carriers, atomic persistence-before-publication binding, resolver-based current-session dispatch, and real-server A-to-B, stale-design, rollback, and concurrency proofs.
- Work Unit 3 authorization implementation is complete for the scope previously checked: authoritative candidate-state classification, required canonical OOS-confirmation argv/input threading, backend pre-Model4 protection, research capability registration, and normative drive description; no audit or trade surface changed.
- Work Unit 4 is complete: shared durable HTTP/MCP admission with fail-closed read-only terminal inventory, single-SELECT MCP progress projection, unconditional default index URL, and isolated admission/replay/authorizer proofs.
- Prior records used only temporary stores, fake launchers/inventories and focused tests; they created no runtime database/process/terminal/backtest, commit, push, or PR.


## Slice 5 complete projection and decision proofs

- **Status:** complete for Work Unit 5. The research review remains a persisted projection and MCP adds only the unconditional top-level report-index URL without mutating the shared CLI document. The decision handler remains repository-only, requires a named HUMAN actor and `continue`/`reject`, and refuses all later sequential calls. No runtime database, terminal, MT5 connection, measurement, reconciliation, dispatch, orchestrator/tester/API/MCP process, backtest, commit, push, or PR was used.
- **Structured status consumed/produced:** manual shape-compatible authoritative OpenSpec status: `schemaName: spec-driven`; `changeName: one-session-research-flow`; `artifactStore: both`; `planningHome.root: C:/Users/Administrator/Desktop/RTB-MT5/openspec`; `changeRoot: openspec/changes/one-session-research-flow`; proposal, spec (`specs/one-session-research-flow/spec.md`), design, tasks, and prior apply-progress were read; `applyState: ready`; `dependencies.apply: ready`; `actionContext.mode: repo-local`; delegated roots were Work Unit 5 production/tests/OpenSpec. Warning: parent did not supply native status JSON, and the locally available status invocation rejected its change argument, so status was reconstructed from authoritative files.
- **Workload / PR boundary:** `slice-5-complete-projection-proofs`; parent explicitly authorized `exception-ok`, with a 2,200-line maximum and 615 carried lines. This unit added one focused regression assertion and a non-mutating MCP payload copy; no commit or PR was created.

### Completed tasks and persisted checkbox evidence

All nine Work Unit 5 implementation rows are now `[x]` in `tasks.md`, including exact CLI/MCP review equality, truthful unavailable-evidence/read-only behavior, immutable actor-bound decisions, singular report-base authority, shared helper extraction, research-only handlers, behavioral triangulation, description compatibility, and refactoring. The persisted task artifact was re-read after its update; the remaining unchecked implementation rows are only the three mandatory final-acceptance rows and six final-gate rows.

### TDD Cycle Evidence

| Task | Test file | Layer | Safety net | RED | GREEN | TRIANGULATE | REFACTOR |
|---|---|---|---|---|---|---|---|
| Additive review document | `backend/tests/test_one_session_research_flow.py` | MCP adapter | 284 focused tests passed | The new assertion failed because MCP appended `report_index_url` to the shared CLI document | The handler now copies the top-level document before adding the MCP-only URL | Existing CLI fixture verifies exact persisted document/file+HTTP links; adapter verifies only the added URL and no file-index object | Payload construction is a shallow copy; nested persisted links remain verbatim |
| Actor-bound immutable decision | `backend/tests/test_one_session_research_flow.py`, `backend/tests/test_orchestrator_driver.py` | MCP/storage integration | Same focused safety net | Existing task evidence covered absent tool behavior before the handler was introduced | Empty/missing actor and invalid enum refuse before repository recording; first write succeeds | Identical/conflicting sequential calls refuse; existing isolated two-connection race proof converges identical concurrent records to one row | Handler remains repository-only and starts no job or driver |

### Files changed

- `backend/src/rtb/mcp/research_workflow.py`
- `backend/tests/test_one_session_research_flow.py`
- `openspec/changes/one-session-research-flow/tasks.md`
- `openspec/changes/one-session-research-flow/apply-progress.md`

### Verification evidence

- Safety net: `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_one_session_research_flow.py backend/tests/test_orchestrator_screening_cli.py backend/tests/test_mcp_server.py backend/tests/test_mcp_launcher.py backend/tests/test_api_operator_workflow.py backend/tests/test_orchestrator_driver.py` — `284 passed, 1 deselected`.
- RED: `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_one_session_research_flow.py -k screening_review_is_an_additive` — failed because the MCP handler mutated the shared CLI document by adding `report_index_url`.
- GREEN: the same focused RED command — `1 passed, 23 deselected`.
- Focused screening/report/MCP/CLI/storage/permissions suite: `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_one_session_research_flow.py backend/tests/test_orchestrator_screening_cli.py backend/tests/test_orchestrator_driver.py backend/tests/test_reports_root_naming.py backend/tests/test_mcp_server.py backend/tests/test_mcp_launcher.py backend/tests/test_mcp_authoring.py backend/tests/test_mcp_verification.py backend/tests/test_mcp_requests.py backend/tests/test_mcp_active_binding.py backend/tests/test_api_operator_workflow.py backend/tests/test_storage_schema_migration_060.py backend/tests/test_permissions.py` — `578 passed, 1 deselected` (one upstream FastAPI/Starlette deprecation warning).
- Focused Ruff on all Work Unit 5 and related screening/report/MCP/CLI/storage/permissions test paths — passed.
- `git diff --check` — passed; Git emitted only pre-existing LF-to-CRLF informational warnings for unrelated already-modified files.

### Deviations and remaining tasks

- No design deviation: copying the MCP envelope protects the verbatim CLI document while retaining the single additive top-level field.
- Work Unit 5 has no unchecked implementation row. The exact remaining unchecked rows are the three mandatory final implementation acceptance rows and six final-gate rows in `tasks.md`; they are assigned to the next work unit and were not run or marked here.

## Final one-session production acceptance

- **Status:** completed the three mandatory final-acceptance implementation rows. The persisted tasks artifact was updated immediately and re-read; all three rows are visibly `[x]`.
- **Structured status consumed/produced:** authoritative OpenSpec manual status, because no native status JSON was supplied: `schemaName: spec-driven`, `changeName: one-session-research-flow`, `artifactStore: both`, `changeRoot: openspec/changes/one-session-research-flow`, proposal/spec/design/tasks/apply-progress present, `applyState: ready` before this slice, `actionContext.mode: repo-local`, `allowedEditRoots: backend/tests, narrow production defects, tasks/progress`. Warning: the broader workspace contains pre-existing in-flight source and test changes outside this work unit.
- **Workload / PR boundary:** `one-session-production-acceptance`; parent approved `exception-ok`. This slice adds 128 test lines plus a narrow timestamp canonicalization repair, which cannot be reduced without losing the two decision branches or exhaustive dispatch proof. No commit or PR was created.

### Completed acceptance evidence

- Added a parameterized real-`RtbMcpServer` acceptance test using isolated SQLite, files, fixed clocks, fake MT5/tester/process boundaries, and no runtime process or backtest.
- The single server dispatches profile discovery, explicit opted-in funnel creation, bind, request/prior-attempt/authoring/compile/static/smoke/semantic/mint, durable drive, SELECT-only progress, review, decision, every read tool, and declaration-only tools; it ends with `set(results) == server.tool_names`.
- Before decision, it asserts persisted in-sample, selected optimization, sensitivity, classic walk-forward, and Monte Carlo evidence, with zero decisive revalidation, final-OOS owner/binding/dispatch/result, out-of-sample backtest, and calibration rows.
- Both `continue` and `reject` branches prove decision writes do not change job or decisive counts; continue remains at the pause without another drive, while reject's later drive remains rejected with decisive work absent.
- Narrow production repair: MCP screening decisions now normalize an injected UTC `+00:00` timestamp to the storage-required canonical `Z` spelling before the immutable repository write.

### Files changed

- `backend/tests/test_production_path_integration.py`
- `backend/src/rtb/mcp/research_workflow.py`
- `openspec/changes/one-session-research-flow/tasks.md`
- `openspec/changes/one-session-research-flow/apply-progress.md`

### Verification evidence

- `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_production_path_integration.py -k one_session_screening_acceptance` — `2 passed, 20 deselected`.
- `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_one_session_research_flow.py` — `24 passed`.
- `./.venv/Scripts/python.exe -m ruff check backend/src/rtb/mcp/research_workflow.py backend/tests/test_production_path_integration.py backend/tests/test_one_session_research_flow.py` — passed.
- `git diff --check` — passed (only pre-existing LF/CRLF informational warnings for unrelated files).
- Broader `backend/tests/test_production_path_integration.py` was attempted and has three pre-existing failures in legacy tests that omit now-required `--oos-spend-confirmed` and an older exhaustive tool list that does not include the new workflow tools; no bypass or unrelated repair was made.

### Remaining tasks

Exact unchecked implementation rows remain only the six final gates in `tasks.md`; full repository/frontend gates were intentionally not run in this assigned work unit.

## Gatekeeper correction: production-path regressions resolved

- **Status:** completed the bounded gatekeeper correction under the existing `one-session-production-acceptance` authority token. The three mandatory acceptance rows remain visibly `[x]` because all required correction gates are green.
- **Correction:** made the integration fixture's orchestrator-argv factory require an explicit `oos_spend_confirmed` argument and emit the canonical flag/value pair, then supplied it at every production-path construction site. The exhaustive reachability sweep now iterates `server.tool_names`, dispatches every registered name, preserves explicit declaration-only `not_implemented` assertions, and retains exact `set(results) == server.tool_names` equality.
- **Isolation:** all runs used temporary SQLite stores and existing fakes/monkeypatches; no runtime database, terminal, MT5 control, production process, or live backtest was used.

### Verification evidence

- `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_production_path_integration.py` — `21 passed, 1 deselected` (one upstream Starlette/httpx deprecation warning).
- `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_one_session_research_flow.py backend/tests/test_permissions.py` — `132 passed`.
- `./.venv/Scripts/python.exe -m ruff check backend/src backend/tests` — passed.
- `git diff --check` — passed; Git emitted only LF-to-CRLF informational warnings for pre-existing modified files.

### Workload / remaining tasks

- **PR boundary:** bounded gatekeeper correction within the accepted `exception-ok` one-session-production-acceptance work unit; no commit, push, or PR was created.
- The three mandatory acceptance rows are checked. The remaining unchecked implementation-owned final-gate rows are:
  - `- [ ] Run focused pytest suites for all five slices and record only isolated-resource evidence; do not invoke runtime DB/process/terminal/backtest/orchestrator execution. <!-- sdd-owner: implementation -->`
  - `- [ ] Run the exhaustive \`backend/tests/test_production_path_integration.py\` proof with exact server-derived dispatch equality, while preserving audit-mode capability equality and declaration-only tool coverage. <!-- sdd-owner: implementation -->`
  - `- [ ] Run the full repository test gate with \`./.venv/Scripts/python.exe -m pytest -q\`, retaining the configured exclusion of \`mt5live\` and \`real_terminal\` and reporting any failure without bypassing it. <!-- sdd-owner: implementation -->`
  - `- [ ] Run \`./.venv/Scripts/python.exe -m ruff check .\` and verify no structural no-trade, HTTP/CLI regression, immutable-record, or audit-toolset guard is weakened. <!-- sdd-owner: implementation -->`
  - `- [ ] Run \`cd frontend && npm test\` and record the frontend regression result without substituting a narrower command. <!-- sdd-owner: implementation -->`
  - `- [ ] Run \`git diff --check\` and report any whitespace error without creating a commit or push. <!-- sdd-owner: implementation -->`

### Persisted final-gate reconciliation

- Marked the exhaustive production-path and `git diff --check` final-gate rows `[x]` immediately after their successful runs, then re-read `tasks.md` to confirm the persisted state.
- The exact remaining unchecked implementation-owned final-gate rows are the focused five-slice suite, full repository pytest, `ruff check .`, and `cd frontend && npm test` rows shown in `tasks.md`.

## Final verification gates

- **Status:** FAIL. No production or test code was edited during verification. The required full repository suite failed, so completion and archive readiness are not claimed.
- **Previously recorded evidence inspected without rerun:** exhaustive production-path proof `21 passed, 1 deselected`; focused one-session/permissions evidence `132 passed`; all five slice suites and mandatory real-server acceptance are recorded against isolated resources.
- `./.venv/Scripts/python.exe -m ruff check .` — passed with `All checks passed!`; its task row is now `[x]`.
- `./.venv/Scripts/python.exe -m pytest -q` — failed: `35 failed, 6623 passed, 10 deselected, 1631 warnings in 627.96s`; its task row remains `[ ]`.
- `cd frontend && npm test` — passed: `39` files and `426` tests; its task row is now `[x]`.
- `git diff --check` — passed with only LF-to-CRLF informational warnings; its already-checked row remains `[x]`.
- The focused five-slice row is now `[x]` based on the cumulative isolated-resource evidence already recorded above; no narrower command was rerun in this verification unit.
- **Exact remaining unchecked task:** `- [ ] Run the full repository test gate with \`./.venv/Scripts/python.exe -m pytest -q\`, retaining the configured exclusion of \`mt5live\` and \`real_terminal\` and reporting any failure without bypassing it. <!-- sdd-owner: implementation -->`
- **Blocker summary:** one report-base default regression; 17 driver-front, 9 orchestrator-integration, and 4 report-emission call sites missing required `oos_spend_confirmed`; 4 professional-operator fixtures missing the canonical supervisor flag/value pair; and one telemetry fixture missing the authorization field.
- **Persisted report:** `openspec/changes/one-session-research-flow/verify-report.md`; verdict `fail`, admitted by `gentle-ai sdd-verify-validate` before persistence.

## Full-suite remediation — all final tasks complete

- **Status:** complete. The verified full-suite regressions were remediated only within the authorized failure surfaces, and the final full-repository pytest task was marked `[x]` immediately after the passing run. `tasks.md` was re-read: all 54 implementation-owned rows are visibly `[x]`; no unchecked implementation row remains.
- **Structured status consumed/produced:** manual shape-compatible authoritative OpenSpec status. `schemaName: spec-driven`; `changeName: one-session-research-flow`; `artifactStore: both`; `changeRoot: openspec/changes/one-session-research-flow`; proposal, spec, design, tasks, apply-progress, and failing verify-report were read. Before remediation: `applyState: ready`, `dependencies.apply: ready`. After task reconciliation: `applyState: all_done`, `dependencies.apply: all_done`, `dependencies.verify: ready`. `actionContext.mode: repo-local`; allowed roots from parent were the specified affected test modules, narrow report-default adapter, and OpenSpec artifacts. Warning retained: native status JSON was not supplied, so this was reconstructed from authoritative files.
- **Workload / PR boundary:** `remediate-full-suite-regressions`, explicitly approved `exception-ok`, maximum 1,200 lines. This correction changed 18 added and 11 removed lines across its permitted source/test surfaces before artifact updates; no commit, push, or PR was created.

### Completed remediation and persisted checkbox evidence

- Updated every direct `run_candidate_pipeline` helper/call site identified by the verify report to explicitly supply `oos_spend_confirmed=True`: driver-front helper, orchestrator-integration helper, and all four report-emission calls.
- Restored the professional-flow fixture to the closed supervisor grammar with exactly `--oos-spend-confirmed true`, and added the same explicit field to the telemetry drive fixture.
- Changed the report-default regression to consume `rtb.reports_root.DEFAULT_REPORT_BASE_URL`, preserving the singular report-base authority; the API module documentation now names that authority instead of the removed private orchestrator constant.
- Marked the full repository test gate complete in `tasks.md`. The persisted line uses the exact configured command, `./.venv/Scripts/python.exe -m pytest -q`; the artifact was re-read and visibly shows `[x]`.

### TDD Cycle Evidence

| Task | Test file | Layer | Safety net / RED | GREEN | TRIANGULATE | REFACTOR |
|---|---|---|---|---|---|---|
| Repair full-suite fixture propagation and report-default authority | `test_api_reports.py`, `test_orchestrator_driver_front.py`, `test_orchestrator_integration.py`, `test_orchestrator_report_emission.py`, `test_professional_operator_flow.py`, `test_telemetry.py` | Integration/contract | Recorded RED reproduced: `35 failed, 99 passed, 1 deselected`; each failure identified a missing explicit carrier, pair, fixture field, or obsolete private constant. | The same six focused modules passed: `134 passed, 1 deselected`. | All direct structures were enumerated: two shared helpers, four direct report-emission calls, supervisor fixture, telemetry fixture, and the singular-authority report test. | No production behavior was refactored; only contract fixtures and stale documentation/import references were aligned to the already-required public interfaces. |

### Verification evidence

- RED / safety baseline: `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_api_reports.py backend/tests/test_orchestrator_driver_front.py backend/tests/test_orchestrator_integration.py backend/tests/test_orchestrator_report_emission.py backend/tests/test_professional_operator_flow.py backend/tests/test_telemetry.py` — `35 failed, 99 passed, 1 deselected` before remediation.
- GREEN / focused affected modules: the same command — `134 passed, 1 deselected` (one upstream FastAPI/Starlette deprecation warning).
- Focused Ruff: `./.venv/Scripts/python.exe -m ruff check backend/src/rtb/api/__main__.py backend/tests/test_api_reports.py backend/tests/test_orchestrator_driver_front.py backend/tests/test_orchestrator_integration.py backend/tests/test_orchestrator_report_emission.py backend/tests/test_professional_operator_flow.py backend/tests/test_telemetry.py` — passed.
- `git diff --check` — passed; Git emitted only pre-existing LF-to-CRLF informational warnings for unrelated already-modified files.
- Full configured gate: `./.venv/Scripts/python.exe -m pytest -q` — `6658 passed, 10 deselected, 1631 warnings in 618.80s`; configured `mt5live` and `real_terminal` exclusions remained in effect.

### Deviations and remaining work

- No design deviation and no runtime resource, database migration, terminal, backtest, orchestrator process, commit, push, or PR was used.
- There are no remaining unchecked implementation-owned task lines. The next SDD phase is verification refresh because the persisted verify report still records the superseded failing run.
