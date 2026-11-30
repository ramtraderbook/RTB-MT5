# Roadmap delivery history

Historical phase-by-phase delivery log, frozen at 1.0.0 (2026-11-30); not current guidance.

# Roadmap

> Relative links in this copy resolve from `docs/`, where the text originally lived.

For current deferred work, accepted followups and unresolved decisions, use the
[canonical status register](DEFERRED_WORK.md). Dated phase notes below remain history,
not an independent active backlog or permission to resume work.

Phase-by-phase plan for RTB-MT5. Nine top-level phases; each substantial
phase is delivered as its own SDD change (`openspec/changes/…`) and this
file is updated as each phase's PRs land.

| Phase | Name | SDD change | Status |
|---|---|---|---|
| 1 | Foundation & Safety Substrate | `phase-1-foundation` | **Done** |
| 2 | Strategy Tester Runner (minimal safe vertical) | `phase-2-strategy-tester` | **Done** |
| 3 | Persistence & Analytics (SQLite storage, deterministic analytics, baselines) | `phase-3-persistence-analytics` | **Done** |
| 4 | Campaign state machine + OOS write-once lock | `phase-4-campaign-state-machine` (+ `-4b-resilience-hardening`, `-4c-real-terminal-compat`) | **Done** |
| 5 | Robustness engines (walk-forward, sensitivity, Monte-Carlo) | `phase-5-monte-carlo-robustness`, `campaign-walk-forward`, `campaign-sensitivity` | **Done** |
| 6 | Approved-package freezing (`APPROVED_FOR_DEMO`) | `phase-6-approved-package-freezing` | **Done** |
| 7 | Demo/real audit tooling (System B) | `phase-7-audit-tooling` | **Done** |
| 8 | Frontend (React + FastAPI), MLflow, skfolio portfolio | `phase-8a-web-api` (+ 8b/8c/8d) | **Done** |
| 9a | Single-candidate research-factory driver (System A orchestrator) | `phase-9a-orchestrator-driver` | **Done** (live E2E gated, EXECUTED green) |
| 9b | Candidate optimization engine + gate (in-sample cross-product search) | `phase-9b-candidate-optimization` | **Done** (live E2E gated, EXECUTED green) |
| 9-front | Compile + smoke-test pipeline front (`GENERATED -> COMPILED -> SMOKE_TEST_PASSED`) | `phase-9-compile-smoke-front` | **Done** (live E2E gated, EXECUTED green) |
| RTB-Flow | Generation front `IDEA -> GENERATED` (contract, MQL5 kernel, verify loop, minting, MCP tools, generation memory) | `rtb-flow-generation-front` | **Done** (Slices 1-5; live E2E gated, EXECUTED green) |
| P3 | Autonomous design-to-verdict loop + report search-cost observability | `complete-p3-product-observability` | **Done** (full real-terminal program test gated, EXECUTED) |
| UI | Complete evaluation dossiers and Monte Carlo fan chart | `complete-ui-interpretability`, `persist-monte-carlo-fan-chart` | **Done** |
| Operator flow | Guided campaign, readiness, durable drive/export jobs, binding and authoring handoff | `professional-operator-flow`, `operator-job-ownership-recovery` | **Done** |
| Professional fidelity composition | Canonical profiles, receipts, causal validation, true WFO, and approval evidence | `professional-fidelity-backlog` | **Done** (standard driver and controlled vertical proof integrated) |
| Durable execution & supervision | Pre-OOS robustness admission, staged execution jobs, drive/capture deadlines, failed-drive recovery, real-tick admission, job progress/watchdog, execution-fidelity funnel, and closed-bar divergence decisions | folderless `fix`/`feat` commits — see "Durable execution and supervision" below | **Done** (migrations 047 onward) |

### Current migration authority

`backend/src/rtb/storage/schema.py::MIGRATIONS` is the executable, append-only
authority. This ROADMAP is only a human summary; do not derive or apply database
changes from this table.

### Screening fidelity creation rule

Every new campaign pins the canonical `execution_fidelity` `funnel-v1` policy
at creation, whether or not it opts into screening. Omission resolves to the
canonical policy; explicit `null`, malformed input, or a conflicting profile is
refused. Historical unpinned campaigns stop before tester dispatch and are never
repinned or migrated into a new mode.

| Migration | Operational purpose |
|---|---|
| 031 | Durable operator jobs. |
| 032 | Persisted ownership and active drive scope. |
| 033 | Canonical tester execution profiles. |
| 034 | Professional receipts, optimization trials, and approval evidence. |
| 035 | Causal validation and true walk-forward results. |
| 036 | Durable research-request lifecycle and job idempotency. |
| 037 | Profile capture, field provenance, and supersession. |
| 038 | Authenticated professional-stage attempts. |
| 039 | Candidate causal authority. |
| 040 | Resumable true walk-forward checkpoints. |
| 041 | Generation attempt, seed, and compiled-code authority. |
| 042 | Final-OOS owner, recovery, and binding authority. |
| 043 | Staged-optimization plan, dispatch, outcome, and promotion authority. |
| 044 | Immutable campaign true walk-forward configuration. |
| 045 | Sensitivity evidence admitted while the candidate is still `OPTIMIZED`, so the pre-OOS screen persists its aggregate before the out-of-sample look. |
| 046 | `oos_dispatch_owners`: a campaign's single OOS dispatch is bound to one owning candidate, claimed on `oos_results`/`final_oos_owners` insert. |
| 047 | Walk-forward and Monte Carlo evidence admitted while the candidate is still `OPTIMIZED`, completing the move of every robustness screen ahead of the holdout. Write-once, ownership and UPDATE-side guards unchanged. |
| 048 | `operator_jobs` rebuilt (`operator_jobs_v48`) for durable staged execution, with active-owner guards on insert and update. |
| 049 | A drive job must carry a deadline at insert. |
| 050 | Staged promotion and decisive-result identity rescoped (`staged_promotions_v50`, `staged_decisive_results_v50`). |
| 051 | `drive_recoveries`: authority to replace a failed drive, write-once. |
| 052 | `campaign_robustness_configs.real_tick_admission_policy` — the campaign declares what real-tick coverage it will accept. |
| 053 | `terminal_profile_capture_authorities` / `terminal_profile_capture_progress`: profile capture is deadline-bounded and observable. |
| 054 | Rowid re-insert guard on `drive_recoveries` that migration 051 left open. |
| 055 | `operator_job_progress`: contiguous, monotonic, append-only progress for a running job. |
| 056 | `operator_job_watchdog_policies` / `operator_job_watchdog_events`: a stall is terminated only on sealed evidence. |
| 057 | Rowid re-insert guards on both migration-056 tables. |
| 058 | Closed `funnel-v1` execution-fidelity policy, Model1 selection-only results, decisive Model4 shortlist revalidation, and append-only calibration outcomes. |
| 059 | Immutable closed-bar divergence incidents and audited, idempotent operator decisions. |
| 060 | Opt-in pre-Model4 screening checkpoint with audited operator decisions. |
| 061 | Detached owner containment, immutable professional claim-release binding, and per-claim epoch attribution. |

> **"Gated" and "unexecuted" are two different words.** The original eight
> `mt5live`/`real_terminal` tests ran green against real terminals by
> 2026-07-29; P3 later added and executed a ninth full-program test, and the
> professional work below added a tenth (the profile-bound production path).
> Re-collect the selection rather than quoting a count from here. They
> remain GATED: `addopts` excludes them by default and each needs its own
> environment opt-in, because they need a real MT5 install this repo cannot
> provision.

> **Current review policy:** use exactly one review authority for a target.
> Judgment Day is reserved for high-risk changes; gentle-ai 4R handles the
> rest. They are not stacked over the same content, and bounded correction
> limits apply before `sdd-verify` and archive.


## Priority backlog 1-6 closure — complete

Hybrid SDD change `close-priority-backlog-1-6` implemented all six priorities:
atomic/reusable OOS provenance plus closed-campaign preflights; canonical,
resumable sensitivity evidence; mandatory declared tick source; attested
migrations 027-029 through schema v29; pre-window drawdown peak context;
nonblocking serialized MCP SDK dispatch; and owner-level warning cleanup.
Pytest no longer collects imported `Tester*` dataclasses, and frontend
loading tests no longer leak React updates. Remaining warnings are upstream:
one FastAPI/Starlette `httpx` transition warning at collection and MLflow
`codecs.open()` deprecations during tracking tests; removing those requires
dependency migrations, not filters.

Tasks 5.1-5.2, focused remediation, independent verification, and final review
are complete. The archived evidence is under
`openspec/changes/archive/2026-08-07-close-priority-backlog-1-6/`.

## P3 — Product and observability ✅

Archived at
`openspec/changes/archive/2026-08-11-complete-p3-product-observability/`.

- `run_autonomous_design_pipeline()` carries one already-typed design through
  registration, bounded generation, authoritative minting, and the existing
  candidate driver. It resumes from persisted truth and uses a design-scoped
  atomic handoff claim so concurrent invocations cannot mint or dispatch twice.
  It is a deterministic library service, not an LLM or natural-language author.
- Report `.metrics.json` sidecars now persist typed search-cost evidence. The
  generated snapshot, `GET /reports`, and report index preserve parity, fail
  soft for legacy/corrupt sidecars, and never present Deflated Sharpe without
  its trial count, undeflated confidence, and approximation caveat.
- A gated real-terminal test covers the complete program from an absent design
  to either honest business terminal verdict. Profitability is not an
  acceptance condition; infrastructure/evidence failure is not accepted as a
  substitute for a verdict.

## UI interpretability and Monte Carlo evidence ✅

The React shell now exposes complete candidate dossiers: lifecycle outcome and
reason, stage timeline, lineage, every optimization attempt, report provenance,
search cost, comparisons, limitations, and unavailable/legacy states. The
artifact added by migration 030 supplies an observed balance curve, seven
percentile bands, and 20–25 deterministic representative paths to the dossier.
Reads are SELECT-only and never reconstruct missing evidence. The
self-contained generated Monte Carlo report remains aggregate-only because its
input contract contains `MonteCarloResult`, not the visualization artifact.

## MCP authoring authority correction

Natural-language authoring now has one authority: any compatible terminal/TUI
LLM supplies typed artifacts through the research MCP request lifecycle
(`submit`, `get`, `list`, and `advance`). FastAPI exposes only persisted request
GET projections, React provides monitoring without instruction or continuation
controls, and normal `scripts/dev.py` startup requires no provider, model,
external API key, or application LLM composition. A profile-bound drive does
require the local evidence authority documented below. `AUTOMATIC` means the
external agent continues
until a durable stop; `STAGED` means it pauses after a committed checkpoint.
Migrations through 044 bring the current database schema to version 44 while
preserving prior request and evidence rows.

## Professional evidence composition — complete

The sanctioned Doctor bootstrap now derives exact campaign windows, captures real
MT5 ticks through the owned terminal boundary, builds the canonical v2 manifest, and
atomically binds the accepted profile to the campaign. Manual dataset declarations
remain non-professional and cannot make Doctor report `READY`.

Canonical tester profiles, attested run receipts, trial/search-cost accounting,
causal checks, true walk-forward evidence, and fail-closed professional approval
are implemented and persisted. The standard single-candidate driver now composes
staged optimization, causal validation, true walk-forward validation, final OOS,
approval-summary lineage, and package freezing over one candidate identity. The
normal UI/driver path can reach `APPROVED_FOR_DEMO` when every gate passes; it
still rejects or returns `INCONCLUSIVE` when proof is missing, malformed, or
substituted. Profile-bound execution requires a persistent HMAC authority, but
personal/local operation has no key setup: RTB creates and reuses a
per-Windows-user DPAPI-protected local authority automatically. The API and CLI
validate that authority before professional mutation or process spawn.
`RTB_PROFESSIONAL_EVIDENCE_KEY` remains an optional externally managed signer
for advanced custody or automation.

## Professional operator flow and ownership

The React shell now carries the daily interactive operator path:
backend-derived campaign creation, truthful next-start binding, MCP authoring
checklist/brief, candidate readiness, durable pipeline progress, confined
approved export, and audit execution. React never authors; it monitors persisted
request checkpoints and lineage through read-only projections. In this human flow, any compatible terminal/TUI
LLM submits and advances typed requests, then performs authoring, verification,
and minting through MCP; an open stdio session cannot be rebound. `AUTOMATIC`
and `STAGED` describe external-agent continuation or pause, never a server loop.
The separate `run_autonomous_design_pipeline()` service starts from an
already-typed design and is not an LLM surface. Only the generic MCP
`compile`/`backtest`/`optimize` tools are declaration-only; specific authoring
verification tools execute real gated work. The closed mutation policy includes
POST `/candidates/{candidate_id}/tick-divergences/{incident_id}/decision`, which
persists an audited disposition only; the next sanctioned drive owns any resume.
It still exposes no edit/removal verb.

Migrations 031-032 take SQLite to schema 32. Durable operator jobs are exclusive
by active terminal/campaign/candidate; v31 overlaps survive upgrade but block new
admission. Windows payloads start suspended and are assigned to machine-wide
kill-on-close Job Objects before execution with an explicit inherited-handle
allowlist. A completion port associated before assignment records the full
process tree; verified observation handles and final `TotalProcesses`
accounting distinguish termination affecting any member from a fully natural
race. When termination was invoked, missing events, handles, membership proof,
or accounting make attribution indeterminate and fail closed to `lost`.
No-invocation natural completion remains natural despite incomplete observation
telemetry. The root exit code and success from `TerminateJobObject` are not
proof. Pre-ownership loss and restart reconciliation after kill-on-close remain
valid independent `lost` paths.

Legacy recovery stays on the existing `rtb.api` root and is explicit/offline.
It uses process/reboot evidence without signalling discovered PIDs, rechecks
`user_version` plus canonical schema hash inside `BEGIN EXCLUSIVE`, and checks
link count after mutex/inventory, before connect, and again before DDL. Observed
multi-link files are refused and rolled back; because a filesystem alias can
race between checks, the implementation does not claim absolute prevention of
alias-specific WAL/SHM sidecars. No MT5 image-name kill, engine, gate, or order
invariant changed.

Latest full release evidence for this revision (2026-08-20): **6,099 backend
tests passed, 10 gated tests deselected; 398 frontend tests passed; Ruff, scoped
Pyright, Oxlint, TypeScript, Vite, and 3 Playwright journeys passed; one
controlled professional proof remained explicitly skipped; `npm audit` found 0
vulnerabilities.** The controlled same-candidate proof reached
`APPROVED_FOR_DEMO`; the separate Research-01 proof exercised the real owned
profile/pin boundary and ended in an honest `CANDIDATE_REJECTED` verdict without
claiming trading edge. See `docs/PROFESSIONAL_PROOF.md` for the exact production,
fixture, and external-boundary distinctions. Counts are evidence for that
revision, not permanent acceptance thresholds.

## Durable execution and supervision — migrations 047 onward

**Delivered as folderless `fix`/`feat` commits, not as an SDD change**, which
is why this section exists: nothing under `openspec/changes/archive/` records
it, and the newest archived change is `2026-08-20-complete-professional-
approval-orchestration`. That is the documented drift pattern in this
repository — a feature lands, its migration lands with it, and the ROADMAP
learns about neither. Read `schema.MIGRATIONS` for the authority; this is the
human summary.

**Every robustness screen runs before the holdout (047), and the funnel keeps
that guarantee.** Migrations 045-047 admitted sensitivity, walk-forward, and
Monte Carlo evidence while the candidate is still `OPTIMIZED`. Under
`funnel-v1`, those robustness checks use Model1 selection-only evidence; only a
surviving ordered shortlist reaches decisive Model4 revalidation. Any failure
before the final dispatch leaves the campaign's single write-once look
untouched. A historical profile/campaign pair without a persisted
`execution_fidelity` policy is refused before dispatch; it is not silently
interpreted as the legacy true-walk-forward route.

**The consequence is that the state order is no longer the measurement
order.** `OUT_OF_SAMPLE_PASSED -> WALK_FORWARD_PASSED -> SENSITIVITY_PASSED ->
MONTE_CARLO_PASSED` is unchanged as a state sequence, but those three
transitions now REPLAY pre-OOS evidence
(`reason="walkforward:replayed-pre-oos-evidence"` and its siblings) and
dispatch no backtest at all. A reader who takes the state list as a schedule
will look for a post-holdout walk-forward run that does not exist.

**Durable operator jobs became supervisable (048-051, 053-057).** Jobs carry an
active owner enforced on insert and update, drives and profile captures carry
deadlines, a failed drive has an explicit write-once replacement authority
(`drive_recoveries`), and a running job appends contiguous monotonic progress
(`operator_job_progress`). The watchdog terminates a job only on sealed
evidence (`operator_job_watchdog_*`); an unproven stall is not a stall. 054 and
057 add the rowid re-insert guards their own tables' first migrations left
open — the same `REPLACE`-bypass class migrations 021-024 closed for the
earlier write-once tables, and the same lesson: a write-once guard keyed only
on the domain key admits a rowid-collision `REPLACE`.

**Real-tick coverage became a declared campaign policy (052).**
`campaign_robustness_configs.real_tick_admission_policy` records what coverage
the campaign accepts, and capture refuses incomplete coverage rather than
proceeding on a partial dataset.

**Closed-bar divergence is an audited pause only when exposure is possible (059).**
Valid closed-bar divergence with no potentially exposed operation records is
recorded/notified and continues automatically. Potential exposure pauses for an
audited continue/reject decision; a decision persists only, and the next
sanctioned drive resumes the exact committed attempt without rerun. Potentially
exposed is a conservative upper bound, not proof of a changed result. Non-OOS
weights are net/gross-profit/gross-loss fractions, not counts. Invalid evidence
remains a hard block and `evaluate_on=tick` remains strict. Pending final-OOS
decisions server-hide performance derivations to protect the write-once look.

**Detached-owner claim release.** The detached per-job owner, not its requester, holds containment; requester exit never kills it. If the owner dies, Job close kills the tree and the result is `lost`, because in-memory evidence cannot be reconstructed. Migration 061 records an immutable epoch for every acquired claim: operator-job epochs require their exact binding and tree-end authority; direct-CLI epochs remain reboot-offline-only. Only fixtures genuinely predating the epoch table may use strict legacy attribution; migration timestamps are never epoch authority. The research-only audited MCP claim-release operation consumes only exact owner-absent kill-on-close proof: never timeout, force, or PID evidence. It keeps the attempt `DISPATCHED` and evidence-free while clearing the same exact claim fields under immutable authority. This is neither existing POST recovery nor offline recovery, which do not carry that bound proof. Regression note: requester-side timeout once raced a late detached owner into launching after durable failure; admission now rechecks the queued authority before payload creation.

**Pre-Model4 screening is an explicit opt-in (060).** Existing campaigns retain their flow because `screening_opt_in` defaults false. An opted-in checkpoint persists after all M1 in-sample robustness and before Model4: an authenticated operator `continue`/`reject` records only a decision, and the next authorized drive resumes. Robustness replay reuses persisted evidence idempotently. Rejection creates neither Model4 work nor a calibration row; M1 supports selection/discard only, never approval. Policy-scoped calibration is global across matching `policy_sha256` campaigns, has operator-selection bias, compares M1 and Model4 under possible current-swap drift, and reports rates only once the backend supplies enough evidence.

**Execution fidelity became a closed funnel (058).** The current profile runs
exploration and robustness with Model1, freezes an ordered two-point shortlist,
then revalidates its first member under attested Model4 and uses the predeclared
second member only if the first fails. The accepted run also supplies causal
evidence. Both attempted members count as search cost; if both fail, the
candidate is rejected before OOS. Final OOS remains Model4.

This is not a configurable family of policies. `rtb.fidelity` accepts only the
canonical `funnel-v1` document represented by its closed policy object; its
Model assignments, shortlist width, and calibration threshold are code-defined.
Model1 evidence is structurally selection-only, and every decisive-revalidation
row references a committed professional-stage attempt whose requested and
observed models are Model4.

### The tester data model — which stages read M1 bars and which read real ticks

Recorded here because it is a delivered structural property, not a tuning
knob, and because it is what makes the two-phase optimization worth its
complexity. `TesterExecutionProfile.decisive_status` is `PROFILE_ELIGIBLE`
only at `model == 4`; `rtb.tester.exploratory` asserts the opposite
(`require_non_decisive()`). Screening evidence and approval evidence are
different types.

| Stage | MT5 `Model` |
|---|---|
| Smoke, MCP `run_smoke`/`run_semantic`, full in-sample | 1 (M1 OHLC) |
| Funnel exploration — the whole grid | 1 (M1 OHLC) |
| Funnel robustness — sensitivity and classic walk-forward | 1 (M1 OHLC) |
| Funnel decisive revalidation — ordered shortlist | **4 (real ticks)** |
| Funnel causality | **4**, supplied by the accepted revalidation run |
| Final OOS | **4 (real ticks)** |
| Legacy true walk-forward / causality without `execution_fidelity` | **4 (real ticks)** |
| Monte Carlo | none — resamples persisted deals |

Measured on campaign-15-equivalent windows, the former sequential route was
about 43 hours; the current funnel is about 7 hours when the first shortlist
member passes. A first-member failure adds the predeclared second full-window
Model4 revalidation. No expected average is published until operational
calibration has enough observations. Derive dispatch breadth from the active
profile and code rather than copying a run count into this document; see
`CLAUDE.md` for the measurement context.

---

## Phase 1 — Foundation & Safety Substrate  ✅

Stacked-to-main chain of 5 PRs plus one inserted safety-hardening slice
(`openspec/changes/archive/2026-07-19-phase-1-foundation/`):

| PR | Scope | Status |
|---|---|---|
| PR1 | Scaffolding, toolchain, orientation docs | **Done** |
| PR2 | Read-only MT5 client (`mt5client/`: connection, account, history, market) | **Done** |
| PR3 | Terminal registry (`registry/`: models, loader, `config/terminals.yaml`) | **Done** |
| PR4 | Permissions / capability model (`permissions/`: capabilities, factory, structural source-scan test) | **Done** |
| PR4.5 | Safety hardening (`ReadOnlyMT5Proxy` runtime allowlist, scan-gate soundness, `ToolSet`/`MODE_CAPABILITIES` integrity) — inserted post-hoc per adversarial risk review | **Done** |
| PR5 | MCP server (`mcp/server.py`) + account-mode detection | **Done** |

Key safety property: no MCP server bound to an `audit_readonly` (demo/real)
terminal can construct or expose any trade/order-mutation capability —
structural absence at the type layer (the `Capability` enum has no trade
member) AND at the runtime object graph (`ReadOnlyMT5Proxy` makes
`order_send` unreachable through `MT5Connection.api`). Toolchain runs on
Python 3.14 (`.venv`); `.python-version` = 3.14 after cp314 wheels were
confirmed. Close-out: 91 passed / 1 deselected (`mt5live`), ruff clean.

**The `compile`/`backtest`/`optimize` MCP tools are DECLARATION-ONLY, and
that is settled — not a pending item.** They register for `research` mode
and return a fixed `not_implemented` result; they never reach a compiler,
tester, or optimizer. This is easy to misread as Phase-1 wiring nobody
ever finished, so state it plainly:

- **The engines exist and are wired — elsewhere.** `rtb.tester.compile.
  compile_ea()`, `rtb.tester.backtest.run_backtest()`, and
  `rtb.optimization` are driven state-by-state by `rtb.orchestrator.
  driver.run_candidate_pipeline()` (Phase 9a/9-front). System A is an
  UNATTENDED factory, so its execution surface is that driver, not an
  operator-driven tool protocol; exposing the same engines as MCP verbs
  would add a second entry point into the campaign state machine that
  bypasses the driver's gate chain.
- **The operator-facing half already shipped under a different
  capability.** `compile_project`/`run_smoke`/`run_semantic`
  (`Capability.VERIFY_STRATEGY`, RTB-Flow slice 4b-ii) cover
  design-scoped compilation and test runs. That change explicitly
  considered and REJECTED overloading these three members instead —
  `design-slice4b-ii.md` § "Why NOT wire the existing placeholders": no
  1:1 fit exists (`OPTIMIZE` maps to nothing, `BACKTEST` would fan out to
  two tools) and it would conflate two registration paths.
- **Deleting them is a spec change, not a cleanup.** Spec
  `terminal-permissions`, requirement "`research` Mode Declares
  Compile/Backtest/Optimize, No Execution", scenario "research_01 has no
  trade tool", asserts the three tools ARE registered.

## Phase 2 — Strategy Tester Runner  ✅

Tracked as SDD change `phase-2-strategy-tester`
(`openspec/changes/archive/2026-07-19-phase-2-strategy-tester/`).
Stacked-to-main chain of 6 PRs (+ a pre-PR2 guard-hardening slice):

| PR | Scope | Status |
|---|---|---|
| PR1 | Foundation + fail-closed launch guard (`errors.py`, `guard.py`) | **Done** |
| PR2 | Choke-point process control (`process.py`) | **Done** |
| PR3 | EA compilation (`compile.py`) | **Done** |
| PR4 | Backtest single run (`config_gen.py`, `backtest.py`) | **Done** |
| PR5 | Report parsing (`report.py` + fixture) | **Done** |
| PR6 | Integration, public API, real-terminal E2E gate, structural re-check | **Done** |

New package `rtb.tester` ports psyb0t/mt5-httpapi tester logic (ini/set
builders, launch, report parse) to native Windows. Every
`terminal64.exe`/`metaeditor64.exe` spawn funnels through ONE guarded
choke point (`process.launch()`), reachable only via a
`guard.approve()`-minted `ApprovedTarget` for a `research`-mode terminal —
`audit_readonly` (demo/real) terminals are refused unconditionally, fail
closed, no override path (risk-review `rtb-mt5/phase2-tester-safety-constraint`).
The guard canonicalizes `..` before its prefix check and the launcher
independently re-verifies `realpath(approved.path)` under the research
prefix at spawn time (adversarial-review hardening
`rtb-mt5/phase2-guard-hardening`). A standing structural source-scan test
proves `process.py` is the single `subprocess` importer in the package.

Public API (`rtb.tester.__init__`): `approve`, `ApprovedTarget`, `launch`,
`ProcessRunner`, `ProcessResult`, `compile_ea`, `run_backtest`,
`parse_report` + report dataclasses, `run_research_pipeline`, and the full
`TesterError` hierarchy. Close-out: 195 passed / 2 deselected
(`mt5live`, `real_terminal`), ruff clean.

**Resolved:** the earlier `config/terminals.yaml` ↔ guard-prefix mismatch
(lowercase `research_01` paths vs. the `C:/MT5/Research-` prefix) is FIXED —
the shipped config now uses `C:/MT5/Research-01/…` matching
`DEFAULT_RESEARCH_PREFIX`, covered by the regression test
`backend/tests/test_shipped_config_guard.py`.

**Real-terminal validated (2026-07-20).** The genuine real-terminal E2E
(`test_tester_e2e.py`, `@real_terminal`) ran and **PASSED** against a real
`research_01` MT5 terminal for the first time — the full
`approve→compile→backtest→parse` chain, no fakes. Driven by a deterministic
smoke EA (`C:/MT5/Research-01/MQL5/Experts/RtbSmokeTest.mq5`, alternating
long/short round-trips); the parser extracted 480 trades / 960 deals from
the produced report. The report parser's fixture
(`backend/tests/fixtures/tester_reports/real_backtest_report.htm`) is a
GENUINE captured MT5 `.htm` (not a donor approximation) — re-validation
resolved. The launch guard's fail-closed isolation was confirmed live (it
refused to run against an already-open terminal it did not spawn). Still
gated by default (`-m 'not mt5live and not real_terminal'`), run explicitly
with `RTB_E2E_MQ5_PATH` + `RTB_E2E_TERMINAL_ID`.

**Deferred (not blockers):** hedging-classification is only exercised
sequentially so far (the smoke EA holds one position at a time) — truly
validating hedged, simultaneously-opposing positions needs an EA that
holds a long and a short at once; optimization sweeps / job queue /
walk-forward are later phases.

**The hedging ACCOUNT half of that is now satisfied (2026-07-27).**
`research_01` and `darwinex_demo` both authorize demo login 12345678,
which reports `ACCOUNT_MARGIN_MODE_RETAIL_HEDGING` (2) — confirmed live
through `detect_account_mode()`, which returned `AccountMode.HEDGING`
against the real terminal. So the blocker was never the account: it is
`RtbSmokeTest.mq5` itself, whose tester log shows strictly sequential
open→close cycles and never two simultaneous legs. Closing this needs a
NEW instrumented EA, not a different broker account.

## Phase 3 — Persistence & Analytics  ✅

Tracked as SDD change `phase-3-persistence-analytics`. Stacked-to-main
chain of 4 PRs (+ a mid-PR1 identity-model correction):

| PR | Scope | Status |
|---|---|---|
| PR1 | Schema + migrations + repositories (`rtb.storage`) | **Done** |
| PR2 | Idempotent report ingestion (`rtb.storage.ingest`) | **Done** |
| PR3 | Deterministic deal analytics (`rtb.analytics`) | **Done** |
| PR4 | Baseline + comparison (`BaselineRepository.approve()`, `rtb.analytics.baseline`) | **Done** |

New packages `rtb.storage` (stdlib `sqlite3` only — WAL, foreign keys,
append-only `PRAGMA user_version` migrations) and `rtb.analytics`
(`pandas`/`numpy` pure functions over loaded deals, no SQL of its own),
strictly separated. `ingest_report()` is the sole bridge from Phase 2's
`BacktestReport` into `backtests`/`deals`, idempotent per content-hash run
identity. `compute_deal_analytics()` produces a deterministic,
JSON-serializable metric set (net profit, profit factor, max drawdown,
trade count, win rate, avg/median duration, commission+swap, long/short
bias, monthly breakdown) with an explicit no-guess degraded fallback
(`pairing_ok=False`) for ambiguous entry/exit sequences.

**Strategy identity model** (corrected mid-PR1, Engram
`rtb-mt5/strategy-identity-model`): `strategy_id` is the STABLE lineage key
shared across every version; `(strategy_id, version)` is UNIQUE;
`magic_number` is UNIQUE PER VERSION (globally unique) — never a shared
lineage key, since it is the per-running-EA account-isolation key.

Baseline approval is manual-only (never auto-promotion), demote-then-promote
in one transaction, so exactly one baseline is active per `strategy_id`
lineage (partial unique index `idx_baselines_one_active_per_strategy`). A
new version does NOT auto-carry its predecessor's baseline
(`get_active_for_version()` returns `None` until explicit re-approval).
`compare_to_baseline()` reports per-metric raw + percentage deviation with
NO pass/fail/threshold field — threshold-based audit classification is
Phase 7's scope. Dependencies added: pandas, numpy (cp314 wheels
confirmed). Close-out: 238 passed / 2 deselected, ruff clean; no Phase 1/2
file modified.

## Phase 4 — Campaign state machine + OOS write-once lock  ✅

The anti-overfitting heart. Delivered across three archived SDD changes:
`phase-4-campaign-state-machine`, `phase-4b-resilience-hardening`, and
`phase-4c-real-terminal-compat` (all under `openspec/changes/archive/`).
The out-of-sample result is write-once and regeneration is structurally
blocked — enforced by four independent layers (migration-002
UPDATE/DELETE/second-insert triggers on `oos_results`, the state-machine
guard, repository refusal, and `record_oos_result` as the sole entry to
`OUT_OF_SAMPLE_PASSED`), not by discipline. Restart-proof (the lock is
derived from row existence, not a flag). Per-limit `CAMPAIGN_REJECTED`,
fail-closed transitions, campaign-scoped ownership. Cleared its
**Judgment Day gate** (CRITICAL on OOS/state binding fixed in two
rounds). `phase-4c` added real-terminal compatibility fixes surfaced by
the first live-terminal validation (relative `Expert=`, `/portable`,
absolute paths, `.htm` report resolution, per-terminal portable flag,
cold-start IPC timeout).

## Phase 5 — Robustness engines  ✅ COMPLETE

Tracked as SDD change `phase-5-monte-carlo-robustness`
(`openspec/changes/archive/2026-07-20-phase-5-monte-carlo-robustness/`).
New package `rtb.robustness` (PR1): a deterministic Monte-Carlo engine —
one `Generator(PCG64(seed))` with an sha256-derived, collision-resistant
seed, four fixed-order resampling methods (cost/reorder/bootstrap/dropout),
`np.percentile(method="linear")` pinned, fail-closed typed input, and
fail-closed `MonteCarloConfig` bounds (`n_simulations` 1..100_000,
`dropout_rate` ∈ [0,1], `ruin_threshold_pct` ∈ (0,100), `min_trades` ≥ 1).
The Monte-Carlo gate (PR2, `campaign.montecarlo_gate`) drives
`SENSITIVITY_PASSED → MONTE_CARLO_PASSED | CANDIDATE_REJECTED` in ONE
atomic transaction (mirroring `record_oos_result`), enforces campaign
limits as a standalone prior step, guards candidate↔campaign ownership,
and preserves the OOS write-once lock (the plain candidate `UPDATE` still
fires the migration-002 trigger). New STRICT `monte_carlo_results` table
(migration 004). Cleared a full **Judgment Day + 4R** review: a CRITICAL
gate two-transaction atomicity gap and a Monte-Carlo dropout math bug
(streak/expectancy distortion) both fixed and iterated to green; verify
PASS (746 tests).

**Walk-forward — done** (SDD change `campaign-walk-forward`,
`openspec/changes/archive/2026-07-20-campaign-walk-forward/`). New package
`rtb.walkforward`: a pure rolling fold-window generator (N=5,
non-overlapping, pinned arithmetic) **confined to the in-sample range
`train_start_utc..oos_start_utc`** — folds never touch the locked OOS
window, preserving the one-look invariant beyond the storage lock. Each
fold loops the existing tester `run_backtest()` (no native optimizer —
deterministic orchestration over N deterministic single backtests). Gate
`campaign.walk_forward_gate` mirrors the Monte-Carlo gate (single atomic
transaction, standalone limits, ownership + fold-confinement guards, OOS
lock preserved). Default stability criterion targets the one-lucky-window
failure mode (`profitable_fold_fraction ≥ 0.6 AND total_net_profit > 0 AND
max_fold_profit_share ≤ 0.65`). Per-fold failure = abort-and-raise, no
mutation, retry-safe. Migration 005 `walk_forward_results`. Cleared a full
**Judgment Day + 4R** (no CRITICAL; two fix rounds hardened fold
confinement and criterion validation); verify PASS (851 tests).

> An early exploration **flipped the assumed dependency**: walk-forward
> and sensitivity do NOT need a native MT5 optimization sweep — looping
> `run_backtest()` is both simpler and a stronger determinism guarantee.

**Sensitivity — done** (SDD change `campaign-sensitivity`,
`openspec/changes/archive/2026-07-20-campaign-sensitivity/`). New package `rtb.sensitivity`:
a pure OAT (one-at-a-time) perturbation-grid generator -- baseline point
at index 0, each declared parameter varied `±n_steps` around its base
value while every other parameter holds at its optimum (linear
`total = 1 + Σ 2·n_steps`, cross-product explicitly rejected), bound to
the candidate's own parsed `params_json` with typed `GridSpecError` on
an absent parameter, a bool/non-numeric base value, an int-base/
float-step mismatch, or a generated value outside a declared bound (NO
clamping) -- and a hard `MAX_GRID_POINTS=50` cap checked BEFORE any point
is generated. Each grid point loops the existing tester `run_backtest()`
over the SAME shared in-sample window (no native optimizer, same
determinism guarantee as walk-forward). Gate `campaign.sensitivity_gate`
mirrors `walk_forward_gate` (single atomic transaction, standalone
limits, ownership guard, an evidence-binding + window-confinement guard
closing the "grid computed around a different candidate's optimum" and
"OOS-touching evaluation window" gaps). Default stability criterion
targets the isolated-peak failure mode
(`baseline_net_profit > 0 AND robust_point_fraction >= 0.7`, a neighbor
counting as robust iff profitable and retaining >= 50% of the baseline's
net profit). Per-point failure = abort-and-raise, no mutation,
retry-safe. Migration 006 `sensitivity_results`, additive on top of
migration 005 (001-005 golden-hash-pinned, byte-identical). Wires the
final Phase 5 edge, `WALK_FORWARD_PASSED -> SENSITIVITY_PASSED |
CANDIDATE_REJECTED`. Cleared a full **Judgment Day + 4R** (no CRITICAL;
two fix rounds completed the evidence-binding guard over both persisted
collections, pinned the migration-005/006 golden hashes, persisted the
evaluation window, and fixed a float-precision false-reject the strict
guard itself introduced); verify PASS (975 tests).

A native MT5 **tester-optimization** sweep remains a separate, optional
later upgrade — deferred and gated on first capturing a real
optimization-output fixture (avoiding the `report.py` format-guessing
mistake), and was never required to complete Phase 5.

## Phase 6 — Approved-package freezing  ✅

Tracked as SDD change `phase-6-approved-package-freezing`. Freezes an
approved candidate into an immutable, checksummed, versioned package —
the reproducible, tamper-evident handoff from System A to System B. New
pure module `rtb.campaign.manifest`: `build_manifest()` snapshots
strategy identity, candidate params (VERBATIM), `code_sha256`, and all
four upstream evidence rows (`*_json` columns embedded verbatim, floats
via `repr()`, no DB row ids) into a canonical `json.dumps(sort_keys=True,
separators=(",",":"))` document; `package_sha256` checksums those exact
bytes so the stored `manifest_json` re-hashes forever;
`hash_ea_source()` is a read-only, stat-before-read, 10 MiB-bounded,
streamed sha256 of the caller-supplied `.mq5`/`.ex5` source (bytes not
archived — a documented limitation).

New gate `rtb.campaign.approval_gate.freeze_approved_package()` is the
SOLE path onto `APPROVED_FOR_DEMO` — evidence-completeness-gated, not
criterion-gated: it fails closed with `IncompleteApprovalEvidenceError`
(no mutation, campaign never rejected) unless all four upstream
robustness-evidence rows are present and `passed=1` (OOS additionally
bound to the same candidate, and `candidate.lineage_strategy_id` bound
to the supplied strategy), then inserts the write-once `approved_packages`
row FIRST and only then updates candidate state, in one atomic
transaction — retry-safe, read-only against every evidence table.
`machine.transition()` now refuses `APPROVED_FOR_DEMO` unconditionally
(guard 2.5, mirroring the OOS lock), closing the OOS-edge portion of
standing follow-up (a) below. Migration 007 (additive, 001-006
golden-hash-pinned unchanged): write-once `approved_packages`, write-once
hardening on the three Phase-5 evidence tables, and THE LOAD-BEARING
STRUCTURAL LOCK — `candidates_approved_for_demo_requires_package`
(`BEFORE UPDATE ON candidates`, mirrors migration 002's
`candidates_oos_passed_requires_passed_result`) — a raw
`UPDATE candidates SET state='APPROVED_FOR_DEMO'` with no prior
`approved_packages` row is refused at the database layer, independent of
the state-machine guard. Verify PASS (1101 tests), ruff clean.

## State-Machine Structural Hardening  ✅

Tracked as SDD change `state-machine-structural-hardening`. Closes the
last structural gaps in the robustness chain, resolving standing
follow-up (a) and the "Evidence-table INSERT-origin guards" and
"SQLite < 3.47 SQL-grammar guard" follow-ups below in full.

- **(A) `machine.transition()` refusals.** `WALK_FORWARD_PASSED` /
  `SENSITIVITY_PASSED` / `MONTE_CARLO_PASSED` are now refused
  unconditionally (guards 2.6-2.8, mirroring the OOS/`APPROVED_FOR_DEMO`
  refusals), one shared `RobustnessGateWriteOnceViolationError`. Each of
  the five gate-guarded targets (`OUT_OF_SAMPLE_PASSED`,
  `WALK_FORWARD_PASSED`, `SENSITIVITY_PASSED`, `MONTE_CARLO_PASSED`,
  `APPROVED_FOR_DEMO`) is now structurally reachable ONLY via its own
  sanctioned gate — never a bare `transition()` call.
- **Gate reorder.** All three robustness gates (`walk_forward_gate`,
  `sensitivity_gate`, `montecarlo_gate`) now insert their evidence row
  BEFORE the candidate-state UPDATE, inside the same single
  `with transaction(conn):` block — mirroring `record_oos_result()`'s
  and the approval gate's own insert-before-update discipline. Order-only
  change; atomicity/rollback/retry/ownership/evidence/aggregate guards
  and the migration-002 OOS-lock trigger are unaffected.
- **(B)+(D) Migration 008** (`user_version` 7→8, additive, 001-007
  golden-hash-pinned unchanged): three `BEFORE INSERT` insert-origin
  triggers on `walk_forward_results`/`sensitivity_results`/
  `monte_carlo_results` (mirroring migration 003's `oos_results_insert_
  requires_owned_optimized_candidate`) requiring the candidate to be in
  each table's own exact prior state at insert time, and three
  `BEFORE UPDATE ON candidates` evidence-required triggers (mirroring
  migration 002/007) requiring a `passed=1` evidence row before
  `WALK_FORWARD_PASSED`/`SENSITIVITY_PASSED`/`MONTE_CARLO_PASSED` may be
  entered. Together with the OOS lock and the approval lock, the whole
  chain is now bidirectionally airtight by induction at every edge up to
  `APPROVED_FOR_DEMO` — resolves "Evidence-table INSERT-origin guards"
  below. `CANDIDATE_REJECTED` remains deliberately unguarded.
- **(C) RAISE-lint.** A standing structural test in
  `test_storage_schema.py` scans the whole `schema.py` source for any
  `RAISE(...)` call concatenating its message with `||` (SQLite < 3.47
  incompatible) — resolves the "SQLite < 3.47 SQL-grammar guard" follow-up
  below.
- Large fixture-rewrite surface: every raw-insert test helper that used
  to jump a candidate directly to an advanced state then backfill
  evidence now stages it correctly (evidence inserted before each rung's
  UPDATE), across `test_campaign_machine.py`, `test_storage_campaigns.py`,
  `test_storage_schema_migration_004/005/006/007.py`,
  `test_montecarlo_gate.py`, `test_sensitivity_gate.py`, and
  `test_approval_gate.py` (whose now-unconstructible-at-v8 missing-
  evidence classes are pinned to a migration-007-only connection —
  mirroring migrations 004/005/006's own `target_version=` pinning
  precedent). `test_campaign_integration.py`'s E2E happy path now drives
  the three robustness hops through the REAL gates (real builders,
  explicit Monte-Carlo seed) instead of raw `transition()` + backfill.
  New `test_storage_schema_migration_008.py` mirrors 007's shape.
- **Airtight closure (Judgment Day + 4R fix round).** The review (two
  blind judges + risk; reliability/resilience/readability self-reviewed
  after the session's 200-agent cap) found NO CRITICAL, but all three
  delegated reviewers converged on one residual: the six triggers above
  stop every SINGLE-statement raw forge, yet an attacker connection with
  `PRAGMA recursive_triggers = OFF` could still `INSERT OR REPLACE` a
  forged `passed=1` evidence row (the three evidence tables lacked a
  `*_one_per_candidate` BEFORE INSERT trigger) and could reopen a
  `CANDIDATE_REJECTED` candidate (no DB-level terminal lock). Migration 008
  now also adds three `walk_forward_results`/`sensitivity_results`/
  `monte_carlo_results` `*_one_per_candidate` triggers (abort REPLACE
  regardless of `recursive_triggers`, mirroring `oos_results_one_per_
  campaign`) and `candidates_no_reopen_after_rejected` (mirroring
  `campaigns_no_reopen_after_rejected`) — making the chain airtight even
  against a foreign raw connection. The RAISE-lint scanner was also
  hardened (case-insensitive `RAISE(` match; `||` detected only OUTSIDE
  string literals). Verify PASS (1149 tests), ruff clean.

## Phase 7 — Demo/real audit tooling (System B)  ✅

Tracked as SDD change `phase-7-audit-tooling`. The System-B counterpart to
the automatic research factory: an **on-demand audit** that compares a
live/demo trading window against the frozen research envelope and yields a
fail-closed **PASS / FAIL / BLOCKED** verdict — this is where the
threshold policy lives (Phase 3 shipped `compare_to_baseline()` with
per-metric deviations but deliberately no pass/fail, deferring
classification to here). New pure package `rtb.audit` (compute only; SQL
confined to `storage/audits.py`): a live-deal adapter that widens
`mt5client.DealRecord`/`AccountInfo` with fields the raw MT5 payload
already carries and deterministically reconstructs the running balance
over the FULL `epoch → now` history (mandatory deposit anchor, ordered by
`(time, ticket)`, cross-checked against the current terminal balance —
fail-closed BLOCKED on any of five preconditions); a frozen fail-closed
`AuditThresholdConfig` + pure `evaluate_audit()` over the Phase-3
`BaselineComparison`; and `run_audit()` wiring the vertical to a write-once
`audit_results` row (migration 009, additive; 001-008 golden-hash-pinned
unchanged) keyed by an idempotency hash over the audited window + active
baseline identity. **Envelope** = Phase-3 baseline for the per-metric
computation + `approved_package_id` FK for provenance (missing/stale
baseline → BLOCKED, never PASS). **Verdict** = overall PASS/FAIL/BLOCKED
plus the per-metric deviation payload persisted; FAIL is informational
(mutates nothing). **Same** threshold policy for demo and real. Trigger is
library-only (`run_audit()`); an MCP audit tool was deferred here and is
now **DECIDED AGAINST** (2026-07-28) — the trigger surface is
`POST /audits/run`, and `docs/ARCHITECTURE.md` § "Why System B's audit is
not an MCP tool" carries the four reasons and the reopen condition. The safety
invariant holds unchanged: no trade/order-mutation surface, no
`Capability`/`MODE_CAPABILITIES` change, `rtb.audit` pure read/compute, and
the structural source-scan test was extended to cover `rtb/audit/`.

Cleared a full **Judgment Day (2 blind judges) + 4R** with **5 bounded fix
rounds** iterating to green: the review found and closed audit-hash
under-keying (stale verdict on re-audit after a baseline change — now keyed
on the active baseline identity + a BLOCKED-stage discriminator), an
`INSERT OR REPLACE` rowid write-once bypass under
`recursive_triggers = OFF` (new `audit_results_one_per_id` BEFORE INSERT
guard, mirroring the migration-008 lesson), a lexicographic/unvalidated
window-bound mis-filter (canonical UTC normalization used for both the
filter and the hash), cash-flow (`type='balance'`) deals distorting
drawdown (excluded from the analytics window while still driving
reconstruction), a `_is_adverse` negative-baseline sign inversion, the
window_end-anchored cross-check that blocked all historical audits
(reconstruct to now), and a since-inception window-seed regression
(positional seed off the guaranteed anchor). Verify PASS-WITH-NOTES; 1233
tests passed / 1 deselected, ruff clean.

## Phase 8 — Frontend & portfolio  ✅

Phase 8 was one undesigned roadmap line bundling four heterogeneous
concerns; it is decomposed into ordered, SDD-change-sized slices (umbrella
exploration `openspec/changes/archive/2026-07-27-phase-8-frontend/explore.md`):

| Slice | Scope | Status |
|---|---|---|
| **8a** | Minimal read-only FastAPI backend (`rtb.api`) + fail-closed audit-execution endpoint | **Done** |
| 8b | React app shell consuming 8a | **Done** |
| 8c | MLflow experiment tracking | **Done** (cp314 wheels confirmed) |
| 8d | skfolio portfolio selection | **Done** |

### Phase 8a — Web API  ✅

Tracked as SDD change `phase-8a-web-api`. A local, single-user FastAPI
backend (`rtb.api`, bound `127.0.0.1`, no auth for its ordinary local
projections) over the Phases 1-7 storage/analytics: read endpoints (list campaigns; campaign + candidate
detail with the full robustness-evidence chain; list approved packages;
list/get stored audit results) plus ONE fail-closed audit-EXECUTION
endpoint `POST /audits/run` that runs `run_audit()` against a
registry-named `audit_readonly` terminal (mode validated BEFORE connect,
guaranteed disconnect, process-serialized MT5 access). Added four additive
read-only `list_*` repository methods + `ApprovedPackageRepository.exists`
(no schema change). HTTP taxonomy: BLOCKED verdict → 200 (the audit ran);
unknown id → 404; wrong-mode terminal → 403; malformed input → 422 with no
row written; connection failure → 503. Later divergence and screening decision
endpoints introduced scoped bearer authentication; ordinary local projections
remain unauthenticated. The safety invariant is unchanged
and now GENUINELY structural for the web layer: no trade surface, no
`Capability`/`MODE_CAPABILITIES` change, and `rtb.api` never imports
`rtb.tester` — enforced by lazily re-exporting `rtb.storage.ingest`
(PEP 562) so the process-launch surface no longer transitively loads, with
a subprocess test proving it. `fastapi` added (`uvicorn`/`httpx` already
present; all pure-Python cp314 wheels). Cleared a full **Judgment Day + 4R**
with 2 bounded fix rounds to green (the reviewers' "red suite" alarm was a
FastAPI-0.139.2 `_IncludedRouter` route-iteration artifact — the
no-mutation-route test was silently vacuous and is now non-vacuous;
real findings closed: MT5-singleton serialization, blanket `KeyError→404`
removal, window-bound validation, package-existence 404, and the
transitive-`rtb.tester` leak). Verify PASS; 1285 passed / 1 deselected,
ruff clean.

**Hardening follow-ups — done** (SDD change `phase-8a-api-hardening`,
`openspec/changes/archive/2026-07-20-phase-8a-api-hardening/`): loopback
`Host`-header restriction (`TrustedHostMiddleware`), 5xx error-detail
hygiene (generic 502/503 bodies, no path/MT5-code leak; descriptive 4xx
kept) with full server-side logging of every mapped exception (incl.
422/local-404), and a behavior-preserving extraction of the window parsing
into public `rtb.audit.window` (shared by `rtb.audit.runner` and
`rtb.api.models`, ending the private-import coupling). Cleared Judgment Day
+ 4R (no CRITICAL, 1 fix round); verify PASS, 1304 passed / 1 deselected.
**Still deferred (intentional / minor):** pagination on list endpoints
(single-user v1 non-goal); IPv6 `[::1]` allow-list entry (bind is
`127.0.0.1` only); explicit terminal-id attribution in 5xx log lines.
All three are entries 1-3 of `docs/NON-GOALS.md`, which carries the
evidence in the source and the condition that would reverse each one.

### Phase 8b — React shell  ✅

Tracked as SDD change `phase-8b-react-shell`
(`openspec/changes/archive/2026-07-20-phase-8b-react-shell/`). A greenfield
Vite + React + TypeScript app under `frontend/` consuming the Phase-8a API:
a typed API client (hand-written TS interfaces mirroring the pydantic
models), 7 pages (campaigns list → campaign detail + candidates → candidate
detail with the full 4-block robustness-evidence chain → approved packages
→ audit results per-package + global → a fail-closed audit-trigger form for
`POST /audits/run`), with loading/error/empty states throughout. Consumes
the backend via a MANDATORY Vite dev-proxy (`/api → 127.0.0.1:8010`,
`changeOrigin:false` + `rewrite` stripping `/api` — the backend routers are
unprefixed and there is no CORS). The client maps the full HTTP taxonomy
(200 incl. a BLOCKED verdict as a valid result; 403/404/422/502/503; the
generic 5xx `detail` is never parsed) to a discriminated `ApiResult` union.
TypeScript `strict` is on. Tests are **Vitest + React Testing Library**,
entirely separate from `pytest`. Cleared a full **Judgment Day + 4R** (one
real CRITICAL — a missing `strict` tsconfig flag — fixed, plus unsafe-cast
removal, api-client hardening, and test-gap fills; a focused re-judge's two
further "CRITICAL"s were empirically REFUTED — the oxlint `exhaustive-deps`
disable provably works and the generic-table type widening is inherent to a
generic renderer). Verify PASS; `npm run build` green under strict, 61
Vitest tests pass, `npm run lint` clean, and the Python suite is untouched
(1304 passed / 1 deselected) — 8b changes no `backend/` file.

**Deferred (non-goals):** production static-hosting / preview-proxy story,
OpenAPI type codegen (hand-written mirror accepted), charts/real-time/
pagination UI.

### Phase 8c — MLflow experiment tracking  ✅

Tracked as SDD change `phase-8c-mlflow-tracking`
(`openspec/changes/archive/2026-07-20-phase-8c-mlflow-tracking/`). The
`docs/ARCHITECTURE.md` cp314 wheel gate was executed and PASSES —
`pip install --only-binary=:all: mlflow` (and `skfolio`) resolves fully on
the 3.14 venv (cp314 wheels exist for mlflow, scikit-learn, scipy, pyarrow,
cvxpy, clarabel, …); no re-pin to 3.13. New NON-INVASIVE package
`rtb.tracking` (store / translate / logger): a pure observer that logs
ALREADY-COMPUTED candidate + robustness-evidence records to MLflow — one run
per candidate, one experiment per campaign — reusing `run_hash()` for run
identity and byte-exact `*_json` artifacts (`log_artifact` with
`newline=""`, guarding the Windows `\r\n` corruption `log_text` would cause),
plus `param.*` from `params_json` and a `rtb.candidate_state` tag. Uses an
explicit `MlflowClient(tracking_uri=…)` (no ambient-global leak) and a
repo-anchored local file store under gitignored `backend/var/mlruns/`. Makes
**ZERO edits** to any safety-reviewed engine/gate/schema file — automatically
covered by the whole-tree source-scan; no `Capability`/migration/golden-hash
change. Honest scope: a logging LIBRARY + a demonstration driver (chaining the
real gates to `APPROVED_FOR_DEMO`), NOT live-pipeline auto-instrumentation —
because no campaign orchestrator exists yet (the gates are only called from
tests). Cleared **Judgment Day + risk + reliability** (no CRITICAL; 1 fix
round hardened the store-root anchoring, byte-verbatim artifacts, and test
quality); verify PASS, 1321 passed / 1 deselected, ruff clean.

**Deferred (non-goals):** idempotency/dedup on re-log; `mlflow` vs
`mlflow-skinny` dependency weight; auto-instrumentation of a live campaign
(blocked on the nonexistent orchestrator); MLflow Model Registry; sqlite
tracking backend. Re-log dedup is entry 4 of `docs/NON-GOALS.md` — see
there for why the omission stays cheap to reverse (`rtb.run_hash` is
already written on every run). The parenthetical about the nonexistent
orchestrator is stale; the status correction immediately below is the
current statement.

**Status correction (2026-07-23).** Two claims above are stale, and both
share one cause: `rtb.orchestrator` did not exist when 8c shipped. The
scope note's "no campaign orchestrator exists yet (the gates are only
called from tests)" and the deferred item's "blocked on the nonexistent
orchestrator" were true on 2026-07-20 and false three days later. Phase 9a
shipped the driver, and commit `5331e1d0` then wired `rtb.tracking` INTO
it. That wiring landed as a bare `feat` commit with no SDD change folder,
which is exactly why this document never learned about it. What it is
NOT: auto-instrumentation. The seam is OPT-IN and OFF by default, so a
live campaign is still not instrumented unless the caller asks for it —
that item stays deferred, now for a design reason rather than a missing
orchestrator. See the corrected "Deferred (non-goals)" note closing
Phase 8d for the seam's actual shape.

### Phase 8d — skfolio portfolio selection  ✅

Tracked as SDD change `phase-8d-skfolio-portfolio`
(`openspec/changes/archive/2026-07-20-phase-8d-skfolio-portfolio/`) — the
LAST Phase-8 slice. New NON-INVASIVE package `rtb.portfolio`
(returns / selector / models): reads an approved package's ingested backtest
`deals`, builds a per-strategy monthly fractional-return series
(monthly `net_profit` / the first `type='balance'` deposit deal, fixed-base,
fail-closed if absent), aligns an N-asset return matrix on the INTERSECTION
of month ranges (trade-free in-window months → 0.0, fail-closed below a
tunable `min_overlap`), and runs skfolio
`MeanRisk(MINIMIZE_RISK, VARIANCE, long-only box [0,1], solver="CLARABEL")`
to OUTPUT recommended weights + diagnostics (variance / volatility / per-asset
risk contribution from the module's own `np.cov(ddof=1)`). Deterministic
(pinned solver, no seed). A scale-invariant `eigvalsh` singular-covariance
guard is the SOLE fail-closed protection (skfolio silently PSD-repairs a
non-PD covariance) — verified against collinear / zero-variance / rank-
deficient inputs. **NO trade surface** (it outputs an allocation, never
executes/places anything); ZERO edits to any engine/gate/analytics/storage
file; no `Capability`/migration/golden-hash change; auto-covered by the
source-scan. Honest scope: a computational LIBRARY + a demonstration driver
that chains the real gates to `APPROVED_FOR_DEMO` and wires the first-ever
non-`None` `backtest_id` through `record_oos_result()` (new fixture
territory) — NOT live/large-N portfolio construction.
Cleared **Judgment Day + risk + reliability** (no CRITICAL; 1 fix round —
fail-closed `ReturnSeries` validation, guard-coverage tests, spec/dep
reconcile, scale-invariant singular guard); verify PASS, 1356 passed / 1
deselected, ruff clean.

**Status correction (`phase-8-round2`).** The two premises this section
originally used to justify deferring live portfolio construction — "no
orchestrator exists" and "no stored `approved_package → deals` linkage exists
today" — are both **false since Phase 9a**: `rtb.orchestrator.driver.
run_candidate_pipeline()` exists and threads a real ingest `backtest_id` into
`record_oos_result()`, so `approved_package → candidate → oos_results.
backtest_id → deals` is a live, persisted path. The premises also hid the
blocker that actually mattered: `parse_report()` validates-and-**skips** the
Deals table's leading `type='balance'` row, so a genuinely parsed report never
carries a deposit deal, while `build_return_series()` **required** one — the
two ends of the seam could not be connected at all, and the Phase-8d demo
concealed it by hand-building a deposit row the real pipeline cannot emit.
That seam is fixed on this branch: `build_return_series()` now derives the
fixed base from the first trading deal's running `balance`
(`balance − (profit + commission + swap)`) when no `type='balance'` row is
present, and the Phase-8d demo fixture is pinned to the deal shapes
`parse_report()` actually emits.

**Deferred (non-goals):** live/large-N portfolio construction — still
deliberately deferred, but now for the honest reason: **`rtb.portfolio` is
not wired into the orchestrator**. Nothing under `backend/src/` imports it;
it remains an observer library driven only from demonstration drivers under
`backend/tests/`. Also deferred: per-asset concentration / turnover
constraints; walk-forward rebalancing; trade execution of the allocation
(forbidden — weights are advisory output only). Live/large-N construction
is entry 5 of `docs/NON-GOALS.md`; the forbidden execution of an
allocation is NOT a non-goal in that file's sense — it is the safety
invariant, and it is not open to reversal.

**Correction (2026-07-23) — this claim used to cover `rtb.tracking` too,
and for `rtb.tracking` it is FALSE.** The sentence was written at 09:53 on
2026-07-23, when it was accurate for both packages; commit `5331e1d0`
(`feat(orchestrator): log the evidence chain to rtb.tracking on approval,
as a fail-open observer`) landed at 10:59 the same day and made half of it
wrong. `rtb.tracking` IS
wired into the orchestrator, through an OPT-IN, OFF-by-default seam:

- `rtb.orchestrator.models.TrackingConfig` carries the MLflow store root
  and an injectable `log_candidate_run_fn`, whose default is resolved by
  `_default_log_candidate_run_fn()` — a function-local
  `from rtb.tracking.logger import log_candidate_run`. The import is lazy
  precisely so importing `rtb.orchestrator`, or driving a candidate with
  `tracking=None`, never loads `rtb.tracking` and never pulls in `mlflow`.
- `run_candidate_pipeline(..., tracking=None)` defaults OFF. When a
  `TrackingConfig` IS supplied, `driver._step_monte_carlo_passed()` calls
  `_emit_candidate_tracking()` AFTER the package freeze, i.e. only once the
  candidate has already reached `APPROVED_FOR_DEMO`.

The observer property survives the wiring, and that is the part that
matters for the deferral above: `_emit_candidate_tracking()` only READS
persisted evidence rows and hands them to the logger — it writes to no
engine, gate, or schema table — and its caller fails OPEN. A missing-record
`_TrackingAnomaly`, MLflow being down, or any other `Exception` is logged as
a WARNING and swallowed, leaving the returned `PipelineOutcome` untouched.
Be precise about the guard's reach: it is `except Exception`, so a
`BaseException` (`KeyboardInterrupt`, `SystemExit`) raised from inside the
logger still propagates and the driver returns no outcome at all. Even then
tracking cannot UN-approve the candidate — `freeze_approved_package()` has
already run and committed on the `isolation_level=None` autocommit
connection before the tracking call is made. So tracking can observe a
System-A decision and, in that one interrupt case, cost you the returned
value; it can never flip or undo the decision itself. Note the asymmetry
with `rtb.portfolio`, which has no such seam at all.

**Phase 8 is COMPLETE** — 8a (web API) + 8a-hardening + 8b (React shell) +
8c (MLflow tracking) + 8d (skfolio portfolio) all shipped and archived.

## Phase 9a — Single-candidate research-factory driver (System A)  ✅

Tracked as SDD change `phase-9a-orchestrator-driver`. New package
`rtb.orchestrator` (`__init__`/`errors`/`models`/`driver`): a
synchronous, state-dispatched driver (`run_candidate_pipeline()`) that
re-reads a candidate's persisted `state` fresh every iteration and
drives it through the full gate chain — IS/OOS backtests, walk-forward,
sensitivity, and Monte Carlo gates, and package freezing — feeding
every gate the candidate's REAL persisted inputs (real `run_backtest`/
`run_walk_forward`/`run_sensitivity` output, real ingested OOS deals for
the Monte Carlo series) instead of the fabricated evidence
`test_campaign_integration.py`'s own fixtures use. This closes the
input-fabrication gap flagged under "Orchestrator gate-binding" below.

Entry states `SMOKE_TEST_PASSED .. MONTE_CARLO_PASSED` accepted;
candidate generation/compilation truthing stays out of scope (a later
change's job). 3-way error classification: RETRYABLE tester-execution
errors are retried up to `RetryPolicy.max_attempts`; deterministic
degenerate-data errors return `INCONCLUSIVE` immediately; a gate's own
FAIL is never retried or overridden; anything else (a guard refusal,
`TypeError`, ...) propagates unchanged. Persisted state IS the resume
marker — no hidden stop-early flag anywhere; resuming after a restart
is re-entering the driver at the candidate's own persisted state.

Reaches the tester ONLY via the existing guarded entry points
(`run_backtest`/`run_walk_forward`/`run_sensitivity`, each of which
spawns exclusively through `guard.approve()` → `process.launch()`);
never imports `subprocess`; introduces NO `Capability`/
`MODE_CAPABILITIES`/schema/migration change. Covered by the standing
whole-tree structural source scan
(`TestOrchestratorModuleCoveredByStructuralScan`, mirroring the
audit/api/portfolio precedent). Tested entirely against the fake-tester
DI seam in default `pytest`; one genuine real-terminal end-to-end run
(`test_orchestrator_live_e2e.py`, `@pytest.mark.real_terminal`) stays
GATED — excluded by `addopts`, opt-in through `RTB_LIVE_E2E_MQ5_PATH` —
mirroring the existing `test_tester_e2e.py`/`real_terminal` precedent. It
was UNEXECUTED when this section was written and has since run green
against a real `research_01` terminal (2026-07-27; see "Standing
follow-ups", "Gated-E2E sweep done").

## Phase 9b — Candidate optimization engine + gate (System A)  ✅

Tracked as SDD change `phase-9b-candidate-optimization`. Two PRs landed:

**PR1** — new package `rtb.optimization` (`config`/`grid`/`objective`/
`models`/`runner`): a deterministic, full CROSS-PRODUCT parameter-grid
search over a candidate's IN-SAMPLE window only (structurally
confined — `run_optimization()`'s `from_date`/`to_date` are required,
no-default, keyword-only arguments; this package never references a
campaign's OOS bounds). Each grid point is scored by an injectable
risk-adjusted objective (default: `net_profit / max_drawdown`,
fail-closed non-selectable on degenerate drawdown/profit/trade-count/
non-finite score); the best selectable point wins, ties broken by the
lowest grid index. Zero-selectable-points and per-point execution
failures are typed, INCONCLUSIVE/RETRYABLE errors respectively — never
a partial result or mutated candidate state. Covered by the standing
whole-tree structural source scan
(`TestOptimizationModuleCoveredByStructuralScan`).

**PR2** — migration 010 (additive; `optimization_results`, a
deliberately MULTI-PASS STRICT table — `UNIQUE(candidate_id,
pass_number)`, not `UNIQUE(candidate_id)` — since `OPTIMIZED ->
OPTIMIZED` is a legitimate, limit-bounded self-loop); `rtb.campaign.
optimization_gate.evaluate_optimization_gate()`, the SOLE sanctioned
writer of `OPTIMIZED` (`machine.transition()` refuses that target
unconditionally, including the self-loop — guard 2.9), which
regenerates the grid from the candidate's own params + the trusted
`OptimizationConfig` and recomputes the aggregate/best point before
ever trusting a caller-supplied result, inserts evidence BEFORE the
candidate UPDATE in one atomic transaction, and updates the candidate's
`params_json` to the selected best point (so every later gate/step
sees the optimized parameters as canonical). `rtb.orchestrator.driver`
wired: `_step_backtested` now runs the real optimization engine and
gates `OPTIMIZED` through the new gate (never a bare `transition()`
stamp); the driver.py:500 stale-params capture-once bug is fixed —
effective params are re-read fresh every loop iteration via
`OptimizationResultRepository.latest_passed()`, falling back to the
candidate's own `params_json` when no optimization evidence exists yet.

001-009 migrations remain byte-identical (golden-hash pinned); no
`Capability`/`MODE_CAPABILITIES` change; `rtb.optimization` spawns
backtests ONLY through the injected `run_backtest_fn` guarded entry
point, mirroring `rtb.sensitivity`/`rtb.walkforward`'s own discipline.

## Phase 9-front — Compile + smoke-test pipeline front (System A)  ✅

Tracked as SDD change `phase-9-compile-smoke-front`. Wires the two
previously-unwired front states into `rtb.orchestrator.driver.
run_candidate_pipeline()`: `GENERATED -> COMPILED` (via a new
`_step_generated`, calling `rtb.tester.compile.compile_ea` through the
injectable `TesterDeps.compile_ea_fn` seam) and `COMPILED ->
SMOKE_TEST_PASSED` (via a new `_step_compiled`, a SHORT mechanical
sanity backtest over a clamped PREFIX of the campaign's in-sample
training window — never OOS, never the full IS window). `_ENTRY_STATES`
now accepts `GENERATED`/`COMPILED` as pipeline entry points.

A new `CompileLaunchError(CompileError)` subclass (`tester/errors.py`)
lets the driver classify a transient MetaEditor launch/timeout hiccup
(`RETRYABLE`, bounded retry -> `INCONCLUSIVE`) separately from a
genuine, log-reported compile failure (`CANDIDATE_REJECTED`, a terminal
candidate defect) — `compile_ea()`'s guarded choke-point (`process.
launch()` via a thrice-revalidated research-only `ApprovedTarget`) is
unchanged except for that one exception type on the launch path. Two
new thin boundary writers in `campaign/pipeline.py`
(`record_compile_result()`/`record_smoke_result()`) mirror
`record_backtest_result()`'s exactly-one-of/`isinstance()` discipline —
the driver still never calls `machine.transition()` directly. The
smoke run is deliberately NOT ingested (`ingest_report()` is never
called for it) — it is a throwaway sanity check, not evidence; the full
in-sample backtest at the next step remains the real evidence.

New `orchestrator.models.SmokeConfig(window_days: int, min_smoke_trades:
int = 1)` — `window_days` REQUIRED, no default (no silent "smoke
window" strategy default); `PipelineConfigs.smoke` is likewise
REQUIRED. `CandidateArtifacts.mq5_path: Path | None = None` is the
caller-minted `.mq5` source (like `ApprovedTarget`, the driver never
invents it) — `None`, or a `.mq5`/`.ex5` suffix mismatch, at a
`GENERATED` entry fails closed with `InputBindingError` before any
compile is attempted.

**Explicitly deferred, no defaults added:** candidate GENERATION
(`IDEA -> GENERATED`) — outside that change and now delivered by RTB-Flow,
not an open future orchestrator. No schema/migration/`Capability` change;
`COMPILED`/
`SMOKE_TEST_PASSED` remain plain, non-gate-locked table edges exactly as
before.

## Post-phase security-hardening rounds — migrations 011-014  ✅

> **Historical doc-vs-code reconciliation (snapshot 2026-08-07).** The phase
> narratives above document the schema only through **migration 010**
> (Phase 9b). At that snapshot `backend/src/rtb/storage/schema.py` was at
> `user_version` **30**; a later reconciliation recorded version **43**. Both are
> historical snapshots, and neither is the live number — read the "Current
> migration authority" table above, or better `schema.MIGRATIONS` itself. A
> third hand-written figure lived in this very sentence, claiming **44** while
> the table above it already said 46; it is deleted rather than corrected,
> because a corrected hand-kept number is a fresh one waiting to drift. That
> historical v30 snapshot comprised:
> four additional additive migrations (011-014) landed as post-hoc
> audit-hardening **fix branches**, then RTB-Flow added **015**
> (`strategy_designs`, SDD change `rtb-flow-generation-front`), **016**
> (minting-integrity hardening) and **017** (`strategy_designs.fingerprint`,
> Slice 5), a further audit round added **018** — a dedicated
> `strategy_designs_fingerprint_immutable` write-once trigger, closing the
> DRAFTED-window gap where migration 017's own comment wrongly claimed the
> column already inherited `design_json`'s protection profile — and audit
> finding **R2-C7** added **019**, the `schema_migrations` attestation
> ledger (SDD change `rtb-storage-migration-attestation`); change
> `campaign-tick-data-pinning` added **020** (`campaign_tick_datasets`);
> and four append-only rounds added **021** (`INSERT OR REPLACE` bypass
> guards on four write-once tables), **022** (the rowid conflict target
> those guards missed), **023** (`deals` append-only) and **024**
> (`baselines` constrained to the demote transition, discharging the
> exclusion 021-023 all carried); and the approved-for-demo expediente
> added **025** (`candidate_backtests` — a candidate's in-sample run was
> UNATTRIBUTABLE, since `backtests` carries no candidate and no stage)
> and **026** (`backtest_openings` — `parse_report()` reads the tester's
> opening balance AND its TIME, `ingest_report()` persisted neither, and
> a balance series rebuilt from `deals` alone therefore started one deal
> late: measured at 0.027 days of stagnation against the backtest page's
> 1.030 on the captured report, a factor of 38); closure change
> `close-priority-backlog-1-6` added **027** (canonical sensitivity
> execution context), **028** (derived, attested rowid-guard repair), and
> **029** (derived completeness repair for every guarded INTEGER PRIMARY KEY
> and UNIQUE identity); and change `persist-monte-carlo-fan-chart` added
> **030**, the immutable candidate-scoped Monte Carlo visualization artifact.
> Each has its own SDD change folder and `test_storage_schema_migration_0NN.py`. The
> hardening ones are fix branches (not full SDD changes), so they have NO
> folder under
> `openspec/changes/archive/`. They are byte-additive (001-010 remain
> golden-hash-pinned and byte-identical; each later migration leaves every
> prior script untouched) and are covered by their own
> `test_storage_schema_migration_0NN.py` tests. Documented here so the
> ledger matches the code.

### Migration 030 — persisted Monte Carlo fan-chart evidence ✅

Migration 030 adds one immutable artifact row for each newly persisted
candidate Monte Carlo result. The original evaluation stores the
observed realized-balance curve, seven per-trade-slot percentile curves,
25 deterministically ranked sample paths, complete config, canonical
input SHA-256, artifact SHA-256, and engine/NumPy versions. Bounds are
4,096 axis points, 25 paths, 135,168 numeric points, and 2 MiB canonical
JSON; non-finite, misaligned, oversized, hash-mismatched, or unsupported
evidence fails closed.

The write order is aggregate → artifact → transitions inside one SQLite
transaction, after exact deterministic validation outside it. The
candidate endpoint is SELECT-only and never runs or repairs Monte Carlo.
Legacy candidates are deliberately NOT backfilled: the API/UI says
`legacy_absent` and preserves the older aggregate drawdown ladder. The
React dossier renders persisted bands and optional paths with provenance,
units, dropout/trade-slot disclosure, and a textual table; it never
interpolates missing data or synthesizes an equity cone.

Verification used pure seeded computation, migration/repository tests,
FastAPI TestClient, and Vitest/jsdom. It did not require a live terminal,
so this entry makes no new live-MT5 coverage claim.

| Mig. | `user_version` | Origin (fix branch) | What it adds |
|---|---|---|---|
| **011** | 10→11 | Phase-4 multi-agent Judgment Day (F3/F4/F5/F5b) | 7 triggers, no new tables/columns: an `oos_results` INSERT-origin guard requiring the campaign to be `ACTIVE` at insert time (F3); a `candidates.campaign_id` immutability guard + append-only DELETE/identity-reinsert guards on `candidates` so a raw `DELETE+INSERT`/`INSERT OR REPLACE` can't re-parent a surviving `optimization_results` evidence row (F4); a `campaigns` no-reinsert-existing-identity INSERT guard (F5); and the `COMPLETED`-state mirrors of migration-002's `CAMPAIGN_REJECTED` no-reopen/no-delete guards (F5b). |
| **012** | 11→12 | Phase-4 Judgment Day R2 (G1/G4) | 6 triggers, no new tables/columns: `candidates.id`/`candidate_id` and `campaigns.id`/`campaign_id` made immutable on UPDATE (G1, closing the raw-`UPDATE` identity-recycle path 011 left open); `campaigns_no_delete` makes EVERY campaign row undeletable (subsumes the conditional 002/011 delete guards); and `candidates_state_change_requires_active_campaign` — a candidate's `state` may only advance while its campaign is `ACTIVE` (G4). `CANDIDATE_REJECTED` stays reachable unconditionally, by design. |
| **013** | 12→13 | `fix/phase-5-jd-r1` — Judgment Day R1 "Residual A" (`rtb.campaign.robustness_config_store`) | New STRICT write-once table `campaign_robustness_configs` (exactly one row per campaign) holding the four canonical robustness config JSONs (`walk_forward`/`sensitivity`/`monte_carlo`/`optimization`). The driver persists it once, idempotently, BEFORE its dispatch loop; the three robustness gates each bind their caller-supplied config's canonical JSON against it, refusing to evaluate on a mismatch. Closes the "inflate `MonteCarloConfig.per_trade_cost`/`slippage_max` to fake a passing `dd_p90`" gap. |
| **014** | 13→14 | `phase-6-backtests-immutability` (F-A/F-B) | 5 triggers, no new tables/columns: `backtests`/`strategies` made structurally write-once (`*_no_update`/`*_no_delete`, mirroring `oos_results`) so a raw UPDATE can't retro-launder the strategy version the freeze gate's identity pin reads (F-A); and `oos_results_backtest_matches_candidate_lineage` — a BEFORE INSERT provenance guard refusing an `oos_results` row whose backtest's `strategy_id` ≠ the candidate's `lineage_strategy_id` (F-B, NULL-safe). |

**Net effect:** together with the OOS lock (mig. 002/003), the approval
lock (007), the robustness-chain lock (008), and the audit write-once
guard (009), the campaign/evidence graph is now append-only and
bidirectionally forge-resistant at every edge up to `APPROVED_FOR_DEMO`
— even against a foreign raw connection with `foreign_keys`/
`recursive_triggers` OFF.

### Migration 019 — the attestation ledger (audit finding R2-C7)  ✅

Tracked as SDD change `rtb-storage-migration-attestation`. Every guard
above is enforced by DDL, and `apply_migrations()` decided which DDL had
run by reading `PRAGMA user_version` and nothing else. A database
reporting version 18 therefore ASSERTED it had traversed migrations
1..18, while nothing attested that the bytes executed were the ones this
codebase defines — a hand-edited schema, a partially-applied migration
whose version was set anyway, or a database produced by a different
revision of `MIGRATIONS` were all indistinguishable from a correct one.

| Mig. | `user_version` | Origin | What it adds |
|---|---|---|---|
| **019** | 18→19 | SDD change `rtb-storage-migration-attestation` (audit finding R2-C7) | New STRICT write-once table `schema_migrations(version PK, script_sha256, schema_sha256, applied_at_utc, source)` + its `no_update`/`no_delete` triggers. The ledger row for a migration is written INSIDE that migration's own `BEGIN IMMEDIATE...COMMIT` script, so a migration can never commit without its row nor a row without its migration. Two structural CHECKs carry the bootstrap honesty: `(source='executed') = (version>=19)` makes it impossible for any row below 19 to claim execution, and `(source<>'blessed' OR version=18)` pins the acknowledged-drift marker to the adoption boundary. |

**Adoption, and what the ledger does NOT prove.** An existing database
cannot have its execution history reconstructed — that information is
simply gone. So rows 1..18 are backfilled from SCHEMA EQUIVALENCE: the
adoption path replays migrations 1..18 in memory, compares canonical
`sqlite_master` hashes against the live database, and on a match records
the lineage. Those rows attest that the schema MATCHES what the codebase
would have produced; they attest nothing about what actually ran. Row 019
is self-reported. Both facts are enforced by the CHECKs above rather than
left to comments, precisely because a comment claiming a protection the
schema did not have is what produced migration 018.

On a mismatch the adoption path raises `SchemaAttestationMismatchError`
BEFORE constructing any SQL — `user_version` stays at 18, the ledger
table is never created, no other table is touched. The operator override
is an explicit `apply_migrations(conn, adopt_mismatched_schema=True)`
call argument, never ambient configuration, and `db.connect()` does not
expose it; it records row 18 as `'blessed'` with the OBSERVED live hash
so a degraded genesis stays visible instead of blending in.

**External trust root.** `_script_sha256()` is byte-identical to the rule
the pre-existing golden pins already use
(`test_storage_schema_migration_006.py::_sha256`), so ledger rows 1-6
cross-check against `_MIGRATION_00N_GOLDEN_SHA256` constants maintained
independently of this change. The ledger is tamper-EVIDENT, not
tamper-proof: a writer with full database access can rewrite it too.

`rtb.storage.attestation.verify_migration_attestation(conn)` is the
explicit audit entry point — never invoked from `db.connect()`, so it
costs nothing on the process-start path. Four distinguishable outcomes:
`verified`; `verified-blessed-genesis` (the live schema matches the
deviation recorded at adoption, not merely "a blessed row exists");
`ledger-absent-pre-019`, reported as its own state rather than conflated
with success; and a raise for any unexplained disagreement. That raise is
DETECTION, not prevention — whatever produced it already committed.

> **CLOSED (2026-07-27).** `_canonical_schema_sha256_after()` assumed
> each migration's DDL was additive with respect to the replayed prior
> schema, and that assumption was documented at the helper but NOT
> guarded at runtime.
>
> The gap was real rather than theoretical, and the reason is worth
> keeping: "additive" at the `sqlite_master` ROW level is STRICTLY
> NARROWER than this module's own append-only contract, which explicitly
> permits "new tables/columns/indexes". A new column arrives via `ALTER
> TABLE ... ADD COLUMN`, and SQLite responds by REWRITING the owning
> table's `sqlite_master.sql`. Migration 017 is already exactly that
> shape and entirely legal; it is harmless only because it lands in the
> replayed `1..(version - 1)` prefix rather than in `extra_ddl`.
>
> Reproduced before any fix, on `main` @ `3a9b3c6e`, with a probe `ALTER
> TABLE strategy_designs ADD COLUMN` at `version=20` against a live v19
> database: precomputed `c083bc1b…` vs the hash the live database
> actually reports afterwards, `38cf98e9…`. The rewritten row was absent
> from `before_rows` so it counted as NEW, while `live_rows` still held
> the pre-ALTER text — the merged set carried `strategy_designs` twice.
>
> Closed by checking the assumption instead of documenting it: the helper
> now raises the new `UnsupportedMigrationShapeError` when the DDL
> supersedes an object the replayed prefix created, or creates one the
> live database already carries. Refusal is the correct trade — the value
> is destined for a write-once ledger row, so a wrong hash is permanent
> and recoverable only by re-adopting the database with
> `adopt_mismatched_schema=True`, degrading its genesis to `'blessed'`
> forever. Pinned by `TestCanonicalSchemaShaAfterRefusesNonAdditiveDDL`
> (8 tests; 6 verified RED with the guard disabled, the other 2 being
> no-regression controls that must stay green either way). The helper is
> still not a general "any DDL" hasher — extend it (superseding rows
> rather than appending them) before adding such a migration.
>
> **Superseded by migration 028:** the hasher now executes DDL on an
> isolated live-database copy and supports superseding schema changes, as
> pinned by `TestCanonicalSchemaShaAfterSupportsSupersedingDDL`.

> **Open item (bookkeeping):** these four rounds shipped as fix branches
> without retroactive SDD `openspec/changes/` folders. Reconstructing
> full proposal/spec/design/tasks/verify artifacts for them is optional
> and deferred — this ROADMAP section is the authoritative record.

### Migration 020 — per-campaign tick-data pinning  ✅

Tracked as SDD change `campaign-tick-data-pinning`. Closes the last
non-E2E item on the program's deferred list: a campaign's backtests
replay from MT5's own on-disk price caches under a terminal's
`bases/` tree, and those caches are MUTABLE — the terminal re-downloads,
extends, and revises them from the broker whenever it runs. Before this
change, nothing noticed if the dataset moved mid-campaign, so every
downstream gate (OOS, walk-forward, sensitivity, Monte Carlo) could
silently compare measurements taken against two different worlds.

| Mig. | `user_version` | Origin | What it adds |
|---|---|---|---|
| **020** | 19→20 | SDD change `campaign-tick-data-pinning` | New STRICT write-once table `campaign_tick_datasets(id, campaign_id, symbol, snapshot_json, snapshot_sha256, recorded_at_utc, UNIQUE(campaign_id, symbol))` + its `no_update`/`no_delete`/`one_per_campaign_symbol` triggers — the identical write-once-per-campaign shape migration 013's `campaign_robustness_configs` already established, keyed on `(campaign_id, symbol)` instead of `campaign_id` alone because a campaign's own symbol is a per-candidate value. `CREATE`-only: migration 019's additivity guard (`_canonical_schema_sha256_after()`) forbids any migration whose DDL supersedes an existing `sqlite_master` row, so `ALTER TABLE campaigns ADD COLUMN ...` was never an available shape here. |
| **021** | 20→21 | SDD change `storage-write-once-replace-guard` | 4 `*_no_reinsert_existing` triggers on `schema_migrations`, `backtests`, `strategies`, `transition_log`. Closes the `INSERT OR REPLACE` bypass: REPLACE is DELETE + INSERT, and with `recursive_triggers` OFF — SQLite's DEFAULT, i.e. every connection this codebase did not open — the internal conflict-resolution DELETE fires no `BEFORE DELETE` trigger, so `*_no_update`/`*_no_delete` alone never saw the overwrite. A `BEFORE INSERT ... WHEN EXISTS` guard fires while the old row is still present and is therefore independent of the PRAGMA. Deliberately left `deals`/`baselines` alone and PINNED that omission in a test whose docstring said deciding otherwise later had to edit it — which is exactly what 023 did. |
| **022** | 21→22 | SDD change `storage-rowid-reinsert-guards` | 8 `*_no_reinsert_rowid` triggers (`approved_packages`, `campaign_robustness_configs`, `campaign_tick_datasets`, `monte_carlo_results`, `oos_results`, `optimization_results`, `sensitivity_results`, `walk_forward_results`). REPLACE overwrites on ANY uniqueness conflict, so 021's domain-key guards still admitted a rowid-collision REPLACE. Note the rowid alias is not always named `id` — `schema_migrations`' is `version` — so the test derives the column from the DDL (`<col> INTEGER PRIMARY KEY`) and FAILS LOUDLY on a table it cannot read, rather than skipping it. |
| **023** | 22→23 | SDD change `storage-deals-append-only` | 3 triggers making `deals` append-only: `deals_no_update`, `deals_no_delete`, and `deals_no_reinsert_existing` covering BOTH conflict targets in one `WHEN EXISTS` (the rowid alias `id` and the `UNIQUE (backtest_id, seq)`). Motivation, stated precisely because an earlier draft of the migration got it wrong: `audit_results.deals_sha256` does **not** hash this table — it hashes the live MT5 audit window. Stored deals matter because they are RECOMPUTED into decision evidence on both systems, every time (`compare_run_to_active_baseline` for System B; `campaign.montecarlo_gate` and `orchestrator.driver` → `extract_pnl_series` for System A), so one altered row silently moves a reference future verdicts are measured against. `baselines` stays unconstrained — not because it is safe (the active row decides which backtest gets recomputed, and `compute_audit_hash()` reads `Baseline.backtest_id` from it) but because the SHAPE does not fit: `BaselineRepository.approve()` legitimately runs `UPDATE baselines SET approved = 0`. A column-scoped guard is an open follow-up — **closed by 024 below**; this cell describes 023's scope at the time, not the current schema. |
| **024** | 23→24 | SDD change `storage-baselines-column-scoped-guard` | 3 triggers constraining `baselines`, discharging the exclusion 021, 022 and 023 all carried. What resolved it was MEASURING the sanctioned surface instead of assuming it unbounded: across production and tests there is exactly ONE sanctioned `UPDATE baselines` and ZERO sanctioned deletes, and promotion is always a fresh INSERT — so the entire legitimate surface is a single transition. `baselines_update_only_demotes` permits exactly `approved` 1 → 0 with `id`, `strategy_id`, `backtest_id`, `analytics_json` and `created_at_utc` all unchanged; `baselines_no_delete` refuses every DELETE; `baselines_no_reinsert_existing` covers BOTH conflict targets — the rowid alias `id` and the PARTIAL unique index `(strategy_id) WHERE approved = 1`, whose arm must test BOTH sides' `approved` because an INACTIVE append under an already-active lineage is legitimate. `analytics_json` is frozen even though no verdict reads it (the comparison recomputes from `deals`), precisely so a mutable column that LOOKS like stored evidence cannot invite the belief that tampering is detectable against it — the mistake 023's own first draft made. Two measured details: a NULL reaching the demote clause is refused by the column's `NOT NULL`, not by the trigger (`NOT NULL` constrains what may be STORED, not what `NEW.*` holds in a BEFORE trigger), pinned by `test_a_null_is_refused_by_the_column_not_the_trigger`; and the `NEW.id > 0` qualifier on the re-insert arm is load-bearing — see the planted-rowid note below. No table now carries a standing exclusion from this scope. |

> **Two facts from the 021-024 rounds, both measured rather than
> inferred.** An FK `ON DELETE CASCADE` **does** fire the child's
> `BEFORE DELETE` trigger with `recursive_triggers` OFF (SQLite 3.50.4)
> — the OPPOSITE of `REPLACE`'s implicit delete above, so reasoning by
> analogy between the two gives the wrong answer; pinned by
> `test_dropping_the_parent_guard_is_caught_downstream`. And from 019
> onward the ledger hashes each migration's raw text, so **editing any
> `_MIGRATION_0NN` constant breaks attestation on every existing
> database** — corrections belong in `schema.py`'s module docstring,
> never in the migration text. 023's own justification had to be
> rewritten twice under Judgment Day, and both rewrites only landed
> because no database had yet recorded row 23.

**The snapshot primitive.** `rtb.tester.tickdata.snapshot_tick_dataset()`
is a pure module (filesystem reads + `hashlib` only — no `subprocess`,
no `MetaTrader5`, no research-terminal executable literal) that walks a
DECLARED terminal data directory's `bases/` subtree and selects every
regular file whose immediate parent directory name equals the declared
symbol, case-insensitively — ONE structural rule covering both the
real-tick cache (`bases/<Server>/ticks/<SYMBOL>/`, `Model=4`) and the M1
history cache (`bases/<Server>/history/<Server>/<SYMBOL>/`, every other
`Model`), with no path-template knowledge to go stale. Every failure
mode is a REFUSAL, never a partial/empty snapshot: a missing directory,
zero matched files (the load-bearing case — an empty snapshot would
compare equal to any other empty snapshot and report a successful
verification while attesting nothing), a matched symlink, or either the
1 GiB per-file / 16 GiB per-snapshot size cap. The terminal directory is
always caller-DECLARED, never derived from an executable path (the data
directory and the install directory coincide only for `/portable`
launches). Coverage is deliberately over-inclusive — the WHOLE symbol
footprint, not just the cache months overlapping one campaign's window
— accepting a real false positive (an unrelated tick-cache refresh can
make an M1-only campaign's pin refuse) rather than the alternative,
silently weaker, permissive direction (a cache filename this codebase
fails to parse dropping out of the fingerprint unnoticed).

**The driver boundary, corrected by `close-priority-backlog-1-6`.**
`run_candidate_pipeline()` requires `tick_pin_terminal_dir: Path`, and the CLI
requires `--tick-pin-terminal-dir`; omission fails before dispatch or state
mutation. The pin remains an attestation rather than a filesystem lock. The
first declared drive self-certifies its `(campaign, symbol)` dataset, while
later drives must match it exactly.

### The planted-rowid block - historical detection, fixed by migration 028

**Current status (2026-08-07): FIXED.** Migration 028 derives vulnerable
guards from the live audit contract, recreates their rowid arms with
`NEW.<pk> > 0`, and attests the exact superseding result. The original
detection/rationale below is retained as history of the pre-028 state.

Tracked as SDD change `storage-nonpositive-rowid-detection`, module
`rtb.storage.rowid_audit`. The `*_no_reinsert_*` guards added by
migrations 011, 012, 021, 022 and 023 each carry an arm shaped
`WHERE <rowid alias> = NEW.<rowid alias>`, which is what stops an
`INSERT OR REPLACE` from overwriting a committed row by re-supplying its
rowid. It has a side effect its authors did not intend.

When an `INSERT` OMITS the rowid alias — which every production writer in
this codebase does — `NEW.<alias>` inside a `BEFORE INSERT` trigger is
neither NULL nor the rowid the row will eventually receive: SQLite 3.50.4
reports **-1**, a placeholder for "unassigned". Probed, not asserted
(`test_storage_rowid_audit.py` measures it and explains what changed if
it ever stops holding). So on every sanctioned insert that arm evaluates
`<alias> = -1`; normally nothing matches, but SQLite permits negative
rowids, so a SINGLE deliberately planted row makes the guard refuse every
subsequent legitimate insert — permanently, for the whole table. Seven
tables were reproduced vulnerable (`backtests`,
`campaign_robustness_configs`, `campaign_tick_datasets`, `campaigns`,
`deals`, `strategies`, `transition_log`); eleven others could not be
demonstrated only because the probe could not satisfy their state
preconditions, which is recorded as such and is NOT evidence they are
safe.

**Why an audit and not a fix, and why that is the honest trade.** No code
path here can reach the state on its own — no production `INSERT` under
`backend/src/rtb` names a rowid column, and SQLite's own assignment is
always positive — so reaching it requires a deliberate raw-connection
write by exactly the adversary the guards exist to resist. Correcting the
arms means DROP + CREATE TRIGGER on objects an earlier migration created,
the DDL shape migration 019's `_canonical_schema_sha256_after()`
deliberately refuses with `UnsupportedMigrationShapeError`. Extending
that helper is a change to the attestation engine every other storage
guarantee rests on, and is not justified by a condition nothing can
currently produce. It is best bundled with the first migration that
genuinely needs the superseding shape (recorded as the change's own
follow-up 5.1).

What IS justified is making the condition DIAGNOSABLE:
`audit_non_positive_rowids(conn)` is read-only (`SELECT` only, no
transaction, no mutation), never called from `db.connect()` — mirroring
`rtb.storage.attestation`'s discipline — and derives the affected set
from the LIVE schema rather than a hand-written list, so a corrected
guard drops out on its own and a new table with the vulnerable shape is
picked up with no edit. Migration 024's `baselines_no_reinsert_existing`
already writes the arm as `(NEW.id > 0 AND id = NEW.id)` and is reported
`immune` — proven by planting a rowid and showing legitimate inserts
still succeed, a measured property rather than a label. A single
uncheckable table yields `incomplete`, never `clean`. Without this, the
symptom is "ingestion suddenly refuses every write and the message says
the row already exists", which reads as data corruption and sends you
looking in the wrong place.

## RTB-Flow — generation front (`IDEA -> GENERATED`)  ✅

Tracked as SDD change `rtb-flow-generation-front` (package `rtb.flow` +
`rtb.mcp.authoring`/`rtb.mcp.verification`). Closes the previously-deferred
first edge of System A: turning a strategy idea into a runnable,
parameterised, verified MQL5 strategy that mints a `GENERATED` candidate.
Adapts an external "double-representation" proposal to this codebase's hard
constraints — the structural source-scan (so all MQL5 lives under
`backend/mql5/`, never `src/rtb`), the golden-pinned candidate state
machine (a separate generation lifecycle, never new candidate states), and
the single-factory permission model. **Codegen = Model A:** Claude Code (a
`research`-mode MCP client) drives the granular tools; this codebase builds
the server side, unit-tested with fakes, with the real MetaEditor/backtest
steps gated `@real_terminal` (unexecuted when the slices landed; executed
green on 2026-07-29 — see "Standing follow-ups"). Each slice cleared a full
**Judgment Day (2 blind judges) + 4R** with bounded fix rounds to green.

| Slice | Scope | Status |
|---|---|---|
| **1** | Typed strategy contract (`rtb.flow.models`/`validator`/`errors`) + audited MQL5 kernel (`backend/mql5/kernel/*.mqh`, outside `src/rtb`) | **Done** |
| **2** | Static validator (validation B, `staticcheck`) + project scaffolding + bounded generate→compile→static→smoke loop (`generation`/`deps`/`adapters`) | **Done** |
| **3** | Semantic verification by diagnostic-log replay (`diagnostics`/`semantics`/`traceability`); 4-way verdict lattice (VERIFIED/REFUTED/INCONCLUSIVE/NOT_APPLICABLE) | **Done** |
| **4a** | `strategy_designs` table (**migration 015**, additive; 001-014 golden-hash-pinned; write-once + structural mint-on-success CHECK) + sanctioned minting writer `rtb.flow.minting` | **Done** |
| **4b-i** | Permission model: `Capability.AUTHOR_STRATEGY` (research-only) + the 4 authoring MCP tools (`register`/`list`/`read`/`write_project_file`); first write-capable tool, sandboxed to `Experts/`, kernel sha256 untouchable | **Done** |
| **4b-ii** | `Capability.VERIFY_STRATEGY` + `MINT_CANDIDATE` + the final 5 tools (`compile_project`/`run_static_checks`/`run_smoke`/`run_semantic`/`freeze_and_mint`); freeze re-validates static+semantic authoritatively, binds `.ex5`↔validated-source, mints via 4a | **Done** |
| 5 | Generation memory / anti-repetition (advisory structural `fingerprint` column on `strategy_designs`, migration 017; prior-attempts lookup) | **Done** |

**Forensic-audit hardened.** After the slices landed, two **Judgment Day**
forensic-audit passes swept the whole RTB-Flow surface: round 1 hardened
the verification pipeline (static/semantic/MCP-boundary bypasses), and
round 2 hardened schema/minting integrity — adding **migration 016**
(`strategy_designs.design_json`/`created_at` made write-once at the DB
layer, closing a real attack where mutating a DRAFTED design *before*
`freeze_and_mint` reads it could silently disarm semantic verification).
All findings were fixed to green before Slice 5 built on top.

### Declared condition scales (audit finding R2-S2)  ✅

Tracked as SDD change `rtb-flow-condition-scale-declaration`, delivered
as two chained slices (schema, then enforcement). It shipped ESCALATED on
two items; both were decided on 2026-07-27, so this whole thread is now
closed. Read this section as the decision record it is: the paragraphs
down to the escalation note describe the change AS IT SHIPPED, and the
THREE subsections after it state what supersedes them. Where they
disagree, the later ones win.

The semantic evaluator bounds a design-declared `condition_tolerances`
value by a ceiling. That ceiling used to be one proportional factor,
`_CONDITION_MAX_RELATIVE_TOLERANCE = 0.02`, whose justifying comment
claimed it granted "~22 pips" at FX scale. Recomputed in domain units:
`0.02 x 1.085 = 0.0217`, and a EURUSD pip is `0.0001`, so it granted
**~217 pips** — ten times the figure the reasoning that chose it assumed.
Measured end to end, a design declaring `condition_tolerances={"close":
0.02}` passed registration and the evaluator then returned `VERIFIED` for
a bar at 1.095 against an acceptance example stating 1.085. A 100-pip
miss counted as supporting evidence.

Correcting the constant was not enough, and neither was any magnitude
heuristic:

- One factor cannot serve both regimes the field exists for. ~0.2% buys
  the intended ~22 pips at FX scale; ~3.7% buys the "one RSI unit at
  27.0" the field's own documentation calls its one purpose. They are 18x
  apart.
- Banding by reading magnitude was modelled and **refuted**: USDJPY at
  150.25 and RSI at 70.0 are the same size, so any threshold that routes
  an oscillator to the wide band routes a major FX pair there too. A
  reading's magnitude is an accident of its quote unit, not a proxy for
  the precision it requires.

So the discriminator moved into the design. Optional
`AcceptanceExample.condition_scales` maps each condition key to `price`
(0.2% relative — 21.7 pips on EURUSD, 30.05 on USDJPY, 120 on BTCUSD; all
exactly 0.2%, unit-invariant, and deliberately WITHOUT an absolute outer
clamp, which would reintroduce the quote-unit accident) | `indicator`
(flat 1.0 — oscillator precision is absolute, so RSI 27 and RSI 70 get
the same window; **the flat CEILING is retired — the MEMBER is not, it is
LEGACY: constructible forever, refused at registration. See "The
indicator ceiling was retired" below, where the flat `1.0` is exactly
what failed**) |
`zero_centered` (flat 0.1, reusing the existing R2-C
near-zero constant; **the flat CEILING is retired — the MEMBER is not, and
is still the routing target for a zero-crossing reading. See
"`zero_centered` stopped being flat" below**). An UNDECLARED key fails
closed to the strict price
grade. `StrategyDesign.schema_version` widened to `Literal[1, 2]`;
registration requires `2` when any example declares scales.

Read-back safety follows the R2-B rule: the field is optional, its
consistency rules fire only when present, and the tightened checks live
in `validate_strategy_design_for_registration()` alone, so no stored
`design_json` becomes unconstructible. `semantics.py` and `validator.py`
keep mirrored copies (they must not import each other) and a drift guard
now sweeps the ceiling FUNCTIONALLY across every scale x reading pair,
not just constant equality.

> **Escalated — two items shipped as documented, not fixed. BOTH WERE
> DECIDED ON 2026-07-27 by the change in the very next subsection; the
> two after it carry the rest of the thread.** Judgment Day (two blind
> judges, the applying model excluded) returned ESCALATED on this change.
>
> 1. `_INDICATOR_SCALE_CEILING` is a flat `1.0` that never consults the
>    reading. The judges split on severity (one CRITICAL, one WARNING),
>    which is why this is a maintainer decision rather than a fix round.
>    An HONEST `indicator` declaration on any oscillator outside the
>    0-100 family — a normalised 0-1 stochastic, a correlation in
>    [-1,1] — buys a window wider than the reading's whole range.
>    Bounding it by magnitude is the very heuristic this change rejects.
> 2. The change's monotonicity claim was incomplete. `* -> REFUTED`
>    cannot happen — that half holds and is the safety-relevant one. But
>    `REFUTED -> VERIFIED` CAN, when the stricter clamp drops the
>    CONTRADICTING bar from a multi-bar match set, so a stored design
>    that previously could not mint now can. Corrected in place at
>    `TestNoNewRefutedMonotonicity`; whether the behaviour itself is
>    right is undecided.
>
> Also confirmed by both judges, minor: the "fails closed to the strict
> price grade" wording is false below `_ZERO_SCALE_THRESHOLD`, where an
> undeclared key receives `0.1` while a declared `price` key receives
> `1e-6`; and a declared scale is inert on the default branch, so
> declaring a scale without an explicit tolerance has no effect.

End-to-end (with fakes; real path gated): an operator registers a design →
authors MQL5 (`write_project_file`) → `compile_project` → `run_static_checks`/
`run_smoke`/`run_semantic` (feedback, iterate) → `freeze_and_mint` → a
`GENERATED` candidate the existing Phase 2-9 pipeline consumes. The safety
invariant is unchanged: no trade `Capability` member (the standing scan
gate stays green), migrations 001-015 golden-hash-pinned, all RTB-Flow
capabilities NON-TRADE + `research`-only (`audit_readonly` untouched),
`ReadOnlyMT5Proxy` never weakened.

**Honest limits (documented):** semantic verification credibly covers only
the closed-bar indicator-condition subset (stateful/multi-timeframe/
`iCustom` logic falls back to structural + smoke coverage); generation is
Claude-Code-ASSISTED, not lights-out; RTB-Flow's own MetaEditor/backtest
E2E is gated, like the rest of the real-terminal paths — it was also
unexecuted when this was written, and ran green on 2026-07-29 (change
`rtb-flow-live-evidence-attribution`, see "Standing follow-ups"). Gated
is the standing limit; unexecuted was not.

### The indicator ceiling was retired — declare the DOMAIN (2026-07-27)  ✅

SDD change `rtb-flow-indicator-domain-declaration` (its own Judgment Day:
no CRITICAL, two bounded fix rounds, both re-judgments CLEAN). It closes
BOTH escalated items above.

**Item 1 — `_INDICATOR_SCALE_CEILING` is GONE.** The decision is that the
defect was an under-specified NAME sitting on an over-specified CONSTANT:
"it is an indicator" says nothing about WHICH bounded family, so one flat
number could not serve them all. So the declared thing is now the DOMAIN,
and the ceiling is DERIVED from it —
`_BOUNDED_DOMAIN_CEILING_FRACTION = 0.01`, 1% of the domain's own width:

| member | domain | ceiling |
|---|---|---|
| `percent_0_100` | `[0, 100]` | `1.0` |
| `unit_interval` | `[0, 1]` | `0.01` |
| `correlation` | `[-1, 1]` | `0.02` |

further clamped so the acceptance window stays INSIDE the domain. The
domains are CODEBASE-OWNED: an author picks a member, never a range, so
no declaration can widen a ceiling. Magnitude is still never used to
GUESS a scale — it enters only as the distance to a boundary the author
explicitly declared, which is a different operation from the banding
heuristic R2-S2 refuted.

`ConditionScale` therefore has SIX members today (`price`, `indicator`,
`zero_centered`, `percent_0_100`, `unit_interval`, `correlation`), and
`indicator` is LEGACY: still constructible forever (the R2-B read-back
rule), REFUSED at registration, and fail-closed at evaluation to the
strict price grade — never looser than the retired `1.0` (strictly
stricter below `|expected| = 500`, exactly equal at and above, where the
outer `_CONDITION_MAXIMUM_TOLERANCE` clamp meets it).

Unbounded oscillators (CCI, MACD line) deliberately get NO member. A
fabricated domain would be the codebase making the same false
declaration this change exists to neutralise, and a hand-picked flat
ceiling would just reintroduce `_INDICATOR_SCALE_CEILING`. `price`
(unbounded, away from zero) and `zero_centered` (unbounded, crosses
zero) already serve them, and both refusal messages route there.

**Item 2 — `REFUTED -> VERIFIED` is INTENDED, not a defect.** A tolerance
defines the SCOPE of an acceptance example's claim, so a bar outside the
window is evidence for NEITHER side, and a bar dropped by a stricter
clamp must leave BOTH roles. Using the retired wide window to refute
while using the corrected narrow one to verify would make `tau` mean two
different things depending on which way it cuts — the same incoherence
R2-S2 exposed. The old `REFUTED` was a FALSE refutation. Safety is
untouched: `* -> REFUTED` remains impossible, and no verdict is
persisted — `verification.py` re-runs a fresh diagnostic backtest at each
call site, so a verdict is a pure function of design + observed records,
never of ceiling history. `TestNoNewRefutedMonotonicity` now states the
full reachability table and pins the two-bar counterexample it had left
unpinned.

### `zero_centered` stopped being flat  ✅

SDD change `flow-zero-centered-magnitude-aware`, recorded here because it
is the THIRD member of the same family and was missing from this document
entirely. `ConditionScale.ZERO_CENTERED` used to return
`_ZERO_SCALE_CEILING` UNCONDITIONALLY — the only branch in the function
that never consulted the reading, which is verbatim the property that got
`_INDICATOR_SCALE_CEILING` retired as P0-1.

The defect was the SCOPE, not the constant. `_ZERO_SCALE_CEILING` is
justified in the NEAR-ZERO regime, where proportionality has nothing to
be proportional to; `zero_centered` reused it at EVERY magnitude, so
declaring the scale bought a WIDER window than failing closed for any
reading in roughly `[1e-3, 50)`. Measured before the fix: `expected=0.01`
bought `0.1` against an undeclared `2e-05` — **5000x** — with `0.5` at
100x and `1.0` at 50x. A design could VERIFY on bars contradicting its
own acceptance example. But a reading of `30.0` is not near zero by any
reading of the word, and admits proportional tolerance exactly as a price
of `30.0` does.

So the branch falls through to the undeclared/legacy shape: flat only
while the reading really is near zero, price-grade proportional above.
The consequence, stated plainly rather than buried: `zero_centered` now
buys NOTHING — it is exactly equal to failing closed, and a MACD line
reading of `0.02` gets `4e-05`, not `0.1`. The member stays because it
DECLARES intent about a family that crosses zero, not because it earns a
wider window.

### The earned ceiling and the evidence floor (2026-07-27)  ✅

SDD change `rtb-flow-earned-ceiling-and-evidence-floor` (its own Judgment
Day: no CRITICAL, two bounded fix rounds). It closes the two remainders
the previous change left.

1. **Misdeclaration now buys nothing — within the domain overlap.** The
   bounded-domain width term is the narrowest codebase-owned domain the
   READING is consistent with, not the declared one. The domains are
   NESTED (`[0,1]` sits inside both `[0,100]` and `[-1,1]`), so a reading
   of `0.72` is consistent with three members at once and the
   declaration does not discriminate. This is NOT the refuted magnitude
   heuristic: magnitude never chooses a family and never widens
   anything, and `earned <= declared` is STRUCTURAL because the declared
   domain always contains the reading. Measured: `0.99` misdeclared as
   `percent_0_100` went from buying `0.99` to buying `0.01` — identical
   to the honest `unit_interval` declaration. Honest readings outside the
   overlap are untouched (`70.0 -> 1.0`, `-0.5 -> 0.02`).
2. **Evidence quantity — a floor exists now.** `freeze_and_mint`
   requires at least one VERIFIED example resting on
   `MINIMUM_VERIFIED_MATCHING_BARS` (**2**) or more DISTINCT bars
   (`rtb.flow.semantics`). Two is the smallest count that requires the
   behaviour to REPEAT, and the claim is exactly that and no more: it
   rules out minting on a single coincidental bar, it is NOT a claim of
   statistical power. Counting is by distinct `bar_time`, never by
   matched record — a `tick` design legitimately emits several records
   per bar. `rtb.flow.generation`'s bounded loop shares the SAME
   predicate so the loop gate agrees with the mint gate, which is audit
   finding **F8**'s own contract and is what a mint-gate-only rule would
   have reopened. Lattice untouched (G2.3 precedent).

**Residual that REMAINS, disclosed — do not "fix" it by inference.**
"Misdeclaration buys nothing" holds only WITHIN the domain overlap. A
reading STATED as `1.01` and declared `percent_0_100` still earns the
full `1.0`, because no narrower domain contains `1.01`. The stated
reading is itself a declaration and nothing checks it against reality;
closing that needs the magnitude inference this thread twice refuted.

**Follow-up, not started.** Requiring EVERY VERIFIED example to be
non-singleton (today only ONE must clear the floor). Deferred
deliberately — the per-example distinct-bar counts now ship in both
`verify_semantic`'s and `freeze_and_mint`'s payloads, so tightening later
is a data-informed decision rather than a guess.

## The production path, walked end to end (2026-07-30)  ✅

Everything above is a phase or a hardening round. This section is
different in kind: it records what happened the first time the whole
`IDEA -> APPROVED_FOR_DEMO` path was actually driven. The first two
entries share one shape exactly — two halves of the system, each
individually well tested, had never been exercised TOGETHER on the real
production path — and 4122 green tests plus the gated real-terminal tests
missed BOTH. The later entries are the gaps that walking the path then
made visible.

> **Historical scope:** this walk predates migrations 033-035. It remains valid
> evidence for the composition defects described below, but it does not by
> itself prove that today's standard driver writes the newer profile-bound
> receipts, causal validation, true-WFO, and professional approval evidence.
> The completed current composition and its proof are recorded in the live
> status section above.

**The class, and the test that closes it.**
`backend/tests/test_production_path_integration.py` composes the real
server through `_bootstrap()` and drives every registered research tool
through `RtbMcpServer.dispatch()` — never the `rtb.flow.*` functions
behind them — with the real static checker and real semantic evaluator
passing honestly, then takes the candidate it ACTUALLY minted, from the
same database and workspace, and drives it through the real orchestrator
to `APPROVED_FOR_DEMO`. Fakes are confined to the external boundaries
(the MT5 API, the three flow adapters, `TesterDeps`, artifact staging).
Three composition invariants carry the class rather than the instances:
every registered research tool must be dispatchable end to end
(`set(results) == server.tool_names`, so the declaration-only
`compile`/`backtest`/`optimize` are asserted, not excluded); research
bootstrap must open no MT5 session; and a candidate minted by the
production writer must satisfy the approval gate's precondition at MINT
time rather than nine states later. Both of the composition defects — the
next two subsections — were REINTRODUCED to confirm the test detects
them. Restoring the NULL lineage alone is not an honest control, because
the writer's own post-write assertion fires first, so that one was also
run with the assertion disabled and the NULL allowed to genuinely reach
the gate.

### `APPROVED_FOR_DEMO` was structurally unreachable for every minted candidate

`mint_generated_candidate()` — the only sanctioned production candidate
writer — passed `lineage_strategy_id=None`. `freeze_approved_package()`
refuses NULL. And the column sits inside migration 002's
`candidates_freeze_after_campaign_oos`, so it can never be backfilled
(measured, not assumed: an UPDATE on a `MONTE_CARLO_PASSED` candidate is
refused with "campaign OOS closed: candidate logic is immutable").
Reaching that wall necessarily SPENDS the campaign's write-once,
one-per-campaign out-of-sample look, so every attempt irreversibly burned
a campaign's only OOS evaluation on a candidate that could never be
approved, with no recovery inside that campaign. Observed end to end: a
candidate cleared all nine states, every robustness gate passing, and
died at the approval gate.

Closed by change `flow-minting-lineage-strategy-id`: write
`lineage_strategy_id = design.strategy_id` at INSERT. It invents nothing
— the launcher already derives the strategy identity from the SAME
`design_json["strategy_id"]` (design decision D4, chosen so the identity
could not desync from the row), so the value the gate demands at step 9
is already fixed at step 1, and writing it at INSERT keeps the documented
immutability guarantee intact. A post-write assertion inside the same
transaction verifies persistence fidelity ONLY — explicitly not
provenance, since no `strategies` row need exist at mint time — and
raises `RuntimeError`, this module's fail-loud bucket, rather than
`MintingError`, whose subclasses all document caller-input refusals with
no mutation.

**This WAKES a dormant control.** Migration 014's
`oos_results_backtest_matches_candidate_lineage` provenance trigger is
NULL-safe, so with every production candidate carrying a NULL lineage it
had never fired. Both directions are now tested through real drives
rather than inferred: the healthy path still records its OOS row, and a
mismatched backtest is still refused with the campaign's OOS look left
unspent.

Rejected alternatives, recorded so they are not re-proposed: making the
column mutable (breaks the immutability guarantee, needs a migration) and
letting the gate accept NULL (deletes a provenance control). The second
is pinned by a discrimination test, so it cannot be silently adopted
later.

### Research-mode MCP cold-started the terminal its own tools then refused

`python -m rtb.mcp` connected the MT5 IPC session at bootstrap for every
mode. `MT5Connection.connect()` calls `mt5.initialize(path=...)`, which
cold-starts `terminal64.exe`, and `disconnect()` never releases it
(measured: the PID survives disconnect + 15s). The tester launch guard
tracks only PIDs its own `SubprocessRunner.run()` spawned, so a terminal
started inside the MetaTrader5 C extension is correctly FOREIGN and
`run_backtest` refuses fail-closed. The server therefore refused its own
tools: `run_smoke` and `run_semantic` could never succeed, and because
`freeze_and_mint` re-runs the semantic stage authoritatively, it could
never mint. The whole authoring-to-mint path was unreachable, and the
orphaned terminal then blocked `python -m rtb.orchestrator` as well.

Why the gated live tests never caught it: they build `make_real_smoke_fn`
in-process and never start `python -m rtb.mcp`, so no IPC session ever
exists; the launcher tests inject a fake MT5 API. Neither side was wrong
on its own.

Research mode no longer connects at bootstrap (launcher Decision 8). The
three read handlers call a new idempotent
`MT5Connection.ensure_connected()`, so they behave identically in both
modes, and `audit_readonly` keeps its eager connect where the read tools
are the entire surface. The launch guard is deliberately NOT touched:
registering the MT5-launched PID as our own would make the guard wait for
a process that never exits, turning a fast refusal into a timeout.
Verified end to end after the change: `run_smoke` 496 trades,
`run_semantic` VERIFIED over 12191 records, `freeze_and_mint` minted, and
zero research terminals left running.

Two residuals are disclosed rather than claimed closed. A read tool
invoked in research mode still attaches a session and re-creates the
collision — now caller-initiated, warned at the moment it happens, and
diagnosable instead of unconditional. And the `initialize()`-failure half
of the old startup refusal is deliberately not preserved for research,
because checking it means connecting, which is the defect; it now
surfaces at the first read-tool call. The uninstalled-terminal half IS
preserved, through a message builder shared with `connection.py` so the
two cannot drift.

### The design-iteration evidence window is now bound to a campaign

`python -m rtb.mcp` took its evidence window from free
`--from-date`/`--to-date` flags and never read a campaign at all —
grepping the launcher for `oos_start_utc` returned nothing. Nothing
stopped an operator pointing the design-iteration loop at the campaign's
own out-of-sample period, so every `run_smoke`/`run_semantic` iteration
could show OOS behaviour to whoever was authoring the strategy, before
the campaign's single sanctioned look was ever spent. **The write-once
OOS lock protects the `oos_results` ROW; it says nothing about the
information reaching the author.**

Research mode now REQUIRES `--campaign-id`, resolves that campaign over a
read-only connection, and refuses at startup when the window overlaps
`[oos_start_utc, oos_end_utc]`. Disjointness is required; containment in
the in-sample period is NOT — a window entirely before `train_start` or
after `oos_end` leaks nothing about the OOS verdict, and refusing it
would be an outage rather than caution. The closed interval matches
exactly the days the sanctioned OOS backtest scores, so neither boundary
is leaky or over-strict. `audit_readonly` REFUSES `--campaign-id`.

A window guard alone would have been worth little, because the campaign a
tool call writes into is still a per-call argument. The resolved
campaign's two immutable identity values therefore travel into both
contexts — an integer row id and a public text id, so both are carried —
and only those two scalars travel, never the `Campaign` row, because
`state` is mutable and a stale snapshot must be structurally unreachable.

The residual that change disclosed is now also closed: the
iteration-loop tools were keyed by `design_id` ALONE, so a server bound
to campaign A, with a window lawfully disjoint from A's OOS period but
overlapping campaign B's, could still author and run diagnostic backtests
over a design registered under B. Every tool that reaches a design's
workspace — `list`/`read`/`write_project_file`, `compile_project`,
`run_static_checks`, `run_smoke`, `run_semantic`, plus `freeze_and_mint`
— now refuses a design whose own `strategy_designs.campaign_id` is not
the bound campaign's row id. No tool's input contract widened: the
comparison is SERVER-SIDE, from a row that already carries its campaign.
`freeze_and_mint` needed it too even though minting already refuses a
campaign mismatch, because the flow layer spends a fresh diagnostic
backtest BEFORE that check fires — the leak there is the backtest, not
the mint, and an argument-level check cannot see it.
`check_prior_attempts` stays out of scope deliberately: it is keyed by
structural fingerprint, documented as spanning every campaign on purpose,
takes a design payload rather than a `design_id`, and reaches no
workspace.

Two fall-throughs are deliberate, so a design that does not exist keeps
its own error rather than being masked as a binding error — the same
masking defect a later round fixed for missing arguments, where the
binding check ran before the delegated call evaluated required
arguments and reported the wrong problem first. Presence is now checked
first through a helper raising a plain `KeyError`, reusing the existing
missing-argument route; nothing refused before is accepted now, only
which refusal is reported changed.

### Declaring the robustness config at campaign creation

The config was pinned write-once by whichever candidate happened to drive
FIRST, inside `run_candidate_pipeline()`. Nobody declared it and nobody
was told it had happened; it simply became canonical because a drive
started. When a grid turned out to sit in a losing neighbourhood there
was no recovery but to abandon the campaign, re-register the design under
a new `design_id` (the old one is burned at `GENERATED`) and re-mint.

`CampaignRepository.create()` now accepts an optional
`robustness_config` and writes both rows in one transaction. **No schema
change** — the table already has `UNIQUE(campaign_id)` and write-once
triggers, so this is the same INSERT at an explicit moment. Campaigns
created without one still bind on first drive, unchanged. `POST
/campaigns` gives `CampaignRepository.create()` its first PRODUCTION
caller; every campaign route was a GET, so campaigns had been created
only by out-of-band SQL.

Be clear about what this does NOT buy, because the non-goal is
unchanged: write-once is still write-once, and a badly chosen grid still
costs the campaign (`docs/NON-GOALS.md` entry 6). That is deliberate — a
mid-campaign threshold swap is exactly the integrity problem the rule
exists to prevent. What changes is that the operator chooses knowingly,
up front, instead of discovering afterwards that a pin happened.

Two things the change had to solve that were not obvious. `rtb.api` may
not load `rtb.tester` (spec `terminal-permissions`, pinned by a
fresh-subprocess test); rather than hide a deferred import inside the
handler — which passes that test while defeating its intent — the two
canonicalizers moved to the dependency-free `rtb.serialization` leaf and
the three engine packages gained PEP-562 lazy runner re-exports. And the
canonical config identity is a JSON STRING, so `0` and `0.0` are
different bytes: request models use `StrictInt|StrictFloat`, otherwise a
campaign declared through the API would not canonicalize identically to
the same config in a `--config` file and its own first drive would be
refused against its own declaration. Judgment Day found a CRITICAL,
reproduced before fixing: a JSON `null` in any `monte_carlo` numeric
field returned an unhandled 500 rather than the documented 422 —
`MonteCarloConfig` compared without checking type, unlike its three
siblings, so `None` reached `None <= 0`, and `TypeError` is converted by
neither pydantic nor FastAPI.

**The same class again, two fields further out — closed 2026-07-31**
(`fix(sensitivity): guard the two fraction fields against a non-numeric
value`). That Judgment Day sweep stopped at `MonteCarloConfig`'s module
boundary, and `rtb.sensitivity.config` had the identical hole in
`min_robust_point_fraction` and `max_neighbor_profit_degradation`: both
declared `_JsonNumber | None` on the request model, both validated by a
bare `0.0 < config.X <= 1.0`, and `model_dump(exclude_unset=True)`
INCLUDES an explicitly-sent `null` — so `None` reached the comparison and
the `TypeError` escaped FastAPI as a 500. It stopped MID-FUNCTION, in
fact: `max_grid_points` and `min_trades_per_point` directly above already
carried their own type guard. Fixed with `_is_numeric()` applied
TYPE-FIRST, mirroring the helper of the same name in
`rtb.robustness.config`; `bool` is newly refused, because
`0.0 < True <= 1.0` is `True` and a boolean used to construct silently as
a `1.0` threshold nobody declared. The lesson is about the TEST, not the
guard: the API regression test was a hand-written five-field
parametrization, which is exactly how it missed these two, and it is now
DERIVED from all six request models (`_NULLABLE_SWEEP`, 21 cases) — so
the claim `rtb.api.models` makes in prose, that only the four genuinely
`| None` fields accept an explicit `null`, is pinned by a test instead of
asserted by a comment.

### A losing verdict is no longer reported as missing evidence

`NoSelectablePointError` conflated four causes that are not the same kind
of statement. "Every point failed to make money" is a VERDICT — the
factory did its job and the candidate did not earn selection. "Degenerate
drawdown", "insufficient trades" and "non-finite score" are genuinely
inconclusive. Observed live: three different strategies each ran a full
real optimization grid and stopped as INCONCLUSIVE at exit 4, leaving the
candidate at `BACKTESTED`; under unattended operation, definitively
unselectable candidates therefore accumulate in a non-terminal state.

The per-point exclusion REASON is genuinely unavailable at the raise site
(`Objective` returns `float | None`, and `None` carries no reason), so no
such signal was invented. The verdict is re-derived from the raw
per-point METRICS, which are present, by ONE shared predicate used by
both the raise site and the writer that persists the rejection. The
trades floor in that predicate is load-bearing rather than decorative: a
zero-trade point reports `net_profit == 0.0`, which satisfies `<= 0`, so
without it a grid that never traded would read as a unanimous failure. A
MIXED grid stays INCONCLUSIVE — claiming a verdict you do not have is the
worse error. Wording matters here and both judges flagged it: the
comparison is `net_profit <= 0`, so an exactly-breakeven grid qualifies;
the prose says "failed to make money", never "lost money".

`AllPointsUnprofitableError` subclasses `NoSelectablePointError` so every
existing catcher keeps working, and is deliberately NOT added to
`NONRETRYABLE_INCONCLUSIVE` — a redundant entry there would be a silent
no-op. What routes it is the step catching it before the retry wrapper;
the inherited match stays as the fail-closed backstop. No state and no
edge were invented: `BACKTESTED -> CANDIDATE_REJECTED` already existed.

### Every MCP tool payload carries a uniform `ok` discriminator

Across the research-mode tool surface `status` carried five unrelated
vocabularies — `"error"`, `"ok"`/`"ok_false"`, the DOMAIN STATE
`"DRAFTED"`, `"minted"`/`"rejected"`, and `"not_implemented"` — while
seven tools omitted it entirely. A consumer testing `status == "ok"`
reads `register_strategy_design`'s SUCCESSFUL `"DRAFTED"` as a failure.

Note what this is and is not: `"error"` is a reliable failure marker, so
no failure was ever readable as a success. It is a consumer trap, not a
correctness defect, and the fix is correspondingly conservative —
strictly additive, every existing `status` value preserved verbatim.
`ok` is stamped at the three `_text_result()` functions, which a
source-scan test pins as the only `types.TextContent` construction sites
in the package, so a future tool cannot forget it. The readings a
consumer must not have to guess are stated in the tool descriptions
themselves: `freeze_and_mint`'s `"rejected"` is `ok: false`, because
nothing was minted; a diagnostic reporter returning a NEGATIVE verdict is
`ok: true`, because producing a verdict is what those tools exist to do —
if `ok` restated per-tool verdicts it would stop being uniform. An
unknown status is `false`, the fail-closed direction for a success
discriminator; an absent status is `true`, resting on the verified
invariant that every failure path emits `status: "error"`.

### `write_project_file` takes a bare filename

`write_project_file(relpath="Experts/<strategy_id>.mq5")` returned a
success payload with a byte count and landed the bytes at
`<design_root>/Experts/Experts/<strategy_id>.mq5` — a location no other
tool reads. The next pipeline step then raised
`SourceArtifactMissingError ... write_project_file must run first`,
blaming the caller for a tool that had just reported success. Every guard
passed honestly: write resolves `relpath` under `design_root/Experts`
while `list_project_files`/`read_project_file` resolve under
`design_root`, so the doubled prefix is genuinely contained, genuinely
`.mq5`, and `mkdir(parents=True)` created the nested directory. That base
asymmetry means the very string `list_project_files` hands back cannot be
fed to `write_project_file`.

Step 4b now refuses any relpath carrying a directory component — this
module's own already-stated invariant, since a generated project is one
single statically-analysed translation unit and a subdirectory has no
legitimate use. Both path flavours are consulted, so a Windows backslash
form cannot slip through, and the MCP tool description and its `relpath`
schema now state the bare-filename rule, since that schema is what the
Model-A caller actually reads.

## The operator's backtest metric table (2026-08-03)  ✅

Two commits, `36783ec9` and its follow-up round. Packages
`rtb.analytics.performance` and `rtb.tester.performance`.

**The gap this closes.** This pipeline is a GATE MACHINE built for
unattended operation: every stage reduces a backtest to PASS/FAIL and
discards the measurement. `rtb.flow.adapters.make_real_smoke_fn()` parses
a complete `BacktestReport` — net profit, profit factor, drawdown, every
deal — and returns a `SmokeReport` carrying three fields, of which one is
the trade count. That is correct for System A, which decides without a
human. It also means an operator watching a run is handed verdicts and
never numbers, and a session relaying pipeline output verbatim reproduces
exactly that.

**What shipped.** `summarize_performance()` returns the whole operator
table as one frozen `PerformanceSummary`. Two of its fields existed
nowhere in this codebase before: `return_to_max_drawdown` and
`max_stagnation_days` (the longest span with no new balance high).
`rtb.tester.performance.summarize_backtest_report()` is the production
seam — `rtb.tester` owns `BacktestReport`, so it owns the adapter.
`rtb.analytics` imports nothing from `rtb.tester`, so there is no cycle.

**The seam's first version was wrong, and the way it was wrong is the
transferable part.** It built the balance series from `report.deals`
alone — but `parse_report()` validates the Deals table's leading
`type='balance'` deposit row and keeps it OUT of `deals`, because it is
not a trade. So the running peak seeded at the FIRST DEAL's
post-commission balance, already below where the account began, and a
decline from the true opening level was invisible. Measured on this
repo's own captured real report: 0.027 stagnation days reported against
1.030 actual, a 38x understatement. Two blind judges found it
independently. `BacktestReport` therefore now carries
`opening_balance`/`opening_balance_at`, parsed from the row the parser
was already reading and discarding; `deals` is unchanged.

What let it ship green is worth more than the fix: the test fixture put a
leading balance row INSIDE `deals`, a tuple the parser can never produce,
so three tests validated a contract production never reached. And the one
test named for the seeding asserted the MAXIMUM stagnation span, which is
dominated by the trailing wait and comes out identical either way. A
fixture that cannot occur, plus an assertion on the one quantity that
does not discriminate, is a green suite over a real defect.

It is deliberately NOT re-exported from `rtb.tester.__init__`, and the
reason corrects a claim an earlier revision of this section made. That
revision asserted that importing `rtb.analytics.performance` as a
SUBMODULE avoids pulling `pandas`, `numpy` and
`rtb.storage.repositories`. It does not: Python runs a parent package's
`__init__` before any submodule, and `rtb/analytics/__init__.py` is
eager. The submodule form avoids nothing, so the import cost is real and
the way to keep it off `rtb.tester`'s facade is to leave the adapter out
of it. Import `rtb.tester.performance` directly. (`rtb.storage` solves
the same problem the other way, with a PEP 562 lazy `__getattr__` — an
option here only if the analytics package were reworked, which this
change did not do.)

**Three decisions worth carrying, each of which cost a review round.**

1. **A zero drawdown returns `None`, not `inf`.** An `inf` ratio would
   sort a never-drawn-down one-trade candidate above every real one in
   any ranking. `None` says "not measurable", which is what it is —
   matching the discipline `DealAnalytics.profit_factor` already applies.
2. **`first_trade_at` must not come from the balance series.** An MT5
   deal series opens with a `type='balance'` deposit row, so
   `balance_points[0]` is the test start date, not a trade — for a
   selective strategy those differ by months. But the opening row cannot
   be dropped either, because `max_stagnation_days()` needs it as the
   running-peak seed, exactly as `deals._max_drawdown(opening_balance=)`
   documents. Resolution: an optional `trade_times`, `None` when omitted
   and never backfilled, plus `balance_series_starts_at`/`_ends_at`
   reported separately.
3. **`win_rate_percent` carries its unit in the NAME.** The pre-existing
   `DealAnalytics.win_rate` on the same public surface is a FRACTION
   (`0.5`) while this one is a PERCENT (`50.0`), and both are re-exported
   from `rtb.analytics`. The older field cannot be renamed without
   breaking its persisted `analytics_json` consumers, so the new one
   spells itself out.

**Stagnation is measured on the BALANCE curve, and that is a stated
limitation rather than an oversight.** A tester report's deal rows carry
no equity level, so a strategy holding a losing open position across a
flat stretch shows LESS stagnation than its true equity curve would
justify. Closing that needs an equity series the report does not provide.

**A documentation note that is really a process note.** Both bounded fix
rounds of this change introduced NEW false claims while closing older
ones — a wrong out-of-sample entry-state rule in `CLAUDE.md`, and an
error message whose own text silently defeated the test assertion written
to pin it. What finally held was wording the docstring as a PROPERTY
("a non-finite level corrupts the result through at least one of three
channels") rather than as an enumeration, because two successive
enumerations were each falsified by a case they had missed. This is the
same defect class the RTB-Flow audit program recorded, reproduced twice
inside one change.

## The backtest report became a capability (2026-08-03)  ✅

Commits `66ecebbf` (the package) and the `reports-web` follow-up.
Packages `rtb.reporting` + `rtb.reports_root`, assets under
`frontend/report/`, route `rtb.api.routes.reports`.

**What it closes.** The metric-table section above codified WHAT to
report; this makes the program produce it. After any backtest: the
operator metric block plus a derived analysis in the CLI, and a
self-contained HTML report on disk. A structure of backtests emits ONE
aggregate page, never one per grid point.

**The derived analysis is the point**, and each part came from a defect a
verdict-only pipeline cannot see:

- ORPHAN POSITIONS — a hold disproportionate to what the exit rule
  permits, with attribution (days blocked, net explained, net without
  them) and real-vs-nominal exposure. The threshold is DECLARED when the
  caller knows the exit rule and otherwise `5x` the MEDIAN hold; below
  ten trades it refuses to classify and says so, because "no orphans
  found" and "orphans were never looked for" must never collapse.
- DECISION RECONCILIATION — `SIGNAL_EVAL` entries against the report's
  own trade count. This is the detector that found the disarmed exit
  rule; both halves look healthy alone.
- REJECTED ORDERS — the tester journal's `failed … [reason]` lines,
  split by entry vs exit, since a rejected exit is worse.

**Two arithmetic findings worth carrying.** The approved report this
package reproduces compared a breakeven rate derived from NET payoff
against a GROSS win rate — different bases; on net the gap is wider, not
narrower, so `TradeExtremes` computes everything on net and carries the
net hit rate explicitly. And every derived denominator originally used
the campaign's IN-SAMPLE window for every stage: only the in-sample
stage runs that window, so a six-month out-of-sample run reported its
exposure an order of magnitude low. `RunIdentity.window_from/window_to`
now carry the window the backtest actually ran.

**Verified** against the approved EURUSD D1 report: fourteen figures
matching to the cent, reproduced by an independent recomputation that
does not import the package.

#### The three follow-ups it shipped with — CLOSED (2026-08-03)

Change `close-reporting-followups`. Each one turned out to be a different
KIND of problem, which is the part worth carrying.

1. **The decision cross-check from the MCP surface — the recorded reason
   was FALSE.** It was filed as "the kernel version never reaches that
   root", which implies a server flag should carry it. The version is a
   property of the DESIGN: it is read from that workspace's own copied
   `Include/RTB/StrategyContext.mqh`, which is what the `.ex5` was built
   against, so a server-lifetime flag could never have supplied it
   correctly for more than one design. `make_real_diagnostic_fn` now
   derives `design_root` from the `.ex5` path it already receives and
   reads the version itself; the dead `report_kernel_version` flag is
   gone. The read goes through a new PUBLIC
   `read_workspace_kernel_version()` alias rather than the private name,
   so the exception is visible: it is the one caller allowed to read the
   version without first proving kernel integrity, and an unverified
   version there can only cost the cross-check
   (`parse_diagnostic_log()` refuses, the report declares it
   unavailable), never produce a wrong verdict. The private function's
   docstring, which pinned "only ever called from `verify_semantic` and
   `freeze_and_mint`" and asked not to be let drift, was corrected in the
   same change rather than left to rot.

2. **The FIFO limitation under hedging — DETECTED, not resolved, and
   deliberately kept out of every gate.** A tester report carries no MT5
   position id, so pairing attributes each close to the OLDEST leg on its
   `(symbol, side)`; with two same-side legs open, a close targeting the
   newer one lands on the older and the trade carries the wrong entry
   price, time and duration while `pairing_ok` stays `True`. Resolving
   that needs data the report does not have. DETECTING it does not — two
   legs open on one side at one instant is visible in the deal stream —
   so `count_concurrent_same_side()` counts those closes and the report
   declares them (`IntegrityReport.concurrent_same_side_closes`, its own
   integrity line, its own page section). Zero is a real guarantee rather
   than an absence of evidence: with one leg per side, FIFO and a
   position-targeted close cannot disagree.

   The obvious move — widening `pairing_ok` — was refused on measurement,
   not taste: `rtb/robustness/input.py:94` REFUSES to build a Monte Carlo
   input when that flag is `False`, so flipping it in more cases would
   make the Monte Carlo gate reject runs it accepts today, changing
   verdicts on already-recorded data in order to report a presentation
   caveat. The detection therefore lives in `rtb.reporting`, which no
   gate consumes. Counting CLOSES rather than legs is also deliberate: an
   extra leg sitting open does no harm until something closes against it,
   and the operator's question is how many rows of the trade table could
   be wrong.

3. **Per-point detail in the aggregate report — through an observer, not
   a widened result.** The engines drop each point's parsed report once
   it is scored, which is right: holding an arbitrarily large grid's deal
   tables is exactly the cost the one-aggregate-page design avoids. But
   the operator metric table is a fixed handful of scalars per point, and
   that is affordable. `run_optimization()` gained an optional
   `on_point_report` observer that sees each parsed report while it is
   still in hand; the driver's `_PointSummaryCollector` keeps one
   `PerformanceSummary` per point and hands the map to
   `grid_from_optimization(point_summaries=…)`. `OptimizationPointResult`
   was NOT widened — it feeds the optimization gate's exact-equality
   evidence guard, and a presentation concern does not belong inside a
   verdict. The observer cannot influence the grid: its return value is
   ignored and its exceptions are caught and logged, because the
   measurement is already taken by the time it runs and losing a whole
   optimization to a reporting callback would be the worse trade by a
   wide margin. A structure that does not supply the detail drops those
   columns entirely rather than drawing five columns of dashes that would
   read as five measurements that came back blank.

   Still NOT carried, and this is a decision rather than an omission: a
   deal table or an equity curve per grid point. That is the retention
   cost above, and the single-page design exists to avoid it.

   **What Judgment Day found, because it is the more useful record than
   the feature description above.** Two blind judges hit the SAME
   blocker independently: `_DETAIL_FIELDS` named `profit_factor`, which
   the builder also passed explicitly, so `GridPoint(**detail)` raised
   `TypeError: got multiple values for keyword argument` on every point
   that HAD a summary — that is, on exactly the runs the feature exists
   for. `_emit_optimization_grid`'s `except Exception` then swallowed it,
   so the aggregate page was silently never written and the change
   REGRESSED a report that worked before it.

   Three things made that survivable long enough to ship, and each is
   worth carrying:

   - the unit tests built `GridPoint` by hand and called the private
     `_detail()` in isolation, so nothing exercised the one call site
     that assembles them. A seam that both halves are tested around is
     not tested;
   - a broad `except Exception` around a rendering call converted a hard
     failure into a missing artefact. That swallow is still correct —
     reporting must not fail a pipeline — which is precisely why the
     path under it needs its own test rather than relying on the
     exception surfacing;
   - the fix is structural, not a rename. The builder now merges one
     `fields` dict instead of mixing explicit kwargs with a `**` splat,
     so adding a name to `_DETAIL_FIELDS` can never collide again. The
     summary's measured value wins, because the grid's own point result
     does not carry a profit factor at all.

   The judges also caught `count_concurrent_same_side()` counting whole
   legs while `pair_deals()` consumes `remaining_volume`: on `open 1.0 /
   close 0.5 / open 1.0 / close 0.5` the matcher still holds two
   candidates at the last close and the counter reported zero — an
   under-count, which for this number is the dangerous direction, since
   its whole value is that zero is a guarantee. It now mirrors the
   matcher with a FIFO queue of remaining volumes and shares the
   matcher's `_VOLUME_TOLERANCE` by import rather than by restatement.

   **A residual, stated precisely because the loose version of it was
   nearly written into this document as a fact.** The draft claimed a
   walk-forward fold "has no per-point metric table, and never will".
   That is FALSE and was caught by checking it: `WalkForwardResult`'s
   `FoldResult` and `SensitivityResult`'s `GridPointResult` both carry
   `expected_payoff`. What is true is narrower — `grid_from_walk_forward`
   and `grid_from_sensitivity` do not MAP it into `GridPoint` today, so
   those two reports render with `has_detail` false. Mapping it is not a
   one-line change either, and the reason is the flag's shape: it is
   all-or-nothing across the five columns, so a fold supplying expectancy
   alone would light up hit-rate, stagnation and gross profit/loss as
   full columns of dashes — the exact failure the flag exists to prevent.
   Closing it properly means making the gate per-column. Deferred rather
   than bolted on: the follow-up as recorded was about the OPTIMIZATION
   grid, and widening the mechanism mid-review would have put untested
   machinery under a judgement of something else.

### Serving the reports (`reports-web`)

`GET /reports` lists them, `GET /reports/{slug}/{name}` serves one, and
`GET /reports/index.html` serves a generated index grouped by candidate.
The CLI prints the `http://` link next to the `file://` path.

Two decisions worth keeping:

- **`rtb.api` does not import `rtb.reporting`.** It may not load
  `rtb.tester`, which the reporting package reaches. They share
  `rtb.reports_root`, a leaf owning the directory location AND the
  `<stage>-<date>-<time>.html` filename contract. That contract is
  shared rather than duplicated because the first split disagreed with
  itself immediately — one side read the stage of `smoke-20260803-133000`
  as `smoke`, the other as `smoke-20260803`, and the operator saw the
  wrong one.
- **The index is the ONE page allowed to reach the network.** A report
  is an archival artefact and must show the same numbers with no server
  anywhere; an index is a view of a directory, and a view that cannot
  refresh is wrong the moment the next report lands. Served over HTTP it
  refreshes from `GET /reports`; opened from `file://` it falls back to
  its embedded snapshot and labels itself as one.

Path traversal is the real risk in a file-serving route. It has three
COMPLEMENTARY gates -- not independent ones, and the distinction was a
review finding: an allow-list segment pattern (the only gate that can see
an encoding trick, because the others act on an already-assembled path),
an `.html` suffix requirement (the only one bounding WHAT is served
rather than where from), and a resolved-path containment check (the only
one that can see a symlink, where the offending characters are in the
filesystem rather than the request). The resolved path is what gets
served, closing the window between validating one path and opening
another.

Two blind judges attacked it vector by vector -- encoded and
double-encoded separators, backslashes, Windows device names, alternate
data streams, 8.3 short names, UNC paths, junctions, a symlinked slug --
and found no traversal. What they did find is that most HTTP-level
probes prove nothing, because `httpx` normalises `..` client-side before
the request is sent; the gates are therefore tested as functions, with
the HTTP probes kept only as evidence that they are wired.

## Standing follow-ups (all phases)

- **CLOSED (2026-08-04): all three human-chosen identifiers now carry
  the sortable date prefix.** This entry used to say `design_id` and
  `candidate_id` did not. `rtb.identifiers` is now the one rule, applied
  at `POST /campaigns`, `register_strategy_design` and `freeze_and_mint`.

  Worth carrying: the cost forecast was WRONG BY A FACTOR OF SEVEN, and
  in the useful direction. It read "239 call sites across ten test
  files" — that is how many times those two tools are CALLED, not how
  many break. The gates live at the MCP handler while most of those
  calls go straight to `rtb.flow.*`, which stays permissive, so the
  measured breakage was **36 tests in 4 files**. Counting call sites is
  not counting failures; run the suite before forecasting the size of a
  gate.

  One consequence that mass-editing test ids nearly hid: a blanket
  prefix of the quoted literal also hit `terminal_id=` and
  `strategy_id=`, which merely reuse the same slug and are neither
  directories nor sortable alongside campaigns. Reverted. And one test
  (`test_malformed_direct_dispatch_failures_are_structured_for_every_handler`)
  passes `design_id="x"` with the delegated call monkeypatched to raise
  — an unprefixed id there does not fail an assertion, it silently stops
  the test reaching the code it exists to exercise.

- **A non-ASCII identifier produces a report that is listed and then
  404s.** `RunIdentity.slug` sanitises with `character.isalnum()`, which
  is UNICODE-AWARE: it rewrites punctuation to `-` but passes `ñ`, `é`
  and every other Unicode letter through unchanged.
  `rtb.api.routes.reports._SAFE_SEGMENT` is ASCII-only
  (`[A-Za-z0-9._-]`) and is applied at SERVE time only — `list_reports`
  echoes `directory.name` with no such gate. So a campaign or candidate
  id carrying an accent yields a directory the index lists with a
  clickable URL that `get_report` refuses. Measured:
  `20260804-eurusd-d1-señal-001` survives `slug` byte-for-byte and fails
  `_SAFE_SEGMENT.fullmatch`.

  **CLOSED (2026-08-05), and the decision was to narrow the WRITER.**
  The two defensible shapes were widening the route's class to match
  `slug`, or narrowing `slug` to ASCII. Widening lost: the route's class
  is a traversal ALLOW-list, so admitting Unicode means admitting every
  character a decoder might normalise into a separator — trading a dead
  link for a security question. Narrowing cost nothing measurable:
  `rtb.identifiers` already requires ASCII at all three creation
  surfaces, so no minted identifier changes, and every directory already
  on disk is ASCII and comes back byte-identical (pinned by
  `test_an_ascii_identifier_is_untouched`). NOTHING WAS RENAMED.

  The rule now lives ONCE, as `rtb.reports_root.is_servable_segment` —
  the leaf `rtb.api` and `rtb.reporting` already share for the root path
  and the filename contract, for exactly the reason recorded there: when
  each parsed the same thing on its own they disagreed within a day.
  `slug` sanitises against it and the route defers to it.

  What remains, disclosed rather than hidden: an accent is REWRITTEN, so
  `señal` becomes `se-al` and two ids differing only in accents would
  collide. That is why `rtb.identifiers` still REFUSES a non-ASCII id at
  creation rather than relying on the rewrite — the convention keeps the
  identifier and its directory the same string, which the rewrite alone
  cannot.
- The `compile`/`backtest`/`optimize` MCP tools are **decided, not
  pending** — declaration-only by design, with the real engines reached
  through `rtb.orchestrator.driver` and the operator-facing half shipped
  as the `VERIFY_STRATEGY` tools. Recorded in full under Phase 1 (PR5);
  listed here because their inert `not_implemented` handlers read like an
  unfinished item and have been raised as one. Deleting them would fail a
  live `terminal-permissions` scenario.
- **Both process entry points are now SHIPPED — this item is CLOSED
  (2026-07-28), and the three sub-claims it used to make are all false
  today.** This bullet used to read "No MCP server process is shipped",
  and it named one hard blocker plus one open question. Every one of
  them landed:

  1. **`rtb.mcp.RtbMcpServer` has a process — CLOSED** (SDD change
     `mcp-server-launcher`). `backend/src/rtb/mcp/__main__.py` is a real
     composition root; `python -m rtb.mcp` runs the server. So RTB-Flow's
     "Model A — Claude Code drives the MCP tools" now describes both
     sides, not the server side only.
  2. **`usage_fn` has a production implementation — CLOSED** (SDD change
     `campaign-usage-computation`). `rtb.campaign.usage.
     compute_campaign_usage()` / `make_usage_fn(conn)` derive real,
     database-backed usage, wired at `mcp/__main__.py:715`. The
     launcher's earlier honest refusal
     (`CampaignUsageUnavailableError`) is retired. This was the item
     recorded here as a HARD BLOCKER on any launcher existing at all —
     it was answered in its own change, not folded into plumbing, which
     is exactly what this entry asked for.
  3. **`run_candidate_pipeline()` has a production call site — CLOSED**
     (SDD change `system-a-driver-cli`). `backend/src/rtb/orchestrator/
     __main__.py:856` calls it; `python -m rtb.orchestrator` drives one
     minted candidate to a terminal outcome.
  4. **The verify surface's backtest window — CLOSED, and no default was
     invented.** The former "open question" (`VerificationContext.deps`
     is fixed for a server's lifetime, so one process serves one window)
     is answered the way this entry itself predicted: the window is
     supplied as explicit launcher arguments
     (`--symbol`/`--period`/`--from-date`/`--to-date`,
     `mcp/__main__.py:254-270`). Nothing silently picked a default.

  **Still true, and deliberately so:** the repo has no `.mcp.json`. That
  is a client-side registration file for whoever drives the server, not
  a server-side gap — `python -m rtb.mcp` is the shipped interface.
- First real-terminal validation **done (2026-07-20)**: the full
  approve→compile→backtest→parse chain PASSED against a real `research_01`
  terminal (`test_tester_e2e.py`, driven by `RtbSmokeTest.mq5`; 480
  trades / 960 deals parsed from the real report). Still gated by default.
- **Gated-E2E sweep done (2026-07-27)**, change `e2e-real-terminal-p1`.
  Running the whole `-m "mt5live or real_terminal"` selection for the
  first time showed that two of the eight gated tests could not execute
  at all — they FAILED rather than skipping or running, because neither
  had an environment opt-in the way every sibling does:
  `test_run_optimization_against_a_real_research_terminal` hardcoded a
  bare `Path("MyCompiledCandidate.ex5")` (now
  `RTB_LIVE_OPTIMIZATION_EX5_PATH`), and
  `test_real_terminal_connect_and_read_account_via_mcp_server` selected
  the first INSTALLED terminal regardless of mode, so once the RTB-Flow
  front granted `AUTHOR_STRATEGY` to `research` it tripped
  `AuthoringContextMissingError` in `RtbMcpServer.__init__` (correct
  product behaviour — the fix was to scope selection to
  `audit_readonly`). Five gated tests then ran GREEN against real
  terminals: both `test_tester_e2e.py` cases, the
  `GENERATED→COMPILED→SMOKE_TEST_PASSED` front, the full
  `run_candidate_pipeline()` chain, and the System B account read.

  **The original eight run GREEN (2026-07-29)**, change
  `live-optimization-axis-probe`. `pytest -m "mt5live or real_terminal"`
  selected exactly those 8 at that revision; the environment-variable recipe
  that runs them
  is in `CLAUDE.md`, "The gated E2E backlog is closed". RTB-Flow's two closed on 2026-07-29
  (see the entry below); the last one,
  `test_run_optimization_against_a_real_research_terminal`, closed here.

  Its opt-in gate had been fixed above, so it no longer failed — but it
  still could not PASS, and the reason was not the environment. The test
  asserted a best point under the DEFAULT objective
  (`net_profit / max_drawdown`), which excludes every point with
  `net_profit <= 0`, so it required an EA that PROFITS over one fixed
  historical window.

  Reproduced first, against the current tree: with `RtbSmokeTest.ex5` the
  grid ran genuinely (three real backtests, ~40s) and then raised
  `NoSelectablePointError`. Instrumenting each point showed the refusal
  was correct and named a SECOND, worse problem the test was blind to:

  | point | `period` | trades | net_profit | max_dd |
  |---|---|---|---|---|
  | 0 | −1 | 2592 | −1435.62 | 1504.31 |
  | 1 | 0 | 2592 | −1435.62 | 1504.31 |
  | 2 | +1 | 2592 | −1435.62 | 1504.31 |

  Byte-identical. `RtbSmokeTest` declares no `period` input, and MT5
  silently ignores a `.set` entry naming an input the EA does not have,
  so every point ran the compiled defaults. A test asserting only
  `best_index in range(len(grid))` passes on three tied points while
  proving nothing about optimization — `best_index` is arbitrary under a
  tie. Being unprofitable merely blocked it; being axis-blind made it
  vacuous.

  **Both halves are fixed, and profit is deliberately NOT one of them.**
  New in-repo fixture `backend/tests/fixtures/mql5/
  optimization_axis_probe.mq5` declares a real `period` input, so the
  points genuinely differ. The test now injects a sign-agnostic
  `net_profit` objective and asserts what only a live run can establish:
  that the per-point `.set` files reached the EA (measurements differ —
  the assertion the old test lacked entirely), that per-point results are
  attributed to the right grid point, and that selection picks an
  independently computed argmax. The DEFAULT objective is still exercised
  on the SAME real measurements by re-aggregating them through
  `build_optimization_result()` — pure aggregation, so no second terminal
  run — pinning its documented refusal either way rather than assuming
  which way it falls.

  Requiring profit was rejected on evidence, not preference. Two
  mechanisms were written and measured (RSI mean reversion: 95/77/61
  trades, net_profit −65.31/−200.21/−152.19; Donchian breakout: 25/25/25
  trades, −494.53/−567.39/−781.99). The RSI variant lost ≈0.69 per trade
  on 0.10 lots — about one spread — so its gross edge was ≈0 and the
  result was transaction cost. Continuing to move thresholds until one
  draw came out positive would have fitted a fixture to a window, and the
  green would have measured that fit rather than the optimizer. The
  default objective's profit filter is pure Python and is unit-tested
  without a terminal.

  Verified as a DIFFERENTIAL, not just green: the new
  differing-measurements assertion FAILS against `RtbSmokeTest.ex5`
  (naming the axis-blindness in its message) and PASSES against the probe
  — so it discriminates instead of always holding. A genuinely profitable
  candidate from the factory satisfies every assertion too, needing no
  edit.

  Noted, not fixed: `RtbSmokeTest.mq5` lives ONLY in the terminal tree,
  outside version control. The new probe is in the repo precisely so it
  cannot be lost or silently edited the same way.
- **System B real-terminal validation — DONE (2026-07-27).** The
  `audit_readonly` MCP path was exercised against the real
  `C:/MT5/Broker-Demo` terminal (portable, demo login 12345678). The
  served toolset was exactly `read_account` / `read_history` /
  `read_market` — no trade surface, no authoring surface — confirming
  the safety invariant structurally against a live terminal rather than
  only against fakes.

  **RTB-Flow's gated E2E — now EXECUTED and GREEN (2026-07-29),** change
  `rtb-flow-live-evidence-attribution`. It used to reach SEMANTIC and
  stop at `ex-1: NOT_OBSERVED`, because `good.mq5` includes
  `SignalLogger.mqh` but never calls `Signal_Log()`. Closed exactly the
  way this entry prescribed: a NEW instrumented fixture
  (`backend/tests/fixtures/mql5/signal_logging.mq5` — `good.mq5` is
  untouched, it stays the canonical static-check fixture) that emits one
  SIGNAL_EVAL record per closed bar, plus a `condition_scales` /
  `schema_version=2` acceptance example in both live tests. Both now
  pass against a real `research_01` terminal: the generation loop
  reaches `GENERATED`, and the verify path reaches `VERIFIED` and MINTS.

  The verification test was additionally self-contradictory and could
  never have passed: it accepted `NOT_APPLICABLE` at the semantic stage
  and then asserted `minted`, which the mint gate refuses for that very
  outcome (audit finding F8). Its semantic assertion is now `VERIFIED`
  exactly.

  **Remaining, and it is the ONLY program-level gap left.** Hedging
  classification in `rtb.analytics.pairing` still has no real hedged
  data. Note precisely what is and is not blocking, because the account
  half was already cleared (Phase 2's note) and it is easy to re-blame:
  the demo account IS hedging (`margin_mode = 2`, confirmed live via
  `detect_account_mode()`) but has ZERO trades — its entire ten-year
  history is a single opening-balance credit. So the pairing logic's
  opposing-position coverage is fake-only. This is NOT a gated test
  waiting on an environment variable; closing it needs a HUMAN to open
  simultaneously-opposing positions, because this codebase structurally
  has no trade capability and never will. That is the safety invariant
  working as designed, not an obstacle to route around.
- **Backtest report detection is not restart-safe — BOTH HALVES NOW
  CLOSED.** The original entry (found 2026-07-27) described one bug with
  two independent fixes and, until 2026-07-29, still read as though
  neither had shipped. One had.

  The bug: with an MT5 LiveUpdate pending, the spawned `terminal64.exe`
  hands off to the updater and exits with code 0 in ~150 ms WITHOUT
  running the tester. `run_backtest()` treated a zero exit code as "the
  tester ran", checked for the report exactly once, and raised
  `BacktestError`; the caller's `finally` then removed the staged `.ex5`
  seconds before the restarted terminal loaded it, so the tester log
  ended with `… .ex5 not found`. Proven timeline (build 5833 → 6061):
  exit 0 at 18:51:21.091, staged `.ex5` deleted at 18:51:21.220, new
  build started 18:51:25.175, `not found` at 18:51:28.416.

  1. **The bounded report poll — shipped 2026-07-28** (SDD change
     `backtest-restart-safe-report`, archived): `_await_report()` +
     `DEFAULT_REPORT_WAIT_SECONDS = 45.0`. The staged `.ex5` now survives
     long enough for a restarted terminal to load it, which is what
     actually closes the incident above.
  2. **The transient subtype — shipped 2026-07-29** (this change), the
     half that change explicitly deferred as out of scope.
     `BacktestLaunchError(BacktestError)` is `CompileLaunchError`'s
     counterpart, NOT its mirror — narrower on both halves. It is raised
     where `run_backtest()` catches `ProcessLaunchError` for conditions
     meaning the process never STARTED (spawn failure, foreign-terminal
     refusal, unverifiable process list) — a timeout is NOT among them,
     see below — and not for the additional pre-launch/post-exit
     conditions `compile.py` narrows from its own several raise sites. Consult those sites rather than a
     count quoted here — an earlier draft of this entry quoted one and it
     was wrong.

     Being a SUBCLASS, every existing caller is unaffected — including
     `orchestrator/models.py`'s `RETRYABLE` tuple, which needed no edit —
     and the MCP boundary reports it as `"error": "BacktestLaunchError"`
     with no edit either, since `_error_result()` already emits
     `type(exc).__name__`.

     **The coverage boundary is "did the process ever START", and
     arriving at it took THREE review rounds — each one catching the same
     mistake one condition further along.** The first draft narrowed every
     `ProcessLaunchError` and asserted the resulting type is "never a
     candidate defect". Round two removed the non-zero tester exit from
     that set; round three removed the timeout. Both removals are the
     same argument, and it is the change's OWN standard turned on itself:
     it had refused a wall-clock discriminator for resting on unverified
     inference while asserting an equally unestablished guarantee a few
     lines away.

     Why each ran condition had to go: `run_backtest()` deliberately
     leaves `check_exit_code=True` because the tester's exit code carries
     real signal, and an EA that crashes the tester produces a non-zero
     one; and its `timeout` bounds the ENTIRE tester run, not the spawn,
     so an EA with a non-terminating loop exhausts it. Either can be the
     candidate's fault, so calling either infrastructure would send an
     operator to retry the environment while the candidate is what broke.

     `compile_ea()` is genuinely different on both counts and stays fully
     narrowed: it launches with `check_exit_code=False`, so it never
     faces the exit-code question, and its timeout bounds a COMPILE
     rather than the execution of candidate logic.

     Mechanism: new `ProcessRanError(ProcessLaunchError)` with leaves
     `ProcessExitCodeError` and `ProcessTimeoutError` isolates the
     ran-anyway conditions at the process layer, so `run_backtest()` maps
     them to the base `BacktestError` and keeps `BacktestLaunchError` for
     never-started conditions only — spawn failure, foreign-terminal
     refusal, unverifiable process list. All additive subclasses, so
     `compile_ea()` and every other `ProcessLaunchError` caller are
     untouched. The name finally means what it says: a LAUNCH error is a
     failure to launch.

  **What the subtype deliberately does NOT cover, and why that is honest
  rather than incomplete.** It is not raised for the "exited zero, no
  report within the poll" case — the very signature the LiveUpdate
  incident produced. Once the process has exited cleanly and the poll has
  expired, "the environment restarted and is still catching up" and "the
  EA genuinely produced no report" are indistinguishable from the
  available evidence. Both candidate discriminators were examined and
  refused: **enumerating processes** (refused in change
  `backtest-restart-safe-report`'s own design.md on three co-equal
  grounds — the per-call cost of the only enumeration primitive, the fact
  that an enumeration failure raises a type which would escape
  `run_backtest()`'s own error contract, and that nothing in this repo
  establishes which process image the MT5 updater runs under, so the
  detector might not see the handoff at all), and
  **a wall-clock threshold** on how fast the process exited (the same
  unverified inference wearing a number instead of an image name; no
  measurement here establishes a duration below which a tester run
  provably did not happen). So that case keeps raising the base
  `BacktestError`. Do not "complete" the subtype on either signal without
  first establishing the fact it assumes.

  **Corrected claim.** The original entry said `rtb.flow.generation`
  "aborts its bounded loop instead of retrying". That loop has **no
  production call site** — the shipped front is Model A, where Claude
  Code drives the MCP verify tools and each tool returns one structured
  result it can act on. Propagating is therefore the correct behaviour
  there, and the missing piece really was only the type, which is now
  present.
- **Diagnostic-log evidence attribution — found and FIXED (2026-07-29),**
  change `rtb-flow-live-evidence-attribution`. Found by actually running
  the gated E2E rather than by reading the code, which is the only way
  it was ever going to surface.

  `make_real_diagnostic_fn` snapshots the tester log's `(size,
  mtime_ns)` before the run to prove the file is THIS run's (#8). That
  proves the file was TOUCHED; it never proved every record in it was
  PRODUCED by this run — and on the "grew" branch the adapter returned
  the WHOLE file. MT5 names its tester log by date (`YYYYMMDD.log`) and
  APPENDS, so the second and every later diagnostic run on the same
  calendar day inherited every earlier run's records as its own
  evidence.

  Measured, not inferred — two identical consecutive runs, same 30-day
  EURUSD M15 window, against real `research_01`:

  | | `records_observed` |
  |---|---|
  | before fix, run 1 | 13056 |
  | before fix, run 2 | 15168 (+2112) |
  | after fix, run 1 | 2112 |
  | after fix, run 2 | 2112 (+0) |

  `2112` is the window's own bar count computed independently (22
  trading days x 96 M15 bars), so one run's real evidence is 2112
  records and everything above that was carried in.

  Why it mattered in BOTH directions: the carried-in records were
  emitted by whatever EA ran earlier, usually a DIFFERENT design — so a
  design could be VERIFIED on evidence it never earned, REFUTED by a bar
  it never produced, or charged with another run's structural
  violations. It also inflated the `records_observed` an operator reads.

  Why it survived review: the accumulation is INVISIBLE in
  `example_match_counts`, which counts DISTINCT `bar_time` values. Every
  run covers the same window, so the same bars simply repeat — the count
  held steady at `1007` across both pre-fix runs while
  `records_observed` grew. Only the record total ever moved.

  **Behaviour change to expect, and it is the intended direction:** a
  diagnostic run whose own EA emits NOTHING (diagnostic mode not wired,
  a fixture that never calls `Signal_Log()`) now correctly reports zero
  records and lands on `NOT_OBSERVED`/`NOT_APPLICABLE`. It used to find
  an earlier run's records still sitting in the same day's file and
  could pass on them. A design that "regresses" to not-observed after
  this change was never earning its verdict.

  The fix is an ATTRIBUTION rule, not a freshness one:
  `diagnostic_log_text_for_this_run()` returns only the bytes appended
  past the pre-run size. Growth alone does not imply an append (a
  rewrite that lands longer also grows, and there the prefix IS this
  run's output), so the pre-run snapshot carries a content digest and
  the two cases are DISTINGUISHED — append iff the surviving prefix
  still hashes to the pre-run value — rather than assumed from whichever
  is more common.

  **Judgment Day then moved the decision entirely onto CONTENT** (two
  blind judges, two bounded fix rounds). Neither `size` nor `mtime_ns`
  is consulted any more: both are blind to an equal-length rewrite, and
  mtime is additionally blind to one landing in the same
  timer-resolution tick — a host condition `_snapshot_log()`'s own
  docstring already recorded as CONFIRMED here. Gating on them
  therefore DISCARDED a run's genuine evidence in exactly the cases they
  cannot see, which is the failure direction OPPOSITE to the one the
  change set out to fix. The digest sees all of them, so it decides
  alone.

  **Disclosed residual:** a run writing content byte-identical to what
  the file already held is indistinguishable from a run that wrote
  nothing. That is undecidable from the filesystem, so it refuses and
  the caller raises — refusing evidence that may have been genuine,
  which is the deliberate direction (the alternative is trusting bytes
  this run may not have produced) and which fails LOUD rather than as a
  silently wrong verdict. Not reachable through MT5's measured
  append behaviour: a run that emits anything changes the content.
- Add `backend/var/` to `.gitignore` — **done** (`chore: gitignore
  backend/var runtime artifacts`).
- **Cross-gate aggregate-trust hardening — done** (SDD change
  `gate-aggregate-trust-hardening`). All three robustness gates now
  recompute ground truth before trusting a caller-supplied result's
  aggregate fields: `walk_forward_gate`/`sensitivity_gate` recompute via
  their existing pure builders (`build_walk_forward_result()`,
  `build_sensitivity_result()` with the config-trusted
  `max_neighbor_profit_degradation`, never the self-reported
  `neighbor_degradation_threshold`), and `montecarlo_gate` re-runs
  `run_monte_carlo(series, config)` with the same `config.seed` (now
  required keyword-only arguments on `evaluate_monte_carlo_gate()`). Any
  mismatch (exact equality, no tolerance) raises the shared
  `AggregateMismatchError` BEFORE any state mutation, alongside the
  existing evidence-binding/confinement guards. No schema/migration/
  state-machine change; no production caller existed to migrate.
- **Orchestrator gate-binding (historical finding, now resolved).** Two
  residual boundaries surfaced before the System-A driver existed. The
  shipped `rtb.orchestrator.driver.run_candidate_pipeline()` now wires every
  gate with persisted evidence; the original future-orchestrator premise is
  retained here only as history:
  (a) **RESOLVED (`state-machine-structural-hardening`):**
  `machine.transition()` now refuses `APPROVED_FOR_DEMO`
  unconditionally — `rtb.campaign.approval_gate.freeze_approved_
  package()` is its sole path, mirroring the OOS lock. `WALK_FORWARD_
  PASSED` / `SENSITIVITY_PASSED` / `MONTE_CARLO_PASSED` are now ALSO
  refused unconditionally (guards 2.6-2.8, one shared
  `RobustnessGateWriteOnceViolationError`) — each is reachable ONLY via
  its own sanctioned gate, exactly like the other two edges.
  (b) **RESOLVED (`phase-9a-orchestrator-driver`):** the new
  `rtb.orchestrator.driver.run_candidate_pipeline()` is now the caller
  that supplies the candidate's real stored inputs to every gate — real
  `run_walk_forward()`/`run_sensitivity()` output, and a Monte Carlo
  `PnLSeries` built from `extract_pnl_series()` over the candidate's own
  ingested OOS deals (`DealRepository.list_for_backtest(oos.backtest_id)`)
  — never a self-consistent fabricated input triple.
- **Evidence-table INSERT-origin guards (structural-lock completeness)
  — RESOLVED (`state-machine-structural-hardening`).** Migration 008
  retrofits `walk_forward_results`/`sensitivity_results`/
  `monte_carlo_results` each to the migration-003 `oos_results_insert_
  requires_owned_optimized_candidate` pattern (requiring the candidate
  to be in that table's own exact prior state at insert time) plus a
  matching evidence-required `BEFORE UPDATE ON candidates` trigger for
  each PASSED state — the whole robustness chain is now structurally
  forge-resistant, not just existence-checked.

  **SUPERSEDED IN PART by migrations 045 and 047**, and worth stating
  because the phrase "that table's own exact prior state" no longer
  describes the live triggers. Sensitivity (045), then walk-forward and
  Monte Carlo (047), are admitted while the candidate is still
  `OPTIMIZED`, because all three screens now run BEFORE the holdout.
  What did NOT change is the forge resistance: the insert still requires
  a specific, named candidate state — the set of accepted states widened
  by exactly one each, it did not become unconstrained, and the
  write-once, ownership and UPDATE-side guards are untouched.
- **SQLite < 3.47 SQL-grammar guard (lesson from Phase 6) — RESOLVED
  (`state-machine-structural-hardening`).** A standing structural test
  in `test_storage_schema.py` now asserts no `RAISE(...)` call anywhere
  in `schema.py` concatenates its message with `||` (only parseable on
  SQLite ≥ 3.47, above the project's ≥ 3.45 floor).
