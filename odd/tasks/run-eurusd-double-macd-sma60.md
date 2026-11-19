# Double MACD + SMA60: new EA and unattended EURUSD H1/M15 RUNs

New generic EA `double-macd-sma60` revision 1 (authored), EURUSD H1 full unattended pipeline, publication once,
then EURUSD M15 reusing the exact published version. Goal: search for EDGE.

## Specs

- S1. RUN parameters (user, verbatim): "Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-08-30";
  "TimeFrame:  M15, 1 hora"; "Activo: EURUSD"; "Riesgo: maximo de perdida aceptada 50$ por operacion (puede ser
  50$ + comisiones+fees+swap..)". "Si a continuacion, se detalla un activo, diferente, o timeframes diferentes o
  riesgo diferente, pues lo vas a obviar y vas a utilizar lo detallado anteriormente." ("TF is D1; EUR/USD, GBP/USD,
  USD/JPY" is overridden.)
- S2. "Toda EA debe ser creada de una manera general para que puede ser utilizada en cualquier RUN, en cualquier
  rango de tiempo. Es decir no debe estar atada a ningun Activo o timeframe o rango de tiempo de evaluacion."
- S3. Monte Carlo (verbatim): "Caída máxima aceptable: 25%"; "Beneficio mínimo del escenario pesimista: El
  beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)"; "Límite de
  ruina:  75% del capital inicial, 5% de las simulaciones."
- S4. Costs (verbatim): "Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del
  RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios
  previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados."
- S5. Unattended: "Todo el flujo/pipeline, correlo de manera desantendida/automatica. Solo cuando el riesgo es grande
  pues te detienes a preguntar..." "No te confudas o bloquees por periodos de teimpo utilizados para OS ... no
  importa que utilicemos un rango de tiempo OOS que ya hayamos utilizado."
- S6. Approved interpretation (user: "Aprobado tal cual"), `double-macd-sma60` rev1, chart-relative (PERIOD_CURRENT),
  closed bars, close price:
  - Indicators: senior MACD(30,60,30), junior MACD(6,12,5), SMA(60, shift 0); "above zero" = MACD main line;
    ATR(14) for the near-zero band.
  - BUY when on bar 1: close > SMA; senior main > 0; junior main > 0 OR (junior main rising, main[1] > main[2], and
    main[1] >= -near_band_atr x ATR14; default 0.10). Only on a fresh signal (full condition false on bar 2, true
    on bar 1). Market entry at the next bar open.
  - SELL mirror (text "moves upwards" read as downwards, a typo): close < SMA; senior < 0; junior < 0 OR (falling and
    main[1] <= +near_band_atr x ATR14).
  - SL = sl_pips (default 60; grid {50,60,70}), 1 pip = 10 points on 3/5-digit quotes. Fixed cash risk USD 50 on SL
    distance (costs separate). No TP. One position max.
  - Exits: SMA exit when bar 1 closes on the wrong side of SMA(60) (close at next open). MACD exit long when senior
    main[1] < senior signal[1] AND junior main[1] < 0 (short mirror). Reverse only if a full fresh opposite entry
    signal holds on the same bar; otherwise only close. SL always active.
  - Examples: close 15 pips above SMA, senior +0.0004, junior -0.00003 -> -0.00001 rising, ATR 0.0010 -> BUY at next
    open, SL 60 pips. Same with senior -0.0001 -> no trade. Long open, bar closes below SMA -> close at next open.
- S7. Grid pin: sl_pips {50,60,70} x near_band_atr {0.05,0.10,0.15}. Capital USD 10,000, Darwinex-Demo. Desatendido,
  no screening, OOS spend pre-authorized, measured-family rerun pre-authorized. Fresh budgets per RUN: 32 Model1,
  2 Model4, 1 OOS, 1 drive, 0 retries, 24 h. Costs: fresh native observation + previously authorized incremental
  scenario (extra spread 0-3 points, extra swap 50% of observed magnitude). Commission baseline already in tester.
- S8. Closure per RUN plus ONE cumulative table for all RUNs of the same EA/version, computed from each mission DB:
  "| Activo | TF | Resultado | Etapa del rechazo | Profit IS (USD) | PF | Trades | DD máx | Win rate |"; new RUN
  marked ▶, pending "en curso"; if OOS reached add "Neto OOS", "PF OOS", "Trades"; 2-3 reading lines below,
  without choosing parameters from the table.

## Tasks

- T1 [S1-S7] Intent + plan approval — done (L2).
- T2 [S2,S6,S7] Author generic EA source + H1 mission preparation from the ema-stoch-seq template; static checks; prior attempts — done (L3).
- T3 [S4,S7] Native profile capture + cost freeze for H1 — done (L4).
- T4 [S1,S3,S5,S7] H1 unattended RUN + closure + publication once — done (L5, L6).
- T5 [S1,S5,S7] M15 library RUN of the exact published version + closure — done (L7).
- T6 [S8] Cumulative table + final report — done (L7).
- T7 [S1-S8, L8] Nine H1/H4 library RUNs + closures + cumulative table — done (L9).

## Log

- L1 (user, original request, 2026-11-18): "Hola, vamos a lanzar el pipeline/campana/ flujo completo, para la
  estrategia en lenguaje natural/codigo que te voy a compartir mas adelante... El objetivo del RUN es buscar EDGE.
  Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-08-30 TimeFrame:  M15, 1 hora Activo: EURUSD Riesgo:
  maximo de perdida aceptada 50$ por operacion (puede ser 50$ + comisiones+fees+swap..) [...] Estrategia [...]:
  Double MACD Indicators: MACD (30; 60; 30; close) (senior); MACD (6; 12; 5; close) (junior); SMA (60; 0; close).
  BUY: the price is above SMA; senior MACD is above the zero line; junior MACD is above zero or moves from bottom to
  top near the balance line. SELL: the market is below SMA; senior MACD is below zero; junior MACD is below zero or
  moves upwards in the area of the balance line. Special conditions: TF is D1; EUR/USD, GBP/USD, USD/JPY are
  traded. The entrance is at the next bar after all conditions are met. Stop Loss is at least 50 to 70 points.
  Exit or reversal: close after the reversal of the senior MACD and confirmation on the histogram of the junior
  one. If the next candle closes above/below the SMA (60) against an open order, then the deal should be closed
  immediately." (Monte Carlo, costs and closure-table sections quoted in S3, S4, S8.)
- L2 (user, 2026-11-18): "Aprobado tal cual" to the S6 interpretation and S7 plan.
- L3 (parent, 2026-11-18): mission backend/var/missions/20261118-eurusd-h1-double-macd-001 from the ema-stoch-seq H1
  template; source sha256 6b326f4f5ec9a606b8dda3368b904f0459b4d675cfdf3d239fb55374c4ceea9d, strict static checks clean
  (require_dependency_declarations), dependency plan resolves H1/M15; complexity 42.0; publication metadata (10 inputs)
  validated offline. Native preparation launched (prepare_native.sh).
- L4 (parent, 2026-11-19): preparation exit 0; empty DB; prior attempts 0 registered / 0 measured; profile
  abd45edb8305... captured 2026-11-19T01:53:55Z, spread 2 points, swaps -7.9/+0.8 points; frozen stress 0..3 points /
  0..8.1 USD/lot/night (previously approved bound, unchanged method). Authorization expires 2026-11-20T01:53:58Z.
  Job-2 launched: H1 shared runner, then publish_then_m15.sh (publication once + M15 library RUN).
- L5 (parent, 2026-11-19): -001 runner exit 1 after compile/static/smoke/semantic/mint passed: drive_candidate refused
  AdmissionInvalidRequestError, grid value 0.10+0.05 = 0.15000000000000002 > declared near_band_atr max_value 0.15 (no
  clamping). Candidate stays GENERATED; 0 backtests, 0 jobs; no IS/Model4/OOS spent; publication refused before any
  library write (campaign/candidate state). Campaign robustness pin is write-once, so recovery is a new campaign:
  mission 20261118-eurusd-h1-double-macd-002 (fresh empty DB, same source bytes/design logic/grid values), axis bounds
  widened to 0.04..0.16; grid validated offline (9 points). -001 remains as retained evidence (possible authored
  draft in the catalogue, never published).
- L6 (parent, 2026-11-19): -002 prep exit 0 (fresh capture, same stress method). H1 RUN REJECTED at optimization
  (all_points_unprofitable, 9 points, min 30 trades); compile/static/smoke/semantic (5 VERIFIED, 23875 records)/mint/IS
  passed. IS default (sl 60, band 0.10): net -1871.94, PF 0.84, 1016 trades, DD 2325.02 USD 22.63%, return/DD -0.805,
  stagnation 1198.4 d, expectancy -1.84, win 25.79%, avg win 38.58 / loss -14.96, final 8128.06. No Model4/OOS spent.
  Published once and qualified: v-2475b64fe054383b85ebaceb71eb3a30, manifest
  be3337cf9d9cc56e05a749ff505ee4751eed85410d17d2ffc89d327d3a6eee8f. Chain exit 127: publish_then_m15.sh target path had
  been sed-renamed to m15-...-002 while the factory creates m15-...-001; stray session-created m15-002 dir (logs only)
  removed, script corrected, M15 prep+RUN relaunched on m15-...-001 (job-4).
- L7 (parent, 2026-11-19): M15 library RUN (profile captured 02:32:51Z, spread 3, swaps -7.9/+0.8, same stress 0..3 /
  8.1) linked exact version v-2475b64f...; semantic 5 VERIFIED, 95492 records; REJECTED at optimization
  (all_points_unprofitable, 9 points). IS default: net -3931.83, PF 0.83, 4189 trades, DD 4132.26 USD 40.71%, return/DD
  -0.951, stagnation 1364.6 d, expectancy -0.94, win 24.64%, avg win 19.45 / loss -6.97, final 6068.17. No Model4/OOS.
  Cumulative table computed read-only from both mission DBs. T5-T6 done.
- L8 (user, 2026-11-19): "run XAUUSD, XTIUSD, GBPUSD, USDJPY 1h y 1h   y EURUSD 4h"; clarified via choice: "H1 y H4
  (9 RUNs)". Parent: library RUNs of exact version v-2475b64fe054383b85ebaceb71eb3a30 on XAU/XTI/GBP/USDJPY H1+H4 and
  EURUSD H4, same IS/OOS/risk/MC/budgets, fresh per-asset Doctor capture and the approved per-asset cost method
  (bulldozer freeze_costs_asset); factory preparation/prepare_multi_asset_runs.py, chain preparation/run_assets.sh;
  targets 20261118-<asset>-<tf>-double-macd-001. Disclosed S2 limit: sl_pips uses 1 pip = 1 point on 2-digit quotes
  (XAUUSD/XTIUSD), so a 60-pip SL is 0.60 price units there.
- L9 (parent, 2026-11-19): job-5 exit 0 after 6h33m, no technical errors, all linked to v-2475b64f. Program rotated the
  1.0 GB agent day log before XAUUSD H1. Frozen stress (spread pts / swap USD lot-night): XAU 24/57.3 (native 47,
  -55.1/+30.4), XTI 3.5/64.85 (7, +21.3/-36.9), GBP 4.5/3.9 (7, -3.9/-3.4), JPY 8/10.43 (7, +8.9/-22.1), EURUSD H4 3/8.1
  (4, -7.9/+0.8). Outcomes: XAU H1, XTI H1, GBP H1, XTI H4, EUR H4 REJECTED optimization (all_points_unprofitable);
  USDJPY H1 REJECTED Monte Carlo (selected sl 50; WF+sensitivity passed; dd_p95 29.01% > 25%, P10 -3.53% < 1%; IS +3035.05
  PF1.19 933tr DD5.65%); GBPUSD H4 REJECTED sensitivity (selected sl50/band0.05; fraction 0.75<0.8, p25 -128.88<0);
  XAUUSD H4 INSUFFICIENT_EVIDENCE at Model1 robustness (InsufficientPointTradesError, sl_pips offset -1 point 25 < 30
  trades; candidate stays OPTIMIZED; IS +838.14 PF1.06 231tr DD42.70% win1.73%); USDJPY H4 selected sl70/band0.05, WF/
  sensitivity/MC passed, Model4 revalidation PASS, final OOS FAILED: OOS -375.65 PF0.73 53tr DD651.12 6.43% win22.64%
  (IS +2921.87 PF1.43 253tr DD7.95%). Cumulative 11-RUN table computed read-only from each mission DB. T7 done.
- L10 (user, 2026-11-19): "algun cambio modificacion para mejorar USDJPY H4 o damos por finalizado el tema? para commit
  push y merge". Parent recommendation: close. The USDJPY H4 OOS look is spent; tuning after seeing it would fit the
  holdout. Any further work must be a new pre-declared interpretation or an untouched period, not a result-driven
  tweak. Feature closed; record committed on main and pushed (no separate branch, so no merge needed).
