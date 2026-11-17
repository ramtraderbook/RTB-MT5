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

- T1 (S2, S6) EA source, design, README, tests; offline checks (native compile/smoke/semantic owned by T2 pipeline) — route: parent — DONE — commit: ae6c1b3a
- T2 (S1, S3-S5, S7) EURUSD H1 mission: fresh DB, profile capture, cost research/freeze, authorization, runner;
  closure — route: parent — DONE: RUN REJECTED at optimization (L7)
- T3 (S7) Publish/qualify the version once (same EA) — route: parent — DONE (L8)
- T4 (S1, S7, S8) EURUSD M15 library RUN reusing the published version; cumulative closure — route: parent — DONE: RUN REJECTED at optimization (L8)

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
- L3. T1: backend/mql5/strategies/four_uj_sma48_atr_cross/{strategy.mq5,design.example.json,README.md} and
  backend/tests/test_flow_four_uj_lifecycle.py: 8 passed (source contracts, public static checks, 2 PERIOD_CURRENT
  dependencies portable on EURUSD H1/M15 and USDJPY H4); Ruff clean. Tests were written after the source (no RED
  observed). One SIGNAL_EVAL record per bar (avoids the M15 128 MiB capture cap seen with two records/bar).
  Deviation recorded: be_trigger_pips default 27.5 (midpoint of the approved 25-30) so the symmetric grid
  {25,27.5,30} is expressible. No separate controlled native harness; native compile/smoke/semantic in T2.
  Commit ae6c1b3a on feat/4uj-sma48-atr-cross (632 lines incl. task doc; one EA unit).
- L4. T2 mission backend/var/missions/20261117-eurusd-h1-4uj-001 created from the newest complete template
  20261117-eurusd-h1-bulldozer-001 (declarations/scripts only; no DB, evidence, bundle or authorization copied).
  IDs campaign/design 20261117-eurusd-h1-4uj-001, candidate 20261117-eurusd-h1-4uj-c001. Source SHA
  21d15e10a1bc60c85b2de0aec257e3b839804f3f234332f2ec62bf74aadeb411, complexity 59 (limit 80). Pipeline: sensitivity
  tp_pips/be_trigger_pips +-20% OAT, axes tp_pips 100-120 step 10, be_trigger_pips 25-30 step 2.5, risk_policy
  DD95<=25/P10>=1%/ruin 75-5, cost_stress removed pending fresh freeze. prepare_native.sh launched.
- L5. Cost research (2026-11-17, before any evaluation): Darwinex commission 2.5 USD per order per lot, 50/50
  entry/exit on MT5 (help.darwinex.com/execution-costs, help.darwinex.com/differences-between-mt4-and-mt5);
  EURUSD average spread ~0.2-0.38 pips = 2-4 points (myfxbook darwinex spreads; thetradersspread review citing the
  Darwinex spreads feed of 2026-10-16); swaps type per native profile (help.darwinex.com/swaps). Applied only the
  previously authorized incremental scenario: extra spread 0-3 points, extra swap 0-8.1 USD/lot/night, broker
  00:00 cutoff, Wednesday x3; commission is baseline (not recharged). Missing: historical spread/swap series
  (current snapshot is not historical calibration).
- L6. prepare_native.sh exit0 (5m57s): profile 1 f1e1fc3f95bffc040c33cd16c539b3f618b31879341a84094125957333e90dc5
  captured 2026-11-17T16:33:21Z (Tradeslide Trading Tech Limited / Darwinex-Demo, spread 3 points, swaps
  -8.0/+0.9 points); cost stress frozen; prior check measured_count 0; authorization expiry
  2026-11-18T16:33:23Z, budgets 32/2/1/1/0/86400. Agent day log 184 MB. Shared runner launched.
- L7. Runner exit0 (20m59s): EURUSD H1 REJECTED at optimization: all_points_unprofitable, 9 points, min 30 trades
  (job exit3 = gate rejection, not technical). compile/static/smoke/semantic/mint/generation/IS passed. IS defaults
  (Model1, USD 10,000): net -1,453.69, PF 0.89, 601 trades, max DD 23.49%, return/DD -0.60, stagnation 1,071.9 d,
  win 17.47% (cumulative_table.py). No Model4/OOS spent. EA indexed as strategy-20261117-eurusd-h1-4uj-001
  (publication pending). publish_then_m15.sh launched (T3 publish/qualify, then M15 library prep and runner).
- L8. publish_then_m15.sh exit0 (27m56s). T3: version v-3b3021ca52441b09a5f162f026b24829 published under the same EA
  strategy-20261117-eurusd-h1-4uj-001, status qualified (technical only, not demo approval). T4: mission
  20261117-eurusd-m15-4uj-001 in library mode (fresh profile/cost freeze: spread 4 points, swaps -8.0/+0.9; same
  incremental scenario), candidate link recorded, no new EA. REJECTED at optimization: all_points_unprofitable, 9
  points. IS defaults: net -4,484.80, PF 0.83, 1,734 trades, DD 48.24%, return/DD -0.92, stagnation 1,234.7 d, win
  25.03%. No Model4/OOS spent. M15 diagnostic capture stayed within the 128 MiB cap (semantic passed).
- L9. User request (verbatim): "run XAUUSD GBPUSD WTIUSD GBPUSD  1h". Interpreted as three H1 library RUNs
  (GBPUSD once; WTIUSD = broker symbol XTIUSD) of the same published version v-3b3021ca.../manifest 66cd67c7...
  Copied the template's prepare_multi_asset_runs.py, freeze_costs_asset.py (previously approved per-asset cost
  rules: most adverse of the prior approved bound and 50% of the fresh native spread/swap) and run_h1_assets.sh
  into mission -001, identity text adapted, SYMBOLS XAUUSD/XTIUSD/GBPUSD. First create refused (a CR in the
  injected manifest literal, SyntaxError, nothing written); fixed, create exit0: targets
  20261117-{xauusd,xtiusd,gbpusd}-h1-4uj-001. run_h1_assets.sh launched (sequential, prep-failure skip, program log
  rotation above 500 MiB).
- L10. run_h1_assets.sh exit0 (1h03m). XAUUSD H1: technical stop at freeze_and_mint (no candidate): semantic VERIFIED
  for 6 examples but checked-exit NOT_OBSERVED (0 matches) -> "every declared expected_exit claim must be observed
  before mint". Likely cause (not proven): on 2-digit gold one 'pip' is one point (0.01), so 25-pip SL / 110-pip TP
  are USD 0.25 / 1.10 and positions close by SL/TP inside the bar, never reaching an SMA48 exit at bar close. Fixing
  needs a strategy revision (user decision). Program rotated the agent day log (570 MB) before XTIUSD. XTIUSD H1
  REJECTED optimization all_points_unprofitable: IS net -5,703.91, PF 0.70, 729 trades, DD 63.89%, stagnation 1,398 d,
  win 11.80%. GBPUSD H1 REJECTED optimization all_points_unprofitable: IS net -1,634.43, PF 0.90, 654 trades, DD
  32.70%, stagnation 1,365 d, win 15.60%. Cost stress max (spread points / swap USD per lot-night): XAUUSD 23/57.3,
  XTIUSD 2.5/64.85, GBPUSD 4.5/3.9. No Model4/OOS spent anywhere.
- T5 (L9) XAUUSD/XTIUSD/GBPUSD H1 library RUNs + cumulative closures — route: parent — DONE (L10)
