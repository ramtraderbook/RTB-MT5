# EA13 hastoch — EURUSD M15 and H1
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

> Estrategia en lenguaje natural/o referencia a EA de la biblioteca (http://localhost:5183/strategies): ### EA13 `hastoch` — giro Heikin-Ashi con estocástico
>
> **Modos:** swing H4 RR2 cooldown6; daily D1 RR2 cooldown4. Calcular velas Heikin-Ashi con `HAclose=(O+H+L+C)/4`, `HAopen=(HAopen_prev+HAclose_prev)/2` (primera vela `(O+C)/2`). Usar estocástico `K_raw=(C-lowestL14)/(highestH14-lowestL14)*100`, suavizar K por SMA7 y D por SMA3 (D no participa en entrada). **BUY:** al menos 3 velas HA bajistas consecutivas hasta `i-2`, HA `i-1` e `i` alcistas, %K de la barra `i-2` ≤40; SELL inverso con %K≥60. SL=extremo real de Low/High de últimas 5 velas ±0.1ATR; TP2R; no VOLATILE. Entrada al cierre de la segunda HA opuesta, no orden stop varios pips arriba del precio.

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

- Identifier `ea13-hastoch` rev1, experiment `hastoch-reversal`. Two RUNs: EURUSD M15 (authors and publishes once) and EURUSD H1 (exact library reuse), Darwinex-Demo, 10000 USD, IS 2022-01-01..2025-10-31, OOS 2025-11-01..2026-08-30, `desatendido`, no screening, OOS spend pre-authorized, isolated empty DB per RUN; measured structural-family rerun pre-authorized.
- Portable EA: no symbol/timeframe/date literals; all calculations on `_Period`; presets are inputs.
- Heikin-Ashi on chart TF from real OHLC: HAclose=(O+H+L+C)/4, HAopen=(HAopen_prev+HAclose_prev)/2, seeded with (O+C)/2 at a fixed 300-bar warmup start. Bullish HAclose>HAopen, bearish HAclose<HAopen; equal is neither.
- Stochastic from real prices: K_raw=(C−lowestLow14)/(highestHigh14−lowestLow14)×100 (zero range → K_raw 50); %K = SMA7(K_raw); %D = SMA3(%K) computed but unused.
- Closed bars: i = bar 1, i−1 = bar 2, i−2 = bar 3. BUY: HA bars 3..(2+N) bearish with N ≥ MinCounterBars (default 3), HA bars 2 and 1 bullish, %K(bar 3) ≤ StochLevel (default 40). SELL mirror: bullish run, bars 2 and 1 bearish, %K(bar 3) ≥ 100 − StochLevel. Market entry at next bar open (no stop order).
- SL: BUY = lowest real Low of bars 1..5 − 0.1×ATR(14); SELL = highest real High + 0.1×ATR(14). TP = 2R (RR 2.0).
- VOLATILE := ATR(14) > 1.8 × mean(ATR(14) over last 100 bars); no entry when VOLATILE.
- Cooldown 6 bars since last entry (swing preset; H4/D1 modes are not the requested TFs). One position at a time; fixed cash risk 50 USD (costs on top). Exit only by SL/TP.
- Optimization grid (9 points): StochLevel ∈ {30, 40, 50} × MinCounterBars ∈ {3, 4, 5}; RR fixed 2.0.
- MC: DD P95 ≤ 25%, P10 net ≥ 1%, ruin 75% loss ≤ 5% of simulations.
- Costs: fresh native profile; freeze stress with the previously approved EURUSD method (0..4 spread points, 0..8.4 USD/lot/night); recompute with the same method and disclose if native swap changed; never adjusted after results.

## Tasks

| ID | Specs | Route | Status | Commit |
|---|---|---|---|---|
| T0 | S6 | ask | done | — | User approval of S6 interpretation |
| T1 | S1,S6 | inline | done | — | Prior-attempt check (read-only) |
| T2 | S4 | inline | done | — | EURUSD cost research + frozen cost_stress |
| T3 | S2,S6 | inline | done | 12beae18, c78baffd, 94c5dd56 | Author portable EA13 source + source tests |
| T4 | S1,S3,S6 | inline | done | — | M15 mission: profile, prepare, run, closure |
| T5 | S1,S3,S6 | inline | done | — | H1 mission (library reuse): prepare, run, closure |
| T6 | S5 | inline | done | — | Cumulative per-EA summary table from mission DBs |

## Log

- L1 (user): original request verbatim is quoted in S1-S5 above.
- L2 (user): "Aprobado tal cual" — approves the S6 interpretation as presented (examples: BUY with HA bearish 5,4,3, bullish 2,1, %K(3)=32; no-trade %K(3)=55; no-trade with only 2 prior bearish).
- L3: T1 fingerprint 4bfdc019... scanned 611 databases (operational + all mission DBs, read-only): prior_trial 0 / measured 0. T3 source backend/mql5/strategies/ea13_hastoch/ (stochastic and HA computed in code; only ATR14 indicator dependency); 5 source tests + ruff pass (not native evidence).
- L4: M15-001 cost freeze passed (fresh profile spread 5 pts, swaps -8.5/+1.5 pts; approved stress 0..4 pts / 0..8.4 USD frozen). Compile/static/smoke/semantic/mint passed; drive refused at admission before the config was bound: the optimization grid is centred on the candidate's own value, so MinCounterBars default 3 produced 2..4 (2 < declared min 3). Decision (agent, S1 "si te falta alguna condicion"): base MinCounterBars = 4 so the approved grid {3,4,5} is the centred grid; rules, bounds and grid unchanged. Fresh mission M15-002; -001 retained as technical stop evidence (no IS measured).
- L5: M15-002 (fresh profile spread 4 pts, swaps -8.5/+1.5; same frozen stress) passed compile/static/smoke/semantic (examples VERIFIED: long-reversal 1433, short-counter-run 9273, stoch-not-oversold 2 matches) but mint refused: "diagnostic capture refused: incomplete or changed log (log identity changed)" — MetaTester agent log recreated mid-capture (known; Tester/logs at ~1.04 GB after same-day EA10 runs). Recovery per prior practice: fresh mission M15-003, no change.
- L6: M15-003 (spread 2 pts, swaps -8.5/+1.5; same frozen stress) passed compile through mint/generation; drive refused at admission before config binding: sensitivity perturbation of grid point StochLevel 50 gave 52 > declared max 49. Also the source rejected StochLevel >= 50, which would have failed grid point 50 at INIT. Fix (agent): source accepts StochLevel 1..60 (raw_buy and raw_sell stay exclusive because they need opposite HA patterns), design maximum 60, sensitivity max_value 60. Rules and approved grid unchanged. New offline check backend/var/missions/ea13_grid_check.py reproduces the 003 refusal and passes on the fixed config. Fresh mission M15-004.
- L7: M15-004 (fresh profile spread 2 pts, swaps -8.4/+1.3 pts; same frozen stress) REJECTED at optimization: all 9 points unprofitable with >=30 trades (optimization:rejected:all_points_unprofitable:points=9:min_trades=30). IS base (StochLevel 40, MinCounterBars 4): net -9,130.99 USD, PF 0.87, 1891 trades / 3782 deals, DD 10,126.00 USD 92.23%, win 32.0%, avg win 98.53 / avg loss -49.24, payoff -4.83, stagnation 1114 d, final 869.01, traded 2022-01-03..2025-10-30. No Model4/OOS. Version v-048d012ff353cf1a06699864247dc648 (manifest d0908fbf...) registered once and qualified. H1-001 launched in library mode (StochLevel 40, MinCounterBars 4, CooldownBars 6).
- L8: H1-001 library reuse of v-048d012f... (fresh profile spread 3 pts, swaps -8.4/+1.3; same frozen stress). IS base (StochLevel 40, MinCounterBars 4): net -62.37 USD, PF 1.00, 721 trades / 1442 deals, DD 2,581.04 USD 21.80%, win 34.7%, avg win 97.34 / avg loss -48.66, payoff -0.09, stagnation 630 d, final 9,937.63, traded 2022-01-03..2025-10-30. Optimization passed (selected StochLevel 30, MinCounterBars 4: net 886.72, PF 1.04, 645 trades). REJECTED at sensitivity: profitable neighbour fraction 0.75 < 0.8 (MinCounterBars 5 neighbour -140.49). No Model4/OOS. Cumulative table via backend/var/missions/ea13_cumulative_table.py. All T done.
- L9 (user): "run XAUUSD, XTIUSD, GBPUSD, UDJPY 1H Y 4H"
- T7 [done] S1,S3,S4,S5 — Eight library-reuse RUNs of v-048d012f... (XAUUSD/XTIUSD/GBPUSD/USDJPY x H1,H4), fresh profiles and own empty DBs, same IS/OOS/MC/budgets/grid. "UDJPY" read as USDJPY. H4 uses the S2 swing preset (RR2, cooldown 6), identical to the version defaults. Costs: approved EA06 per-asset scenarios reused unchanged within their spread/swap approval ceilings (XAU 46/114.6, GBP 19/7.8, XTI 6/129.7, JPY 16/37); a breach pauses that RUN before campaign creation. Batch: backend/var/missions/ea13_asset_batch.sh.
- L10: T7 batch (all fresh costs within approval ceilings: XAU spread 41 swaps -54.1/30.1; XTI 5, 49.3/-96.4; GBP 5-6, -3.8/-3.5; JPY 9, 8.4/-18.2; no technical failures). IS base point (StochLevel 40, MinCounterBars 4): XAUUSD H1 REJECTED walk-forward max_fold_profit_share 0.7095 > 0.65 (+706.57, PF 1.04, 660 tr); XAUUSD H4 REJECTED sensitivity 0.75 < 0.8 (+55.31, PF 1.01, 200); XTIUSD H1 REJECTED optimization (-3,507.21, PF 0.84, 685); XTIUSD H4 REJECTED optimization (-917.39, PF 0.86, 214); GBPUSD H1 REJECTED optimization (-1,783.00, PF 0.92, 643); GBPUSD H4 passed optimization (StochLevel 30, MinCounterBars 3), walk-forward (1.0 / share 0.56), sensitivity (1.0), Monte Carlo and Model4 revalidation; final OOS REJECTED net_profit_not_positive (-327.12, PF 0.78, 40 trades, DD 5.92%, hit 30% vs breakeven 35.6%; OOS spent); IS base +373.74 PF 1.07 167 tr. USDJPY H1 REJECTED optimization (-807.23, PF 0.96, 663); USDJPY H4 REJECTED walk-forward share 0.7067 > 0.65 (-134.54, PF 0.98, 190). 10 RUNs of v-048d012f..., 0 approved.
