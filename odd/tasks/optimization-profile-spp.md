# Optimization profiles and empirical SPP evidence

**Repository locator:** `odd/tasks/optimization-profile-spp.md`
**Authoritative worktree:** `C:/Users/Administrator/orca/workspaces/RTB-MT5/optimization-profile-spp`, branch `feat/optimization-profile-spp`. The preserved original untracked main copy is historical input, not the current checkpoint; resume from this worktree and exact #9182.
**Updated:** 2026-10-11 (T4 observed local source closure). **Status:** T0-T4 independently verified and locally committed, **5 of 7 tasks complete**; T5-T6 pending.
**Engram mirror:** exact observation **#9182**, topic `odd/optimization-profile-spp/tasks` (full document).

## Outcome, authority and boundaries

Deliver deterministic capped optimization, percent ranges, empirical SPP and peak descriptions in existing Reports. Reuse engine/outcomes; SPP is analysis, not extra backtests. Preserve promotion, shortlist, safety and gates.

Accepted #9168/A1, #9202/P2 and #9213: maximum **1000 distinct variants**, configurable downward; full valid Cartesian space within cap, reproducible distinct selection above it; retain **all declared relevant axes**, including seven-plus, without a hard six-axis ceiling, count-only overflow stop or adaptive profit-guided sampling. **No runtime LLM decisions.** AI codes approved human strategy instructions, not runtime axes/ranges/samples/metrics/verdicts/continuation. AI implementing this feature is not runtime AI.

**Current authority:** the user authorized T0-T6 local implementation and isolated tests, an isolated worktree on `feat/optimization-profile-spp`, feature-branch-chain local Conventional work-unit commits, Pi sole writer and Codex supervisor/verifier. This replaces historical plan-only authority, not operational exclusions. No push/PR/merge, runtime LLM calls/decisions, MT5/Model4/OOS, operational databases, campaigns/jobs, benchmarks, remote work or unrelated cleanup/refactors.

**Current dispatch:** task_382bc4382ba3/ctx_23bc32bafd63 closes independently verified frozen T4 locally from a4c6bdd78be552e0f0faaf3faee8678b41698be3, same Pi sole writer; only exact nine Python+task staging/local work-unit and task-only checkpoint authorized. No source changes/T5 implementation/T6/operations/publishing. T4 source commit/custody observed; T4 complete5/7. T5 map is read-only, exact implementation surfaces require fresh admission.

Exclude P1 expanded joint robustness, Monte Carlo enhancements, A2 full initial/selected/OOS snapshots, rich snapshots for every point, live edge-loss control and other phase guides. Preserve unrelated work and active campaigns. T6's `docs/SENSITIVITY-ANALYSIS.md` and short `CLAUDE.md` link remain future artifacts.

**Verdict:** design closed; T0-T4 independently verified and locally committed; T5-T6 unimplemented. No real-market measurements or measured optima. No remaining scoped product choice identified; local delivery ownership/chain are selected; exact dispatch scope and separate runtime permission remain gates. Global LLM freedom is **unverified**.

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

**Next:** T4 locally closed; coordinator reviews read-only t5-scope-map.md and admits exact T5 paths before implementation. T5/T6/deployment/operational/publishing remain unauthorized by this closure dispatch.

## Historical checkpoint index (lossless local archive)

Exact pre-closure full task48377 characters/48389 UTF-8 bytes: `.optimization-profile-spp-test/t1-closure-task-history.md`. All original setup/admission/T0 details, failures, recovery, commands/counts, lifecycle IDs and rollback survive unchanged there; this index replaces duplicate narrative, not normative rules or evidence.

| Historical section | Retained checkpoint and evidence |
| --- | --- |
| Isolated environment | Same Pi/session; isolated feat branch from ccf53428, offline locked CPython3.14.4/uv0.12.17 and editable/resources, main untouched; setup-report/import-binding and exact archive. |
| T0 scope admission | Shared post-SHA staged_reconstruction explicitly approved after blocked/timed-out ask, no silent authority; path/IDs/justification/no-write state in archive/t0-blocked-report. |
| Key learnings | Separate opt-ins/frozen identities; variants versus launches/coverage/information; scoped spies not global no-AI. |
| Verified T0 | Source8497b951ba772cfb09cf671af30607085668cf4c, checkpointd3ebb27895e9281a17edfd0089c53d2408f69d3d; independent333 tests, parent50,14-source raw/blob custody,1110 Python lines,43 original resume tests preserved, resolved truncation/fixtures; complete archive and t0-self-verification/verify-t0/t0-closure reports. RDD off/unmanaged, no operations/publishing. |

## T1-T2 checkpoint index (lossless history)

Exact full pre-T3-closure task retained in `.optimization-profile-spp-test/t3-closure-task-history.md` (48938 characters/48948 UTF-8 bytes); all original admission/self/independent/closure commands, failures, lifecycle IDs, unique evidence and rollback preserved losslessly. Prior t1-closure archives and all T2 reports remain unchanged; normative D1-D6/tasks/matrix untouched.

- T1: source e2563ddb13ee2e79dc8207c9f0849306e9621862 + task checkpoint2def276d28350b89c1eda49b7930c2a3d3b8e1fd; independent569+66/parent119,1148 Python diff lines, frozen19 paths,254 historical ASTs/43 resume tests intact. Full t1-self-verification/verify-t1/t1-closure reports, original count-correction archive and exact above history retained.
- T2: sourceff41e3f7cb9c7d0b88e6f33ca097a34ceb7543a9 + task checkpoint8de7874917bd627065cd06adcfd9cdc4a7b3895e; independent286+68/285 assertions/parent68,731 additions/-0,2 new Python surfaces,1603 prior files+task protected. Separate per-metric causes/unknown C/exact Fraction+Decimal numerical handling, no upstream admission claim. Full t2-self-verification/verify-t2/t2-closure/custody reports retained; source/task commits exact, no old T2/source/evidence mutation.

## T3 admission checkpoint

- Full task/#9182 exact45938 characters,3/7 complete, HEAD8de78749/feat tracked/index clean; two new source/test paths explicitly admitted, skill_resolution paths-injected, same dispatched Pi sole writer/no subordinate writer. TDD/RDD off; no fabricated RED/native review/operational or publishing authority.
- Forecast510-690 source+test authored lines vs180-300 advisory: bounded topology/identity/support/overflow and complete fixtures; disclosed workload risk, no omissions/minification/cosmetic split/PR waiver. T2 public validation/accounting/subset summaries reused, no private API or gate/engine/config/default change. Explicit C membership required, no native authority manufactured by coordinates or rows. T3 unchecked until independent proof/commit; rollback only additive T3 module/tests.

## T3 observed self-verification checkpoint

- Only new profile_neighbours.py/test_reporting_profile_neighbours.py:218+370=588 Python additions/-0, within510-690 forecast/above180-300 advisory; complete tests/no minification/cosmetic split/PR waiver. Public T2 validation/accounting/type7 subset summaries, exact +/-1 topology, explicit C/identity causes, supported>=2 all expected, no gate/engine/config/API/UI/default/legacy/T2 edit. T4 remains upstream native admission/emission, no invented receipt or ID.
- Final matrix286 passed15.27s/1 pre-existing Starlette warning; focused T2(68)+T3(45)=113 passed1.79s; total399, exit0,0 failed/0 reported skips. Ruff0/whitespace0; no-index checks1 only added-file differences/stockLF->CRLF notices, no whitespace fault. Initial108 tests passed;16 Ruff E501/B905/I001 issues corrected before freeze, no fabricatedRED/no testfailure. Details all logs in t3-self-verification-report.md.
- Peak/flat/tie/higher/exact nextafter, boundaries/constant/zeroaxes, irregular spacing, sparse-complete/unplanned/failed/excluded/nonfinite/null/unknownC, center support, stage/foreign/duplicate/mutable inputs, overflow/underflow midpoint gaps/rawhugeints, reorder/counter invariance and scoped fail-on-call0 verified.8/700axes retainall levels/generate16/1400 expected only, N3**700 exactdecimal; no Cartesian scan or closest-observed shortcut. Synthetic not native/globalnoAI/live/joint-OAT proof.
- Freeze rawsource b2788f35198779538efcf9b2ef069869daeed34f0c615338b64cf11593b6afe0 /test67e9b04879b86dd147c6fd634ed6e40f7f3e6258a5aacb1261a9cea6b843cea1 before final suites, no source/test edits since.1605 pre-existing tracked files inclT2 unchanged, prior T1/T2/verify evidence/main inventory unchanged; HEAD8de78749/index empty. T3 unchecked/inprogress,3/7 complete; no commit/T4/nativeRDD/operations/remote/settings/dependency/publishing. Full backend/frontend/browser/live intentionally deferred; rollback only additive T3 files/checkpoint, no rollback executed.

## T3 independent verification / closure admission

- verify-t3/report.md:399 required pytest(286+113),4291 independent synthetic assertions, no blockers; parent exactfocused113 exit0/1.65s accepted. Reconciled fulltask/#9182 beforewrites; source2 unchangedraw/canonicalblobs,588 Python additions/-0. Metadata-only checks, no redundant suites/RED/nativeRDD/operational/remote/publish work. Preserve pre-existing collapsed-Windows pytest untracked directory, neverstage/delete.
- Exact full starting task archived before history consolidation in t3-closure-task-history.md; all unique commands/IDs/failures/source proofs remain there and original reports. Normative D1-D6/task bodies/matrix remain unchanged. Same Pi solewriter; paths-injected skills, feature-branch-chain local commits explicitly authorized, no PR-size waiver. CurrentT3 unchecked3/7 untilobservedcommit; T4 map is read-only/no admission.

## T3 observed local delivery checkpoint

- Source37d3582c98ed6530e1e13efc26ad22b520381efc (`feat(reporting): add descriptive lattice neighbour diagnostics`), parent8de7874917bd627065cd06adcfd9cdc4a7b3895e: exactly2 frozen Python+task,3files+607/-52; source218+370=588additions/-0,task+19/-52 includeslosslesshistoryindex. Rawsourceb2788f35/test67e9b048 andcanonical88a7b0d9/cba2bb16 matchfreeze/index/commit100644; source/test nevereditedduringclosure.
- Independent399pytest+4291assertions/parent113exit0 accepted; metadata-only before/staged/source custody andwhitespace0,1605protectedpriorfiles/T2/main/oldevidence/untrackedinventory/hooks preserved. T3checkedonlyafterobservedcommit/custody,4/7; minimal task-onlycheckpointrecordsobservedsourceSHA, its ownSHA/countsin t3-closure-report.md. RDDdisabled/unmanaged/no lifecycle orredundantsuites.
- Fullpreclosuretask archive48938chars/48948bytes exactSHA120bd445b6efb46cf3d654398a1d1162ef120af4fcc36dc669850533a2d73d0c; priorarchivesandreportsunchanged. Fulltask/#9182exactunder50000; D1-D6/taskbodies/matrixunchangedexceptT3checkbox. RollbackonlyadditiveT3module/tests/checkpoint, preserveT0-T2/legacy/readers/evidence/main, no rollbackexecuted.
- t4-scope-map.md remainsread-only proposal: nativeModel1receiptreservation/window differsfromModel4dataset; sourcecounts/units/identitymustnotbe guessed, pre-sanitizecausemetadatacanrequireexplicitproducerpaths/nativeequalitycheck. NoT4implementation/authentication/emission/native/globalnoAI/live/jointOATproof. Fullbackend/frontend/browser/livechecks deferred; nooperationalDB/MT5/Model4/OOS/jobs/campaign/settings/dependencies/remote/publishing.

## T4 admission checkpoint

- Full startingtask/#9182exact39951chars,HEADa4c6bdd7/index/trackedclean; preserveduntrackedcollapsed-Windows pytestdirectory/evidence. Fourinjectedskillspaths-injected; delegatedroute viaexistingPi worker for multi-filebinding, readonly scout only. TDD/RDDoff,noRED/nativenewauthority/toggle/commit/operations/T5/T6.
- Forecast900-1250 authoredPythonlines vs250-400advisory for strictM1/M4nativebinding, report-only optionalJSON/OATunknownauthority andcompletefixtures; workload risk disclosed,noomittedtests/minification/PRwaiver. Exactadmitteddriver/producers/reportbuilder/payload/view/newadapter andtests only, frozenT0-T3/gates/storage/legacyconfig/result/sink/API unchanged.
- Scopedpremisechallenge found selectableM1reconstruction lacks fullreceipt/nativecontext authentication; msg_325bae11a665 twice timedout and resumedsamequestion, answeredexplicit option1: adapter maybindexistingHMACseal/publicreceipt/independentlyloadedcandidate/generation/profile/window plusreporthash/nativemetrics afterreconstruction, failclosed. No gate/storage/newreceipt orOATauthority inferred. No sourcewrites beforeanswer.
- OAT reportcontext remainsrequestedplan/input/window-only; model/A/C missingnativeproof explicitlyunavailable, measured-row scalar denominator, no SensitivityResult/default/serialization/nativeaggregate edits. SourceN OATvariantcount distinctfromCartesianT2latticeN, nojointproof.

## T4 observed self-verification checkpoint

- Implemented only the admitted new native binding module/test plus seven narrow producer/driver/report-payload surfaces; source360 + test692 + existing Python additions76/deletions5 = **1133 authored Python diff lines** (1128 additions/5 deletions), within900-1250 forecast/above250-400 advisory. No omitted tests, minification, cosmetic split, PR waiver, source gate/storage/engine/config/result/default/resume/API/sink/frontend/doc edits. T0-T3 protected; T4 remains unchecked4/7 until coordinator's independent verification and separately authorized local commit.
- Final exact T4 matrix414 passed91.42s/2 existing warnings (R2); focused nativeT4(80)+frozenT2/T3(113)=193 passed42.19s (R3); OAT115 passed28.43s (R2): **722 distinct pytest cases**, exit0, no final failure/reported skip. Final Ruff0/whitespace0; new-file no-index checks1 only file additions/LF->CRLF notices, no defects. Source8 identical fromR2 throughR3; only new fixture/import corrections changed afterward, so414/115 not redundantly rerun. Full argv/exits/durations/env/hash evidence retained under t4-* final-r2/r3 logs.
- Initial53passed12failed/46Ruff, normalization64passed3failed/1Ruff, expanded74passed1failed/2Ruff, firstfinal716passed1failed, R2 721passed1failed/1Ruff all retained honestly. Resolved test API names/constructor/reuse assumptions; strict excluded-score placeholder and bool schema/model/metric/cause/typed-parameter validation; native M4 fixture claim→receipt→commit timestamps, inclusive May31 vs M1exclusive June1, unique claim nonce; missing OAT report-identity endpoint. No fabricated RED or weakened native validator. Existing grid always emits a page; only sensitivity has native payload-hash reuse.
- Strict selectable/nonselectable M1 seal/receipt/candidate/generation/code/profile/config/window/dispatch/report hash/native parsed metric/score checks, M4 signed professional shortlist P/A/C2 vs sourceN3, saved ranks/IDs/units/revision/source hashes/budget/seed preserved. Finite net/DD survive score exclusion; missing/historical null/nonfinite causes independent. M1 period is bar-cache probe, observed tester timeframe/currency unavailable. Raw launch/retry/reuse/failure counts unavailable, not row counts.
- Immutable write-time OAT context follows existing native input/window admission into observational emit exception boundary; actual measure→page/replay fixture passed, result bytes unchanged/no fake dispatch replay. Separate OAT sourceN/P versus measured-row scalar denominator; observed model/A/C unknown and all local-peak claims insufficient, not fabricated completion or joint interaction proof. Omitted optional metadata retains legacy payload; unsupported/malformed versions unavailable. Scoped provider/socket/process spies0 through full fake emission; not global no-AI/native terminal/live/profitability proof.
- Latest freeze t4-frozen-sha256.json: adaptera93c5ecd…, test1c7ef261…; raw9 paths unchanged through final checks. Parent final custody1591 protected tracked paths/all original admitted test bodies/old evidence/main HEAD/index/untracked preserved; feature HEADa4c6bdd7/index empty. Full task/#9182 exact under50000; final report task bytes/hash/canonical blobs captured after tracker update. No commits/staging/RDD lifecycle/toggle/operations/network/dependencies/settings/publishing/T5/T6. Full backend/frontend/browser/live intentionally deferred; rollback only admitted T4 additive module/tests and seven narrow edits/checkpoint, no rollback executed.

## T4 independent verification and closure admission

- Independent task_d9fdfb069bfa/ctx_766ae9d30ed3, verify-t4/report.md: 722 distinct pytest cases (414+193+115), all exit0/no final fails or reported skips; 44 separate synthetic controls/zero external calls, not extra pytest cases or native/live approval. Ruff/scoped whitespace0; newfile noindex1 additions/LF->CRLF only. Parent exactfocused193 exit0/42.15s with PYTHONDONTWRITEBYTECODE=1 and t4-parent-cache/temp; repeated subset, not additional unique cases. No defects/source corrections.
- Initial independent isolated-cwd collection/import failures, probe namespace/immutable fixture reuse, cp1252 diagnostic and raw-versus-canonical CRLF structural mismatch were harness errors, resolved without source changes; detailed report retains failures. Closure harness initially read Windows cp1252 rather than UTF-8 for old test AST; explicit UTF-8 corrected it. Existing core.hooksPath names the common Git hooks directory explicitly, initially refused by overly strict empty-config assumption; canonical equality plus only .sample files verified, no hook/config change or bypass.
- Nine raw frozen hashes plus AST/canonical blobs match, 1600 nonowned tracked paths/old test bodies, 1595 physical-main tracked hashes and main/index/untracked inventory, 862 old evidence files and foreign collapsed-Windows untracked inventory protected by t4-closure-before.json. Empty unrelated index; hooks only samples/no active scripts, normal commits retain hooks. Source1133 authored Python lines (1128add/5del), within900-1250 forecast/above250-400 advisory, no PR waiver or cosmetic split.
- No redundant unchanged-source suites/RED/nativeRDD lifecycle/toggle. RDD disabled/unmanaged clone_local, TDD off; functional acceptance rests on independent722/44 and parent193. Local behavior/tests Conventional commit plus task-only observed SHA checkpoint admitted; T4 unchecked until commit/custody. Rollback only admitted two new T4 Python files/seven narrow existing hunks and tracker, preserve T0-T3/old evidence/main/native identities/gates/storage/config/results. Full backend/frontend/browser/live checks and T5-T6 remain pending.

## T4 observed local delivery checkpoint

- Source **0bf905fcd8ee36e6970d83dd54713d315392fbe7** (`feat(reporting): bind authenticated profile evidence to reports`), parenta4c6bdd78be552e0f0faaf3faee8678b41698be3: exactlynine frozen Python+task,10files1156add/10del; source1128add/5del=1133,task28add/5del. No source edits duringclosure; all raw/AST/canonical100644index/commit match. Normal gitcommit exit0, existing common hooks directory has onlysamples/no activehooks, no bypass/configchange.
- Before/staged/source custodypassed:1600 nonownedtracked/1595physicalmaintracked/862oldevidence hashes, originaltestbodies/mainbranch/index/untracked/foreignpytestpreserved. Independent722pytest+44controls/zeroexternalcalls andparent193 accepted; no redundantsuite/nativeRDD/RED/operations/publishing. T4checkedonlyafter observedsourcecommit/custody,5/7; task-only checkpoint records thisSHA, its ownSHA in t4-closure-report.md, not recursive tracker rewrites.
- Fulltask/#9182 exactunder50000; normativeD1-D6/taskbodies/matrix unchanged exceptT4checkbox. Read-only T5scope map only, no implementation orproductdecision; fullbackend/frontend/browser/live andT5-T6pending. Rollbacktwo newT4files/seven narrowhunks/checkpoint only, retainT0-T3/nativeidentity/gates/storage/resultbytes/evidence/main; no rollbackexecuted.