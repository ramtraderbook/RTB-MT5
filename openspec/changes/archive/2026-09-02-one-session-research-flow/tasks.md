# Tasks: One-Session Research Flow

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | Slice 1: 350–450; Slice 2: 650–850; Slice 3: 500–700; Slice 4: 450–650; Slice 5: 350–500; total: 2,300–3,150 |
| 400-line budget risk | High |
| Chained PRs recommended | No |
| Suggested split | One bounded implementation review, organized internally by the five product slices |
| Delivery strategy | ask-on-risk |
| Chain strategy | not applicable |

Decision needed before apply: Yes
Chained PRs recommended: No
Chain strategy: not applicable
400-line budget risk: High

The five slices are the only product work units. Their tests stay beside the behavior they verify; no sixth slice or test/documentation compression is permitted. Because commits and PRs are forbidden, implementation must ask the human whether to accept one bounded `size:exception` for the aggregate review diff if it exceeds 400 changed lines; that acceptance resolves delivery strategy to `exception-ok` for apply. Stop and report blocked rather than widening scope if the implementation requires a second authorization fact, runtime resource, direct subprocess path, audit/trade capability, readiness/dossier tool, progress mutation, migration, or stale session authority.

## Global execution constraints

- All tests use temporary SQLite stores, isolated binding/report/workspace roots, fixed clocks, fake MT5 APIs, injected process inventories, and fake `launch_job` functions.
- Do not open or migrate the runtime database, connect to or control a runtime MT5 terminal, or launch runtime API, MCP, orchestrator, tester, database, backtest, or other production processes.
- Do not run a live backtest or orchestrator execution as part of implementation or verification; validate through fakes, projections, persisted fixtures, and unit/contract tests only.
- Do not add commits, pushes, PRs, migrations, feature slices, trade/order surfaces, or changes to `Mode.AUDIT_READONLY`.
- Derive every candidate-state case from `backend/src/rtb/campaign/states.py` authoritative types/transitions and every registered-tool case from `RtbMcpServer.tool_names`; never maintain copied enumerations.
- Preserve unchanged surfaces explicitly identified by the design: `backend/src/rtb/api/projections.py`, candidate-dossier code/routes, HTTP defaults and reconciliation behavior, CLI behavior, database schema, audit capability set, and structural no-trade scans.

## Work Unit 1 — Profile-bound campaign creation and explicit screening choice

**Allowed implementation and test surfaces:**
`backend/src/rtb/campaign_creation.py`, `backend/src/rtb/api/routes/campaigns.py`, the existing campaign/profile model and repository modules discovered through their imports, and focused campaign/profile/MCP contract test files under `backend/tests/`. MCP registration is intentionally deferred to Work Unit 3, so this unit does not edit permission, server, or research-workflow registration files.

**Dependencies:** None; use the existing selectable-profile authority, campaign writer, identifier validator, window validator, and HTTP request model as the source of truth.

### RED

- [x] Add focused failing tests for selectable READY profiles versus stored, superseded, provenance-deficient, schema-invalid, professionally incompatible, and historical `INCONCLUSIVE` profiles, using the exact repository authority and requested symbol, period, and evaluation windows. <!-- sdd-owner: implementation -->
- [x] Add failing MCP-schema and creation tests proving `execution_profile_id` and an explicitly present boolean `screening_opt_in` are required, `true` requires canonical `funnel-v1` fidelity, `false` rejects any fidelity, and neither choice is inferred. <!-- sdd-owner: implementation -->
- [x] Add failing past-only tests with an injected UTC clock proving earlier-today and equal-instant OOS ends succeed while only a later instant fails, plus date-first identifier and unchanged HTTP-default regressions. <!-- sdd-owner: implementation -->

### GREEN

- [x] Implement the shared profile-selection and profile-bound campaign writer in `backend/src/rtb/campaign_creation.py`, preserving one transactional write-once campaign creation, profile provenance, robustness pins, limits, date-first identifiers, and existing validation. <!-- sdd-owner: implementation -->
- [x] Make the research MCP creation surface perform the explicit screening/fidelity presence and coupling checks and the instant-accurate past-only admission without changing the HTTP `screening_opt_in=false` default or response contract. <!-- sdd-owner: implementation -->
- [x] Keep Work Unit 1 focused on shared creation/profile behavior; defer research MCP permission, server, and workflow registration to Work Unit 3 without adding a readiness or candidate-dossier tool here. <!-- sdd-owner: implementation -->

### TRIANGULATE

- [x] Verify focused slice-1 tests against isolated stores and confirm failed validation leaves zero campaign rows, while accepted opt-in and opt-out rows contain exactly the permitted immutable values. <!-- sdd-owner: implementation -->
- [x] Verify MCP descriptions state screening correction requires a new campaign, robustness axes are forever pinned at creation, and OOS windows are past-only; verify existing HTTP tests remain unchanged. <!-- sdd-owner: implementation -->

### REFACTOR

- [x] Refactor only after RED/GREEN/TRIANGULATE passes to keep HTTP as a thin adapter over the shared authority and keep selectable-profile and time comparisons centralized; run focused pytest and `ruff check` on touched paths. <!-- sdd-owner: implementation -->

**Rollback boundary:** remove the new shared/MCP creation adapter and registration while retaining existing HTTP campaign creation and all immutable records. **Acceptance evidence:** focused tests show exact profile authority, explicit true/false coupling, past-only instant behavior, and unchanged HTTP behavior.

## Work Unit 2 — Atomic same-session campaign binding

**Allowed implementation and test surfaces:**
`backend/src/rtb/mcp/session.py`, `backend/src/rtb/mcp/__main__.py`, `backend/src/rtb/mcp/server.py`, `backend/src/rtb/mcp/authoring.py`, `backend/src/rtb/mcp/requests.py`, `backend/src/rtb/mcp/verification.py`, `backend/src/rtb/research_binding.py`, and focused binding/session/MCP tests under `backend/tests/`.

**Dependencies:** Work Unit 1; preserve the existing `binding_for_campaign`, atomic `write_binding`, dispatch lock, and all current authoring/verification/mint contracts.

### RED

- [x] Add failing constructor-spy tests covering every frozen live-session carrier: bound identity, campaign-derived values, clamped dates, minimum trades, staging root, authoring/request/verification contexts, compile/smoke/diagnostic closures, verification dependencies, report sink, run identity, and process-lifetime infrastructure. <!-- sdd-owner: implementation -->
- [x] Add failing A→B rebind tests proving smoke, diagnostic, report identity, and every design-keyed operation use B; stale A designs refuse; `check_prior_attempts` still returns cross-campaign A memory. <!-- sdd-owner: implementation -->
- [x] Add failing failure-order tests for validation, construction, persistence, and concurrent dispatch, proving the old live and persisted binding remain usable until persistence succeeds and publication occurs only after it. <!-- sdd-owner: implementation -->

### GREEN

- [x] Implement frozen `ResearchSessionInfrastructure`, `ResearchBindingValues`, and `LiveResearchSession` carriers plus one complete `build_live_research_session` factory that validates the canonical `min(train_end, oos_start - 1 day)` window before returning. <!-- sdd-owner: implementation -->
- [x] Replace campaign-sensitive fixed closures with a current-session resolver whose first use occurs inside the existing dispatch lock, while leaving the tool table, lookup position, schemas, and `check_prior_attempts` campaign-spanning workspace stable. <!-- sdd-owner: implementation -->
- [x] Implement authorized `bind_campaign` as build/validate/prebuild response → atomic `write_binding` → non-failing single-reference publication, with no fallible work after publication and no piecemeal context mutation. <!-- sdd-owner: implementation -->

### TRIANGULATE

- [x] Verify focused binding tests cover equality of `train_end` and `oos_start`, empty/OOS-overlapping refusal, constructor and persistence rollback, publication ordering, lock serialization, stale-design refusal, and complete B identity. <!-- sdd-owner: implementation -->
- [x] Verify tool definitions and `server.tool_names` are identical before and after rebind and that no audit-mode toolset or structural no-trade surface changes. <!-- sdd-owner: implementation -->

### REFACTOR

- [x] Refactor only after behavior is proven to keep all campaign-coupled state in one immutable bundle, process-lifetime settings separate, and handler resolution mechanically auditable; run focused pytest and `ruff check` on touched paths. <!-- sdd-owner: implementation -->

**Rollback boundary:** remove in-process rebind registration and restore startup-only session construction; retain valid binding files and immutable database records. **Acceptance evidence:** atomic ordering, all-carrier replacement, stale refusal, prior-attempt breadth, and concurrent whole-bundle observations are recorded by isolated tests.

## Work Unit 3 — Backend/orchestrator pre-Model4 authorization

**Allowed implementation and test surfaces:**
`backend/src/rtb/permissions/capabilities.py`, `backend/src/rtb/mcp/server.py`, `backend/src/rtb/mcp/research_workflow.py`, `backend/src/rtb/campaign/states.py`, `backend/src/rtb/orchestrator/models.py`, `backend/src/rtb/orchestrator/service.py`, `backend/src/rtb/orchestrator/autonomous.py`, `backend/src/rtb/orchestrator/__main__.py`, `backend/src/rtb/orchestrator/driver.py`, `backend/src/rtb/operator_jobs/supervisor.py`, `backend/src/rtb/api/routes/jobs.py`, and focused authorization/state/argv tests under `backend/tests/`.

**Dependencies:** Work Units 1–2; use the existing screening repository, candidate transitions, closed argv grammar, and driver checkpoint.

### RED

- [x] Add failing exhaustive tests that enumerate the authoritative `CandidateState` type and production classification derived from `CANDIDATE_TRANSITIONS`, requiring explicit OOS confirmation for every classified pre-OOS state and failing when a new state is unclassified. <!-- sdd-owner: implementation -->
- [x] Add failing carrier tests proving exactly one canonical `--oos-spend-confirmed true|false` argv pair, distinct intent hashes, strict parser/input propagation, and explicit values in every production construction path. <!-- sdd-owner: implementation -->
- [x] Add failing boundary tests proving opted-in missing/reject/continue and opted-out false/true behavior occurs before Model4/OOS, with Model1 evidence never authorizing decisive work. <!-- sdd-owner: implementation -->

### GREEN

- [x] Add only `RESEARCH_WORKFLOW_READ` and `RESEARCH_WORKFLOW_WRITE` capability mappings for research mode, preserving `MODE_CAPABILITIES[Mode.AUDIT_READONLY]` exactly and register the design-specified named tools through the closed factory/server path, with coverage derived from `server.tool_names` rather than a copied count. <!-- sdd-owner: implementation -->
- [x] Add the authoritative reverse-reachability pre-OOS classification and thread required `oos_spend_confirmed` unchanged through admission grammar, intent, parser, `CandidateDriveInput`, service/autonomous composition, and driver. <!-- sdd-owner: implementation -->
- [x] Enforce at the backend/orchestrator pre-Model4 boundary that opted-in candidates require explicit confirmation plus persisted candidate-scoped `continue`, while opted-out candidates require the same explicit confirmation and remain drivable when supplied. <!-- sdd-owner: implementation -->

### TRIANGULATE

- [x] Verify focused tests prove no decisive revalidation, final-OOS, calibration, or OOS result can occur before the required authorization and that reject remains permanently decisive-work-blocking. <!-- sdd-owner: implementation -->
- [x] Verify the drive description identifies `oos_spend_confirmed` as the HUMAN operator's explicit authorization for the single OOS look and says it must never be inferred; verify no report-base argv override exists. <!-- sdd-owner: implementation -->

### REFACTOR

- [x] Refactor only after authorization tests pass to retain one boolean fact, shared backend enforcement, exhaustive authoritative state derivation, and unchanged HTTP defaults; run focused pytest and `ruff check` on touched paths. <!-- sdd-owner: implementation -->

**Rollback boundary:** remove the new research capability/authorization carrier and MCP mapping while retaining existing backend safety checks and immutable jobs/evidence. **Acceptance evidence:** exhaustive state coverage, exact argv/intent propagation, opt-in/opt-out boundary outcomes, and unchanged audit capability equality.

## Work Unit 4 — Durable drive and SELECT-only progress

**Allowed implementation and test surfaces:**
`backend/src/rtb/operator_jobs/admission.py`, `backend/src/rtb/operator_jobs/projections.py`, `backend/src/rtb/api/routes/jobs.py`, `backend/src/rtb/mcp/research_workflow.py`, `backend/src/rtb/process_inventory.py` only if a public read helper is required, `backend/src/rtb/operator_jobs/supervisor.py` as needed for the closed grammar, and focused durable-job/projection tests under `backend/tests/`.

**Dependencies:** Work Units 1–3; route MCP drive through shared durable admission and never through direct process launch.

### RED

- [x] Add failing admission tests showing every existing profile, evidence, real-tick, deadline, exclusivity, authorization, idempotency, and attached-terminal/inventory-error refusal occurs before job persistence or launch and never kills/signals a terminal. <!-- sdd-owner: implementation -->
- [x] Add failing convergence tests proving HTTP and MCP accepted drives use the same admission, one durable `OperatorJob`, closed launch grammar, fake supervisor, and canonical authorization value. <!-- sdd-owner: implementation -->
- [x] Add a failing SQLite-authorizer test proving MCP progress performs only SELECT operations, does not reconcile an absent owner, and returns the always-present default report-index URL without a reports directory. <!-- sdd-owner: implementation -->

### GREEN

- [x] Extract the complete existing drive admission into `operator_jobs/admission.py`, including fail-closed attached-terminal inventory before `OperatorJobRepository.create`, and make HTTP and MCP adapters map the same typed outcomes without changing HTTP contracts. <!-- sdd-owner: implementation -->
- [x] Add `operator_job_progress_projection` as a dedicated persisted SELECT-only projection and expose it through research MCP without repository detail reconciliation, writes, repair, dispatch, filesystem access, process actions, or in-memory workflow mutation. <!-- sdd-owner: implementation -->
- [x] Add research readiness/drive/progress behavior only as the exact design-specified `drive_candidate` and `get_operator_job_progress` tools; do not add a separate candidate-readiness surface or direct orchestrator/MT5/tester launch path. <!-- sdd-owner: implementation -->

### TRIANGULATE

- [x] Verify focused tests cover accepted durable admission, all pre-job refusals, foreign/attached terminal preservation, progress read opcode restrictions, persisted projection shape, and default report-index URL. <!-- sdd-owner: implementation -->
- [x] Verify the opted-in fake drive reaches only persisted Model1/robustness pause evidence and that replay reuses committed pre-Model4 evidence rather than measuring it again. <!-- sdd-owner: implementation -->

### REFACTOR

- [x] Refactor only after safety tests pass to keep admission shared, process inventory read-only, progress explicitly SELECT-only, and durable launch grammar closed; run focused pytest and `ruff check` on touched paths. <!-- sdd-owner: implementation -->

**Rollback boundary:** remove MCP drive/progress adapters and retain existing HTTP durable-job behavior; do not delete jobs or repair progress data. **Acceptance evidence:** pre-insert safety refusals, one-job convergence, no direct subprocess path, and SQLite-authorizer SELECT-only proof.

## Work Unit 5 — Screening review and one immutable human decision

**Allowed implementation and test surfaces:**
`backend/src/rtb/orchestrator/screening.py`, `backend/src/rtb/orchestrator/__main__.py`, `backend/src/rtb/reports_root.py`, `backend/src/rtb/mcp/research_workflow.py`, `backend/src/rtb/mcp/__main__.py`, `backend/src/rtb/storage/screening.py` only if the existing authority needs an adapter, and focused screening/report/decision tests plus `backend/tests/test_production_path_integration.py`.

**Dependencies:** Work Units 1–4; reuse persisted evidence, the existing screening repository, report-root conventions, and CLI document fixture exactly.

### RED

- [x] Add failing exact-equality tests comparing the extracted CLI screening document and `report_links` with the pre-change fixture, then requiring only an additive top-level `report_index_url` in MCP. <!-- sdd-owner: implementation -->
- [x] Add failing review tests for absent, malformed, legacy, and unavailable evidence, no index file, exact file/HTTP links, no file-index object, and zero MT5/measurement/reconciliation/mutation/dispatch activity. <!-- sdd-owner: implementation -->
- [x] Add failing decision tests for non-empty explicit human actor, only `continue`/`reject`, first write, sequential identical/conflicting refusal, permitted identical-concurrent convergence only, unchanged original row, and zero job/Model4/OOS/calibration changes. <!-- sdd-owner: implementation -->

### GREEN

- [x] Promote `DEFAULT_REPORT_BASE_URL` into `backend/src/rtb/reports_root.py`, make orchestrator and MCP consume that single authority, and preserve the durable-job default without adding a report-base override. <!-- sdd-owner: implementation -->
- [x] Extract only persisted screening-document/report-link helpers into `orchestrator/screening.py`, keep CLI output behavior verbatim, and add research-only `get_screening_review` with the unconditional top-level report-index URL. <!-- sdd-owner: implementation -->
- [x] Add research-only `record_screening_decision` using the existing campaign-owned transactional write-once repository, requiring explicit actor and decision, refusing every later sequential call, and dispatching no work. <!-- sdd-owner: implementation -->

### TRIANGULATE

- [x] Verify focused tests prove review is a persisted projection, exact links remain truthful, decisions are immutable and actor-bound, continue requires a later drive, and reject prevents decisive work without calibration. <!-- sdd-owner: implementation -->
- [x] Verify descriptions state that `actor` names the HUMAN operator and must never be invented, inferred, or substituted; verify HTTP and CLI review/decision behavior remains unchanged. <!-- sdd-owner: implementation -->

### REFACTOR

- [x] Refactor only after exact projection and immutability tests pass to keep the MCP response additive, report-base authority singular, and decision handler repository-only; run focused pytest and `ruff check` on touched paths. <!-- sdd-owner: implementation -->

**Rollback boundary:** remove the review/decision MCP registrations and retain CLI/HTTP review and decision authorities plus all committed immutable evidence and decisions. **Acceptance evidence:** exact document comparison, truthful missing-evidence handling, complete links, one-decision semantics, and zero dispatch proof.

## Mandatory final implementation acceptance

- [x] Implement and verify the opted-in one-session production acceptance through a real `RtbMcpServer`: derive dispatch cases from `server.tool_names`, execute profile discovery, explicit creation, bind, request/prior-attempt, authoring, compile/static/smoke/diagnostic/semantic/mint, drive, SELECT-only progress, review, and one decision in order, cover every name returned by `server.tool_names` including declaration-only tools, and finish with exact `set(results) == server.tool_names`; never call `rtb.flow.*` directly and never restart the server. <!-- sdd-owner: implementation -->
- [x] Implement and verify acceptance evidence before the decision showing complete full in-sample, selected-point, M1 sensitivity, classic walk-forward, and Monte Carlo persistence and zero candidate-scoped decisive-revalidation, final-OOS, OOS-dispatch/owner/result, out-of-sample backtest, and calibration rows. <!-- sdd-owner: implementation -->
- [x] Implement and verify both decision branches: recording does not change job or decisive-work counts, `continue` leaves work paused until a later separately admitted drive, and `reject` keeps Model4/OOS and calibration absent on later attempts. <!-- sdd-owner: implementation -->

## Final gates

- [x] Run focused pytest suites for all five slices and record only isolated-resource evidence; do not invoke runtime DB/process/terminal/backtest/orchestrator execution. <!-- sdd-owner: implementation -->
- [x] Run the exhaustive `backend/tests/test_production_path_integration.py` proof with exact server-derived dispatch equality, while preserving audit-mode capability equality and declaration-only tool coverage. <!-- sdd-owner: implementation -->
- [x] Run the full repository test gate with `./.venv/Scripts/python.exe -m pytest -q`, retaining the configured exclusion of `mt5live` and `real_terminal` and reporting any failure without bypassing it. <!-- sdd-owner: implementation -->
- [x] Run `./.venv/Scripts/python.exe -m ruff check .` and verify no structural no-trade, HTTP/CLI regression, immutable-record, or audit-toolset guard is weakened. <!-- sdd-owner: implementation -->
- [x] Run `cd frontend && npm test` and record the frontend regression result without substituting a narrower command. <!-- sdd-owner: implementation -->
- [x] Run `git diff --check` and report any whitespace error without creating a commit or push. <!-- sdd-owner: implementation -->

No commit, push, or PR is authorized by these tasks; runtime database migration, runtime process launch, live MT5 control, production backtest, and production orchestrator execution are likewise prohibited.
