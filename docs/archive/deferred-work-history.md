# Historical register snapshot at 1.0.0 (2026-11-30)

Not current status; retained verbatim below.
# Deferred work: canonical project status

> Relative links in this copy resolve from `docs/`, where the text originally lived.

**Updated:** 2026-10-13. **Authority:** this is the project-wide current-status register.
It consolidates existing decisions; it does not authorize implementation or runtime activity.

## Read this first

- D1-D5 remain deferred. The delivered strategy library does not close D2.
- Percent ranges, SPP statistics, profile diagnostics, existing per-strategy Reports integration and bounded optimizer selection up to a configurable maximum of 1000 distinct backtests are approved work, not deferrals.
- Keep the existing execution engine and all declared relevant axes, including seven or more: full valid space within cap, reproducible distinct full-space sampling above cap without blocking solely on count (P2). Expanded joint-robustness testing remains **explicitly deferred** (P1); it is not the newly approved bounded optimizer selection.
- Monte Carlo enhancements remain deferred. Future demo/live work complements the existing audit.
- Runtime, database, MT5, campaign, OOS, trading and remote permissions never follow from an entry here.

Use the stable IDs below when changing a status. Preserve the source and reopening condition.
The detailed [non-goal decisions](NON-GOALS.md) and historical plans remain evidence, not competing current-status queues.

## Status and source rules

| Status | Meaning |
| --- | --- |
| Deferred | Explicitly postponed; reopening requires its condition and fresh authority. |
| Conditional non-goal | Deliberately excluded design scope, not a scheduled feature. |
| Approved active | Scope accepted; this register does not claim implementation or runtime proof. |
| Pending decision | The user has not resolved the choice; no default is inferred. |
| Resolved / rejected | Historical item, not an open implementation task. |
| Needs reconciliation | Evidence is historical, incomplete or partially superseded; no closure or new approval inferred. |

Latest explicit user decisions outrank older scope notes for the **exact** accepted scope.
Current source and dated delivery evidence distinguish implemented behavior from old absence claims.
Archived TODOs, old campaign checkboxes and test fixtures alone never create active backlog.
The source map below is a bounded documentation/source inspection, not a fresh runtime audit.

## Approved work and pending decisions

| ID | Status / scope | Boundary and source |
| --- | --- | --- |
| A1 | Implemented and software-verified: percent-based ranges, SPP statistics, optimization-profile diagnostics, existing per-strategy Reports, P2 bounded selection and sensitivity guide with concise agent reference | Engram #9168/#9202 and no-runtime-AI decision **#9213**; as reconciled on 2026-10-13, T0-T6 are locally completed in the [tracked task and dated commit evidence](../odd/tasks/optimization-profile-spp.md#seven-sequential-implementation-tasks). The [guide's tested software scope and pending work](SENSITIVITY-ANALYSIS.md#tested-software-scope-and-pending-work) preserves historical checks, skips and limits. Scoped synthetic proof is not operational authority or global no-AI assurance; historical failures remain preserved. Reuses the engine and existing UI, not a parallel report application. P1 expansion and richer R2 outputs remain separately deferred. |
| A2 | Approved plan: unified initial Model1 IS, selected/revalidated IS, final OOS snapshots and descriptive comparison | S4, approved scope. Planning approval is not implementation, migration or runtime proof. |
| A3 | Approved operational follow-up: make the reusable library usable with authentic Turtle provenance and bounded reuse | S3 and S9. Separately owned operation, not D1-D5; follow its latest user authority and live blockers. |
| P1 | Deferred by explicit user decision: expanded joint-parameter robustness; keep existing combinatorial optimization | Engram #9168, retained by latest decision **#9202** (2026-09-25); [scope and tracking](../odd/tasks/optimization-profile-spp.md). Extra joint-robustness testing is deferred, not P2's approved bounded selection within existing optimization. Joint combinations can expose interactions but increase search/runtime cost; percent ranges, five-level OAT (balanced proposal) or partial sampling do not prove joint robustness. Reopening expansion requires a new explicit user decision. |
| P2 | Implemented and software-verified within A1: configurable maximum of 1000 distinct optimization/profile backtests with nonblocking bounded selection | Latest accepted decision **#9202** supersedes former proposal #9196 (now updated). Maximum, not minimum; retain every declared relevant axis including seven or more, with no hard six-parameter ceiling. Evaluate all unique valid Cartesian combinations within cap; above cap plan a reproducible distinct sample spread across the full space up to cap, explicitly partial, without blocking solely on count, dropping axes, lexicographic first-N truncation or materializing an enormous space first. The linked plan specifies versioned baseline/antipode plus deterministic full-space sampling, seed/identity and additive compatibility with legacy default 100/schema ceiling 2000 and overflow rejection; implementation and isolated software checks are locally complete as reconciled on 2026-10-13 ([tracked task evidence](../odd/tasks/optimization-profile-spp.md#seven-sequential-implementation-tasks), [guide scope](SENSITIVITY-ANALYSIS.md#tested-software-scope-and-pending-work)); balanced marginal coverage is not guaranteed. Preserve frozen configurations/fingerprints/resume and in-flight campaigns, genuine validation/safety/authorization/fault blockers and per-metric coverage/provenance accounting. Limited coverage alone is not strategy FAIL or proof of robust PASS; no timing promise or new Model1 benchmark. |

## Authoring D1-D5

These stable IDs transfer from S1's former live register without changing their decisions.
Engram #9150/#9151 confirm that local library delivery and operational activation are separate from these deferrals.

### D1 - Measure the bottleneck

**Status:** deferred. Measure interpretation, authoring, compilation, verification and repair durations/attempts.
**Why / reopen:** intent fidelity came first; obtain authorization for bounded measurement to identify the real bottleneck.
**Benefit:** enables evidence-based optimization.
**Risks:** logging and maintenance overhead; measurement alone does not make execution faster.
**Source:** S1, original D1; Engram #9150/#9151.

### D2 - Proven skeletons and repair feedback

**Status:** deferred. Reuse proven strategy skeletons and actionable repair feedback.
**Why / reopen:** separate author-quality work; first measure repeated error classes/families, then approve its scope.
**Benefit:** fewer repeated authoring mistakes.
**Risks:** template maintenance, stale patterns and constraining unusual strategies.
**Source:** S1, original D2; S3 explicitly states that the reusable library is related but does not implement or close D2.

### D3 - Independent semantic verification

**Status:** deferred; initially one supported strategy, not an unrestricted oracle.
**Why / reopen:** larger design/data-consistency effort; select a strategy, an independent expected-behavior source and explicit authorization.
**Benefit:** less reliance on EA self-report.
**Risks:** implementation cost and false alarms from data or timing differences.
**Source:** S1, original D3.

### D4 - Reuse unchanged verification evidence safely

**Status:** deferred.
**Why / reopen:** no demonstrated performance need or complete equivalence contract; require D1 and a reviewed identity/invalidation design.
**Benefit:** could avoid redundant verification.
**Risks:** stale evidence can approve the wrong result; source hash alone is insufficient.
Do not remove final verification under this entry.
**Source:** S1, original D4.

### D5 - Restricted generator feasibility

**Status:** deferred; feasibility investigation only if separately requested.
**Why / reopen:** define supported language/strategy limits before assessing a deterministic MQL5 generator.
**Benefit:** a restricted generator may improve consistency.
**Risks:** arbitrary natural language cannot be assumed covered; costs and constraints may exceed benefits.
A universal generator implementation is not an accepted commitment.
**Source:** S1, original D5.

## Deferred results, monitoring and optimization

All rows below require separate authorization; prerequisite completion alone does not activate them.

| ID | Deferred topic | Reopening condition / boundary | Source |
| --- | --- | --- | --- |
| R1 | Monte Carlo enhancements | Explicit bounded scope; already-shipped engines, fan chart and hardening are not reopened. | Engram #9168; S5 closure |
| R2 | Richer sensitivity/robustness outputs beyond A1 and uniform rich snapshots for every optimization point | Reconcile exact remaining scope with A1/P2; P1 expansion is explicitly deferred. Do not defer approved statistics/diagnostics or bounded optimizer selection, or infer approval of every grid-point snapshot. | S4, deferred section; #9168/#9202 |
| R3 | Predictive/control bands, new edge-loss statistical engine, new suspension/approval thresholds | Sensitivity/robustness result improvements must finish AND the user must explicitly approve the future scope. | S4, sequencing decision |
| R4 | System B raw-deal retention redesign and enhanced demo/live comparison | Separately approved evidence/presentation design that complements the existing audit; no automatic trading shutdown. | S4; S8 audit tooling; #9168 |
| R5 | Regular mark-to-market equity telemetry, daily-return and annualized risk-adjusted calculations | Explicit collection/methodology scope; native equity-DD scalars are not an equity time series. | S4 |
| R6 | R-multiple measurement and live slippage instrumentation | Explicit measurement and operational authorization. | S4 |
| R7 | Native MT5 optimization | Capture a real native optimization-output fixture before design; if reopened, consider exhaustive Model1 screening while retaining RTB evidence, true-WFO/OOS control and decisive Model4. | S8, Phase 5; Engram #5342 |

## Deferred presentation followups

These are surface-specific gaps, not assertions that all reports or all pagination are missing.

| ID | Deferred topic | Reopening condition / qualification | Source |
| --- | --- | --- | --- |
| U1 | Campaign candidate/result/blocked aggregates | Design an explicit aggregate contract; do not fabricate dashboard counts. | S5 design, deferred section |
| U2 | Pair-selected generated-comparison discovery | Obtain a typed pair relationship; do not infer it from filenames. Existing row report links already work. | S5 design, comparison section |
| U3 | URL filter persistence on the original results-interpretation surfaces | Separate UX scope; FinalResultsPage already uses URLSearchParams, so this is not a project-wide absence. | S5 design; frontend/src/pages/FinalResultsPage.tsx |
| U4 | Audit raw-summary redesign, cross-surface theme/localization, extra statistical charts and multi-candidate scoring | Separate product scope; none is implied by a formatting change or A1. | S5 design |
| U5 | Monte Carlo chart tick precision | Non-blocking followup; current formatting is not a new visual verification verdict. | S5 closure/verification; frontend/src/components/MonteCarloFanChart.tsx |
| U6 | Comparison-table header scope | Non-blocking accessibility followup; Reports already has column scope, but other headers remain unqualified. | S5 verification; frontend/src/components/CampaignComparison.tsx |
| U7 | Sparse WFO/sensitivity metric columns | Reconcile with A1 diagnostics before assigning scope; expectancy mapping and per-column availability need a coherent design, not an all-or-nothing detail flag. | S8, sparse-grid residual; reporting/builders.py and html_grid.py under backend/src/rtb |

## Conditional design non-goals

The numbered decisions in S2 retain their detailed rationale and evidence.
These IDs index them without turning deliberate exclusions into implementation promises.

| ID | Conditional non-goal | What would reopen it |
| --- | --- | --- |
| NG1 | Pagination for core campaign/candidate/package/audit lists | Response/render scale or another consumer requires it. Operator-job pagination already exists. |
| NG2 | IPv6 Host/bind support | An IPv6/dual-stack requirement AND correct bracketed-host parsing; adding a literal allow-list entry alone is not a solution. |
| NG3 | Uniform structured terminal ID in 5xx logs | Concurrent multi-terminal audits or unattended audit callers need reliable attribution. Historical endpoint-count rationale needs rechecking. |
| NG4 | MLflow re-log deduplication | Tracking becomes a queried decision/counting source, or retries make duplicates routine. |
| NG5 | Live/large-N portfolio construction | An explicit decision to consume advisory allocations in the orchestrator; allocation execution remains forbidden. |
| NG6 | Amendable campaign robustness pin | Real wedged-campaign evidence and a reviewed narrow safe design. Do not rewrite historical criteria; existing recovery is a new campaign. |
| NG7 | Fourth SignalDecision member / directional exits | A strategy needs per-direction exit claims; entry direction and exit telemetry remain separate today. |

Other historical non-goals remain conditional, without invented priority or implementation authority:

| ID | Topic | Reopening condition / qualification | Source |
| --- | --- | --- | --- |
| N8 | Production static hosting/preview-proxy and OpenAPI type codegen | New explicit delivery/client requirement; generic old claims that charts or pagination do not exist are superseded. | S8, Phase 8b |
| N9 | MLflow dependency weight, Model Registry, SQLite tracking backend, automatic campaign instrumentation | New explicit tracking requirement. Tracking integration exists but is opt-in; missing-orchestrator rationale is obsolete. | S8, Phase 8c status correction |
| N10 | Per-asset concentration/turnover constraints and walk-forward portfolio rebalancing | Explicit advisory portfolio scope and evidence of need; no trade execution. | S8, Phase 8d |
| N11 | Every verified example must clear the distinct-bar floor | Data-informed policy decision; the current shared predicate requires any qualifying example. | S8, evidence-floor followup; backend/src/rtb/flow/semantics.py |
| N12 | Real simultaneous-opposing-position hedging proof | Separately authorized genuine evidence; do not infer today's account/trade state from historical notes or authorize orders. | S8, gated-E2E residual |
| N13 | Retroactive SDD artifacts for four shipped fix rounds | Optional bookkeeping request only; roadmap remains historical evidence. | S8, migration-attestation bookkeeping note |
| N14 | New engines/platforms/agents, another state machine/analytics DB, unmeasured multisymbol/parallelism, complex statistics without demonstrated need | A separately authorized, evidence-backed proposal; these are not automatic later stages. | S6; Engram #7882 |

## Operational deferrals and evidence needing reconciliation

| ID | Status / topic | Reopening condition or missing evidence | Source |
| --- | --- | --- | --- |
| O1 | Deferred: protected Pi operations draft | Future explicit user decision; draft tests/wiring remain unverified, and paused safeguard is not general permission to weaken security. | S7; Engram #8626 |
| O2 | Needs reconciliation: intentionally deferred global active-research binding recovery | Authentic identity/recovery evidence and explicit authority; this register did not inspect current binding bytes or the DB. | S10, F7; Engram #8531 |
| O3 | Deferred: original ten-member operational pilot | Frozen protocol/manifest and scoped runtime consent; one recovered -002 run did not complete the cohort, and proposed 9/10 target still needs approval. | S6 final acceptance, 2026-09-13 closure |
| O4 | Needs reconciliation: report/evidence colocation | Engram #7179 expressly left it open; no current packaging closure established in this mapping. Do not inspect/move generated evidence without scope. | Engram #7179 |
| O5 | Needs reconciliation: broader multiprocess lease/profile selection | Global executable-uniqueness diagnosis is partly superseded by Job-filtered selection; confirm remaining profile-probe closure, not arbitrary PID adoption. | Engram #7179/#7206/#7209; backend/src/rtb/tester/process.py |

### O6 - Long MT5 run visibility and completion notifications

**Status:** deferred by explicit user decision, 2026-09-28. Documentation only; no implementation or runtime activity authorized.
**Problem / benefit:** users should see whether MT5 is executing, results are being collected, the pipeline is continuing, or a human decision is required, without watching the terminal or prompting the agent.
**Verified baseline:** the read-only source audit found that native drive jobs already wait for MT5, collect and persist results, and continue through authorized stages independently of agent progress polling. Existing terminal notification files and conditional frontend polling are available. This is not proof that a particular live run completed; an unchanged milestone or a heartbeat is not measured tester progress.
**Future scope:** first verify end-to-end continuation without agent polling; improve visible state and actionable stop reasons, reuse existing completion notifications, and assess optional Pi notification support rather than assuming it exists. Investigate a stalled transition only if reproduced.
**Acceptance when reopened:** one authorized native run collects results and advances to the next permitted stage without chat prompts; its result is visible in the frontend, with a single completion notice and no duplicate dispatch. Distinguish failure, timeout and intentional screening/OOS stops; never bypass them or invent progress percentages.
**Risks / limits:** stale or duplicate notices and unsupported agent integrations can mislead users. Do not add a parallel execution engine, queue or supervisor merely to address missing feedback; recovery redesign requires separate scope. Do not disturb an active backtest.
**Reopen:** fresh explicit user authorization for the bounded verification and visibility/notification scope. D1-D5 remain unchanged and deferred.
**Source / recovery:** user deferral in this conversation; source audit recorded in Engram #9380. Relevant paths: `backend/src/rtb/operator_jobs/{supervisor,progress,notifications}.py`, `backend/src/rtb/tester/backtest.py`, `backend/src/rtb/orchestrator/driver.py`, `frontend/src/pages/OperatorJobsPage.tsx`. Search Engram topic `deferred/mt5-run-visibility-notifications` or ask to resume **O6: long MT5 run visibility**.

S9's activation record is separately maintained and may lag a newer operator instruction.
Its earlier request for a manually supplied database path must not override the later selection of the standard launcher's configured database.
The operational owner must reconcile the actual target and authority; this register neither selects it nor runs activation.

## Historical closures and rejected scope

| ID | Disposition | Evidence / what not to reopen |
| --- | --- | --- |
| C1 | Resolved locally: reusable-library T1-T7 and scoped judgment correction/rehearsal | S3 local closure. Historical ESCALATED entries remain evidence; local approval does not prove real Turtle registration, migration or MT5 acceptance. |
| C2 | Closed with accepted limitation: results-interpretation UI | S5 closure: physical 200% browser-menu zoom remains PARTIAL and explicitly accepted, not a pass or an automatic reopening task. U5/U6 remain separate followups. |
| C3 | Rejected: MCP audit tool | S8 Phase 7 and S11 audit rationale; POST /audits/run already exists. |
| C4 | Settled: declaration-only compile/backtest/optimize MCP tools | S8 Phase 1; inert handlers are not unfinished engine wiring. |
| C5 | Delivered: candidate generation, optimization, job queue and WFO | S8 delivered phases/status corrections; old later-phase notes are historical. |

**Not backlog and not relaxed by this register:** research order execution, weakening acceptance to obtain approval, OOS replay/gaming, security removal merely as excessive, arbitrary retry reductions or shorter test windows to avoid inconclusive evidence.
Source: S1 rejected speed shortcuts; S6 exclusions; Engram #7882.
A proposal may discuss a genuine new need, but cannot silently waive these safety/authority boundaries.

## Sources and maintenance

Source locations are document sections; old line numbers and runtime counts are not promoted to current facts.

| Key | Durable source |
| --- | --- |
| S1 | [Author-intent task and original D1-D5 lineage](../odd/tasks/author-intent-confirmation.md), Engram mirror #8997 |
| S2 | [Declared non-goals and reopening rationale](NON-GOALS.md), entries 1-7 |
| S3 | [Reusable strategy library](../odd/tasks/reusable-strategy-library.md), related work, deferred risks and local closure; Engram #9150/#9151 |
| S4 | [Unified IS/OOS result evidence plan](archive/plans/model1-is-results.md), approved scope and explicit deferrals |
| S5 | [Results-interpretation closure](archive/plans/ui-results-interpretation/README.md), [design](archive/plans/ui-results-interpretation/design.md) and [verification](archive/plans/ui-results-interpretation/verification.md) |
| S6 | [Improvement-handoff exclusions](archive/improvement-handoff/proposal.md) and [final acceptance](archive/improvement-handoff/reports/07-final-acceptance.md); Engram #7882 |
| S7 | [Protected Pi operations](../odd/tasks/protected-pi-operations.md), deferred/unverified status |
| S8 | [Roadmap](ROADMAP.md), delivered history and dated corrections |
| S9 | [Operator guide](GUIA_DE_USO.md), section 8; separately owned local record `odd/tasks/strategy-library-operational-activation.md` is untracked at consolidation and not included in this delivery |
| S10 | [Cold-start pilot](../odd/tasks/production-cold-start-xauusd-pilot.md), F7 binding-recovery decision |
| S11 | [Architecture](ARCHITECTURE.md), why System B audit is not an MCP tool |

Latest accepted-scope source: **Engram #9202**, 2026-09-25, superseding former proposal #9196 (now updated) for P2; #9168 retains the A1/P1 lineage. Consolidation task/mirror: [T1](../odd/tasks/consolidate-deferred-work.md), #9170.
The source mapping is Orca report `msg_212749347671`; it inspected docs/source only, not operational evidence or databases.

When a decision changes, update its row here and reconcile only the affected live scope notes.
Retain stable IDs and historical evidence; mark resolution with its proof rather than silently deleting it.
Before reopening a historical technical gap, check current source and obtain any missing product/runtime authority.
The canonical locator and role are remembered under Engram topic `architecture/deferred-work-source`.
