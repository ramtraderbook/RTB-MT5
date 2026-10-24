# Monte Carlo robustness: bounded design and delivery log
Objective: make Monte Carlo acceptance, instrument-specific cost stress, and retained reports meaningful without expensive retests. Status: implementation authorized on 2026-10-23 through the exact PI session; pending policy decisions must not be guessed.
Branch: `ramtraderbook/monte-carlo-robustness-implementation`; implementation base: `7361ec9690607e68a7e3323a15b50740552f0214` (`main`). Delivery: `ask-on-risk`, resolved to `feature-branch-chain` by L22; local work-unit commits authorized, no push, merge, or publication.
Verification: structural readback for this document; future implementation uses existing pytest, Vitest, and isolated Playwright checks plus a measured runtime comparison.

## Specs

### S1 — Preserve a small, fast scope
> "buscamos mejora solo si aplica sin sobreoptimizar ni alargar los tiempos de duracion de pipeline."
> "no somos un programa experto en montecarlo como para perfeccionar de sobre manera..."

Use existing closed trades and initially 1,000 simulations (not a sufficiency claim). No MT5 retest loop, OHLC/tick reconstruction, new infrastructure or dependencies to imitate SQX. Acceptance: zero added backtests; compare engine and whole-stage time/memory on identical inputs. Numeric budget remains D4.

### S2 — Use instrument-specific costs, never generic spread/swap defaults
> "en el tema de spread y swap, ya sabes que depende de cada activo, asi que no esta bien colocar valores por defecto..."
> "sugiero variaciones en el spread o swap establecidos para el activos que esta RUN en el pipeline..."

Use evidenced instrument/broker/profile/currency/exposure costs; recorded zero is valid, missing is not zero. Prioritize authorized MT5 and official broker evidence. LLM proposals retain source/date/units; current quotes or advertised minima do not establish historical ranges. Missing evidence or out-of-authority estimates pause preparation. Subtract only incremental adverse costs: never duplicate original commission, swap or spread.
Acceptance: tested unit/volume/currency conversion; adverse handling of both positive and negative swap; source and calibration recorded; missing/unsupported inputs visibly reported without silently claiming complete stress coverage.
Cost stress approximates economic deterioration, not a full execution retest. L39 makes it mandatory for new RUNs: pause preparation until required data and ranges are complete and validated, then continue before evaluation; never bypass, statistically reject, or rewrite history because data is missing.

Approved model (L46): retain original recorded swap in net PnL and subtract only a variable additional adverse amount per lot and charge-night. Freeze sourced instrument/broker ranges, currency and applicable calendar before the RUN; no generic values, duplicate original charge or unsupported coverage claims. This is a bounded cost shock, not exact historical-charge reconstruction.

### S3 — Make approval useful without claiming guarantees
> "quiero estar seguros que este modulo de montecarlo este funcionando bien y sea lo mas adeacuado para garantizar que una estrategia aguanta a las variaciones del mercado y no simplemente fue sobre optimizacion o suerte!!!"

Improve evidence, not guarantee future performance. All enabled criteria must pass: declared adverse DD budget, minimum P10 profit/initial capital, optional enforced ruin-frequency ceiling and separate critical-loss threshold. Approve explicit adverse DD level and numeric limits; examples are not defaults. Candidate failure rejects; missing configuration pauses preparation. With identical inputs/draws/policy, added adverse cash costs cannot turn rejection into approval. Enforce optional ruin end-to-end or explicitly refuse unsupported configuration.
Acceptance: decision/stored reason/report agree; preserve pre-final-OOS isolation, canonical bindings, deterministic reruns/resume. Never tune thresholds to final OOS or candidate outcomes. Operational values remain D1.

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

`Ej:` values are examples only. Freeze validated operational values before evaluation; never tune to pass. L13: use approved authority or pause. D1 covers per-RUN values, not default invention. Preserve monetary quantiles and historical verdicts.

### S4 — Improve the actual report surfaces and retain comparable evidence
> "intervenimos al modulo de backstesting y analisis de sensibilidad para guardar y mostrar los resultados en las interfaces (http://127.0.0.1:8010/reports/index.html y http://127.0.0.1:8010/reports/final-results.html?   ) para en el futuro poder comparar los resultados de todos estos analisis con los resultados de operativa real y demo y poder decidir si descartar o continuar con las EA"
> "maxima consecutiva loss + esperanza matematica....."
> "no. en este momento soluciona el tema de las metricas y su presentacion"

Implement the added metrics/table NOW (L54), not deferred: profit/DD with explicit money and capital-% basis, profit factor, win %, return/DD, losing streak, expectancy and defensible stagnation units; preserve existing ruin summaries. Target the generated catalogue and static final-results journey plus retained backend reports. Reuse the same simulations and stored cost/policy context; no extra filters or low-win-rate rejection.
Acceptance: source/result/UI parity; no GET simulation, historical rewriting or fabricated legacy quantiles. Compute ratios per simulation before summaries; represent undefined denominators honestly. Compare original versus adverse levels: favorable lower tails, adverse upper tails; marginal columns are not one joint scenario. Label extremes "worst observed", never guaranteed 100% future coverage. Shuffled trade-slot stagnation cannot be labelled calendar days; expose its actual unit/model.
Definitions (L55): use levels50/60/70/80/90/92/95/97/98/99 plus worst. Percent units use100xratio; DD denominator is evidenced initial capital. Win% counts kept breakevens but no omitted trades; PF=positive net outcomes/absolute negative net outcomes; return/DD=net/cashDD. Undefined quantiles are conditional on defined samples, with coverage/reasons. Stagnation counts consecutive non-new-high trade slots, including omitted flat slots. Original is the unstressed bound sequence. Existing gates/random draws/scalars stay unchanged.

### S5 — Implement under exact PI coordination in an isolated workspace
> "solo estamos analizando, planificando, disenando, aun no apliques nada"
> "cuando te autorice orquestas todo el trabajo con la sesion d ePI que te indique?"
> "creo que ya debemos crear el worktree!!"
> "aprobado: 1. Preparo un único documento en el repositorio con alcance, decisiones pendientes, tareas y pruebas necesarias. Sin una montaña de documentación."
> "Primero responde mi pregunta y luego crea el doc."

L6 authorized implementation/results/UI/runtime verification through PI session `01a16948-e795-72f8-9758-ff085cf9d542`. Parent owns planning/scope/git/independent checks; PI owns bounded implementation. No implied numeric settings, compatibility choice or substitute agent. T1 was read-only. Before dispatch define exact edit surfaces/checks. No active DB mutation, service restart, live tester, publication, push or merge without separate authority.

### S6 — Prepare automatically within previously approved authority
> "los costos por activo: los defines tu investigando en la red/web (es aceptable pasarle este enunciado el LLM que correa el pipeline???"
> "si apruevo. continua con el trabajo y la delegacion... no olvides actualizar docd, claude.md"

L13 approved prepare -> resolve authorized settings -> validate -> freeze -> evaluate. Complete approved profiles proceed automatically; agents remain within approved methods/bounds. Missing evidence/limits or out-of-authority choices pause before evaluation; never fall back to legacy or turn absence into zero.

Acceptance: existing canonical lifecycle freezes authorized settings; rejected preparation makes no partial campaign/evaluation writes; history/authorized in-flight work stays unchanged. This implementation launches no RUN. LLM research cannot invent tolerable loss, tune failures into passes, label web estimates measured or override validation. No broker credentials, remote authority or embedded engine web research implied.

Legacy start boundary approved in L25: an old campaign without declared risk limits that never started must use a newly created campaign with explicit limits; keep its old record/pin intact. Preserve already-authorized in-flight campaigns and historical results. A saved configuration alone is not proof of execution. Before implementation, map objective persisted execution/authorization evidence; do not guess a date cutoff or grandfather every pin. Tests must prove refusal before writes/dispatch for never-started legacy campaigns and unchanged behavior for genuine in-flight/history. This is implementation permission, not permission to create or start a live campaign now.

L29 requires explicit risk limits at first configuration save, without an unpinned exception. Monte Carlo uses evidenced starting capital.

#### T2a authorized surface additions (2026-10-23)

The user explicitly approved these additions to the original T2a writer scope:
- `backend/src/rtb/reporting/copy_es.py`
- `backend/src/rtb/reporting/html_robustness.py`
- `backend/src/rtb/api/models.py`
- `backend/tests/test_api_campaign_create.py`

These cover truthful policy report labels/notes and strict API/config field parity. `backend/src/rtb/mission/__init__.py` was already allowed; exclude only absent new policy data to preserve historical mission digests. Correct all known T2a blockers together, then run the assigned tests plus API/report/mission regression checks. Preserve legacy outputs. This authorizes no live campaign, deployment or additional files.

### Design and boundaries

Design fixes metric definitions, evidence/conversion rules and reproducibility. Before evaluation each RUN freezes approved risk limits, evidenced capital/sizing, instrument/broker profile, sourced cost ranges/units, methods/count/seed through the existing canonical lifecycle. Reusable validated profiles are allowed; universal costs, mutable overrides, tuning against outcomes and rewriting history are not. Missing mandatory coverage pauses preparation, never rejects a candidate (L13/L39).

Keep outcome/volume/side/exposure aligned; subtract only incremental adverse costs with evidenced conversions. Config/driver/storage/report decisions must agree. Bounded summaries retain undefined values honestly; record EA/parameters, symbol/window/input, capital/sizing, source/ranges, seed/methods/versions and verdict/coverage/reasons. Preserve final holdout independence, initial simulation plus integrity recomputation and frozen ownership. Demo/live monitoring is outside scope; later comparisons require matching horizons/sizing/units/coverage, and cash-PnL simulation does not recalculate compounding.

### Pending decisions - no operational values selected

| ID | Status / boundary |
| --- | --- |
| D1 | Units/preparation resolved (S3/S6); user-approved per-RUN thresholds and adverse DD level still required. Examples are not defaults or tuning targets. |
| D2 | Mandatory sourced costs (L39); actual instrument ranges/evidence required per RUN. Supported implementation/proof follows T3a-T3c, not a bypass. |
| D3 | L54 requires metrics and presentation now. Derive explicit definitions/units and retained percentile table; no deferral or new acceptance filters. |
| D4 | Representative sizes and whole-stage time/memory budget; measure before claiming unchanged duration. |
| D5 | Reuse immutable configuration/version lifecycle; preserve historical verdicts and no GET resimulation. |
| D6 | Implementation authorized2026-10-23 through exact PI01a16948-e795-72f8-9758-ff085cf9d542; no substitute. |

### Evidence and source map

Historical f17e06c1 gate compared observed DD with P90 and ignored ruin ceilings; current proof is in the Log. Core paths: campaign/montecarlo_gate.py, orchestrator/driver.py, robustness/{input,engine,costs}.py, reporting/{robustness,recall}.py and tester/receipt.py under backend/src/rtb. Actual static UI: frontend/report/final-results/presentation.mjs, backend/src/rtb/storage/final_results_report.py.

[SQX methods](https://strategyquant.com/doc/monte-carlo-tests/) distinguish trade manipulation from retests; [selection research](https://scholarworks.wmich.edu/math_pubs/40/) motivates separate overfitting checks. Screenshots'1000/Exact/10%skip and retest spread30-55/slippage4-7 are not portable defaults: units, full-sample and truncated settings remain unverified. Do not compare money profit directly with percentage DD.

### Verification

For deterministic changes, observe behavioral RED before source edits, then GREEN. Test adverse-cost monotonicity, effective limits, conversion/sign/no-double-charge, explicit missing evidence, paired sampling/omission invariants, source/result/UI parity, pre-OOS isolation and deterministic historical replay. Older GET/recall must not simulate or rewrite evidence. Preserve failed/skipped/pending proof in each Log entry.

Use installed pytest with -B, no cache, external scratch and no live markers. Run affected public interfaces plus legacy differentials against isolated baseline; committed tests never read git history. Consumed-contract/persisted-format changes require independent verification. Frontend uses focused Vitest plus its applicable suite; browser uses playwright.final-results.config.ts with isolated RTB_FINAL_RESULTS_BASE_URL and external RTB_FINAL_RESULTS_EVIDENCE_DIR. Measure engine AND complete stage including integrity checks, with identical input/count/environment, zero added tester calls; D4 remains open. No active DB/service/worktree mutation or scratch cleanup.

## Tasks

| Task | Specs | Route | Status / evidence | Commit |
| --- | --- | --- | --- | --- |
| T0 Isolated design | S5 | Inline passive doc | Complete, structural readback | 04d55af1 |
| T1 Readiness map | S1-S6 | Exact PI read-only + parent | Core maps complete; subsequent unit surfaces reconciled before dispatch | — |
| T2 Policy/preparation | S3/S6 | Exact PI writer | Risk admission/form and cost preparation verified; guided cost entry pending | See T2a-T2c/T3c |
| T2a Declared gate/recall | S3/S4/S6 | Exact PI writer | Verified including native-capital correction L35; legacy preserved | 6011d1ac + T2b |
| T2b Admission/native capital | S6 | Exact PI writer after T2a | Verified L34-L35; new/never-started policy required, authorized history preserved | 79ef1db6 |
| T2c Guided policy | S3/S6 | Exact PI writer, user-selected | Verified L37, no defaults; Risk3 | 62875503 |
| T3 Instrument cost stress | S1-S2/S6 | Exact PI writer | Authorized L39: mandatory preparation, frozen provenance, bounded adverse costs and recovery | — |
| T3a Native facts/receipts | S2/S5/S6 | Exact PI writer | Verified L43; optional current facts and receipts preserve legacy identities. Risk1/3. Mandatory cost readiness still pending | 5d7ba253 |
| T3b Cost contract/engine | S1-S4/S6 | Exact PI writer, user-selected | Verified L47; optional sourced costs through engine/gate/retained backend reports; Risk1/3 | cfed723c |
| T3c Mandatory cost preparation | S2/S6 | Exact PI writer after T3b | Verified L52; strict partial-pin correction passed; Risk1/3 | 98fb5e85 |
| T4 Reports/evidence | S4 | Exact PI writer | T4.1 complete; remaining bounded metrics/context pending | — |
| T4.1 Existing trade-risk summaries | S4 | Exact PI writer | Offline/independent proof passed; exact-backtest units. Browser/integrated/performance proof pending | 41a9ebb7 |
| T4.2 Expanded metric evidence/presentation | S1/S3-S5 | Exact PI, user-selected; mapping then bounded writer | Required now L54; RED/GREEN, historical parity, independent contract check and runtime/browser proof | pending |
| T5 Whole-feature checks | S1-S5 | Parent + high-risk independent verify | Whole-feature historical/holdout/UI/runtime proof pending; scoped results in Log | — |

Authority comes from L6 and later user decisions, not checkboxes. Sequential exact-PI deliveries; parent owns git, narrow surfaces and independent checks. L22 authorizes feature-branch-chain local work-unit commits despite the advisory400-line heuristic; main/push/PR/merge/deployment remain outside scope.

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

Design owns rules; each RUN freezes values. Created isolated monte-carlo-robustness-design from f17e06c1; setup skipped, no source/live/publication actions. Mirror12915 verified; existing workspaces preserved.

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

PI map: missing deposits fell back to config10000; not evidenced capital. Preserve absent-policy JSON AND mission digest; global exclude_none is unsafe. T2a optional policy, T2b mandatory preparation. Risk1/3; RDD OFF; main interpreter with worktree PYTHONPATH, no defaults.
### L15 — T2a implementation evidence (partial), 2026-10-23

PI task_d89ef338ceb3/ctx_cd2fd11339e2: optional policy RED7, GREEN511; legacy serialization/engine/mission/views matched base. Extra consumers1/346 failed API parity; mission/report fixes required (L16-L18). Diff598+/17- plus298-line test; rollback backend slice/docs. Scratch:%TEMP%/t2a-scratch,t2a-diff-IIyE retained. Risk1/3; later proof L19-L21.

### L16 — Report authorization and reproduced API blocker, 2026-10-23

User approval (verbatim):

autorizo: 1. approve-both — Autorizar ambos archivos para mantener coherencia entre cálculo e inform

Report paths approved. Reply to closed dispatch refused; PI retained, no retry claimed. Parent API parity RED:1failed/5passed/1.45s (missing risk_policy). Scratch:%TEMP%/mc-t2a-confirm-87bb9d359c7d48bcb61c1257d1bd7026 retained. L17 authorizes API fix and retry; mission omission must affect only absent policy.

### L17 — API correction authorized, 2026-10-23

User (verbatim):

autorizado: 1. approve-api-and-test — Autorizar ambos archivos y corregir la incompatibilidad. Recomendado.

Both API paths approved. Retry exact PI for API/mission/report fixes; RED L16 and independent verification required. No operational risk/deployment/commit authority added.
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

Verified T2a codec/gate/API/mission/report/recall form one coherent unit despite the advisory400-line heuristic; no PR exception. Rollback removes optional policy. Proof L18-L21 unchanged; RDD OFF. T2b admission awaited L25; T3 conversion/ranges pending. Planning04d55af1, display41a9ebb7; no live/publication work.

### L24 — Local delivery checkpoint, 2026-10-23

T2a commit6011d1ac2323f998ce10999b73943681c12db2c3:26files1352+/30-, proof L18-L21. Parent confirmed creation freezes config and drive verifies pin; pin alone is not execution. L25 approves legacy handling. T3/browser/performance pending.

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

Mapped S3/S6 admission before writes: creation, mission, doctor, jobs and direct driver. SELECT-only authorization evidence: post-authoring transitions, drive/staged jobs (including queued), mission bindings; pin alone insufficient. Parent checked admission.py:128-182 and mission/schema. No migration/date cutoff/pin rewrite. Canonical validation/replay preserved; form separate. Risk1/3, RED/GREEN and independent proof required.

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

PI task_fd3da72cb0ec/ctx_6ec595f687bb: SELECT-only strict admission before writes; closed/authorized history preserved. Same-backtest opening bound through fresh/reload/gate, invalid/missing/conflicting refuses. RED admission4/driver2/MCP1/capital9/conflict1; GREEN closure551,consumers674,production57,policy/input/gate135;7live excluded. Baseline711a62a4 identical,ruff/diff clean. Initial21 failures masked by wrapper exit0 corrected. Scratch t2b-9Msn retained; live driver-front fixture remains legacy. Commit79ef1db6, independent L35.

### L35 ? Independent verification, 2026-10-23

mc_t2a_verify:203pass/3live-deselected/75.75s; layering2pass/112deselected/2.76s. Native parse->ingest->MC->gate->reload->recall and capital refusals passed, DB/dispatch unchanged; authorized legacy/codecs/recall equal711a62a4. Parent production1pass4.25s,layering2pass1.98s; all exit0, no blockers. Scratch retained:rtb-t2b-verify-6fggifmo,mc-t2b-parent-5bd31645c29845f9bce4bb0c65f70d5a,mc-t2b-layering-584cf0c731d542c6b08ca01b2bce3fd4. Risk1/3; RDDOFF, assessmentunassessable/high, no reviewapproval. Rollback admission/capital sources+tests/docs, no migrations. UI/T3/browser/live/timing pending then.

### L36 ? Backend commit and form mapping, 2026-10-23

Commit79ef1db6e6a5caf6e8e049261f3c8cc5bbc7196c:21files1029+/121-. PI task0dc9afe5f9da/ctx490afb7e2b17 removed only redundant test EOF blank; parent checked. T2c map: raw JSON accepted policy, guided metadata omitted it and required nulls. Format version1 is metadata, not risk. Blank inputs/explicit ruin, no defaults.

### L37 ? Guided-policy implementation and verification, 2026-10-23

PI task_c8c029039813/ctx_6127440feaa8: nested descriptors/fixed version/DD choices, blank inputs, explicit ruin, raw-overwrite notice. RED backend3/frontend5; GREEN backend189, frontend52, full frontend1237/7skip; tsc/oxlint/ruff/diff clean.
Independent mc_t41_verify:52frontend/153backend plus actual-metadata DOM->API probe passed; complete enabled/disabled policies201, incomplete/invalid422 with unchanged DB hashes. Nonpolicy descriptors, optional/collection payloads and raw JSON match79ef1db6. Parent52pass/exit0/30.92s. Scratch:%TEMP%/t2c-98uD,t2c-independent-z7vc9wj9,t2c-independent-location.txt,mc-t2c-parent-078b38ec7649473fabe8a87b12449155 retained. No blockers. Advisory: enabled ruin needs outer remaining floor=100-critical loss; baseline and candidate agree, fieldset explains it. No live/browser/timing proof. Rollback: metadata/form/types/tests and associated docs only. Risk3; RDD OFF; no native approval claimed.

### L38 — Cost-evidence readiness, 2026-10-23

Read-only PI task_db4d740fd899/ctx_a90040a5c520 and task_f9a267dfe8ab/ctx_8b7054acf339 completed at a3a2a4ca; retained/ACKed. Missing native facts confirmed in profile_probe.py:579-595. Current properties are not historical evidence; same currency alone cannot establish conversion, weekday is not cutoff, and date crossing misses rollover. MQL5 marketinfoconstants/OrderCalcProfit references in evidence map. Mandatory choice resolved L39; later model correction L45.

### L39 — Require costs and resume after obtaining evidence, 2026-10-23

User (verbatim):

1 se pausa hasta conseguir los datos y poder continbuar

Select option1: mandatory validated instrument cost stress for new RUNs. Missing/unsupported required evidence pauses preparation until data is obtained and validated; this is not strategy rejection or cancellation. Revalidate and freeze before evaluation, preserving historical results and authorized in-flight work. No generic/default ranges, silent bypass, live/broker access or automatic external research authorization added.

T3a adds optional observed calc/profit-currency/swap-mode/rollover-weekday facts without changing absent canonical identities. Reuse native capture/provenance; no extra calls or historical inference. Exact PI source/tests/docs; parent git and independent proof. Full readiness/stress/report follows, not implied by T3a.

### L40 — Receipt consumer boundary, 2026-10-23

PI task_bc2da9342c5e/ctx_b1d7381d3c48 asked msg_ec2e098eeb2b, amended msg_2a8dd995fcb8: strict receipt validator refused new facts. Correct test is existing test_professional_receipts.py, not absent test_execution_receipt_snapshot.py. Parent confirmed; approval L42. Draft closure280pass only; final proof L43. Scratch /tmp/t3a-EmeC retained.

### L41 - T3a native facts, 2026-10-24

Initial T3a optional-facts delivery: RED24 plus worker baseline probe; closure280pass, absent identities equal8afff0a8. Receipt addition awaited L42; complete proof L43.

### L42 — Approve receipt compatibility scope, 2026-10-24

User (verbatim):

1

Select approve-receipt-surface: backend/src/rtb/execution_receipt_snapshot.py and existing backend/tests/test_professional_receipts.py. Accept exactly the four optional native facts using shared validation; preserve absent-field behavior. Continue same PI task, demonstrate receipt RED/GREEN and rerun closure including receipts before independent verification. No new operational defaults, live action or additional surface authorized.

### L43 - Verify T3a native facts and receipts, 2026-10-24

PI task_bc2da9342c5e/ctx_b1d7381d3c48 succeeded; retained before ACK. Self-checks:371 closure +223 consumers passed; behavioral RED and absent-fact differential reported. All10 modified paths within approved scope.
Independent mc_t2a_verify:371 closure passed/140.83s,2 layering passed;16 forged provenance cases and direct declarations/corrections refused without writes/launch. Enriched receipts roundtrip/store/reload;5 invalid receipts refused with unchanged DB hash. Absent profile/v2/receipt identities and persisted state match8afff0a8; only migration-bootstrap timestamps normalized. Baseline rejects new fact keys, candidate accepts them. No blockers. Parent rerun:90 receipt tests passed/53.57s/exit0.
Scratch retained:%TEMP%/rtb-t3a-verify-s1534upj and mc-t3a-parent-68c3087401e046cd9552bcf3b732f37d. Flat receipts validate values/bindings; v2 admission owns provenance. Native assess unassessable/high (pre-existing untracked scratch); RDD clone OFF. Risk1/3. Rollback: optional facts, capture/authority/receipt adapters, tests and related docs. No extra native call or live proof. Cost preparation/stress, browser and runtime proof remain pending.

### L44 - Map the next cost-preparation unit, 2026-10-24

T3a committed5d7ba253. Exact PI read-only task_303a266149f6/ctx_d11d55e5a089 maps minimal recoverable preparation, calibration/coverage decisions and exact next edit surfaces. No writer or operational values authorized by this map; source/receipt proof stands at L43.

### L45 - Correct cost assumptions; model proposal, 2026-10-24

Maps task_303a266149f6/ctx_d11d55e5a089 and task_2c7c09b2b02d/ctx_b8aa6089a5b4 settled/retained/ACKed; no source edits. Parent confirmed existing-profile binding before creation (campaign_creation.py:232) and current-only observation (profile_probe.py:603-630). PI retracted current-mode-zero, date-only rollover and historical-data-impossible inferences, plus bypass/new-RUN-only alternatives. Mandatory recoverable preparation stands. Proposed additive swap per lot/charge-night; parent requested model approval, resolved L46. One premise challenge completed; no debate loop.

### L46 - Approve bounded additive swap stress, 2026-10-24

User (verbatim):

si

Approves the preceding proposal: variable additional swap per lot/charge-night, specific to asset/broker, sourced ranges/calendar before RUN, no defaults or double charge; not exact historical reconstruction. No numeric ranges or live access selected.
T3b: declared versioned cost contract through configuration, input identity, aligned simulation, gate/reload and retained report context; absent legacy field stays byte-compatible. T3c adds mandatory new/never-started admission before writes after T3b proof. Parent owns git/task log; exact PI owns bounded behavior/tests/docs. Forecast roughly800-1200 authored lines, one coherent high-risk unit under approved feature-branch-chain (heuristic, not a hard cap). Offline deterministic RED/GREEN and public-interface differential checks, then independent verifier; no extra tester calls. Mandatory admission/full UI/runtime proof must not be claimed from T3b alone.

### L47 - T3b implementation dispatch, 2026-10-24

PI task_be9a71f15da5/ctx_905f3cb62429 succeeded from61492d06, retained/ACKed. RED84fail/15pass used partial scaffold (not pristine behavioral RED); GREEN99new,592closure,512consumers/3live-excluded; two nullable fixture failures corrected. Independent592pass/175.29s plus native ingest/gate/reload/recall, cutoff/gap/fold/currency/refusal/no-write, dropout/sampling/escaping and absent-byte/hash/history differential passed; parent99pass/5.30s. Ruff/diff clean. Full proof memory13123/13126.
Synthetic500trades/1000sims/5reps:base .117-.126s20.1MiB,legacy .121-.125s,stress .160-.164s23MiB; not whole-stage proof. All scratch retained (gpI33FJ4/t3b-impl,rtb-t3b-verify-xxk3zqft,parent86ea07df9fc847d8bb5f63fa21da7717). Risk1/3,RDDOFF, assessunassessable/high. Coherent1570line unit; rollback cost contract/engine/bindings/report/tests/docs, no historical rewrite.

### L48 - Bound mandatory cost admission, 2026-10-24

T3b committed cfed723c (21files1583+/51-). Read-only PI task_83cf70c20a31/ctx_64fe4ca5dda5 settled/retained/ACKed; parent checked UTC scope and fixture paths. T3c reuses SELECT-only declarations/history before writes/capture/dispatch, then selected-profile facts/currency/broker-period validation. Profile-only preparation and authorized history remain usable; pins alone never authorize execution. Bind-time coverage still guards actual trade exits.
PI task_7105aafffd1d/ctx_91cfeefcb74e dispatched at30464952 with exact source/tests/docs surfaces; parent owns taskdoc/git. TEST_COST_STRESS is test-only. Behavioral RED, affected closure/differential, Risk1/3 verifier and parent rerun required. Forecast600-1000lines advisory, approved feature-branch-chain. T4/full-runtime proof pending.

### L49 - Hold test-fixture scope decision, 2026-10-24

T3c partial: behavioral RED14failed17passed31collected, pristine source; first closure20failed1503passed4deselected/476.20s. Static runner profile lacked risk/cost declarations; PI reported2baseline failures. Ask msg_7502b7a2132d requested only that JSON; no approval or outside edit yet. Parent checked missing fields/failing logs; local placeholder cancellation was NOT consent. Decision resolved L50; full evidence memory13130.

### L50 - Authorize runner test-profile alignment, 2026-10-24

User (verbatim):

acepto

1

Approve only backend/tests/fixtures/unattended-mission-runner/config/profile.json: existing TEST _PROFILE risk_policy and TEST_COST_STRESS literals, no operational defaults. Reply msg_54db97e84c24 accepted once for msg_7502b7a2132d; delivery_b917a25bc340 ACKed. Same PI task resumed; parent owns doc/git.

### L51 - Independent T3c finding and bounded correction, 2026-10-24

Original PI closure1523pass4live-excluded, parent28pass. Independent mc_t2a_verify:1523pass/502.26s and WAL-aware public/history/clock proofs passed except malformed explicit risk with absent cost classified as legacy before validation. HTTP still422/no writes/launch; helper/diagnostic regressed vs30464952. One bounded correction/recheck authorized; resolved L52. Full evidence: memory13139 and scratch rtb-t3c-verify-7i4jz3uj. Risk1/3,RDDOFF; assessment unassessable/high. Prohibited scratch deletion was cancelled;1523setup errors were infrastructure, not test outcomes. Preserve scratch.

### L52 - Close T3c correction and verification, 2026-10-24

PI task_7a84d71a6b14/ctx_a24a92b6cf90 succeeded, retained before ACK: present declarations validate before legacy classification. Behavioral RED6failed2passed; GREEN36admission; closure1531passed4live-excluded/500.71s/exit0; ruff/diff clean. Existing Starlette warning retained.
Independent blocker-only recheck PASS: unchanged guard baseline/candidate exit0; malformed started HTTP422/corruption detail/no launch/logical DB unchanged. Valid risk-only started/mission-authorized202 and historical GET match baseline; never-started422/no mutation. Focused36passed/34.10s. Parent36passed/34.08s/exit0. Prior L51 full independent proof stands; no new sweep. Scratch rtb-t3c-recheck-r_l2w4lb and mc-t3c-corrected-parent-2ea3d0bfed44446d96e6a2a7f64f276f retained.
Rollback unit: generalized admission/profile-cost/window checks with their fixtures/tests and docs; no migration. Risk1/3 shared admission/history; RDDOFF, no native approval. Over400 lines remains one coherent unit because shared admission consumers need aligned fixtures; approved feature-branch-chain, no publication. T4 guided costs/static context and whole-stage/browser proof remain pending; no operational values chosen.

### L53 - Map remaining UI and hold D3 scope, 2026-10-24

T3c commit98fb5e85:18files1069+/98-. Read-only PI task_ab9a84901dd6/ctx_577904825c98 settled/retained/ACKed; map memory13145. Parent confirmed campaign_schema.py128-135 excludes costs: guided creation cannot yet supply the mandatory declaration; raw JSON can. Static final-results receives stored costs but omits their display and pinned policy context. Existing authorized work: guided blank cost fields and stored report context. D3 remains a real scope choice: recommend deferring new engine metrics/SQX-style table/stagnation, not silently approving them. No browser or representative whole-stage proof yet. CLAUDE.md/BACKTESTING.md verification status reconciled; no source change.

### L54 - Require metrics and presentation in this delivery, 2026-10-24

User (verbatim):

no. en este momento soluciona el tema de las metricas y su presentacion

Reject L53's deferral recommendation; implement expanded metric evidence and actual report presentation now. Preserve S1/S3/S5 boundaries. Exact PI maps denominator/drop semantics, stored compatibility and precise surfaces before implementation; no repeat generic approval question. Existing T4.1/T3c proof remains valid.

### L55 - Bind metric definitions and implementation, 2026-10-24

PI map task_823219e58064/ctx_fd6b9d4c0870 settled/retained/ACKed; parent checked reducer/gate/reload/recall. Matrix+keep_mask supports S4 without new draws. Optional versioned distribution must omit absent legacy data; existing aggregate integrity covers new summaries. Map/definitions memory13148. One coherent exact-PI T4.2 unit includes engine/retention/backend/static presentation and tests/docs; forecast1200-2000lines advisory, approved feature-branch-chain. Risk1/3 requires independent verification. Parent owns taskdoc/git; no live/remote/cleanup/install or historical recomputation.
