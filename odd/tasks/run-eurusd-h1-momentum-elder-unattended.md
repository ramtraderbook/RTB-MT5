# Momentum Elder unattended EURUSD H1 RUN
Operational preparation and execution only; no application changes, commits, publication or trading authority.
Branch: existing feat/pipeline-closure-report-06 (preserve unrelated edits). Verification: canonical native author/verify/mint and unattended runner; no fabricated lifecycle evidence.

## Specs

- S1: "Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-10-10"; "TimeFrame:  1 hora"; "Activo: EURUSD".
- S2: "Riesgo: maximo de perdida aceptada 50$ por operacion (puede ser 50$ + comisiones+fees+swap..)".
- S3: "Todo el flujo/pipeline, correlo de manera desantendida/automatica. Solo cuando el riesgo es grande pues te detienes a preguntar..."; "Toda EA debe ser creada de una manera general para que puede ser utilizada en cualquier RUN, en cualquier rango de tiempo. Es decir no debe estar atada a ningun Activo o timeframe o rango de tiempo de evaluacion.".
- S4: "Caída máxima aceptable: 25%"; "Beneficio mínimo del escenario pesimista: El beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)"; "Límite de ruina:  75% del capital inicial, 5% de las simulaciones.".
- S5: "Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados.".
- S6: "Indicators: EMA (19; close); Momentum (18; close; 100)."; "Special conditions: the timeframe is not lower than H1."; "BUY: closing above EMA (19), and Momentum crosses the level of 100 from the bottom up — the entrance is at the next bar."; "SELL: closing below EMA (19), and Momentum crosses the level of 100 from top to bottom."; "Exit: the turn of the Momentum line or the cross of the level of 100.".
- S7: Conversation approvals, each exact human response "si": Momentum exit interpretation; fixed initial 2xATR14 stop; Darwinex-Demo USD10000 initial capital; complete `momentum-elder v1`; scoped use of `C:/MT5/Research-01`. Exact questions and confirmed behavior are retained in Log L2-L6; no approval is inferred for unresolved cost/budget choices.

## Tasks

- T1 [S1,S6,S7] inline operational preparation; done; commit n/a (operations). job-2 completed exit0; compatible READY Model4 EURUSD profile/capital/lot bounds validated, all requested coverage missing_ranges empty, zero campaigns preserved and canonical preview conflicts empty.
- T2 [S4,S5,S7] inline research and validation; done; commit n/a. Operator approved exact hypothetical cost scenario and calendar limitations; domain config load and exact-value assertions passed before any evaluation.
- T3 [S2,S3,S6,S7] inline authored-source preparation through canonical surfaces; done; commit n/a. Native compile/static/smoke/8 semantic examples and mint passed. Library entry indexed registration_pending; no reusable published version claimed.
- T4 [S1-S7] inline canonical unattended RUN and evidence readback; done; commit n/a. Persisted candidate and mission REJECTED/native economic rejection; canonical IS summary and report surfaces verified; no OOS/robustness/Model4 reached. Evidence and limitations in L15.

## Log

### L1 — Original operator request (verbatim)

Hola, vamos a lanzar el pipeline/campana/ flujo completoo, para la estrategia en lenguaje natural/codigo que te voy a compartir mas adelante... Venimos de mejorar/editar, el modulo para generar las estrategias en codigo (lenguaje
mql5) con la respectiva biblioteca (http://localhost:5183/strategies); modificamos mejoramos la cantidad y presentacion de resultados del backesting IS-OOS, mejorarmos el analisis de sensibilidad y montecarlos...
Es decir, en este RUN del pipeline/programa completo, el objetivo es verificar si todo fluje bien, que no tengamos errores y el objetivo es que la estrategia consiga atravesar el flujo entero hasta llegar a aprobado para demo o rechazado para demo....
Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-10-10
TimeFrame:  1 hora
Activo: EURUSD
Riesgo: maximo de perdida aceptada 50$ por operacion (puede ser 50$ + comisiones+fees+swap..)
Si a continuacion, se detalla un activo, diferente, o timeframes diferentes o riesgo diferente, pues lo vas a obviar y vas a utilizar lo detallado anteriormente.
Si te falta alguna condicion o logica, pues tu la estableces segun el contexto dado..
Todo el flujo/pipeline, correlo de manera desantendida/automatica. Solo cuando el riesgo es grande pues te detienes a preguntar...
Toda EA debe ser creada de una manera general para que puede ser utilizada en cualquier RUN, en cualquier rango de tiempo. Es decir no debe estar atada a ningun Activo o timeframe o rango de tiempo de evaluacion.
No te confudas o bloquees por periodos de teimpo utilizados para OS, recuerda que aunque ya hayamos RUN con un activo en un deterimado rango de tiempo, si utilizamos EA diferentes, los resultados seran diferentes, asi que no importa que utilicemos un rango de tiempo OOS que ya hayamos utilizado.
Montecarlo:
Caída máxima aceptable: 25%
Beneficio mínimo del escenario pesimista: El beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)
Límite de ruina:  75% del capital inicial, 5% de las simulaciones.
Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados.

Estrategia en lenguaje natural/o referencia a EA de la biblioteca (http://localhost:5183/strategies):
 The Momentum Elder
AD 4nXdat5ClmBnz

Indicators: EMA (19; close); Momentum (18; close; 100).

Special conditions: the timeframe is not lower than H1.

BUY: closing above EMA (19), and Momentum crosses the level of 100 from the bottom up — the entrance is at the next bar.

SELL: closing below EMA (19), and Momentum crosses the level of 100 from top to bottom.

Exit: the turn of the Momentum line or the cross of the level of 100.

### L2 — Exit confirmation

Question: "¿Confirmás esta interpretación del giro del Momentum?" Human: "si".
Confirmed long exit: closed Momentum starts falling after rising, or crosses100 down. Short mirrored. Execute first tick next bar.

### L3 — Stop and account confirmation

Question: "¿Aprobás ese stop protector?" Human: "si". Proposal: "SL inicial a 2 × ATR(14) de la última vela cerrada, fijo después de entrar y calculado sobre el timeframe de cada RUN." USD50 theoretical price-stop risk plus costs, not gap/slippage guarantee.
Question: "¿Usamos Darwinex-Demo con USD 10.000 de capital inicial para este RUN?" Human: "si".

### L4 — Exact interpretation confirmation

Question: "¿Aprobás **`momentum-elder v1`** para preparar su código con estas reglas?" Human: "si".
Approved display: EMA19 close and Momentum18; buy close>EMA with Momentum<=100 to>100, sell close<EMA with Momentum>=100 to<100; next-bar entry. Opposite closed Momentum turn/cross exits next bar. Fixed initial2xATR14 stop, volume rounded down to <=USD50 theoretical price-stop risk plus costs. One position per instance; no pyramiding, TP, trailing or reentry on exit bar. No invalid-data entries or minimum lot exceeding risk. Generic symbol/timeframe, no embedded RUN dates, minimumH1. Hypothetical examples:99.8->100.2 aboveEMA buys next bar if flat; same cross belowEMA no buy; long100.4->100.7->100.5 exits next bar.

### L5 — External terminal consent

Question: "¿Autorizás usar **`C:/MT5/Research-01`** para consultar datos nativos, preparar los archivos de la EA, compilar y ejecutar los backtests de este RUN, sin operar demo/real ni cerrar procesos ajenos?" Human: "si".
Per-target session permission only; no other external paths, OS configuration or historical mutation implied.

### L6 — Initial observed evidence (2026-10-30)

- Exact-name API GET /strategy-library?name=The%20Momentum%20Elder returned []. This proves only that exact lookup has no candidates.
- API GET /execution-profiles main database has no EURUSD profile; other-symbol READY profiles do not establish compatibility.
- Official https://help.darwinex.com/execution-costs retrieved: EUR5 roundtrip commission example per standard100000EUR lot, automatic account-currency conversion, variable daily swaps and possible rebates. Not a validated USD5 tariff. Asset table redirect loop; /swaps404. No historical adverse ranges/cutoff calendar established.
- Native `flow.authoring.check_prior_attempts` executed on research.db with SQLite URI mode=ro, query_only and authorizer limiting READs to strategy_designs/campaigns/candidates/campaign_robustness_configs/transition_log and denying candidates.params_json. Fingerprint eb12cf5201b948f3e97f73264b8b53a61f3ff85c89dceade71947bf047b0c472; prior_trial_count0, measured_count0, trial_count_for_deflation1, prior_attempts[]. Declared inputs InpEMAPeriod:int, InpMomentumPeriod:int, InpATRPeriod:int, InpStopATRMultiple:double; capabilities closed_bar_signal and fixed_cash_risk. No market measurements read.
- Read-only PowerShell inventory found no terminal64.exe/metaeditor64.exe under C:/MT5/Research-01 at2026-10-30T13:03:51-05:00. Initial optional psutil inventory failed because psutil is not installed; no dependency installed, supported OS query used instead.
- No campaign, isolated database, profile, MQL5 source, compiler dispatch or backtest created. Existing frontend/report edits and unrelated RUN records preserved.

### L7 — Native signing boundary

`doctor.professional_capture.prepare_professional_profile` requires `load_professional_evidence_authority(required=True)` before owned native capture. Its canonical user-local path resolves from environment to `C:/Users/Administrator/AppData/Local/RTB-MT5/professional-evidence-authority-v1.json`, outside both project and granted terminal target. No file read/stat/create was performed there. Request program-only use of existing DPAPI signer (or canonical creation if absent); never display/export/replace a corrupt key. This is a consequential explicit external-target consent stop, not a request to reapprove ordinary pipeline transitions. Costs remain unresolved: current general Darwinex source does not provide historical rates; Darwinex Zero calendar is a separate product and cannot be silently treated as observed Demo fact.

### L8 — Signer permission and bounded native fact observation

Signer question: "¿Autorizás al programa a usar esa autoridad local —crearla mediante DPAPI si falta—, sin mostrar ni exportar la clave y sin reemplazarla si está dañada?" Human: "si". Exact permitted file: C:/Users/Administrator/AppData/Local/RTB-MT5/professional-evidence-authority-v1.json.
Started background job job-1 to observe EURUSD using the existing `rtb.tester.profile_probe --child` inside `OwnedProcessLauncher`, verify exact Job-bound terminal identity/lease, close only that owned terminal, and retain raw preparation facts in backend/var/missions/20261030-eurusd-h1-momentum-elder-001/evidence/native-cost-observation.json. No profile, commission declaration, dataset capture or strategy execution is implied. Result/cleanup pending at launch; see completed evidence in L9.

### L9 — Completed native observation and unresolved cost-model choice

job-1 exited0 after18seconds; independent Job membership and terminal lease checked, final ownership_verified=true, owned terminal closed gracefully. Native facts retained at2026-10-30T18:08:31.879299Z: EURUSD spread2points, point0.00001, contract100000, calc_mode5, profit/accountUSD, swap_mode1, long-7.9points/lot, short+0.8points/lot, native triple weekday3; build6230. No historical rates, strategy measurements, captured execution profile or campaign generated. One nonfatal stdin SyntaxWarning about an owner-name escape occurred; valid output and exit0 observed, no rerun.
Official main-broker clock raw page confirms US-DST UTC+3/standard+2. Main-broker French swaps page says Friday triple; native current fact says Wednesday. Zero documentation gives Wednesday triple and Friday settlement Sunday, but its applicability to Demo is not proved. Proposed extra spread0..1point and swap0..USD3.95/lot/weighted cutoff are a new0..50%-of-current scenario, not validated historical bounds. Full sources, units, dates, conflict and proposed server00:00 weights[1,1,1,3,1,0,0] retained in `backend/var/missions/20261030-eurusd-h1-momentum-elder-001/evidence/cost-proposal.md`. Required explicit scenario/assumption decision; see approval L10. No candidate FAIL for missing evidence.

### L10 — Cost scenario approved

Exact question: "¿Aprobás este modelo como **escenario de estrés hipotético**, dejando esas limitaciones registradas y sin presentarlo como reconstrucción histórica?" Human: "si". This approves additional spread0..1point, additional swap0..USD3.95/lot/weightedcutoff and disclosed NewYork17/Wedtriple/FridaysettlementSunday calendar assumption, not empirical historical proof. No strategy outcome observed. Default program gates remain; no tuning of the approved EMA19/Momentum18/ATR14/2ATR baseline after measurements. No optimization axes; stop multiplier perturbations are diagnostic sensitivity only.

### L11 — Validated configuration and profile-only capture launched

Created own pipeline/profile declaration/preparation JSON. Domain loader initially refused real OAT baseline encoded as integer2 and observed UTC fractional timestamp; corrected operator artifacts to2.0 and seconds timestamp (precise event retained separately), then canonical config load and exact approved-cost/empty-axes assertions passed. No application bug fix or criterion relaxation.
Sanctioned API --init-db created only new mission research.db; SQLite mode=ro verified zero campaigns. Background job-2 runs canonical Doctor --prepare-professional-profile with1200second capture budget, own isolatedDB/pipeline and real-ticks-only. It creates no campaign or strategy measurement; result pending. Declared profile commission5 explicitly represents officialEUR5/standardlot/roundtrip reference, NOTUSD5/observedaccountfee; native tester recorded costs remain authority. Declared sessions mean native availability/no added strategy session filter, not invented trading hours.
Authoring source is independent of capture completion; no native verification/backtest starts until profile evidence and all external-target grants are available. Meaningful Python RED is inapplicable to a new operational MQL5 artifact: canonical static/dependency checks and native compile/smoke/semantic evidence remain mandatory; no synthetic model is substituted for native proof.

### L12 — Generic source and safe mission draft prepared while capture runs

Created strategy.mq5 and strategy-design.json with chart-relative `_Symbol`/`_Period`, no evaluation dates, native minimumH1 constraint, checked own book/side/close history, direct checked kernel mutations and broker-aware cash sizing. Canonical registration validator/static checker (dependencies required) passed with no findings; fingerprint remains eb12cf5201b948f3e97f73264b8b53a61f3ff85c89dceade71947bf047b0c472. H1/H4 relative-dependency and lifecycle structural checks pass, and timeframe_portable=true. Lifecycle structural fixture used zero generation digest only; NOT authority/native proof. Initial example encoding both direction expectations false was refused and corrected to one blocked direction/exit-only expectations without changing approved rules; initial standalone lifecycle call lacked its required digest and was corrected. No native compile/runtime check claimed.
Broader catalogue name scan also found no Momentum/Elder name match. Persisted original coverage-only answer in evidence/prior-attempts.json. Prepared bundle.pending-profile.json with execution_profile_id=null (intentionally non-runnable), own source hash, exact instruction and profile/fee limitations. Own authorization declaration allows eventual finalOOS under canonical admission, no repeats/retries by default: prior-family stop, divergence needs_decision, max24h/100M1/2M4revalidation/1OOS/1drive, expiry30hfromdeclaration. No admission, strategy registration/library entry, mint or dispatch yet.
Further external boundary identified from existing backtest.py: profile-bound execution automatically provisions one-use registry under observed `C:/Users/Administrator/AppData/Roaming/MetaQuotes/Terminal/Common/Files/RTBPending/v1/`. Before any backtest, request precise permission to inspect custody metadata of Common/Files and create only run-owned namespace files there. Terminal/signer grants do not cover it. Do not omit captured Common path, alter ACLs, reset old journals or bypass guards. Shared library default remains project-local backend/var/strategy-library.
Only background capture job-2 was running at L12; completed result follows in L13.

### L13 — Capture and canonical preview passed; Common registry consent boundary

job-2 completed exit0 after6m57s, stderr empty. profile_preparation=completed, real-ticks-only; every captured window has covered_minutes=tradable_minutes and missing_ranges[], including requested training/OOS. Read-only get_selectable/runtime_projection confirm isolated profile1 READY, SHA e2335bb3bd1f85a3ee1c813de30a6afe4a37f2834de86a3e29733872d670eddf, Model4/EURUSD/USD10000/build6230, native lot bounds match design. Profile-only ready=false/no-bound-campaign diagnostic is expected, not a native capture failure.
Canonical read-only preview passed: PREVIEWED, ready_to_author, conflicts[], digest50cb2f585383b4c49a04b7828984159f638f15aa8372173a54e6f70547f964b4, zero campaigns before/after. Initial operator bundle encoding promotion_plateau_radius1 was refused by API decimal-string schema, corrected to string'1' pre-creation without changing behavior; subsequent preview/config checks pass. Own materialized bundle.json, evidence/profile-readback.json and mission-preview.json retained. Compact runner-prepare.json passed canonical load_config without starting transport or dispatch.
Read-only gentle_review assess (RDDoff) could not form candidate due existing undeclared untracked files; nativeRiskunassessable, no reviewer/consent requested. Returned plan requires writerSelfVerification=true and independentVerifier=false without a named high-risk change; obey ordinary checks. First codemode invocation was rejected as direct-only, then direct call supplied that plan. No application changes were made and no unrelated files claimed verified.
Next consequential stop: obtain program-only Common/Files metadata custody reads and run-owned namespace creation under C:/Users/Administrator/AppData/Roaming/MetaQuotes/Terminal/Common/Files/RTBPending/v1/. No writes/readchecks there have been attempted; no native compile/backtest, campaign, registration, mint or library entry yet. Do not alter ACLs/delete/reset existing journals. Once granted, invoke the already-validated canonical shared runner; no routine transition reapproval.

### L14 — Common registry permission and runner launch

Exact question: "¿Autorizás ese acceso acotado para este RUN, **sin cambiar permisos ni borrar o reiniciar registros existentes**?" Human: "si". Scope: custody metadata checks of captured Common/Files and creation only under C:/Users/Administrator/AppData/Roaming/MetaQuotes/Terminal/Common/Files/RTBPending/v1/ for run-owned namespaces; no ACL changes, deletion or resets. Terminal and signer grants remain bounded as recorded above.
Launch the canonical shared `scripts/run_unattended_mission.py --config .../runner-prepare.json` in background with own evidence/stdout/stderr. It re-previews and authorizes the exact bundle, authors/verifies/mints and drives only within frozen native authority. Do not poll, duplicate dispatch, manually replay an uncertain request or adjust source/criteria after measured results. Background job-3 (`Momentum Elder canonical unattended pipeline RUN`) launched. Output files: evidence/runner-stdout.log and runner-stderr.log; canonical client evidence: evidence/unattended-run.json and mcp-stderr.log. Runner completion and checks pending; T3/T4 cannot be marked complete before native evidence. No independent in-scope work remained while the native runner owned execution; completion event was handled automatically without polling.

### L15 — Verified terminal rejection and closure

Background job-3 exited0 after3m52s, runner stderr empty. Native compile diagnostics[], static passed/findings[], smoke passed, semantic VERIFIED over23875 records with no structural violations; every declared example VERIFIED (matches long854/short855/blocked228,234/turn-exit782,798/cross-exit208,215). Mint passed and created exactly the new candidate. This is verification evidence, not the performance measurement table.
Own isolated DB read-only CandidateRepository confirms CANDIDATE_REJECTED. Transition log records GENERATED -> COMPILED -> SMOKE_TEST_PASSED -> BACKTESTED -> CANDIDATE_REJECTED, last reason `optimization:rejected:all_points_unprofitable:points=1:min_trades=30`. Optimization axes were empty; only approved baseline was evaluated, not tuned. Driver job a4a61ab5c0af48a2818d492a6d117a38 reported failed/exit3, while canonical mission submission explicitly recorded measured_outcome native_economic_rejection and terminal REJECTED. Final read-only MissionRepository.get_by_digest independently confirms persisted mission REJECTED; no new dispatch or retry.
Canonical reporting.approval._window over the candidate's attributed in-sample backtest returns PerformanceSummary: net-3658.06, grossprofit16830.69, grossloss-20488.75, PF0.82, Return/DD-0.8852144032523473,1709trades/3418deals, DD4132.4/41.02%, stagnation1392.3333333333333days(balance), expectancy-2.14, win39.26272674078408%, avgwin25.701326378539495/avgloss-18.440946341463416, finalbalance6341.94, trade range2022-01-03T10:00..2025-10-29T20:00 (report clock). Captured account capitalUSD10000 is known; report currency itself is unavailable and NOT fabricated. Full structured evidence: evidence/native-closure.json. No verification-run performance table is presented as IS evidence.
All OOS/walk-forward/sensitivity/MonteCarlo/approved-package/professional-stage-attempt counts are zero. No Model4 revalidation or OOS dispatch was reached; no holdout spent. Those branches/improvements are NOT validated by this RUN; economic rejection is its legitimate terminal outcome, not a reason to force stages or alter criteria.
Current IS, optimization and index files all served HTTP200 and name this candidate. IS DOM checks at1440x1000 and390x844 had no document horizontal overflow, candidate/net present and relative index link correct. Console has one favicon.ico404 (no clean-console claim). Report itself flags38long-held positions/3.5%window using5xmedian duration because no exposure maximum was declared, and declares no IS diagnostic log/tester journal. This is a heuristic warning, not proof an exit rule was broken; missing measurement-side telemetry is disclosed. Surface details: evidence/report-surface-check.json.
Reports retained at backend/var/reports/20261030-eurusd-h1-momentum-elder-candidate-001/in-sample-20261030-133427.html and optimization-20261030-133644.html, served under http://127.0.0.1:8010/reports/ with identical relative paths. Native library entry strategy-20261030-eurusd-h1-momentum-elder-001 is indexed registration_pending, missing operator-confirmed name/strategy_description/version_description/supported_inputs; no version_id/manifest or qualified reusable publication is claimed. Do not register another entry to repair it; later metadata confirmation is a separate bounded follow-up.
Closure read-only inventory found no Research-01 terminal active; no discovered process signaled. Own closure helper initially used nonexistent SQL public_id and a wrong mission repository import; corrected to canonical repositories, then final checks passed. These are check-script setup failures, not suppressed native pipeline errors. No program edits, dependency installation, commits, publication, source/criterion retuning, demo/live trading or foreign-process termination occurred. No whole-repository test suite/differential run was applicable to unchanged shared program code. Native assess RDDoff remained unassessable due existing untracked files, writer self-verification plan honored; no review approval invented.
Risk: none — no shared program contract/helper/security/concurrency/dependency changes; only this isolated RUN's generated source, declarations, new native records and reports. This is software-change classification, NOT absence of trading/economic risk. All four tracked tasks complete with explicit skipped/pending-surface qualifications above.
