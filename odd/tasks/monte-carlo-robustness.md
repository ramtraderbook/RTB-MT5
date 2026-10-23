# Monte Carlo robustness: bounded design and delivery log
Objective: make Monte Carlo acceptance, instrument-specific cost stress, and retained reports meaningful without expensive retests. Status: implementation authorized on 2026-10-23 through the exact PI session; pending policy decisions must not be guessed.
Branch: `ramtraderbook/monte-carlo-robustness-implementation`; implementation base: `7361ec9690607e68a7e3323a15b50740552f0214` (`main`). Delivery: `ask-on-risk`, resolved to `feature-branch-chain` by L22; local work-unit commits authorized, no push, merge, or publication.
Verification: structural readback for this document; future implementation uses existing pytest, Vitest, and isolated Playwright checks plus a measured runtime comparison.

## Specs

### S1 — Preserve a small, fast scope
> "buscamos mejora solo si aplica sin sobreoptimizar ni alargar los tiempos de duracion de pipeline."
> "no somos un programa experto en montecarlo como para perfeccionar de sobre manera..."

Keep one bounded Monte Carlo profile operating on existing closed-trade outcomes. Retain 1,000 simulations as the current starting point, not a claim of statistical sufficiency. Do not add a loop of MT5 retests, randomized OHLC/tick reconstruction, additional infrastructure, or new dependencies merely to imitate SQX.
Acceptance: zero additional MT5 backtests for the proposed trade-based improvements; measure existing versus proposed engine and whole-stage runtime on identical inputs. The numeric time/memory budget remains D4, not an invented promise.

### S2 — Use instrument-specific costs, never generic spread/swap defaults
> "en el tema de spread y swap, ya sabes que depende de cada activo, asi que no esta bien colocar valores por defecto..."
> "sugiero variaciones en el spread o swap establecidos para el activos que esta RUN en el pipeline..."

Resolve costs from valid evidence for the run's instrument, broker/execution profile, account currency, and relevant trade exposure. A genuinely recorded zero is valid; missing evidence is not zero. Authorized MT5 evidence and official broker sources take priority; an LLM may research and propose costs, retaining source, observation date and units. A current quote or advertised minimum is not evidence of a historical stress range. Missing evidence or estimates outside an approved method pause preparation for a decision rather than becoming invented defaults.
Only incremental adverse costs may be subtracted: original net outcomes already include recorded commissions and swap, and execution spread must not be charged twice.
Acceptance: tested unit/volume/currency conversion; adverse handling of both positive and negative swap; source and calibration recorded; missing/unsupported inputs visibly reported without silently claiming complete stress coverage.
Cost stress is an approximation to economic deterioration, not a full price/execution retest. Per-instrument ranges and treatment of zero swap with possible overnight exposure remain D2.

### S3 — Make approval useful without claiming guarantees
> "quiero estar seguros que este modulo de montecarlo este funcionando bien y sea lo mas adeacuado para garantizar que una estrategia aguanta a las variaciones del mercado y no simplemente fue sobre optimizacion o suerte!!!"

The intended outcome is stronger evidence and rejection of fragile candidates, not a guarantee about future markets. Approved acceptance combines a declared adverse simulated drawdown budget, minimum P10 profit as a percentage of initial capital, and an optional enforced ruin-frequency ceiling with its separate critical-loss threshold. All enabled criteria must pass. The chosen adverse drawdown level and operational numeric limits must be explicit in the approved profile; do not silently select them from examples. A failed candidate is rejected, whereas missing required configuration pauses preparation and is not a statistical rejection.
For the same inputs, random draws, and frozen policy, adding adverse cash costs must not turn rejection into approval. A configured optional ruin ceiling must either be enforced end-to-end or explicitly rejected as unsupported; it must never be silently ignored.
Acceptance: decision, persisted reason, and report agree. Preserve pre-final-OOS input isolation, canonical input/config binding, deterministic reruns, and resume from existing evidence. No threshold tuning against final OOS or candidate outcomes. Exact policy is D1.

#### User-confirmed units (2026-10-23)

> "### 1. Caída máxima aceptable. Porcentaje. Ej: 25%"
> "### 2. Beneficio mínimo del escenario pesimista. Dinero. Ej: 0 USD... o debido a los P10 que el programa ya calcula nos quedamos mejor con, unidades en porcentaje.. Ej: 1%"
> "### 3. Límite de ruina. acepto. porcentaje"

| Setting | Confirmed unit/status | Meaning |
| --- | --- | --- |
| Maximum acceptable drawdown | Percentage of frozen starting capital | Convert the allowed percentage into an account-currency drawdown budget; the measured decline is still from a previous balance peak, not only from the initial deposit. |
| Pessimistic minimum net profit | Confirmed: percentage of frozen starting capital, with account-currency equivalent displayed | Normalize the existing monetary P10 by the same starting capital; the threshold covers the complete evaluated period, not an annualized return. |
| Critical loss for ruin | Percentage of frozen starting capital | Distinguish percentage lost from the remaining-balance floor. Existing `ruin_threshold_pct` stores the latter: a 40% loss corresponds to a 60% balance floor. |
| Maximum ruin frequency | Percentage of simulations reaching the critical balance floor | Separate from the loss threshold. A displayed 1% corresponds to an internal probability of 0.01, not 1.0. |

The user values marked `Ej:` are examples, not fixed RUN settings or defaults. Record and validate explicit operational values before candidate evaluation; do not tune them to make a candidate pass. L13 resolves undeclared-policy behavior for future RUN preparation: use approved authority or pause before evaluation. D1 remains open only for the operational profile values, not permission to invent defaults. Keep current monetary quantiles and historical verdicts unchanged.

### S4 — Improve the actual report surfaces and retain comparable evidence
> "intervenimos al modulo de backstesting y analisis de sensibilidad para guardar y mostrar los resultados en las interfaces (http://127.0.0.1:8010/reports/index.html y http://127.0.0.1:8010/reports/final-results.html?   ) para en el futuro poder comparar los resultados de todos estos analisis con los resultados de operativa real y demo y poder decidir si descartar o continuar con las EA"
> "maxima consecutiva loss + esperanza matematica....."

Target the generated report catalogue and static final-results journey, not only the separate React candidate dossier.
First expose already stored losing-streak, expectancy, and ruin summaries with meaningful units and coverage. Retain existing profit/drawdown summaries and add cost/policy context. Candidate additions using the same simulation matrix are drawdown percentage, profit factor, win percentage, and return/drawdown. Do not add each metric as another mandatory filter.
Acceptance: source/result/UI parity; no recalculation on GET; clear missing values for older evidence; no rewriting historical decisions; drawdown basis and all metric units explicit. A low win rate alone is not a rejection rule.
A compact original-versus-adverse-level table is proposed. Favorable metrics use lower-tail values; adverse metrics use upper-tail values. Label the sampled extreme as "worst observed", not guaranteed 100% future coverage. A row's marginal statistics are not one joint simulation; calculate ratios per simulation before summarizing them.
Stagnation in calendar days is deferred unless D3 establishes a defensible time model. A trade-slot duration may be added only with an explicit unit. Do not manufacture days from shuffled cash outcomes or infer missing quantiles from old summary values.

### S5 — Implement under exact PI coordination in an isolated workspace
> "solo estamos analizando, planificando, disenando, aun no apliques nada"
> "cuando te autorice orquestas todo el trabajo con la sesion d ePI que te indique?"
> "creo que ya debemos crear el worktree!!"
> "aprobado: 1. Preparo un único documento en el repositorio con alcance, decisiones pendientes, tareas y pruebas necesarias. Sin una montaña de documentación."
> "Primero responde mi pregunta y luego crea el doc."

The user expanded authorization on 2026-10-23 (L6): implement the agreed improvements and verify results, UI, and runtime through PI session `01a16948-e795-72f8-9758-ff085cf9d542`. The coordinator owns planning, scope, git and independent checks; PI owns implementation after bounded dispatch.
Authorization does not select numeric risk budgets, cost ranges, compatibility policy, or a different agent. Initial T1 dispatch is read-only readiness analysis while D1-D5 are reconciled. Do not mutate active campaign databases, restart services, run a live tester, publish, push, or merge without the necessary separate scope. Derive exact allowed edit surfaces and verification commands before each writer dispatch.

### S6 — Prepare automatically within previously approved authority
> "los costos por activo: los defines tu investigando en la red/web (es aceptable pasarle este enunciado el LLM que correa el pipeline???"
> "si apruevo. continua con el trabajo y la delegacion... no olvides actualizar docd, claude.md"

The user approved the bounded preparation policy on 2026-10-23 (L13). Future RUNs follow prepare -> resolve authorized settings -> validate -> freeze -> evaluate. A complete approved profile proceeds automatically. An agent may resolve settings only within its explicitly approved method and bounds; missing mandatory evidence, undeclared risk limits, or an out-of-authority choice pauses preparation before evaluating candidates. Do not silently continue using the legacy gate or reinterpret missing values as zero.

Acceptance: declared, authorized settings are frozen through the existing canonical configuration lifecycle; rejected preparation leaves no partial campaign/evaluation writes; historical evidence and already-authorized in-flight work are unchanged. No new run is launched by this implementation. LLM research is preparation assistance, not authority to invent tolerable loss, tune a failed candidate into acceptance, claim a website estimate is measured data, or override program validation. This authorization does not provide broker credentials, authorize remote operations, or require embedded web research inside the deterministic simulation engine.

Legacy start boundary approved in L25: an old campaign without declared risk limits that never started must use a newly created campaign with explicit limits; keep its old record/pin intact. Preserve already-authorized in-flight campaigns and historical results. A saved configuration alone is not proof of execution. Before implementation, map objective persisted execution/authorization evidence; do not guess a date cutoff or grandfather every pin. Tests must prove refusal before writes/dispatch for never-started legacy campaigns and unchanged behavior for genuine in-flight/history. This is implementation permission, not permission to create or start a live campaign now.

L29 requires explicit risk limits at first configuration save, without an unpinned exception. Monte Carlo uses evidenced starting capital.

#### T2a authorized surface additions (2026-10-23)

The user explicitly approved these additions to the original T2a writer scope:
- `backend/src/rtb/reporting/copy_es.py`
- `backend/src/rtb/reporting/html_robustness.py`
- `backend/src/rtb/api/models.py`
- `backend/tests/test_api_campaign_create.py`

These cover truthful policy report labels/notes and strict API/config field parity. `backend/src/rtb/mission/__init__.py` was already allowed; exclude only absent new policy data to preserve historical mission digests. Correct all known T2a blockers together, then run the assigned tests plus API/report/mission regression checks. Preserve legacy outputs. This authorizes no live campaign, deployment or additional files.

### Design: policy versus per-RUN settings

Both levels are necessary; they serve different purposes.

| Layer | Defined here | Resolved for each run before evaluating candidates |
| --- | --- | --- |
| Risk policy | Meaning of acceptable loss, metric basis, tail direction, missing-data behavior, decision rules | Approved numeric budget, selected conservative levels, applicable ruin threshold/ceiling, capital/sizing context |
| Instrument cost profile | Allowed sources, provenance, conversion requirements, adverse-only treatment, calibration method | Instrument/broker profile version, recorded spread/swap/execution assumptions, validated stress ranges and units |
| Reproducibility | What must be frozen, retained, and displayed | Exact resolved policy/profile snapshot, engine version, input identity, methods, simulation count, seed |

A reusable validated profile can populate a run; the operator need not retype everything. The system must not invent universal spread/swap values or arbitrary universal multipliers.
Freeze the resolved values before candidate evaluation, preferably with campaign/run creation using the existing configuration lifecycle. Current robustness configuration is campaign-owned and canonical: do not bolt on mutable per-run overrides that bypass those guards. D5 determines how run identity maps onto that existing storage.
Changing the policy/profile produces a distinguishable future configuration/evaluation, not a retrospective change to the original verdict. Log changes and keep the final holdout independent; do not adjust settings until a favored candidate passes.
If required cost coverage is unavailable, pause future RUN preparation with a configuration/coverage problem rather than labeling the EA statistically failed or fully robust. Only explicitly authorized coverage/methods may proceed; never silently substitute an incomplete profile. L13 resolves this boundary, while D2 still requires instrument-specific evidence and supported conversions.

### Proposed implementation boundaries

- **Acceptance:** replace the permissive comparison only after D1; connect declared limits consistently through config, driver, persistence, and reports. Keep the former comparison, if useful, diagnostic rather than the sole safety rule.
- **Costs:** reuse paired-trade attributes and frozen tester evidence; preserve associations among outcome, volume, direction, holding exposure, and cost when resampling. Incremental spread/slippage require valid monetary conversion; swap stress must not improve a positive credit or double-count a debit.
- **Outputs:** derive additional summaries from the existing matrix and keep persisted artifacts bounded. Specify handling of no-loss profit-factor cases, nonpositive balances, zero denominators, and omitted trades; never turn an undefined value into a reassuring zero.
- **History:** retain candidate/EA/parameter identity, symbol, source window/input identity, capital/sizing, cost source and ranges, seed/methods, engine/policy versions, result, coverage, and reasons. Reuse existing immutable rows/artifacts where possible; any additive schema change requires compatibility tests.
- **Future demo/live comparison:** retain sufficient provenance now; building a new monitoring/automatic-discard system is outside this feature. Future comparisons must align horizon/trade count, sizing, units, and cost coverage. Existing cash-PnL simulations do not recompute compounding or lot sizing.
- **No shortcut:** the current initial simulation plus integrity recomputation is deliberate. Removing that verification or changing frozen evidence ownership is not part of this proposal.

### Pending decisions — no numeric values chosen

| ID | Decision needed before the affected implementation | Owner / boundary |
| --- | --- | --- |
| D1 | Units and bounded preparation policy resolved (S3/S6). Actual operational thresholds and adverse drawdown level are supplied by an approved profile before a RUN, not hardcoded during implementation | User owns operative risk; examples are not defaults and cannot be tuned against candidate outcomes |
| D2 | Official/authorized source hierarchy and pause-on-missing-required-evidence policy resolved. Supported conversions, per-instrument range calibration and swap coverage remain to be implemented and evidenced | Agent researches within approved methods/bounds; no generic cost defaults or unsupported coverage claims |
| D3 | Minimal added metric set, percentile table levels, and stagnation unit or explicit deferral | Keep existing requested streak/expectancy priority; avoid a large SQX clone |
| D4 | Representative input sizes and acceptable whole-stage latency/memory increase | Measure baseline first; no claim of unchanged duration without observations |
| D5 | Compatibility/versioning and mapping of immutable campaign configuration to RUN snapshots | Reuse existing lifecycle; preserve old records/verdicts and never resimulate old evidence on GET |
| D6 | Resolved 2026-10-23: implementation authorized; exact PI session `01a16948-e795-72f8-9758-ff085cf9d542` | Confirmed via live terminal readback; do not substitute another session |

### Evidence and source map

Findings were rechecked against base `f17e06c1`; links are relative to this document. Line numbers are navigation hints, not permanent bindings.

- [Gate](../../backend/src/rtb/campaign/montecarlo_gate.py): default `real_max_drawdown <= result.dd_p90` at lines 254-273; integrity recomputation at 474-516.
- [Driver](../../backend/src/rtb/orchestrator/driver.py): `_measure_monte_carlo` near 4447 uses frozen `sensitivity:0` trades and passes no alternate criterion.
- [Report decision](../../backend/src/rtb/reporting/robustness.py): lines 794-837 explicitly distinguish the effective default gate from the configured but unenforced ruin ceiling.
- [Inputs and engine](../../backend/src/rtb/robustness/input.py), [engine](../../backend/src/rtb/robustness/engine.py): current PnL-only inputs and flat extra cash costs; upstream trade attributes must not be silently discarded if cost stress depends on them.
- [Tester receipt](../../backend/src/rtb/tester/receipt.py): `EffectiveTesterConfiguration` near 240 retains instrument/execution fields; this does not establish complete per-trade historical spread or all monetary-conversion inputs.
- [Static final-results renderer](../../frontend/report/final-results/presentation.mjs): `monteCarlo` at 160-177 currently shows count, observed DD, end-negative probability, verdict, and profit/DD percentile summaries, not the React fan chart.
- [Stored projection](../../backend/src/rtb/storage/final_results_report.py): MC reads near 515 and 586 project saved evidence without simulation.
- [SQX official methods](https://strategyquant.com/doc/monte-carlo-tests/): trade manipulation and expensive retests are different. User screenshots are comparative evidence, not approved defaults.
- [Backtest selection research](https://scholarworks.wmich.edu/math_pubs/40/): selecting among many tried configurations can create apparent performance; this feature does not replace other robustness stages.

Screenshot observations: trades MC uses 1,000 simulations, Exact reorder and 10% skipping; retest MC separately enables OHLC changes, slippage 4-7, and spread 30-55. Numeric units, truncated OHLC options, full-sample semantics, and stagnation units are not established well enough to transplant. The apparent monetary-profit versus percentage-DD comparison needs validation, not automatic adoption.

### Verification required for future implementation

Use RED -> GREEN -> REFACTOR for deterministic behavior changes. Keep regression tests and explanatory docs with each behavior unit. No tests below have been run for this planning-only task.

| Check | Required observation |
| --- | --- |
| Adverse-cost monotonicity | Same outcomes/draws/policy: more adverse cash cost cannot change FAIL into PASS |
| Effective limits | Configured ceiling/budget is enforced or rejected as unsupported; omitted settings follow documented policy; engine/driver/report agree |
| Cost accounting | No double charging; correct units, currency, volume, direction and signs; positive/negative/zero/missing swap distinguished |
| Missing evidence | Required missing metadata cannot quietly become zero or complete stress coverage |
| Sampling invariants | Fixed seed/input/config repeats; trade attributes stay aligned; omitted trades do not dilute expectancy or falsely break losing streaks |
| Metrics and UI | Tail direction, percent DD basis, per-simulation ratios, insolvency/undefined values, old missing fields and persisted verdict match across reports |
| Holdout/history | Pre-OOS inputs only; no mutations to old evaluations; resume/GET does not run a new simulation |
| Performance | Same environment/input sizes/simulation count; compare engine and full stage, including integrity check, against D4; zero added tester calls |
| Isolation | Tests use external scratch/isolated DB and report directories; no active research DB, running pipeline, or other worktree is modified |

Existing command forms to refine after D1-D6; do not provision dependencies or run live tests under the present authorization:

- Repository root: `python -m pytest backend/tests/test_robustness_input.py backend/tests/test_robustness_engine.py backend/tests/test_montecarlo_gate.py backend/tests/test_campaign_robustness_config_store.py backend/tests/test_reporting_gate_agreement.py backend/tests/test_monte_carlo_visualization_persistence.py`.
- Repository root, affected serialization/report paths: `python -m pytest backend/tests/test_reporting_robustness.py backend/tests/test_api_final_results_report.py backend/tests/test_api_monte_carlo_visualization.py`.
- Frontend directory: `npm run test -- report/final-results/presentation.test.mjs`, then the applicable frontend suite once.
- Frontend directory: `npx playwright test --config playwright.final-results.config.ts`, only after an isolated API is supplied through `RTB_FINAL_RESULTS_BASE_URL` and an external `RTB_FINAL_RESULTS_EVIDENCE_DIR`.
- Full backend suite: `python -m pytest` (existing default excludes live-terminal markers). Functional/format checks apply to the eventual changed surface; record exact observed outcomes, environmental failures, and any skipped checks.
- Compare touched pre-existing behavior against the baseline in external scratch; do not commit tests that depend on git history. An independent verifier is required only for concrete high-risk changes, notably persisted-format or consumed-contract changes.

## Tasks

- **T0 | S5 | Route: inline, one passive document | Status: complete; structural readback passed | Commit: 04d55af1** — Create isolated worktree and this single design/logbook; initial authorization did not include implementation or PI dispatch.
- **T1 | S1-S6 | Route: coordinator + exact PI read-only readiness | Status: in progress; L13 resolves preparation authority, implementation seams being reconciled | Commit: none** — Map the newly approved preparation boundary and exact edit surfaces without guessing operational profile values.
- **T2 | S3/S6 | Route: exact PI coordinated writer after surface validation | Status: in progress; risk admission and guided creation verified locally | Commit: none** — Implement bounded preparation and coherent acceptance with effective declared limits, regression tests and report parity.
- **T2a | S3/S4/S6 | Route: exact PI writer | Status: verified locally including native-capital correction L35 | Commit: 6011d1ac; correction in T2b unit** — Declared policy/gate/recall and native capital integration verified; preserve legacy serialization/resume.
- **T2b | S6 | Route: exact PI writer after T2a | Status: backend verified; form covered by T2c | Commit: 79ef1db6 (backend)** — Require policy before new evaluation, including old never-started campaigns without limits; preserve authorized in-flight work/history. Backend proof L34-L35.
- **T2c | S3/S6 | Route: exact PI writer, user-selected orchestration | Status: verified locally L37 | Commit: pending T2c work unit** ? Expose explicit risk policy in guided creation, backend metadata and payload round-trip; no operational defaults. Risk3, tests and independent verification required.
- **T3 | S1-S2 | Route: exact PI coordinated writer after policy/surface approval | Status: not started | Commit: none** — Implement validated per-instrument incremental cost stress, frozen provenance, and accounting tests.
- **T4 | S4 | Route: exact PI coordinated writer after policy/surface approval | Status: in progress; T4.1 implemented, remaining metrics/persistence work pending | Commit: none** — Complete bounded summaries, immutable evidence/versioning, and the actual static/generated reports with compatibility/UI tests.
- **T4.1 | S4 | Route: exact PI writer, explicitly selected by user | Status: implemented; offline and independent checks passed; integrated proof pending | Commit: 41a9ebb7** — Persisted trade-risk summaries are visible in the static report, with strict currency provenance. Default gate, real-browser and performance checks remain outside this verified slice.
- **T5 | S1-S5 | Route: parent checks; independent verification only for named high-risk changes | Status: in progress; T4.1 offline/independent checks passed, whole-feature proof pending | Commit: none** — Verify complete behavior, historical compatibility, holdout isolation and runtime; present remaining gaps before delivery.

Implementation is authorized by L6, not by a task checkbox. T2-T4 are sequential coordinated deliveries through the exact PI session, not parallel writers; derive narrow surfaces and dependencies after decisions. The initial T1 dispatch remains read-only. Current planning is resumable from this document alone. Authored changes exceed 400 lines (L21); L22 authorizes local work-unit commits under `feature-branch-chain`, keeping main unchanged. Publishing PRs or merging requires separate authorization.

## Log

### L1 — Original analysis request (verbatim)

quiero estar seguros que este modulo de montecarlo este funcionando bien y sea lo mas adeacuado para garantizar que una estrategia aguanta a las variaciones del mercado y no simplemente fue sobre optimizacion o suerte!!! asi que ayudame a analizarlo!!
Mis comentarios: Costo adicional fijo | 0 | Máximo de costo aleatorio de ejecución | 0 | de que sirve tener variaciones en los costos si el modulo no los activa? sugiero variaciones en el spread o swap establecidos para el activos que esta RUN en el pipeline...
Todo lo demas lo considero bien desde mi punto de vista con poca experiencia...
Te voy a compartir imagenes de como tengo configurado el montecarlo en StrategyQuant para que analices y veas si puedes sacar algo que nos permita mejorar sin sobre optmizar ni romper el programa ni generar tiempos eternos o largos en la corrida de montecarlo... ademas, lo que te comparto son mis configuraciones en SQX las cuales pueden no ser perfectas: [Image #1] [Image #2] [Image #3] [Image #4] (solo lo senalado con casillas, visto es lo que tengo activo para mi analisis de montecarlo en SQX)... recuerda, buscamos mejora solo si aplica sin sobreoptimizar ni alargar los tiempos de duracion de pipeline. no somos un programa experto en montecarlo como para perfeccionar de sobre manera...
Ahh cierto, intervenimos al modulo de backstesting y analisis de sensibilidad para guardar y mostrar los resultados en las interfaces (http://127.0.0.1:8010/reports/index.html y http://127.0.0.1:8010/reports/final-results.html?   ) para en el futuro poder comparar los resultados de todos estos analisis con los resultados de operativa real y demo y poder decidir si descartar o continuar con las EA, asi que tambien mira la recomendacion sobre los resultados de montecarlo que vamos a manejar, guardar y presentar en frontend... te comparto los resultados que suelo interpetar: [Image #5] + maxima consecutiva loss + esperanza matematica.....
solo estamos analizando, planificando, disenando, aun no apliques nada

### L2 — Cost constraint and future coordination, 2026-10-22 (verbatim)

estoy de acuerdo con la propuesta, solo te quiero decir que en el tema de spread y swap, ya sabes que depende de cada activo, asi que no esta bien colocar valores por defecto...
y bueno una vez mas detallame rapido y sin tecnisimo el alcance de mejora que me recomiendas para el modulo montecarlo del pipeline..
Como es la mejor manera para que trabajes: creas docs con los disenos? o ya con todo el contexto que tienes, cuando te autorice orquestas todo el trabajo con la sesion d ePI que te indique?

### L3 — Worktree/document authorization, 2026-10-22 (verbatim)

creo que ya debemos crear el worktree!!
aprobado: 1. Preparo un único documento en el repositorio con alcance, decisiones pendientes, tareas y pruebas necesarias. Sin una montaña de documentación.
esto debe ir en la planificacion / diseno (doc) o es algo que se debera configura por RUN de pipeline: Antes de implementar deben quedar definidos el riesgo aceptable y cómo establecer los rangos de costos por activo; no se ajustarán después para hacer pasar estrategias.
Primero responde mi pregunta y luego crea el doc.

### L4 — Preparation evidence, 2026-10-22

Answer preceded writes: design owns rules; each RUN freezes concrete settings. Created isolated monte-carlo-robustness-design at main/origin main f17e06c1, branch ramtraderbook/monte-carlo-robustness-design, under C:/Users/Administrator/orca/workspaces/RTB-MT5. Skipped setup; no PI/source/data/service/test/commit/publication action. Existing workspaces preserved. Single-file mirror odd/monte-carlo-robustness/tasks, observation12915, verified.

### L5 — Planning verification, 2026-10-22

Readback, relative links, whitespace, HEAD/branch and Specs/Tasks/Log ordering verified; only this passive document changed. T0 complete; later tasks not authorized merely by listing them. No functional/browser/performance checks claimed.

### L6 — Implementation and exact PI authorization, 2026-10-23 (verbatim)

vamos con: 2. Coordino la sesión exacta de PI que me indiques, con trabajo aislado para no interferir con otras tareas.
3. Verifico lo entregado, incluidos resultados, interfaz y tiempos, y actualizo el documento con lo comprobado y lo pendiente.
Tu eres el orquestador, coordina todo con la sesion de PI: 01a16948-e795-72f8-9758-ff085cf9d542.
Es decir aplica todas las mejoras o cambios del que convesamos sobre el modulo de montecarlo

### L7 ? Recovery, 2026-10-23

Recovered missing design workspace from memory12915; created isolated implementation worktree from7361ec96, setup skipped. Exact PI confirmed; RDD OFF; main untouched. Cause of missing workspace unknown. No operational defaults.

### L8 ? Readiness, 2026-10-23

T1 map/parent gate:254-273,driver:4475-4504: added costs could ease legacy observed-DD<=P90 gate; ruin ceiling ignored. Missing cost-conversion provenance and undisplayed metrics confirmed. Forecast1150lines; authority L13, delivery L22. Failed output-only retransmission caused no source/data change.

### L9 — Unit preferences and documentation request, 2026-10-23 (verbatim)

```text
si acepto.. recuerda actualizar claude.md y el respectivo doc (si aplica)
Como quiero manejar las unidades:
### 1. Caída máxima aceptable. Porcentaje. Ej: 25%
### 2. Beneficio mínimo del escenario pesimista. Dinero. Ej: 0 USD... o debido a los P10 que el programa ya calcula nos quedamos mejor con, unidades en porcentaje.. Ej: 1%
### 3. Límite de ruina. acepto. porcentaje
```

Updated S3 and D1 with confirmed drawdown/ruin units and the unresolved profitability unit. Added a short planning-status pointer in `CLAUDE.md` as requested, without a second design document. P10 works in either monetary or normalized percentage units; it is not a reason to infer one from the user's alternatives. Ask one focused confirmation before finalizing that field. Examples are not operative values.

This documentation-only task does not change code, campaign settings, historical evidence, or the effective gate. T1 remains partial; T2-T5 are still unstarted. Structural checks: read back the edited sections, verify the CLAUDE link, preserve the Specs/Tasks/Log order, and check the tracked diff for whitespace. Functional RED/GREEN, browser checks, and benchmarks are not applicable to this clarification.

### L10 — Profit-unit acceptance and continuation, 2026-10-23 (verbatim)

```text
acepto, continua
no olvides actualizar claude.md
```

Accepted minimum P10 profit as percent of frozen capital with cash equivalent; no numeric default chosen. CLAUDE.md updated. T4.1 first exposes persisted metrics without new simulations/gate/schema changes; exact PI owns implementation, parent owns scope/git. Preserve other stages, old verdicts, Spanish UI and English artifacts; RED/GREEN required. Work local/uncommitted pending ask-on-risk chain choice; no publication. L11/L12 retain proof.

### L11 ? T4.1 implementation evidence, 2026-10-23

PI task_1932fae9c6b6/ctx_1976c364e367, base7361ec96: display-only stored streakP50/P90/worst, expectancyP2.5/P50/P97.5 money/trade and ruin frequency; missing/nonfinite unavailable, currency bound to exact backtest. Rollback: presentation/page+tests and BACKTESTING paragraph.
Focused npm test (presentation.test.mjs/page.test.mjs): RED7fail/119pass/3skip; GREEN126pass/3skip. Full offline:61files/1231pass/7skip. npm ci --ignore-scripts --no-audit --no-fund:127packages; lock unchanged. Offline env RTB_U4B_REOPEN_PROOF_CORE=backend/tests/fixtures/reopen_proof/u4b-reopen-proof-core.json, external RTB_U4B_GATE_DIR. Default gate ENOENT; original outputs byte-identical; diff clean. Independent proof L12.

### L12 ? Parent and independent verification, 2026-10-23

Parent126pass/3skip,exit0,11.51s; mc_t41_verify126pass/3skip,27.97s;30non-MC+3MC byte comparisons and missing/zero/nonfinite/unit/verdict/currency probes passed. T4.1 only. Base/candidate default gate both fail missing .venv/Scripts/python.exe. Browser/integration/timing pending. Assessment unassessable (inventory), RDD OFF; PI retained.
Cleanup denied before execution; no retry. Retain .rtb-oos-visual-check (2JSONs), temp t41-baseline-nqp7,rtb-mc-t41-parent-2d32fa6d42e74f1b9231be2672c3ce8d,t41-independent-a74c7e08af344467a64870fa4e505e9b,t41-independent-location.txt; do not follow junctions. Memory13045/13046 preserved progress during session ambiguity; L13 restored mirror. No live/deploy operations.

### L13 — Approve bounded preparation authority, 2026-10-23

User clarification (verbatim):

los costos por activo: los defines tu investigando en la red/web (es aceptable pasarle este enunciado el LLM que correa el pipeline???
reglas de aprobación de montecarlo?
recomiendo detener los RUN nuevos que no tengan límites de riesgo declarados, sin modificar resultados históricos.?? hablas de futuro cierto? detener o con autorizacion que defina el modelo LLM/sesion agentica? cuandos e corra el pipeline?

Proposed evidence-backed costs and DD/P10/optional-ruin policy: resolve only within approved bounds; otherwise pause before evaluation. No operational numbers, remote/live authority or historical reclassification.

Approval (verbatim):

si apruevo. continua con el trabajo y la delegacion... no olvides actualizar docd, claude.md

S2/S3/S6 and D1/D2 retain this authority; memory13051 saved it. Exact PI owns implementation. Stale preference3188 was not trusted; current AGENTS.md requires RED/GREEN. Chain choice resolved L22.

### L14 — Canonical compatibility map and T2a boundary, 2026-10-23

PI read-only map succeeded and was retained. Parent confirmed missing deposits fall back to config.starting_balance (10000), not evidenced capital. Preserve absent-policy canonical JSON AND actual mission digests: global exclude_none changes unrelated fields. T2a implements S3 declared inclusive limits, P10 and separate ruin units; mandatory preparation remains T2b. Risk1/3 requires independent verification. RDD OFF; main interpreter works with isolated PYTHONPATH. No operational defaults selected.
### L15 — T2a implementation evidence (partial), 2026-10-23

PI task_d89ef338ceb3 / ctx_cd2fd11339e2 added optional policy. RED collection then7gate/report failures; focused GREEN511. Legacy canonical config/engine/visualization/loader/schema/digest/views matched base. Extra consumers:1of346 failed API/dataclass parity (base passes); mission absent-policy exclusion and report labels/P90 note also needed correction. Scope question msg_4c1fa649eac0 was pending then, resolved L16-L18. Diff598+/17- plus298-line test; rollback backend slice and its docs. Scratch:%TEMP%/t2a-scratch,t2a-diff-IIyE. Risk1/3 proof follows L19-L21. Duplicate historical detail condensed L23; no user quotes removed.

### L16 — Report authorization and reproduced API blocker, 2026-10-23

User approval (verbatim):

autorizo: 1. approve-both — Autorizar ambos archivos para mantener coherencia entre cálculo e inform

Reporting paths authorized. One reply to msg_4c1fa649eac0 returned dispatch_inactive after failed ctx_cd2fd11339e2; not delivered/retried. Closed question msg_c39d57692e45 processed, delivery_05f6d475d403 acknowledged, PI retained. Parent reproduced API parity:1failed/5passed,1.45s, correct worktree imports; risk_policy missing. Scratch:%TEMP%/mc-t2a-confirm-87bb9d359c7d48bcb61c1257d1bd7026, no cleanup. API model/test surfaces awaited approve-api-and-test versus record-as-gap, resolved L17. Mission fix must omit ONLY absent policy. Explicit retry required, not closed-question reply. RDD OFF; no deployment. Duplicate operational detail condensed L24; user quote preserved.

### L17 — API correction authorized, 2026-10-23

User (verbatim):

autorizado: 1. approve-api-and-test — Autorizar ambos archivos y corregir la incompatibilidad. Recomendado.

Both API paths are now authorized in addition to the earlier report paths. Retry the failed T2a task on the same exact PI session, fixing the API drift, real mission digest compatibility, and report copy in one bounded batch. Parent already reproduced RED (L16). No additional numeric risk choice, deployment or commit is authorized. Independent checks remain required. L8 duplicate historical operational detail was condensed for a complete bounded memory mirror; original user quotes remain unchanged.
### L18 ? T2a correction retry evidence, 2026-10-23

PI task_d89ef338ceb3/ctx_62c63b16ec50: strict optional API policy, absent-only mission omission, separate policy report copy. RED4fail/174pass; GREEN118API/report,606focused,268consumers; ruff/diff clean. Real mission preview/payload, legacy HTML, canonical/engine/loader/schema outputs matched base. L15 API regression fixed; recall fixed later L20-L21. Scratch: %TEMP%/t2a-scratch,t2a-diff-IIyE,t2a-r2-diff-hFsY. Risk1/3.

### L19 ? T2a verification and recall blocker, 2026-10-23

Parent118pass/exit0/54.05s; independent606pass/exit0/178.94s. API201/422, unchanged DB, mission/legacy byte parity and policy probes passed. Scratch:%TEMP%/rtb-t2a-verify-859qgkjd,mc-t2a-parent-green-f7fb5f2db1f24f5ea93435327aabb6d5.
Recall dropped policy: PASS exit4, rejection wrong criteria. Parent reproduced. Exact PI bounded correction authorized by S3/S4 in recall.py and its tests/docs; same verifier rechecks blockers only.

### L20 ? Recall correction, 2026-10-23

PI task_0b1ba7ee7636/ctx_fc12f39fd02a: recall reconstructs/validates canonical policy; corrupt policy refuses. RED8fail; GREEN57recall/238required,exit0. CLI pass/reject0,corrupt4; DB unchanged, legacy HTML identical. Scratch:%TEMP%/t2a-recall-Qo4b.

### L21 ? Recall recheck, 2026-10-23

Parent57pass/exit0/50.72s. Independent failing DB recheck: correct policy pass/reject0; null/unknown/nonobject4/no page; DB and legacy output hashes unchanged. Prior606 proof retained. Scratch:%TEMP%/rtb-t2a-recheck-dc2s4oxm/recheck-proof.json,mc-recall-parent-9b626e051b8d4c7eb6f8f1cba6807df9. No cleanup. PI retained; no reclaimable workers. Risk1/3, RDD OFF; assessment unassessable/high. Native gap reopened L32. Delivery choice L22.

### L22 — Authorize isolated work-unit commits, 2026-10-23

User (verbatim):

si autorizado

Approves feature-branch-chain local work-unit commits, keeping main unchanged until verified; parent owns git. No push/PR/merge/deploy. Keep behavior/tests/docs coherent; the advisory400-line heuristic cannot justify broken intermediate commits. T4.1 commit41a9ebb7ea8d1d86ee55db307713ddb331f94b56:5files122+/4-, proof L11-L12; rollback display-only, no data changes. RDD OFF. Core boundary mapped next in L23.

### L23 — Coherent core-policy delivery and remaining admission boundary, 2026-10-23

PI readiness map succeeded and was retained. T2a's codec, gate, API/mission compatibility and report/recall are one behavior: splitting would ignore or misreport declared policy. Tests/docs stay together despite the advisory400-line heuristic; no PR size exception inferred. Rollback removes only optional policy. Unchanged bytes retain L18-L21 proof; RDD OFF.

T2b mapped creation, mission preview and pre-capture/drive seams; legacy admission awaited L25. T3 still needs sourced swap units/mode, conversion and calibrated ranges. Planning commit04d55af1; display commit41a9ebb7. No live operations/publication.

### L24 — Local delivery checkpoint, 2026-10-23

T2a commit6011d1ac2323f998ce10999b73943681c12db2c3:26files1352+/30-, proof L18-L21 unchanged. Parent verified campaign_creation.py:185-235 and driver.py:5490-5524: creation freezes config; drive verifies the pin. Pin is not execution evidence. Proposed recreating never-started no-policy campaigns, preserving history/authorized work; approved L25. T3/browser/performance remain pending; no thresholds/live work/publication.

### L25 — Approve legacy admission; delegation unavailable, 2026-10-23

User (verbatim):

si autorizo

Approves L24 for old campaigns WITHOUT risk limits that NEVER started: require a new campaign with explicit limits, retaining old records and already-executing campaigns. S6/T2b updated; no live creation/RUN authorized. Full T2b mapping/implementation still pending.

Initial starts failed stale-handle/agent-recognition checks; seven tasks remained. No source/permission change. L26 resolves transport, not business authority.

### L26 — Resume exact PI, 2026-10-23

User (verbatim):

continua, la sesion donde esta el worker, explorer, verify es:  01a16948-e795-72f8-9758-ff085cf9d542.

Live identity confirmed. worker-start refused recognition; documented manual dispatch delivered exact preamble once. Task_fdf730561452/ctx_791814618d07 completed mapping; retained. Structured task authority preserved; user owns process. No restart/config change.

### L27 — Bound T2b backend admission, 2026-10-23

PI mapped S3/S6; parent checked admission.py:128-182 and mission authorization/schema. AUTHORIZED mission binding counts as already-authorized work even before first drive; pin alone does not. Shared SELECT-only evidence: post-authoring evaluation transitions, drive/staged jobs including queued, mission bindings. No migration/date cutoff/pin rewrite. Gate new creation, mission preview, doctor before capture, admission before job insert, direct driver before writes/dispatch. Reuse canonical validation, preserve legacy replay/recall. Form separate. Risk1/3; RED/GREEN and independent proof required.

### L28 — Driver fixture boundary pending, 2026-10-23

PI task_fd3da72cb0ec/ctx_6ec595f687bb asked msg_8b5a2991a558: strict first-pin plus tests, or unpinned exception. Unverified helper draft retained; L29 resolves the choice.

### L29 — Approve strict first pin, 2026-10-23

User (verbatim):

acepto" 1. A-strict-widen-tests — Exigir límites también al guardar la configuración por primera vez. Ampliar las pruebas y sus datos, incluyendo el capital inicial documentado.

Select A-strict-widen-tests. Expand named driver/integration tests with explicit test policies and documented initial capital; no production defaults or unpinned exception. Continue same PI task; parent supplies exact added paths before edits. RED/GREEN and independent verification remain required.

### L30 — Helper import boundary, 2026-10-23

A answered once. PI requested root helper move; parent reproduced the forbidden tester import (CLAUDE.md:609). Approved L31.

### L31 — Approve helper relocation, 2026-10-23

User (verbatim):

acepto 1!

Approves backend/src/rtb/policy_admission.py instead of campaign/policy_admission.py; tests unchanged. Replied approve-root-leaf once (msg_375e54fccee8). Four test aliases corrected to existing test_orchestrator_{integration,launcher,report_emission,live_e2e}.py within approved A scope. No live tests; implementation and verification pending.

### L32 — Native capital integration blocker, 2026-10-23

RED admission4/driver2/MCP1; GREEN16. First wide run21failures (wrapper exit0 misleading). Native parser excludes deposits from deals; ingest stores backtest_openings; T2a incorrectly requires a balance Deal. Parent reproduced test_production_path_integration.py::TestTheWholeProductionPath::test_a_minted_candidate_is_driven_to_approved_for_demo:1failed/3.66s, INCONCLUSIVE/exit4 UnevidencedCapitalError. Earlier proof missed this contract. No fabricated deposits/defaults. Subsequent closure540pass; added suites304pass/5capital failures/6live deselected. Scratch retained; risk1/3.

### L33 — Authorize native capital correction, 2026-10-23

User (verbatim):

1

Approves correction now: robustness/input.py, campaign/montecarlo_gate.py, driver.py and four listed tests. Same-backtest opening feeds extraction, fresh/reloaded measurements and gate. Preserve legacy hashes/records; missing/invalid evidence refuses. Replied once to msg_89e516750021; verification pending.

### L34 ? T2b implementation, 2026-10-23

PI task_fd3da72cb0ec/ctx_6ec595f687bb, S3/S6: root SELECT-only admission helper wired into creation, mission, doctor, job admission and driver before writes. Closed-campaign refusals preserved. Same-backtest opening feeds fresh/reload/gate; invalid/missing/conflicting capital refuses, legacy unchanged.
RED:admission4,driver2,MCP1,capital9,conflict1. GREEN:closure551/exit0,consumers674/exit0,production-path57;7live tests deselected/not run. Policy/input/gate135pass. Baseline711a62a4 probe identical; ruff/diff clean. Initial21failures masked by wrapper exit0 were corrected. Approved obsolete helper draft removed after relocation. Scratch:%TEMP%/t2b-9Msn. Driver-front live fixture still uses legacy config; no live proof claimed.

### L35 ? Independent verification, 2026-10-23

mc_t2a_verify:203pass/3live-deselected/exit0/75.75s; actual API-layering checks in test_permissions.py:2pass/112deselected/2.76s. No blockers. Native parser->ingest->fresh MC->gate->reload->recall parity, missing/invalid/conflicting evidence and same-backtest binding passed. Rejected preparation leaves DB hashes/dispatch unchanged; authorized legacy mission replay, codec and recall match711a62a4.
Parent:previously failing production test1pass/exit0/4.25s; layering2pass/exit0/1.98s. Scratch:%TEMP%/rtb-t2b-verify-6fggifmo (snapshots/admission/native/parity-refusal/malformed-pin proof JSON),mc-t2b-parent-5bd31645c29845f9bce4bb0c65f70d5a,mc-t2b-layering-584cf0c731d542c6b08ca01b2bce3fd4; retained. PI retained; none reclaimable. Risk1/3; RDD OFF, assessment unassessable/high (inventory), no review approval. Form/T3/browser/live/timing remain pending. Rollback: this admission/capital source, fixtures/tests and associated docs; no migration/data rollback. One coherent unit keeps strict admission and the native evidence needed by admitted pipelines together.

### L36 ? Backend commit and form mapping, 2026-10-23

Commit79ef1db6e6a5caf6e8e049261f3c8cc5bbc7196c:21files,1029+/121-. PI task0dc9afe5f9da/ctx490afb7e2b17 removed only the new-test EOF blank; parent checked before commit. Map: raw JSON accepts policy, guided descriptors excluded it and nullable serialization omitted required nulls. Parent confirmed version1 is format metadata, not risk. T2c scope: schema/form/types/tests/docs, blank risk inputs and explicit ruin choice; no defaults/costs/dependencies/live work.

### L37 ? Guided-policy implementation and verification, 2026-10-23

PI task_c8c029039813/ctx_6127440feaa8: nested descriptors/fixed version/DD choices, blank inputs, explicit ruin, raw-overwrite notice. RED backend3/frontend5; GREEN backend189, frontend52, full frontend1237/7skip; tsc/oxlint/ruff/diff clean.
Independent mc_t41_verify:52frontend/153backend plus actual-metadata DOM->API probe passed; complete enabled/disabled policies201, incomplete/invalid422 with unchanged DB hashes. Nonpolicy descriptors, optional/collection payloads and raw JSON match79ef1db6. Parent52pass/exit0/30.92s. Scratch:%TEMP%/t2c-98uD,t2c-independent-z7vc9wj9,t2c-independent-location.txt,mc-t2c-parent-078b38ec7649473fabe8a87b12449155 retained. No blockers. Advisory: enabled ruin needs outer remaining floor=100-critical loss; baseline and candidate agree, fieldset explains it. No live/browser/timing proof. Rollback: metadata/form/types/tests and associated docs only. Risk3; RDD OFF; no native approval claimed.
