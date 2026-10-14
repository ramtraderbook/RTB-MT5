# Optimization profiles and empirical SPP evidence

**Repository locator:** `odd/tasks/optimization-profile-spp.md`
**Authoritative worktree:** `C:/Users/Administrator/orca/workspaces/RTB-MT5/optimization-profile-spp`, branch `feat/optimization-profile-spp`. The preserved original untracked main copy is historical input, not the current checkpoint; resume from this worktree and exact #9182.
**Updated:** 2026-10-12 (verified local closure recorded). **Status:** T0-T6 verified and locally committed, **7 of 7 tasks complete**; parent final readback pending, no publication or operational authority.
**Engram mirror:** exact observation **#9182**, topic `odd/optimization-profile-spp/tasks` (full document).

## Outcome, authority and boundaries

Deliver deterministic capped optimization, percent ranges, empirical SPP and peak descriptions in existing Reports. Reuse engine/outcomes; SPP is analysis, not extra backtests. Preserve promotion, shortlist, safety and gates.

Accepted #9168/A1, #9202/P2 and #9213: maximum **1000 distinct variants**, configurable downward; full valid Cartesian space within cap, reproducible distinct selection above it; retain **all declared relevant axes**, including seven-plus, without a hard six-axis ceiling, count-only overflow stop or adaptive profit-guided sampling. **No runtime LLM decisions.** AI codes approved human strategy instructions, not runtime axes/ranges/samples/metrics/verdicts/continuation. AI implementing this feature is not runtime AI.

**Current authority:** the user authorized T0-T6 local implementation and isolated tests, an isolated worktree on `feat/optimization-profile-spp`, feature-branch-chain local Conventional work-unit commits, Pi sole writer and Codex supervisor/verifier. This replaces historical plan-only authority, not operational exclusions. No push/PR/merge, runtime LLM calls/decisions, MT5/Model4/OOS, operational databases, campaigns/jobs, benchmarks, remote work or unrelated cleanup/refactors.

**Current dispatch:** task_74adcc333aba/ctx_9594b5a6e428 closes parent-accepted frozen recovery and T6 documentation locally. Exact four code/test files are commit-only; status edits are limited to guide, CLAUDE insertion, A1 and this task. User-authorized Conventional feature-branch chain: recovery+task, then docs+task, optional task-only SHA checkpoint. Fresh bounded structural/custody evidence only; reuse actual final suites, no replay, source correction, native review or publication. Shared-common lock and retained Git fixtures stand; preserve28files/old evidence/main.

Exclude P1 expanded joint robustness, Monte Carlo enhancements, A2 full initial/selected/OOS snapshots, rich snapshots for every point, live edge-loss control and other phase guides. Preserve unrelated work and active campaigns. T6's `docs/SENSITIVITY-ANALYSIS.md` and short `CLAUDE.md` link now exist; only local closure/status recording remains.

**Verdict:** design closed; T0-T6 locally closed. Parent accepted final full backend exit0:10156passed1skipped14deselected1635warnings, ten bounded custody comparisons true and frozen four-source identities. Controlled T5 frontend1154passed/7CORE skips, backend312, browser6/51PNGs stand; repeated subsets are not extra unique coverage. Recovery local work unit edae6319307ce3e74051ff7540fbed8bfe38c72b and docs unit ebdcb9ff496d8eb13406bc5d869c873b82d6ee7f are observed with exact path/blob/raw custody and scoped checks; T6 is checked after both outcomes. Original full5fail/28-output incident, independent notifier GET failure and unknown recursive observer remain historical failed/unknown records below. No real-market optima/operational proof or global no-AI audit; publication/runtime authority remains separate.

## Current evidence and compatibility seams

Repository-relative sources were inspected, not executed. Abbreviated paths below `backend/src/rtb/` share that prefix.

| Sources | Verified seam |
| --- | --- |
| `optimization/config.py:40,97,175-249`; `optimization/grid.py:75-82,167-189` | Legacy default 100/schema ceiling 2000, absolute steps, Cartesian overflow rejection and declared order must survive absent opt-in. |
| `sensitivity/config.py:174-187,278-284`; `sensitivity/grid.py:69-76,104-184` | Baseline-once OAT count, integer/float-step and bound validation; cap 50, no clamping. |
| `serialization.py:178-219`; `pipeline_config.py:100-168` | Dataclass-asdict canonical JSON is type-sensitive; profile SHA hashes original bytes. Adding nullable legacy fields changes identity: use separate opt-in types. |
| `orchestrator/producers.py:517-537`; `optimization/promotion.py:54-107`; `optimization/config.py:368-374` | Current bounds come from observed extrema; promotion requires contiguous ordinals and strictly increasing bounds. New sampled plans need frozen domain bounds and constant-coordinate handling, not a promotion rewrite. |
| `orchestrator/staged_optimization.py:97-159,221-261`; `campaign/staged_optimization_gate.py:59-60,399-417,450-453` | Authenticated saved/sealed reuse; existing schema2 staged/schema3 selection-only plans; reconstruction regenerates expected points. Preserve both historical contracts and freeze new selection. |
| `reporting/models.py:524-604`; `reporting/builders.py:75-225,325-377`; `reporting/surface.py:149-165,226-227,551-594` | Existing scalar GridPoints, medians, marginal summaries and finite filtering; compact staged evidence lacks rich fields. |
| `orchestrator/driver.py:1843-1915`; `reporting/html_grid.py:57-88`; `reporting/sink.py:735-751` | Authenticate before projection; Model1 funnel versus Model4 shortlist are different populations. Reuse current write-time report payload. |
| `frontend/src/components/EvaluationDossier.tsx:45-75,208`; `frontend/report/grid/page.js:104-139` | Existing Reports links and median UI, not a missing application. |
| `CLAUDE.md:19-44` | Program owns operations, but text still permits AI interpretation. #9213 tightens desired role; this audit does not prove global compliance. |

### Historical timing (not re-queried)

The user's ten-minute run is unidentified; 8h20 was hypothetical 1000 x 30 seconds. Prior XAUUSD003 job `0f992f5c112943eaab4481fd275bd30a` in `backend/var/pilots/20260919-xauusd-h1-turtle-donchian-003/pilot.db` ran from `2026-09-19T02:53:43.338504Z` to `2026-09-19T02:56:25.065054Z`: **161.726550 seconds**, versus differently bounded telemetry **160977 ms**. [Terminal evidence](../../backend/var/pilots/20260919-xauusd-h1-turtle-donchian-003/evidence/11-model1-drive-terminal.json):5,16-32 identifies screening completion before Model4/OOS.

13 executions: smoke1+IS1+selection1+OAT5+WFO5, excluding three authoring operations. Empty optimization axes: **one variant** despite cap/shortlist2/minimum1. OAT channels: baseline20/step2/n_steps1/bounds18-22, not joint proof. Prior `pipeline_d1.json`/`pipeline_h4.json`: optimization25/9, sensitivity5, not defaults. No fresh DB query/benchmark.

## Shared bounded design (normative for T0-T6)

Versioned engineering decisions apply only to explicit new opt-ins; only the T0 checks recorded below are observed, later tasks remain pending. No operational execution claim.

### D1. Config, eligibility, ranges and effective levels

**Engineering defaults, not measured facts or previously approved final joint depth:**

- Separate closed `automatic-profile-v1` config, explicit `mode` in existing optimization section/API; separate `percent-v1` axis type alongside unchanged absolute declarations. Preserve old dataclasses, omitted-mode parser, serialization, default100/ceiling2000 and order. Reuse promotion fields/defaults unchanged. Require explicit integer `max_grid_points=B` in **[1,1000]**: no hidden increase/default1000. Reject unknown versions and bool/null numeric controls.
- Opt-in `percentage-oat-v1` reuses percent domains, baseline once, cap50, no joint sampling. If requested OAT exceeds50, expose separate budget insufficiency/all requested axes and unexecuted coverage, never dropped axes, invented completion or higher limits. Existing stage gates may stop; this is not an optimization axis-count limit.
- Frozen caller-declared eligible allowlist: unique exact names, approved strategy/revision reference, numeric type, baseline, legal bounds and per-axis unit. Verify against candidate parameters; bool/category/string ineligible. Undeclared numeric fields stay fixed; no name/profit/AI-based inference. Unknown unit is `unspecified`, not guessed pips/price/percent. Invalid declared parameters block, never disappear.
- New percent defaults: `percent=20`, `requested_levels=5` (odd integer >=3); explicit per-axis overrides are frozen. Five reuses the modest OAT proposal, but its application to **joint axes is this design's default**, not earlier acceptance or superiority. ±20% comes from the user's SQX baseline.
- Anchor `a`, percent `p>0`: `w=abs(a)*p/100`; raw interval `[a-w,a+w]`; L requested values `a-w+2*w*i/(L-1)` for i=0..L-1. Range and nominal step `2*w/(L-1)` differ. Negative -10 at20%/5 yields -12,-11,-10,-9,-8; never replace a by abs(a).
- Zero anchor without explicit native-unit positive `zero_anchor_span` yields baseline-only, reason `zero_anchor_no_scale`; that optional span supplies w. Never invent scale. Baseline must satisfy declared type/bounds.
- Standard-library exact rational arithmetic from finite decimal spellings (`Decimal`/`Fraction`), no accumulated float stepping. Integer values round to unit lattice nearest/ties-to-even; real values convert once to finite engine representation. Revalidate after conversion, keep baseline once, numeric-sort/deduplicate effective typed values. Report rounding/conversion collisions, never jitter/refill.
- Intersect proposed interval with legal bounds and **discard** requested values outside it; never move them to a boundary. Record raw/effective bounds, lower/upper truncation, invalid/duplicate counts, requested/effective levels and actual values/steps. This explicit new-mode truncation does **not** change legacy rejection. Retain singleton axes with reason rather than calling them five-level.
- Only existing factorable per-axis constraints; preserve genuine strategy/resource/safety validation, no joint-constraint solver. Domain construction may cost sum of declared axis sizes, never their Cartesian product.

### D2. Deterministic bounded selection

Method `baseline-antipode-floyd-sha256-v1`: standard library, no LLM/dependency/service/Monte Carlo resampling engine.

1. New-mode axes sort by exact name (Unicode code-point order); domains sort/deduplicate per D1. Declaration order remains provenance; legacy order unchanged. `N=product(effective_levels)` uses arbitrary-precision integers; zero axes N=1. Mixed-radix ranks 0..N-1: last sorted axis fastest.
2. Reserve baseline. If B>=2 and N>1, reserve an **antipode**: endpoint farthest from baseline on each varying axis, ties to lower endpoint. Both count toward B; thus every varying axis has two **planned**, not necessarily completed, levels when budget allows. No balanced-marginal guarantee.
3. N<=B: all ranks. Otherwise sorted reserved ranks R leave `M=N-|R|` and `k=B-|R|`. Floyd selection: only for j=M-k..M-1, draw t=randbelow(j+1), insert j if t already selected, otherwise t. Map complement index to full rank by incrementing past each sorted reserved rank it meets. Never scan 0..N, allocate Cartesian tuples or use len/rand-sample over a giant range.
4. Domain digest=SHA256(canonical sorted list of {name,type,values}). Seed material: method/version, typed baseline including fixed fields, that domain list, B and `seed_label` (default string `"0"`). UTF-8 JSON: sort_keys=True, compact separators, ensure_ascii=True, allow_nan=False. New domain identity uses finite engine values, normalizing negative zero only on the new path; exclude clock/run IDs/filesystem order/outcomes. SHA-256 gives seed bytes; freeze hex and material digest.
5. randbelow(m): m=1 ->0; else b=(m-1).bit_length(). Consume SHA256(seed_bytes || ASCII(":draw:") || ASCII(decimal_counter)), counter starts0 and advances per block; concatenate enough blocks for ceil(b/8) bytes, take prefix big-endian, mask to b bits, reject >=m and repeat. Stable hash-stream selection; pseudorandom uniformity is a design model, not measured balance. Expected <2 rejection tries under that model, **not** a hard time bound.
6. Baseline first, other ranks ascending; contiguous execution indices0..P-1, `P=min(N,B)`. Point ID=SHA256(canonical {method,domain_digest,rank_as_decimal_string,typed_parameters}); plan digest also binds seed/B/ordered IDs/provenance. Persist ordered actual parameter maps/ranks/IDs before dispatch. New input map/axis reordering preserves points; changed domain/seed/B is a new plan, not resume.
7. Deduplicated domains + bijective ranks + Floyd set prove distinctness, excluding reserved ranks from draws. k iterations, O(B) rank memory, O(B log B) sorting, O(B*A) decoding plus axis-domain work; big-integer/hash cost depends on log N. **No O(N) scan/allocation.** Test these obligations; no benchmark claim.

Report per-axis/per-level planned/completed hits, unvisited levels and hit-count min/max. Forced anchors bias the design: SPP describes its measured sample, not an unbiased full-space estimate. Beyond the two-anchor property, no guarantee of all levels, balanced marginals/interactions, plateau or live robustness. B=1 is explicitly baseline-only with retained axes. No outcome-guided refill, reweight or reroll.

### D3. Frozen compatibility, counts and cost

- New optional `profile_plan` envelope with its own version inside newly written existing staged JSON; **outer schema2/3 semantics unchanged**. New config requires authenticated envelope; old plans omit it and keep exact bytes/branch. Use one version-aware contract in preflight, driver/producer, reconstruction/loss validation and reporting. Resume consumes frozen ordered points/IDs; regeneration may verify, never replace/resample. Unknown method fails closed. Existing attempt/recovery/reuse authority stays intact.
- Existing runner receives bounded tuple/B and retains dispatch guard. New promotion binding uses full-domain bounds, not sampled extrema; omit only constant coordinates from normalization (zero distance), **retain all axes in provenance**. Fixed plan -> empty bounds. No changes to objective/quantum/radius/epsilon/min-neighbours/K/ties/gates; sparse evidence may still hit genuine existing promotion blockers.
- `N` theoretical; `P` planned; `A` distinct planned IDs with authenticated attempt lineage, including reused lineage; `C` distinct IDs with usable authenticated completed outcome for stated stage/model/window. `0<=C<=A<=P<=N`. Unresolved/failed execution is not completed measurement; retries never inflate counts. Separately expose raw launches this invocation, retries, reuse and failures, or unavailable.
- `selection=full|sampled` means P/N; `execution=not_started|partial|complete` means C/P; metric availability is separate. Huge N/ranks and coverage numerator/denominator travel as decimal strings, never JS Number/infinity or partial rounded to “100%”.
- One variant corresponds to one principal Model1 outcome under fixed settings, not necessarily one new launch (reuse zero, retry more). Smoke, initial IS, OAT, WFO, Model4 and OOS remain separate stages/budgets. Do not increase raw-launch/campaign/runtime limits; cap1000 is not forced work, elapsed-time promise or validity threshold.

### D4. Metric accounting and formulas

`profile_evidence_v1` binds source stage/model/window, units/currency, N/P/A/C, plan/point IDs, method/seed, axis hits, summaries and D5. Never pool Model1, Model4 shortlist, OAT or WFO; label separate populations.

| Native GridPoint fields | Unit / availability |
| --- | --- |
| `net_profit`, `max_drawdown` | Account currency (unknown labelled); retain source DD basis/unknown, not inferred equity DD. |
| `trade_count` | Trades, mapped from native total_trades. |
| `score`, `return_to_max_drawdown` | Objective/return-DD ratios where applicable; existing guarded helper handles zero/invalid DD, never infinity. |
| `profit_factor` | Ratio; absent in current compact staged projection. |
| `expected_payoff`, `gross_profit`, `gross_loss` | Retained native currency scalars/sign/basis only. |
| `win_rate_percent`, `max_drawdown_percent`, `max_stagnation_days` | Native percent/percent/days, only where retained. |

No fabricated balance/equity curves, equity DD, rich snapshots, Sharpe or annualization. One missing field does not hide others.

One entry per planned ID/metric, exclusive precedence: explicit retained metric-domain/objective exclusion -> `excluded`; otherwise absent completed outcome/field -> `missing` (not_attempted, incomplete_or_failed, not_retained, not_applicable, or unknown); otherwise present NaN/±inf -> `nonfinite`; else finite valid -> `valid`. Nonselectability excludes **score**, not finite net/DD. Unauthenticated/foreign evidence never enters statistics. Keep reason metadata **before** sanitization replaces nonfinite with null; old unexplained null stays missing:unknown.

`valid+missing+nonfinite+excluded=P`; reasons reconcile. If old evidence lacks P, expose unavailable planning counts and label any measured-row-only denominator, not inferred N/P. Baseline once; retries unweighted.

Method `empirical-type7-population-v1`:
- Sort finite (value,point_id) pairs; tie by ID; empirical CDF F(x)=count(value<=x)/n, no fit/resampling.
- n>=2: h=(n-1)*p, j=floor(h), Q(p)=x[j]+(h-j)*(x[min(j+1,n-1)]-x[j]), p=.25,.50,.75. Median=Q(.50), mean=sum/n, range=max-min, IQR=Q(.75)-Q(.25), unscaled MAD=median(abs(x-median)), population SD=sqrt(sum((x-mean)^2)/n), **not n-1**.
- n=0 -> unavailable. n=1 -> observed value/min/max/median/mean plus singleton; quartiles/dispersion/neighbour interpretation unavailable, not “stable zero spread”. n>=2 permits descriptions, not universal sufficiency. Overflow -> affected summary null/numerical_overflow, preserving finite observations.
- No confidence/predictive claims or new pass thresholds. Counts/coverage explain information; 1000 is not a universal validity requirement.

### D5. Adjacency and isolation

`immediate-lattice-neighbours-v1`: one adjacent effective-level index on exactly one frozen D1 axis, other coordinates identical. Constant axes add none; boundary neighbours stay in-domain. At most2*A expected neighbours per point, no Cartesian scan. Report irregular native-unit spacing; adjacency is topological, **not nearest observed sparse points**.

For net_profit and applicable score (higher better), expose expected/planned/valid-completed neighbour counts, missing IDs/reasons, neighbour min/median/max and center-minus-neighbour-max/median gaps. Supported diagnostics require finite center, **all expected neighbours valid and at least two**; otherwise `insufficient_neighbour_evidence` with observed support, not a failure/plateau claim.

Supported center strictly above every neighbour -> `isolated_local_peak`, a descriptive immediate-grid maximum, not significant overfitting proof. Exact top ties/flat surfaces -> `tied_top`; any higher neighbour -> `not_local_peak`. Canonical finite comparisons, no hidden epsilon/severity threshold. Show gaps/dispersion. Full execution of a sampled plan can remain sparse; OAT does not prove joint interactions. This differs intentionally from normalized-radius **promotion**; never feed descriptions into gates/selection.

### D6. Persisted report seam and no-LLM proof

- Optional versioned evidence on existing GridSummary -> builders -> build_grid_payload -> emit_grid; authenticate plan/dispatch/outcome receipts/digests **before** computing. Bind strategy/baseline/domains, data/profile hashes when available, model/timeframe/window, IDs/source hashes and method versions. Use receipt window, never `staged-model1-plan` or today's config.
- Persist in the current report artifact, no new DB/service/rich-point store. Payload hash detects change, not authentication by itself or a new authority receipt. Existing catalogue/file API plus additive config request models; no new mutation endpoint or GET recomputation/backfill/repair. Absent historical/unknown-version evidence -> unavailable/unsupported_version, preserving report links.
- UI order: coverage/execution notice; per-metric n/reasons/units; distribution/median/dispersion; neighbours; expandable version/seed/domain/source context. Keep medians/surfaces and accessible full point table; show every axis and unvisited/singleton levels. Panel limits are layout limits, not evidence loss.
- Legend distinguishes loss/zero, baseline/selected, objective-excluded, unmeasured and unavailable with text/patterns, not colour alone. Semantic scoped headers, keyboard focus/scroll, contrast/responsive layout. Extend existing UI language conventions; documentation English. No AI commentary or decision controls.
- Fixture proof: typed frozen inputs -> planner -> injected fake execution -> summaries/report; disable LLM/network providers and install a fail-on-call spy. Require **zero calls**, repeat/resume byte equality with fixed clocks. Grep alone is insufficient. Hidden LLM dependency fails; broader pre-existing mismatches are reported, not globally refactored. No real provider/MT5/remote execution.

## Seven sequential implementation tasks

All tasks: **delegated direct**, one sequential writer (multi-file new logic/preparatory reading), not SDD. D1-D6 are shared acceptance; checks below are future. Tests/docs travel with behavior. Rollback preserves old paths, raw outcomes and readers for already-persisted new identities.

- [x] **T0 - Bounded nonblocking planning and sampling** (250-450 advisory lines).
  Implement versioned config/absolute-domain foundation, D2-D3 planner, preflight/producer/reconstruction adapters and legacy identity proof. Percent remains explicitly unavailable until T1, not silently legacy. Verify bounded engine cardinality, promotion compatibility and mocked no-LLM path. Rollback new planning adapters only.

- [x] **T1 - Opt-in percentage ranges** (300-450).
  Implement D1 ranges/type/unit/zero/negative/lattice/dedup rules and explicit OAT adapter atop T0. Prove legacy rejection versus new reported truncation, effective counts and all-axis retention. Rollback new percent construction, not historical config.

- [x] **T2 - Empirical SPP statistics and sample accounting** (250-400).
  Implement D4 pure summaries, extending medians independently of percent mode. Verify manual fixtures, reason precedence and distinct denominators. Rollback additive statistics, not measurements.

- [x] **T3 - Descriptive neighbourhood and isolated-peak diagnostics** (180-300).
  Implement D5 atop T2; prove peaks/ties/sparse/constant/boundary states and identical-input promotion/gate invariance. Rollback descriptions only.

- [x] **T4 - Versioned authenticated profile evidence** (250-400).
  Integrate D6/D3 into existing report emission/API; prove tamper refusal, old/new resume, optional versions, scalar availability and GET non-mutation. Rollback emission/exposure, preserve evidence.

- [x] **T5 - Professional per-strategy Reports integration** (250-450).
  Implement D6 in existing renderer/Reports; prove hierarchy/legend, all axes, huge counts, sparse/legacy availability, visual/accessibility states. Rollback additive UI, retain navigation.

- [x] **T6 - Sensitivity phase guide and agent entry point** (120-220 docs).
  Create only `docs/SENSITIVITY-ANALYSIS.md`, title **Sensitivity Analysis**, covering OAT/OP/SPP purpose/order/prerequisites, frozen controls/eligibility, ranges versus steps/effective levels, defaults/caps, variants versus launches, formulas/units/reasons, provenance/resume, Reports examples and limitations. Cite shipped symbols/observed tests; label pending work. Add a short `CLAUDE.md` summary/link requiring that guide and stating scoped no-runtime-AI without global proof or mission rewrite. Read back both and verify links/examples. Rollback guide/entry point only.

## Verification matrix and runners

TDD **off**: `openspec/config.yaml:53`, `strict_tdd: false`; no fabricated RED. Root runner `./.venv/Scripts/python.exe -m pytest -q`; preserve `pyproject.toml` exclusions `mt5live`/`real_terminal`. Future isolated temporary/in-memory test stores are allowed, never operational DBs. Report new test paths too.

| Tasks | Exact future command / cwd | Required evidence |
| --- | --- | --- |
| T0-T1 | Root: `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_optimization_config.py backend/tests/test_optimization_grid.py backend/tests/test_optimization_runner.py backend/tests/test_pipeline_config.py backend/tests/test_sensitivity_config.py backend/tests/test_sensitivity_grid.py backend/tests/test_staged_optimization_resume.py` | Pin legacy points/order/config bytes/raw-profile SHA; old/new/unknown modes; cap500/1000 with >=7 axes, B=1, empty/fixed, below/exact/above cap; dedup/even counts, positive/zero/negative/nonfinite/bool/integer anchors; reorder/seed repeat-change; N beyond64-bit with allocation/iteration sentinel, no timing benchmark; frozen-ID resume/reuse, fake-executor no-LLM. |
| T2-T3 | Root: `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_reporting_surface.py backend/tests/test_reporting.py backend/tests/test_optimization_promotion.py backend/tests/test_reporting_gate_agreement.py` | [1,2,3,4] -> median 2.5, Q1 1.75, Q3 3.25, IQR 1.5, MAD 1, population variance 1.25; odd/even/empty/singleton/mixed availability; exclusion precedence; no NaN JSON; full/sampled/partial counts and per-axis hits; flat/tied/isolated/sparse/edge/heterogeneous domains; unchanged native promotion/gates. |
| T4 | Root: `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_orchestrator_report_emission.py backend/tests/test_staged_optimization_resume.py backend/tests/test_reporting.py backend/tests/test_reporting_gate_agreement.py backend/tests/test_api_reports.py` | Authenticated schema/point/axis/count/seed/source tampering, replay identities, stage-separated denominators, missing historical scalar reasons, snapshots/serialization round trips, existing report links and GET with no writes/recomputation; provider unavailable through emission. |
| T5 | `frontend/`: `npm test -- report/grid/page.test.js src/components/EvaluationDossier.test.tsx`; then `npm test`, `npm run lint`, `npm run build` | Payload/UI agreement; all axes/units/counts/reasons/methods; existing navigation; no invented PASS/FAIL; huge-count precision. Report each command separately. |
| T5 visual | `frontend/`: `npm run test:e2e -- e2e/results-interpretation.spec.ts --project=chromium` | Fixture screenshots, keyboard/focus, scoped headers and axe at narrow/wide viewports: full/sampled/incomplete/singleton/legacy. Record paths/assertions. Harness starts loopback Vite/writes output: verify isolated fixtures/no operational API traffic, available permitted port/output via existing env overrides; never kill/reuse another server. Unavailable -> skipped/blocked, no browser-proof claim. |
| Closure | Root: `./.venv/Scripts/python.exe -m pytest -q`; frontend full runners above; scoped `git diff --check -- <owned paths>` | Exact exit/counts; forecast long suites once; record default marker skips/failures. No real runtime/benchmark. |
| T6 | Structural readback, source/test-name and relative-link resolution | One guide, short working agent link, current versus pending clearly distinguished; no fabricated operational example. |

Reuse fixtures, not fresh historical queries. Fake-execution tests prove software contracts, not MT5 performance, strategy adequacy or global LLM freedom.

## Delivery gates and recovery

- **Feature-branch-chain selected**, local only: T0 -> T1 -> T2 -> T3 -> T4 -> T5 -> T6 on the isolated feature branch, with reviewable behavior/tests/docs work units. Forecast **1600-2670 authored additions+deletions** remains advisory; narrow oversized units at coordinator dispatch, never omit tests. No tracker/child PR creation or publishing authorized.
- Main base verified at `ccf53428bda8f2d99cbbc27fc2299df69288a67b`, tracked/index diffs empty, unrelated untracked files preserved. Orca creation used setup skip/no agent/no hooks; only the fresh empty branch was renamed to `feat/optimization-profile-spp`. Stage only owned implementation/tracking paths; never untracked environment/evidence or unrelated work.
- User authorizes subsequent local Conventional work-unit commits for completed scoped behavior/tests/docs, no AI attribution/Co-Authored-By. This setup checkpoint has no commit. Record exact commit/range/rollback/checks/line counts at each implementation boundary. No push/PR/merge.
- Future delivery checks effective native RDD; enabled -> exact native assessment/consent/receipt; disabled -> ordinary checks. No mode toggle, invented consent/PASS or checkbox-as-authority.
- Before each task reconcile full file, full #9182 and current source. After observed checkpoint update/read back both complete versions; no summary mirror/duplicate task artifact. Complete only with outcome/check evidence and honest commit status; conflict -> preserve versions, ask once.
- Current source work-unit commit: **8497b951ba772cfb09cf671af30607085668cf4c** (`feat(optimization): add bounded frozen automatic profile planning`), parent/base `ccf53428bda8f2d99cbbc27fc2299df69288a67b`. Exact14 Python paths + task: 1321 additions/23 deletions; source/tests1110 authored lines, initial task234 additions. One separate docs-only checkpoint records this source SHA; its own SHA lives in the closure report rather than recursively rewriting this file. No PR-size exception or publication authority.

## Instruction for subsequent scoped Pi implementation

> Implement `odd/tasks/optimization-profile-spp.md`, D1-D6 and stable T0-T6 sequentially with checkpoints. First read AGENTS.md, CLAUDE.md mission/safety and relevant phase instructions, this full plan, DEFERRED_WORK scope and full Engram #9182/topic odd/optimization-profile-spp/tasks; reconcile file/mirror/dirty-state ownership. Load applicable cognitive-doc-design, work-unit-commits and chained-pr skills and follow repository delegation rules.
>
> The user authorizes local phase implementation/docs and isolated local tests in the authoritative worktree, **not** MT5/Model4/OOS, operational DB queries/mutations, campaigns/jobs, remote operations or new Model1 benchmarks. Preserve unrelated work, execution engine, gates and legacy fingerprints/resume. No runtime LLM decisions/calls, profit-adaptive sampling, expanded robustness/Monte Carlo/live-control scope. Verify configured TDD remains off (openspec/config.yaml); use plan runners without fabricated RED evidence.
>
> Update/read back the full task file and exact #9182 mirror each checkpoint. Use the selected feature-branch-chain and sole Pi writer/Codex supervisor; do not commit unrelated state, bypass checks or toggle RDD. Stop at genuine blockers and report to the coordinator; local work-unit commits are authorized for completed scoped implementation, native review consent only when enabled. No push/PR/merge or runtime campaign. T6 creates only the sensitivity guide/short CLAUDE link against tested behavior, not global LLM-free claims.
>
> Return a matrix: TaskID/status/files; exact command/cwd/exit/passed-failed-skipped counts; owned diff/authorized commit boundaries and rollback; zero-LLM-call evidence; N/P/A/C and marginal hits for cap500/1000 with >=7 axes; huge-space/repeat/resume and legacy-byte proof; report/API snapshots, visual/accessibility paths and doc links; every failure/skip/remaining decision. Distinguish synthetic proof from real runtime and stop for review.

## Historical planning audit and current next step

Full starting task/#9182 matched **30324 characters**; injected skills loaded (`skill_resolution: paths-injected`). No authoritative session ID available/invented. Source/config/test inspection closes this bounded design; **no implementation test/build/browser/benchmark/DB/MT5/job was run**, and global no-LLM compliance remains unverified.

Audit checks: complete readback, seven unchanged unchecked IDs, relative links/source paths, scoped whitespace and exact full mirror readback; actual results go to coordinator. Only this file and affected A1/P2 register wording change, no new artifact. Rollback only these audit edits, preserving prior uncommitted work.

**Historical next:** T4 locally closed; coordinator reviews read-only t5-scope-map.md and admits exact T5 paths before implementation. T5/T6/deployment/operational/publishing remain unauthorized by this closure dispatch.

## Historical checkpoint index — lossless T5 archive

Complete starting task/#9182 48489 characters/48509 UTF-8 bytes retained in `.optimization-profile-spp-test/t5-task-history.md`; all setup/admission/self/independent/local-closure commands, failures, IDs/unique proofs/rollback and prior archive links preserved. Only repetitive checkpoint metadata is indexed here; normative D1-D6/seven task bodies/matrix unchanged. Prior T1/T3 archives and all source/evidence untouched.

| Closed task | Source / task checkpoint | Accepted proof |
| --- | --- | --- |
| T0 | 8497b951ba772cfb09cf671af30607085668cf4c / d3ebb27895e9281a17edfd0089c53d2408f69d3d | 333+parent50,1110Pythonlines; exact archive and t0 reports |
| T1 | e2563ddb13ee2e79dc8207c9f0849306e9621862 / 2def276d28350b89c1eda49b7930c2a3d3b8e1fd | 569+66controls/parent119,1148lines; t1 reports |
| T2 | ff41e3f7cb9c7d0b88e6f33ca097a34ceb7543a9 / 8de7874917bd627065cd06adcfd9cdc4a7b3895e | 354+285controls/parent68,731lines; t2 reports |
| T3 | 37d3582c98ed6530e1e13efc26ad22b520381efc / a4c6bdd78be552e0f0faaf3faee8678b41698be3 | 399+4291controls/parent113,588lines; t3 reports |
| T4 | 0bf905fcd8ee36e6970d83dd54713d315392fbe7 / d7f377ebd528df47681339eca26aa384a8719582 | 722+44controls/parent193,1133lines; t4 closure/self/verify reports |

## Lossless T5 continuity and T6 admission

Full prior task/#9182 (49687UTF8bytes, SHA741bb0e682ebf4d9a079d2f3f629abd20c58933f913bbd5ad48122b983ce0868) retained in t6-task-history.md; all T5 admissions/initialfailures/truncation-repair/rawnewline/fixture/R1-R3/notifier/offline/commit/map uniqueproof preserved. NormativeD1-D6/seventaskbodies/exactmatrix unchanged. Repetitive historical checkpoint text indexed, not discarded.

T5source21402db03e921dbf8ba0a74046512ca67dc6e109/taskcheckpointf81bbfad5d71e7b60dd8b5ef33d6a038bfca8c02 verified670source lines; freshoffline1154frontend7CORE-heavy-skips/312backend/6E2E/51PNG, eightlogszerofetchattempts scopednotglobalnetworkaudit. PriorindependentnotifierGET remains partialfailed, no newindependentsource-reviewclaim. Parentmsg33db643c959b independentlyrepeated prescribedbackend312passed/1Starlettedeprecation55.02s withownT5cache/temp: repeat subset, notextraunique; preserveoutputs. T5closure/offline/finalseals/priorreports unchanged; currentHEADf81bbfad/indexempty/mainpreserved.

T6 nowauthorized: one EnglishSensitivityAnalysisguide, concise relative CLAUDElink/scopednoruntime-AI limits, A1guide-statusonly. Passive docs no meaningfulRED/strictTDDoff; structuralreadback/link/symbol/test/custody/whitespace checks viaexistingreadonlyscout/commandverifier, no newsourcewriter. Fourdocpaths only plus t6evidence; no source/engine/gate/config/nativeidentity/otherregisterrowwrites. Read-only fullbackendpreflight returns exactrecommendedcommands/env/output and remaininghazards; no fullsuite, collection onlyifactual safetyestablished. Futurecommit/fullbackendadmission belongs toparent, T6unchecked6/7.

## T6 documentation and read-only preflight proof — not committed

Guide208lines +CLAUDE7line insertion+A1only1add1del =217authored doclines; fourintendeddocpaths includingtracker. t6-verify.py finalexit0:28relative links/sixsymbols/linkedPythonAST resolved, rawHEAD_CRLFvariants matchsealedoriginalCLAUDE/A1 only, normativeD1-D6/seventaskbodies/matrix exactarchive, scopedwhitespace0/newguide no-index1ordinaryaddition/noerrors.1611protected1595main7581oldevidence9080foreign/index/head preserved; priorT6scopeMap fixedsealunchanged. GuideOATbudgetprecision [2,50] corrected fromdefault-onlydraft; jointprofile[1,1000] includingB1 remainsdistinct, no codechange.

Initialstructuralr1 failed faultyCRLFworking-toLFcanonical comparison (rawdiagnosisprovedno docdrift); r2heredocSyntaxError beforeexecution; bothlogs/artifacts preserved, no repair/sourcecorrection/REDclaim. Parentmsg_a8be4b25fa06 requestedboundedretry/checkpoint; finalfile-basedverifierpassed, no indefiniteharnessloop. Historyarchive full49687bytes preserved, no readcapfullrewrite.

Read-onlybackendpreflight:330roottestmodules ASTparsed (notcurrenttestcount), onlypytest11entrypoint anyio4.14.2 inspectedasmetadata/staticfile,no plugin/testimport. AmbientPYTEST_ADDOPTS/PYTEST_PLUGINS/PYTHONPATH absent; helper/decorator/importeffects notfullyestablishedsafe, soNOcollection/fullsuite. Exactconditionalfuturecommands/env/output/hazards in t6-docs-preflight-report.md; provisional25-60min+collectionnotpromise/currentcount. No npm/network/operations/globalrepair/Codex/nativeRDD/commit. T6unchecked6/7; nextparentchecksdocdiff,admitsremainingpreflight/fullbackendandlaterlocalclosure.

## T6 concrete backend admission checkpoint

Parentmsg8f9ceaa9993a repeatedt6-verify exit0/28links/6symbols/217docs/rawA1/norm/custody; parentrewrotesownstructuralmetadata outputs, currentbaselinecapturedafterrepeat, originallogs/sealidentitiesretained. Specificrepo collection/fixturepaths mapped: _iso puredatetime; model_fields introspection; gatedprofessionalharness; tmptracking/report/DB/binding/keyauthority; ephemeralloopback/ownchildprobes, no fixed/foreignprocess action. Alllive/operational/auth declarations absent inchild.

InstalledMLflowfirstimport callsset_telemetry_client, telemetrycouldwriteAPPDATA/mlflow/telemetry.json/startHTTPbeforePYTEST_CURRENT_TEST detection. Supported MLFLOW_DISABLE_TELEMETRY=true +unset _MLFLOW_TESTING_TELEMETRY preventsconstructorbeforeinstallation-ID/cache/daemon; parentmsgcbb618ac1e0b explicitlyadmitsprocess-localonlyforwardedchildren,no SDKsource/plugin/QA/globalchange. OwnfreshFB t6-full-backend-admission-20261012 withoffline/notifier/audit/fund,temp/cache,COREabsolute,live/authabsent; no unsafeoldrunner. Concretebounded import/fixtureevidence admitscollection, fullsuiteonlyaftercleanexit/custody; no counts/PASS untilobserved. T6unchecked6/7/no commit.

T6controlledcollection: existingverifier ranonlyfreshparentrunner collect. Actualpytestexit0,10152/10166testscollected(14deselected)36.96s;runner54.239s,13/13custodytrue/taskunchanged/headf81/indexempty/no npm logs. Sevenwarnings(oneStarlette,sixconstructorCollectionWarnings)retained;quietoutputdoesnotexplicitlyshowpluginload. Rawsummaryauthority forselected/total, simplecountparseronlydeselected; no inflatedcoverage/subsetsum. Fullsuitependingconditionaladmission; no fullPASS/checkoff/commit/native/live/globalnetworkclaim.

## T6 backend exit and containment incident — FAILED, no closure

Controlledcollection exit0:10152/10166selected/discovered,14live-marker deselected,36.96s/54.239srunner,13custodytrue. Actualfullpytest EXACTonce withparentadmittedbuiltinJUnit addition(msg2658e3857266):exit1,5failed10146passed1skipped14deselected1635warnings2932.03s(48m52)/runner2970.66s. Full-result afterPopen.wait is exit evidence; relaytimed_out30minwasobserverincident, nativeparentrunnercontinuedroot-directed5minheartbeatsuntilchildexit. No replay/cleanup/repair/native/global/config/permission/publishing/commit.

Five failures: two isolatedresearch/maintenance siblinglaunchers at test_research_session_boundary.py:143 refuselinkedworktree.gitfilebecause scripts/session_boundary.py:61-63 requiresdirectory; three test_tracking.py TestRepoRootAnchoring:258/270/298 expectorphan/rootlessbutin-repoownedbasetemp ancestryfindsvalidactualRepo. Allsixrelatedlauncher/trackingtest/source canonicalHEADobjectsequalfeaturebaseccf; staticpreexistingworktree incompatibility+containmentgeometry, no SPPcodecausalityestablished/no comparativebaserun. Exactoneskip: role_snapshots::test_the_dossier_and_the_narrative_answer_from_the_same_retained_extensions at1033, PROOFunsetpublisher deliberatelynotlaunched; notfrontendsevenCOREskips.

Real containment FAILURE: beforebackend/var=None, after28newfiles (index1,librarysources2,missionreportbundle11,librarycandidatebundle14), no recordedoverwrites/deletions. Defaultsescapedownedt6temp despiteearlierpartialscoutclaim; production_path_integration.py:4961/5033 missionreal-launcher test and:5081/5389 unattended-library real-dispatch test identifyfixedsyntheticIDs/sources. Artifact currentlstatonly,size/ctime_ns/mtime_ns andcapturedafterSHA retained inincident-evidence.json; no operationalDB/artifactcontents/livePID/APPDATAread afterfreeze. All28remainuntouched. Metadata is not fullmachineaudit.

11/13rawcustodytrue:source/tracked/canonicalguide/main/oldE/head/index/branch/maininventory/binding/mlflowAPPDATAstable,taskunchangedduringsuite. root_resources=false genuine28files; foreign=false RAW31GitC-quotednonASCII OWNEDbasetempentries misclassifiedbyunmodifiedlexicalprefixfilter, no actualunownedforeignentryindelta. Originalresultsnotrewritten. FailedcombinedinventorylstatWinError123quote retained,norepair/replay; passiveexistingmanifest/XML/source-objectprojection thenASCIIartifactlstatprovidedexactscope. Pre-JUnit ASTleadingindentfailurearchived/correctedONCE beforefull, nottestRED. InstalledMLflow constructoroptoutheldAPPDATAhashunchanged; no npm logs, notglobalnetworkaudit; priornotifierdispatchstillfailed.

Report: [.optimization-profile-spp-test/t6-backend-verification-report.md](../../.optimization-profile-spp-test/t6-backend-verification-report.md); exactexpandedargv/env/log/JUnit/beforeafter/incident-evidence under t6-full-backend-admission-20261012. NextONLYparent incidentreview/disposition and separate output/fixturegeometry/launcher admission; no automatedcleanup/rerun/codefix/checkoff/commit. Existing originaldocproof217lines remainsfrozen. T6unchecked6/7.

## T6 bounded recovery admission — no closure

Usersi conveyedbyfreshtaskd37945c580ce/ctx953176d52960: fix ONLYlinked-worktreeGitlockresolution and syntheticfixture output/rootless isolation. SamePi solewriter; docs217lines and28unadmittedBackendvar files preserved, priorfailedscopeforeverfailed. No commits/fullsuite; focusedselfchecks+separateindependentreadonlyreview required. Rootauthsave throughregisteredprojectcontext succeeded, no inventedparentruntimeidentity.

Recovery substeps before source edits: R1 decidecommon/per-worktree lockpolicy fromexistingboundary/tests thenminimallyresolvevalidGitmetadata failclosed+regressions/concurrency; R2 explicitlycontain mission/library report/source sinks usingtestconfiguration withoutengine/globalmonkeypatchbypass; R3 isolate3orphantrackingfixtures in fresh admitted externalTemp/rtb-spp-t6-recovery-20261012 withexactownership checks; R4 newNUL-delimitedGitpath harness/snapshots and focusedmodule/JUnit/Ruff/diffchecks; R5 independent scopedread-onlyreviewthenreportparent,no checkoff/commit. CurrentScoutfoundREALpolicyuncertainty(commonlock versusper-worktree notdocumented) andreport/materializationinjectioncallsitesneedpinningbeforeexecution. No edits/runsuntilresolved, no leakingRED; oneboundedharnesscorrectiononly.

RecoverycheckpointBLOCKEDbeforecode: genuinecommon-versus-per-worktree safetychoice pendingcoordinatorquestionmsg602967c8dd0b. Shared-common lockrecommended; samequestionresumedtwiceafterinitial10minwait (30mintotal), no duplicateasks/no permissioninferredfromtimeout. Escalationmsg3bdec7a87ff0 senttoRun. Report/libraryconstructorinjectabilitystillunmapped, so no focusedtests/RED/newexternaltemp/rootoutputs/sourceedits/cleanup/fullsuite/commit. Registeredauthorizationmem11575 succeeds; Source/doc/28artifact/oldevidence remainuntouchedbythisdispatch. Nextparentrepliesexactpolicyand re-engagesboundedwriter; T6unchecked6/7.

## Bounded recovery and final verification checkpoint (historical pre-closure)

Lossless full pre-final task/history archived at `.optimization-profile-spp-test/t6-final-20261012/task-pre-final-history.md` (49159bytes); seven normative tasks/D1-D6/matrix above retained. Recoverytaske2dad/ctxd66 completedverifiedonly4files214lines:70pass+57pass3deselect/finalRuffwhitespace0/standingScoutordinaryPASS. Root28/doc/source hashes stable, no featurecommit/T6closure. Reports t6-recovery-approved-report.md and t6-recovery-independent-review.md retainR0/R1setupfails/R2teardownerrors/initialRuff/unknownrecursiveobserver/parentadmittedshortretainedGitfixtures. New taske723b40e6732/ctxc8485aac01db admitsONEfrozen-sourcefullbackend run atHEADf81/indexempty; source/doc/noengine/global/RDD/commit/publish changes forbidden. Newt6-final-* ownrunner/cache/basetemp/JUnit/NULboundedcustody, existingrootless/shortGitownparentsverifiedbeforelaunch, COREonly+fixturetempcontrols/MLFlowoptout/npmoffline beforechildren. Foregroundtimeout>=7200/pidargvstart/waitactualexit/currentrunHB5min; failurefreezesno sourcefix/replay. T6unchecked6/7 pendingparentfinaldocstatus/commit; fullmatrixexecutionfinishedexit0; parentclosurepending.

### Final full backend outcome (historical before local closure)

Taske723/ctxc848 EXACTONE freshfrozen-sourcematrixexit0:10156pass1skip14deselected1635warnings3083.38s pytest/3111.41wrapper; PID323488actualPopenwait,10currentrunHBinownlog. Skip APIretainedextensions publisher1033 PROOFunset/COREonly; default14live deselections unchanged. Tenboundedcustodycomparisonstrue/all28SHA-size-mtime/pathset/fourSource+threeDocs/trackedDiff/HEADf81/indexempty/incidentblockedreportseals stable; NULfullmanifestprojectionforeignOutsideOwn0/removals0. No source/doc/commit/fix/replay/oldcleanup/operational/RDDchanges; original10146pass5fail+28incident/notifierfailure/unknownobserver remainfailed/unknown. New t6-final-backend-report.md linksseparateactualexit/JUnit/argv/env/evidence; largecappedJSONread error projectedfromfullfile, no rewrite. Finaltask/#9182exact within50k,normativeD1-D6/sevenmatrixpreservedlosslessoldhistory. T6unchecked6/7 untilparentdocstatus/localcommitclosure.

## Local closure work units

Fresh task74ad/ctx9594 closes verified units only; before.json proves f81/indexempty/fourfrozenSHA/all28/seals and hooks.json zero activehooks (ordinary policies retained). Passive status/docs have no meaningful RED; reuse actual fullpytest10156pass1skip14dsel and T5softwareproof, one fresh28link/6symbol/rawCLAUDEextension/A1-only/normative matrix structural check beforecommits. Recovery unit exact4sources+task, semantic214lines; docs unit guide+CLAUDE+A1+task. Rollback boundary: recovery excludes engines/gates/profiles/SPP semantics; doc unit affects only guide/insertion/A1/tracker, grants no operations. Actual SHAs/results recorded after observed commits; optional tracker-only checkpoint SHA goes in closure report to avoid recursion. No cleanup/rollback performed. State: fresh structural-utf8 exit0/28links6symbols/rawCLAUDEextension/A1-only/normative matrix/source4+28stable and scopedwhitespace0 observed; recovery edae6319307ce3e74051ff7540fbed8bfe38c72b and docs ebdcb9ff496d8eb13406bc5d869c873b82d6ee7f observed with canonical/raw custody; T6 checked7/7.

Closure structural firstattempt exit1 beforelinks/symbol/whitespace: ownharness Path.read_text defaultWindowscp1252 failedreadingUTF8task atbyte0x9d15006. Frozen4source/28snapshot reachedstable,no staging/commit/source/docmutation. Failedstructural-* records+initialharness retained; deterministicownedharness encoding-only correction uses explicitUTF8 and fresh structural-utf8 phase, not suite replay/oldproof rewrite or sourcecorrection.

Recovery commit outcome: edae6319307ce3e74051ff7540fbed8bfe38c72b fromf81, exact4frozenSource+task,214source+83tracker297authored lines(219add78del). Scoped/cachedwhitespace0/exactstagedcommittedpaths/canonicalblob match/raw4SHA and3doc bytes/all28/seals preserved/indexempty observed. Existingcommandverifier isread-only andrefusedcommitwith0commands; soleparentPi performedordinaryuser-authorizedGittransaction, no additionalwriter/hookbypass. Docs unit retains guide211ish+11CLAUDE+A1-only/appropriate task; prior fullmatrix/test evidence reused, no fullsuite/semanticreview/sourcefix.

### Observed final local closure

Recovery edae6319307ce3e74051ff7540fbed8bfe38c72b exact4frozenSource+task297lines; docs ebdcb9ff496d8eb13406bc5d869c873b82d6ee7f exactguide210lines/CLAUDE11insert/A1-only2lines+task8=231authored, parentlink followsrecovery. Bothcommitexit0/exactstagedcommittedpaths/blobidentity/raw4code+3docs+task/28artifactsSHA-size-mtime-pathset/oldincidentblockedseals/indexempty observed; scopedgitdiff--check andcached--check0, no hooksbypass/attribution. Freshstructural-utf8 PASS28links6symbols/rawCLSonly/A1-only/normative designmatrix equal; initialcp1252failure remainsfailed, harness-onlyUTF8correction notbehavior/sourcechange. Backendactualfull10156pass1skip14dsel1635warn/T5frontend1154pass7COREskips/backend312/browser6+51PNG reused, no suite/build/browser/native review replay. Scoped syntheticproofnotoperations/globalLLMaudit. T6checkedONLYafterpositiveproof+bothcommits; finaltask-onlycheckpointrecords theseSHAs, its ownSHAin t6-closure-report.md toavoidrecursion. Rollback boundary recovery4test/launcher+tracker, no engines/gates; docs guide/insertion/A1/tracker, no runtime; checkpointtracker-only. No rollback/cleanupperformed, all28/foreigns/oldtemp/evidence preserved. Parentfinalreadbackpending, no push/PR/merge/publication/live/runtimemission.