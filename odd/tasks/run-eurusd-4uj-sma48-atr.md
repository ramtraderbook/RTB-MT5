# 4UJ SMA48 + ATR cross: new EA and unattended EURUSD H1/M15 RUNs

New generic EA `4uj-sma48-atr-cross` revision 1 (authored), EURUSD H1 full unattended pipeline,
publication once, then EURUSD M15 reusing the exact published version. Goal: search for EDGE.

## Specs

- S1. RUN parameters (user, verbatim): "Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-08-30";
  "TimeFrame:  M15, 1 hora"; "Activo: EURUSD"; "Riesgo: maximo de perdida aceptada 50$ por operacion (puede ser
  50$ + comisiones+fees+swap..)". Asset/TF/risk stated later in the strategy text are ignored.
- S2. "Toda EA debe ser creada de una manera general para que puede ser utilizada en cualquier RUN, en cualquier
  rango de tiempo. Es decir no debe estar atada a ningun Activo o timeframe o rango de tiempo de evaluacion."
- S3. Monte Carlo (verbatim): "Caída máxima aceptable: 25%"; "Beneficio mínimo del escenario pesimista: El
  beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)"; "Límite de
  ruina:  75% del capital inicial, 5% de las simulaciones."
- S4. Costs (verbatim): "Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del
  RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios
  previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados."
- S5. Unattended: "Todo el flujo/pipeline, correlo de manera desantendida/automatica. Solo cuando el riesgo es grande
  pues te detienes a preguntar..." OOS reuse is allowed ("no importa que utilicemos un rango de tiempo OOS que ya
  hayamos utilizado").
- S6. Approved interpretation (user: "Aprobado"), `4uj-sma48-atr-cross` rev1, chart-relative:
  - BUY: close > SMA(48) and ATR(14) crosses above its SMA(14) (prev ATR <= MA, current ATR > MA).
  - SELL: close < SMA(48) and ATR(14) crosses below its SMA(14).
  - Evaluate at bar close, enter at next bar open. One position at a time.
  - Flat filter: no entry when |SMA48(t) - SMA48(t-4)| < 0.1 x ATR(14). Speculation filter: no entry when the
    signal bar range > 2.5 x ATR(14).
  - SL = max(25 pips, distance to the signal-bar extreme); breakeven: at +25 pips SL moves to entry (tighten only);
    TP 110 pips default (100-120). Lot sized for USD 50 risk to SL (costs separate).
  - Exit: SL/TP, or at the close of a bar breaking SMA(48) against the position; if that bar also has the full
    opposite signal, reverse. An ATR cross alone never closes.
  - Examples: BUY on close 1.0850 > SMA48 1.0820, ATR 0.0011 vs MA 0.0010 (prev 0.0009/0.0010), sloped SMA,
    range 0.0015. No-trade: same ATR cross with close below SMA48; valid signal with bar range 0.0030 (>2.5xATR);
    open long, ATR crosses down, close still above SMA48 -> no close.
- S7. Grid pin (session decision): tp_pips {100,110,120} x be_trigger_pips {25,27.5,30}. Capital USD 10,000.
  Fresh budgets per RUN: 32 Model1, 2 Model4, 1 OOS, 1 drive, 0 retries, 24 h.
- S8. Closure per RUN plus ONE cumulative table for all RUNs of the same EA/version, computed from each mission DB:
  "| Activo | TF | Resultado | Etapa del rechazo | Profit IS (USD) | PF | Trades | DD máx | Win rate |"; new RUN
  marked ▶, pending "en curso"; if OOS reached add "Neto OOS", "PF OOS", "Trades"; 2-3 reading lines below,
  without choosing parameters from the table.

## Tasks

- T1 (S2, S6) EA source, design, README, tests; offline + controlled native checks — route: parent — pending
- T2 (S1, S3-S5, S7) EURUSD H1 mission: fresh DB, profile capture, cost research/freeze, authorization, runner;
  closure — route: parent — pending
- T3 (S7) Publish/qualify the version once (same EA) — route: parent — pending
- T4 (S1, S7, S8) EURUSD M15 library RUN reusing the published version; cumulative closure — route: parent — pending

## Log

- L1. User original request (verbatim, abbreviated only at the strategy text which is quoted in full in the
  conversation): "Hola, vamos a lanzar el pipeline/campana/ flujo completo ... El objetivo del RUN es buscar EDGE.
  Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-08-30 TimeFrame:  M15, 1 hora Activo: EURUSD ...
  Estrategia ...: 4UJ BUY: the price is above SMA (48); ATR crosses its MA from the bottom up; the entrance is at
  the next bar. SELL: the price is below SMA (48); ATR crosses its MA from top to bottom; the entrance is at the
  next candle. Special conditions: the strategy is for USD/JPY, TF for analysis and control is H4. It is supposed
  to trade on stable volatility; do not trade during flat and speculations. The minimum SL is 25 points, at a
  profit of 25 to 30 points shift to the breakeven. TP is 100 to 120 points. Exit or reversal: by SL/TP or at the
  reverse signal. Transactions can be held until the reverse breakdown of SMA (48), but the oscillator can give
  early “false” signals, so act strictly according to the system."
- L2. No "4UJ" EA in the strategy library (78 entries checked by name) -> authored mode. Interpretation S6
  presented per docs/AUTHOR_INTENT_CONFIRMATION.md; user selected "Aprobado".
