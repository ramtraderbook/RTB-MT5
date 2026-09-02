# Proposal: Complete One Research Flow Without Restart

## Operator outcome

One research-mode MCP session can select a compatible persisted profile, create and bind a campaign with an explicit screening choice, author and verify a strategy, mint its candidate, submit and observe a durable drive, and—on the acceptance path that explicitly opts into screening—reach the persisted pre-Model4 pause, inspect complete report links, and record exactly one immutable human `continue` or `reject` decision without restarting the MCP session.

The flow remains profile-bound and fail-closed. `execution_profile_id` is required and must resolve through the existing READY/selectable authority. The MCP campaign-creation input `screening_opt_in` is also required and has no default: the human must explicitly choose `true` or `false`. `true` requires canonical `funnel-v1` `execution_fidelity`; supplying `execution_fidelity` when `screening_opt_in=false` is invalid. Existing HTTP behavior, including its default `screening_opt_in=false`, remains unchanged.

For an opted-in campaign, no Model4 shortlist revalidation or final OOS work may run before the persisted screening decision, and recording the decision itself dispatches no work. An opted-out campaign is not made permanently undrivable: the backend/orchestrator refuses to cross into Model4/OOS unless the operator supplied the existing explicit authorization required for that path.

## Intent

Remove the current operator break between campaign creation/binding and an already-open MCP session while preserving every professional-evidence, process-ownership, OOS, permission, explicit-authorization, and audit boundary. The change makes one terminal/TUI agent session a complete research control surface through the deliberate human screening decision on the opted-in acceptance path, without forcing screening on campaigns whose human creator explicitly opts out.

## Proposal question round

Product discovery was confirmed by the orchestrator, including the exact five-slice boundary and the corrections in this gatekeeper attempt. This proposal therefore does not reopen those decisions. Fixed assumptions are: profile-bound operation; a required explicit MCP screening choice with no default; canonical `funnel-v1` fidelity only when opted in; past-only OOS; backend/orchestrator enforcement before Model4/OOS; durable operator-job admission; mutation-free SELECT-only progress; complete persisted report links; and one write-once human decision that never dispatches work.

## Scope

This proposal contains exactly the following five implementation slices.

### Slice 1 — Profile-bound campaign creation with an explicit screening choice

- Add research-only MCP discovery of persisted execution profiles that satisfy the existing READY/selectable authority for the requested symbol, period, and required evaluation windows; do not expose merely stored or historically `INCONCLUSIVE` profiles as selectable.
- Add research-only MCP campaign creation using the same validation and write-once contract as HTTP campaign creation.
- Require `execution_profile_id`; the named profile must be schema-valid, provenance-backed, not superseded, and professionally compatible through the existing repository authority.
- Require the MCP input `screening_opt_in` with no default. The human must explicitly submit either `true` or `false`; the tool must not force `true`.
- When `screening_opt_in=true`, require and atomically pin canonical `funnel-v1` `execution_fidelity`. When `screening_opt_in=false`, reject any supplied `execution_fidelity`.
- Preserve the existing HTTP campaign contract unchanged, including its `screening_opt_in=false` default.
- Preserve campaign robustness configuration, limits, public identifier rules, and past-only OOS validation as write-once inputs. A future OOS/incubation interval is refused.

### Slice 2 — Atomic in-session campaign binding

- Add an explicitly authorized research-only MCP bind/rebind action so a newly created or existing campaign can become the active campaign of the same open MCP server.
- Derive the campaign-owned symbol, period, and evidence window through the shared binding rule; keep `to_date = min(train_end, oos_start - 1 day)`, preserve the validated minimum-trade context in the complete bundle, and refuse an empty or OOS-overlapping evidence window.
- Build and validate one immutable live-session bundle before publication. The bundle includes the bound campaign, parsed binding values, authoring and verification contexts, request context, adapter closures, verification dependencies, and report identity.
- Serialize rebind with MCP dispatch. Under the same lock, atomically persist the binding file first and only then perform a non-failing in-memory bundle swap. Any validation, construction, or persistence failure leaves both the live session and prior persisted binding authoritative and usable.
- Ensure every design-keyed tool dereferences the current bundle; no stale campaign, symbol, period, date, adapter closure, or report identity may survive a successful swap.

### Slice 3 — Backend/orchestrator authorization at the pre-Model4 boundary

- Enforce the decisive authorization in the backend/orchestrator before Model4 shortlist revalidation or final OOS, not only in MCP, API, CLI, or UI admission.
- For `screening_opt_in=true`, preserve the persisted screening pause and require a candidate-scoped persisted `continue` decision before Model4/OOS. Missing or `reject` decisions refuse progression.
- For `screening_opt_in=false`, refuse progression into Model4/OOS unless the operator supplied the existing explicit authorization for that path.
- Keep opted-out campaigns drivable when that explicit authorization is present; opting out must not become an unconditional or permanent drive ban.
- Preserve the rule that Model1 evidence is selection/discard evidence only and can never itself authorize Model4/OOS.

### Slice 4 — Durable drive plus strictly read-only progress

- Add research-only MCP surfaces to inspect candidate readiness, submit one candidate drive, and observe its durable operator job through the existing admission, supervision, and persisted progress authorities.
- Submission must use the same durable `OperatorJob` admission and closed orchestrator launch grammar as the HTTP drive action. MCP must not launch the orchestrator, MT5, or a tester subprocess directly.
- Before job creation or launch, preserve profile-pin validation, professional evidence validation, real-tick admission, campaign/candidate/terminal exclusivity, the applicable screening or explicit-authorization requirements, and explicit refusal when a foreign or already-attached MT5 process would block the drive. Never kill a terminal.
- For the opted-in acceptance path, the drive may execute only Model1 full in-sample, shortlist selection, M1 sensitivity, classic walk-forward, and Monte Carlo from persisted M1 evidence before persisting and returning the screening pause.
- Preserve idempotent robustness replay: a later authorized drive reuses committed pre-Model4 evidence rather than measuring it again.
- The new MCP progress tool is strictly read-only and SELECT-only. It may reuse the existing progress projection shape, but it must not call or reproduce the existing operator-job detail reconcile-on-read behavior, write lost/error evidence, repair state, dispatch work, or mutate any database, file, process, or in-memory workflow state.
- Existing HTTP progress/detail behavior remains unchanged, including the existing detail endpoint's documented reconciliation behavior; that exception does not apply to the new MCP progress tool.
- Preserve existing HTTP drive contracts and defaults. In particular, do not add a new report-base override to the durable job contract; child reports continue to use the orchestrator's existing default unless a separate future change explicitly redesigns that contract.

### Slice 5 — Screening review and one immutable human decision

- Add a research-only MCP screening review projection for an opted-in candidate paused before Model4.
- Reuse persisted evidence only: M1 summary, selected point, sensitivity, classic walk-forward, Monte Carlo, calibration warnings, continuation cost, and screening status. Review must not connect to MT5, rerun, repair, reconcile, mutate, or dispatch work.
- Return the complete existing report-link contract for each available report: durable `file://` links and HTTP links rooted at the established report-base default, plus the report index where applicable.
- Report absent, malformed, legacy, or unavailable evidence truthfully; never synthesize a report, path, metric, or successful gate.
- Add a research-only MCP decision action that records exactly one candidate-scoped human `continue` or `reject` decision with an explicit actor.
- Reuse the existing transactional, campaign-owned, screening-opt-in, write-once repository contract. Only an identical concurrent replay may be idempotent; a conflicting second decision is refused.
- Recording either decision dispatches no job and performs no Model4/OOS work.
- `reject` permanently prevents Model4 work and creates no calibration row. `continue` only authorizes the next separately admitted durable drive to resume from the pause.
- Preserve the existing authenticated HTTP decision route and CLI decision/review behavior unchanged.

## End-to-end acceptance path

1. In one open research MCP session, list compatible READY/selectable profiles.
2. Create a profile-bound campaign by explicitly choosing `screening_opt_in=true` and supplying canonical `funnel-v1` `execution_fidelity`; use past-only windows.
3. Atomically bind that campaign in-process and continue using the same session.
4. Use the existing request, prior-attempt, authoring, compile, static, smoke, semantic, and mint tools to produce one candidate.
5. Inspect readiness, submit through durable operator-job admission, and observe completion through the SELECT-only MCP progress tool at the persisted pre-Model4 screening pause.
6. Inspect the full persisted screening document and every available file/HTTP report link.
7. Prove that no Model4 shortlist revalidation, Model4 OOS dispatch, OOS result, or calibration row exists before a decision.
8. Record one immutable actor-bound `continue` or `reject` decision and prove that this write launches no work.
9. For `continue`, only a later separately admitted drive may begin Model4 work; for `reject`, no later drive may do so.
10. Separately prove the opt-out contract: MCP creation accepts an explicit `screening_opt_in=false` only without `execution_fidelity`, and the backend/orchestrator refuses Model4/OOS without explicit operator authorization while permitting the opted-out campaign to remain drivable when that authorization is supplied.

The production-path integration proof must continue to dispatch through `RtbMcpServer` and satisfy the exhaustive `set(results) == server.tool_names` contract, including all newly registered tools and the existing declaration-only tools. It must not bypass MCP by calling `rtb.flow.*` directly or narrow the registered-tool assertion.

## Preserved invariants and hard stops

- The structural no-trade invariant remains absolute: no trade/order-mutation method, capability, tool, or construction path is added.
- `Mode.AUDIT_READONLY` remains unchanged. It neither sees nor executes any of these research mutations, ignores the active research binding as today, and retains its existing read-only toolset.
- Tool registration remains closed through `permissions.factory.build_toolset` and `RtbMcpServer`; no side registration path is introduced.
- MCP campaign creation requires an explicit boolean `screening_opt_in` with no default. Screening and its fidelity remain creation-time-only and write-once; canonical fidelity is required only for opt-in and is forbidden for opt-out.
- `execution_profile_id` remains mandatory and must be READY/selectable for the campaign's exact professional context.
- Campaign declarations, robustness pins, profile provenance, research evidence, OOS ownership, screening decisions, and other existing write-once records remain immutable.
- The new MCP progress tool is SELECT-only and mutates nothing. It does not use reconcile-on-read detail behavior. Screening review is likewise read-only and dispatches no work.
- Existing HTTP operator-job detail reconciliation remains unchanged and is not generalized into MCP progress.
- Drive creation remains durable and supervised. No MCP direct subprocess path, admission bypass, ownership bypass, recovery shortcut, or terminal kill is permitted.
- Model1 evidence remains selection/discard evidence only. Opted-in campaigns require persisted `continue` before Model4/OOS; opted-out campaigns require explicit operator authorization and remain drivable when it is present.
- A screening decision record alone never starts Model4/OOS.
- Existing HTTP route contracts, authentication behavior, screening default, loopback/report defaults, and default ports remain unchanged.

Any implementation that requires weakening one of these statements is blocked rather than an expansion of this proposal.

## Non-goals

- No trade execution, order mutation, demo/real position control, continuous audit, or System B expansion.
- No new behavior or tools for `Mode.AUDIT_READONLY`.
- No profile-free campaign creation, profile capture, profile repair, or acceptance of non-selectable stored profiles.
- No forced screening opt-in, default MCP screening choice, fidelity on opted-out campaigns, or change to the HTTP default.
- No unconditional ban on driving opted-out campaigns when the required explicit operator authorization exists.
- No amendment of campaign screening, execution fidelity, robustness configuration, profile binding, OOS evidence, or a recorded screening decision.
- No future-dated OOS, incubation workflow, extra OOS look, or use of OOS information during authoring or Model1 screening.
- No automatic human decision, inferred actor, default `continue`, decision overwrite, or decision-triggered drive.
- No direct MCP orchestration subprocess, MT5 process ownership, tester launch, offline recovery, or bypass of durable operator jobs.
- No mutation, reconciliation, repair, or dispatch hidden behind the new MCP progress or screening-review tools.
- No change to the existing HTTP campaign, drive, report, screening review/decision, progress/detail, or CLI defaults; no new report-base persistence policy.
- No redesign of authoring, verification, minting, screening algorithms, shortlist policy, robustness gates, calibration policy, reporting formats, or terminal process ownership.
- No requirement that one session continue through Model4/OOS or approval; the promised uninterrupted acceptance outcome ends after recording the screening decision.
- No production implementation or tests in this proposal phase.

## Affected areas

| Area | Proposed impact |
|---|---|
| `backend/src/rtb/mcp` | Research-only profile/campaign, live-binding, readiness/drive/progress, screening-review, and decision tools; immutable session-bundle dispatch |
| `backend/src/rtb/permissions` | Closed research capability/tool mapping only; audit mapping unchanged |
| `backend/src/rtb/research_binding.py` | Reuse the canonical campaign-derived evidence window and atomic file replacement |
| `backend/src/rtb/api` application services/routes | Share existing validation and durable-job authorities without changing HTTP contracts, defaults, or detail reconciliation behavior |
| `backend/src/rtb/storage` | Reuse campaign, profile, operator-job, progress, evidence, and screening repositories; progress reads are SELECT-only; add persistence only if later design proves it necessary |
| `backend/src/rtb/operator_jobs` and `orchestrator` | Preserve durable admission, closed argv, ownership, explicit authorization, screening pause, replay, and pre-Model4/OOS enforcement |
| `backend/src/rtb/reporting`, `reports_root.py` | Reuse persisted screening projection and complete file/HTTP link conventions |
| `backend/tests/test_production_path_integration.py` and focused contract tests | Future proof of exhaustive MCP dispatch, explicit opt-in/out validation, atomic rebind, durable pause, SELECT-only progress, links, immutability, and authorization boundaries |
| Operator documentation | Replace the restart-only campaign workflow for this research path after implementation |

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| MCP silently forces screening or invents a default | Require an explicit boolean and test both values; require canonical fidelity only for `true` and reject it for `false` |
| Opt-out accidentally bypasses Model4/OOS authorization or becomes permanently blocked | Enforce the existing explicit authorization at the backend/orchestrator boundary and prove both refusal-without and drivability-with authorization |
| A live rebind mixes old and new campaign state | Publish one prevalidated immutable bundle under the dispatch lock; never mutate contexts or closure inputs piecemeal |
| The binding file changes but the live server does not, or vice versa | Persist atomically before a non-failing in-memory swap while dispatch is serialized; leave both old authorities intact on any earlier failure |
| A new MCP drive bypasses durable safety checks | Route submission through the same operator-job admission, closed launch grammar, ownership, real-tick, and foreign-terminal refusal authorities |
| Model4 or OOS runs before required authorization | Keep the decisive screening/opt-out authorization in the backend/orchestrator and prove absence of unauthorized dispatch/results/calibration |
| Progress observation mutates job state through existing detail reconciliation | Implement the MCP progress projection as a separate SELECT-only path; do not invoke or reproduce reconcile-on-read behavior |
| A stale report base produces incomplete links | Keep the established default and emit both file and HTTP forms from the shared report-root/link rules |
| Tool registration weakens audit mode or proof coverage | Register only through the capability factory, keep audit tool names unchanged, and retain exhaustive dispatch equality in the production proof |
| Conflicting decisions corrupt the audit trail | Reuse the transactional write-once screening repository and permit only identical replay |

## Rollback

Remove or disable the new research-only MCP tool registrations and restore next-start-only binding behavior, while retaining the existing HTTP/CLI workflows and existing backend/orchestrator authorization rules. Preserve every campaign, profile pin, binding file, operator job, report, evidence row, and screening decision already committed; immutable records are never deleted or rewritten during rollback.

Because the new MCP progress tool is SELECT-only, rollback requires no progress-side data repair. If persistence changes are eventually required elsewhere, rollback is an offline restore from a verified backup and never an in-place down-migration. Any active durable job is reconciled through the existing ownership/recovery policy rather than killed or rewritten.

## Success criteria

- [ ] One open research MCP session completes the stated create/bind/author/verify/mint/drive/progress/review/decision acceptance path without restart.
- [ ] MCP campaign creation requires an explicit `screening_opt_in` boolean with no default and accepts both `true` and `false`.
- [ ] `screening_opt_in=true` requires canonical `funnel-v1` `execution_fidelity`; `screening_opt_in=false` rejects `execution_fidelity`.
- [ ] Existing HTTP campaign behavior remains unchanged, including the default `screening_opt_in=false`.
- [ ] Campaign creation requires a repository-accepted READY/selectable `execution_profile_id`, write-once configuration, and past-only OOS windows.
- [ ] A successful live rebind swaps every campaign-coupled value and closure atomically; every failed rebind leaves the prior live and persisted binding usable.
- [ ] Existing design-keyed authoring, verification, and minting tools operate against the newly bound campaign in that same session.
- [ ] The backend/orchestrator refuses an opted-in campaign before Model4/OOS without persisted `continue`, and refuses an opted-out campaign there without explicit operator authorization.
- [ ] An opted-out campaign remains drivable when the required explicit operator authorization is supplied.
- [ ] Candidate drive admission creates and supervises a durable operator job only after all existing profile, real-tick, exclusivity, authorization, and MT5-attachment checks pass.
- [ ] The opted-in candidate reaches a persisted pause after complete Model1 screening evidence and before any Model4 shortlist revalidation or OOS dispatch.
- [ ] The new MCP progress tool uses only SELECT queries, returns the intended persisted projection, and performs zero reconciliation, writes, repairs, dispatches, process actions, or other mutations.
- [ ] Screening review returns persisted evidence and all available `file://`, HTTP, and index report links without measurement, reconciliation, mutation, or dispatch.
- [ ] Exactly one actor-bound `continue` or `reject` decision can be recorded; a conflicting replay fails and recording never launches work.
- [ ] Before the opted-in decision, acceptance evidence proves zero Model4 attempts, zero final OOS dispatch/results, and zero calibration rows for the candidate.
- [ ] `reject` leaves Model4/OOS permanently undispatched; `continue` requires a later separately admitted drive before any resume.
- [ ] `Mode.AUDIT_READONLY`, existing HTTP/CLI behavior and defaults, all write-once contracts, and the structural source-scan no-trade guarantee remain unchanged.
- [ ] The production-path integration proof dispatches every registered MCP tool and retains exact equality with `server.tool_names`.
