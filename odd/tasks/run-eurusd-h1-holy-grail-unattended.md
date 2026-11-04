# Holy Grail — unattended EURUSD H1 RUN
Operational preparation and native evaluation only; no program changes, publication or trading.
Branch: existing checkout untouched. Evidence: isolated mission artifacts and canonical native checks; no development commits planned.

## Specs

- S1: "en este RUN del pipeline/programa completo, el objetivo es verificar si todo fluje bien, que no tengamos errores y el objetivo es que la estrategia consiga atravesar el flujo entero hasta llegar a aprobado para demo o rechazado para demo...."
- S2: "Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-10-10"; "TimeFrame:  1 hora"; "Activo: EURUSD"; "Riesgo: maximo de perdida aceptada 50$ por operacion (puede ser 50$ + comisiones+fees+swap..)"
- S3: "Todo el flujo/pipeline, correlo de manera desantendida/automatica. Solo cuando el riesgo es grande pues te detienes a preguntar..."; "Toda EA debe ser creada de una manera general para que puede ser utilizada en cualquier RUN, en cualquier rango de tiempo. Es decir no debe estar atada a ningun Activo o timeframe o rango de tiempo de evaluacion."
- S4: "Caída máxima aceptable: 25%"; "Beneficio mínimo del escenario pesimista: El beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)"; "Límite de ruina:  75% del capital inicial, 5% de las simulaciones."
- S5: "Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados."
- S6: "si aprobado" — exact conversational approval of `holy-grail-portable`, revision 1, including its proposed stop and exit (L2).
- S7: "si" — confirmation of Research-01 / Darwinex-Demo and USD 10,000 initial capital (L3).
- S8: "si autorizo" — session-specific access to the three named external targets, for this RUN only and without trading or stopping foreign processes (L4).
- S9: "si" — approval of the incremental50% cost-stress scenario, with the disclosed historical-calibration limitation (L7).

## Tasks

- T1 [S2,S6-S8] inline, done: initial exact-family check and current native account/instrument context; evidence: L6; commit: n/a (operations).
- T2 [S3-S5,S7,S9] inline, done: profile1READY provenance-valid, all7windowscovered; exactcostadmission and canonicalconfigvalidationpassed; bundle/auth/runnerhashesfrozen; evidence L13; commit: n/a.
- T3 [S2,S3,S6] inline, done: compile/static/smoke/semantic/mint passed;9examplesVERIFIED/no structuralviolations, mintedcandidate; sourceindexedregistrationpending, notqualifiedpublishedversion; evidence L15; commit: n/a.
- T4 [S1-S5] inline, done: nativeCANDIDATE_REJECTED at optimization/all1basepointunprofitable; canonicalfullISsummaryreadback/USDevidence/HTTPchecks passed; OOSandlaterstagesnotreached; evidence L15; commit: n/a.

## Log

### L1 — original request (verbatim)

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

Estrategia en lenguaje natural/o referencia a EA de la biblioteca (http://localhost:5183/strategies):  The Holy Grail
Indicators: EMA (20; close); ADX (14) with levels of 50, 30, 15.

Special conditions: the analysis and entry timeframe is at least H4, for position tracking — D1. If the ADX lines are in the zone of 15 — flat, we are not entering the market.

BUY: Up-trend by EMA; ADX rises above 30. A breakdown of EMA in the opposite direction (from top to bottom) with a rollback. The entrance is at the next bar.

SELL: bearish trend by EMA; ADX grows above 30. A breakdown of EMA from the bottom up with a rollback. The entrance is at the next bar.

Exit: the reversal of the ADX line down from the upper zone.

### L2 — interpretation approval

Presented label `holy-grail-portable`, revision 1, before any MQL5:
- RUN EURUSD H1, exact requested IS/OOS; H1 overrides H4/D1 text.
- Generic chart symbol/timeframe; no embedded evaluation dates.
- Buy: ascending EMA20; a closed bar below EMA followed by a closed bar above EMA; ADX14 >30 and rising; entry next bar. Sell is inverse with descending EMA.
- No entry with ADX <=15, incomplete signal or own position already open.
- Initial stop: minimum of the two pullback bars for buys, maximum for sells; volume limits projected initial price-stop risk to USD50, excluding costs and uncapped adverse gap/slippage effects.
- Exit: ADX decreases versus previous closed bar and that previous ADX >=50. No fixed take-profit.
- Hypothetical action: EMA rising, bullish reclaim, ADX32->34; hypothetical no-action: same pattern with ADX14.
User replied "di"; explicitly asked whether this meant approval of revision 1 including stop/exit; user replied "si aprobado". This is conversational preparation-boundary approval, not backend execution evidence.

### L3 — account/capital approval

Asked: "¿Usamos ese mismo contexto para este RUN?" after naming Research-01 / Darwinex-Demo and USD10,000 initial capital. User: "si".

### L4 — exact external-target consent

User: "si autorizo" to access for this RUN:
- `C:\MT5\Research-01`: native capture, compilation and backtests.
- `C:\Users\Administrator\AppData\Roaming\MetaQuotes\Terminal\Common`: native checks.
- `C:\Users\Administrator\AppData\Local\RTB-MT5\professional-evidence-authority-v1.json`: program-managed signing, no disclosure.
No demo/live trading or stopping foreign processes. No permission inferred for other targets.

### L5 — preparation evidence, 2026-10-31

Exact public name lookup GET `/strategy-library?name=The%20Holy%20Grail` returned `[]`. Exact-family structural query still pending, not fabricated from name lookup. Root `research.db` opened mode=ro for schema/profile inspection only. Historical isolated profile identifies the Common root; outside targets were not accessed before L4.
Official https://help.darwinex.com/execution-costs confirms approximately EUR5 round-trip per EURUSD100,000 nominal, automatic account-currency conversion, daily-varying asymmetric swap. This is not USD5. Linked `/swaps` returned404; live spread table redirect failed. Historical +0..3points spread / +0..4.3USD per lot-night bounds are not current RUN authorization. No current stress ranges or historical-completeness claim.
Existing checkout has unrelated source/test/report changes, preserved. No program edits, campaign creation, native evaluation or service restart yet. This operational record does not require a development branch or commits. Runtime date observed2026-10-31 UTC.

### L6 — current native context, 2026-10-31

Initial shape-specific public `check_prior_attempts` through an `AuthoringWorkspace` using `research.db?mode=ro`, `query_only=ON`, returned fingerprint `ac638a8b70850fd65c9d042b54b82ae2298dcc2330a7340c196f68247e91f13b`, no prior attempts and `measured_count=0`. The rough shape has native iMA/iADX capabilities and fixed InpEMAPeriod20, InpADXPeriod14, entry30, flat15, exit50 parameters. Recheck if final shape changes. A source map is available from read-only explorer task mvwx5ii0-3-5tgn; it authored nothing.
Canonical basic Doctor returned exit0, `ready=true`, `blockers=[]`; this is not profile capture or coverage proof. Exact Research-01 inventory had0 running targets before observation.
Authorized one owned `rtb.tester.profile_probe --child` diagnostic, via existing `OwnedProcessLauncher`, with sanitized environment and120s watchdog. Job1 exit0 after15s. It wrote only `backend/var/missions/20261031-eurusd-h1-holy-grail-001/evidence/native-cost-observation.json`. Native observation at2026-10-31T21:34:24.900760Z: Darwinex-Demo, Tradeslide Trading Tech Limited, USD account, hedging, leverage200, build6230; EURUSD point0.00001, contract100000, spread5points, swap_long-7.9, swap_short+0.8, swap_mode1(points), tripleweekday3, calculationmode5 and profitcurrencyUSD. Owned-tree cleanup `invoked_affected`; no foreign process was stopped. Native stderr empty; launch printed a nonfatal Python invalid-escape SyntaxWarning. No profile/campaign/backtest created.
This Saturday snapshot is neither a representative spread distribution nor historical cost coverage. Official commission is EUR5/lot roundtrip with account-currency conversion, not USD5. A proposed incremental50% scenario yields spread+0..2.5points (0..0.25pip) and swap+0..3.95USD per lot per rollover unit before calendar multipliers. That methodology is not yet authorized for this RUN, not a calibrated historical bound, and missing cutoff/coverage/commission-account details remain preparation work. No cost bypass, costs frozen only after valid declaration. No MQL5 authored.
Planning clarification: canonical full profile/coverage validation belongs to T2 with cost preparation; T1 closes only the observed account/context and initial structural lookup.

### L7 — stress scenario approved, required evidence still missing

User replied "si" to: "¿Autorizás esa metodología de estrés para este RUN, con esa limitación documentada?" The displayed proposal was additional spread0..0.25pip (0..2.5points) and adverse swap0..3.95USD/lot/night before triple multiplier, without duplicate baseline charging. The limitation explicitly said this is not a historically calibrated range and Saturday observations do not establish2022-2026costs. The proposal stated profile/calendar validation still pending. This approval resolves methodology, not missing source evidence.
Bounded source review confirms profile declarations require `commission_per_lot`, sessions and a timezone/BrokerClock; the commission scalar has no explicit currency/unit field. Official EUR5roundtrip cannot be silently declared as USD5. Rollover cutoff and seven-day cutoff calendar still lack applicable Forex CFD broker evidence. Native tripleweekday3 proves neither the hour nor broker-clock conversion. Search hits for17:00NewYork concerned DARWIN investment-market hours, not an established EURUSD Forex CFD schedule. Official Forex table redirect failed and help links returned404; no inferred replacement or default.
Read-only configuration exploration confirms empty optimization axes are supported (one basepoint); nonempty sensitivity perturbations are required. No axes/policies/finalconfig were frozen and no changed strategy was selected. No MQL5, profile or campaign created, no verification or measurement backtests run. Current result: NEEDS_DECISION at preparation, not economic rejection. Required next input is broker/account EURUSD cost specification or other retained applicable evidence for rollover time/timezone/calendar and the applicable commission declaration with currency basis. Source absence never becomes a statistical FAIL or permission to invent fields.

### L8 — clarify verification limits

User: "por que no puedes verificar esta data?" Read-only recheck: the current profile observer extracts native spread/swap/triple weekday; commission, sessions and BrokerClock are declarations, not observed by that capture. Official execution-costs already establishes the EUR5/lot round-trip rule and conversion, not a fixed USD5. Fresh official Darwinex Zero docs disclose17:00NewYork rollover and NY-close server offsets but explicitly apply to Zero; applicability to Darwinex-Demo is not yet established. Previous404/redirect failures do not prove verification impossible, and asking the user for screenshots before checking remaining applicable retained sources was premature. No new native execution, profile, source, campaign or backtest. T2 returns to in_progress for evidence investigation, rather than treating a user-supplied document as the only route.

### L9 — official web evidence recovered

User: "busca en la red los dstos que necesitas... como es fin de semana, las operaciones en Darwinex estan suspendido".
Public browser navigation successfully loaded `https://www.darwinex.com/forex-cfds/forex` despite direct-fetch redirect failures. Actual EURUSD row (lastupdate30/10/2026 14:30UTC): contract100000EUR, pipvalue10USD, swaps-7.90/+0.80USD percontract,1dayrollover, commission2.5EUR perorder, current spread`---pips`. Footnote explicitly states daily17:00NY swaps andWednesdaytriple. Hidden OpenHours DOM explicitly lists Sunday17:05:00, weekdays17:04:01-16:59:50, Friday16:55:00, timezoneNewYork. Thus the reported weekly Forex closure is confirmed, not assumed from an unchanging quote.
Raw actual article HTML at `https://help.darwinex.com/metatrader-time` confirms DarwinexMT4/MT5NYclose, GMT+3USsummer/GMT+2USstandard; readable extraction had returnedonlythelegalfooter.17:00NY maps to00:00server; Wednesday17:00NY toThursday00:00server. Official `execution-costs` confirmsEUR5roundtrip/lot and account-currencyconversion. Do not infer fixedUSD5. Source `swaps-xtiusd-xngusd` rawbody corroborates FXWednesdaytriple. French`/fr/swaps` conflictsFridaytriple and is not adopted against specificcurrenttable+exactnativeWednesdayfact.
Retained evidence: `backend/var/missions/20261031-eurusd-h1-holy-grail-001/evidence/official-cost-sources-20261031.json`, with URLs, verbatimpassages, tableupdate, units, currentnativecrosscheck and limits. This is not historicalcostcalibration. Closedweeklymarket is not proof ofzerocharges on everyweekendboundary; a validatedseven-daycutoffcalendar remains pending. Commission profile scalar semantics and canonicalprofile/coverage remain pending. No new native process, strategy source, profile, campaign or backtest. Public site logged consoleerrors; relevantDOM content was extracted, no claimofcleanbrowserUIverification.

### L10 — execution continuation and final preparation probes

User: "como quebya tienes la dsta necesaria pues vsmos con la corrrids pipeline". Full authorized continuation confirmed; no new strategy interpretation or policy change.
Cost-only retained native IS audit selected EURUSD Model1,2022-01-01..2025-10-31,USD10000 by tester metadata (no OOS, no winner parameters or profits exposed). Report `backend/var/tester_jobs/73beed06-e47b-4ccf-a4af-66ad6917ae31/report.htm`, SHA25640e7206e97cbc9a6c9569093ec37c4c1c28a19a90509dbae500b366d66985cd1, contains commissionsUSD0.08/0.09 on0.03lots and0.06on0.02lots. These are variable converted/rounded fees, not fixedUSD5. Evidence `evidence/retained-tester-commission-audit.json`.
Bounded independent read-only assumption challenge mvx09is3-6-mio9 confirms profile commission scalar has no currency/basis semantics and consumers only carry/compare it. Safe declaration is2.5, explicitlyEUR/l ot/order in companion campaign spec with official source; actual USD fees remain native report evidence. Do not fabricate fixedUSDcommission or charge it again.
Remaining native fact: seven daily `SYMBOL_SWAP_SUNDAY`..`SYMBOL_SWAP_SATURDAY` multipliers. Necessary in-scope preparation uses a bounded no-trade instrument-property diagnostic through existing guarded compiler/tester APIs, under already granted Research-01 scope; it is not the Holy Grail EA, a second pipeline, a market-performance measurement or OOS spend. Diagnostic source only reads symbol properties and emits tagged journal lines, with empty OnTick; one short IS2024-01-02..2024-01-03Model1run maximum, no retry. Copies are exclusive, no existing native artifacts replaced. No meaningful RED exists for unknown external native facts; compile, native checked getter returns and exact tagged readback are the applicable checks. Capture/profile creation still waits for valid evidence. Program code and other human changes remain untouched.
Offline authoring of the already approved revision1 is independent of the running preparation diagnostic. T3 may prepare source and pure static checks while T2 runs; no strategy backtest is admitted until T2 validates. No meaningful native RED is available before source exists; use real static, compilation and native semantic checks, not a fabricated Python mirror as runtime proof.

### L11 — observed calendar and validated declarations

Native preparation probe job2 exit0 after16s: compile passed; exact symbolEURUSD/serverDarwinex-Demo/currencyUSD; checked daily native originMon..Sun multipliers[1,1,3,1,1,0,0]; zeroorders/zerotradedeals, taggedjournalunanimous. Evidence`evidence/native-cost-calendar-result.json`. Official17:00NY=00:00server maps origins to next server day, yielding cutoffMon..Sun[0,1,1,3,1,1,0]. Includes FridayNY rollover atSaturdayserver00; do not reuse earliercampaigncalendarwhichomittedit. Currentfacts/scenariomodel, not historicalcalibration.
Authored generic`strategy.mq5`: chartrelativeEMA/ADX, no symbol/timeframe/datefilter, approved20/14levels30/15/50two-barstop50cashrisk, max1 ownposition, noTP; failedexitrequestretainedonlaterclosedbars, no falseflat. LiteralnativeAPIbypassesabsent; canonicalkernelwrappersonly. Offlinechecks initially refused missingdeclaredlotenvelope, nondiscriminatingboth-falseexamplepairs, duplicate dependencyidentity andfractionalUTCcosttimestamp. Corrected declaration/metadata only: currentnative0.01..100lotenvelope; direction-separatednegativeexamples; unique dependencylabels forclosed/priorbuffers; canonicalwhole-secondUTCtimestamp with fullnativeinstantretainedelsewhere. Sourcebehaviorunchanged. Finalregistrationvalidationandpurestaticcheck: passed,0findings. Finalshapepriorquery(rootmode=ro) fingerprintf2f96cf84bfbd1021c098b9b9a253b20104a9194197e49fb41110ae17014bb14, measured_count0/prior[]. Complexity70. No nativeHolyGrailcompile/backtestyet.
Existingcanonicalprofileeconomicgatesretained, notrelaxed: sensitivity100%robustneighborswithin50%profitdegradation,30trades; percentageOAT20%onEMA/ADXperiodsfordiagnostics, noselectablealternative. Emptyoptimizationaxesproduceonebasepoint, keepinguserperiodsandthresholdsfixed;3classicWFfolds,1000seededMCsimulations,declaredriskpolicy25%P95DD/1%P10profit/75%criticalloss5%frequency,incrementalapprovedcostranges. Configvalidatedbeforeevaluation; no changingafterresults. Profilecommission2.5 explicitlyEURperlotperorder in companioncampaignspec, actualUSDcosts native; no fixedUSDcommission/doublecharge. Current-rate scenario validity throughdeclaredhorizonisnotclaimedashistoricalcalibration.
CanonicalemptyDBinitandSELECT-onlyzero-campaign/profileproof performed beforeprofilecapture. OneoversizedWindows shellgeneratorcommandfailedSyntaxErrorbeforeexecution; recoveredwithshortscriptinvocation, noexternaldispatchlost. Read-onlyassessdirectcall returnedRDDoff, candidateunassessablebecauseexistinguntrackedfiles, writer-self-verificationonly/noindependentverifier; noRDDreviewstarted/retried. Initialcodemodeassesswasrefusedasdirect-tool-only beforeassessment. Existingunrelateddirtyprogramfilesremainuntouched.

### L12 — canonical profile capture active

Started backgroundjob3: canonical `python -m rtb.doctor --prepare-professional-profile <mission>/profile-preparation.json --capture <mission>/profile-declaration.json --terminal-id research_01 --registry config/terminals.yaml --database <mission>/research.db --pipeline <mission>/config/pipeline.json --json`. Stdout/stderr retained at`evidence/profile-prepare.stdout.json` and`evidence/profile-prepare.stderr.log`. No polling/retry; await completionevent. No campaigncreated bythisprofile-onlysurface.
Pure sourceportabilitycheck passed: `timeframe_portable=true`; dependencyplansH1,H4,M15each4probeswarmup300, source-onlyproof notnativequalification. Evidence`evidence/offline-portability.json`. All3preparationPythonfilespasspy_compile. Offlineadmission/staticpassed; actualHolyGrailcompile/smoke/semantic/mintnotyetstarted.
`preparation/finalize_mission.py` prepared but notexecuted: afterjob3success it checkscapturedREADYschema-v2profile/exactcostfacts andemptycampaignDB; normalizesunsubmittedstrategy_idtoexistingdate-firstcampaignID becausecanonicalrunnerrequiresdesign_id==strategy_id. This originidentifierdoesnotembedmarket/timeframe/datefiltersinEAlogic. Correctsownunsubmittedsensitivityidentifieronly, notrules/costs/windows, thenvalidatesandfreezesbundle/authorization/compactrunnerhashes. Plannedboundedmission:32M1dispatchcap,2Model4revalidationcap,1finalOOS,1driveadmission,0retries,46800swallclock,expiry24hfromfinalization. Thesearepreparationcapsfortherequestedfullflow, notpromiseallwillbespent. Noothercandidatefamilyorpolicychanges.
Onjob3completionreadstdout/stderr; ifcompleted, runfinalizer, validatecanonicalconfigandnativeadmission, thenlaunchonlyshared`scripts/run_unattended_mission.py --config <mission>/runner-prepare.json`underfrozenauthority. Ifcapturefails, reportactualblockerwithoutretrying/callingitstrategyeconomicrejection. No genericcontinueprompt.

### L13 — profile completed and mission frozen

Canonical profile-onlyjob3completedexit0after5m41s, stderr empty. Profile1passesstoredREADYschema-v2Model4provenancechecks;all7evaluationwindowscompletewithno missingranges. Doctoraggregate`ready=false`onlybecause no campaign is yet bound to the READY profile, expectedforprofile-onlypreparation and not a capturefailure. FinalizerSELECT-onlyconfirmed0campaigns, exactResearch01/DarwinexDemo/USD10000context, unchangedswapfacts, and `require_cost_compatible_profile`passed.
Finalizerfirstrefusedinteger`promotion_plateau_radius`atCampaignCreateRequestAPIboundary. Normalizedonlyownunsubmittedpipelinevalue`1`to canonicalstring`"1"`; no economicrule/axis/window/sourcechange. Re-runpassedCampaignCreateRequest/StrategyRequest/registration/static/RunnerConfigvalidation. Normalizeddate-firststrategy_idto20261031-eurusd-h1-holy-grail-001 andcompaniondiagnosticstrategyidentifierbeforeanysubmission;EAlogicremainsgeneric.
Frozenat2026-10-31T23:19:16.651644Z, proof`evidence/frozen-preparation.json`: storedprofileSHA4db5319b1fbf93054727dcc955ab6937cf5deb62d71b2d280f8d56f2014d406e;runtimeprofileSHA59b59e9fe3c2ef40224276d249093b6b70dd1145e79584b0f9ae1177b159efc4;pipelineSHA0090f3ad61a305233d4a7ec8cd80ac5b8dcf620e996218cb1eb52774da2f51e0;sourceSHA6b6192b57562c8841777e83ea45d37a753917741ca5c427d1ee665a6d9c19064. Bundle/auth/runner/profiledeclaration/designdigestsretainedthere. No campaignorHolyGrailnativeexecutionyetatthisfreeze. Budgetcaps32M1/2M4revalidation/1finalOOS/1drive/0retries/46800s,expiry24hfromfinalization. No edits to these frozen inputs after dispatch; native sharedrunner owns preview/admission/authoring/drive and persistedgates.

### L14 — shared runner dispatched once

Verified everyhash in`evidence/frozen-preparation.json`, then exclusively created`evidence/runner-dispatch-issued.json` binding that preparation. Started backgroundjob4 `Holy Grail canonical unattended full mission`: `./.venv/Scripts/python.exe scripts/run_unattended_mission.py --config backend/var/missions/20261031-eurusd-h1-holy-grail-001/runner-prepare.json`. Stdout`evidence/runner.stdout.log`, stderr`evidence/runner.stderr.log`, canonical missionevidence`evidence/unattended-run.json`, MCPstderr`evidence/mcp-stderr.log`. No customsequencer, restart, reauthorization, changedpin or replay.
Await automaticjob4completionevent, do not poll. Noindependentin-scopeworkremainswhilethenativeclientowns authoringandconditionaldrive. T3 remainsin_progress untilrealcompile/smoke/semantic/mintoutcomesareobserved; T4notclaimedstartedfromprocesslaunchalone. Oncompletionreadcanonicalevidenceandbothstdout/stderr, branchonnamednativeverdicts(notgenericok/tool-exit), andrelay verificationoutcomes or measuredIS/OOS+pipelinecause throughcanonicalclosure. Atechnicalstopisnotstrategyeconomicrejection; preservedevidence/budgets, neverretryuncertaindispatchautomatically. Resumealready-authorizedcontinuationwithoutaskinghumanforcontinue.

### L15 — terminal economic rejection and closure verification

Backgroundjob4finishedclientexit0after3m42s. Mission`mission-d785ec439b094bbba1f394106f7e7323` terminal`REJECTED`, native measuredoutcome`native_economic_rejection`; candidaterow1/public`20261031-eurusd-h1-holy-grail-candidate-001` state`CANDIDATE_REJECTED`. Driverjob`8366c118cf124ddca697d42304c39775` exited3/statefailed with`kind=REJECTED_BY_GATE`, `failure=null`, `error=null`: a nativeeconomicgateoutcome, notclient/toolsuccessconfusedwithapprovalor a technicalexception.
Compile, static, smoke, semantic andmint passed. All9examplesVERIFIED/no structuralviolations,23875diagnosticrecords;47long/45shortmatches,16exitbearingmatches. Those areverificationfacts, notperformanceestimates. MintcreatedcandidateGENERATED; drivernativetransitionsGENERATED->COMPILED->SMOKE_TEST_PASSED->BACKTESTED->CANDIDATE_REJECTED. Drivesmoke23trades, fullIS92trades. Retainedreason`optimization:rejected:all_points_unprofitable:points=1:min_trades=30`. Emptyoptimizationaxesintentionallykepttheapprovedbaseconfiguration; nodeclaredrulewasretuned. Failedpasshasno`optimization_results`row; immutabletransitionreason/nativeoutcomeandwrittenoptimizationreportaretheevidence, notan inventedpersistedgridrow.
Canonicalreadback`rtb.reporting.approval._window(conn,"IS",1).summary` viaSELECT-onlyDB (noad-hocmetrics) retained at`evidence/closure-is-performance.json`: net-2002.03,PF0.5,92trades/184deals,maxDD2002.03/20.02%,returnDD-1.0,balancedrawdownstagnation1390.3796296296296days,expectancy-21.76,winrate15.217391304347826%,averagewin147.8578571428571/averageloss-48.23576923076923,finalbalance7997.97. Initialcapital10000; evaluation2022-01-01..2025-10-31; actualtradetimes2022-01-10 06:00:00..2025-10-22 09:06:40. Reportedtimestampsretainnativebasis; notrelabeledUTC.
Shortclosureprints`currency:unavailable`; fullsameISreportretains exact`role_snapshot.entry.snapshot.context.currency` statusavailable/valueUSD/reasonsource_evidenced/source_ref`sha256:e55e5a01b43d4e74276ea4aa9745f1f649bc960f4bdc807bd9f21bba3f19345a#Currency:`. HTMLartifactdigestmatcheditsidentitysidecarSHA26659b10722014ce3a0b0304b555ecd86ad571dc65130cb2e12a54648849f0c0. Thus cashunitsUSDareevidencedforthismeasurement, notconfiguredfallback. No programfixperformedfortheshortprojectiongap.
SELECT-onlyclosurechecks:0OOSresults,0professionalstageattempts,0walkforwardresults,0sensitivityresults,0MCresults. Budgetreservations6MODEL1+1DRIVE_ADMISSION; noModel4/finalOOSreservations. Model4/OOS/robustnesswerenotrunandarenotverifiedbythisRUN. NoOOSspend, replay,retry,limitrelaxationorpipelinecodechange. Objective terminalrejectionachieved, notanall-stagesoftwareapproval.
ISreport`backend/var/reports/20261031-eurusd-h1-holy-grail-candidate-001/in-sample-20261031-182123.html`; optimizationreport`optimization-20261031-182337.html`; bothpublicHTTPGETreturned200text/htmlathttp://127.0.0.1:8010/reports/<candidate>/<filename>. FilelinksuseidenticalretainedHTML. Finaltyped/checkedclosure at`evidence/final-closure.json`, no storeddatarepair/recalculation.
Libraryreference`strategy-20261031-eurusd-h1-holy-grail-001`, sourcevisibilityindexed, publication`registration_pending` becausehumanconfirmedname/strategy_description/version_description/supported_inputsmetadata is absent. It is not a publishedqualifiedversionor demoapproval, and doesnotrequirea duplicateauthorship/evaluationtoreregister. Preserveentryandallnativeevidence; no nextRUNor publicationinferred.
Failed/skippedchecks: preparationformat/admissionerrorswerecorrectedbeforefreeze(L11,L13); nativeassessmentcandidateunavailableexistinguntrackedfiles/RDDoff(L11), notapproval. NativeHolyGrailverificationpassed; optimizationeconomicgatefailedasintended. Robustness, Model4, finalOOS, demoapproval andtheirnewvisualsurfaceswerenotreached; nofrontenddesktop/mobilevisualacceptanceorfullsuiteclaimed. LocalHTTPdeliverychecks passed; appcodeunchanged, nohostedCI/push/PR/merge. Risk: none (no existing shared program/parser/helper code changed; all EA execution remained in the research tester).
