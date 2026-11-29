# EA09 failbreak V0 — EURUSD M15 and H1
One portable EA revision; separate isolated unattended RUNs. Estimate: one strategy/test slice plus an operational evidence closure; no publication requested.

## Specs

- S1: “El objetivo del RUN es buscar EDGE.” “Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-08-30” “TimeFrame:  M15, 1 hora” “Activo: EURUSD”
- S2: “Riesgo: maximo de perdida aceptada 50$ por operacion (puede ser 50$ + comisiones+fees+swap..)” “Toda EA debe ser creada de una manera general para que puede ser utilizada en cualquier RUN, en cualquier rango de tiempo. Es decir no debe estar atada a ningun Activo o timeframe o rango de tiempo de evaluacion.”
- S3: “Todo el flujo/pipeline, correlo de manera desantendida/automatica. Solo cuando el riesgo es grande pues te detienes a preguntar...”
- S4: “Caída máxima aceptable: 25%” “Beneficio mínimo del escenario pesimista: El beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)” “Límite de ruina:  75% del capital inicial, 5% de las simulaciones.”
- S5: “Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados.”
- S6: “Al cerrar cada RUN, además del cierre normal, mostrame UNA tabla resumen acumulada con todos los RUN de la misma EA/versión (activos y timeframes anteriores incluidos), calculada desde la base de cada misión, nunca copiada a mano:” “| Activo | TF | Resultado | Etapa del rechazo | Profit IS (USD) | PF | Trades | DD máx | Win rate |” “Marcá el RUN nuevo con ▶ y los pendientes como \"en curso\".” “Si algún RUN llega a OOS, agregá columnas \"Neto OOS\" y \"PF OOS\" y \"Trades\"” “Debajo, 2-3 líneas de lectura; sin elegir parámetros a partir de la tabla.”
- S7: “**BUY:** encontrar barra `j` de las 1–3 anteriores con `Close[j] < menor mínimo de N velas previas`; entre `j+1` e `i-1` ningún cierre regresó sobre ese nivel; ahora `Close[i] > nivel` (regreso al rango). SL = min(Low[j..i]) -0.15ATR, TP RR. **SELL:** ruptura por encima del máximo N previo y vuelta con cierre por debajo; SL=max(High[j..i])+0.15ATR. Excluir TRENDING, no excluir automáticamente VOLATILE en V0 (la fuente solo evalúa `reg[i] == 'trending'`).”

## Tasks

- T1 [done for M15] S1, S2, S4, S5 — Fresh Darwinex-Demo profile 1 (real ticks complete IS+OOS), approved EURUSD scenario frozen before evaluation; mission `.worktrees/ea09-run/backend/var/missions/20261129-eurusd-m15-ea09-failbreak-001`. H1 profile pending.
- T2 [done] S2, S7 — Portable source + design + source-contract test (7 passed, ruff clean) in run worktree branch `research/ea09-failbreak`; commits `052ab125`, `10dced31` (example fix after preview NEEDS_DECISION: double-false examples refused; attempt-1 evidence kept as `evidence/attempt1-*`). Risk: none (new strategy files only). Slice boundary ~400 lines reached at `10dced31`.
- T3 [done] S1–S5, S7 — M15-001 closed REJECTED at optimization (all 3 LookbackBars points unprofitable; IS default -6,256.72 USD, PF 0.86, 1258 trades, DD 71.47%). Version `v-c4848ce492a78154c026f267ac54132e` (manifest `9feb592f…`) registered and qualified (technical smoke). H1-001: fresh profile, same cost freeze, library reuse (candidate link recorded, no new entry): REJECTED at Monte Carlo policy v1, profit_p10 -411.02 USD (-4.11%) < +1%; walk-forward and sensitivity passed; IS 655.91 USD, PF 1.08, 256 trades, DD 5.27%. No Model4/OOS spent.
- T4 [done] S6 — Rollup `.worktrees/ea09-run/backend/var/missions/ea09_cumulative_table.py` projects each mission DB via `rtb.reporting.pipeline_summary.project`.

- T6 [done] S6 — Cumulative DB-sourced table delivered for all six RUNs.
- T5 [done: four REJECTED — XAUUSD sensitivity, XTIUSD optimization, GBPUSD walk-forward (max fold share 0.7707 > 0.65), USDJPY optimization; no Model4/OOS] S1–S6, S8 — Four H1 library-reuse RUNs of `v-c4848ce4…` (XAUUSD, XTIUSD, GBPUSD, USDJPY): fresh profiles, operator-approved EA06 per-asset cost scenarios reused unchanged within their observation ceilings (`ea09_validate_asset_costs.py`), sequential batch `ea09_asset_batch.sh` (job-9); first launch under a 30-min monitor was stopped during XAUUSD Doctor (aborted DB moved to `evidence/aborted-monitor/`, no campaign).

## Log

### L1 — Request

Hola, vamos a lanzar el pipeline/campana/ flujo completo, para la estrategia en lenguaje natural/codigo que te voy a compartir mas adelante... 
El objetivo del RUN es buscar EDGE.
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

   | Activo | TF | Resultado | Etapa del rechazo | Profit IS (USD) | PF | Trades | DD máx | Win rate |

   - Marcá el RUN nuevo con ▶ y los pendientes como "en curso".
   - Si algún RUN llega a OOS, agregá columnas "Neto OOS" y "PF OOS" y "Trades"
   - Debajo, 2-3 líneas de lectura; sin elegir parámetros a partir de la tabla.

Estrategia en lenguaje natural/o referencia a EA de la biblioteca (http://localhost:5183/strategies): ### EA09 `failbreak` — reversión de ruptura fallida

**Modos:** scalp M15 `N=32`, `back=3`, RR1.8 cooldown8; swing H4 `N=30`, RR2 cooldown6; daily D1 `N=20`, RR2 cooldown4. **BUY:** encontrar barra `j` de las 1–3 anteriores con `Close[j] < menor mínimo de N velas previas`; entre `j+1` e `i-1` ningún cierre regresó sobre ese nivel; ahora `Close[i] > nivel` (regreso al rango). SL = min(Low[j..i]) -0.15ATR, TP RR. **SELL:** ruptura por encima del máximo N previo y vuelta con cierre por debajo; SL=max(High[j..i])+0.15ATR. Excluir TRENDING, no excluir automáticamente VOLATILE en V0 (la fuente solo evalúa `reg[i] == 'trending'`).

### L2 — Operator decisions and preparation evidence

- Ruin answer: “Perder el 75% del capital inicial” (`loss_75`), so the remaining-balance floor is 25% and max frequency is 5%.
- Follow-up: “tu resuelve continua!!! la cuenta de siempre por dios!! la que siempre usamos, la que peudes usar!!!! da igual” following the proposal of Darwinex-Demo / Research-01 with USD 10,000; native profile to verify.
- Session `01a21fc1-194b-7420-9b98-1929a8bd7584`: operator selected “Confirmar V0” (`approve_v0`) in answer to “¿Confirmás EA09 `failbreak` V0, tal como está descripta arriba, para preparar la EA?” No campaign or version ID assigned. Approval is authoring only.
- Approved V0: evaluate only closed bars on the attached chart, N=32 and search previous 3 bars for the most recent qualifying failed breakout per side; no intervening close strictly back beyond that level; the signal close crosses strictly back beyond it; one attempt on the first tick of the next bar. No trade if both sides qualify. Stop at the segment extreme plus outward ATR(14) padding 0.15; TP 1.8R. One owned position at a time, skip eight subsequent signal bars after the signal whose entry is confirmed. Round volume down and skip if minimum lot exceeds USD 50 planned price-stop risk, excluding all costs and not guaranteeing realized loss. Block entries at ADX(14) >= 25 as the V0 TRENDING proxy; no automatic VOLATILE block. Same presets for EURUSD M15 and H1. Concrete example: threshold 1.10000, closed break 1.09980, no intervening reclaim, current close 1.10020: valid risk and ADX 20 attempts BUY; ADX 25 does not trade.
- Read-only canonical prior-attempt checks in `research.db`: 0 measured for both provisional shapes. M15 `24be4730abdaf1c86449699d6e4ba0e386a7a3f6074f180adedc7919ef68a99b`; H1 `518f9cd24bd4c53afeccfa3ea0846849764330fe46a359a81a2815f28e59c6a4`. Recheck if the shape changes. Main DB name scan no match; live exact-name catalogue timed out, not verified absent. No test or MT5 dispatch.
- Proposed P90 maximum simulated drawdown 25% of initial capital, P10 minimum net 1% and confirmed ruin policy, consistent with recorded EA08 declaration. 2026-11-29 EA08 precedent recorded 8 points spread and -8.5/+1.5 points swap, with approved incremental scenario 0–4 points, 0–8.40 USD per lot weighted overnight rollover, not historical calibration. Revalidate against the exact prospective profile before freezing; no duplicate charges. Primary cost source: https://help.darwinex.com/execution-costs (indicative EUR 5 round trip per EURUSD lot, converted in applicable account; swaps can change daily). No fresh native cost claim.
