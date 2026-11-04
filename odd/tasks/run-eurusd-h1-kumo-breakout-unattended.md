# Kumo Breakout v1 — EURUSD H1 unattended RUN
Operational preparation and evaluation; owner 01a1824a-7a8f-7175-9a13-e735902f2623.
No application maintenance or publication; canonical Doctor/shared runner, isolated state, native evidence only.

## Specs
### S1 — Original RUN request (verbatim)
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

Estrategia en lenguaje natural/o referencia a EA de la biblioteca (http://localhost:5183/strategies): The Kumo Breakout
AD 4nXdn7WH21c32SpZrsh T6eJFMX20vCVuBKecvf1g2vFYUAJnDALzD7eHi74fnD4t1bGwwXLnTnqlewciLqWcqn

Indicators: Ichimoku (8; 29; 34) — only Kumo zone (Tenkan-Sen, Kijun-Sen and Chinkou Span are disabled); Awesome Oscillator with standard parameters.

Special conditions: the timeframe for searching for an entry point is M15, for tracking a transaction — H1 and higher.

BUY: a breakdown of the upper boundary of Kumo and the reversal of the AO histogram from the bottom up.

SELL: a breakdown of the lower border of Kumo and the reversal of the AO histogram from top to bottom.

Exit: backward breakdown of the zero line by the AO histogram.

### S2 — Account and capital confirmation
Question: "¿Confirmás **Darwinex-Demo con USD 10.000 de capital inicial** para este RUN?"
User: "si"

### S3 — Exact preparation-boundary interpretation
### Interpretación propuesta: `kumo-breakout` — v1
Todavía sin campaña ni diseño registrados.

- **Evaluación:** al cierre de cada vela H1; sin utilizar M15.
- **Indicadores:** nube Ichimoku **8/29/34**, alineada con la vela evaluada, y AO estándar **5/34 sobre precio medio**.
- **Compra:** el cierre cruza de abajo hacia arriba el borde superior de la nube y, en esa misma vela, el AO cambia de decreciente a creciente. No exige AO positivo.
- **Venta:** condiciones inversas.
- **Salida:** para compras, AO cruza de positivo a negativo; para ventas, de negativo a positivo.
- **Stop propuesto:** borde opuesto de la nube al entrar, sin desplazamientos posteriores. Sin take-profit.
- **Tamaño:** volumen redondeado hacia abajo para arriesgar **como máximo USD 50 hasta el stop**, excluyendo costos. Gaps y deslizamiento pueden superar la pérdida prevista.
- **Restricciones propuestas:** una posición propia simultánea; sin entrada si faltan datos, el stop es inválido o el lote mínimo supera el riesgo permitido.
- **Reutilización:** EA basada en símbolo/timeframe del gráfico, sin fechas ni EURUSD fijados en el código.

**Ejemplos hipotéticos:**
- Cierre pasa desde dentro de la nube hasta encima; AO pasa de caer a subir: **comprar**, si stop y volumen son válidos.
- Cierre rompe la nube, pero AO continúa cayendo: **no comprar**.
- Compra abierta y AO cruza bajo cero: **cerrar**.

Los costos siguen pendientes de investigación y congelación; no habrá evaluación antes de resolverlos.

**¿Aprobás esta interpretación exacta `kumo-breakout v1`, incluido el stop propuesto, para preparar el código?**
User: "si"

### S4 — Modeled cost and bounded execution package
Necesito tu decisión sobre los costos antes de evaluar. Las fuentes oficiales confirman costos variables, pero no acreditan sus rangos históricos ni el calendario exacto de rollover de Darwinex-Demo.

Propongo congelar este paquete:

- **Estrés adicional:** entre 0 y 50% del spread observado y del mayor swap absoluto observado, convirtiendo sus unidades con los datos nativos. Es una hipótesis de estrés, no una reconstrucción histórica.
- **Sin duplicar costos:** conservar los ya cobrados por el tester.
- **Calendario modelado:** corte a las 00:00 del servidor; multiplicadores lunes–domingo **[1, 1, 1, 3, 1, 0, 0]**. Referencia: [documentación de Darwinex Zero](https://darwinexzero.document360.io/docs/trading-commissions-and-swaps), aplicada como supuesto explícito, **no como evidencia de Demo**.
- **Ejecución acotada:** hasta 48 horas, 100 ejecuciones Model1, dos revalidaciones Model4, un OOS y un drive, sin reintentos automáticos. Los gates siguen mandando.

Si faltan conversiones nativas o cobertura, se detiene la preparación; no se inventan.

**¿Autorizás este paquete para el RUN?**
User: "si"

### S5 — Single isolated recovery authorization
Question: "¿Autorizás **un único nuevo intento en una campaña aislada nueva**, con límite explícito de **128 MiB**, la misma EA y criterios, conservando los registros anteriores, el vencimiento original y los presupuestos restantes, sin reintentos adicionales?"
User: "si"

### S6 — Review the validation contract and retry
User: "so revisa ese contrato y reintenta"

## Tasks
- T1 | S1-S4 | delegated | done | Final typed fingerprint b4b908328534ddba914d4988a8d714d49167fb4242c8ea45e3d69731aa6460d0 main ro lookup0prior/0measured; cost sources/model authority recorded; commit: not applicable (operations).
- T2 | S1-S6 | parent checks | done | 003captureexit0/7windowmatch/costadmission/95remainingM1/originalexpiry/sourceandcriteriasame; parentactualPREVIEWED0conflicts/0campaigns/raweffective128MiB900s/5normalclaims. Workeraccountvalidation unavailable, NOTclaimed; commit: not applicable.
- T3 | S1,S3,S5,S6 | parent native launch | done | 003nativecompile/static/smoke71/semanticVERIFIED22121records/all5examplesobserved/mintGENERATEDpassed; sourceauthoredhashunchanged; commit: not applicable.
- T4 | S1-S6 | delegated/parent result checks | done | CandidateCANDIDATE_REJECTED,missionterminalREJECTED,structuredREJECTED_BY_GATE/failure null; parentSELECTconfirmed sensitivityfraction0.5<threshold1.0/0OOS; no retry/criteriachange; commit: not applicable.
- T5 | S1-S6 | delegated/parent delivery | done | VerifiedinitialISrawSHA/run_hash/canonical19fieldsummary and3HTTP200disk-identicalreports; terminalgateparentconfirmed. SelectedoptimizationseparatefullsummaryNOTauthenticated/unreachedstagesreported, no wholefeatureapprovalclaim; commit: not applicable.
- T6 | S1-S4 | delegated read-only | dropped | Authorizedinspection complete; exactunretainedpredicateproof unavailable. User chose boundedrecoveryS5 instead of furtherdiagnosis; priorobservations preserved, no appbugclaim; commit: not applicable.
- T7 | S1-S5 | inline decision | done | Userexplicit'si' approved oneisolated002recoverylaunch/128MiB/sameEAcriteria/originalexpiryandremainingbudgets/noautoretries; singlelaunchCONSUMEDbyjob-4; commit: not applicable.
- T8 | S1-S6 | inline decision | done | UserexactS6authorizesreview/revisionofverificationcontractandONEnewisolatedattempt; preserveEA/gates/criteria/originalexpiry/<=95M1/noautoretries; commit: not applicable.
- T9 | S1-S6 | delegated | done | NEW003contractkeeps5normalclaimsexact, removesONLYagentaddedblocked-exitnativeclaim/updatesidentity;5offlinechecks/publicgatehelper/static/registrationpass,sourcebyteidentical; no nativefailureproofclaim; commit: not applicable.
- T10 | S1 | user decision | blocked | ExistinggenericEA libraryentryregistration_pending; qualifiedreusableversionneedsuserconfirmedpublicationmetadata and separatelyauthorizednativequalificationifrequired. No metadata publication/newtestergrant yet; no duplicateentry/newRUN; commit: not applicable.

## Log
### L1 — Original user request (verbatim)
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

Estrategia en lenguaje natural/o referencia a EA de la biblioteca (http://localhost:5183/strategies): The Kumo Breakout
AD 4nXdn7WH21c32SpZrsh T6eJFMX20vCVuBKecvf1g2vFYUAJnDALzD7eHi74fnD4t1bGwwXLnTnqlewciLqWcqn

Indicators: Ichimoku (8; 29; 34) — only Kumo zone (Tenkan-Sen, Kijun-Sen and Chinkou Span are disabled); Awesome Oscillator with standard parameters.

Special conditions: the timeframe for searching for an entry point is M15, for tracking a transaction — H1 and higher.

BUY: a breakdown of the upper boundary of Kumo and the reversal of the AO histogram from the bottom up.

SELL: a breakdown of the lower border of Kumo and the reversal of the AO histogram from top to bottom.

Exit: backward breakdown of the zero line by the AO histogram.

### L2 — Preparation and approvals
User follow-ups: "continúa"; "si" (account/capital); "si" (exact v1 interpretation).
Read-only library GET /strategy-library: HTTP200,20entries,no Kumo/Ichimoku match by name/description/id; not proof of absence under another name.
Prior-attempt measured_count remains unknown until a shape-valid typed design exists.
No campaign, source or evaluation exists for this RUN yet. Cost values, rollover coverage and budgets/expiry are not yet frozen/authorized.
Historical OOS reuse does not establish independence if prior results inform this design; no prior market results/winning parameters will be consulted.
Coverage doc ends2026-09-08; exact requested coverage needs canonical fresh verification.
No meaningful RED/GREEN for operational declarations; validate with native schema/previews/receipts instead. Application changes require separate scope, not silent repair mid-RUN.

### L3 — Read-only preparation evidence and decision boundary
Local date observed2026-10-29T23:23:14-05:00; use actual local date at creation, not guessed20261030. No mission artifact created.
In-memory StrategyDesign.model_validate and public check_prior_attempts against research.db mode=ro succeeded: measured_count0,prior_trial_count0,fingerprintd3b618f53d47abc2561c044d12510714630dad21f8fc6fd8f4065061eda76487. Empty parameter set is provisional; final parameter shape requires recheck, no no-prior-family claim yet.
Primary sources fetched before evaluation: https://help.darwinex.com/execution-costs (EURUSD1lot commission5EURroundtrip,basecurrencyconversion;swapratesvarydaily); https://help.darwinex.com/metatrader-time raw (GMT+3USsummer/GMT+2otherwise); https://help.darwinex.com/es/cuenta_demo_trader (demo price/spread/commission/swap same, execution differs); https://darwinexzero.document360.io/docs/trading-commissions-and-swaps (Zero-specific17NYdailyexceptFridaysettledSunday,tripleWednesday). Zero calendar is NOT validated Demo evidence. Search summaries unverified numeric swaps not used; /spreads/forex and professional page redirect-failed; /swaps404.
Retained2026-10-29native EURUSD profile facts:point0.00001,spread4points,swaplong-8.3/short+1.3,mode1,tripleday3,calcmode5,profitUSD,build6230. Current facts do not establish historical ranges or settlement schedule. Do not label native swap numbers USD without validating mode/conversion. Parent cost-provenance read unintentionally included neighboring prior-run performance/selected parameters in old task log; exposure disclosed, values not used in Kumo design/costs/tuning. No more prior result-log reads.
Proposed authorization package, NOT yet approved: additional spread0..50%fresh observedspread; extra swap0..50%largest absolute fresh observed swap converted through supported native mode/contract facts; baseline commission/spread/swap never recharged. Modeled00:00server calendar Monday..Sunday[1,1,1,3,1,0,0] borrowed from Zero as explicit assumption, not observedDemohistory. Freeze source/date/units/validity before strategyevaluation. Runtime<=48h with expiry48hfromfreeze,Model1<=100,revalidationModel4<=2,finalOOS<=1,drive<=1,transientretries0; native gates/refusals remain authoritative. Missing conversion/profile/coverage refuses rather than inventing evidence. Await user decision; no campaign/source/nativework exists.

### L4 — User authorization
User: "si" replying to the exact S4 package. Costs/calendar are authorized modeled assumptions, not Demo historical evidence. Execute canonical preparation within that package; do not re-ask approved settings. Parent local date2026-10-29T23:38:43-05:00,UTC2026-10-30T04:38:43Z; mission locator20261029-eurusd-h1-kumo-breakout-001. Context backstop routes multi-step units to bounded worker. Operational artifacts only: no application maintenance, commits, publication or foreign-process control.

### L5 — Isolated preparation and native capture
Worker created mission root and sanctioned emptyDB via rtb.api --init-db; mode=ro confirmedZEROcampaigns. Profile declarations fully match allowed nativecapture keys; synthetic canonical profile roundtrip passed, not nativeproof. Sessions/slippage/commission are opaque receipt-matched identity metadata, not tester pricing/schedule controls (profile_probe;profile_authority;config_gen); replaced template exactsessiontimes with truthful nativebrokersessions/noextrafilter declaration. Commission5EUR/lotRT not observedUSD; slippage0declaredsimulationmetadata,notrealexecutionquality.
Parent launched exact canonical Doctor --prepare-professional-profile command on research_01 as backgroundjob-1,1200scapturebudget, stdoutprofile-prepare.stdout.json/stderrprofile-prepare.stderr.txt. No campaign/EAevaluation; guards authoritative, no process signaling. Capture geometry template carries a labeled dummy sensitivity name; it is NOT finalKumopipeline and must never be used for strategy evaluation. Need compare finalwindowgeometry to capturedwindows.
T3 source draft may proceed independently under S3 approval while capture runs; no nativecompile/evaluation or runner until T2costauthority freeze.

### L6 — Generic source draft and causal review
Worker authored source/kumo-breakout.mq5,preparation/strategy-design.draft.json,preparation/test_draft.py,preparation/NOTES.md. Two offline tests passed including canonicalstatic0findings and timeframe dependency resolutionH1/M15; nativecompile/behavior untested. Native-evidenced lotbounds remain pending capture, registration correctly refuses absentbounds. Parent resolved diagnosticOATperiod+/-1 around frozen8/29/34,nonoptimizable; nooptimizationaxes/no changed baseline, no placeholdernewparameter. This exercises requested sensitivity, not selectedperiodtuning.
One scoped readonly assumptionchallenge mvuhraln-8-67ik against primaryMetaQuotesdocs identified likelydoublePLOT_SHIFT in sourceCopyBuffer(1+KijunPeriod). Correct chart-alignedCopyBufferstart1 required with native verification pending. RTB_DEPENDENCY is one causalwitness perhandle,not exhaustivebufferproof; don't invent unsupported fullcoveragebarrier. Pipeline0automaticretries means native orchestrationretrybudget,not an added durablemarketorderjournal/restartproof requirement. Source must not claim uncertaindispatchcanbesafelyretried; nativeuncertaintylatch and0pipeline retries preserved. Draft is not evaluated until correction/nativeprofile/costfreeze.

### L7 — Capture and prepared-source outcomes
Parent read capturestdout: completed/profile1/real-ticks-only/7windowsmissing_ranges[],stderrEMPTY,job-1exit0after5m55. readyfalse means no campaignboundyet,notcapturefailure. Exactwindowend_exclusive values retainedinstdout; compare finalwindowset without assuming dateinclusivecoverage.
Source worker corrected chartcloudCopyBufferstart1,exittelemetry; 4offlinechecks pass,static0findings,H1/M15dependencies and nativeprofile-backedregistrationvalidationpass. Capturedlotbounds0.01..100step0.01,USD. FinalsourceSHA310d7b4291b7934158b54de236297d00921f268aa7486cf8ce956427423dcb0b; mainpublicpriorcheck0prior/0measured finalfingerprintb4b908328534ddba914d4988a8d714d49167fb4242c8ea45e3d69731aa6460d0. Nativecompile/chartalignment/semanticsstillpending; strictzero-crossingnottriggeredacrossintermediateexactzero disclosed, no hiddenchange.
ASSESS ran once: nativeunassessable/untrackedselectionrequired,RDDoff; planwriterSelfVerificationtrue,independentVerifierfalse. Noassessmentretry/nativeRDDstart. Parentretainsnativecanonicalchecks as required operationalproof.

### L8 — Frozen canonical preparation and parent prelaunch proof
Fresh nativeprofileSHA71f47ceb48f58596d1a0f24f67ae696b2cb4c91d7cf51574845c58e3cc7fc05d,observed2026-10-30T04:48:51.849859Z:spread3points,point0.00001,contract100000,calc5,account/profitUSD,swapmode1points,long-8.3/short+1.3. ExistingvalidatedlinearCostFacts needs point/contract/mode/currencies,NOTindependentticksize/tickvalue. Parentremovedunnecessaryevidencerequirement;sourceRiskSizingkernelstillreadsrequiredruntimefacts. 1point*0.00001*100000=1USD/lot; authorized50%gives spread0..1.5points/swap0..4.15USD/lot/weightedcutoff. Baselineunchargedagain; declaredcalendarhypothesisunchanged.
Worker created bundle.json,authorization.json,runner-prepare.json,strategy-design.json,config/pipeline.json andevidence. CanonicalMissionBundle isdataclass,validatedviaexistingMCP_bundleconverter+MissionCoordinator.preview_bundle; parenterroneousmodel_validateinstructioncorrected,noappchange. Finaltypedstrategy_id/datefirstdesign/nativefilename20261029-eurusd-h1-kumo-breakout-001; genericinputsourcebasenamekumo-breakout.mq5bytesunchanged. EAtradinglogicchartrelative,no market/datefilter. Finalfingerprintunchangedbyidentity.
Fresh48hauthorizationexpires2026-11-01T04:58:58Z; limits100M1/2M4revalidation/1OOS/1drive/0retries/172800s. Model1/Model4budgetsseparate. Parentactualread-onlyprelaunchcommand passed: load_config,sourcehashmatch,unexpiredexpiry,ZEROcampaigns,canonicalpreviewPREVIEWED0conflicts,policy25/95/1/75/5,emptyoptimizationaxes,3periodOAT+/-1,isolatedDBserverpath. Workerprofilecostadmission/windowmatch/static/registration/capabilitychecks passed. Build-preparation.py isretainedconstructionevidenceandMUSTNOTbererun(itrewritesexpiry).
Nativecompile/semanticmatches/chartalignment/runtimeandperformance stillunproven. Captured/evaluationendpoints preservedISOUTCend-exclusive; noentireenddayclaim. Noextra userprompt or policyweakening.

### L9 — Canonical unattended launch
Parent launched exactly './.venv/Scripts/python.exe scripts/run_unattended_mission.py --config backend/var/missions/20261029-eurusd-h1-kumo-breakout-001/runner-prepare.json' as backgroundjob-2 (Kumo EURUSD H1 authorized full unattended native runner), stdout=evidence/runner.stdout.log,stderr=evidence/runner.stderr.log. Nativeclient evidence expected evidence/unattended-run.json andevidence/mcp-stderr.log. No launchresult claimed. Await automaticcompletionevent; do not poll, auto-retry or require genericcontinue. Resume authorized read-onlyresult inspection automatically. No independentpreparationwork remains while runner owns nativeauthoring/drive sequence.

### L10 — Observed native failure, no economic verdict
Backgroundjob-2exit1after32s. Parentreadrunnerstdout/stderrEMPTY,mcp-stderrrequestlogs(noexception),filteredfullclientJSON: statuserror,stagesemantic,toolrun_semantic,GenerationConfigError,'diagnostic capture refused: incomplete or changed log'. Campaign1andmission mission-482290bd108e44f68a338d3b9cb3b1a8 authorized/request3ceacd5f2e6148ceb8429082c628c28a registered. Compileokdiagnostics[],staticpassedfindings[],smokepassed71trades/run573776204d714619a172f025e7b6aec4. SmokeisverificationNOTperformance; no mandatedmetricstable. No mint/driver/IS/OOS observed; no approve/rejectbusinessclaim. Zeroautoretries means doNOTrelaunchsharedrunner or newnativecalls automatically. Read-onlydiagnosis permitted; no program/source/policy/authority mutation. Need actualpersistedledger/candidatereadback before exactno-OOSclaim.

### L11 — Retained-artifact diagnosis and exact permission boundary
Read-onlydiagnosis mvuiasdu-d-8pro wroteevidence/semantic-diagnosis.md; canonicaladaptererror aggregatesmultipleOSError/ValueError/decodingpredicatefailures, underlyingcause notretained. Agentlogpresnapshots notpersisted; rootcause UNKNOWN. Semanticrequestomitted capturelimit=>8MiBdefault (128MiBismaximum),notproof ofoversize; donotraisewithoutobservedneed. Existingcompactrunner postregistrationcontinuationonlywrongnameprecompiler/noEX5; canonicalsource+EX5exists so genericrerunnotvalid, nohistorydeletion.
SELECT-onlymissionDB:campaignACTIVE,designDRAFTED,missionAUTHORIZEDready_to_author; candidates0,OOSresults0,operatorjobs0,professionalattempts0,generationattempts0. Ledgerexactly2MODEL1reservations(smoke,semantic),others0; reservationnotcompletionproof. ConfirmednoIS/OOSstrategyevaluation,nobusinessverdict. No app/sourcepolicychangesorautodispatchretry.
Parentverifiedregistryconfig/terminals.yaml:22-24 research_01path C:/MT5/Research-01/terminal64.exe, provingconfiguredterminalparent. Nativeadaptercandidatesexactly C:/MT5/Research-01/Tester/Agent-127.0.0.1-3000/logs/20261029.log,20261030.log,20261031.log. Theseoutsideprojectfilepaths wereNOTreadorstatted. Askexplicitboundedread-onlypermissionforsize/identity/encoding/endings/markers atthese3targets; nootherlogs,nochanges,nodispatch. Evenpermissionmaynotrecoverunretainedpresnapshots; do notpromise rootcause. T6blocked onthisexternalconsent, T3/T4notcomplete.

### L12 — Exact external-log read consent
User: "si" replying to: "¿Autorizás una inspección **sólo de lectura** de `20261029.log`, `20261030.log` y `20261031.log` en `C:/MT5/Research-01/Tester/Agent-127.0.0.1-3000/logs/`, limitada a tamaño, identidad, codificación y marcadores, sin modificar archivos ni ejecutar nuevos backtests?"
Read only those3targets with boundedmetadata/markers; no otherlogs/filewrites/processcontrol/nativework. Existingreportmaybeupdated. No retry or maintenance permission.

### L13 — Consented log observations and correction of the preparation diagnosis
Exact3logs inspected read-only:20261029.log76,485,438bytesUTF16LE/CRLFnomatchingmarkers;20261030.log12,021,184bytesUTF16LE/CRLF,stableidentity/size,twomatchingstartfinishpairs;20261031.logabsentnow. Semanticmatchingsecondspan11,848,490bytes/22,123RTBpayloadlines exceeds8MiB, strongoversizeexplanationbut presnapshot/caughtpredicateunretained=>exactexceptionUNKNOWN. No nativework/newfilewritesoutsideauthorizedreport.
Parentactualread-onlyload_config+rawJSONcheck confirmed DECLAREDcapturelimitOMITTED,effectivelimit8,388,608,effectivetimeout300s. Inspectionofunattended_client.py126-132,289-297andcanonicalcompactloader shows explicitnondefaultlimits correctlyforwarded. Therefore not an establishedprogramplumbingbug; parentpreparationomittedintended128MiBtechnicalvalue. DoNOTclaimappbug orrequestunnecessarymaintenance. No source/economicrules implicated. Retained128MiB earlier was olderexample/ceiling, notactualpreparedrunnerfield; parentownsincorrectpreparationassumption.
No fix or relaunch applied. Existingpostcompileworkspacecannotusecanonicalprecompilerresume, so preferredsharedrunnerrecovery proposal is ONE newly isolated campaign/run with byte-identicalEA/source/risk/cost/policy, explicit128MiBlimit, originalexpiry2026-11-01T04:58:58Zandremainingbudgets(max98M1,2M4revalidation,1OOS,1drive,0autoretries). Preserveoriginalcampaign/evidence, no DBseed/deletion/historyrewrite. Newnativeprofile/coveragepreparationifrequiredusescanonicalDoctor, noforeignprocesscontrol. This proposal remains UNAUTHORIZED until explicituserresponse; donotdispatch. A largercapdoesnotproveallcapturepredicateswillpass. T6exactpredicateproofunavailable; reportoneNeedsdecision ratherthanextradiagnosticrounds.

### L14 — Authorized single new isolated attempt
User: "si" answeringexactS5recoveryquestion. Parentactualtime2026-10-30T01:05:50-05:00/06:05:50Z,originalexpiry2026-11-01T04:58:58Z. Newidentity20261030-eurusd-h1-kumo-breakout-002,candidate20261030-eurusd-h1-kumo-breakout-candidate-002. ONEnewsharedrunnerlaunchpermitted; original001DB/source/config/evidencenottouched. NewDBmustempty/noDBseed; freshcanonicalprofile/coverageifrequired. SameEAbytehash310d7b4291b7934158b54de236297d00921f268aa7486cf8ce956427423dcb0b,samerisk/policy/frozencoststress1.5points/4.15USDweightedcutoff/modelcalendar; noresult-drivenrecalibration. Newprofilefactsvalidatedagainstfrozencostcontract,originalcostprovenancepreserved. Originalexpiryhardlimit; remainingM1<=98,otherstagebudgets2/1/1/0unchanged; walltimecappedbyoriginaldeadline,notnew48h. Explicitdiagnostic_capture_limit_bytes134217728mustbeassertedbothrawconfig/effectiveloader/toolrequests. T2reopenedforrecoveryprep; T6droppedduechosenrecovery,notfalselymarkedrootcauseproven.

### L15 — Recovery002 clean preparation and profile capture
Worker created002root withsanctionedemptyDB; parent independentlyconstructedProfessionalCampaignRequest,loadednativepipeline,SELECT0campaigns,assertedparsedprofilegeometry==001FINALpipeline. Parentmechanicalsourcecopy byteverified exactoriginalSHA; no001write. Sourceclone/loaderchecks are observed, not omittedpartialworkerproof. Parent launched exactcanonicalDoctorprofile-only002 command asbackgroundjob-3,1200sbudget,stdoutprofile-prepare.stdout.json/stderrprofile-prepare.stderr.txt; no newcampaign/strategy/nativeverificationyet. Whilecaptureruns, newbundle/authorization/compactdraftscanbeadaptedfromfrozen001WITHOUTpreviewingmissingprofile ordispatch; freshprofilehash/admission remains pending. No oldbuilderrerun/expiryrenewal.

### L16 — Recovery002 draft assembled and effective limits observed
Worker cloned002strategy-design.json/pipeline/authorization/runnerprepare; returnedpartialmissingbundle. ParentcompletedONEmechanicalbundleidentityclonefrom001 withinapprovedscope; no logic/risk/costchanges. Actualcompactload passed design/nativefilename20261030-eurusd-h1-kumo-breakout-002, EFFECTIVEcapture134217728 andtimeout900,exactrobustnessconfigequal001. Freshprofilehashomittedpendingcapture, notinvented. Parentread-onlyauthcheck passed canonicalauthorizationvalidationoriginalexpiry2026-11-01T04:58:58Z,remaining168347s atcheck,wallbudget160000<=remaining,M1budget98,retries0,poll5s*32000=160000s,sourcehashidentical,ZEROcampaigns. Draftconstructionnotnativeprofilepreviewproof.
Job-3profilecapturerunning; awaitautomaticcompletioneventwithoutpolling. Then readstdout/stderr/freshprofilefacts, attachactualprofileSHA/read-onlycostadmission/geometrypreview, refreshonlytechnicalremainingboundsifnecessary(noexpiryrenewal), finalparentprelaunchassert128MiB/source/criteria/emptyDB, launchEXACTONEauthorized002sharedrunner. No independentpreparationworkremainsbeforecaptureresult.

### L17 — Recovery002 capture complete and parent final admission proof
Backgroundjob-3completedexit0after5m51; parentreadstdoutprofile1completed/7missing_ranges[],stderrEMPTY. WorkeractualfreshSELECTnativeprofileSHAa5e3ba8733fdabab8bb1fc7a394b36c668763a70e560ee70dbf02da1ede87e4a,costadmission/fullrequiredwindowmatch/unchangedsourcepipelineanddesignidentityonly/0campaignspass. AddedonlyactualprofileSHAintobundle.spec; stale'draftbundlemissing'recordmarkedsuperseded. No source/policy/costrecalibration.
Parentactualreadonlyprelaunchcheck: PREVIEWED0conflicts,digest5ceabac5d91afbfbea95949a4af09248ad88dbdd1ad191de5c6c490297c09a01,ZEROcampaigns,rawAND effectivecapture134217728,timeout900,originalexpiry2026-11-01T04:58:58Z,remaining168078s>=wall160000,budgets98/2/1/1/0,bytehashandrobustnessconfigexactly001unchanged. ValidatedcanonicalpreparationNOTnativeverdict. ReadyforONEuserauthorized002sharedrunnerlaunch; nofurtherautodispatchretry.

### L18 — Recovery002 single authorized native launch consumed
Parent launched exactcanonical './.venv/Scripts/python.exe scripts/run_unattended_mission.py --config backend/var/missions/20261030-eurusd-h1-kumo-breakout-002/runner-prepare.json' asbackgroundjob-4,labelKumo002singleauthorizedrecoveryrunner128MiB. stdout=evidence/runner.stdout.log,stderr=evidence/runner.stderr.log; clientauthoritativeoutcomeexpected evidence/unattended-run.json andmcp-stderr.log. This consumesS5ONEnewlaunch; NOadditionalautomaticrel aunchallowed. Awaitautomaticcompletioneventwithoutpolling; noindependentpreparationremains. Resumeauthorizedreadonlyoutcomeinspectionautomatically. No semantic/mint/drive/performanceverdict claimeduntilactualevidence.

### L19 — Recovery002 native outcome and read-only postmortem
Job-4exit1after51s. Actualtoolrequestsrun_semanticANDfreeze_and_mint includedcapture134217728/timeout900; captureissue001notrepeated. Compileok/static0findings/smokepassed71;run_semanticoutcomeVERIFIED/22121records/0structuralviolations,counts long38,short35,no-long-turn484,longexit17,shortexit10,blocked-exit0NOT_OBSERVED. Mintreturnedokfalse/statusrejected/stagesemantic/outcomeVERIFIED/unobserved_exit_example_ids['blocked-exit'],exactmessage'every declared expected_exit claim must be observed before mint'. Missingacceptanceevidence,NOTeconomicrejection.
Read-onlypostmortem mvul2f18-i-q83k report002/evidence/mint-refusal.md: campaignACTIVE/designDRAFTED/missionAUTHORIZEDready_to_author,0candidates/candidate_backtests/OOS/finalOOSbindings/operatorjobs/professionalattempts/libraryrecords. generation_attempts1SUCCEEDED notmint. 002ledger3MODEL1reservations(smoke,semantic,mintfreshsemantic),nootherstage; plus0012=>overall5/100reserved,MAX95remaining. Reservationnotcompletionproof. No releases,retries,app/source/config/datamutationafterfailure. No IS/OOS/optimization/sensitivity/MC/approval/economicrejection reached.
Nativeguardsemantics.py1196-1225/verification.py1848-1885requiresEVERYexpected_exittrueORfalseobservedbeforemint. Agent-addedblocked-exitacceptanceexample requiresartificialbroker/refusalconditionnotinuserS3summary; successfulnormalexitsdon'testablishit. No actualsource/brokerfaultestablished. design_jsonimmutable(schema1939-1943),so cannotrewrite002 ordeleteclaimtoforcepass. Existingpostcompileresumenotsupported. Neitherappbugnorgateloosening warranted.
Proposedonlynextdecision: approve NEWverification-examplecontract preservingnormalentry/noentry/positiveexitclaims, separateartificialblockedbrokerfailureassurance intoofflinefault-injectionverification(notnativeproof,notyetimplemented/passed), unchangedEAbytes/logic/gates/risk/costs, plusONEfurtherisolatedattemptwithinremaining95M1/2M4reval/1OOS/1drive/originalexpiry2026-11-01T04:58:58Z/0autoretries. This proposal NOTauthorized; no newdesign/nativework. T8blockedonhumanapproval; T3/T4remainincomplete,T5reportsactualNeedsdecision.

### L20 — Explicit contract-review and one retry authorization
Userverbatim: "so revisa ese contrato y reintenta". AuthorizesS6reviewfirst/revisedverificationexamples/newimmutable003design/ONEadditionalisolatedsharedrunnerattempt, notblindmint/gatebypass/appsourcechange. KeepbyteidenticalEAhash310d7b4291b7934158b54de236297d00921f268aa7486cf8ce956427423dcb0b,normalnativeentry/noentry/longexit/shortexitclaims; agent-addedartificialblocked-exitfailureproofseparateofflinewithnoMQLbrokerproofclaim. Olddesigns/recordsintact. Parentclock2026-10-30T05:15:49-05:00/10:15:49Z,originalexpiry2026-11-01T04:58:58Zstillvalid; no48hrenewal. Maxremaining95M1,2M4reval,1OOS,1drive,0automaticretries; reviewactualledgerbeforelaunch. Newids20261030-eurusd-h1-kumo-breakout-003/candidate20261030-eurusd-h1-kumo-breakout-candidate-003. T9reviewfirst,T2newcleanpreparationnext; no newnativeworkyet.

### L21 — Reviewed003 contract and bounded offline evidence
Worker mvutimwh-j-4ium authoredNEW003strategy-design.json/sourcebytecopy/preparationcontract-review.md/test_validation_contract.py/observed-test-output.txt. Parentreadreview/tests/evidence. Same5normalexamples EXACT002content:long-breakout,short-breakout,no-long-turn,confirmed-long-exit,confirmed-short-exit. Onlynewidentityandagent-addedblocked-exitnativehistoryexample removedunderS6; sourceSHA310d7b4291b7934158b54de236297d00921f268aa7486cf8ce956427423dcb0bidentical,app/nativegateunchanged. Actualpublicunobserved_declared_exit_ids tested:002syntheticretainedverdictpatternreturnsblocked-exit;003normalclaimsreturnsnone;missingconfirmed-long-exitstillrefuses. Static/registration/capabilitiespass.
ObservedcontractREDexit1 on002unchanged6claims before003creation, notMQLbehaviorRED;GREEN5offlinechecksexit0. Structuralpinsofsourceexitconfirmationbranch+syntheticfalseclose/falsebook/nonzeroremainingcasesexplicitlyNOTnativeMQLorbrokerfaultinjectionproof. Negativefailurehandlingremainsunprovennative, no inventedclaim. Old002recordsuntouched/no gatebypass. No nativeexecution/newcampaign/DByet. T9doneboundedreview;T2preparationnext.

### L22 — 003 preparation/capture launch and complete runner drafts
Workerprepared003profiledeclarationbyteidentical002/pipelinegeometrybyteidentical002FINAL,requestidentity003/capture1200s/campaignruntime150000<=remaining153434atcheck;sanctionedfreshDBinit/mode=ro0campaigns/ProfessionalCampaignRequest/7requiredwindows/nativepipelineloader/sourcehashpass. Parentreadactualprofile-input-checks.json thenlaunchedcanonical003Doctorprofile-onlyasbackgroundjob-5withstdoutprofile-prepare.stdout.json/stderrprofile-prepare.stderr.txt. No newcampaign/strategyverificationyet.
Whilecaptureindependent, workerassembledALL003bundle/auth/runner/pipelineartifactsandactualcompactloader/nativeauthorizationchecks. Parentreadrunner-draft-checks.json: checked2026-10-30T10:24:23Z,rawAND effectivecapture134217728/timeout900,sourcehashunchanged,datefirst003nativefilename,5reviewedclaims,bundle request/robustness/pipelineEXACT002,originalexpiry2026-11-01T04:58:58Z,95M1/2M4reval/1OOS/1drive/0retry,bothruntime120000<=remaining153274,poll24000*5. Runtimeisconservativeboundedceilingnotnew48h. Costprovenance/rangesfrozen,noprofilehashfabricated;missiondigestnullcanonicaldeferredbinding. DraftNOTlaunch-readybeforefreshprofile/admission/preview.
Awaitjob-5automaticcompletionwithoutpolling; thenparentreadstdout/stderr/freshprofile,attachactualSHA/costadmission/fullwindowcomparison/preview,assertremainingbudgets/expiry/5claims/source/raw+effective128MiB,thenONEauthorized003sharedrunnerlaunch. No independentworkremainsuntilcaptureevent; single003launchNOTconsumedyet. No app/source/001/002writes.

### L23 — 003 capture completion and actual parent final readiness
Job-5exit0after5m51,parentreadstdoutcompletedprofile1/7missing_ranges[]/stderrEMPTY. Finalworker mvutxgx2-m-l6u3 declined financial-profile reads; didNOvalidation,markedUNAVAILABLE/notretried/notclaimedasverifierproof. Parentperformedauthorizedexistingpublicread-onlychecksinlineafterboundedAPIsignaturelookup; no scope/securityblockbypassed.
Actualparentcheck2026-10-30T10:31:01Z: freshprofileSHA3e26e16246ebdc4f97d3ab41d8613d30b96faadfd6bed03ed5a5255988f676f7,selectablefor7exactrequiredwindows,serverDarwinex-Demo/accountUSD/deposit10000/lot0.01..100step0.01,canonicalcostadmissionpass,frozenstress/pipeline/requestpreserved,sourcehash310d7b.../5normalreviewedclaims;oldledgerSELECTexact0012MODEL1+0023MODEL1=5,nootherreservations=>95remaining. Raw/effectivecapture134217728,timeout900;originalexpiry2026-11-01T04:58:58Z/remaining152876>=wall120000/95,2,1,1,0budgetsvalid;ZEROcampaigns. AddedONLYactualnewprofileSHAin003bundle.spec; canonicalpreviewPREVIEWED0conflicts,digest445672ca6409bf89bf05bfe45172607bceb2eaf92699131fa8aa619846106e81,readiness-final.jsonactualevidence. No newsource/gates/app/policychanges; no nativebrokerfaultproofclaim. ReadyforONEauthorized003launch, notnativeoutcomeyet.

### L24 — 003 authorized canonical launch consumed
Parentlaunchedexact './.venv/Scripts/python.exe scripts/run_unattended_mission.py --config backend/var/missions/20261030-eurusd-h1-kumo-breakout-003/runner-prepare.json' asbackgroundjob-6,labelKumo003approvedcontractoneauthorizedfullrunner. stdout=evidence/runner.stdout.log,stderr=evidence/runner.stderr.log; authoritativeclientexpected evidence/unattended-run.json,mcp-stderr.log. This consumesS6ONEretryauthorization; NOadditionalautomaticattempt/missionallowed. Awaitautomaticcompletioneventwithoutpolling; no independentworkremains. Oncompletioninspectactualclient/persistedfactsautomatically; no genericcontinueprompt. No outcome/IS/OOS/performanceproofyet.

### L25 — 003 authoring/mint succeeded, driver terminal evidence under review
Backgroundjob-6exit0after5m14. ParentactualfilteredclientJSON:compileok/static0findings/smokepassed71; semanticVERIFIED22121records/0structuralviolations/all5claimsVERIFIEDcounts38/35/484/17/10; mintedcandidate20261030-eurusd-h1-kumo-breakout-candidate-003 GENERATED/codeSHAd2e8bef463ee11c6bc86db02f9675e2b6764b03eba797ac5ee54fec1ab3aeb98. AuthoredsourceSHA310d7b...unchanged; generatedinstrumentedsourceSHA94aa704af0a2d46c23dc31d4ee4a68636a6acb5166a6f97b25ed78652029066a. Mintlibrarypendingentrystrategy-20261030-eurusd-h1-kumo-breakout-003/pending-f189e9f48f5fc26b4fed2d87 indexed, missingname/descriptions/supported_inputs; NOTpublishedqualifiedreusableversion,no duplicateprevious001/002mintentries.
Nativejobee743b63fc594634854fc2152ae9789f created2026-10-30T10:32:41Zfinished10:37:01Zexit3,statefailed. TerminalmissionsubmitstateREJECTED/measured_outcome'native_economic_rejection',missionmission-0358b6eefadc4fa79a8bac9c5431cb0a. Jobprojectionresearchunknown/reasonno_supervised_oos_bindingisNOTactualgatereason; needcandidate/transition/persistedreportreadback. Runnerstdout/stderrEMPTY,mcpstderrrequestlogsnoexceptions. No retries,newRUN,criteriachangesorpublicationafterresult. T3done;T4terminalresultverification/T5canonicalmetrics/reportlinksnext. Do notpublishverificationrunperformancetable; IS/OOSonlyifnativeproducermeasured.

### L26 — Verified native rejection, canonical IS measurement and report delivery
Read-onlyworker mvuuah0v-n-j4ea inspected003candidate/transition/driverstructuredresult/missionterminaltransition: CANDIDATE_REJECTED fromOPTIMIZED exactreason'sensitivity:rejected:robust_point_fraction:value=0.5:threshold=1.0'; sensitivitypassed0,7measurementsincludingbaseline, frozenrobustneighborfractionminimum1.0/maxdegradation0.5. DriverREJECTED_BY_GATE/failure null/exit3; missionterminaltransitionREJECTEDnative_economic_rejection,notbase-rowAUTHORIZEDprojection. Parentactualmode=roSELECTindependentlyconfirmedcandidateREJECTED/exactreason/sensitivitypassed[0]/oos_results0. No nativefault/retryafterresult; statisticalgatefailureisvalidresearchoutcome,nottechnicalincident.
InitialISCandidateBacktestRepository evidence candidate1/in-sample=>backtest1/initial_is authenticatedretainedrawbytes/fileSHA0750f0bfbddfb589b408087945329ec7dcb0c13b52c8340379d76f92fac85f56andcanonicalrun_hash0898189f1e11adaa7b49c1b9ed06ccbd93cac69f0bc3e6f57db7f23ea2bb039c. CanonicalPerformanceSummary19fieldsretainedinfinal-native-verification.json/run-record.md:USDinitial10000,net766.16,PF1.32,returnDD1.0846900925899707,trades71/deals142,DD706.34/6.63%,balanceStagnation901.7083333333334days,expectancy10.79,win32.394366197183096%,avgwin140.49391304347827/avgloss-46.583958333333335,final10766.16,trade2022-01-03 17:00..2025-10-02 06:07:40 brokernaive(notclaimedUTC). Evaluationbounds2022-01-01..2025-10-31endexclusive. PositiveISdoesNOToverridefailedsensitivity.
OptimizationoneModel1fixedparameterpointpassed; persistedheadline(net/DD/trades)sameinitialIS but separatelyexecutedraw/fullsummaryNOTauthenticated. DoNOTcopyall19ISfieldstoselectedpoint. Workerinspectionpartialonlyinthatextraproof; requestedterminalreason/initialISauthenticated. No furthertester/resultrecalc/verificationrounds. Walkforward/MC/Model4/OOSnotreached,notzeroresults. No globalall-module/UI/liveproofclaim.
Actual003reservations13MODEL1+1DRIVE_ADMISSION,0decisive/OOSattempts/bindings/results; prior2+3=>18MODEL1reservedoverall,arithmetic82remainingNOTnewauthority. Localgenericlibraryentryregistration_pending/missingmetadata,version_idnull; notqualifiedpublishedreusableversion. Noauto-publication/extraqualificationrun. T10waitsuserdecisionforthatremainingdeliveryratherthanpretendcomplete.
IS/optimization/sensitivitypagesHTTP200byte-identicaldisk;indexHTTP200containscandidate. File+HTTPpaths inrun-record.md; stages in-sample-20261030-053311.html,optimization-20261030-053525.html,sensitivity-20261030-053701.html underbackend/var/reports/20261030-eurusd-h1-kumo-breakout-candidate-003/. No regeneration/restarts. Fullappunit/browser/live suites notrun(operation-only/no appchange); earlier5offlinecontractchecksandnativeauthoringpassed. SyntheticfaultchecksnotMQLbrokerfaultproof. Assessmentunavailableuntracked/RDDoffunmanagedpreserved,notapproval.
Risk:none forsharedapplication/gates (unchanged); finaldeliveryisconfirmedresearchREJECTIONwithscopedinitialISproof,notwhole-feature/laterstageapproval. Missingselectedoptimizationfullsummaryandlibraryqualificationexplicitlyreported. No newnativeworkauthorizedorperformed.
