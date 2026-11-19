# EMA 4/13/50 + Stochastic sequence: new EA and unattended EURUSD H1/M15 RUNs

New generic EA `ema4-13-50-stoch-sequence` revision 1 (authored), EURUSD H1 full unattended pipeline,
publication once, then EURUSD M15 reusing the exact published version. Goal: search for EDGE.

## Specs

- S1. RUN parameters (user, verbatim): "Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-08-30";
  "TimeFrame:  M15, 1 hora"; "Activo: EURUSD"; "Riesgo: maximo de perdida aceptada 50$ por operacion (puede ser
  50$ + comisiones+fees+swap..)". "Si a continuacion, se detalla un activo, diferente, o timeframes diferentes o
  riesgo diferente, pues lo vas a obviar y vas a utilizar lo detallado anteriormente." ("TF is not lower than H1"
  is overridden.)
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
- S6. Approved interpretation (user: "Aprobado tal cual"), `ema4-13-50-stoch-sequence` rev1, chart-relative
  (PERIOD_CURRENT), all on closed bars, close price:
  - Indicators: EMA(4), EMA(13), EMA(50), no shift; Stochastic(K=12, D=9, slowing=5, MODE_SMA, STO_CLOSECLOSE);
    "red line" = %K main, "dark-blue" = %D signal.
  - BUY: arm when EMA4 crosses above EMA50 (cancel when EMA4 crosses back below); trigger when, while armed, EMA13
    crosses above EMA50 on the arming bar or within seq_window=10 bars after it; Stochastic: %K below 20 on some
    bar of the last stoch_lookback=5 bars, %K now > 20, rising (%K[1] > %K[2]) and %K > %D. One trade per
    sequence; market entry at the next bar open.
  - SELL mirror (overbought 80, %K falling, %K < %D).
  - SL initial = the farther of sl_min_pips (default 40, range 30-50) and EMA50 of the signal bar; breakeven at
    +50 pips (SL to entry); then trail SL to EMA50 each new bar, tighten only. Fixed cash risk USD 50 on initial
    SL distance (costs separate). No TP. One position max. 1 pip = 10 points on 3/5-digit quotes.
  - Exit long: %K crosses below %D with %K > exit_level (default 70; grid {60,70,80}); exit short: %K crosses above %D with
    %K < 100 - exit_level (default 70 -> 30; grid 60/70/80 -> 40/30/20, user decision L3). Reverse only when the full opposite entry signal holds on the same bar;
    otherwise only close. SL always active.
  - Examples: EMA4 crosses EMA50 up at t, EMA13 at t+4, %K at t+4 = 27 (from 15, > %D) -> BUY at open t+5.
    EMA13 crosses at t+12 -> no trade. All true but %K < %D -> no trade. EMA4 crosses back down before the EMA13
    cross -> sequence cancelled.
- S7. Grid pin: sl_min_pips {30,40,50} x exit_level {60,70,80} (symmetric optimizer grid, L3). Capital USD 10,000, Darwinex-Demo. Desatendido, no
  screening, OOS spend pre-authorized, measured-family rerun pre-authorized. Fresh budgets per RUN: 32 Model1,
  2 Model4, 1 OOS, 1 drive, 0 retries, 24 h. Costs: fresh native observation + previously authorized incremental
  scenario (extra spread 0-3 points, extra swap 0-8.1 USD/lot/night) if native swaps remain -16.2/+2.0; otherwise
  the same 50% method recomputed and disclosed. Commission baseline already in tester.
- S8. Closure per RUN plus ONE cumulative table for all RUNs of the same EA/version, computed from each mission DB:
  "| Activo | TF | Resultado | Etapa del rechazo | Profit IS (USD) | PF | Trades | DD máx | Win rate |"; new RUN
  marked ▶, pending "en curso"; if OOS reached add "Neto OOS", "PF OOS", "Trades"; 2-3 reading lines below,
  without choosing parameters from the table.

## Tasks

- T1 [S1-S7] Intent + plan approval — done (L2, L3).
- T2 [S2,S6,S7] Author generic EA source + H1 mission preparation from csbb template; static checks; prior attempts — inline (worker returned no output 3 times).
- T3 [S4,S7] Native profile capture + cost freeze for H1 — done (L4).
- T4 [S1,S3,S5,S7] H1 unattended RUN + closure + publication once — done (L4, L5).
- T5 [S1,S5,S7] M15 library RUN of the exact published version + closure — done (L5).
- T6 [S8] Cumulative table + final report — done (L5).

## Log

- L1 (user, original request, 2026-11-18): "Hola, vamos a lanzar el pipeline/campana/ flujo completo, para la
  estrategia en lenguaje natural/codigo que te voy a compartir mas adelante... El objetivo del RUN es buscar EDGE.
  Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-08-30 TimeFrame:  M15, 1 hora Activo: EURUSD Riesgo:
  maximo de perdida aceptada 50$ por operacion (puede ser 50$ + comisiones+fees+swap..) [...] Estrategia [...]:
  EMA + Stochastic Indicators: EMA (4) (dark-blue), EMA (13) yellow, EMA (50) (blue), without offsets, at close
  prices; Stochastic (12; 9; 5; close/close) with the levels of 20, 40, 60, 80. BUY: ЕМА (4) crosses ЕМА (50) from
  bottom to top (1st signal); then EMA (13) breaks through EMA (50) from the bottom up (2nd signal); Stochastic goes
  up from the oversold zone, the red line is above the dark-blue. SELL: from top to bottom: first EMA (4) – EMA (50)
  (1st); then EMA (13) – EMA (50) (2nd); Stochastic goes down from the overbought zone, the red line is below the
  dark-blue. Special conditions: TF is not lower than H1; Stop Loss is not less than 30 to 50 points or
  higher/lower than EMA (50). After 50 points of profit, move Stop Loss to breakeven and start trailing along with
  the EMA (50). The entrance is at the next bar after all conditions are met. Exit or reversal: by a reverse
  Stochastic: for a purchase – above the level of 60 (80), for a sale – below the level of 40 (20)." (full text in
  conversation; Monte Carlo, costs and closure-table sections quoted in S3, S4, S8.)
- L2 (user, 2026-11-18): "Aprobado tal cual" to the S6 interpretation and S7 plan. Engram obs 15427.
- L3 (user, 2026-11-18): chose "Default 70, grilla {60,70,80} (recomendado)" after the parent reported the optimizer
  only builds symmetric grids around the default (60 +- 20 would include the invalid 40).
- L4 (parent, 2026-11-18): H1 preparation: empty DB; prior attempts 0 registered / 0 measured; Doctor profile
  60fb6f1f...dde3 captured 2026-11-18T19:52:23Z, spread 2 points, swaps -7.9/+0.8 points; frozen stress 0..3 points /
  0..8.1 USD/lot/night (previously approved bound, stricter than the 3.95 half-swap recomputation announced; disclosed).
  H1 RUN REJECTED at optimization (all_points_unprofitable, 9 points, min 30 trades); compile/static/smoke/semantic
  (5 VERIFIED, 23875 records)/mint/IS passed. IS default (sl 40, exit 70): net -350.62, PF 0.74, 81 trades, DD 536.03
  USD 5.30%, return/DD -0.654, stagnation 792.1 d, expectancy -4.33, win 46.91%, avg win 27.08 / loss -33.60,
  final 9649.38. No Model4/OOS spent.
- L5 (parent, 2026-11-18): Published once and qualified: v-d98bf8ea5b34460f79e03136aa413648, manifest
  2202336027f7f5793d9190564ee785f9f9f0f1ed326dcb4d5491ecd4c5b41edd. M15 library RUN (profile captured 20:18:56Z,
  spread 2, swaps -7.9/+0.8, same stress 0..3 / 8.1) linked exact version; semantic 5 VERIFIED, 95492 records;
  optimization passed (selected sl_min_pips 30, exit_level 70); REJECTED at sensitivity: profitable neighbour fraction
  0.0 < 0.8, median neighbour net -301.14 < 29.395, p25 -399.70 < 0. IS default: net -404.49, PF 0.88, 304 trades,
  DD 1140.04 USD 10.92%, return/DD -0.355, stagnation 1131.7 d, expectancy -1.33, win 56.25%, avg win 17.57 / loss
  -24.39, final 9595.51. No Model4/OOS spent. T4-T6 done.
- L6 (user, 2026-11-18): "run XAUSD, XTIUSD, GBPUSD y USDJPY M15" (XAUSD read as XAUUSD). Parent: library RUNs of exact
  version v-d98bf8ea5b34460f79e03136aa413648, same IS/OOS/risk/MC/budgets, fresh per-asset Doctor capture and the
  operator-approved per-asset incremental cost method (bulldozer/csbb freeze_costs_asset), sequential chain
  preparation/run_m15_assets.sh; targets 20261118-<asset>-m15-ema-stoch-seq-001. Disclosed: pip-based sl_min_pips/be_pips
  use 1 pip = 1 point on 2-digit quotes (gold), so distances are not scaled across assets (S2 portability limit).
- T7 [S1-S8, L6] Four-asset M15 library RUNs + closures + cumulative table — done (L7).
- L7 (parent, 2026-11-19): Four M15 library RUNs of v-d98bf8ea... finished, no technical errors, all linked, semantic
  5 VERIFIED each, no Model4/OOS spent. Frozen per-asset stress (spread pts / swap USD per lot-night): XAU 23/57.3
  (native spread 41, swaps -55.1/+30.4), XTI 2.5/64.85 (5, +21.3/-36.9, Mon-Fri x1), GBP 4.5/3.9 (7, -3.9/-3.4),
  JPY 8/10.43 (8, +8.9/-22.1). XAUUSD REJECTED optimization (IS -1153.87 PF0.73 328tr DD15.63% win7.62%);
  XTIUSD REJECTED sensitivity (selected sl50/exit80; fraction 0.25<0.8; IS -898.77 PF0.85 308tr DD11.93% win35.71%);
  GBPUSD REJECTED optimization (IS -1409.08 PF0.70 346tr DD15.46% win47.98%); USDJPY REJECTED walk-forward
  (selected sl50/exit80; sensitivity passed; max_fold_profit_share 0.6955 > 0.65; IS default +532.52 PF1.14 292tr
  DD612.20 5.99% win54.45%). T7 done.
- L8 (user, 2026-11-19): "USDJPY 30M, 1H". Parent: library RUNs of v-d98bf8ea... on USDJPY M30 and H1, same
  IS/OOS/risk/MC/budgets and per-asset cost method; factory preparation/prepare_usdjpy_runs.py, chain
  preparation/run_usdjpy_m30_h1.sh; targets 20261118-usdjpy-{m30,h1}-ema-stoch-seq-001.
- T8 [S1-S8, L8] USDJPY M30/H1 library RUNs + closures + cumulative table — done (L9).
- L9 (parent, 2026-11-19): USDJPY library RUNs finished, no technical errors, semantic 5 VERIFIED, no Model4/OOS.
  Frozen stress 8 points / 10.43 USD per lot-night (native spread 9 / 8, swaps +8.9/-22.1). M30 REJECTED sensitivity
  (selected sl50/exit80; fraction 0.5<0.8, median -48.39<85.82, p25 -130.01<0; IS default -184.91 PF0.92 146tr
  DD448.65 4.41% win43.84%). H1 REJECTED walk-forward (selected sl40/exit80; sensitivity passed;
  max_fold_profit_share 0.7137 > 0.65; IS default +591.14 PF1.42 90tr DD403.39 3.75% win44.44% return/DD 1.47
  stagnation 671.2 d). T8 done.
