# EA10 rsi2 — EURUSD M15 and H1
Research preparation and evaluation of one portable EA version in two isolated unattended missions.
The M15 RUN authors and registers the EA once; the H1 RUN reuses that exact library version.

## Specs

### S1 — Objective and RUN parameters

> El objetivo del RUN es buscar EDGE.
> Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-08-30
> TimeFrame:  M15, 1 hora
> Activo: EURUSD
> Riesgo: maximo de perdida aceptada 50$ por operacion (puede ser 50$ + comisiones+fees+swap..)
> Si a continuacion, se detalla un activo, diferente, o timeframes diferentes o riesgo diferente, pues lo vas a obviar y vas a utilizar lo detallado anteriormente.
> Si te falta alguna condicion o logica, pues tu la estableces segun el contexto dado..
> Todo el flujo/pipeline, correlo de manera desantendida/automatica. Solo cuando el riesgo es grande pues te detienes a preguntar...
> Toda EA debe ser creada de una manera general para que puede ser utilizada en cualquier RUN, en cualquier rango de tiempo. Es decir no debe estar atada a ningun Activo o timeframe o rango de tiempo de evaluacion.
> No te confudas o bloquees por periodos de teimpo utilizados para OS, recuerda que aunque ya hayamos RUN con un activo en un deterimado rango de tiempo, si utilizamos EA diferentes, los resultados seran diferentes, asi que no importa que utilicemos un rango de tiempo OOS que ya hayamos utilizado.

### S2 — Strategy

> Estrategia en lenguaje natural/o referencia a EA de la biblioteca (http://localhost:5183/strategies): ### EA10 `rsi2` — extremos RSI de dos periodos
>
> **Modos:** scalp M15: RSI2 BUY<8/SELL>92, EMA200, SL1.5ATR, RR1.0 cooldown6; swing H4: BUY<10/SELL>90, SL2ATR RR1.2 cooldown4; daily D1: igual H4 pero cooldown3. **`direction=revert` por defecto:** BUY si `RSI2<lo` **Y** `Close>EMA200`; SELL si `RSI2>hi` **Y** `Close<EMA200`; excluir VOLATILE. **`direction=momentum` alternativa incluida en fuente:** BUY RSI2>hi con Close>EMA200; SELL RSI2<lo con Close<EMA200; diferenciar identificador de experimento. Stop y TP según preset. “RSI volvió a 35–65” solo invalidación descriptiva, NO salida automática de V0.

### S3 — Monte Carlo

> Montecarlo:
> Caída máxima aceptable: 25%
> Beneficio mínimo del escenario pesimista: El beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)
> Límite de ruina:  75% del capital inicial, 5% de las simulaciones.

### S4 — Costs

> Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados.

### S5 — Closure summary

> Al cerrar cada RUN, además del cierre normal, mostrame UNA tabla resumen acumulada
>    con todos los RUN de la misma EA/versión (activos y timeframes anteriores incluidos),
>    calculada desde la base de cada misión, nunca copiada a mano:
>
>    | Activo | TF | Resultado | Etapa del rechazo | Profit IS (USD) | PF | Trades | DD máx | Win rate |
>
>    - Marcá el RUN nuevo con ▶ y los pendientes como "en curso".
>    - Si algún RUN llega a OOS, agregá columnas "Neto OOS" y "PF OOS" y "Trades"
>    - Debajo, 2-3 líneas de lectura; sin elegir parámetros a partir de la tabla.

### S6 — Confirmed interpretation (approved "Aprobado tal cual", see L2)

- Identifier `ea10-rsi2` rev1, experiment `rsi2-revert`. Two RUNs: EURUSD M15 (authors and publishes once) and EURUSD H1 (exact library reuse), Darwinex-Demo, 10000 USD, IS 2022-01-01..2025-10-31, OOS 2025-11-01..2026-08-30, `desatendido`, no screening, OOS spend pre-authorized, isolated empty DB per RUN; measured structural-family rerun pre-authorized.
- Portable EA: no symbol/timeframe/date literals; indicators on `_Period`; presets are inputs.
- Evaluate on closed bar; market entry at next bar open. `direction=revert` (default): BUY if RSI(2) < lo AND Close > EMA(200); SELL if RSI(2) > hi AND Close < EMA(200). `direction=momentum` in source (BUY RSI2 > hi with Close > EMA200; SELL RSI2 < lo with Close < EMA200), not used in this RUN.
- VOLATILE := ATR(14) > 1.8 × mean(ATR(14) over last 100 bars); no entry when VOLATILE.
- Scalp preset for M15 and H1: lo = 8, hi = 92, SL = 1.5 × ATR(14), TP = 1.0 × SL distance, cooldown 6 bars since last entry.
- One position at a time; fixed cash risk 50 USD per trade (costs on top). Exit only by SL/TP; "RSI volvió a 35–65" is not an exit.
- Optimization grid (symmetric): lo ∈ {5, 8, 11} with hi = 100 − lo; sl_atr ∈ {1.0, 1.5, 2.0}.
- MC: DD P95 ≤ 25%, P10 net ≥ 1%, ruin 75% loss ≤ 5% of simulations.
- Costs: fresh native profile; freeze stress with the previously approved EURUSD method (last 0..4 spread points, 0..8.4 USD/lot/night); recompute with the same method and disclose if native swap changed; never adjusted after results.
- Examples: BUY — M15, RSI2 = 5, Close > EMA200, not VOLATILE, flat, cooldown met → BUY next open, SL = entry − 1.5×ATR, TP = entry + 1.5×ATR. No trade — RSI2 = 5 but Close < EMA200. No trade — RSI2 = 95, Close < EMA200 but VOLATILE.

## Tasks

| ID | Specs | Route | Status | Commit |
|---|---|---|---|---|
| T1 | S1,S6 | inline | done | — | Prior-attempt check (read-only research.db) |
| T2 | S4 | inline | done | — | EURUSD cost research + frozen cost_stress |
| T3 | S2,S6 | worker | done | ba94ad6e, 92dea5ca | Author portable EA10 source + source tests |
| T4 | S1,S3,S6 | inline | done | — | M15 mission: profile, prepare, run, closure |
| T5 | S1,S3,S6 | inline | done | — | H1 mission (library reuse): prepare, run, closure |
| T6 | S5 | inline | done | — | Cumulative per-EA summary table from mission DBs |

## Log

- L1 (user): original request verbatim is quoted in S1-S5 above.
- L2 (user): "Aprobado tal cual" — approves the S6 interpretation as presented.
- L3: T1 fingerprint e58b82fd... prior_trial 0 / measured 0. T3 source ba94ad6e (sha c60b2876...). T2 Doctor profile 1 (EURUSD M15, Darwinex-Demo, 7 windows covered): spread 3 pts, swaps -8.5/+1.5 pts; approved EURUSD stress frozen before evaluation: spread +0..4 pts, swap 0..8.4 USD/lot/night, broker 00:00 cutoff, multipliers 0,1,1,3,1,1,0. Data gap: current quotes only, no historical cost calibration.
- L4: M15 attempt 1 refused client-side (prior_family_policy must be stop|allow; set allow per S6). Attempt 2 preview NEEDS_DECISION: no-trade examples declared both long and short false (non-discriminating); fixed in 92dea5ca (below-ema: long false, rsi2 percent_0_100; volatile-veto: raw_sell short false). 0 campaigns before attempt 3; evidence retained.
- L5: M15-001 attempt 3 REJECTED at optimization: all 9 points unprofitable with >=30 trades (optimization:rejected:all_points_unprofitable:points=9:min_trades=30). Compile/static/smoke/semantic/mint/IS passed. IS base (RsiLo 8, SlAtrMult 1.5): net -8,700.77 USD, PF 0.84, 2031 trades, DD 87.49%, win 48.8%, stagnation 1399 d. No Model4/OOS.
- L6: Exact version v-6df3dc20edc4f8665ec86b3c78b456e2 (manifest cca6b378...) registered once and technically qualified. H1-001 launched in library mode with RsiLo 8, SlAtrMult 1.5, CooldownBars 6.
- L7: H1-001 library reuse of v-6df3dc20... (candidate link recorded): fresh profile spread 2 pts, swaps -8.5/+1.5, same frozen stress. REJECTED at optimization: all 9 points unprofitable. IS base: net -2,682.44 USD, PF 0.87, 808 trades, DD 27.53%, win 48.3%, stagnation 1382 d. No Model4/OOS. Cumulative table from mission DBs via backend/var/missions/ea10_cumulative_table.py.
- L8 (user): "run 1h y 4h, XAUUSD, XTIUSD, GBPUSD, USDJPY Y 4H EURUSD"
- T7 [done] S1,S3,S4,S5 — Nine library-reuse RUNs of v-6df3dc20... (XAUUSD/XTIUSD/GBPUSD/USDJPY x H1,H4 + EURUSD H4), fresh profiles and own empty DBs, same IS/OOS/MC/budgets. Costs: approved EA06 per-asset scenarios reused unchanged within their spread/swap approval ceilings (XAU 46/114.6, GBP 19/7.8, XTI 6/129.7, JPY 16/37); EURUSD H4 approved 0..4 pts / 0..8.4 USD. A breach pauses that RUN before campaign creation. Decision (agent, S1 "si te falta alguna condicion"): H1 keeps the scalp preset (cooldown 6); H4 uses the swing preset cooldown 4, while lo 10 / SL 2ATR / RR 1.2 are not applicable because the published version fixes RR 1.0 and supports RsiLo 5..11, SlAtrMult 1.0..2.0; the same 9-point grid applies. Batch: backend/var/missions/ea10_asset_batch.sh.
- L9: T7 batch (all fresh costs within approval ceilings; no technical failures; no Model4/OOS anywhere). IS base point: EURUSD H4 REJECTED optimization (-313.90, PF 0.94, 218 tr, DD 7.88%); XAUUSD H1 REJECTED Monte Carlo P10 -10.69% (-892.67, PF 0.95, 748); XAUUSD H4 REJECTED MC P10 -7.77% (-263.20, PF 0.94, 198); XTIUSD H1 REJECTED optimization (-3,598.84, PF 0.81, 748, DD 44.04%); XTIUSD H4 REJECTED optimization (-704.83, PF 0.87, 224); GBPUSD H1 REJECTED optimization (-1,594.52, PF 0.92, 771); GBPUSD H4 REJECTED walk-forward max_fold_profit_share 0.7136 > 0.65 (-349.78, PF 0.93, 214); USDJPY H1 REJECTED MC P10 -8.69% (+34.25, PF 1.00, 789); USDJPY H4 REJECTED sensitivity neighbour fraction 0.75 < 0.8 (-984.61, PF 0.82, 212). 11 RUNs of v-6df3dc20..., 0 approved.
