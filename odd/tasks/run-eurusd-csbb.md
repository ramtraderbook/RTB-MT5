# CSBB (CCI + Stochastic + Bears + Bulls): new EA and unattended EURUSD H1/M15 RUNs

New generic EA `csbb-cci-stoch-bears-bulls` revision 1 (authored), EURUSD H1 full unattended pipeline,
publication once, then EURUSD M15 reusing the exact published version. Goal: search for EDGE.

## Specs

- S1. RUN parameters (user, verbatim): "Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-08-30";
  "TimeFrame:  M15, 1 hora"; "Activo: EURUSD"; "Riesgo: maximo de perdida aceptada 50$ por operacion (puede ser
  50$ + comisiones+fees+swap..)". Asset/TF/risk stated later in the strategy text are ignored ("TF for entry and
  control of the transaction is not lower than H1" is overridden).
- S2. "Toda EA debe ser creada de una manera general para que puede ser utilizada en cualquier RUN, en cualquier
  rango de tiempo. Es decir no debe estar atada a ningun Activo o timeframe o rango de tiempo de evaluacion."
- S3. Monte Carlo (verbatim): "Caída máxima aceptable: 25%"; "Beneficio mínimo del escenario pesimista: El
  beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)"; "Límite de
  ruina:  75% del capital inicial, 5% de las simulaciones."
- S4. Costs (verbatim): "Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del
  RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios
  previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados."
- S5. Unattended: "Todo el flujo/pipeline, correlo de manera desantendida/automatica. Solo cuando el riesgo es grande
  pues te detienes a preguntar..." OOS reuse allowed ("no importa que utilicemos un rango de tiempo OOS que ya
  hayamos utilizado").
- S6. Approved interpretation (user: "Aprobado"), `csbb-cci-stoch-bears-bulls` rev1, chart-relative (PERIOD_CURRENT):
  - Indicators on closed bar [1]: CCI(120, typical price), Stochastic(K10, D3, slowing 6), Bears Power(13), Bulls Power(13).
  - BUY: CCI > +100, Stoch main rising (main[1] > main[2]), main[1] < 80, main[1] > signal[1], Bulls[1] > 0;
    fresh signal only (true on [1], false on [2]); entry at the next bar open.
  - SELL (mirror): CCI < -100 (source "below +100" read as a typo), main falling, main[1] > 20, main[1] < signal[1],
    Bears[1] < 0; fresh only.
  - Zone [0;+100] buys only / [-100;0] sells only = direction filter (never sell with CCI > 0, never buy with CCI < 0).
  - SL = 20 pips + spread at entry (1 pip = 10 points on 3/5-digit quotes); breakeven at +30 pips (SL to entry,
    tighten only); TP parameter tp_pips default 60 (changed to 80 in L3: grid is centred on the default); lot sized for USD 50 risk to SL (costs separate).
  - Exit/reversal: SL/TP/BE; a fresh opposite signal at bar close closes and reverses. One position max.
  - Examples: CCI 135, Stoch 62 (prev 55, signal 58), Bulls +0.0008 -> BUY. Stoch at 84 -> no trade; later drops to
    70 then 74 with main > signal -> BUY. CCI 60 -> no trade. Long held + fresh SELL -> close and go short.
- S7. Grid pin: tp_pips {40,60,80,100,120}. Capital USD 10,000. Fresh budgets per RUN: 32 Model1, 2 Model4, 1 OOS,
  1 drive, 0 retries, 24 h. Costs: fresh native observation + previously authorized incremental scenario (extra
  spread 0-3 points, extra swap 0-8.1 USD/lot/night, broker 00:00 cutoff, Wednesday x3); commission baseline.
- S8. Closure per RUN plus ONE cumulative table for all RUNs of the same EA/version, computed from each mission DB:
  "| Activo | TF | Resultado | Etapa del rechazo | Profit IS (USD) | PF | Trades | DD máx | Win rate |"; new RUN
  marked ▶, pending "en curso"; if OOS reached add "Neto OOS", "PF OOS", "Trades"; 2-3 reading lines below,
  without choosing parameters from the table.

## Tasks

- T1 (S2, S6) EA source, design, README, tests; offline checks — route: worker — pending — commit: -
- T2 (S1, S3-S5, S7) EURUSD H1 mission: fresh DB, profile capture, cost research/freeze, authorization, runner;
  closure — route: parent — pending
- T3 (S7) Publish/qualify the version once (same EA) — route: parent — pending
- T4 (S1, S7, S8) EURUSD M15 library RUN reusing the published version; cumulative closure — route: parent — pending

## Log

- L1. User original request (verbatim, strategy text): "Hola, vamos a lanzar el pipeline/campana/ flujo completo ...
  El objetivo del RUN es buscar EDGE. Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-08-30 TimeFrame:
  M15, 1 hora Activo: EURUSD Riesgo: maximo de perdida aceptada 50$ por operacion ... Estrategia ...: CSBB
  Indicators: CCI (120); Stochastic (10; 3; 6); Bears (13); Bulls (13). BUY: CCI is above the level of (+100),
  Stochastic is directed upwards, but still below its level of 80; Bulls above zero shows a strong signal. If
  Stochastic is already at the level of 80 or higher, wait for a decrease and a new intersection of lines (the main
  one is above the signal line). SELL: CCI is below the level of (+100), Stochastic goes down, but still above its
  level of 20; Bears below the zero line shows a strong signal. If Stochastic is already at the level of 20 or
  lower, wait for growth above the level and intersection of lines (the main one is below the signal line). Special
  conditions: TF for entry and control of the transaction is not lower than H1. In the CCI range of [0; +100; 0]
  trade only for the purchase, in the range of [0; −100; 0] only sell. SL is 20 pips + spread; after 30 points of
  profit, the transaction should be shifted to breakeven. Exit or reversal: at the reverse signal or by SL/TP."
- L2. No CSBB/CCI+Bears+Bulls EA in any mission/pilot strategy library (366 entries checked) -> authored mode.
  Interpretation S6 presented per docs/AUTHOR_INTENT_CONFIRMATION.md; user selected "Aprobado".
- L3. T1: backend/mql5/strategies/csbb_cci_stoch_bears_bulls/{strategy.mq5,design.example.json,README.md} and
  backend/tests/test_flow_csbb_lifecycle.py (worker draft, parent review): 4 passed (source contracts, public static
  checks, PERIOD_CURRENT dependencies portable on EURUSD H1/M15 and USDJPY H4); Ruff clean; complexity 48 (limit 80).
  Tests written with the source (no behavior-level RED). Legacy bool entry wrappers, as the 4uj precedent. Deviation:
  tp_pips default 60 -> 80, because the optimization grid is centred on the parameter default and only 80 makes the
  approved grid {40,60,80,100,120} expressible. Source SHA dda8c7ba69037bf4bae92050a8ecd821cf1d18f2f36d3fdfe83aa815a13ee2e5.
