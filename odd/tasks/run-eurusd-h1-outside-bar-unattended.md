# Outside Bar EMA9 — unattended EURUSD H1 RUN
Operational preparation and native evaluation only; no program changes, publication or trading.
Evidence: isolated mission `backend/var/missions/20261103-eurusd-h1-outside-bar-001`; no development commits planned.

## Specs

- S1: "en este RUN del pipeline/programa completo, el objetivo es verificar si todo fluje bien, que no tengamos errores y el objetivo es que la estrategia consiga atravesar el flujo entero hasta llegar a aprobado para demo o rechazado para demo...."
- S2: "Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-10-10"; "TimeFrame:  1 hora"; "Activo: EURUSD"; "Riesgo: maximo de perdida aceptada 50$ por operacion (puede ser 50$ + comisiones+fees+swap..)"
- S3: "Todo el flujo/pipeline, correlo de manera desantendida/automatica. Solo cuando el riesgo es grande pues te detienes a preguntar..."; "Toda EA debe ser creada de una manera general para que puede ser utilizada en cualquier RUN, en cualquier rango de tiempo. Es decir no debe estar atada a ningun Activo o timeframe o rango de tiempo de evaluacion."
- S4: "Caída máxima aceptable: 25%"; "Beneficio mínimo del escenario pesimista: El beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)"; "Límite de ruina:  75% del capital inicial, 5% de las simulaciones."
- S5: "Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados."
- S6: "si aprobado" — approval of `outside-bar-ema9-portable` revision 1 (L2), including Research-01 / Darwinex-Demo / USD 10,000 context.

## Tasks

- T1 [S2,S3,S6] inline, done (L3-L4): external-target grant, prior-attempt check, native EURUSD facts and official cost sources; commit: n/a (operations).
- T2 [S2-S5] inline, done (L5-L6): profile capture, cost proposal approval, pipeline/bundle freeze; commit: n/a.
- T3 [S3,S6] inline, done (L4): author generic EA, offline static/portability checks; commit: n/a.
- T4 [S1-S5] inline, done (L7): single shared-runner launch and canonical closure (IS/OOS, stages, reports); commit: n/a.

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

Estrategia en lenguaje natural/o referencia a EA de la biblioteca (http://localhost:5183/strategies): The Outside Bar trading method: Indicators: EMA (9; close).

Special conditions: major currency pairs; the timeframe is M15; the body and shadows of the key candle do not touch the moving average line. We do not trade on the flat; a clear trend is required with an average line slope of more than 30⁰.

BUY: the key candle closes above the previous High price; the distance from the EMA line to the High price is at least 5-8 points. The entrance is at the next bar.

SELL: the key candle closes below the previous Low price; the distance from the EMA line to the Low price is at least 5-8 points. The entrance is at the next bar.

Exit: candlestick reversal pattern.

### L2 — interpretation approval

Presented `outside-bar-ema9-portable` revision 1 before any MQL5 (library has no Outside Bar EA; memory has no prior attempt):
- RUN EURUSD H1 (overrides M15), exact IS/OOS; EA chart-relative (`_Symbol`/`PERIOD_CURRENT`), pip from symbol digits, no date filters.
- EMA(9, close). Key candle = last closed bar [1], outside bar: High[1] > High[2] and Low[1] < Low[2].
- BUY: Close[1] > High[2]; Low[1] > EMA[1]; High[1] − EMA[1] >= 5 pips (param, 5–8); EMA rising with slope > 30°. SELL mirrored (Close[1] < Low[2]; High[1] < EMA[1]; EMA[1] − Low[1] >= 5 pips; falling > 30°). Market entry at next bar open.
- Agent-established: "points" = pips (5 pips = 50 points on EURUSD); angle = atan(ΔEMA per bar in pips) degrees (1 pip/bar = 45°, 30° ≈ 0.58 pip/bar); SL at key-candle opposite extreme; lot sized so SL loss = USD 50 (costs/gaps extra); no TP; max 1 position; both directions.
- Exit on closed bar, close at next open: long — bearish engulfing or bearish outside bar closing below previous Low; short mirrored. No same-bar reversal.
- No-trade: flat/< 30° EMA, candle touches EMA, distance below minimum, own position open.
- Account Research-01 / Darwinex-Demo, USD 10,000. Scope: EA authoring only; costs and native access separate.
- Hypothetical examples: buy (outside bar C 1.08580 > prior H 1.08500, L 8 pips above EMA, slope 1.2 pip/bar ≈ 50°); no-trade (Low touches EMA, or 0.3 pip/bar ≈ 17°); exit (bearish engulfing closes long).
User: "si aprobado". Conversational preparation-boundary approval only; not execution authority.

### L3 — exact external-target consent

User: "si" to access for this RUN only: `C:\MT5\Research-01` (native capture/compile/backtests), `C:\Users\Administrator\AppData\Roaming\MetaQuotes\Terminal\Common` (native checks), `C:\Users\Administrator\AppData\Local\RTB-MT5\professional-evidence-authority-v1.json` (program signing, no disclosure). No demo/live trading or foreign-process control; costs approved separately.

### L4 — native facts, official source, declarations, profile capture launched

Job1 (adapted GBPUSD observer, symbol-only) exit0/26s, stderr empty, 0 orders/deals: 2026-11-03T23:46:47Z Darwinex-Demo/USD hedging/build6230/lev200; EURUSD point0.00001, digits5, contract100000, spread6points, calc5, profit USD, margin EUR, swap_mode1 -7.9/+0.8, triple weekday3, volume0.01..100 step0.01; origin calendar Mon..Sun [1,1,3,1,1,0,0]. `evidence/native-cost-observation.json`.
Official table (shared MCP browser busy with a peer session; used isolated headless Chromium from frontend/node_modules/playwright): update 03/11/2026 17:36 UTC, EURUSD 0.7 pips, 100000 EUR, pip 10 USD, swaps -7.90/+0.80 USD, 2.5 EUR/order, 17:00 NY daily, Wednesday triple. `evidence/official-cost-sources-20261103.json`.
Authored generic `strategy.mq5` (rev1 approved rules; EMA handle PERIOD_CURRENT, pip from _Digits/_Point, side via read-only Trade_ReadOwnStopAt). `preparation/build_declarations.py`: registration validation + static check passed (0 findings); prior attempts (root research.db mode=ro) fingerprint 29dadf15..., measured_count 0. Pipeline from current GBPUSD template (distribution-v1 criterion), cost_stress removed, seed 20261103, OAT 20% on EMA period/distance/slope (numeric_type "real" required, first run refused "double"; draft regenerated before any use). Complexity 76. Offline portability: timeframe_portable=true, H1/H4/M15 resolve 2 probes each (`evidence/offline-portability.json`, source-only).
Isolated DB via rtb.api --init-db: schema 97, 0 campaigns, 0 profiles. 0 running research targets. Launched job2 Doctor profile-only capture.
Cost proposal `preparation/proposed-cost-stress.json` PROPOSED_NOT_APPROVED: +0..3 spread points (half native 6), +0..3.95 USD/lot/weighted night (half of 7.90), server 00:00 [0,1,1,3,1,1,0]; parse_cost_stress passed. Disclosure: table showed 0.7 pips at 17:36 UTC vs native 6 points at 23:46 UTC.

### L5 — cost scenario approved

User: "si aprobado" to EURUSD H1 extra spread 0..3 points and adverse swap 0..3.95 USD/lot/weighted night, server 00:00 [0,1,1,3,1,1,0], Wednesday triple; current-rate scenario, not historical calibration; disclosed 0.7-pip table snapshot vs native 6 points. Freeze waits for job2's stored profile.

### L6 — profile READY, mission frozen, single runner launch

Job2 Doctor profile-only exit0/5m53s, stderr empty; profile1 completed (ready=false only: no bound campaign); all seven windows covered with no missing ranges (IS 1418957/1418957, OOS 348041/348041 minutes). Finalizer: get_selectable with windows, USD/Darwinex-Demo/10000, swaps -7.9/+0.8, profit USD calc5, require_cost_compatible_profile and distribution-v1 criterion passed; approved cost_stress added; drafts normalized to date-first id. Stored profile `bb54aa74fe0ef5b2001cabdf519d3a1eb5930726ed4e453728c98260fa7d517b`, runtime `59b59e9f...efc4`, pipeline `676060d6...5457`, source `47a25b9b...1168`. Budget 32 M1/2 M4/1 OOS/1 drive/0 retries/46800 s, expiry 24h. Prelaunch: hashes match, 0 campaigns, 0 running targets; `evidence/runner-dispatch-issued.json`. Launched job3 shared runner (authored mode), candidate `20261103-eurusd-h1-outside-bar-candidate-001`. Awaiting completion; no polling/replay.

### L7 — terminal native economic rejection; RUN closed

Job3 exit0/3m16s, stderr empty. Mission REJECTED (native economic rejection); candidate `20261103-eurusd-h1-outside-bar-candidate-001` CANDIDATE_REJECTED; driver exit3 gate rejection, not technical. Compile/static/smoke (45 trades)/semantic (VERIFIED, 23875 records, 0 structural violations, 0 refuted)/mint passed. Reason `optimization:rejected:all_points_unprofitable:points=1:min_trades=30`.
Canonical IS (approval._window): net -981.67, gross 3561.09/-4542.76, PF 0.78, return/DD -0.50, 148 trades/296 deals, DD 1963.45/17.88%, stagnation 1234.87 d, expectancy -6.63, win 24.32%, avg win 100.67/loss -37.38, final 9018.33; traded 2022-01-06 22:00..2025-10-30 23:51:40 (broker time); currency USD source-evidenced in the IS report (short closure prints unavailable). 0 OOS/M4/WF/sensitivity/MC rows; budget 6 MODEL1 + 1 drive. Reports (smoke, in-sample, optimization, index) HTTP 200. Library reference indexed, publication pending. `evidence/final-closure.json`. No program code changed. Risk: none (no shared program code changed).
