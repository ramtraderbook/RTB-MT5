# EURUSD unattended pilot acceptance handoff

**Status: PROPOSED.** Runtime remains forbidden until coordinator approval. Technical execution, evidence validity, research outcome, and economic interpretation are separate judgements; the present state for all four is `not_reached`.

## Acceptance matrix

| Area | Pass requires | Stop / non-claim |
|---|---|---|
| Technical execution | One initial durable drive, at most one **PILOT POLICY** native replacement, frozen inputs, and owner/job lifecycle evidence. | No API cancel/stop exists. Outside native authority: stop admission/escalate; do not claim cancellation. No strategy quality claim. |
| Evidence validity | Fresh coverage/profile/tick/cost evidence, EURUSD-specific prior-attempt/OOS exposure evidence, valid all-past geometry, and matching frozen identities. | Missing, stale, conflicting, cross-asset-inferred, or unbound evidence is invalid/incomplete. |
| Research outcome | Persisted candidate state and valid bound OOS evidence only. `oos_passed` and `oos_failed` are results; pre-OOS rejection is reported at its real stage. | Job state/heartbeat/liveness alone is not a research conclusion. |
| Economic interpretation | Valid evidence plus disclosed costs, search context, sample/dependence/selection limits, and a justified comparison. | Never establishes profitability, market realism, statistical confidence, or deployment readiness. |

## Required evidence inventory

| Evidence | Required content |
|---|---|
| Coordinator authorization | Resolves the manifest from `PROPOSED`, separately authorizes creation/runtime, and preserves the decision record. |
| Coupled professional capture + campaign creation | `--capture-professional` has two effects—profile capture, then campaign creation—and requires both `professional_capture_authorized` and `campaign_creation_authorized` before invocation. It is not transactional and has no rollback claim; capture-only invocation is not safe. Exact EURUSD broker/server, terminal/build, Models 1/4, coverage/missing ranges, costs, and windows are retained. |
| `desatendido` creation record | `screening_opt_in=false`; fixed OOS, predeclared profile `funnel-v1`, profile/config/promotion/limits/prior-attempt disposition; divergence policy is STOP. Omitting `execution_fidelity` atomically pins canonical `funnel-v1`; `null`, malformed input, or a profile conflict is refused. A historical absent pin stops before tester dispatch and is never repinned. Any missing decision means the coupled command was forbidden. |
| Historical guard | Authorized read-only EURUSD prior-attempt query and OOS exposure/reservation evidence before exploration. |
| Time evidence | Persisted campaign creation time and campaign-age deadline; durable initial-job admission time and independent 24-hour pilot horizon / 12-hour escalation threshold; durable job creation/start and elapsed telemetry. |
| Job/progress evidence | Stage, job/candidate IDs, heartbeat, persisted progress sequence/value/time, separate retry/recovery counts, remaining pilot-policy budget, blocker, diagnostics, and both 1800-second watchdog stall values plus frozen-or-unresolved sample value. |
| Decisions | Per-drive `oos_spend_confirmed=true` after creation-time decision and runtime authorization. No screening decision. Divergence incident stops. |
| Result evidence | Candidate state and bound OOS identity where reached; reports supplement but never replace it. |

## Pause, stop, recovery, and clock semantics

- Campaign age starts at persisted campaign creation. Current durable admission derives its deadline from that creation time plus campaign `max_campaign_runtime_seconds`.
- The independent 24-hour pilot-observation horizon starts at durable initial-job admission. The 12-hour observation/escalation threshold shares that origin; neither extends campaign age or authorizes cancellation.
- Job elapsed starts at durable job creation/start and is telemetry only; it neither grants another 24 hours nor resets either other clock.
- Current watchdog stall authority applies only to persisted progress in `MT5_EXECUTION` (`mt5_stall_seconds=1800`) and `INDEPENDENT_TICK_EVIDENCE` (`tick_stall_seconds=1800`), with a frozen `sample_seconds`. This manifest leaves `sample_seconds` unresolved, so no watchdog configuration is assumed. A heartbeat alone is not useful progress or its predicate.
- For all other stale/no-progress/deadline/drift/resource conditions: stop admission, preserve evidence, await bounded native deadline/reconciliation, and escalate. Do not launch another job, invent cancellation, or PID-signal.
- There is no API cancel/stop endpoint. Native owner/job lifecycle is the only orderly-termination mechanism where it applies.
- One supported failed-drive replacement is **PILOT POLICY**, not an API limit. Current code can represent a contiguous recovery chain; this pilot caps total durable drive jobs at two.

## `not_reached` semantics

| Upstream condition | Downstream status |
|---|---|
| Manifest remains `PROPOSED` / no coordinator approval | Capture, creation, authoring, admission, OOS, recovery, reports: `not_reached`. |
| Any unresolved unattended decision or either missing coupled-command authorization | Capture/campaign creation and everything downstream: `not_reached`. |
| Preflight/coverage/prior-attempt stop | Candidate/job/OOS/recovery: `not_reached`. |
| Divergence incident | Further dispatch, recovery/replacement, OOS if not already bound, and economics: `not_reached`; incident is a stop record. |
| Pre-OOS rejection | OOS and later stages: `not_reached`; actual rejection stage is reported. |
| OOS evidence exists but is invalid | Research/economics: `inconclusive`, not `not_reached`. |

## Final report template

```markdown
# EURUSD unattended pilot — final handoff

## Status
- Manifest/coordinator authorization: <PROPOSED | authorized reference>
- Technical execution: <passed | failed | stopped | not_reached>
- Evidence validity: <valid | invalid | incomplete | not_reached>
- Research outcome: <oos_passed | oos_failed | rejected_before_oos | inconclusive | not_reached>
- Economic interpretation: <bounded_observation | not_established>

## Frozen identity and creation-time decisions
| Field | Value | Evidence reference |
|---|---|---|
| Commit / registry / profile / data / cost digests | <value> | <ref> |
| Campaign / design / candidate / job | <values> | <ref> |
| Coupled-command authorizations: `professional_capture_authorized` and `campaign_creation_authorized`; `desatendido` decisions including `screening_opt_in=false` | <values> | <ref> |
| Predeclared profile `funnel-v1` / creation-time persisted campaign pin | <values or STOP> | <ref> |
| EURUSD terminal/build/server and windows | <values; all past> | <fresh capture ref> |

## Clocks, observation, and job evidence
| Campaign creation / 24h deadline | Initial-job admission / 24h observation horizon / 12h escalation | Job elapsed | Watchdog-applicable progress | Action |
|---|---|---|---|---|
| <utc / utc> | <utc / utc / utc> | <duration> | <phase + mt5/tick/sample policy, or not applicable> | <native action or stop admission/escalate> |

## Progress and budgets
| Stage | Job/candidate ID | Heartbeat | Last persisted real progress | Identity/execution/recovery counts | Remaining policy budget | Blocking reason |
|---|---|---|---|---|---|---|
| <stage> | <id> | <utc/null> | <sequence/value/time> | <separate counts> | <values> | <reason/null> |

## Evidence and result
- Fresh capture / EURUSD prior-attempt query / OOS binding: <status + references>
- Divergence: <none | incident stopped pilot; no continuation decision>
- Candidate state and bound OOS evidence: <exact persisted facts>
- Downstream items not run: <explicit `not_reached` list>

## Economic interpretation and recommendation
<If evidence is valid, state costs and limits without a profitability claim; otherwise `not_established`. Preserve evidence and name only a separately authorized next action.>
```
