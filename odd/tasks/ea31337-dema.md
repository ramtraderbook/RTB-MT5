# EA31337 DEMA — EURUSD M15 and H1
Research preparation and evaluation of one portable EA version in two isolated unattended missions.
The M15 RUN authors and registers the EA once; the H1 RUN reuses that exact library version.
Template: odd/tasks/ea31337-mfi.md, odd/tasks/ea31337-rsi.md and backend/var/missions/ea31337_mfi_*.{sh,py} (same operator flow).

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

> Estrategia en lenguaje natural/o referencia a EA de la biblioteca (http://localhost:5183/strategies):
>
>  ### 3) RTB_EA31337_DEMA
>
> - **Inputs:** DEMA25, `PRICE_TYPICAL`, señal apertura/cierre método0 y nivel0,07, shift0.
> - **BUY:** DEMA[0]>DEMA[1] y variación DEMA[3]→DEMA[0] >0,07%.
> - **SELL:** DEMA[0]<DEMA[1] y variación DEMA[3]→DEMA[0] <−0,07%.
> - **SALIDAS:** señal contraria mediante parámetros de cierre (mismo método y umbral por defecto). Respetar umbrales estrictos.

### S3 — Monte Carlo

> Montecarlo:
> Caída máxima aceptable: 25%
> Beneficio mínimo del escenario pesimista: El beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)
> Límite de ruina:  75% del capital inicial, 5% de las simulaciones.

### S4 — Costs

> Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados.

### S5 — Closure table

> Al cerrar cada RUN, además del cierre normal, mostrame UNA tabla resumen acumulada
>    con todos los RUN de la misma EA/versión (activos y timeframes anteriores incluidos),
>    calculada desde la base de cada misión, nunca copiada a mano:
>
>    | Activo | TF | Resultado | Etapa del rechazo | Profit IS (USD) | PF | Trades | DD máx | Win rate |
>
>    - Marcá el RUN nuevo con ▶ y los pendientes como "en curso".
>    - Si algún RUN llega a OOS, agregá columnas "Neto OOS" y "PF OOS" y "Trades"
>    - Debajo, 2-3 líneas de lectura; sin elegir parámetros a partir de la tabla.

## Tasks

- T1 [S1-S2,S4] Done — EA authoring + M15 preparation: `20261204-eurusd-m15-ea31337-dema-001`; prior check measured 0 (673 sources, 0 unverified); 4 offline preflight tests pass. Commit 3dd892d7.
- T2 [S1-S3] Done — M15 run and closure: REJECTED at optimization (L5). Commit 3dd892d7.
- T3 [S1-S2] Done — publication and H1 preparation: `20261204-eurusd-h1-ea31337-dema-001` (library reuse).; commit 3dd892d7.
- T4 [S1-S3] Done — H1 run and closure: REJECTED at optimization (L6). Commit 3dd892d7.
- T5 [S5] Done — cumulative table script `backend/var/missions/ea31337_dema_cumulative_table.py` (MFI regression output identical). Commit 3dd892d7.
- T6 [S1-S5] Done — H1 batch closure: XAUUSD insufficient evidence; USDJPY skipped by operator choice; GBPUSD and XTIUSD rejected at optimization (L7–L8).

## Log

### L1 — Operator request (verbatim)

Hola, vamos a lanzar el pipeline/campana/ flujo completo, para la estrategia en lenguaje natural/codigo que te voy a compartir mas adelante... 
El objetivo del RUN es buscar EDGE.
(remaining text quoted verbatim in S1-S5)

### L2 — Interpretation decisions (parent, unattended authority per S1)

- Mode `desatendido`; OOS spend pre-authorized by S1; capital 10000 USD as in prior EURUSD RUNs; professional OOS policy, funnel-v1, screening disabled.
- Costs: reuse the EURUSD cost scenario and ceilings previously approved and frozen for the EA31337 RSI/MFI EURUSD RUNs (odd/tasks/ea31337-rsi.md, odd/tasks/ea31337-mfi.md), with fresh admission against the current broker snapshot and refusal on mismatch; no adjustment after results. Record sources, date and units in the mission evidence; flag any missing datum.
- Stop and ask only for high risk (S1).

### L3 — Interpretation: rtb-ea31337-dema rev1

Unattended authority in S1/L2 stands in for interactive approval of this interpretation. Evaluate once per new chart bar on the chart symbol and chart-relative timeframe (no symbol, timeframe or date hardcoded). DEMA period 25 on PRICE_TYPICAL, shift 0, where DEMA[0] is the last closed bar, DEMA[1] the previous closed bar and DEMA[3] three closed bars back. Change = (DEMA[0] - DEMA[3]) / DEMA[3] * 100 (percent). BUY when DEMA[0] > DEMA[1] and change > +0.07; SELL when DEMA[0] < DEMA[1] and change < -0.07. Thresholds are strict: change exactly 0.07 or DEMA[0] == DEMA[1] triggers nothing. Examples: DEMA[3]=1.10000, DEMA[1]=1.10050, DEMA[0]=1.10090 → change +0.0818% → BUY. DEMA[3]=1.10000, DEMA[1]=1.10060, DEMA[0]=1.10077 → change exactly +0.07% → no trade. DEMA[3]=1.10000, DEMA[1]=1.10100, DEMA[0]=1.10090 → falling slope → no BUY (and change positive → no SELL).

Close parameters: close method 0 and close level default 0.07 (separate inputs, same defaults). Close a BUY when the SELL close-signal holds (DEMA[0] < DEMA[1] and change < -close_level) and a SELL when the BUY close-signal holds; after a confirmed close, reverse only on an opposite entry signal. As in RSI/MFI rev1: one own position, 80-pip broker stop and target, 30-bar time exit, close an own position of unknown entry age after restart, size down to at most USD 50 quoted initial stop risk and skip an invalid or too-small lot; costs, gaps and slippage can exceed that risk. The pip is ten points for 3/5 digits and one point otherwise. Optimize DEMA period 20/25/30, open level 0.05/0.07/0.09 (close level follows open level during optimization unless kept separate by the template), stop 40/80/120 pips and time 20/30/40 bars (81 points); sensitivity bounds include every one-step neighbor.

### L4 — Parent decisions before M15 launch

- Strict thresholds are compared after `NormalizeDouble(change, 10)` so the L3 boundary example (exactly 0.07%) does not trigger on floating-point noise; an exceedance below 1e-10 percentage points is treated as equality. Accepted as the interpretation of "Respetar umbrales estrictos".
- Native compile, static, smoke and semantic proof is delegated to the runner's own gates; fresh cost admission runs in `ea31337_dema_run_m15.sh` before the runner and refuses on mismatch (approved scenario: incremental spread 0–4 points, swap 0–8.40 USD/lot/night; reference `20261202-eurusd-m15-ea31337-rsi-003/evidence/cost-policy-freeze.json`, captured 2026-12-02).

### L5 — M15 closure

Mission `20261204-eurusd-m15-ea31337-dema-001` ended REJECTED at optimization: `all_points_unprofitable` (0/81 Model1 screening points profitable with >= 30 trades; best -520.19 USD). Compile, static, smoke, semantic, mint and in-sample passed; no OOS spent. IS base (DemaPeriod 25, levels 0.07, 80/80 pips, 30 bars, 10000 USD): net -1195.40 USD, PF 0.89, 1251 trades, DD 1485.14 USD (14.47%), win rate 48.36%, avg win 16.84 / avg loss -16.81, stagnation 1206.7 days, traded 2022-01-03..2025-10-30. Cost freeze: approved scenario, spread 4 points, swaps -8.2/1.3. EA reference `strategy-20261204-eurusd-m15-ea31337-dema-001` (publication pending). Next: T3 H1 library reuse of the exact registered version.

### L6 — H1 closure

Version `v-ed89eea6f049255695535ce41b86fde2`, manifest `3c3aa762a416b2596b26f3010ac4a99765a2ec0c16bdd89888f414b721b320d6`, source sha256 `997415f4c97e8e06cb28c7a7287de6f4fb1f65434e2b4a8e1984182e87f8733e`, registered qualified from M15 and reused unchanged by H1 (candidate link recorded). Mission `20261204-eurusd-h1-ea31337-dema-001` ended REJECTED at optimization: `all_points_unprofitable` (0/81 profitable, all with >= 30 trades; best -612.61 USD); no OOS spent. IS base: net -1140.39 USD, PF 0.91, 878 trades, DD 1922.62 USD (18.09%), win rate 43.39%, avg win 29.49 / avg loss -23.96, stagnation 1235.1 days, final balance 8859.61, traded 2022-01-03..2025-10-30. Cost freeze: approved scenario, spread 4 points, swaps -8.2/1.3. Both RUNs rejected; zero approved.

### L7 — Operator request (verbatim)

"Run XAUUSD USDJPY GBPUSD XTIUSD 1h"

Interpretation: four new H1 library-reuse missions `20261204-{xauusd,usdjpy,gbpusd,xtiusd}-h1-ea31337-dema-001`, reusing unchanged `v-ed89eea6f049255695535ce41b86fde2` / manifest `3c3aa762a416b2596b26f3010ac4a99765a2ec0c16bdd89888f414b721b320d6`. Windows, USD 10000 capital, USD 50 risk, Monte Carlo policy, optimization axes, unattended funnel-v1 professional policy, disabled screening and OOS authorization unchanged. Apply the previously approved per-asset cost scenarios and ceilings used by the MFI/RSI H1 batch (including the XAUUSD 60-point spread ceiling, odd/tasks/ea31337-rsi.md L16), with fresh admission and refusal on mismatch; no adjustment after results.

### L8 — H1 batch authorization and closure

The operator authorized the XAUUSD 60-point spread ceiling for DEMA only. USDJPY was skipped by operator choice; the long stop example was USD 50.27 before costs.

The missions reused the exact version identified in L6 and L7. Persisted outcomes:

- GBPUSD: rejected at optimization; 0/81 eligible profitable points. IS net -2368.19 USD, PF 0.87.
- XAUUSD: insufficient evidence, not a formal rejection; 0/81 points profitable, with 27 below 30 trades. IS net -4176.46 USD, PF 0.66.
- XTIUSD: rejected at optimization after the rollover guard; no profitable eligible points out of 81. IS net -9682.47 USD, PF 0.86.

No OOS was spent.
