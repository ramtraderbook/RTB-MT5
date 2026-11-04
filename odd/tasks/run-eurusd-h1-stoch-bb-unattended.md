# Stochastic + Bollinger channel reversal — unattended EURUSD H1 RUN
Operational preparation, native evaluation and library publication; no program changes or trading.
Evidence: isolated mission `backend/var/missions/20261104-eurusd-h1-stoch-bb-001`; no development commits planned.

## Specs

- S1: "en este RUN del pipeline/programa completo, el objetivo es verificar si todo fluje bien, que no tengamos errores y el objetivo es que la estrategia consiga atravesar el flujo entero hasta llegar a aprobado para demo o rechazado para demo...."
- S2: "Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-10-31"; "TimeFrame:  1 hora"; "Activo: EURUSD"; "Riesgo: maximo de perdida aceptada 50$ por operacion (puede ser 50$ + comisiones+fees+swap..)"
- S3: "Todo el flujo/pipeline, correlo de manera desantendida/automatica. Solo cuando el riesgo es grande pues te detienes a preguntar..."; "Toda EA debe ser creada de una manera general para que puede ser utilizada en cualquier RUN, en cualquier rango de tiempo. Es decir no debe estar atada a ningun Activo o timeframe o rango de tiempo de evaluacion."
- S4: "Caída máxima aceptable: 25%"; "Beneficio mínimo del escenario pesimista: El beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)"; "Límite de ruina:  75% del capital inicial, 5% de las simulaciones."
- S5: "Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados."
- S6: "si aprobado todo" — approval of `stoch-bb-channel-reversal` revision 1 (L2) and external access (L2).
- S7: "recuerda E! en mido general y una vez este verificada pues debe ser publicado"
- S8: "ahora en timeframe 15 minutos" -> "corree en M30"
- S9: "RUn en otro activo: XAUUSD M30 y luego 1h"
- S10: "prueba en timeframe 4h" / "en los 2 activos"
- S11: "ahora Run en XTIUSD M30, 1h y 4h"
- S12: "ahora corrramos GBPUSD M15, 1H y 4H"
- S13: "Ahora RUN en AUDCAD, M30, 1H y 4H"
- S14: "Run USDJPY M30, 1H y 4H"

## Tasks

- T1 [S2,S5,S6] inline, done (L3): native EURUSD facts and official cost sources; cost stress by previously approved method (L5 of the 2026-11-03 EURUSD RUN); commit: n/a (operations).
- T2 [S3,S6,S7] inline, done (L3): author generic EA, declarations, static/portability/prior-attempt checks; commit: n/a.
- T3 [S2-S5] inline, done (L4): profile capture, pipeline/bundle freeze; commit: n/a.
- T4 [S1-S5] inline, done (L5): single shared-runner launch and canonical closure; commit: n/a.
- T5 [S7] inline, done (L6): publish verified version to the library; commit: n/a.
- T6 [S8] inline, done (L7-L9): EURUSD M30 exact-library RUN of v-f692ab66; commit: n/a.
- T7 [S9] inline, done (L10-L11): XAUUSD M30 exact-library RUN; commit: n/a.
- T8 [S9] inline, done (L12): XAUUSD H1 exact-library RUN; commit: n/a.
- T9 [S10] inline, done (L13-L14): EURUSD H4 and XAUUSD H4 exact-library RUNs; commit: n/a.
- T10 [S11] inline, done (L15-L16): XTIUSD M30/H1/H4 exact-library RUNs; commit: n/a.
- T11 [S12] inline, done (L17-L18): GBPUSD H1/H4 exact-library RUNs (M15 refused by the EA rule); commit: n/a.
- T12 [S12] inline, done (L18-L20): GBPUSD M30 exact-library RUN (user: "si tambien M30"; -001 technical stop, -002 recovery); commit: n/a.
- T13 [S13] inline, done (L20-L22): AUDCAD M30/H1/H4 exact-library RUNs; commit: n/a.
- T14 [S14] inline, done (L23-L24): USDJPY M30/H1/H4 exact-library RUNs; commit: n/a.

## Log

### L1 — original request (verbatim)

Hola, vamos a lanzar el pipeline/campana/ flujo completoo, para la estrategia en lenguaje natural/codigo que te voy a compartir mas adelante... Venimos de mejorar/editar, el modulo para generar las estrategias en codigo (lenguaje
mql5) con la respectiva biblioteca (http://localhost:5183/strategies); modificamos mejoramos la cantidad y presentacion de resultados del backesting IS-OOS, mejorarmos el analisis de sensibilidad y montecarlos...
Es decir, en este RUN del pipeline/programa completo, el objetivo es verificar si todo fluje bien, que no tengamos errores y el objetivo es que la estrategia consiga atravesar el flujo entero hasta llegar a aprobado para demo o rechazado para demo....
Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-10-31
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

Estrategia en lenguaje natural/o referencia a EA de la biblioteca (http://localhost:5183/strategies): The Stochastic + Trend trading method Indicators: Bollinger Bands (20; 2; 0; close) or any channel indicator; Stochastic (5; 3; 3).

Special conditions: the timeframe is not lower than M30; flat periods; we do not trade before and after the news release.

BUY: the price is turning up from the lower border of the channel, the fast oscillator line crosses the slow one from the bottom up in the oversold zone. The entrance is at the next bar after the crossing of the Stochastic lines.

SELL: the price is turning down from the upper border of the channel, the fast oscillator line crosses the slow one from top to bottom in the overbought zone. The entrance is at the next bar after the crossing of the Stochastic lines.

Exit or reversal: reverse signal.

### L2 — interpretation and access approval

Presented `stoch-bb-channel-reversal` revision 1 before any MQL5 (library has no such EA; closest is Gold Mine, different logic):
- RUN EURUSD H1, exact IS/OOS; EA chart-relative (`_Symbol`/`PERIOD_CURRENT`), no dates.
- BB(20;2;0;close), Stoch(5;3;3) SMA Low/High. Cross bar = last closed bar [1]; market entry at next bar open.
- BUY: K[2]<=D[2] and K[1]>D[1]; K[2],D[2]<20; some Low of bars [1..3] <= lower band; Close[1] > lower band[1] and Close[1] > Close[2]. SELL mirrored (upper band, >80).
- Agent-established: flat filter |midBB[1]-midBB[11]| <= 0.25 x band width[1]; refuse TF < M30; SL at extreme of bars [1..3]; lot so SL loss = USD50 (costs/gaps extra); no TP; max 1 position; both directions.
- Exit/reversal: opposite valid signal closes; if flat confirmed, opens the opposite on the same bar.
- Disclosed: news filter not implementable in the Strategy Tester (no economic calendar); recorded as assumption.
- Base fixed, OAT ±20% diagnostic only.
- Access for this RUN only: `C:\MT5\Research-01`, `...\MetaQuotes\Terminal\Common`, RTB-MT5 evidence authority (signing only). No demo/live trading.
User: "si aprobado todo. recuerda E! en mido general y una vez este verificada pues debe ser publicado".

### L3 — authoring, checks, native costs, profile capture launched

Authored generic `strategy.mq5` (rev1; iBands/iStochastic on PERIOD_CURRENT, 12 RTB_DEPENDENCY declarations, refuses TF < M30, reversal only after confirmed flat book). `preparation/build_declarations.py`: registration validation + static check passed (0 findings); prior attempts (root research.db mode=ro) fingerprint 7a1e431f..., measured_count 0. 7 parameters with wide generic design ranges (so publication contracts can narrow them); OAT 20% x 5 levels on BandsPeriod/BandsDeviation/StochK/ZoneLevel; seed 20261104; complexity 75. Offline portability: timeframe_portable=true, M30/H1/H4/D1 resolve 12 probes.
Isolated DB via rtb.api --init-db: schema 97, 0 campaigns; no terminal64 running.
Native observation (job1 exit0/25s, 0 orders/deals) 2026-11-04T13:38:08Z Darwinex-Demo/USD hedging/build6230/lev200; EURUSD point0.00001, contract100000, spread 3 points, calc5, profit USD, margin EUR, swap_mode1 -7.9/+0.8, triple weekday3; calendar Mon..Sun [1,1,3,1,1,0,0].
Official table (isolated headless Chromium, 2026-11-04T13:38:10Z; update 03/11/2026 17:36 UTC): EURUSD 0.4 pips, 100000 EUR, pip 10 USD, -7.90/+0.80 USD, 2.5 EUR/order, 17:00 NY, Wednesday triple.
Cost stress: reuse of the operator-approved 2026-11-03 EURUSD bounds (0..3 extra spread points, 0..3.95 USD/lot/weighted night, server 00:00 [0,1,1,3,1,1,0]); more adverse than half of today's 3-point snapshot; frozen before any evaluation. Launched job2 Doctor profile-only capture (OOS end 2026-10-31).

### L4 — profile READY, mission frozen, single runner launch

Job2 Doctor profile-only exit0/5m37s; profile1 completed (ready=false only: no bound campaign); all seven windows covered, no missing ranges (IS 1418957/1418957, OOS 2025-11-01..2026-10-31 369539/369539 minutes). Finalizer passed get_selectable with own windows, USD/Darwinex-Demo/10000, swaps -7.9/+0.8, calc5, require_cost_compatible_profile and distribution-v1. Stored profile `23ba2501...0338`, runtime `8c532c67...e9`, pipeline `e514eabc...91dc`, source `bcb5e4de...227d`. Budget 40 M1/2 M4/1 OOS/1 drive/0 retries/46800 s, expiry 24h. Prelaunch: 0 terminals, 0 campaigns; `evidence/runner-dispatch-issued.json`. Launched job3 shared runner (authored mode), candidate `20261104-eurusd-h1-stoch-bb-candidate-001`.

### L5 — terminal native economic rejection

Job3 exit0/3m09s, stderr empty. Mission REJECTED; candidate `20261104-eurusd-h1-stoch-bb-candidate-001` rejected at optimization (driver exit3 gate rejection, not technical). Compile/static/smoke/semantic/mint/generation/in-sample passed. Reason `optimization:rejected:all_points_unprofitable:points=1:min_trades=30`.
Canonical IS (approval._window): net -5111.10, gross 11319.80/-16430.90, PF 0.69, return/DD -0.77, 360 trades/720 deals, DD 6644.33/58.71%, stagnation 1169.54 d, expectancy -14.20, win 14.17%, avg win 225.52/loss -49.15, final 4888.90 USD; traded 2022-01-03 21:00..2025-10-30 23:59:59 (broker time). 0 OOS/M4/WF/sensitivity/MC rows. Reports smoke/in-sample/optimization, index HTTP 200.

### L6 — library publication

`tools/publish_v1.py` exit0/16s: register_strategy_version published `strategy-20261104-eurusd-h1-stoch-bb-001` version `v-f692ab66e6060d5ceb0f3c20554f81e8` (manifest `2af1f3c6...789b`), initially smoke stale; post-mint validation grant + run_smoke passed (360 trades); re-register linked; qualified=true. Catalogue GET /strategy-library?name=... returns the version qualified. No program code changed. Risk: none.

### L7 — M15 refused by the approved EA rule; user chose M30

User: "ahora en timeframe 15 minutos". Explained v1 refuses TF < M30 (approved special condition), so M15 needs a revision 2 that changes declared logic; asked approval. User: "corree en M30".

### L8 — M30 exact-library mission prepared

Mission `backend/var/missions/20261104-eurusd-m30-stoch-bb-001`, library mode, version `v-f692ab66e6060d5ceb0f3c20554f81e8`, manifest `2af1f3c6...789b`, source `bcb5e4de...227d`; no source authored. prepare_profile_declarations: design M30, cost_stress removed until facts confirmed, prior measured 0. Isolated DB schema 97, 0 campaigns, 0 terminals. Same external targets as L2 for this follow-up RUN (no trading). Cost: reuse the approved EURUSD scenario only if M30 native facts are unchanged. Launched job5 Doctor profile capture.

### L9 — M30 terminal native economic rejection

Job5 Doctor exit0/5m40s, all seven windows covered without missing ranges; finalizer confirmed unchanged native cost facts, reused and froze the approved scenario, previews LONG/SHORT executable for the exact version. Job6 runner (library mode) exit0/3m19s, stderr empty. Mission REJECTED; candidate `20261104-eurusd-m30-stoch-bb-candidate-001` rejected at optimization (exit3 gate rejection, not technical); compile/static/smoke/semantic/mint passed; candidate link to v-f692ab66 recorded. Reason `optimization:rejected:all_points_unprofitable:points=1:min_trades=30`.
Canonical IS: net -2797.15, gross 32340.50/-35137.65, PF 0.92, return/DD -0.47, 804 trades/1608 deals, DD 5907.97/45.06%, stagnation 650.25 d, expectancy -3.48, win 18.66%, avg win 219.60/loss -49.35, final 7202.85 USD; traded 2022-01-03 06:00..2025-10-30 15:28:40 (broker time). 0 OOS/M4/WF/sensitivity/MC. No program code changed. Risk: none.

### L10 — XAUUSD missions prepared; costs and M30 profile launched

User: "RUn en otro activo: XAUUSD M30 y luego 1h". Missions `20261104-xauusd-m30-stoch-bb-001` and `20261104-xauusd-h1-stoch-bb-001` (library mode, v-f692ab66). Scripts adapted from the EURUSD M30 library RUN; XAUUSD profile declaration/commission (0.0025% of order nominal per order, metal sessions) from `20261103-xauusd-h1-outside-bar-atr-001`. Cost: reuse that RUN's operator-approved XAUUSD scenario (+0..26.5 spread points, +0..27.35 USD/lot/weighted night, server 00:00 [0,1,1,3,1,1,0]) only if native facts are unchanged (swap_mode1 -54.7/+29.3, triple3, profit USD, calc2). Official commodities table (2026-11-04T14:25Z; update 03/11/2026 17:36 UTC): XAUUSD 0.46 pips, 100 XAU, tick 1 USD, -54.70/+29.30 USD, 0.0025% order value, 17:00 NY, Wednesday triple. M30 prepare: prior measured 0; DB schema 97, 0 campaigns, 0 terminals. Launched job7 native observation + Doctor M30 capture.

### L11 — XAUUSD M30 terminal native economic rejection; H1 profile capture launched

Job7: native observation exit0 (spread 47 points, swaps -54.7/+29.3, swap_mode1, triple3, profit USD, calc2, calendar [1,1,3,1,1,0,0]; unchanged facts) and Doctor M30 exit0/11m10s, all seven windows covered without missing ranges (IS 1355624/1355624, OOS 351983/351983). Finalizer reused/froze the approved XAUUSD scenario; previews executable. Job8 runner (library) exit0, stderr empty: REJECTED at optimization (exit3 gate rejection), compile/static/smoke/semantic/mint passed, candidate link recorded. Reason `optimization:rejected:all_points_unprofitable:points=1:min_trades=30`.
Canonical IS: net -3530.35, gross 25291.08/-28821.43, PF 0.88, return/DD -0.55, 701 trades/1402 deals, DD 6392.62/62.12%, stagnation 1322.70 d, expectancy -5.04, win 17.26%, avg win 212.81/loss -47.60, final 6469.65 USD; traded 2022-01-06 01:01..2025-10-30 23:52:40. 0 OOS/M4/WF/sensitivity/MC. Job8 continues with the H1 Doctor capture.

### L12 — XAUUSD H1 terminal native rejection at sensitivity

Job8 Doctor H1 exit0, all seven windows covered without missing ranges; finalizer reused/froze the approved XAUUSD scenario, previews executable. Job9 runner (library) exit0/6m12s, stderr empty: REJECTED (exit3 gate rejection). Compile/static/smoke/semantic/mint/in-sample/optimization passed; sensitivity rejected `sensitivity:rejected:robust_point_fraction:value=0.7142857142857143:threshold=1.0` (10 of 14 OAT variants profitable; negative: BandsDeviation 2.2/2.4, BandsPeriod 16, ZoneLevel 22). OOS, Model4, walk-forward, Monte Carlo not reached.
Canonical IS: net 476.48, gross 14640.47/-14163.99, PF 1.03, return/DD 0.15, 341 trades/682 deals, DD 3099.41/23.61%, stagnation 720.06 d, expectancy 1.40, win 14.08%, avg win 319.99/loss -46.51, final 10476.48 USD; traded 2022-01-06 02:00..2025-10-20 17:20:40. OOS advisory likely_inconclusive (88.7 expected vs 30159 needed). Reports smoke/in-sample/optimization/sensitivity. No program code changed. Risk: none.

### L13 — H4 pair prepared and launched

User (after "ahora M30" was answered as already measured, and the H1 one-position check: max concurrent 1 in both H1 RUNs; 86% stop exits): "prueba en timeframe 4h" / "en los 2 activos". Missions `20261104-eurusd-h4-stoch-bb-001` and `20261104-xauusd-h4-stoch-bb-001` (library mode, v-f692ab66) from the M30/H1 library scripts; prepare passed (prior measured 0), DB schema 97. `run_h4_pair.sh` (job10) chains, per asset: terminal check, Doctor capture, finalizer (refuses if native cost facts changed), shared runner; stops on any failure.

### L14 — H4 pair terminal native rejections

Job10 exit0/29m47s; per asset terminals 0, Doctor exit0, finalizer exit0 (native cost facts unchanged, approved scenario frozen, previews executable), runner exit0 with stderr empty; both REJECTED (exit3 gate rejection, not technical).
EURUSD H4: rejected at optimization `all_points_unprofitable:points=1:min_trades=30`. Canonical IS: net -264.53, gross 4124.57/-4389.10, PF 0.94, return/DD -0.18, 104 trades/208 deals, DD 1445.80/13.17%, stagnation 843.67 d, expectancy -2.54, win 16.35%, avg win 251.14/loss -48.54, final 9735.47; traded 2022-01-03 04:00..2025-10-30 23:59:59.
XAUUSD H4: optimization passed; sensitivity rejected `robust_point_fraction:value=0.21428571428571427:threshold=1.0` (3/14 profitable: BandsDev 2.4 +2689, BandsPeriod 16 +2133, Zone 22 +64, Zone 24 +266; the rest negative). Canonical IS: net 433.21, gross 4679.06/-4245.85, PF 1.10, return/DD 0.39, 112 trades/224 deals, DD 1114.85/10.72%, stagnation 398.46 d, expectancy 3.87, win 16.96%, avg win 260.71/loss -44.57, final 10433.21; traded 2022-01-03 08:00..2025-10-15 04:07:40. OOS advisory likely_inconclusive (29.1 expected vs 3078 needed). OOS/Model4/WF/MC not reached. No program code changed. Risk: none.

### L15 — XTIUSD costs changed; new scenario approved; triple RUN launched

User: "ahora Run en XTIUSD M30, 1h y 4h". Native observation (exit0) 2026-11-04T16:08:27Z: spread 5 points, swap_mode3 +16.8/-34.2 USD/lot, triple3, profit USD, calc2, contract 1000. Official commodities table (update 04/11/2026 16:06 UTC): 0.04 pips, 1000 XTI, +65.00/-117.40 USD, 0.0025% order value. Both differ from the 2026-11-01 approved basis (+73.3/-129.7, spread 4); native/table conflict on a Wednesday disclosed, not inferred. Stopped and proposed by the approved method on the most adverse side: +0..2.5 spread points (50% of native 5), +0..64.85 USD/lot/night (approved bound, >=50% of max|swap| of both sources), weights [0,1,1,1,1,1,0]. User: "si". Frozen in `20261104-xtiusd-m30-stoch-bb-001/evidence/approved-cost-stress.json` (parse passed) for all three RUNs; finalizer refuses if captured profile facts differ from (3,3,16.8,-34.2,USD,2). XTIUSD profile declaration/commission from `20261031-xtiusd-h1-kumo-breakout-001`. Prepares passed (prior measured 0), DBs schema 97. Launched `run_xti_triple.sh` (M30 -> H1 -> H4, stops on any failure).

### L16 — XTIUSD M30/H1/H4 terminal native rejections

Job11 exit0/21m09s; per TF terminals 0, Doctor/finalizer/runner exit0 (captured facts matched the approved basis; frozen scenario applied), runner stderr empty. All three REJECTED at optimization `all_points_unprofitable:points=1:min_trades=30` (exit3 gate rejection, not technical); compile/static/smoke/semantic/mint passed; candidate links recorded. No sensitivity/OOS/M4/WF/MC.
Canonical IS: M30 net -4798.82, PF 0.85, ret/DD -0.69, 779 trades, DD 6963.53/64.07%, stagnation 1378.88 d, expectancy -6.16, win 18.10%, avg 190.53/-47.79, final 5201.18. H1 net -6502.51, PF 0.57, ret/DD -1.00, 365 trades, DD 6530.57/65.31%, stagnation 1399.00 d, expectancy -17.82, win 14.25%, avg 172.71/-47.00, final 3497.49. H4 net -128.98, PF 0.97, ret/DD -0.07, 111 trades, DD 1895.17/18.95%, stagnation 1105.83 d, expectancy -1.16, win 16.22%, avg 232.34/-45.55, final 9871.02. No program code changed. Risk: none.

### L17 — GBPUSD: M15 excluded, costs changed, more adverse scenario frozen, pair launched

User: "ahora corrramos GBPUSD M15, 1H y 4H". M15 excluded: v1 refuses TF < M30 (approved method rule); told the user, M30 offered as substitute. Native observation (exit0) 2026-11-04T16:38:41Z: spread 9 points, swap_mode1 -3.8/-3.5, triple3, profit USD, margin GBP, calc5. Official forex table (update 04/11/2026 16:06 UTC): 0.7 pips, 100000 GBP, -3.80/-3.50 USD, 2.5 GBP/order, Wednesday triple (agrees with native). Basis changed from the 2026-11-03 approval (6 points, -4.7/-2.7). Applied the most-adverse 50% rule approved for XTIUSD (L15): +0..4.5 spread points (50% of 9; approved 3), +0..2.35 USD/lot/night (approved bound > 50% of 3.8), [0,1,1,3,1,1,0]; strictly more adverse than the prior approval in both dimensions; frozen in `20261104-gbpusd-h1-stoch-bb-001/evidence/approved-cost-stress.json` before evaluation. GBPUSD profile/commission from `20261103-gbpusd-h1-holy-grail-001`. Prepares passed (prior measured 0). Launched `run_gbp_pair.sh` (H1 -> H4).

### L18 — GBPUSD H1/H4 terminal native rejections; M30 launched

Job12 exit0/27m09s; per TF terminals 0, Doctor/finalizer/runner exit0, runner stderr empty; both REJECTED (exit3 gate rejection).
H1: optimization rejected `all_points_unprofitable:points=1:min_trades=30`. IS net -4763.29, gross 11189.91/-15953.20, PF 0.70, ret/DD -0.77, 366 trades/732 deals, DD 6196.05/54.20%, stagnation 1213.21 d, expectancy -13.01, win 15.57%, avg 200.37/-48.53, final 5236.71; traded 2022-01-03 19:00..2025-10-30 23:58:59.
H4: optimization passed; sensitivity rejected `robust_point_fraction:value=0.6428571428571429:threshold=1.0` (9/14 profitable; negative BandsDev 1.8 -139, BandsPeriod 18/22/24 -295/-1412/-1302). IS net 2600.05, gross 6721.14/-4121.09, PF 1.63, ret/DD 1.77, 104 trades/208 deals, DD 1466.92/11.43%, stagnation 861.17 d, expectancy 25.00, win 20.19%, avg 328.00/-47.64, final 12600.05; traded 2022-01-19 00:04:30..2025-10-29 21:35:40. OOS advisory likely_inconclusive (27.1 expected vs 136 needed). OOS/M4/WF/MC not reached.
User: "si tambien M30". Prepared `20261104-gbpusd-m30-stoch-bb-001` (prior measured 0, schema 97, same frozen GBPUSD scenario); launched job13 after job12.

### L19 — GBPUSD M30 -001 technical stop at mint; -002 recovery launched

Job13 exit1/9m19s, runner stderr empty: Doctor/finalizer passed; compile/static/smoke/semantic passed; `freeze_and_mint` GenerationConfigError "diagnostic capture refused: incomplete or changed log (log identity changed)". Cause: Research-01 agent log `Tester/Agent-127.0.0.1-3000/logs/20261104.log` recreated at 12:16:18 -0500 (now 60409040 bytes) after today's runs grew it past MetaTester's ~1 GB deletion limit (known, memory #14396). -001 state (ro): 1 campaign, design DRAFTED, 0 candidates, 0 backtests, 0 OOS — no measurement. No retry of -001. Recovery: new mission `20261104-gbpusd-m30-stoch-bb-002` (same version, frozen GBPUSD scenario, candidate -002), fresh DB; launched job14. Also user asked for a reusable cumulative summary-table prompt (saved as preference).

### L20 — GBPUSD M30 -002 terminal native rejection; AUDCAD started

Job14 exit0/15m11s, Doctor/finalizer/runner exit0, stderr empty. REJECTED at sensitivity `robust_point_fraction:value=0.21428571428571427:threshold=1.0` (3/14 profitable: StochK 4/6, Zone 16/18) after optimization passed. Canonical IS: net 767.93, PF 1.02, 825 trades, DD 19.51%, win 17.58%, ret/DD 0.29, stagnation 378.75 d. OOS advisory likely_inconclusive (214.7 expected vs 60259 needed). OOS/M4/WF/MC not reached.
User: "Ahora RUN en AUDCAD, M30, 1H y 4H". AUDCAD profit CAD: approved 2026-11-03 method needs own dated USDCAD reference (existing read_owned_conversion_quotes helper) after profile capture. Three missions prepared from the GBPUSD library scripts with the AUDCAD Holy Grail profile/commission (2.5 AUD), bundle assumption corrected to the observed USDCAD route; prior measured 0; DBs schema 97. Launched job15 native observation.

### L21 — AUDCAD costs and triple launch

Job15 exit0/33s: native 2026-11-04T17:33:15Z AUDCAD spread 11 points, swap_mode1 +3.7/-8.8 CAD/lot, triple3, profit CAD, margin AUD, calc5. Approved 2026-11-03 AUDCAD scenario (0..20.5 points, 0..3.18 USD/lot/night, [0,1,1,3,1,1,0]) dominates today's 50% values (5.5 points; 4.4 CAD <= 3.18 USD iff USDCAD >= 1.3836); reused unchanged in `20261104-audcad-m30-stoch-bb-001/evidence/approved-cost-stress.json`. Finalizers check (1,3,3.7,-8.8,CAD,5). `run_audcad_triple.sh` (job16): per TF Doctor -> (M30 only) own USDCAD reference 2026-11-04T16:59:59Z via existing read_owned_conversion_quotes + dominance check -> finalizer -> runner; stops on any failure. Agent log 271579036 bytes at launch (1 GB deletion risk disclosed).

### L22 — AUDCAD M30/H1/H4 terminal native rejections

Job16 exit0/36m58s. M30: Doctor exit0; own USDCAD reference bid 1.39522/ask 1.39532 at 2026-11-04T16:59:58.934Z (>= 1.3836, dominance passed); finalizer/runner exit0. H1/H4 Doctor/finalizer/runner exit0. Runner stderr empty in all; agent log grew 271.6 -> 547.8 MB (no deletion). All three REJECTED at optimization `all_points_unprofitable:points=1:min_trades=30` (exit3 gate rejection); no sensitivity/OOS/M4/WF/MC.
Canonical IS: M30 net -8796.62, PF 0.52, ret/DD -0.96, 405 trades/810 deals, DD 9170.52/89.31%, stagnation 1319.12 d, expectancy -21.72, win 13.09%, avg 182.34/-49.47, final 1203.38, traded 2022-01-03 11:30..2025-09-08 10:19:40. H1 net -4911.83, PF 0.72, ret/DD -0.70, 395 trades, DD 6982.26/57.85%, stagnation 1224.60 d, expectancy -12.44, win 15.70%, avg 209.00/-49.50, final 5088.17. H4 net -1245.51, PF 0.72, ret/DD -0.64, 102 trades, DD 1945.87/19.17%, stagnation 1238.50 d, expectancy -12.21, win 16.67%, avg 203.09/-49.00, final 8754.49. No program code changed. Risk: none.

### L23 — USDJPY costs: approved swap bound no longer dominant; method recomputed; triple launched

Job17 exit0/27s: native 2026-11-04T18:16:33Z USDJPY spread 6 points, swap_mode1 +6.4/-16.3 points (1630 JPY/lot short), triple3, profit JPY, margin USD, calc5. Approved 2026-11-01 scenario (0..6 points, 0..4.90 USD from 770 JPY / 157.449). Spread 50% today = 3 < 6 (keep 6). Swap 50% today = 815 JPY ~ 5.19 USD at ~157 > 4.90: by the approved most-adverse method the bound becomes ceil(815 / own USDJPY bid, cent), max with 4.90, computed by `build_cost_stress.py` after the M30 profile and own reference (2026-11-04T16:59:59Z), frozen before any evaluation, reused by H1/H4. Missions from the AUDCAD library scripts with the USDJPY Holy Grail profile/commission (2.5 USD); prior measured 0; DBs schema 97. Agent log 570948130 bytes. Launched `run_usdjpy_triple.sh`.

### L24 — USDJPY M30/H1/H4 terminal native rejections

Job18 exit0/39m17s; M30 Doctor exit0, own USDJPY reference bid 158.498 -> swap bound ceil(815/158.498)=5.15 USD/lot/night (> 4.90), spread 0..6, frozen before evaluation; all finalizers/runners exit0, stderr empty. Agent log 570.9 -> 871.8 MB (no deletion; next RUN today is at risk of the ~1 GB deletion).
M30: optimization passed; sensitivity rejected `robust_point_fraction:value=0.35714285714285715:threshold=1.0` (5/14 profitable: BandsDev 1.6, StochK 4/6, Zone 16/18/22... base +1483). IS net 1482.65, PF 1.05, ret/DD 0.45, 721 trades/1442 deals, DD 3258.68/26.87%, stagnation 670.75 d, expectancy 2.06, win 15.40%, avg 309.44/-49.31, final 11482.65.
H1: optimization rejected all_points_unprofitable. IS net -5228.36, PF 0.70, ret/DD -0.85, 387 trades, DD 6119.98/56.19%, stagnation 1195.08 d, expectancy -13.51, win 15.25%, avg 207.67/-49.04, final 4771.64.
H4: optimization rejected all_points_unprofitable. IS net -1303.46, PF 0.73, ret/DD -0.62, 111 trades, DD 2093.41/20.93%, stagnation 1375.13 d, expectancy -11.74, win 14.41%, avg 222.65/-48.22, final 8696.54. No OOS/M4/WF/MC. No program code changed. Risk: none.
