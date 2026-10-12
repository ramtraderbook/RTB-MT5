# Optimization profiles and empirical SPP evidence

**Repository locator:** `odd/tasks/optimization-profile-spp.md`
**Authoritative worktree:** `C:/Users/Administrator/orca/workspaces/RTB-MT5/optimization-profile-spp`, branch `feat/optimization-profile-spp`. The preserved original untracked main copy is historical input, not the current checkpoint; resume from this worktree and exact #9182.
**Updated:** 2026-10-12 (verified T5 local closure). **Status:** T0-T5 verified and locally committed, **6 of 7 tasks complete**; T6 pending.
**Engram mirror:** exact observation **#9182**, topic `odd/optimization-profile-spp/tasks` (full document).

## Outcome, authority and boundaries

Deliver deterministic capped optimization, percent ranges, empirical SPP and peak descriptions in existing Reports. Reuse engine/outcomes; SPP is analysis, not extra backtests. Preserve promotion, shortlist, safety and gates.

Accepted #9168/A1, #9202/P2 and #9213: maximum **1000 distinct variants**, configurable downward; full valid Cartesian space within cap, reproducible distinct selection above it; retain **all declared relevant axes**, including seven-plus, without a hard six-axis ceiling, count-only overflow stop or adaptive profit-guided sampling. **No runtime LLM decisions.** AI codes approved human strategy instructions, not runtime axes/ranges/samples/metrics/verdicts/continuation. AI implementing this feature is not runtime AI.

**Current authority:** the user authorized T0-T6 local implementation and isolated tests, an isolated worktree on `feat/optimization-profile-spp`, feature-branch-chain local Conventional work-unit commits, Pi sole writer and Codex supervisor/verifier. This replaces historical plan-only authority, not operational exclusions. No push/PR/merge, runtime LLM calls/decisions, MT5/Model4/OOS, operational databases, campaigns/jobs, benchmarks, remote work or unrelated cleanup/refactors.

**Current dispatch:** task_2e8b4e8e94d1/ctx_923f6b6176bb: user-authorized process-local offline rerun of immutable 15-path/670-line T5, conditional local Conventional closure only after all checks/custody pass, then read-only T6 map. Previous independent source review found no defect but dispatch partial/failed from unauthorized npm notifier GET; preserve incident, not blanket PASS. Fresh Codex sandbox startup failure stays untouched. RDD/TDD off; no source correction, global config, permissions, operations, publishing, T6 docs/full backend. Previous exact task archived losslessly in t5-closure-task-before.md.

Exclude P1 expanded joint robustness, Monte Carlo enhancements, A2 full initial/selected/OOS snapshots, rich snapshots for every point, live edge-loss control and other phase guides. Preserve unrelated work and active campaigns. T6's `docs/SENSITIVITY-ANALYSIS.md` and short `CLAUDE.md` link remain future artifacts.

**Verdict:** design closed; T0-T5 locally closed. T5 independent source review found no defect but its notifier dispatch remains partial/failed; user-authorized controlled offline rerun passed with unchanged frozen source. T6 unimplemented. No real-market measurements or measured optima. No remaining scoped product choice identified; local delivery ownership/chain are selected; exact dispatch scope and separate runtime permission remain gates. Global LLM freedom is **unverified**.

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

## T5 admission checkpoint

- Exact full starting task/#9182 reconciled48489chars48509bytes; HEADd7f377eb/feat index/tracked clean, same Pi delegated writer/no subordinate sourcewriter. Fourinjectedskillspaths-injected, readonlyscout mapped detailedpayload/renderer/test/cache/lifecycle seams; source forecast650-950 versus250-450 advisory admitted, noomittedtests/minification/cosmeticsplit/PRwaiver.
- Only exact15paths in t5-scope-map.md plus task/evidence and frontend/node_modules admitted. Sharedprofile evidence helper/CSS conditionally embedded grid/sensitivity, existingSpanishUIcopy, KPIs/surfaces/fulltable/Reportsnavigation retained; T0-T4/nativegates/storage/config/results/legacy/resume unchanged. Input/OAT integrity never completion/nativeauthority; allgiantcountsdecimalstrings/nulls/reasons/window/stage/units retained; no statsrecompute/fetch/AI/decisioncontrols.
- Offlineowncachecopy fromlocalcontent, npmci--offline--ignore-scripts--no-audit--no-fund only; lock has just optionalDarwin fsevents lifecycle scripts, noWindowsinstall script identified. No network/download/browserinstall/global/mainnode_modulesreuse/lockconfigchange. Missingcache stops; any lifecycle/outputscopegap requires narrowamendment. Build/Vitest/TS/cache outputs confined own t5 evidence oradmittednode_modules; fixture-ownedloopback5193 onlyiffree, neverreuse/kill operationalserver/API.
- T5 remainsunchecked5/7 pending checks/independentverification/localclosure; noT5commit/stage/T6/fullbackend/live/MT5/Model4/OOS/DB/campaign/job/benchmark/provider/remote/publishing. Trackinitialfailures honestly; preserve raw/canonical/AST/oldtest/main/evidence custody andfreeze finalsource beforechecks. Rollbackonlyadditivepanel/helper/embedding/copy/tests/tracker, keepT4persistedpayloads/navigation/nativeidentities.

## T5 partial checkpoint — verification blocked

- Offline npmci--offline--ignore-scripts--no-audit--no-fund exit0:127packages, owncachecopy1603files/742261757bytes fromsharedlocalcache read-only, ownTEMP/TMP/logs; two lockinstallscript flags optionalDarwinfsevents only. No Windowslifecycle/network/browserinstall/lock/config/global/mainnode_moduleschanges.
- Sharedrenderer/CSS/conditionalassets/copypanelhosts/pagecalls plusunit/backend/e2efixtures written, notselfverified. Initial verifier stopped beforeALLchecks: defaultVitestglobalSetup provisions unrelatedU4Bforeigncapture/producer. Readonlyincidentmap: COREalone documentedchildlessoffline returns1194-1199, but7existingheavylabels skip capture.pages/narrative_blocks/lifecycle_cases; fullsuitecontroltest277-292writesuniqueforeigngate-selftest-* temps. NoCLIglobalSetupoverride ininstalledVitest4.1.11. Parentmsg4ed54fb22d43 requires exactcoverage/outputpermission beforechangedrunner; pendingquestionmsg1a572200980a askedonce/resumedtwice/three600000mstimeouts, no answer/permission/modeapplied.
- Read-onlydiffdetected toolread50KBcap/fullwrite incident dropping originalownedPython tails(copy515/test1732lines). Stopped/escalatedmsg7194ceee; exactHEADrawvariants matchedprewritehash andrebuiltonlyadmittedadditiveblocks, originaltestASTallpreserved/parsepassed:copy51add0del/test25add0del. Truncatedversionsandrepairproof preservedt5-*; noreset/revert/sourcevalidatorweakening. No suite/stage/commit occurred, no deletionremains.
- T5partialunchecked5/7. Functionalunit/full/lint/build/backend/Ruff/browser/axe/screenshots notrun; no UI/browser/globalnoAI/MT5/nativeprovenanceproof. AwaitscopedU4Bisolation/outputdecision orfreshown-test-configadmission, no bypass/foreignwrites. Sourcefixtures stillrequirenormalization/freeze/convergentchecks/independentverification andlocalclosure; T6/fullbackend/operations/publishing pending.

## T5 retry — explicit user option1 isolation amendment

Parent msg_0aa62820e530/msg_bd0fb2313dbe convey explicit user1 for documentedCORE-onlyfixture backend/tests/fixtures/reopen_proof/u4b-reopen-proof-core.json andunique .rtb-oos-visual-check/delivery-commits-01/gate-selftest-*/** +necessaryparentmkdir inisolatedfeatureworktree only. Validateabsoluteresolvedpaths/uniqueownership beforeown-tempteardown, neverdeleteparents/foreignfiles. No realproducer/capturereuse/gateconfig/operationaltraffic/network. Observe/report7oldheavylabelsskips honestly; same15sourcepaths/noT5commit beforeindependentverification; TDD/RDDoff. Originalclosedquestionnotresumed/replied; freshdispatchctx_852cc745109f replacesfailedpriorctx. Fulltask/mirror36992chars37006bytesreconciledbeforewrite.

Independentcommandverifierrawtail/bodyrecheckpassedbeforefurtherwrites: recoveredoriginalcopy79270/test134899bytes exactlymatchinitialcustodyHEADCRLFvariants, originalASTclasses/helpers/tests/COPYunchanged. Initialverifierharnesscomparisonfailed fromnewlineconversion, notsourcechange; correctedRAWcomparisonexit0 andpartialcustodyscriptexit0, protected1598/main1595/oldevidence873/JS+Pythonoriginals/head/indexintact. t5-retry-custody-ctx_852cc745109f-raw-diagnosis.json retainsproof; oldincidenttruncatedfiles/repair retained. Partial535lines notverifiedfreeze; finalchecks/sourcefixes/finalfreeze stillpending. Readonlyscoutreportsnull-display/sourcegeometry-label/copyparity/real-pagepayloadfixturecoverage gaps; fixonlyowned15paths beforefunctionalchecks.

## T5 retry initial ordinary checks and bounded corrections

CORE documentedofflinepreflight resolvesfixture/ownTEMP/npmcache/unique selftestdirsinsidefeature; noproducer. Verifier initiallystoppedonVite .vite/.vite-temp cachesbecauseboundedforwardingomittedalreadyadmitted frontend/node_modules/**; clarifiedexistingauthority, no scopeexpansion/configchange. Initialcommands/logs t5-retry-initial-20261011-182432-303946: frontendgrid+dossierexit0/31passed(actwarnings); shared+sensitivityexit1/34passed1failed(newtestcalledassertCopyIsComplete withoutexpect); prescribed4backendmodulesexit0/312passed/1Starlettedeprecation(defaultlivemarkersretained); scopedRuffexit1/4E501(newcopy3longlines/newtest1line). Noobservedskip/noTDDRED/nativeRDDclaim.

Correctedonlynewassertcall/longlinewrapping(noQAwaiver); productionpeCOPYfixture extraction nowhandlesadjacentparenthesizedstrings andsingle-linevalues, avoiding3handcopied dictionaries. Addedactualgrid5state/OATsensitivityunknown/legacycase paths andbackendgeneratedpersistedenvelope/otherpageparity. Sharedrendererlabelsstate/unknownnestednulls/OATsourcegeometrydistinctfromunknowncompletion, unvisitedindices explicit; retainsalldeclaredaxes evenunknownmarginals, alllegendmarksnoncolor. Syntheticfixture12metrics coherent counts/partial/singleton/allaxes63for3^63 exactN; no native/marketclaim or statisticalrecomputeinproduction. Originalbody/tailproofbeforewrites retained; finalnormalization/freeze/convergentchecks stillpending, noT5staging/commit/checkoff.

## T5 first frozen run — passed, then fixture coherence correction

R1source633authoredlines frozenbeforechecks: frontendgrid/dossier31pass, shared/sens35pass, fullnpm1154pass7CORE-heavy-skips(60files), npm lint/buildexit0(1preexistingsnapshot-renderer-unused-catchwarning; outDirnotemptiednotice), prescribedbackend312pass/1Starlettedeprecation, scopedRuff+tracked/newfilewhitespaceclean. E2E6pass(originalscenario+5states),41screenshots(10profile1440/360), keyboard/details/scopedheaders/exactcounts/allPEaxes/axezero/APIzeroassertions. OwncachedChromium1234marker/executablevalidated/loopback5193freebefore+after; strictnoreuse/no install/producer/APIserver/network. Raw/canonical/ASTsource stableacrossallR1checks,1598protected/1595main/873old/nativeoldtestsunchanged/indexempty. Logs/frozenR1manifest/screenshotinventoryretained; initialloggingwrappercp1252Unicodeerrorafterpassedfirsttest acknowledged(not testfailure), savedresultintact.

Visualreadback widefull+narrowincomplete exposed syntheticfixture inherited4oldgridpoints/x-y whilePE3plannedIDs/allaxes. CorrectedONLYnewsyntheticfixture toalignmeasuredpointtable/axisheaders/headline medians/counts withpersistedshape, retainedknownnet/DD/trade/returnscalars andunknownrichmetrics; addedall63sampledaxesheaders/rowcount assertions. No productionpy/helper change. R1source nowobsolete foraffectedfixtures; archivedt5-frozen-sha256-r1.json/oldscreens/logs retained, allrequiredchecks rerunagainstfreshR2freeze beforeclaimingfinalproof. T5stillunchecked5/7/nostagecommit.

## T5 final self-verification — ready for independent verification, not local closure

FinalR3source670authoredlines/15mappedsourcefiles frozenbeforeallchecks; onlyextraexact-viewport screenshotcall afterR2, allrequiredchecks repeated(not borrowed). Source/raw/canonical/fivePythonAST/originaltest/protected1598/main1595/old873/indexcustody stable before/aftereverycommand, HEADd7f377eb/indexempty, R1/R2logs/builds/screens/frozenmanifests retained. No adoptedformatter/blanketnormalization/newQAwaiver.

| FinalR3 check | Observed result |
| --- | --- |
| frontendnpmtest--report/grid/page.test.js src/components/EvaluationDossier.test.tsx | exit0/31passed/2files |
| frontendnpmtest--report/shared/profile-evidence.test.js report/sensitivity/page.test.js | exit0/35passed/2files |
| frontendnpmtest | exit0/1154passed7skipped/60files; focused66aresubsets, notextraunique |
| frontendnpmlint | exit0/1preexistingunused-catchwarning snapshot-renderer.js:283 |
| frontendnpmbuild-- --outDir <feature>/.optimization-profile-spp-test/t5-build-r3 | exit0/TS+Vite;ownfreshoutDir/notemptiednotice |
| frontendnpmtest:e2e--e2e/results-interpretation.spec.ts--project=chromium | exit0/6passed(originalscenario+5profilestates) |
| rootprescribed4backendmodulespytest(defaultlivemarkerexclusion;owncache/basetemp) | exit0/312passed/1Starlettedeprecation |
| scopedRuff fivechangedPython(owncache) | exit0/allpassed |
| tracked15+task gitdiff--check; fournewfiles no-index--check | trackedexit0; newfilesexit1normaladditions/no whitespaceerrors; CRLFnotices |

Exactly7CORE-heavy-skips remainobserved/unsuppressed: backtest3/final-results3/RoleSnapshot1, omitted capture.pages/narrative_blocks/lifecycle_cases; notrealproducergatecoverage. Reactactwarnings retained. R3oversizedloggingwrapperSyntaxError exit1BEFOREanyexecution/mutation retainedwrapper-attempt.json; splitASCIIwrappers successfullyranchecks, R1Unicodewrappererrorlikewisepreserved. Initialrealtestfailure34pass1fail/4RuffE501, preflightblock/cache-forwarding/custodynewlineharnessfailure/truncationincident andR1fixtureincoherence retained, notfabricatedRED/nativeRDD.

51R3screenshots: original31+profile10fullpage+10exactviewportPNG. IHDRproves5x1440x900+5x360x800; keyboarddetails/visiblefocus/scopedheaders/all63sampledfulltableexactheaders/Crowcounts1or3/hugecounts/axezero/newprofileAPIzero asserted. Fixture-only routing; nooperationalAPI/server/DB/MT5/provider/network/installation. CachedChromium1234validated,5193exclusivefreebefore+after/strictnoreuse/onlyownservercleanup. Widefull+narrowincompleteR2visualreadbackcoherent afterfixturecorrection; pixel-sizeproofR3 recorded, no independentvisualapprovalclaim.

Finalcommand/exits/hash/AST/custody/PNGdimensions evidence: .optimization-profile-spp-test/t5-final-r3-6cba1a41adb14fabb80f247d74d04348/{frozen.json,final-custody.json,png-dimensions.json,wrapper-attempt.json,logs/results}; t5-frozen-sha256.json, t5-playwright-final-r3/, t5-self-verification-report.md anddeliverycustody. Fullpriorblockedreport preservedt5-self-verification-blocked-ctx_cd52d9f1001b.md. Exactcommands/outputpaths/warnings/skipnames/rollback inreport; task/#9182 exactunder50000bytes afterreadback.

Parentmsg_b8a918758105: finalworker_done targetrun:run_1ca7bcaa3b28 explicitcurrenttask/ctx_852cc745109f. No agenttool/command changedmodel/globalsettings; screenconfig-save attributiontohumanorUI/runtime unknown/notguessed, noOS/globalinvestigation. T5selfverifiedONLY: checkboxunchecked5/7/independentverification+localclosure pending, no stagedsource/commit/T6/fullbackend/operations/publishing/nativeRDD. FeatureDocsummaryupdated, normativeD1-D6/tasks/matrixunchanged. RollbackonlyT5helper/CSS/hosts/calls/conditionalembedding/peCOPY/newtests/fixtures/tracker, keepT4payload/auth/nativeidentity/gates/storage/engine/oldcases/navigation/main/evidence; norollbackperformed.

## T5 controlled offline rerun admission

User authorized autonomous continuation after independent notifier incident. Read-only scout mv4fjth6-l-8euc mapped installed npm11.11.0 notifier gate/config precedence: process-local offline=true/update_notifier=false/audit=false/fund=false must precede ANY npm and propagate to children; verify effective values before suites and inspect every new npm log for fetch attempts. Explicit CORE fixture/unique gate-selftest outputs retained, no old unsafe runner replay. New t5-offline-* evidence only; existing command verifier available. Independent verify-t5 report/18probes/79PNGs remain historical source-review evidence, not newly independent rerun proof. Source freeze unchanged, T5 unchecked5/7; conditional stage exactly15+task only after proof, normal hooks. skill_resolution: paths-injected (four requested skills and references loaded). Passive harness/tracker work has no meaningful RED; no fabricated test-first lifecycle.


## T5 controlled offline proof — local source commit pending

Fresh own runner t5-offline-20261012-controlled/runner.py executed by existing command verifier mv4igpny-r-zu55 exit0: effective offline=true/update_notifier=false/audit=false/fund=false before ANY npm, eight new npm logs zero fetch-attempt matches (scoped logs, not global network audit). Grid/dossier31+profile/sensitivity35 subsets; fullfrontend1154passed7documentedCOREskips/60files, prescribedbackend312passed, E2E6passed/51PNG including5x1440x900+5x360x800, lint/build/Ruff/whitespaceclean. All15raw/canonical/fiveAST +protected/main/oldevidence/task/index/foreign custody stable;670source lines unchanged, HEADd7f377eb/indexempty. Fresh widefull/narrowincomplete visual spot-check coherent at actual scrolled positions. Prior independent source review no defect/18probes/79PNG remains partialfailed from notifierGET; no redundant independent-review claim. t5-offline-report.md preserves every skip/warning/incident/proof limitation. Conditional exact15+task normal-hook local commit now admitted; T5 checkbox/status remains pending until observed commit, T6/fullbackend/operations/publishing deferred.

## T5 observed local closure — 6/7

Normal Conventional behavior commit **21402db03e921dbf8ba0a74046512ca67dc6e109** (`feat(reporting): render persisted profile evidence in reports`), parentd7f377ebd528df47681339eca26aa384a8719582. Exactly15frozen source/test paths +task, source668add2del=670authoredlines; fullcommit726add54del includes lossless task-history indexing. Staged/committed canonical blobs and workingraw/fiveAST unchanged;1598protected/1595main/6361prior evidence/maininventory/foreign unchanged, indexempty. No active nonsample hooks found; normal Gitcommit/nohookbypass/noattribution. Independent notifierGET incident remains partialfailed, not erased by clean controlled matrix. T5checkedONLYafterobservedcommit+custody; TDD/RDDoff/unmanaged, no inventednativeapproval.

Task-only SHAcheckpoint follows; its own identity lives in t5-closure-report.md to avoid recursive task rewrite. Full file/#9182 exact under50000UTF8bytes; previous original/repetitivehistory losslessly archivedt5-closure-task-before.md, normativeD1-D6/seventaskbodies/matrix unchanged. Source rollbackboundary exactT5panel/helper/assets/COPY/additivecases/fixtures only, keepT4payload/auth/engines/gates/storage/identities/oldtests/main/evidence; no rollbackperformed. **Next:** read-only T6scope map, no docs/fullbackend/operations/publishing in this dispatch.

## T6 read-only map checkpoint

Mappedt6-scope-map.md: proposednewdocs/SENSITIVITY-ANALYSIS.md +shortCLAUDElink +explicitA1-onlyregistersynchronization; no docwrites/fullbackendcollection/run. Source/scopedtestfacts/limitations/fixtureopt-in-outputpreflight andprovisional25-60minforecast recorded, notpromise/currentcount. T6unchecked; futurewritingadmission required,6/7.