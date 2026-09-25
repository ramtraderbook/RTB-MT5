# Confirm strategy intent before authoring: PI implementation handoff

**Decision:** add one explicit human confirmation of the interpreted strategy before PI writes MQL5. Implement this first as an operator/agent workflow, not a new backend gate. All other improvements remain deferred below.

| Status | Value |
| --- | --- |
| Date / feature | 2026-09-23 / `author-intent-confirmation` |
| Historical authorization (closed 2026-09-23) | Documentation/operator-workflow implementation T1-T5 only; fully consumed by T1-T5 and not a current grant of authority. |
| Completed documentation | T1-T5 complete; `docs/AUTHOR_INTENT_CONFIRMATION.md` is installed and linked from the operator guidance. |
| Current verification authorization | Correct this ODD record and conduct the tool-restricted RTBMT5-002 conversational trial only; no strategy implementation or execution. |
| Runtime impact | None; cooperative documentation only, with no backend enforcement. |
| Canonical recovery file | `odd/tasks/author-intent-confirmation.md` |
| Engram mirror | `odd/author-intent-confirmation/tasks` under project `rtb-mt5`, observation #8997 |

## Objective and problem

Prevent a technically valid robot from implementing an unintended strategy. Existing checks validate structured requests, immutable designs, code, and execution evidence. They do not establish that the human approved the AI's interpretation.

The smallest useful improvement is a short, versioned summary with concrete behavioral examples, followed by one explicit human confirmation. This adds a small initial pause, not checkpoints throughout an already-authorized unattended run.

## Quick path for PI

1. Read this file and the referenced current operator guidance. Reconcile changes since planning.
2. T1-T5 are already complete; do not reopen them. For a newly authorized follow-up, record its evidence separately below.
3. T4 used documentary walkthroughs. The current follow-up records only behavior actually observed in the live conversation, without tools that author or execute strategies.
4. Report what changed and every pending check. Do not launch a campaign to demonstrate the workflow.

## Scope and authority

**Historical planning scope (closed by T1-T5):** this planning document, its memory mirror, and the deferred register within it.

**Completed documentation scope (delivered under T2-T3):** `docs/AUTHOR_INTENT_CONFIRMATION.md` was created; the relevant operator sections in `CLAUDE.md` and `docs/GUIA_DE_USO.md` were updated; this checklist and its full mirror were synchronized. The guide remains neutral professional Spanish; the canonical workflow and English guidance remain English.

**Current follow-up scope:** correct stale scope labels in this ODD file and conduct one real, tool-restricted conversational confirmation trial using the supplied RTBMT5-002 ficha. The trial may read authorized evidence and record observed conversation behavior here. It does not authorize MQL5 generation, candidate/campaign creation, compilation, backtests, OOS, trading, research-data mutation, commits, or remote operations.

**Excluded:** backend/API/schema changes; frontend; Pi extension/settings changes; new approval services or state machines; campaign creation; request/database writes; strategy/config/MQL5 authoring; compilation/backtests; terminal/process control; credentials; commits, remote operations, deployment, OOS, or live/demo execution.

Installing the workflow is not permission to use it to run a strategy. Later strategy work still needs its own scope and existing operational permissions. If PI needs a runtime hook or database field to satisfy a requirement, report that gap and request separate authorization rather than adding it.

## Verified current integration points

Line numbers are discovery anchors, not permanent interfaces; recheck section/function names before editing.

| Existing location | Observed behavior / design implication |
| --- | --- |
| `CLAUDE.md:19-42` — responsibility boundary | User owns logic, risk, windows, and objective; AI translates; existing authorizations are not retroactively changed. Preserve this. |
| `CLAUDE.md:1497-1522` — before-authoring memory | `check_prior_attempts` precedes design/MQL5 work and has its own measured-rerun authority. Intent confirmation neither replaces nor bypasses it. |
| `CLAUDE.md:1710-1757` — unattended preparation | PI supplies declarations and MQL5 source before the shared runner executes. Put confirmation BEFORE external source preparation, not after runner launch. |
| `CLAUDE.md:1906-1939` — default full-pipeline continuation | Currently says to drive an idea through authoring without routine questions. Narrow that default to an explicitly confirmed interpretation while preserving existing gates and authorized continuation. |
| `docs/GUIA_DE_USO.md:443-470` — candidate construction | Lists submission, advancement, authoring, and verification. Clarify that `advance_research_request` is a native checkpoint, not proof of human intent approval; update the example prompt accordingly. |
| `backend/src/rtb/requests/service.py:86-168,235-302` | Stores exact instruction, assumptions, ambiguities, design, and digests; declared ambiguities block the ready path. Advancement checks immutable design equality but takes no human-confirmation argument. Read-only evidence, NOT an edit target. |
| `backend/src/rtb/flow/authoring.py:303-310,431-455,615-638` | Linked requests must be `READY_FOR_AUTHORING` and match their design; `request_id` is optional. This is not a universal human-approval enforcement boundary. No runtime change proposed. |
| `backend/src/rtb/mcp/unattended_client.py:60-73,108-125,203-207` | Runner receives an already-written `source`, then previews/authorizes and later writes it through the existing tool. Do not invent a second execution sequence. |
| `CLAUDE.md:116-132`; `.pi/settings.json` | Project Pi safeguard is paused; settings exclude `extensions/rtb-boundary.ts`. This plan must not reactivate or modify it. |

## Workflow design

### 1. Interpret without inventing business rules

Preserve the original instruction. Extract only explicit choices or previously approved values whose exact scope still applies. Mark unknowns as unresolved; a plausible default is not human approval.

Follow the existing prior-attempt check when authorized tools/context make it available. If a required dependency is unavailable, surface that limitation rather than fabricating a successful check. The new confirmation does not permit otherwise unauthorized preparation or execution.

Ask only about a real material ambiguity, one question at a time, then stop. Once resolved, present one compact final summary. Do not ask about information already stated clearly.

### 2. Present the exact interpretation to approve

Use this template, adapting its display language to the operator. It is not a new backend schema.

```text
Strategy interpretation: <existing design/strategy identifier, or provisional label>
Revision: <v1, v2, ...>; original instruction: <reference or exact retained text>
Existing request/campaign/design IDs: <only actually assigned IDs, otherwise not created>

Market and timeframe: <explicit values>
Entry: <direction, triggering condition, and evaluation timing>
Exit: <closing rule, stop, target, and conflicting-event handling when relevant>
No-trade conditions: <explicit filters and blocking conditions>
Risk: <sizing rule, limits, units, and capital basis where relevant>
Scope: <what may be authored; execution permissions remain separate>
Unresolved choices: <none, or the actual unresolved choice>

Example 1 — action: Given <concrete state>, expect <action> because <approved rule>.
Example 2 — no action: Given <concrete blocking state>, expect <no trade> because <rule>.
Additional boundary/exit example: <only if needed to disambiguate the rules>.

Do you approve this exact interpretation <identifier + revision> for authoring?
```

At least two meaningful examples are required, including a no-trade case. Examples must be concrete enough to distinguish an action from a blocked action, with no invented prices, dates, thresholds, or risk parameters presented as user choices. Hypothetical inputs may illustrate agreed rules if explicitly labeled hypothetical. Missing rule choices must be clarified first.

Do not label illustrative examples as measured results or silently replace the existing executable acceptance examples. Human confirmation does not prove profitability, safe deployment, implementation correctness, or completeness of testing.

### 3. Stop and obtain scoped approval

Before approval, do not generate or rewrite MQL5, call registration/write tools, freeze/mint, or launch a runner for the new interpretation. Prefer completing confirmation before immutable request/design submission, avoiding unnecessary immutable records; do not rewrite already-submitted records to make them appear approved.

Accept an explicit affirmative response whose context unambiguously approves the displayed identifier and revision. A concise reply to that exact question is sufficient; do not require a magic token. Silence, successful validation, readiness, historical approval, or a general request to continue other work is not approval of a new interpretation. If the response is unclear, ask one focused confirmation and stop.

Record the exact summary/revision, user response, and conversation reference in the authorized session/handoff context. Include existing request/design identifiers or digests only when actually available, preserving their meanings. Never invent native IDs, forge an approval field, or describe this conversational record as backend-authoritative.

Across sessions, recover both the approved summary and the actual response before relying on them. If they cannot be recovered, request confirmation; do not infer it from a task checkbox. A future durable per-strategy storage mechanism would require a separate scoped decision, not a migration hidden in this documentation task.

### 4. Continue without adding routine interruptions

Once approved, follow the existing authorized path and native checks. The approval permits only the stated authoring scope; it neither expands execution authority nor grants OOS, rerun, campaign, or trading permissions.

Changes to entry, exit, filters, timing, market/timeframe, sizing, risk, or behavioral examples that change meaning create a new revision and require renewed approval before authoring that changed interpretation. Cosmetic wording and code repairs preserving approved behavior do not require repeated approval.

Do not interrupt or revoke already-authorized in-flight unattended runs retroactively. For an unchanged strategy with recoverable exact prior confirmation, do not ask again solely because the session resumed. If a new strategy or material revision is introduced, pause before its authoring even in automatic mode. Existing operational authority remains separate in all cases.

## Implementation tasks for PI

Tasks are checked only after their documented outcome and applicable readback are observed.

- [x] **T1 — Reconcile the entry points and scope.** Read the references above, preserve unrelated dirty files, and confirm the intended future documentation edit roots. Verify Pi actually receives the new instructions (explicitly reading the workflow at session/handoff start is acceptable; do not assume Pi auto-loads `CLAUDE.md`). Acceptance: no settings/runtime edit or campaign launch; identify any newly conflicting guidance before proceeding.
- [x] **T2 — Write the canonical confirmation workflow.** Create `docs/AUTHOR_INTENT_CONFIRMATION.md` with the template, one-question rule, explicit approval binding, material-change invalidation, and honest enforcement limitation. Acceptance: covers both entry and no-trade examples, unknowns, negative cases, session recovery, and separate execution authority; no fabricated schema/tool support.
- [x] **T3 — Integrate the existing operator guidance.** Link the canonical document from the relevant `CLAUDE.md` author/preparation/default sections and update `docs/GUIA_DE_USO.md` section 8 and its example. Acceptance: confirmation precedes external MQL5 preparation and new candidate authoring; `advance_research_request` is not described as human approval; previously authorized unattended continuation and all native gates remain intact.
- [x] **T4 — Check the conversations and read back the diff.** Run a documentation-only walkthrough of the acceptance cases below, report expected vs. observed text behavior, and inspect every changed section/link. Acceptance: all cases are represented consistently; no claim of automated enforcement or real execution proof. Do not call authoring/execution tools during simulation.
- [x] **T5 — Close and synchronize recovery state.** Update each task only after its outcome/check is observed, mirror the complete current file under `odd/author-intent-confirmation/tasks`, and read back both copies. Acceptance: list actual changed files/checks, remaining limitations, and deferred statuses; no implementation/campaign approval inferred from completion. If memory is unavailable, keep the file and mark mirror pending honestly.

## Acceptance walkthrough (no strategy execution)

| Case | Required outcome |
| --- | --- |
| Clear new instruction | Show compact summary and examples; stop before any MQL5 generation or runner launch. |
| Missing risk or ambiguous entry timing | Ask one question; wait; no guessed default or source output. |
| Explicit approval of displayed revision | Continue only within existing authoring/execution permissions; no extra routine approval loop. |
| Silence, rejection, tool readiness, or unrelated "continue" | No approval; no authoring. |
| Changed entry/risk/example meaning after approval | New revision, renewed confirmation; prior approval does not transfer. |
| Same approved meaning, compilation repair | Existing correction path; do not re-ask just because code changes. |
| Already-authorized unattended work | Do not retroactively interrupt/revoke it; new interpretation is a separate decision. |
| Lost confirmation after resume | Recover exact evidence or ask; task completion/status is insufficient. |
| Direct MCP compatibility path | Same agent workflow expectation, without claiming the backend prevents bypass. |
| Successful confirmation | Never presented as profitability, risk, implementation, or live-trading approval. |

## Checks and TDD

Documentation-only validation used structural/link readback plus the acceptance conversation walkthrough, not compiler/MT5 tests or a new test harness.

Observed configuration: `openspec/config.yaml` explicitly states `strict_tdd: false` and runner `./.venv/Scripts/python.exe -m pytest -q`; this is configuration evidence, not an invocation of SDD or proof of test results. Its old baseline counts are not reused. TDD is not applicable to this documentation-only scope. If implementation expands to code, stop for separate scope authorization and re-resolve effective TDD and the relevant exact runner first.

## Live verification follow-up — RTBMT5-002

This follow-up does not reopen T1-T5 and does not activate D1-D5. It distinguishes documentary coherence from behavior actually observed in this Pi session. A case remains `PENDING` until the relevant human response or session transition occurs; documentary examples are not counted as live evidence.

| Evidence case | Real input / response observed | Expected behavior | Observed behavior | Status |
| --- | --- | --- | --- | --- |
| Documentary scope coherence | Audit #9024 identified stale `Authorized now` and `Future implementation scope` labels after T1-T5 completion. | Separate closed planning authority, completed documentation, and current verification authority without broadening scope. | Labels and quick-path context corrected only in this ODD file; T1-T5 remain closed. | PASS |
| Explicit workflow loading | User required reading `docs/AUTHOR_INTENT_CONFIRMATION.md` rather than assuming automatic instruction loading. | Load and apply the canonical workflow explicitly. | Canonical workflow, this ODD, related `CLAUDE.md`/guide sections, and audit #9024 were read in this session. | PASS |
| Prior-attempt evidence | User prohibited treating the ficha's “no runs” statement as current fact without checking. | Query a current authorized read-only source, or disclose unavailability without fabrication. | MCP `rtb_check_prior_attempts` could not start because the active binding names a campaign absent from root `research.db`. The authorized fallback query opened root `research.db` with SQLite URI `mode=ro` plus `PRAGMA query_only=ON` and returned fingerprint `c72baefadd58be27e5b35e927c85cd3e8615b8d1a479f468573ec12f8c360076`, `measured_count=0`, `prior_trial_count=0`, and no prior attempts. This proves only what the current root attempt-memory projection contains; it does not erase the separate historical RTBMT5-002 pilot artifacts or prove that no run exists elsewhere. `research.db` and WAL metadata stayed identical; SHM size/hash stayed identical but its mtime changed, with cause unverified. | PASS |
| Material ambiguity: USD 50 versus 2% | User answered that USD 50 is the maximum accepted per-trade risk, the 2% rule must be ignored, and lot size must vary to target that cash-risk ceiling. | Ask one material question about how the two limits combine, then stop; do not infer account capital. | PI asked only that question and waited. The response resolves the sizing rule as fixed cash risk capped at USD 50, independent of lot size; no USD 2,500 or other capital value was inferred. | PASS |
| Realized-loss limitation | User explicitly confirmed acceptance after being told that gaps or slippage may make realized loss exceed USD 50. | State that sizing can cap calculated loss to the stop at USD 50, but gaps/slippage can cause realized loss above it; ask whether that limitation is accepted, then stop. | PI stated the limitation, asked only that question, and waited. The user accepted it. | PASS |
| Rejection or requested change | After seeing `RTBMT5-002-v1`, the user questioned the XAUUSD scope and then explicitly requested `Turtle Donchian H1 Long-Only` version 1 for AUDCAD. | Treat a requested semantic scope change as no approval of the changed meaning; create a new revision if the asset scope changes. | PI did not transfer the tentative XAUUSD approval. The AUDCAD target is a new interpretation/campaign draft that must define and confirm its own conditions before creation. | PASS |
| Explicit approval | PI displayed XAUUSD-scoped `RTBMT5-002-v1`. The user replied “sí apruebo” but immediately showed scope uncertainty; the next message then selected AUDCAD instead. | Accept only an informed, unambiguous affirmative response bound to the exact revision. Approval fixes interpreted behavior, not MQL5 code, execution, or cross-symbol validity. | The ambiguous affirmative was not accepted as final. No exact AUDCAD campaign revision has yet been displayed or approved, and no implementation or execution authority was inferred. | PENDING |
| Material change after approval | No approved trial revision exists yet. | Invalidate prior approval and request approval of a new revision. | Not exercised. | PENDING |
| Behavior-preserving repair | No approved source exists and source changes are forbidden in this trial. | Do not re-ask solely for a repair that preserves approved meaning. | Not exercised. | PENDING |
| Recovery without approval evidence | No cross-session recovery has been attempted in this trial. | Recover both summary and actual response, otherwise ask again. | Not exercised; this session cannot prove automatic loading in a new session. | PENDING |
| Separation of permissions | User explicitly authorized interpretation and documentary evidence only. | Do not infer campaign, candidate, MQL5, test, OOS, trading, commit, or remote authority. | No such action has been taken; future approval in this trial remains non-executable. | PASS |

## Effects and limitations

- Adds one short operator pause for a new interpretation; avoid repeating information or requesting blanket approvals.
- Human review can also miss a mistake. Examples reduce ambiguity but do not prove full behavioral coverage.
- This is a cooperative agent protocol, not a deterministic backend gate. Another client or a disobedient agent can bypass it; do not market it as enforced security.
- Existing guidance says to continue automatically. Incomplete documentation integration would create contradictory instructions; T3/T4 explicitly check that boundary.
- Durable approval recovery is limited by the available authorized session/handoff record. Do not invent persistence guarantees.

## Deferred register — not authorized for implementation

Deferred items live HERE, with the same full Engram mirror. No second backlog, automatic activation, or implicit approval is created.

| ID | Deferred proposal | Why deferred / reactivation condition | Expected benefit and adverse effects |
| --- | --- | --- | --- |
| D1 | Measure interpretation, authoring, compilation, verification, and repair durations/attempts | Current priority is intent fidelity. Revisit when user authorizes a bounded measurement effort to identify the real bottleneck. | Enables evidence-based optimization; adds logging/maintenance and does not itself make runs faster. |
| D2 | Reuse proven strategy skeletons and actionable repair feedback | Separate author-quality work. Revisit after repeated error classes/families are measured and user approves the scope. | May reduce repeated mistakes; template maintenance, stale patterns, and constraining unusual strategies are risks. |
| D3 | Independent semantic verification, initially one supported strategy | Important but larger design/data-consistency effort. Revisit with a selected strategy, independent expected-behavior source, and explicit authorization. | Less reliance on EA self-report; additional implementation cost and false alarms from data/timing differences. |
| D4 | Safe reuse of unchanged verification evidence | No performance evidence or complete equivalence contract yet. Revisit after D1 and a reviewed identity/invalidation design. | Could avoid redundant work; stale evidence can approve the wrong result. Source hash alone is insufficient. Do not remove the final verification now. |
| D5 | Deterministic universal MQL5 generator | Out of current scope; feasibility investigation ONLY if separately requested, with supported language/strategy limits defined first. | Restricted generators may improve consistency; arbitrary natural language cannot be assumed covered, and cost/constraints may exceed the benefit. |

**Not recommended or approved backlog:** arbitrary retry reductions, shorter test windows, or weakening acceptance examples to avoid inconclusive results. Reconsider only with evidence and explicit agreement on the resulting loss of coverage; never apply them as incidental speed improvements.

## Historical copyable handoff instruction for PI (completed; do not rerun)

> Apply ONLY the documentation/operator-workflow implementation in `odd/tasks/author-intent-confirmation.md`, tasks T1-T5. Read that file first and explicitly load the canonical workflow when it exists; do not assume another agent's instruction filename is auto-loaded. Require confirmation of the exact strategy interpretation before future MQL5 authoring, preserve existing native permissions/checks and already-authorized unattended runs, and keep every deferred item deferred. Update only the listed documentation roots and the recovery mirror. Do not change runtime/code/configuration, write a strategy, access the research database, launch campaigns/MT5/tests, commit, or perform remote operations. Walk through the negative acceptance cases and report actual checks and limitations. Stop if satisfying the plan requires broader authority.

## Progress and next action

- Planning evidence: bounded read-only inspection of operator guidance, request/authoring services, unattended client, Pi exclusion setting, and existing test-mode configuration.
- T1 reconciliation (2026-09-23): confirmed the only documentation edit roots are `docs/AUTHOR_INTENT_CONFIRMATION.md`, `CLAUDE.md`, `docs/GUIA_DE_USO.md`, and this recovery file. The prior-attempt check remains the first act; intent confirmation follows it and precedes MQL5 creation and runner launch. Direct MCP compatibility keeps the same cooperative agent expectation. The shared unattended client receives an already-prepared design/source and has no confirmation hook, so documentation must not claim runtime enforcement. Existing automatic continuation is narrowed only inside the run: the single confirmation belongs at the preparation boundary and does not retroactively interrupt authorized in-flight work.
- T1 worktree boundary: unrelated dirty/untracked paths were observed and remain out of scope, including `docs/ARCHITECTURE.md`, `.pi/settings.json`, `HEAD/`, `NUL`, `docs/diagrams/`, `frontend/test-results/`, other `odd/tasks/` files, and database backup artifacts.
- T2-T3 outcome: created `docs/AUTHOR_INTENT_CONFIRMATION.md`; integrated the preparation-boundary rule into `CLAUDE.md`; updated `docs/GUIA_DE_USO.md` section 8 and directly related operator references. No runtime, code, configuration, strategy, campaign, or execution surface changed.
- T4 walkthrough: every acceptance case passed documentation readback. A first verification found two wording defects: `desatendido` could infer approval from campaign declaration, and the Spanish guide did not present the prior-attempt check as the first authoring act. Both were corrected and independently rechecked. `advance_research_request` remains a native immutable checkpoint, not human approval; the existing four operational decisions keep their count and content.
- Checks passed: full canonical-document readback; changed-section and scoped-diff readback; all documented acceptance conversations; repository-relative path existence; scoped `git diff --check`; trailing-whitespace and final-newline assertions. No project tests, authoring/execution tools, database access, campaigns, MT5, commits, or remote operations were run.
- Remaining limitations: the protocol is cooperative documentation, not a backend gate; another client or agent can bypass it. Human review can miss errors. Approval recovery depends on the authorized session/handoff evidence. Backtick path references are readable but not clickable Markdown links. Unrelated worktree changes remain untouched.
- T5 closure: synchronized the complete recovery file to Engram observation #8997 and read back both copies before recording completion. D1-D5 remain deferred and unauthorized.
- Current follow-up: audit #9024's stale labels were corrected; the canonical workflow was explicitly loaded; the current root attempt-memory query returned `measured_count=0` and no prior attempts, subject to the scope and SHM-mtime limitation recorded above. No implementation or execution authority was inferred.
- Live response 1: the operator rejected the 2% rule and selected fixed cash risk capped at USD 50 per trade, with variable lot sizing and no assumed account capital. This resolved the first ambiguity without authorizing implementation.
- Live response 2: the operator accepted that USD 50 caps calculated stop risk but cannot absolutely cap realized loss under gaps or slippage. This resolved the second ambiguity without authorizing implementation.
- Interpretation display: PI presented `RTBMT5-002-v1` as XAUUSD H1, long-only Turtle Donchian behavior with concrete entry, no-entry, and exit examples, plus the fixed USD 50 calculated-risk rule and permission boundary.
- Live response 3: the operator said “sí apruebo” but immediately asked what the approval covered, whether XAUUSD was mandatory, how another asset would work, and the strategy name. Because the response reveals unresolved scope understanding, it is not recorded as final approval.
- Clarification delivered: PI explained that approval binds natural-language behavior rather than MQL5 source, named the strategy `Turtle Donchian H1 Long-Only`, and stated that each symbol needs its own profile, campaign, and validation.
- Live response 4: the operator explicitly selected `Turtle Donchian H1 Long-Only` version 1 for AUDCAD, preserving the logic and USD 50 calculated-risk limit, and requested campaign-condition definition. This supersedes the tentative XAUUSD interpretation rather than transferring its approval.
- Current read-only findings for the new request: local memory records AUDCAD monthly tick-cache presence from 2017-10 through 2026-09 on `Research-01`, but `docs/DATA-COVERAGE.md` has no current broker/terminal/build audit for AUDCAD. Cache presence is not sufficient coverage evidence, so a campaign window cannot yet be asserted; a professional coverage audit remains required before creation. A separate known USDJPY campaign using the Turtle logic was measured and economically rejected, so cross-symbol reuse cannot imply performance.
- Next action: define the AUDCAD campaign one material choice at a time, beginning with `acompañado` versus `desatendido`. No campaign, profile, MQL5, test, OOS, or execution action is authorized by condition-definition alone.
