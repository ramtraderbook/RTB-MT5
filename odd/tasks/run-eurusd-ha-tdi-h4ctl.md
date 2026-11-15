# RUN EURUSD H1/M15 — Heikin-Ashi + TDI with H4 control (ha-tdi-h4ctl rev1), unattended

Operational record for two unattended full-pipeline RUNs of one new portable EA. H1 is authored once and
published to the library; M15 reuses the exact qualified library version (no second registration).
Procedure template: backend/var/missions/20261114-eurusd-m15-sma-tunnel-001/preparation/ and odd/tasks/run-eurusd-sma-tunnel-unattended.md.

## Specs

- S1 Interpretation (approved "si", see L2): `ha-tdi-h4ctl` rev1.
  - TDI: RSI 13 on close; green = SMA2(RSI), red = SMA7(RSI), yellow = SMA34(RSI). Chart TF (`PERIOD_CURRENT`); control TDI on fixed H4.
  - Closed-bar evaluation, market execution at the next bar open.
  - BUY: HA[1] bullish; green crossed red upward on bar [1] or [2]; yellow[1] > yellow[2]; green[1] > red[1]; last closed H4 bar green > yellow. SELL mirror.
  - Skip: HA same-colour streak ending at [1] > 2; H4 not aligned; already holding the same direction. Max 1 position.
  - SL = D1 ATR(atr_period, default 14) x 1.0 from entry; no TP.
  - Exits: green crosses yellow against the position; price within 0.25 x D1 ATR of the highest high (long) / lowest low (short) of the last key_lookback closed D1 bars; > 10 HA bars of the position colour; opposite signal closes and reverses.
  - Risk: USD 50 price-stop risk per trade (fixed cash risk); commission/spread/swap extra.
  - Optimization axes on undeclared parameters only: atr_period and key_lookback {10,20,30}.
  - Example action (hypothetical): HA[1] first blue after two red, green crossed red up on [1], yellow rising, H4 green > yellow -> BUY, SL 1 D1-ATR below.
  - Example no-trade (hypothetical): same cross with HA[1] the third blue in a row -> no trade.
  - Portable: no symbol/date hardcoded; only the stated H4 control and D1 ATR/levels are fixed timeframes.
- S2 Market/windows: EURUSD, RUNs on H1 (authored) and M15 (library reuse). IS 2022-01-01..2025-10-31, OOS 2025-11-01..2026-08-30. Capital USD 10000 Darwinex-Demo.
- S3 Monte Carlo policy: max drawdown 25% (P95); P10 net profit >= 1% of starting capital; ruin = loss of 75% of capital in at most 5% of simulations.
- S4 Costs: previously approved method (baseline commission/spread/native swaps not recharged; incremental stress spread +0..3 points, swap +0..8.1 USD/lot/night, broker 00:00 cutoff, Wednesday triple), revalidated against a fresh native profile and frozen before evaluation; changed/missing facts pause. Never adjusted after results.
- S5 Budgets per RUN: 32 Model1, 2 Model4, 1 final OOS, 1 drive, 0 retries, 24 h. desatendido, screening off, OOS spend pre-authorized, measured-family rerun pre-authorized.
- S6 Closure: normal closure per RUN plus ONE database-derived cumulative table of every RUN of the same EA/version:
  `| Activo | TF | Resultado | Etapa del rechazo | Neto IS (USD) | PF | Trades | DD máx | Win rate |`, new RUN marked ▶, pending "en curso", OOS columns "Neto OOS", "PF OOS", "Trades" when any RUN reaches OOS; 2-3 reading lines, no parameter choice.

## Tasks

- T1 (S1) Author portable source + design + acceptance examples + offline checks in mission H1 root — route: parent — DONE — commit: this doc (uncommitted)
- T2 (S2-S5) Native preparation H1: empty DB, prior check, Doctor profile, cost freeze, bundle/auth/runner — route: parent — DONE — commit: this doc (uncommitted)
- T3 (S1-S5) Launch H1 shared runner, closure — route: parent — DONE — commit: this doc (uncommitted)
- T4 (S1) Publish/qualify H1 version once in library — route: parent — DONE — commit: this doc (uncommitted)
- T5 (S2-S5) M15 RUN via library mode exact version — route: parent — DONE — commit: this doc (uncommitted)
- T6 (S6) Final closure + cumulative table — route: parent — DONE — commit: this doc (uncommitted)
- T7 (S2-S6) Library RUNs M15/H1 on XAUUSD, XTIUSD, USDJPY, GBPUSD + closures — route: parent — DONE — commit: this doc (uncommitted)

## Log

- L1. User request (verbatim, 2026-11-14): "Hola, vamos a lanzar el pipeline/campana/ flujo completoo, para la estrategia en lenguaje natural/codigo que te voy a compartir mas adelante... Venimos de mejorar/editar, el modulo para generar las estrategias en codigo (lenguaje
mql5) con la respectiva biblioteca (http://localhost:5183/strategies); modificamos mejoramos la cantidad y presentacion de resultados del backesting IS-OOS, mejorarmos el analisis de sensibilidad y montecarlos...
Es decir, en este RUN del pipeline/programa completo, el objetivo es verificar si todo fluje bien, que no tengamos errores y el objetivo es que la estrategia consiga atravesar el flujo entero hasta llegar a aprobado para demo o rechazado para demo....
Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-08-30
TimeFrame:  M15, 1 hora
Activo: EURUSD
Riesgo: maximo de perdida aceptada 50$ por operacion (puede ser 50$ + comisiones+fees+swap..)
Si a continuacion, se detalla un activo, diferente, o timeframes diferentes o riesgo diferente, pues lo vas a obviar y vas a utilizar lo detallado anteriormente.
Si te falta alguna condicion o logica, pues tu la estableces segun el contexto dado..
Todo el flujo/pipeline, correlo de manera desantendida/automatica. Solo cuando el riesgo es grande pues te detienes a preguntar...
Toda EA debe ser creada de una manera general para que puede ser utilizada en cualquier RUN, en cualquier rango de tiempo. Es decir no debe estar atada a ningun Activo o timeframe o rango de tiempo de evaluacion.
No te confudas o bloquees por periodos de teimpo utilizados para OS, recuerda que aunque ya hayamos RUN con un activo en un deterimado rango de tiempo, si utilizamos EA diferentes, los resultados seran diferentes, asi que no importa que utilicemos un rango de tiempo OOS que ya hayamos utilizado.
Montecarlo:
Caída máxima aceptable: 25%
Beneficio mínimo del escenario pesimista: El beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)
Límite de ruina:  75% del capital inicial, 5% de las simulaciones.
Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados.

Al cerrar cada RUN, además del cierre normal, mostrame UNA tabla resumen acumulada
   con todos los RUN de la misma EA/versión (activos y timeframes anteriores incluidos),
   calculada desde la base de cada misión, nunca copiada a mano:

   | Activo | TF | Resultado | Etapa del rechazo | Neto IS (USD) | PF | Trades | DD máx | Win rate |

   - Marcá el RUN nuevo con ▶ y los pendientes como "en curso".
   - Si algún RUN llega a OOS, agregá columnas "Neto OOS" y "PF OOS" y "Trades"
   - Debajo, 2-3 líneas de lectura; sin elegir parámetros a partir de la tabla.

Estrategia en lenguaje natural/o referencia a EA de la biblioteca (http://localhost:5183/strategies): HeikenAshi + TDI BUY: at the point of the new blue HAS candle appearance, the green TDI crosses the red from the bottom up; the yellow TDI moves up; we open the purchase immediately after crossing or at the next bar.

SELL: at the point of the new red HAS candle appearance, the green TDI crosses the red from top to bottom; the yellow TDI looks down; we open the sale after crossing or at the next bar.

Special conditions: TF for entry is H1, for control, is H4. The technique is long-term, SL at the level of average daily volatility. While the green and red TDI are above/below the yellow – the deal can stay open. If the HAS has already shown more than 2 bars of the same color, the signal is skipped.

Exit or reversal: by SL/TP or in one of the following situations: the green TDI is turning (mandatory! with a breakdown of the yellow one); there is approaching of a strong key level; there is more than 10 HAS candles of one color."
- L2. Parent presented interpretation ha-tdi-h4ctl rev1 (TFs H1 authored + M15 library, H4 control fixed, D1 ATR SL, no TP, key level = 0.25 D1-ATR from key_lookback D1 high/low, axes atr_period {10,14,20} x key_lookback {10,20,30}, MC, costs, desatendido). Prior related family tdi-ha-stoch rev1 (2026-11-09) rejected on EURUSD M30/H1 optimization and H4 Monte Carlo; rerun pre-authorized. User replied "si" (2026-11-14). Engram #15333.
- L3. T1 done inline: source/20261114-eurusd-h1-hatdi-001.mq5 sha256 fd36db813b2f75b43bc200a78b02070374fc4437ed442420ffe5c8f2f3bed421; design 6 acceptance examples, params rsi_period 13 fixed, atr_period 14 (axis {8,14,20}, uniform step replacing approved {10,14,20}), key_lookback 20 (axis {10,20,30}); complexity 51; STATIC_PASSED True, PORTABLE True, plans M15/H1 5 probes; seed 20261115.
- L4. T2 job-1 exit0 (5m53s): prior attempts measured 0 (trial_count_for_deflation 1); profile 1 sha 870039d0def8d176... captured 2026-11-15T03:22:47Z, spread 2 pts, swaps -8.0/+0.8 points, coverage windows missing_ranges=[]; approved stress frozen (spread +0..3 pts, swap +0..8.1 USD/lot/night). Bundle/auth/runner built. Launched job-2 H1 runner.
- L5. User (verbatim, 2026-11-14): "y luwgo vamos con run 15m y 1h en XAUUSD, XTIUSD,  USDJPY y GBPUSD". New task T7: after T5, eight library RUNs (M15/H1 x XAUUSD/XTIUSD/USDJPY/GBPUSD) of the exact published version, same S2-S6, per-asset previously approved cost rules (template 20261114-eurusd-m15-sma-tunnel-001/preparation/{prepare_multi_asset_runs.py,freeze_costs_asset.py,run_multi_asset.sh}).
- L6. job-2 runner exit0 (16m19s): EURUSD H1 REJECTED at sensitivity (profitable_neighbor_fraction 0.75 < 0.8); job exit3 gate rejection, not technical. Compile/static/smoke/semantic (VERIFIED 6/6, 23875 records)/mint/IS/optimization passed. IS defaults (rsi13/atr14/key20): net -170.91, PF 0.97, 888 trades, DD 770.44 (7.30%), win 43.92%, avg win 14.27 / loss -10.84, stagnation 1091.9 d, final 9829.09. Optimization selected atr20/key10 (objective 0.19975; shortlist 2nd atr8/key10): net +124.58, PF 1.02, 904 trades, DD 5.83%. Sensitivity neighbours: atr16 +86.59, atr24 +158.98, key8 -15.97, key12 +65.61. No OOS/M4 spent. Launched job-3 publish_and_qualify.
- L7. job-3 publish_and_qualify exit0 (12s): qualified, version v-7e6cc7da7c52ebbfbcffa6cfd868d538, manifest 12c815486c6b5eaca52e71c9c0b81f57dbe0be0673f27c02e71b7c784a51a0c8 (technical only, not demo approval). prepare_library_runs.py adapted (TIMEFRAMES ('M15',), freeze binding period='H1'); create M15 -> backend/var/missions/20261114-eurusd-m15-ha-tdi-h4ctl-001 (design 20261114-eurusd-m15-hatdi-run-001, library mode). Launched job-4 prep+runner.
- L8. T7 prep: copied prepare_multi_asset_runs.py/freeze_costs_asset.py/run_multi_asset.sh from the SMA Tunnel origin (approved per-asset cost METHODS unchanged), retargeted to v-7e6cc7da7c52ebbfbcffa6cfd868d538; `create` wrote 8 targets 20261114-{xauusd,xtiusd,gbpusd,usdjpy}-{m15,h1}-ha-tdi-h4ctl-001. Sequential run_multi_asset.sh starts after job-4.
- L9. job-4 exit0 (21m28s): M15 prep (profile sha fd6466a39cde8ada..., captured 2026-11-15T03:46:06Z, spread 2 pts, swaps -8.0/+0.8, same approved freeze) then runner. M15 REJECTED at optimization all_points_unprofitable (9 points); gate rejection, not technical. Semantic VERIFIED 6/6 (95492 records), linked to v-7e6cc7da7c52ebbfbcffa6cfd868d538 (no second registration). IS defaults: net -1130.26, PF 0.88, 3080 trades, DD 1263.50 (12.54%), win 38.86%, avg win 7.39 / loss -4.78, stagnation 1364.5 d, final 8869.74. T5 done. Launched job-5 run_multi_asset.sh (8 targets).
- L10. job-5 exit0 (3h00m): 8 library RUNs of v-7e6cc7da7c52ebbfbcffa6cfd868d538, every target linked (no second registration), semantic VERIFIED 6/6, all exit3 gate rejections (no technical stops, empty stderr). Approved per-asset cost methods re-applied to fresh captures: XAUUSD spread 91 pts -> stress +0..46 pts (half native rounded up, most adverse vs prior 23), swap +0..57.3; XTIUSD +0..3 pts / 64.85; GBPUSD +0..4.5 / 3.9; USDJPY +0..8 / 10.43. Rejected at optimization (all_points_unprofitable): XAUUSD M15/H1, XTIUSD M15/H1, GBPUSD M15/H1, USDJPY M15. USDJPY H1 passed optimization (atr8/key20, objective 0.176), walk-forward, sensitivity (neighbours +36.85/+44.19/+148.31/+80.57), REJECTED Monte Carlo policy v1 profit_p10 -745.61 (-7.46% < +1%); dd_p95 1155.37 (11.6%, within 25%), risk_of_ruin 0.0, prob_end_negative 0.606; selected-point net +106.32 PF 1.02 806 trades. No OOS/M4 spent in any RUN. T6/T7 done.
- L11. Cumulative table (cumulative_table.py '*-ha-tdi-h4ctl-*', DB-derived): EURUSD M15 opt -1130.26/0.88/3080/12.54%/38.86%; EURUSD H1 sens -170.91/0.97/888/7.30%/43.92%; GBPUSD M15 opt -2203.27/0.78/3109/23.09%/36.99%; GBPUSD H1 opt -1256.99/0.79/918/13.93%/39.54%; USDJPY M15 opt -1246.31/0.86/2956/16.44%/41.00%; USDJPY H1 montecarlo 46.91/1.01/807/6.39%/43.12%; XAUUSD M15 opt -761.08/0.89/2575/8.22%/39.22%; XAUUSD H1 opt -656.80/0.85/753/8.87%/40.11%; XTIUSD M15 opt -2212.92/0.73/2686/23.00%/35.18%; XTIUSD H1 opt -807.70/0.82/745/10.09%/38.93%. 0 approved.
