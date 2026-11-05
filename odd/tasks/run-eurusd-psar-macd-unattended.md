# PSAR + MACD key-bar stop — unattended EURUSD RUNs (H1, H4, M30, M15)
Operational preparation, native evaluation and one library publication; no program changes or trading.
Evidence: isolated missions `backend/var/missions/20261105-eurusd-<tf>-psar-macd-001`; no development commits planned.

## Specs

- S1: "en este RUN del pipeline/programa completo, el objetivo es verificar si todo fluje bien, que no tengamos errores y el objetivo es que la estrategia consiga atravesar el flujo entero hasta llegar a aprobado para demo o rechazado para demo...."
- S2: "Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-09-08-30" (approved reading: OOS end 2026-09-30, L2); "TimeFrame:  M15/M30, 1 hora, 4 horas"; "Activo: EURUSD"; "Riesgo: maximo de perdida aceptada 50$ por operacion (puede ser 50$ + comisiones+fees+swap..)".
- S3: "Todo el flujo/pipeline, correlo de manera desantendida/automatica. Solo cuando el riesgo es grande pues te detienes a preguntar..."; "Toda EA debe ser creada de una manera general para que puede ser utilizada en cualquier RUN, en cualquier rango de tiempo. Es decir no debe estar atada a ningun Activo o timeframe o rango de tiempo de evaluacion."
- S4: "Caída máxima aceptable: 25%"; "Beneficio mínimo del escenario pesimista: El beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)"; "Límite de ruina:  75% del capital inicial, 5% de las simulaciones."
- S5: "Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados."
- S6: Closure table: "Al cerrar cada RUN, además del cierre normal, mostrame UNA tabla resumen acumulada con todos los RUN de la misma EA/versión (activos y timeframes anteriores incluidos), calculada desde la base de cada misión, nunca copiada a mano: | Activo | TF | Resultado | Etapa del rechazo | Neto IS (USD) | PF | Trades | DD máx | Win rate |" — mark the new RUN with ▶, pending as "en curso", add "Neto OOS", "PF OOS", "Trades" if any RUN reaches OOS; 2-3 reading lines, no parameter picking.
- S7: Strategy (verbatim): "Parabolic SAR + MACD Indicators: Parabolic SAR (0,02; 0,2); MACD (12; 26; 9; close). Special conditions: the currency pairs during a period of stable volatility; M30/H1/H4; the main one is MACD. The optional is PSAR; Stop Loss is 5-30 points for the min/max of the key bar. BUY: the intersection of the line and the MACD histogram with a turn up; gap up on the PSAR line. Buy Stop is above max key bar. SELL: the intersection of the line and the MACD histogram with a turn down; gap down on the PSAR. Sell Stop is below min key bar. Exit: by Stop Loss or the appearance of a return signal."
- S8: Approved interpretation `psar-macd-keybar-stop` rev1 (L2): generic chart-relative EA, any TF. Key bar = closed bar [1]. BUY setup: MACD main crosses above signal (main1>sig1, main2<=sig2) and main1>main2; optional PSAR filter (default on): SAR1<Low1. Virtual buy stop at High1+1 pip valid only during the next bar (market buy when Ask touches). SELL mirrored (SAR1>High1, sell stop Low1-1 pip). SL Low1-10 pips / High1+10 pips (parameter 5-30). Exit by SL or closed-bar opposite MACD cross (market close). No TP, max 1 position, no trade when SL on wrong side. Lot so SL loss = 50 USD, capital 10,000 USD. "stable volatility" informational.
- S9: Bundle (L2): isolated empty DB, OOS spend authorized in advance, no screening; Monte Carlo per S4; reuse approved EURUSD cost scenario (+0..3 spread points, +0..3.95 USD/lot/night, [0,1,1,3,1,1,0]) only if native facts unchanged, else approved 50% most-adverse rule, stop on conflicting sources; stop if measured_count > 0; publish the EA once.

## Tasks

- T1 [S3,S7,S8] inline, done (L3): author generic EA, design, declarations, static/prior-attempt checks, run script; commit: n/a.
- T2 [S2,S4,S5,S9] inline, done (L3, L4): cost check, Doctor capture, finalize, H1 shared-runner launch; commit: n/a.
- T3 [S9] inline, done (L5): publish the verified EA once; commit: n/a.
- T4 [S2] inline, done (L6): H4, M30, M15 library RUNs; commit: n/a.
- T5 [S1,S6] inline, done (L6): closures and cumulative table; commit: n/a.

## Log

### L1 — original request (verbatim)
See S1-S7 (2026-11-05 prompt).

### L2 — interpretation approval
Presented `psar-macd-keybar-stop` rev1 (S8) and S9 bundle, with OOS end read as 2026-09-30. User: "si vamos!!".

### L3 — authoring, checks, launch
Mission `20261105-eurusd-h1-psar-macd-001` from the over80 template scripts. Generic `strategy.mq5` (5 RTB_DEPENDENCY lines, PERIOD_CURRENT, any TF; virtual one-bar stop, intrabar trigger, closed-bar SIGNAL_EVAL). Static 0 findings; fingerprint a8a6ef9e..., measured_count 0 on root research.db; complexity 96; 8 parameters; OAT 20% on MacdFast/MacdSlow/SarStep/SlOffsetPips. Isolated DB schema 97, 0 campaigns. Cost: help.darwinex.com/execution-costs (2026-11-05T13:45Z) 2.5 EUR/order; spread/swap table unreachable (redirect loop) -> missing official snapshot today, last 2026-11-03; finalizer admits the approved scenario only with unchanged native facts (1,3,-7.9,0.8,USD,5). Launched job-1 `run_h1.sh`.

### L4 — H1 terminal native economic rejection
Job-1 exit0/9m23s; terminals 0; Doctor/finalizer/runner exit0, runner stderr empty (native cost facts unchanged; approved scenario frozen). Mission REJECTED; compile/static/smoke/semantic/mint/generation/in-sample passed; optimization rejected `optimization:rejected:all_points_unprofitable:points=1:min_trades=30` (exit3 gate rejection, not technical). 0 OOS/M4/WF/sensitivity/MC.
Canonical IS (approval._window): net -4381.53, gross 9930.41/-14311.94, PF 0.69, ret/DD -0.99, 622 trades/1244 deals, DD 4438.55/44.39%, stagnation 1399.00 d, expectancy -7.04, win 34.24%, avg win 47.68/loss -33.62, final 5618.47; traded 2022-01-06 15:03:40..2025-10-30 23:59:59 (broker time). OOS advisory no_in_sample_edge (148.1 expected OOS trades). Publication launched as job-2 `tools/publish_v1.py`.

### L5 — library publication; H4/M30/M15 launched
Job-2 exit0/21s: published `strategy-20261105-eurusd-h1-psar-macd-001` "Parabolic SAR + MACD (key-bar stop)", version `v-8c25d45c4c2dc84013ec9173b5474a55` (manifest 15af9f54...308d, source 9d389afe...4721), smoke stale -> grant pmv-c52e0135... + post-mint run_smoke passed (622 trades) -> qualified=true. Library missions `20261105-eurusd-{h4,m30,m15}-psar-macd-001` from the over80 H4 library scripts (schema 97, 0 campaigns, measured_count 0 on root research.db — first attempt mistakenly read the empty mission DB; those freshly generated files were deleted and regenerated from the repo root before any launch). Launched job-3 (sequential; preparation failures stop, runner outcomes do not block the next independent mission).

### L6 — H4/M30/M15 terminal native economic rejections; RUNs closed
Job-3 exit0/28m39s; terminals 0 before each and after; Doctor/finalizer/runner exit0 for all three, runner stderr empty; native cost facts unchanged, approved scenario frozen; LONG/SHORT library previews executable; candidate links to v-8c25d45c recorded. All REJECTED at optimization `all_points_unprofitable:points=1:min_trades=30` (gate rejection); 0 oos_results.
H4: IS net -944.27, gross 3759.04/-4703.31, PF 0.80, ret/DD -0.69, 182 trades/364 deals, DD 1359.04/13.05%, stagnation 1309.50 d, expectancy -5.19, win 32.42%, avg 65.70/-37.34, final 9055.73; traded 2022-01-11..2025-10-10.
M30: IS net -5671.97, gross 19954.32/-25626.29, PF 0.78, ret/DD -0.98, 1266 trades/2532 deals, DD 5794.43/57.76%, stagnation 1395.96 d, expectancy -4.48, win 36.73%, avg 43.85/-30.50, final 4328.03; traded 2022-01-03..2025-10-30.
M15: IS net -9601.93, gross 17633.04/-27234.97, PF 0.65, ret/DD -0.97, 1399 trades/2798 deals, DD 9945.36/96.15%, stagnation 1315.86 d, expectancy -6.86, win 32.17%, avg 39.92/-27.17, final 398.07; traded 2022-01-03..2025-09-10.
Cumulative table from each mission DB (`tools/cumulative_table.py`, PYTHONIOENCODING=utf-8 needed for the marker). Four RUNs of v-8c25d45c: 0 approved, 4 economic rejections, 0 technical failures, no OOS spent, no program code changed. Risk: none.

### L7 — XAUUSD M30/H1/H4 request; launched
User: "Run en XAUUSD M30, 1h y 4h". Missions `20261105-xauusd-{m30,h1,h4}-psar-macd-001` (library v-8c25d45c, no source writes) generated from the EURUSD library scripts with XAUUSD profile/commission (0.0025% of nominal per order) from `20261103-xauusd-h1-outside-bar-atr-001`. Cost: operator-approved XAUUSD scenario `20261104-xauusd-m30-universal-kit-001/evidence/approved-cost-stress.json` (0..26.5 points, 0..28.45 USD/lot/night, [0,1,1,3,1,1,0]); finalizer requires modes (1,3,USD,calc2) and, if swaps differ from (-56.9,31.5), re-applies the approved most-adverse rule (swap bound = max(28.45, half max|swap|)) before any write. Disclosure: 2-digit pip rule -> SL offset 0.10 USD, buffer 0.01 USD (approved rev1 rule unchanged). Prepares passed (measured 0 on root research.db, schema 97, 0 campaigns). Launched job-4 (sequential; any nonzero stop).

### L8 — XAUUSD M30/H1/H4 terminal native economic rejections; reason-label defect found
Job-4 exit0/47m49s; agent log 20261105.log (925462454 bytes) moved to logs/archive before M30; terminals 0; Doctor/finalizer/runner exit0 for all three, runner stderr empty; native facts unchanged (1,3,-56.9,31.5,USD,2) -> approved scenario (0..26.5 points, 0..28.45 USD/lot/night) frozen unchanged; candidate links to v-8c25d45c recorded. 0 oos_results.
M30: REJECTED optimization all_points_unprofitable. IS net -3506.78, gross 39213.51/-42720.29, PF 0.92, ret/DD -0.57, 1430 trades/2860 deals, DD 6144.60/55.87%, stagnation 910.42 d, expectancy -2.45, win 30.28%, avg 91.81/-41.07, final 6493.22; traded 2022-01-03..2025-10-30.
H1: optimization passed (funnel-selection model1); REJECTED at sensitivity. IS net 77.96, gross 19427.49/-19349.53, PF 1.00, ret/DD 0.04, 688 trades/1376 deals, DD 1950.10/17.94%, stagnation 357.58 d, expectancy 0.11, win 31.10%, avg 92.72/-39.65, final 10077.96; traded 2022-01-04..2025-10-30. Sensitivity (16 neighbours, persisted): distribution-v1 profitable fraction 11/16 = 0.6875 < 0.8 (fail), median 195.58 >= 0.5x77.96 (pass), P25 -60.54 <= 0 (fail) -> verdict correct. No WF/MC/M4/OOS.
H4: REJECTED optimization all_points_unprofitable. IS net -103.38, gross 4663.52/-4766.90, PF 0.98, ret/DD -0.06, 183 trades/366 deals, DD 1616.09/15.86%, stagnation 1297.17 d, expectancy -0.56, win 29.51%, avg 88.78/-35.70, final 9896.62; traded 2022-01-03..2025-10-17.
Defect (verified, read-only): the persisted H1 reason `sensitivity:rejected:robust_point_fraction:value=0.625:threshold=1.0` cites the legacy all-neighbour rule, which distribution-v1 campaigns do not apply. `campaign/pipeline.py:_sensitivity_rejection_reason` ignores `config.criterion`; `sensitivity_gate.sensitivity_criterion_from_config` decides with distribution-v1. A distribution failure whose legacy terms pass would raise ValueError (technical stop) instead of rejecting. No code changed; needs user decision.
Seven RUNs of v-8c25d45c: 0 approved, 7 economic rejections, 0 technical failures.
