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
- T8 [L11] Rev2 authored USDJPY H4 RUN + closure + cumulative table — done (L13).
- T9 [L14] Rev2 USDJPY H1 library RUN + closure + cumulative table — done (L15).
- T10 [L16] Rev3 authored USDJPY H4 RUN + publication + USDJPY H1 library RUN + closures — done (L18).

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
- L11 (user, 2026-11-19): "quiero intentar mejorar la estrategia segun los resultados anteriores, crear la V2 y RUN en
  OOS en USDJPY 4h". Parent disclosed that the same OOS window is no longer clean for a revision derived after it.
  User chose "Aprobada tal cual" for rev2 and "La misma, marcada como vista (Recomendado)" for the window.
  Approved rev2 (from IS evidence of the 11 rev1 RUNs only): entry also requires senior main on the trade side of its
  signal; SMA exit only when the close is beyond SMA by exit_buffer_atr x ATR14 (default 0.25, grid {0,0.25,0.50});
  SL = sl_atr x ATR14 (default 2.0, grid {1.5,2.0,2.5}); near_band_atr fixed 0.10; rest unchanged. Any approval is a
  hypothesis requiring demo on post-2026-08-30 data, not proven edge.
- L12 (parent, 2026-11-19): mission 20261119-usdjpy-h4-double-macd-v2-001, authored_revision of v-2475b64f...
  (manifest be3337cf...); source sha256 6f7f8e12232dd8dfed3c482c901ac3854473124133ea7a17674911a7aeaafa1c, magic
  2026111903; strict static clean; grid 9 points validated (axis bounds 1.4..2.6 / 0..0.6); complexity 43.0.
  Sensitivity: percent OAT 20% on both; exit_buffer_atr zero_anchor_span 0.05 added because a zero baseline otherwise
  collapses that axis (verified offline: base 0 -> {0, 0.05}, bases 0.25/0.5 unchanged). Prep + runner launched (job-6).
- L13 (parent, 2026-11-19): job-6 exit 0. Profile captured 11:31:34Z, spread 6, swaps +8.9/-22.1, frozen stress 8 points /
  10.43 USD lot-night. Compile/static/smoke/semantic (5 VERIFIED, 5969 records)/mint/IS passed; optimization passed
  (selected sl_atr 1.5, exit_buffer_atr 0.0); sensitivity passed; REJECTED walk-forward: max_fold_profit_share 0.8309 >
  0.65. IS default (sl_atr 2.0, buffer 0.25): net +1043.65, PF 1.28, 138 trades, DD 827.84 USD 7.02%, return/DD 1.26,
  stagnation 629.3 d, expectancy 7.56, win 28.99%, avg win 117.83 / loss -36.56, final 11043.65. No Model4/OOS spent.
  Publication: first attempt refused PublicationContractError (authored revision group metadata conflicts: the
  strategy_description is group metadata and must equal the parent's); no library write; evidence kept as *.attempt1.*.
  Retry with the parent's group description: v-b8808e2b0a0c8990d330661d4e6c4999, manifest
  7c6827b65d3b9e95619f1c8c757a0ca5290696a6d2f1d5a2d44d54508aa3d2b7, qualified after one granted Model1 smoke; primary
  catalogue entry "Double MACD + SMA60" lists v-2475b64f (rev1) and v-b8808e2b (rev2) together. T8 done.
- L14 (user, 2026-11-19): asked whether to change logic further or test V2 on 1H then try a V3 for 1h/4h. Parent
  recommended no result-driven V3 (12 RUNs on the same data; profits concentrate in one fold, consistent with the
  2022-2024 USDJPY trend). User chose "Correr la V2 en USDJPY H1 (Recomendado)"; if it fails, close the family.
  Library RUN of exact v-b8808e2b on USDJPY H1, same windows (OOS marked seen), limits and cost method; factory
  20261119-usdjpy-h4-double-macd-v2-001/preparation/prepare_multi_asset_runs.py; target
  20261119-usdjpy-h1-double-macd-v2-001 (job-7).
- L15 (parent, 2026-11-19): job-7 exit 0 after 3h10m. Profile 12:07:44Z, spread 6, swaps +8.9/-22.1, stress 8 / 10.43.
  Linked v-b8808e2b. IS default (sl_atr 2.0, buffer 0.25): +4945.06, PF 1.35, 537 trades, DD 855.12 USD 6.30%,
  return/DD 5.78, stagnation 326.3 d, expectancy 9.21, win 35.75%, avg win 99.92 / loss -39.46. Selected sl_atr 2.0,
  exit_buffer_atr 0.0; walk-forward, sensitivity, Monte Carlo passed; Model4 revalidation PASS; final OOS Model4:
  CANDIDATE_POSITIVE_INCONCLUSIVE (oos:positive-inconclusive): +938.95, PF 1.26, 120 trades, DD 1112.21 USD 10.30%,
  return/DD 0.84, stagnation 143.3 d, win 29.17% vs breakeven 24.59%, 95% CI 21.03-37.30% includes breakeven; about 379
  trades needed. Not approval, no package/export. OOS window was already seen by rev1 (L11). T9 done.
- L16 (user, 2026-11-19): "elabora V3 segun lo aprendido en los Run anteriores y luego Run 1h y 4H USDJPY". Parent
  repeated the overfitting caveat (third revision on the same data). User: "Aprobada tal cual" for rev3: rev2 without
  exit_buffer_atr (both rev2 runs selected 0) - SMA exit as rev1; new SMA(60) slope filter (long only if SMA[1] >
  SMA[1+slope_bars], short mirror; default 5; grid {3,5,7}); sl_atr grid {1.5,2.0,2.5}; senior-signal filter and the
  rest unchanged. H4 authored (authored_revision of v-b8808e2b), publish once, then H1 exact-version library RUN; same
  windows (OOS seen by rev1/rev2), limits, MC and cost method.
- L17 (parent, 2026-11-19): mission 20261119-usdjpy-h4-double-macd-v3-001, source sha256
  086ba3d8574e45420a68504b2672ce2ec91b235fe1c46876c7f35ea337210fc7, magic 2026111904, complexity 47.0; strict static
  clean; deps resolve H4/H1; grid 9 points; sensitivity plans N=9 for corner/centre bases; publication metadata
  validated. Chain preparation/run_v3_chain.sh launched (job-8); H1 target 20261119-usdjpy-h1-double-macd-v3-001.
- L18 (parent, 2026-11-19): job-8 exit 0 after 4h03m, runner stderr empty. Profiles 16:07Z (H4, spread 7) and 16:40Z (H1,
  spread 8), swaps +6.6/-16.4, stress 8 / 10.43. H4: selected sl_atr 2.0 slope_bars 3; sensitivity passed; REJECTED
  walk-forward max_fold_profit_share 0.7227 > 0.65; IS default +1018.21 PF1.29 132tr DD773.85 6.59% win29.55%. Published
  once and qualified: v-1d242acf40d7d389015fcabb95cd233b, manifest
  c91ca330a7d44b0c076a4fa4666115357e4668c5b4b1722682589a4591bc51e0. H1 library RUN linked; selected sl_atr 2.0 slope 3;
  WF/sensitivity/MC passed, Model4 revalidation PASS, final OOS CANDIDATE_POSITIVE_INCONCLUSIVE: +1068.41 PF1.32 111tr
  DD987.44 9.12% win32.43% vs breakeven 26.69%, CI 23.72-41.14%, ~256 trades needed. IS default +5536.95 PF1.42 522tr
  DD747.82 5.45% return/DD 7.40. No package/export. T10 done.
- L19 (user, 2026-11-19): "con version te quedas par USDJPY, v1 v2 o v3?". Parent: V3 on H1 (v-1d242acf), none on H4;
  best IS/OOS PF and fewest trades needed (~256), with the caveat that picking among versions by OOS is further
  selection on seen data and none is approved; only post-2026-08-30 demo can confirm. User: "comir push y merge";
  committed on main and pushed (no separate branch, no merge needed).
