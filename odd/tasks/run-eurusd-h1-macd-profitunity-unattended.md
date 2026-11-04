# MACD Profitunity — unattended EURUSD H1 RUN
Operational preparation and native evaluation only; no program changes, publication or trading.
Evidence: isolated mission `backend/var/missions/20261103-eurusd-h1-macd-profitunity-001`; no development commits planned.

## Specs

- S1: "en este RUN del pipeline/programa completo, el objetivo es verificar si todo fluje bien, que no tengamos errores y el objetivo es que la estrategia consiga atravesar el flujo entero hasta llegar a aprobado para demo o rechazado para demo...."
- S2: "Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-10-10"; "TimeFrame:  1 hora"; "Activo: EURUSD"; "Riesgo: maximo de perdida aceptada 50$ por operacion (puede ser 50$ + comisiones+fees+swap..)"
- S3: "Todo el flujo/pipeline, correlo de manera desantendida/automatica. Solo cuando el riesgo es grande pues te detienes a preguntar..."; "Toda EA debe ser creada de una manera general para que puede ser utilizada en cualquier RUN, en cualquier rango de tiempo. Es decir no debe estar atada a ningun Activo o timeframe o rango de tiempo de evaluacion."
- S4: "Caída máxima aceptable: 25%"; "Beneficio mínimo del escenario pesimista: El beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)"; "Límite de ruina:  75% del capital inicial, 5% de las simulaciones."
- S5: "Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados."
- S6: "xsi autorizo" — approval of `macd-profitunity-portable` revision 1 (L2) together with the cost scenario and the three external targets.

## Tasks

- T1 [S2,S3,S5,S6] inline, done (L3-L4): mission setup, native EURUSD facts re-check vs approved cost scenario, prior-attempt check; commit: n/a (operations).
- T2 [S3,S6] inline, done (L4): author generic EA, offline static/portability checks; commit: n/a.
- T3 [S2-S5] inline, done (L5): profile capture, pipeline/bundle freeze, prelaunch checks; commit: n/a.
- T4 [S1-S5] inline, done (L5-L6): single shared-runner launch and canonical closure (IS/OOS, stages, reports); commit: n/a.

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

Estrategia en lenguaje natural/o referencia a EA de la biblioteca (http://localhost:5183/strategies):
 The MACD Profitunity: Indicators: MACD (34; 89; 9), Awesome Oscillator and Fractals with default parameters.

Special conditions: the timeframe is not lower than H1.

BUY: fractal down; the MACD histogram is above the signal and center lines; a reversal to the green zone is on the AO histogram.

SELL: fractal up; the MACD histogram is below the signal and center lines; a reversal to the red zone is on the AO histogram.

Exit or reversal: reverse fractal or when the reversal signal appears on the AO and MACD indicators.

### L2 — interpretation, cost scenario and access approval

Library has no Profitunity/MACD-AO-Fractals EA; memory has no prior attempt. Presented `macd-profitunity-portable` revision 1 before any MQL5:
- RUN EURUSD H1, exact IS/OOS; EA chart-relative (`_Symbol`/`PERIOD_CURRENT`), pip from `_Digits`, no date filters; OnInit refuses when PeriodSeconds() < 3600 (timeframe not lower than H1).
- MACD(34,89,9, close), AO default, Fractals default (5-bar); closed bars only. "MACD histogram" = iMACD main (buffer 0); signal = buffer 1.
- AO green reversal: AO[1] > AO[2] and AO[2] <= AO[3]; red reversal mirrored.
- "Fractal down" = confirmed lower fractal within the last 5 bars (parameter), more recent than any upper fractal; "fractal up" mirrored.
- BUY on closed bar [1]: recent lower fractal; MACD main > signal and > 0; AO turns green on [1]; market entry at next bar open. SELL mirrored (upper fractal, MACD < signal and < 0, AO turns red).
- Exit/reversal: long closes on a newly confirmed upper fractal, or when AO turns red AND MACD main < signal; if the full opposite entry holds on the same bar, reverse. Shorts mirrored.
- Agent-established: SL at the signal fractal extreme; lot sized so SL loss = USD 50 (commission/swap/gaps extra); no TP; max 1 position; both directions; skip if SL closer than broker stop level.
- No-trade: MACD on wrong side of signal or zero, no AO reversal, stale fractal or newer opposite fractal, own position open without exit signal.
- Hypothetical examples: buy (lower fractal 3 bars ago, MACD +0.00042 > signal +0.00030, AO -0.00011 -> -0.00006); no-trade (same AO but MACD -0.00010); exit (long open, upper fractal confirmed -> close at next open).
- Pipeline as today's EURUSD H1 RUNs; axes MACD fast/slow and fractal lookback; OAT ±20%; MC policy DD 25%, P10 >= 1%, ruin 75%/5%.
- Costs: same scenario approved today for EURUSD H1 (extra spread 0..3 points; adverse swap 0..3.95 USD/lot/weighted night; server 00:00 cutoff; Wednesday triple), re-verified by a native observation in this RUN before freeze; stop and report if facts differ.
- Access for this RUN only: `C:\MT5\Research-01`, `C:\Users\Administrator\AppData\Roaming\MetaQuotes\Terminal\Common`, `C:\Users\Administrator\AppData\Local\RTB-MT5\professional-evidence-authority-v1.json` (signing, no disclosure). No demo/live trading.
User: "xsi autorizo" (read as "si autorizo"; leading "x" a typo). Conversational preparation-boundary approval only.

### L3 — delegation blocked, preparation moved inline

Worker mw1khvom-1-3fb2 returned blocked without changes: native observation and Doctor capture write to the authorized external targets, outside its allowed surface. Parent continues inline.

### L4 — native facts, EA, checks, profile capture launched

Native observer (template script, only calendar utility filename changed) exit0/26s, stderr empty, 0 orders/deals: 2026-11-04T03:40:10Z Darwinex-Demo/USD hedging/build6230/lev200; EURUSD point0.00001, digits5, contract100000, spread6points, stops level0, calc5, profit USD, margin EUR, swap_mode1 -7.9/+0.8, triple weekday3; calendar Mon..Sun [1,1,3,1,1,0,0]. All facts the approved cost_stress depends on are unchanged from the earlier 2026-11-03 observation. Official source record copied from the outside-bar mission. Proposal `preparation/proposed-cost-stress.json` re-issued with this RUN's observation (same bounds).
Decision: optimization axes stay empty (frozen MACD 34/89/9, lookback 5), matching the user's "default parameters" and current templates; L2's MACD fast/slow/lookback axes are covered by percentage OAT ±20% only. Stricter than L2, disclosed.
Decision: fractals are computed from closed bars with the exact terminal `Indicators/Examples/Fractals.mq5` rule (upper: high_s > high_{s-1}, high_{s-2} and >= high_{s+1}, high_{s+2}; confirmed from shift 3) instead of an iFractals handle, so the causal dependency observer never waits on EMPTY_VALUE buffers.
Authored generic `strategy.mq5` (MACD/AO handles PERIOD_CURRENT, five canonical RTB_DEPENDENCY probes, OnInit INIT_FAILED below H1). build_declarations: registration validation + static check passed (0 findings); prior attempts (root research.db mode=ro) fingerprint 209aa5a1..., measured_count 0; complexity 72; OAT ±20% on all four parameters. Offline portability: timeframe_portable=true, H1/H4/D1 resolve 5 probes each.
Isolated DB via rtb.api --init-db: schema 97, 0 campaigns, 0 profiles; no terminal running. Launched Doctor profile-only capture (background job-2).

### L5 — profile READY, mission frozen, single runner launch

Doctor profile-only exit0/5m37s, stderr empty; profile1 completed (ready=false only: no bound campaign); all seven windows covered, no missing ranges (IS 1418957/1418957, OOS 348041/348041 minutes). Finalizer passed get_selectable with windows, USD/Darwinex-Demo/10000, swaps -7.9/+0.8, profit USD calc5, require_cost_compatible_profile and distribution-v1 criterion; approved cost_stress added; drafts normalized to date-first id. Stored profile `6b4739c4...9c1d`, runtime `4c7bb86f...ca15`, pipeline `5fe7f9c2...3aaa`, source `92610d04...65ac`. Budget 32 M1/2 M4/1 OOS/1 drive/0 retries/46800 s, expiry 24h. Prelaunch: hashes match, 0 campaigns, no terminal running; `evidence/runner-dispatch-issued.json`. Launched shared runner (authored mode, background job-3), candidate `20261103-eurusd-h1-macd-profitunity-candidate-001`. Awaiting completion; no polling/replay.

### L6 — terminal native economic rejection; RUN closed

Job3 exit0/3m27s, stderr empty. Mission REJECTED (native economic rejection); candidate `20261103-eurusd-h1-macd-profitunity-candidate-001` CANDIDATE_REJECTED; driver exit3 gate rejection, not technical. Compile/static/smoke (130 trades)/semantic (VERIFIED, 23875 records)/mint passed. Reason `optimization:rejected:all_points_unprofitable:points=1:min_trades=30`.
Canonical IS (approval._window): net -2567.79, gross 5281.79/-7849.58, PF 0.67, return/DD -0.86, 507 trades/1014 deals, DD 2995.41/28.91%, stagnation 1267.08 d, expectancy -5.06, win 33.93%, avg win 31.46/loss -21.93, final 7432.21; traded 2022-01-04 14:00..2025-10-30 19:00 (broker time). 0 OOS/M4/WF/sensitivity/MC rows. Reports (smoke, in-sample, optimization, index) HTTP 200. Library reference indexed, publication pending. `evidence/final-closure.json`. No program code changed. Risk: none (no shared program code changed).

### L7 — publication requested

User: "publica la Ea". Publication script `tools/publish_v1.py` (adapted from the outside-bar v1b procedure that reached qualified): bind, register_strategy_version with metadata "The MACD Profitunity", supported_inputs equal to the frozen design bounds (fast 5..100, slow 10..300, signal 2..50, lookback 1..50), bounded post-mint grant (30 min), post-mint smoke, re-register, readback. Launched background job-4.

### L8 — published and qualified

Job4 exit0/16s, stderr retained. register_strategy_version published `strategy-20261103-eurusd-h1-macd-profitunity-001` version `v-a883af8f49dcf4af6278be46fd21baaf`, manifest `e1fe2132...5f72`; initially qualified=false (smoke stale after mint instrumentation). Grant `pmv-29ce3ea763564f8b92fe7e78e56b7203`; post-mint smoke passed (507 trades); re-register linked, qualified=true. GET /strategy-library?name=The MACD Profitunity lists the version qualified both from the durable authority (origin null) and the mission origin. Publication is library qualification only, not demo approval.
