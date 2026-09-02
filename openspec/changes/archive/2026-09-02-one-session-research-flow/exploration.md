# Exploration: one-session-research-flow

## Result

The five slices are internally coherent as a bounded research-session change, but they require changing the current **next-start-only** campaign binding contract into an explicitly authorized, in-process rebind. No production code or tests were changed. `Mode.AUDIT_READONLY` and the structural no-trade invariant must remain untouched.

`skill_resolution: paths-injected` (both injected skill files were read). There was no existing `openspec/changes/one-session-research-flow/` upstream artifact to iterate.

## Existing contracts and exact call paths

### 1. Research campaign creation, screening, and ready profiles

- HTTP creation is `backend/src/rtb/api/routes/campaigns.py::create_campaign` (the route starts around line 145 and calls `CampaignRepository.create` around line 215). `CampaignCreateRequest` is in `backend/src/rtb/api/models.py:1418`; it currently requires `robustness_config` and `execution_profile_id`, defaults `screening_opt_in=False`, and validates that opt-in carries canonical `execution_fidelity` (`models.py:1493`). Creation persists the screening flag and fidelity atomically with the campaign, but returns `activated=False` and does not bind the MCP server.
- Ready-profile listing is `GET /execution-profiles`, `campaigns.py:308`, currently projecting `ExecutionProfileRepository.list_stored()` (including `INCONCLUSIVE` history). The repository's selectable authority is `get_selectable(...)`: the stored row must be schema-v2, digest/canonical-identity valid, backed by observed dataset provenance and persisted field authority, not superseded, and accepted by `require_professional_profile` for the requested symbol, period, and required windows. Slice 1 must expose only stored profiles satisfying those READY/selectable semantics, not merely filter a display field; `POST /execution-profiles/compatibility` (`campaigns.py:319`) and `required_evaluation_windows_for_configs` provide the existing compatibility path.
- The HTTP campaign contract is explicitly profile-bound: `CampaignCreateRequest` requires `execution_profile_id`, and `create_campaign` passes it through `ExecutionProfileRepository.get_selectable(...)` before `CampaignRepository.create`. Slice 1 mirrors that contract for research campaign creation: `execution_profile_id` names a stored READY profile, and the selectable profile is the only profile authority exposed. “Research mode only” scopes MCP capability registration; it does not make campaign creation profile-free. Campaign symbol/timeframe are folded into `spec_json` by `_spec_with_instrument`.
- Past-only OOS is currently enforced by campaign window validation and is described in `CLAUDE.md`; the binding derivation also rejects an empty pre-OOS evidence window. The new creation surface must use the same campaign validation, never a future OOS or incubation interval.

### 2. Binding and the values/closures that carry the evidence window

The shared leaf is `backend/src/rtb/research_binding.py::binding_for_campaign` (`:280`). It derives `symbol`/`period` from `spec_json`, `from_date=train_start`, and `to_date=min(train_end, oos_start - 1 day)`, refusing missing fields and empty windows. `write_binding` (`:400`) validates by round-trip and replaces through a unique temporary file, so the persisted file swap is atomic for a process-start reader.

Current server startup is `backend/src/rtb/mcp/__main__.py`: `_apply_active_binding_or_exit` resolves file values, `_validate_cross_flags` validates mode-dependent flags, `_validate_evidence_window_or_exit` checks disjointness, and `_build_research_adapters` constructs the adapters. The current binding is loaded only for `Mode.RESEARCH`; an audit terminal ignores the file and still has only its read surface.

Every evidence-window carrier found besides `AuthoringContext.campaign` and `VerificationContext.campaign` is:

1. The parsed launcher `argparse.Namespace` (`args.from_date`, `args.to_date`) produced by `_parse_args` and populated by `_apply_active_binding_or_exit`.
2. `_build_research_adapters`'s local `args` reference, which passes those values into both adapter factories.
3. The `from_date`/`to_date` closure cells in `flow.adapters.make_real_smoke_fn`; `_smoke` passes them to `run_backtest`.
4. The `from_date`/`to_date` closure cells in `flow.adapters.make_real_diagnostic_fn`; `_diagnostic` passes them to `run_backtest` and uses them for diagnostic-log candidate names.
5. The `RunIdentity` created by `_build_report_seam`; it stores `window_from=args.from_date.isoformat()` and `window_to=args.to_date.isoformat()` for report provenance.
6. The concrete `SmokeBacktestFn` and `DiagnosticBacktestFn` held in `VerificationDeps` and then captured by the verify-tool handler closures.
7. The `ResearchRequestContext`/request handlers carry the campaign object (and therefore its declared windows), while the authoring/verification contexts carry the bound campaign used by design-keyed checks. They do not independently carry MCP `from_date`/`to_date`, but are evidence-window-adjacent state that must be swapped consistently.
8. The launcher's `args.symbol`, `args.period`, and `args.min_trades` are coupled to the same adapter closures and report identity; changing only the campaign object would leave these values stale.

Other date values in `orchestrator.producers`, tester configs, walk-forward folds, sensitivity, and OOS producers are pipeline measurement windows, not the MCP session evidence closure. The binding implementation must not confuse those with the live MCP evidence window.

An atomic live swap is possible only if dispatch serialization is made authoritative: `RtbMcpServer.dispatch` currently takes `self._dispatch_lock` around the selected handler, while SDK calls route through `asyncio.to_thread` to that same method. A safe design is one immutable “live session bundle” containing the bound campaign, parsed binding values, workspace contexts, request context, verification deps, adapter closures, and report identity; handlers must dereference the current bundle rather than permanently capturing an old bundle. The rebind sequence is: (1) construct and validate the complete candidate bundle, including every derived value, context, adapter closure, and report identity; (2) while serialized with the existing dispatch lock, persist it through `write_binding`; (3) only after that succeeds, perform the non-failing in-memory reference swap under that same lock. Any pre-swap construction or validation failure leaves the live session unchanged. `write_binding` itself must use its atomic temporary-file replacement behavior so a persistence failure leaves the old binding file intact. Never mutate campaign/context fields piecemeal. `list_tools` must take the same lock or publish a capability-stable immutable snapshot.

### 3. Permissions, MCP registration, and dispatch

`backend/src/rtb/permissions/capabilities.py` defines the complete capability set; `factory.py::build_toolset` is the only mode-to-capability authority. No trade capability exists. `RtbMcpServer` in `backend/src/rtb/mcp/server.py:446` registers exactly one definition per granted capability, expands `AUTHOR_STRATEGY`, request tools, `VERIFY_STRATEGY`, and `MINT_CANDIDATE`, and uses the closed `_CAPABILITY_TOOL_DEFINITIONS` table for the generic read/declaration tools. `dispatch` at `server.py:519` is a fixed dictionary lookup under `_dispatch_lock`; `call_tool` delegates to it.

The production integration test deliberately asserts `set(results) == server.tool_names` while driving `RtbMcpServer.dispatch` end-to-end (`backend/tests/test_production_path_integration.py::test_profile_bound_mcp_candidate_proves_owned_research_infrastructure`, line 2289). This means every newly registered tool must be included in the dispatch scenario, including declaration-only `compile`, `backtest`, and `optimize`; a test that excludes new tools or calls `rtb.flow.*` directly would violate the existing contract. A rebind tool should be registered only under an existing research capability or an explicitly scoped research capability decision, and its registration must not alter the audit toolset.

### 4. Authorization before Model4/OOS

The operational gate is `backend/src/rtb/orchestrator/driver.py:2964`: when `campaign.screening_opt_in` is true, it loads `ScreeningRepository.get(candidate.id)`, pauses before any Model4 route if absent, rejects without Model4/OOS/calibration on `reject`, and requires a profile-bound Model4 continuation. The earlier route guard at `driver.py:1823` refuses screening without `execution_fidelity`, because the legacy staged path dispatches Model4 before the valid post-M1 checkpoint. This is the exact admission point to preserve; an authorization check in only the API or CLI is insufficient.

The persisted decision is `backend/src/rtb/storage/screening.py::ScreeningRepository`. `record` is transactional, candidate-scoped, write-once, actor-bound, validates campaign ownership and opt-in, and replays only an identical concurrent request. HTTP `POST /candidates/{candidate_id}/screening/decision` is `api/routes/workflow.py:102`; it authenticates `_operator_principal`, records the bearer principal as actor, and dispatches no work. CLI review/decision is `orchestrator/__main__.py::_screening_document` with parser rules at `:518`; decisions require `--actor`, while review uses read-only SQLite.

### 5. Operator jobs and pre-job MT5 refusal

Drive admission is `api/routes/jobs.py::drive_candidate` at `:286`. It requires explicit `oos_spend_confirmed` for pre-OOS states, requires `Mode.RESEARCH`, validates campaign profile pin and professional evidence, and calls `require_real_tick_admission` before creating a durable `OperatorJob`. It constructs the exact `rtb.orchestrator` argv at `jobs.py` around `:330-374`, then persists via `OperatorJobRepository.create` and launches through `operator_jobs.supervisor.launch_job`.

Read-only progress is `GET /operator-jobs` (`jobs.py:146`), a keyset projection joining the latest `operator_job_progress`, and `GET /operator-jobs/{job_id}` (`:198`), which is the documented exception: reconcile-on-read may persist lost/error evidence. The supervisor's closed grammar is `operator_jobs/supervisor.py::_validate`; drive argv is exactly `--candidate-id --db --registry --terminal-id --config --symbol --period --tick-pin-terminal-dir`. This is the admission/launch path to extend, not an MCP direct subprocess path.

The pre-job MT5-attachment refusal is already explicit in readiness: `api/routes/workflow.py::candidate_readiness` inventories processes and adds `PID ... would block a drive ...; close it yourself`. The drive route itself relies on the same fail-closed tester/real-tick and owned-process machinery, so a new launch path must perform the inventory/attachment refusal before job insertion or launch. It must never kill a terminal.

### 6. Report-base defaults and reporting links

The orchestrator CLI parser (`orchestrator/__main__.py::_build_parser`, around `:446-526`) owns `--report-base-url`, defaulting to `_DEFAULT_REPORT_BASE_URL`. The drive job argv currently does **not** include that flag (`jobs.py:330-374`); consequently the child receives the parser default, while direct orchestrator invocation can override it. The durable-job design must decide whether report-base is a persisted launch input and, if so, add it to the closed argv grammar and intent hash; otherwise it must explicitly document that job reports use the child default. `staged_execution.py` intentionally passes `report_base_url=""` in dry composition and `no_report=True` for the worker.

Screening review links are built by `_screening_review_document` in `orchestrator/__main__.py:1408`: `_report_links` enumerates the configured report root and emits both `file://` and `${report_base_url}/reports/...` links. The same review payload includes persisted M1 summary, selected point, walk-forward/sensitivity/Monte Carlo evidence, calibration warnings, continuation cost, and no MT5 connection. This is the reference projection for a read-only screening-review surface; it should not be replaced with live measurement.

## Reference implementation map

- API campaign/profile/bind references: `api/routes/campaigns.py`, `api/routes/research.py`, `api/routes/workflow.py`, `api/routes/jobs.py`, `api/models.py`.
- MCP composition/dispatch references: `mcp/__main__.py`, `mcp/server.py`, `mcp/authoring.py`, `mcp/verification.py`, `mcp/requests.py`, `mcp/campaign_binding.py`.
- Pipeline authorization reference: `orchestrator/driver.py`, `storage/screening.py`, `orchestrator/__main__.py`.
- Durable supervision reference: `storage/operator_jobs.py`, `operator_jobs/supervisor.py`, `operator_jobs/progress.py`, `api/routes/jobs.py`.
- Reporting reference: `orchestrator/__main__.py::_screening_review_document`, `reports_root.py`, `reporting` writers, and the API report-serving routes.
- Production proof: `backend/tests/test_production_path_integration.py` named above, with its exhaustive `set(results) == server.tool_names` assertion.

## Coherence, boundaries, and blockers

The requested slices fit the existing architecture if “one MCP session” means a research-only server can atomically replace its bound session bundle and then continue through the existing closed dispatch table. The durable drive remains an API/operator-job action; screening review/decision remains a read projection plus an immutable decision write; Model4/OOS authorization remains driver-owned.

The following would be a stop, not a scope expansion:

1. Rebinding by mutating `Mode.AUDIT_READONLY`, adding any trade/order capability, or constructing tools outside `build_toolset`/`RtbMcpServer`.
2. Reusing a stale adapter closure after changing `campaign`, symbol, period, or evidence dates.
3. Making OOS future-dated, allowing screening opt-in without `funnel-v1`/`execution_fidelity`, or allowing Model4/OOS before the persisted decision.
4. Launching drives directly from MCP, bypassing durable operator-job admission, owned-process supervision, real-tick admission, or the pre-job foreign-terminal refusal.
5. Treating a GET progress/review endpoint as a work dispatcher, except the already documented job-detail reconciliation behavior.
6. Altering the production-path integration test to avoid dispatch or to omit any registered tool.

There is no profile-free product mismatch to resolve: the confirmed slice-1 requirement mirrors the existing profile-bound HTTP campaign contract. `execution_profile_id` remains required and must name a stored profile accepted by the repository's READY/selectable authority; the research-only distinction limits MCP capability registration and does not remove professional profile binding. The implementation must add the ready/selectable exposure without weakening `AUDIT_READONLY`, profile admission, or existing professional guarantees.
