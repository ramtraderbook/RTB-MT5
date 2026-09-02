# Technical Design: One Research Session Through the Human Screening Decision

## Decision summary

Implement the confirmed five slices with seven research-only MCP tools and one durable human authorization fact. MCP remains an adapter over shared campaign creation, live binding, durable drive admission, persisted progress, and screening authorities; it launches no subprocess directly and adds no candidate-readiness or candidate-dossier surface.

The exact new tool set is:

| Trust boundary | Exact tools |
|---|---|
| Read-only research workflow | `list_selectable_execution_profiles`, `get_operator_job_progress`, `get_screening_review` |
| Research workflow mutation | `create_campaign`, `bind_campaign`, `drive_candidate`, `record_screening_decision` |

Add `RESEARCH_WORKFLOW_READ` and `RESEARCH_WORKFLOW_WRITE` capabilities for those two groups and grant both only to `Mode.RESEARCH`. `MODE_CAPABILITIES[Mode.AUDIT_READONLY]` remains exactly `{READ_ACCOUNT, READ_HISTORY, READ_MARKET}`. Registration remains closed through `build_toolset` and `RtbMcpServer`; no trade capability, method, or side registry is introduced.

No schema migration is required. The sole durable human authorization fact is `oos_spend_confirmed`. It is carried unchanged through drive admission, canonical operator-job argv, `intent_sha256`, the orchestrator parser, `CandidateDriveInput`, and the driver. The driver combines that one boolean with `campaign.screening_opt_in` and, for an opted-in campaign, the persisted candidate-scoped screening decision. No second authorization flag, derived authorization bit, or parallel authorization mechanism exists.

## End-to-end data flow

1. MCP lists only execution profiles accepted by the existing READY/selectable repository authority for the requested professional context.
2. MCP creates a profile-bound campaign with an explicit `screening_opt_in` boolean and applies an instant-accurate past-only OOS check before the shared campaign writer.
3. `bind_campaign` builds a complete immutable candidate session bundle, atomically replaces the binding file, and then swaps the live bundle with one non-failing reference assignment while dispatch remains locked.
4. Existing request, authoring, verification, and mint handlers resolve the current bundle after their handler starts under the dispatch lock; `check_prior_attempts` remains campaign-spanning.
5. `drive_candidate` calls shared durable admission. Admission performs all route guards and the attached-terminal precheck before job insertion, persists argv containing `oos_spend_confirmed`, and launches only through the existing supervisor.
6. The orchestrator parses the same boolean and the backend driver rechecks it before any path can spend OOS. At the pre-Model4 checkpoint, opted-in campaigns additionally require persisted `continue`; opted-out campaigns use the same boolean as their explicit human authorization.
7. `get_operator_job_progress` executes a dedicated SELECT-only projection and adds the always-present default report-index URL.
8. `get_screening_review` returns the existing persisted review document without changing any existing field or `report_links`, then adds the same always-present top-level `report_index_url`.
9. `record_screening_decision` writes one actor-bound decision and dispatches nothing. A later drive is required to resume after `continue`; `reject` remains terminal for decisive work.

## Slice 1: profile-bound campaign creation

### Shared authority

Add `backend/src/rtb/campaign_creation.py` as the application seam used by HTTP and MCP:

- `selectable_execution_profiles(conn, request)` derives required windows with `required_evaluation_windows_for_configs`, enumerates stored profiles, and returns a profile only when `ExecutionProfileRepository.get_selectable(...)` accepts it for the exact symbol, period, windows, provenance, and professional authority.
- `create_profile_bound_campaign(conn, request, *, now_fn)` owns `_spec_with_instrument`, `validate_campaign_declaration`, profile-window derivation, fidelity parsing, and the one `CampaignRepository.create(...)` call.
- `require_past_only_oos(oos_end_utc, *, now_fn)` parses the already repository-valid UTC value to an instant and refuses only when that instant is later than the injected current UTC instant.

The past-only rule is instant-accurate, not calendar-day based. An OOS end earlier on the current UTC day is accepted; an equal instant is accepted; only `oos_end > now_fn()` is refused. Date-only and naive values retain the repository's existing contractually-UTC interpretation, while non-UTC offsets remain refused by existing validation. HTTP does not call this MCP-only admission rule, so its contract remains unchanged.

`api/routes/campaigns.py::create_campaign` becomes a thin exception/response adapter over the shared writer. MCP validates with `CampaignCreateRequest`, but its schema and presence check make `screening_opt_in` required with no default. `true` requires canonical `funnel-v1` `execution_fidelity`; `false` forbids any fidelity. `execution_profile_id`, robustness axes, limits, date-first identifier, profile provenance, screening choice, and fidelity remain one transactional write-once creation.

The MCP description states that screening is write-once and correction requires a new campaign, robustness axes are forever pinned at creation, and OOS must be past-only. Existing HTTP authentication, response shape, and `screening_opt_in=false` default do not change.

## Slice 2: immutable live-session binding

### Complete session authority

Add `backend/src/rtb/mcp/session.py` with frozen carriers:

```text
ResearchSessionInfrastructure (process-lifetime)
  conn, approved target, binding_path, registry/settings paths
  workspace_root, kernel_root, report settings, now_fn

ResearchBindingValues (campaign-coupled)
  campaign_id, symbol, period, from_date, to_date
  min_trades, staging_root

LiveResearchSession (one published authority)
  BoundCampaign(row_id, public_id)
  ResearchBindingValues
  AuthoringContext, ResearchRequestContext, VerificationContext
  compile_fn, smoke_fn, diagnostic_fn, VerificationDeps
  report_sink, RunIdentity
```

`build_live_research_session(infrastructure, campaign, *, min_trades, staging_root)` is the sole startup/rebind factory. It:

1. Calls `binding_for_campaign` and retains the canonical `to_date = min(train_end, oos_start - 1 day)` derivation.
2. Parses every binding value and re-runs the complete empty/inverted/OOS-disjointness validation.
3. Builds `BoundCampaign` without retaining a mutable campaign-state snapshot.
4. Builds `ReportWriter` and `RunIdentity`, or both `None` when reporting is disabled.
5. Builds compile, smoke, and diagnostic closures with the exact symbol, period, dates, minimum trades, report sink, and run identity.
6. Builds `VerificationDeps`, `AuthoringContext`, `ResearchRequestContext`, and `VerificationContext`, including `make_usage_fn(conn)`.
7. Returns the frozen bundle only after every constructor succeeds.

This preserves every proven campaign-coupled carrier: bound row/public identity; symbol, period, minimum trades, staging root, and from/to dates; authoring, request, and verification contexts; compile/smoke/diagnostic closure cells; `VerificationDeps`; report sink; `RunIdentity`; and the seven parsed launcher values formerly held in `args.campaign_id`, `args.symbol`, `args.period`, `args.from_date`, `args.to_date`, `args.min_trades`, and `args.staging_root`.

After bootstrap those seven `args` fields are no longer handler authority. Terminal id, DB/registry paths, approved terminal, binding path, workspace/kernel roots, reporting settings, and initial no-binding policy remain process-lifetime infrastructure.

### Dispatch and publication ordering

The startup-built dispatch table and tool schemas remain fixed for the server lifetime. Rebinding never mutates or rebuilds that table. Existing tool lookup remains where it is before lock acquisition, and `list_tools` remains an ordinary read of the stable table; neither operation is moved or coupled to session rebinding.

Every campaign-bound handler receives a `current_session()` resolver. The existing `dispatch` lock is acquired before the handler is called, and the handler resolves the bundle as its first campaign-sensitive action while that lock is already held. Handler closures never retain a fixed campaign context. `check_prior_attempts` deliberately keeps only the process-lifetime `AuthoringWorkspace`, so fingerprint and family-memory results remain cross-campaign.

`bind_campaign` executes as a normal handler under the same already-held dispatch lock:

1. Read the requested campaign and the current bundle's validated `min_trades` and `staging_root`.
2. Build and validate the complete candidate bundle.
3. Prebuild the success response.
4. Call `write_binding(binding_path, candidate.binding.as_file_values())`; its unique temporary file, round-trip validation, and atomic replace preserve the old file on failure.
5. Assign the candidate bundle to the one live-session reference. This assignment performs no validation, callbacks, I/O, allocation, or user code and is the non-failing publish.
6. Return the prebuilt response.

Failures in steps 1–4 leave both old authorities usable. Nothing fallible occurs after successful file replacement and before reference publication. A crash in that instruction-sized interval ends the process; the replaced file selects the new campaign on the next start, so no surviving session observes mixed authority. After publication, existing server-side design ownership checks refuse stale campaign-A designs under campaign B.

## Slices 3 and 4: one authorization fact and durable admission

### Shared drive admission

Add `backend/src/rtb/operator_jobs/admission.py` and extract the existing drive route's complete admission into it. `prepare_candidate_drive(...)` resolves candidate, campaign, terminal, profile, symbol/period, and performs, before any write:

- authoritative pre-OOS state classification and `oos_spend_confirmed` validation;
- research terminal and supported entry-state checks;
- immutable profile-pin and true-walk-forward compatibility;
- M1 capacity and professional-evidence authority checks;
- real-tick admission for all required evaluation windows;
- campaign runtime deadline validation;
- closed argv construction;
- idempotency and active terminal/campaign/candidate convergence rules.

The final admission phase calls a fail-closed attached-terminal guard using `list_terminal_processes` and `same_executable`. A matching process or inventory failure refuses before `OperatorJobRepository.create` and before launch. The guard only reads inventory; it never disconnects, signals, waits for, or kills a terminal. This moves the necessary precheck into drive admission itself rather than exposing a new readiness tool.

`admit_candidate_drive(...)` performs the final exclusivity check, creates the durable job, and invokes injected `launch_job`. Both `api/routes/jobs.py::drive_candidate` and MCP `drive_candidate` use this authority and map typed outcomes to their existing envelopes. HTTP `DriveRequest`, including its default `oos_spend_confirmed=false`, remains unchanged. MCP makes `oos_spend_confirmed` required and describes it as the HUMAN operator's explicit authorization for the single OOS look that must never be inferred.

### Durable authorization carrier

The closed drive argv gains exactly one pair:

```text
--oos-spend-confirmed true|false
```

`operator_jobs/supervisor.py::_DRIVE_FLAGS` admits that one required pair. Canonical lowercase `true`/`false` is included in every new drive's `arguments_json`, and therefore in `_intent_sha256`; idempotency cannot conflate different human authorization values. No report-base argument is added to durable jobs. The child continues to consume the orchestrator parser default.

The orchestrator parser strictly accepts only `true` or `false`, and `CandidateDriveInput` adds one required `oos_spend_confirmed: bool`. `orchestrator.service.drive_candidate` passes it unchanged to `run_candidate_pipeline`. All production construction paths, including autonomous composition, must supply the same field explicitly; none may derive another flag from campaign state.

Add `candidate_states_requiring_oos_confirmation()` to `campaign/states.py`, derived by reverse reachability to `OUT_OF_SAMPLE_PASSED` over `CANDIDATE_TRANSITIONS`, excluding the reached and terminal states. Admission and driver tests enumerate `CandidateState` and consume this production classification instead of copying state names.

### Backend driver boundary

`run_candidate_pipeline` receives required `oos_spend_confirmed`. After validating the authoritative entry state and before invariant pinning, identity work, staging effects, tester dispatch, Model4, or OOS, it refuses every classified pre-OOS state when the boolean is false.

At the existing post-Model1 checkpoint in `_step_optimized`, after persisted selected-point, M1 sensitivity, classic walk-forward, and Monte Carlo evidence is loaded or committed and before legacy true-WFO, funnel winner revalidation, causality, or final OOS, the driver applies one branch:

- If `campaign.screening_opt_in` is true, `oos_spend_confirmed` must be true and the candidate-scoped persisted screening decision must be `continue`. Missing decision returns the established operator-decision pause; `reject` records the existing rejection transition and dispatches no decisive work.
- If `campaign.screening_opt_in` is false, the same `oos_spend_confirmed` must be true. With it, opt-out alone does not block either the legacy profile-bound or funnel route.

Model1 evidence never satisfies either authorization condition. The same boolean is the admission fact and driver fact; there is no duplicated authorization decision.

### SELECT-only progress

Add `backend/src/rtb/operator_jobs/projections.py::operator_job_progress_projection(conn, job_id)`. It uses one explicit `SELECT` over `operator_jobs` and its latest persisted `operator_job_progress` row, returning the established job/progress field names. It does not call `OperatorJobRepository.get`, `reconcile_job`, HTTP detail handlers, recovery, process inventory, or any function that performs writes, transactions, PRAGMA, filesystem access, dispatch, or in-memory workflow mutation.

The MCP adapter adds this always-present top-level field for every returned job:

```text
report_index_url = DEFAULT_REPORT_BASE_URL.rstrip("/") + "/reports/index.html"
```

It does not check whether the reports root or index file exists and does not return a file-index object. Existing HTTP list/detail behavior, including detail reconcile-on-read, remains unchanged.

## Slice 5: persisted screening review and one decision

### One report-base authority

Promote `DEFAULT_REPORT_BASE_URL = "http://127.0.0.1:8010"` into the existing leaf `rtb.reports_root` and export it publicly. Remove the private orchestrator literal. Both orchestrator parser defaults and MCP parser/application defaults import the leaf constant. MCP never imports `rtb.orchestrator.__main__`, and no second backend literal is introduced.

For review and progress, compose the same URL directly from that base:

```text
DEFAULT_REPORT_BASE_URL.rstrip("/") + "/reports/index.html"
```

This URL is always present and is a route declaration, not a filesystem-existence claim.

### Exact screening document

Extract `_screening_review_document`, `_report_links`, and only their supporting persisted-read helpers from `orchestrator/__main__.py` into `orchestrator/screening.py`; the CLI imports the extracted function. The function's existing dossier content, nested `screening_review` content, field names, values, warning strings, continuation-cost text, and `report_links` list remain verbatim. `_report_links` continues to include only existing report files and emits each exact `{file, http}` object in the same order and shape.

The existing private `_candidate_dossier` remains in `api/routes/campaigns.py` and is reused exactly as it is today. There is no candidate-dossier extraction, no `api/projections.py` change, and no new candidate dossier MCP tool.

The MCP review handler calls the shared persisted-read function with `DEFAULT_REPORT_BASE_URL`, then adds one top-level `report_index_url` equal to the URL above. It does not alter or nest-rewrite any existing document field, does not add a conditional `report_index`, and does not invent a file URI for the index. It opens no MT5 connection and performs no measurement, repair, reconciliation, mutation, or dispatch. Absent, malformed, legacy, and unavailable evidence retains the existing truthful representation.

### Immutable decision

The MCP decision handler requires explicit non-empty `actor` and `decision in {continue, reject}`. Its description states that `actor` names the HUMAN operator and must never be invented, inferred, or substituted.

A wrapper first checks `ScreeningRepository.get(candidate.id)`; any already committed row makes every sequential later MCP call fail, including an identical call. With no visible row, it invokes the existing transactional, campaign-owned, screening-opt-in, write-once `ScreeningRepository.record`. Existing transaction-level identical concurrent convergence may produce one row; a conflicting racer fails. The handler constructs no job and invokes no admission, launcher, service, or driver.

`continue` only authorizes a later separately admitted drive. `reject` remains a permanent driver refusal before Model4/OOS and creates no calibration row. Existing authenticated HTTP and CLI decision behavior remains unchanged.

## File-change map

| Files | Expected implementation change |
|---|---|
| `campaign_creation.py`, `api/routes/campaigns.py` | Shared profile/campaign writer and exact-time MCP past-only seam; unchanged HTTP contract. |
| `mcp/session.py`, `mcp/__main__.py`, `mcp/server.py`, `mcp/authoring.py`, `mcp/requests.py`, `mcp/verification.py`, `research_binding.py` | Complete current-session bundle, resolver-based handlers, exact `bind_campaign`, persistence-before-publish. |
| `permissions/capabilities.py`, `mcp/research_workflow.py` | Two research-only capabilities and the exact seven tools. |
| `operator_jobs/admission.py`, `api/routes/jobs.py`, `process_inventory.py` (reuse unless a public helper is necessary) | Shared durable drive admission with every existing route guard and attached-terminal refusal. |
| `operator_jobs/projections.py` | Dedicated one-SELECT MCP job progress projection. |
| `campaign/states.py`, `orchestrator/models.py`, `orchestrator/service.py`, `orchestrator/autonomous.py`, `orchestrator/__main__.py`, `orchestrator/driver.py`, `operator_jobs/supervisor.py` | One boolean carrier in argv/intent/input/driver and the authoritative pre-OOS/backend checks. |
| `orchestrator/screening.py`, `orchestrator/__main__.py`, `reports_root.py`, `mcp/__main__.py` | Verbatim screening projection extraction, one public report-base authority, additive MCP index URL. |
| Focused tests and `test_production_path_integration.py` | Contract, refusal, persistence, race, read-only, and exhaustive real-server proofs. |

Explicitly unchanged: `api/projections.py`, `_candidate_dossier` and candidate-dossier routes, the HTTP readiness route, HTTP request/response defaults, database schema, audit toolset, and all trade/order surfaces.

## Test architecture and strict TDD order

All tests use temporary SQLite databases, binding/report/workspace roots, fake MT5 APIs, injected process inventories, fixed clocks, and fake `launch_job`. They never open or migrate the runtime database, control a runtime terminal, or launch runtime API/MCP/orchestrator/tester processes.

For each slice use RED, GREEN, TRIANGULATE, REFACTOR:

1. **Campaign creation:** selectable versus merely stored profiles; missing/true/false screening; fidelity coupling; date-first ids; HTTP default regression. With injected current UTC noon, prove an OOS end earlier that same day succeeds, an equal instant succeeds, and only a later instant fails.
2. **Live binding:** constructor spies assert every carrier listed above; A→B smoke, diagnostic, and report identity use B; stale design refuses; `check_prior_attempts` still returns A memory; construction and persistence failures preserve A; successful replace precedes publication; concurrent dispatch sees one complete bundle. Assert tool definitions/tool names stay identical across rebind and handlers resolve the bundle only after dispatch has acquired its existing lock.
3. **Authorization:** derive exhaustive cases from `CandidateState`, `CANDIDATE_TRANSITIONS`, and the production classification. Assert argv contains exactly one `--oos-spend-confirmed true|false` pair, intent hashes differ by its value, supervisor grammar accepts it, and parser/input/driver receive that same value. Prove opted-in missing/reject/continue and opted-out false/true behavior at the exact pre-Model4 boundary, including authorized legacy execution and no Model1-based authorization.
4. **Durable drive and progress:** each route guard and attached/inventory-error refusal occurs before job count changes; accepted MCP and HTTP calls converge through the same admission and fake launcher. Under a SQLite authorizer that denies write, transaction, and PRAGMA opcodes, progress succeeds with only SELECT and never reconciles an absent owner. The default index URL is present even with no reports directory.
5. **Screening and decision:** compare the extracted review document and `report_links` by exact equality with the pre-change CLI fixture; verify the MCP response differs only by the additive top-level `report_index_url`; prove the URL remains present without an index file and no file-index object exists. Verify explicit actor, first write, sequential identical/conflicting refusal, allowed identical-concurrent convergence, and zero dispatch.

The opted-in production acceptance test dispatches only through a real `RtbMcpServer`, derives cases from `server.tool_names`, includes all seven new tools and all declaration-only tools, and finishes with exact `set(results) == server.tool_names`. It never calls `rtb.flow.*` directly.

Before the decision, the acceptance test asserts zero candidate-scoped rows in all of:

- `decisive_revalidation_attempts`;
- `professional_stage_attempts` for `winner-revalidation` and `final-oos`;
- `final_oos_owners`;
- `final_oos_bindings`;
- `oos_dispatch_owners`;
- `candidate_backtests` at `out-of-sample`;
- `oos_results`;
- `funnel_calibration_results`.

It also asserts persisted full in-sample/selected-point evidence plus M1 sensitivity, classic walk-forward, and Monte Carlo rows are complete. Recording either decision must leave the OperatorJob count and every decisive/OOS/calibration count above unchanged. `reject` must keep those counts zero on later drive attempts; `continue` must leave them zero until a later drive is separately admitted.

Standing tests retain exact audit capability equality, structural no-trade source scans, HTTP/CLI regressions, and immutable-record checks.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| Authorization is duplicated or inferred | Persist and pass only `oos_spend_confirmed`; driver branches on campaign opt-in and persisted decision without materializing another fact. |
| Past-only validation rejects valid earlier-today data | Compare exact UTC instants and test earlier/equal/later values on one day. |
| Rebind exposes mixed campaign state | Build completely, atomically persist, then make one non-failing reference assignment under the existing dispatch lock. |
| Rebind causes unrelated dispatch churn | Keep the tool table, lookup position, and listing path stable; only handlers resolve the current bundle. |
| Drive bypasses a route or process guard | Put all route checks and the attached-terminal precheck in one shared admission called by HTTP and MCP before insertion. |
| Progress mutates through detail reconciliation | Use a separate explicit SELECT projection and enforce read opcodes with SQLite authorizer tests. |
| Screening response drifts or grows a fabricated file index | Preserve the existing document and `report_links` by exact equality; add only one unconditional HTTP `report_index_url`. |
| Report defaults diverge | Make `rtb.reports_root.DEFAULT_REPORT_BASE_URL` the one backend authority consumed by orchestrator and MCP. |
| Decision write starts work | Keep the handler repository-only and assert job/decisive/OOS counts are unchanged. |
| Audit or no-trade guarantees weaken | Research-only capabilities, closed factory/server registration, exact audit equality, and standing source scans. |

## Rollout, review forecast, and rollback

Deliver the five proposal slices as five work-unit commits/PRs with each slice's tests beside its behavior. No feature flag or migration is needed. Local gates are focused pytest per slice, the exhaustive production-path test, full `pytest`, and `ruff check`.

The implementation remains high review risk. Slices 2 and 4 may exceed the 400-line review budget after one honest work-unit split because their safety tests belong with their code. Under `ask-on-risk`, implementation pauses for approval of bounded `size:exception`s rather than inventing a sixth slice or compressing tests/documentation.

Rollback removes the seven research-only MCP registrations and restores fixed startup contexts while retaining backend authorization checks and all committed immutable campaign, job, evidence, binding, and decision records. Existing HTTP/CLI paths remain available. Never delete immutable rows or down-migrate; active jobs use existing recovery/reconciliation and terminals are never killed. A binding file written by this feature remains valid for the existing next-start loader.

## Feasibility and hard-stop result

The corrected design is not blocked by a repository contradiction. The repository already provides the atomic binding writer, serialized handler dispatch, selectable-profile authority, write-once screening repository, durable operator jobs, closed supervisor grammar, process inventory, persisted Model1 checkpoint, and report-link projection needed by the five slices. The implementation must stop rather than widen scope if any slice would require a second authorization fact, a readiness/dossier tool, progress mutation, an audit/trade capability, direct MCP subprocess launch, stale session closures, or weaker OOS ownership.
