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
- T3 [S4,S7] Native profile capture + cost freeze for H1 — parent.
- T4 [S1,S3,S5,S7] H1 unattended RUN + closure + publication once — parent.
- T5 [S1,S5,S7] M15 library RUN of the exact published version + closure — parent.
- T6 [S8] Cumulative table + final report — parent.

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
