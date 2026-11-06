# Forex Smart Indicators — unattended EURUSD RUNs (H1, M15, M30, H4)
Operational preparation, native evaluation and one library publication; no program changes or trading.
Evidence: isolated missions `backend/var/missions/20261105-eurusd-<tf>-smart-ind-001`; no development commits planned.

## Specs

- S1: "en este RUN del pipeline/programa completo, el objetivo es verificar si todo fluje bien, que no tengamos errores y el objetivo es que la estrategia consiga atravesar el flujo entero hasta llegar a aprobado para demo o rechazado para demo...."
- S2: "Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-09-08-30" (approved reading: OOS end 2026-09-30, L2); "TimeFrame:  M15/M30, 1 hora, 4 horas"; "Activo: EURUSD"; "Riesgo: maximo de perdida aceptada 50$ por operacion (puede ser 50$ + comisiones+fees+swap..)"; "Si a continuacion, se detalla un activo, diferente, o timeframes diferentes o riesgo diferente, pues lo vas a obviar y vas a utilizar lo detallado anteriormente."
- S3: "Todo el flujo/pipeline, correlo de manera desantendida/automatica. Solo cuando el riesgo es grande pues te detienes a preguntar..."; "Toda EA debe ser creada de una manera general para que puede ser utilizada en cualquier RUN, en cualquier rango de tiempo. Es decir no debe estar atada a ningun Activo o timeframe o rango de tiempo de evaluacion."
- S4: "Caída máxima aceptable: 25%"; "Beneficio mínimo del escenario pesimista: El beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)"; "Límite de ruina:  75% del capital inicial, 5% de las simulaciones."
- S5: "Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados."
- S6: Closure table: "Al cerrar cada RUN, además del cierre normal, mostrame UNA tabla resumen acumulada con todos los RUN de la misma EA/versión (activos y timeframes anteriores incluidos), calculada desde la base de cada misión, nunca copiada a mano: | Activo | TF | Resultado | Etapa del rechazo | Neto IS (USD) | PF | Trades | DD máx | Win rate |" — mark the new RUN with ▶, pending as "en curso", add "Neto OOS", "PF OOS", "Trades" if any RUN reaches OOS; 2-3 reading lines, no parameter picking.
- S7: Strategy (verbatim): "Forex Smart Indicators: Parabolic SAR (0,02; 0,2); MACD (8; 21; 1; close); LWMA (5; 0; Linear Weighted; HLC/3); LMA (36; 0; Linear Weighted; HLC/3); Stochastic (12; 12; 5; low/high; LWMA; 20, 40, 60, 80). Special conditions: major currency pairs; TF is not lower than M30. Parabolic signal is late. Trailing Stop Loss is 10-15 points. BUY: 1st signal is when Stochastic turns up below the level of 40; intersection of MA from the bottom up; a gap on the PSAR and a turn on the MACD up is an additional signal. SELL: 1st is when Stochastic turns downward above the level of 60; intersection of MA from top to bottom; a gap on the PSAR and a turn on the MACD down. Exit: by Stop Loss or reverse signal."
- S8: Approved interpretation `forex-smart-indicators` rev1 (L2): generic chart-relative EA, any TF (M15 allowed by the operator TF list). PSAR 0.02/0.2; MACD 8/21/1 close; LWMA 5 and LWMA 36 on HLC/3 (PRICE_TYPICAL); Stochastic K12/D12/slowing 5, MODE_LWMA, STO_LOWHIGH; closed bars. BUY trigger: LWMA5 crosses above LWMA36 on bar [1]; required: %K turned up below 40 within the last 5 bars (%K[i] > %K[i+1] with %K[i+1] < 40), PSAR below price, MACD[1] > MACD[2]; market entry at next bar open. SELL mirror (cross down, %K turn down above 60, PSAR above, MACD falling). Initial SL = PSAR[1], minimum 10 pips; lot for 50 USD risk on 10,000 USD; max 1 position; no TP. Trailing 12 pips (parameter 10-15) armed once profit exceeds 12 pips. Exit by SL/trailing or reverse signal; the reverse signal closes and, when the close is confirmed, opens the opposite position.
- S9: Bundle (L2): EURUSD Darwinex-Demo 10,000 USD; isolated empty DB; unattended, no screening, OOS spend pre-authorized; Monte Carlo per S4; reuse approved EURUSD cost scenario (+0..3 spread points, +0..3.95 USD/lot/night, [0,1,1,3,1,1,0]) only if native facts unchanged, else approved 50% most-adverse rule, stop on conflicting sources; stop if measured_count > 0; H1 first (authored + publish once), then M15/M30/H4 library RUNs.

## Tasks

- T1 [S3,S7,S8] inline, done (L3): author generic EA, design, declarations, static/prior-attempt checks, run script; commit: n/a.
- T2 [S2,S4,S5,S9] inline, done (L3, L4): cost check, Doctor capture, finalize, H1 shared-runner launch; commit: n/a.
- T3 [S9] inline, done (L5): publish the verified EA once; commit: n/a.
- T4 [S2] inline, done (L5-L8): M15, M30, H4 library RUNs; commit: n/a.
- T5 [S1,S6] inline, done (L4-L8): closures and cumulative table; commit: n/a.

## Log

### L1 — original request (verbatim)
See S1-S7 (2026-11-05 prompt).

### L2 — interpretation approval
Presented `forex-smart-indicators` rev1 (S8) and S9 bundle, with OOS end read as 2026-09-30. User: "si."

### L3 — authoring, checks, launch
Mission `20261105-eurusd-h1-smart-ind-001` from the BB scalp H1 preparation scripts (template configs from `20261105-eurusd-h1-bb-scalp-001`, cost policy stripped and re-frozen by the finalizer). Generic `strategy.mq5` (10 RTB_DEPENDENCY lines, PERIOD_CURRENT, any TF, intrabar trailing via Trade_TightenOwnStopByTicket armed by profit > trail), magic 2026110521, 15 parameters, complexity 87. Static 0 findings; fingerprint d4e5cd09..., measured_count 0 on root research.db. OAT 20% on InpFastMa/InpSlowMa/InpStochK/InpTrailPips. No expected_exit acceptance examples (lesson from BB scalp mint stops). Cost: help.darwinex.com/execution-costs re-checked 2026-11-06T02:40Z: ~0.005% nominal, 5 EUR round trip per lot (2.5 EUR/order); no spread/swap figures on the page -> finalizer reuses the approved scenario only with unchanged native facts (1,3,-7.9,0.8,USD,5). Launched job-1 `run_h1.sh`.

### L4 — H1 terminal native economic rejection (optimization)
Job-1 exit0/14m40s; terminals 0; Doctor/finalizer/runner exit0, runner stderr empty; native cost facts unchanged -> approved scenario frozen (0..3 points, 0..3.95 USD/lot/night, [0,1,1,3,1,1,0]). Compile/static/smoke/semantic/mint/generation/in-sample passed; optimization REJECTED `all_points_unprofitable:points=1:min_trades=30` (exit3 gate rejection). 0 sensitivity/WF/MC/M4/OOS.
Canonical IS (summarize via approval._window): net -325.42, gross 7393.74/-7719.16, PF 0.96, ret/DD -0.48, 665 trades/1330 deals, DD 674.04/6.74%, stagnation 1397.95 d, expectancy -0.49, win 72.03%, avg win 15.93/loss -40.14, final 9674.58; traded 2022-01-03 07:00..2025-10-29 22:41. OOS advisory no_in_sample_edge. Publication launched as job-2.

### L5 — library publication; M15/M30/H4 launched
Job-2 exit0/49s: published `strategy-20261105-eurusd-h1-smart-ind-001` "Forex Smart Indicators (PSAR, MACD, LWMA, Stochastic)", version `v-d7e139f4754a829b23fe67f3b583689a` (manifest b9b671fe...a05d, source d546fa66...be6c), smoke stale -> grant pmv-d2c30bfd... + post-mint run_smoke passed (665 trades) -> qualified=true. Library missions `20261105-eurusd-{m15,m30,h4}-smart-ind-001` from the BB scalp EURUSD M15 library scripts (version/manifest/source, origin, ids, rule text and TF replaced; ORIGIN paths verified to exist; user_confirmation quote restored after the TF substitution). Prepares passed (measured_count 0 on root research.db, 0 campaigns). Launched job-3 `run_chain.sh` (M15 -> M30 -> H4; only a running terminal stops the chain).

### L6 — M15 smoke timeout; M30 rejected; H4 drive owner lost; retries launched
User: "como vamos? porque demoros tanto". Job-3 findings:
- M15 (-001): Doctor/finalizer exit0; runner exit1 "Outcome: error": library-target `run_smoke` BacktestError, terminal timed out after 900 s (tester started 21:50:16 local, killed 22:05:16). Technical stop, no candidate, 0 OOS.
- M30 (-001): Doctor/finalizer/runner exit0; REJECTED optimization all_points_unprofitable (OOS advisory no_in_sample_edge). Numbers in L7.
- H4 (-001): candidate reached OPTIMIZED (smoke 45 trades; IS backtest 191 trades net +59.06; funnel-selection model1 pass=1 at 03:31Z). During sensitivity, point_11 finished cleanly at 22:42:35 local; then the detached drive owner disappeared (owner_exists False, pid 484560 absent, no owner diagnostics, heartbeat 03:42:37Z) while the job stayed `running`; the runner would have polled SELECT-only for up to 24 h. Cause of termination unknown (no exception evidence).
Actions: stopped job-3 (runner/MCP only; 0 terminals); reconciled H4 through the sanctioned `rtb.api --db <mission db> --port 8019` startup reconcile (25 s, then exited): job `lost` "persisted owner is absent after restart; kill-on-close ended its tree", diagnostics only `owner_absent_on_reconcile`. The drive admission is consumed, so retries are new missions `20261105-eurusd-{h4,m15}-smart-ind-002` (same library version, same declarations; M15 tester_timeout_seconds 3600 instead of 900, an operational runner setting). Prepares passed (measured 0). Launched job-4 (H4 then M15) and read-only owner watcher job-5 (relative-path bug, replaced by job-6).

### L7 — M30 numbers; H4 -002 terminal native economic rejection (sensitivity)
M30 (-001) IS: net -952.01, gross 20908.71/-21860.72, PF 0.96, ret/DD -0.56, 1383 trades/2766 deals, DD 1698.59/16.93%, stagnation 1396.27 d, expectancy -0.69, win 62.18%, avg 24.97/-39.79, final 9047.99; traded 2022-01-03..2025-10-30.
H4 (-002): Doctor/finalizer/runner exit0; driver alive through all 15 sensitivity points (no owner loss this time, so the -001 loss was not deterministic at point 11); job `failed` exit 3 = REJECTED_BY_GATE at OPTIMIZED -> CANDIDATE_REJECTED: `sensitivity:rejected:profitable_neighbor_fraction:value=0.643:threshold=0.8;p25_neighbor_net_profit:value=-109.06:threshold=0`. Variant nets: -263.35, -84.71, -163.54, 54.20, 36.90, 134.23, 92.88, 105.19, 13.02, -192.88, 145.95, -117.18, 70.61, 87.79 (baseline 59.06). 0 WF/MC/M4/OOS.
IS (identical to -001): net 59.06, gross 1158.84/-1099.78, PF 1.05, ret/DD 0.16, 191 trades/382 deals, DD 378.01/3.73%, stagnation 987.99 d, expectancy 0.31, win 85.34%, avg 7.37/-39.17, final 10059.06; traded 2022-01-04..2025-10-30. M15 -002 started.

### L8 — M15 -002 terminal native economic rejection (optimization); RUNs complete
Job-4 exit0/34m37s; Doctor/finalizer/runner exit0, runner stderr empty; library link recorded. Target smoke passed in 21 s (727 trades) -> the -001 900 s timeout was a stalled tester run, not normal slowness (cause unknown). REJECTED optimization all_points_unprofitable. IS net -4386.59, gross 46694.23/-51080.82, PF 0.91, ret/DD -0.73, 2838 trades/5676 deals, DD 5993.82/59.32%, stagnation 1396.17 d, expectancy -1.55, win 53.66%, avg 31.53/-36.15, final 5613.41; traded 2022-01-03..2025-10-30.
Totals v-d7e139f4 (6 missions, 4 TFs): 0 approved; 4 economic rejections (H1/M30/M15 optimization, H4 sensitivity); 2 technical stops in -001 missions (M15 smoke timeout, H4 drive owner lost without diagnostics), both recovered by -002 missions. 0 OOS/Model4 spent, 0 program code changes. Open observation for the user: two unexplained native/owner stalls in one session. Terminals 0; no background jobs.
