# RUN EURUSD M15/H1 — donchian-breakout-ema-regime rev v1

Unattended full-pipeline RUNs: EURUSD M15 (authored, published) then EURUSD H1 (library reuse of the same version).
Cloned from the trendpull mission pattern (backend/var/missions/20261125-eurusd-m15-trendpull-001).

## Specs

- S1 Run scope: "Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-08-30"; "TimeFrame:  M15, 1 hora"; "Activo: EURUSD"; "Riesgo: maximo de perdida aceptada 50$ por operacion (puede ser 50$ + comisiones+fees+swap..)". Capital 10000 USD. "Todo el flujo/pipeline, correlo de manera desantendida/automatica. Solo cuando el riesgo es grande pues te detienes a preguntar..." OOS spend pre-authorized.
- S2 Generic EA: "Toda EA debe ser creada de una manera general para que puede ser utilizada en cualquier RUN, en cualquier rango de tiempo. Es decir no debe estar atada a ningun Activo o timeframe o rango de tiempo de evaluacion." Register once; H1 reuses the library version.
- S3 Strategy (approved "si", rev v1): channel HH=max(High[i-N..i-1]), LL=min(Low[i-N..i-1]) excluding signal bar; BUY Close[i]>HH and Close[i]>EMA100[i]; SELL Close[i]<LL and Close[i]<EMA100[i]; exclude RANGING (ADX14<20) and VOLATILE (ATR14 > 2.0 x mean(ATR14,100)); market entry next bar open; SL distance atr_stop*ATR14 from signal Close; TP = RR x |entry-SL|; exits only SL/TP (no channel re-entry close); max 1 position; cooldown 16 bars since last entry; lot sized for 50 USD loss at SL. Defaults N=32, atr_stop=1.8, RR=1.5, cooldown 16 (both TFs). Grid N{24,32,40} x atr_stop{1.4,1.8,2.2} x RR{1.0,1.5,2.0}.
- S4 Monte Carlo: "Caída máxima aceptable: 25%"; "El beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)"; "Límite de ruina:  75% del capital inicial, 5% de las simulaciones."
- S5 Costs: "Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados." Approved EURUSD method: +0..3 spread points, +0..half max|swap| USD/lot/night from fresh Doctor capture.
- S6 Closure: cumulative table "| Activo | TF | Resultado | Etapa del rechazo | Profit IS (USD) | PF | Trades | DD máx | Win rate |", computed from each mission DB, new RUN marked ▶, pending "en curso", OOS columns "Neto OOS" "PF OOS" "Trades" if any RUN reaches OOS, 2-3 reading lines without choosing parameters.

## Tasks

- T1 S3 intent confirmed — done (user "si").
- T2 S2-S3 M15 mission scaffold: source, design, pipeline, checks — done (L3).
- T3 S1,S4-S5 M15 native prep + runner — done: REJECTED optimization (L3).
- T4 S2 publish+qualify v-8679a7ce; H1 library RUN — done: REJECTED optimization (L4-L5).
- T5 S6 closure with cumulative table; commit this document — done (this commit).

## Log

- L1 User request (verbatim, 2026-11-25): "Hola, vamos a lanzar el pipeline/campana/ flujo completo, para la estrategia en lenguaje natural/codigo que te voy a compartir mas adelante... El objetivo del RUN es buscar EDGE. Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-08-30 TimeFrame:  M15, 1 hora Activo: EURUSD Riesgo: maximo de perdida aceptada 50$ por operacion (puede ser 50$ + comisiones+fees+swap..) ... Montecarlo: Caída máxima aceptable: 25% ... P10 ... (1%) Límite de ruina:  75% del capital inicial, 5% de las simulaciones. ... Estrategia: EA04 `donchian` — ruptura de extremos N previos. Modos: scalp M15 N=32, EMA100, SL1.8ATR, RR1.5, cooldown16; swing H4 N=20, SL2ATR RR2 cooldown8; daily D1 N=20, SL2ATR RR2 cooldown6. Canal: mayor High y menor Low de N barras ANTERIORES (shift(1), no incluir vela señal). BUY: Close[i]>highest(High[i-N..i-1]) y Close[i]>EMA100[i]; excluir RANGING y VOLATILE. SL=Close - atr_stop*ATR; TP=RR. SELL simétrico. La frase “invalidar si cierra otra vez dentro del canal” no es un cierre automático original."
- L2 Interpretation donchian-breakout-ema-regime rev v1 presented (regime definitions, H1 defaults = scalp values, grid) and approved: "si".
- L3 T2/T3: mission 20261125-eurusd-m15-donchian-001 cloned from trendpull; source sha b7c3eabc..., complexity 57, static PASS, portable, no market literals; prior attempts measured_count 0; today's tester logs (~500 MB) moved to archive while quiet. Cost freeze profile f744709c... (approved 0..3 pts / 0..8.4 USD). Runner exit 0: compile/static/smoke/semantic/mint/IS passed; REJECTED at optimization all_points_unprofitable (27 points, min 30 trades). IS base: net -9501.04, PF 0.79, 1355 trades, DD 95.47%, stagnation 1182 d. No OOS spent.
- L4 T4: first register_strategy_version refused (PublicationContractError: template supported_inputs left in script; nothing written; record kept as evidence/publication-result.failed-1.json). Fixed to the 9 design inputs; published and technically qualified v-8679a7cef4926129ba3937d76d8bc7db (manifest 657bd4e3...). H1 library target 20261125-eurusd-h1-donchian-001 created; tester logs (~430 MB) archived while quiet; H1 prep+runner launched.
- L5 T4/T5: H1 runner exit 0, REJECTED at optimization all_points_unprofitable (27 points, min 30 trades); compile/static/smoke/semantic/mint/IS passed; candidate link recorded to v-8679a7ce. IS base: net -2884.08, PF 0.86, 634 trades, DD 31.04%, win 37.54%, stagnation 1331 d. No OOS spent (oos_results 0 in both DBs). Cumulative table generated by tools/cumulative_table.py with glob '20261125-eurusd-*-donchian-001' (the broad '*-donchian-*' glob also matches older, unrelated donchian EAs and must not be used for this version).
