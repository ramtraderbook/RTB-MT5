# Optimization profiles and empirical SPP evidence

**Repository locator:** `odd/tasks/optimization-profile-spp.md`
**Authoritative worktree:** `C:/Users/Administrator/orca/workspaces/RTB-MT5/optimization-profile-spp`, branch `feat/optimization-profile-spp`. The preserved original untracked main copy is historical input, not the current checkpoint; resume from this worktree and exact #9182.
**Updated:** 2026-10-11 (T2 verified local delivery). **Status:** T0/T1/T2 independently verified and locally committed, **3 of 7 tasks complete**; T3-T6 pending.
**Engram mirror:** exact observation **#9182**, topic `odd/optimization-profile-spp/tasks` (full document).

## Outcome, authority and boundaries

Deliver deterministic capped optimization, percent ranges, empirical SPP and peak descriptions in existing Reports. Reuse engine/outcomes; SPP is analysis, not extra backtests. Preserve promotion, shortlist, safety and gates.

Accepted #9168/A1, #9202/P2 and #9213: maximum **1000 distinct variants**, configurable downward; full valid Cartesian space within cap, reproducible distinct selection above it; retain **all declared relevant axes**, including seven-plus, without a hard six-axis ceiling, count-only overflow stop or adaptive profit-guided sampling. **No runtime LLM decisions.** AI codes approved human strategy instructions, not runtime axes/ranges/samples/metrics/verdicts/continuation. AI implementing this feature is not runtime AI.

**Current authority:** the user authorized T0-T6 local implementation and isolated tests, an isolated worktree on `feat/optimization-profile-spp`, feature-branch-chain local Conventional work-unit commits, Pi sole writer and Codex supervisor/verifier. This replaces historical plan-only authority, not operational exclusions. No push/PR/merge, runtime LLM calls/decisions, MT5/Model4/OOS, operational databases, campaigns/jobs, benchmarks, remote work or unrelated cleanup/refactors.

**Current dispatch:** Close independently verified frozen T2 locally under task_36216c97117e/ctx_8deeffeafc2c, same Pi sole writer/session and isolated root/branch. Only task/t2-closure-* and read-only t3-scope-map.md edits; exact2 source/test hashes must not change. Stage only2 frozen Python paths+task, then minimal task-only SHA checkpoint. No T3 implementation/native RDD/operations/publishing.

Exclude P1 expanded joint robustness, Monte Carlo enhancements, A2 full initial/selected/OOS snapshots, rich snapshots for every point, live edge-loss control and other phase guides. Preserve unrelated work and active campaigns. T6's `docs/SENSITIVITY-ANALYSIS.md` and short `CLAUDE.md` link remain future artifacts.

**Verdict:** design closed; T0/T1/T2 independently verified and locally committed; T3-T6 unimplemented. No real-market measurements or measured optima. No remaining scoped product choice identified; local delivery ownership/chain are selected; exact dispatch scope and separate runtime permission remain gates. Global LLM freedom is **unverified**.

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

- [ ] **T3 - Descriptive neighbourhood and isolated-peak diagnostics** (180-300).
  Implement D5 atop T2; prove peaks/ties/sparse/constant/boundary states and identical-input promotion/gate invariance. Rollback descriptions only.

- [ ] **T4 - Versioned authenticated profile evidence** (250-400).
  Integrate D6/D3 into existing report emission/API; prove tamper refusal, old/new resume, optional versions, scalar availability and GET non-mutation. Rollback emission/exposure, preserve evidence.

- [ ] **T5 - Professional per-strategy Reports integration** (250-450).
  Implement D6 in existing renderer/Reports; prove hierarchy/legend, all axes, huge counts, sparse/legacy availability, visual/accessibility states. Rollback additive UI, retain navigation.

- [ ] **T6 - Sensitivity phase guide and agent entry point** (120-220 docs).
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

**Next:** Coordinator reads t2-closure-report.md/t3-scope-map.md and admits a fresh bounded T3 dispatch before implementation. T2 verified source commit/custody observed; no T3 source, deployment/operational/publishing authority.

## Historical checkpoint index (lossless local archive)

Exact pre-closure full task48377 characters/48389 UTF-8 bytes: `.optimization-profile-spp-test/t1-closure-task-history.md`. All original setup/admission/T0 details, failures, recovery, commands/counts, lifecycle IDs and rollback survive unchanged there; this index replaces duplicate narrative, not normative rules or evidence.

| Historical section | Retained checkpoint and evidence |
| --- | --- |
| Isolated environment | Same Pi/session; isolated feat branch from ccf53428, offline locked CPython3.14.4/uv0.12.17 and editable/resources, main untouched; setup-report/import-binding and exact archive. |
| T0 scope admission | Shared post-SHA staged_reconstruction explicitly approved after blocked/timed-out ask, no silent authority; path/IDs/justification/no-write state in archive/t0-blocked-report. |
| Key learnings | Separate opt-ins/frozen identities; variants versus launches/coverage/information; scoped spies not global no-AI. |
| Verified T0 | Source8497b951ba772cfb09cf671af30607085668cf4c, checkpointd3ebb27895e9281a17edfd0089c53d2408f69d3d; independent333 tests, parent50,14-source raw/blob custody,1110 Python lines,43 original resume tests preserved, resolved truncation/fixtures; complete archive and t0-self-verification/verify-t0/t0-closure reports. RDD off/unmanaged, no operations/publishing. |

## T1 admitted implementation checkpoint

- Full starting task/#9182 matched44568 characters; worktree at admitted d3ebb27895e9281a17edfd0089c53d2408f69d3d/feat/optimization-profile-spp, tracked/index clean. Skills loaded, skill_resolution: paths-injected; TDD explicitly off, tests after implementation, no fabricated RED. T1 remains unchecked.
- Resolved engineering contract: retain unchanged caller-declared eligibility/baseline/strategy-revision/config; derive and freeze a separate typed native selected-current OAT anchor/provenance. Native point/window/config authentication and deterministic gate regeneration remain authority; no T0 baseline weakening, caller-stale/foreign anchor, config repin, new receipt or new verdict. Preflight covers every reachable selected anchor without dispatch.
- Exact production scope: optimization/{profile_config.py,profile_plan.py,profile_domains.py}; sensitivity/{grid.py,profile_config.py,profile_plan.py}; pipeline_config.py; api/models.py; orchestrator/{preflight.py,driver.py,bootstrap.py}. Exact test scope: new test_optimization_profile_domains.py/test_sensitivity_profile_plan.py plus existing test_optimization_profile_plan.py/test_pipeline_config.py/test_staged_optimization_resume.py/test_sensitivity_runner.py/test_sensitivity_gate.py/test_orchestrator_bootstrap.py. Native engine/gate/promotion/legacy dataclass/storage/UI/report surfaces excluded; extra surface requires coordinator approval before edit.
- Routine loop/check/footprint details go to `.optimization-profile-spp-test/t1-self-verification-report.md`; full backend/frontend/browser/live checks deferred, not claimed. Rollback only owned T1 percentage construction/admission/tests, retaining T0 and readers for any persisted identity. No real persisted identities or rollback operation authorized.

## T1 observed self-verification checkpoint

- Implemented only the admitted11 production/eight test paths. Shared exact percent domains and separate frozen percentage-OAT plan retain declared eligibility/baseline/revision/config while driver reads native candidate/current selected params/pin/campaign-window. No repin, new authority receipt, gate/engine/promotion/legacy dataclass or excluded-surface edit.
- Final exact matrices: compatibility300 passed (53.27s), percentage domains/planner119 passed (1.96s), native sensitivity/bootstrap150 passed (32.62s), total569; all exit0, zero reported skipped. Exact19-path Ruff and tracked/new-file whitespace checks pass; fresh -I/-B API import remains tester-free. Resolved fixture/lint/EOF loop failures are recorded honestly in the durable report.
- Absolute T0 goldens and schema2/3 fake checkpoint resumes pass;254 historical test/helper function ASTs preserved, including43 original resume tests. Joint/OAT/native-shaped stage counts remain separate; over-cap51 refuses every fake dispatch with all requested axes/unexecuted coverage. Scoped external-call spies remain zero, not global no-AI/live/profitability proof.
- Final footprint: production +385/-19 (404 diff lines), tests +744/-0, total1148 authored Python diff lines. Above advisory workload; no test minification, semantic split, scope/PR waiver. Review pure domains/plans, admission adapters, then native-shaped fixtures/resume.
- Source/tests frozen for Codex against `.optimization-profile-spp-test/t1-final-audit.json`19 raw SHA256s; detailed commands/eight acceptance groups/risks/rollback in `.optimization-profile-spp-test/t1-self-verification-report.md`. HEAD stays d3ebb27895e9281a17edfd0089c53d2408f69d3d, index empty; original main unchanged. T1 unchecked/in progress until independent verification, parent check and separately authorized commit; T2-T6 pending,1/7 complete. No commit, operational/runtime/remote/settings/dependency/RDD/publishing action.

## T1 independent verification / closure admission

- Independent verify-t1/report.md: required300/119/150 exit0 (52.95/1.88/32.51s),66 probes exit0 (4.60s), independent raw/AST/legacy/import checks, no code blocker. Parent repeated exact four-file119 exit0 at17:15 per dispatch. Metadata-only closure needs hash/whitespace custody, not full-suite repeat.
- Actual production +385/-19, tests +744/-0, total1148 Python lines, new OAT test323 lines. Low stale self-report746/1150/325 corrected only to744/1148/323; exact prior self-report in t1-closure-self-report-before.md, verifier discrepancy preserved.
- T1 remains unchecked until commit/outcome/custody observed. Frozen19 hashes=t1-final-audit.json; closure commands/commits/rollback in t1-closure-report.md. RDD disabled/unmanaged/high-unassessable ordinary independent checking; no native lifecycle/toggle. T2 scope map is not admission/product reopening.

## T1 observed local delivery checkpoint

- Source commit `e2563ddb13ee2e79dc8207c9f0849306e9621862` (feat(optimization): add opt-in percentage domains and native OAT): exactly19 frozen Python paths plus task,20 files +1165/-67 including tracking consolidation; Python-only +1129/-19=1148. All modes100644; cached scope/whitespace/blob checks exit0.
- Post-source raw19 SHA256s and all committed canonical blobs equal independent frozen audit; index empty, main branch/base/tracked/index/untracked inventory unchanged; no hook mutation/failure. Actual explicit core.hooksPath is the standard shared hooks directory, inactive *.sample only; no hook/settings override.
- T1 checked only after independent569+66/parent119, authorized source commit and custody were observed; T0/T1 complete,2/7. Minimal docs checkpoint records source SHA, avoiding self-SHA recursion; its own identity/counts live in t1-closure-report.md. T2-T6 pending; t2-scope-map.md is read-only, not implementation/admission.
- Full task/#9182 readback exact after consolidation; historical archives preserve all removed duplicate text and self-report discrepancy. No full-suite repeat because source/test bytes unchanged; no native RDD authority or operations/publishing. Rollback exact T1 percentage unit only, preserving T0/legacy/data/readers/unrelated work; no rollback executed.

## T2 admission checkpoint

- Starting full task/#9182 exact39544 characters; HEAD2def276d28350b89c1eda49b7930c2a3d3b8e1fd, tracked/index clean, T0/T1 complete2/7. T2 remains unchecked/in progress; skills paths-injected, delegated writer route (coordinator dispatch to same Pi), no subordinate source writer.
- Only pure additive D4 summaries/accounting plus new tests; already-admitted native data is upstream precondition, not a boolean/content-digest authority grant. Missing provenance/A/C/P remain unknown/unavailable. No existing producer/config/gate/promotion/identity change; T4 binding deferred.
- Forecast advisory250-400: implementation/accounting/validation and adequate tests likely ~500-650 authored lines, explicit workload risk, exact two-source surfaces retained; no test omission, minification/cosmetic split or PR waiver. Native labels/ID membership are structural checks, not end-to-end authentication. No product choice reopened.
- New admitted test command supplements unchanged T2-T3 matrix: `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_reporting_profile_evidence.py`; exact verification/footprint/failures and rollback go to t2-self-verification-report.md. Only new module/tests removable; existing measurements/readers/bytes preserved. No commit/T3 source in this dispatch.

## T2 observed self-verification checkpoint

- Only new reporting/profile_evidence.py/test_reporting_profile_evidence.py implemented;353+378=731 authored Python additions/-0 (above250-400 advisory and500-650 forecast, no omissions/minification/cosmetic split or PR waiver). Existing engines/gates/promotion/legacy output/types/fingerprints/resume/producer/UI untouched. Upstream authentication remains mandatory/T4 pending; structural IDs/population keys never grant authority.
- Final unchanged four-file T2-T3 matrix286 passed in16.72s,1 pre-existing Starlette deprecation warning; new tests68 passed in1.38s; both exit0,0 failures/0 reported skips. Exact-path Ruff0/whitespace0; new-file no-index checks exit1 only added-file differences/stock LF->CRLF notices, no whitespace diagnostics. Initial11 E501 findings fixed before freeze; first44 tests passed, no fabricated RED. Read-only beyond-end offset corrected, no source impact.
- Manual type7/CDF/MAD/population math, empty/singleton, overflow per affected scalar, tiny variance/finite SD, per-ID reason precedence/partition, unknown legacy null/counts/units/axes, foreign/malformed IDs/populations, retries unweighted and finite JSON verified. Scoped fail-on-call socket/process/SQLite/open/provider-import spies zero, stdlib import roots; not global no-AI/live/native authentication proof.
- Additional synthetic7-axis5-level N78125/P500/A499/C250 and N78125/P1000/A999/C500 retain every axis/level, per-axis hit sumsP/C, sampled/partial; giant N10**400/P1/A0/C0 coverage exact strings. These are bound structural fixtures, not sampler balance/receipt/producer/execution proof. T3 adjacency/T4 authentication/emission/T5 UI/T6 guide excluded.
- Final source/test rawSHA75773c2ec42f89488bbddc3f7903e7ecbe76e0845b9e8562bb75131f693ee8ea /62d0bad8c29aa03a0ce99fdbaf4d8bcd1eaced253df933df9ea29c9bb6c7dbf7; t2-frozen-sha256.json frozen before final checks, no source/test edits since. All1603 pre-existing tracked file bytes except owned task match custody; main ccf53428/main/tracked/index/untracked inventory unchanged, index empty, HEAD2def276d unchanged.
- Exact commands/logs/seams/footprint/unknowns/rollback: .optimization-profile-spp-test/t2-self-verification-report.md plus t2-additional-probes.json and t2-custody-before.json. T2 unchecked/in progress pending independent coordinator verification and later authorized commit,2/7 complete; no commit/operational/remote/settings/dependency/native RDD action. Full backend/frontend/browser/live checks intentionally deferred. Rollback only additive T2 module/tests/checkpoint, preserve prior measurements/identities/readers/evidence/main; no rollback executed.

## T2 independent verification / closure admission

- Independent verify-t2/report.md:286 compatibility tests(15.04s),68 new tests(1.41s),285 independent assertions pass exit0, scoped external calls0; no blockers. Parent exact new-test68 exit0/1.33s per closure dispatch. Source353/test378=731 Python lines, unchanged hashes/blobs; above advisory, no scope/PR waiver.
- Independent actual tracked enumeration1604=1603 protected+task; custody tracked_count1605 includes trailing empty NUL entry, not an extra file/code bug. DEFERRED_WORK historical all-pending wording remains informational and deferred to T6; no edit admitted.
- Authorized closure source/tests+task work-unit, then task-only source-SHA checkpoint; T2 remains unchecked until source commit/custody observed. Structural/hash/whitespace only for identical reviewed bytes; no redundant suite repeat, source/test changes or T3 writes. RDD disabled/unmanaged; synthetic evidence not native authentication/T4/global no-AI/live proof. Details/commits/rollback in t2-closure-report.md.

## T2 observed local delivery checkpoint

- Sourceff41e3f7cb9c7d0b88e6f33ca097a34ceb7543a9 (`feat(reporting): add empirical profile statistics and sample accounting`), parent2def276d28350b89c1eda49b7930c2a3d3b8e1fd: exactly2 frozen Python+task,3files+758/-5; Python353+378=731 additions/-0. Independent286+68/285 assertions and parent68 accepted before commit; no redundant suite repeat for identical bytes.
- Raw2SHA/canonical blobs/index modes100644 verified before/staged/aftercommit;1603 protected prior files, original main inventory and historical evidence/archives unchanged. Standard shared hook directory has inactive samples only; no hooks/settings override. Index/tracked clean after source commit. Stock LF->CRLF notices no drift.
- T2 checked only after observed verified source commit/custody,3/7 complete. Minimal task-only checkpoint records this sourceSHA; its own SHA/counts go to t2-closure-report.md to avoid recursion. D1-D6/matrix unchanged, full mirror exact/below50000UTF8bytes. RDDdisabled/unmanaged; scoped synthetic checks not native/T4/global no-AI/live proof.
- Read-only T3 map proposes minimal new pure module/tests, requiring fresh path admission before source writes. T3-T6/full/backend/frontend/browser/live remain pending, DEFERRED_WORK narrative reconciliation deferredT6. Rollback only additive T2 statistics/tests/checkpoint, preserve prior identities/measurements/readers/evidence/main; no rollback, push/PR/merge/operations executed.