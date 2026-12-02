# EA12 sessionbreak — EURUSD M15 and H1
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

> Estrategia en lenguaje natural/o referencia a EA de la biblioteca (http://localhost:5183/strategies): ### EA12 `sessionbreak` — ruptura rango asiático en killzone
> 
> **Modo:** solo scalp M15. **Horarios exactos Nueva York:** rango Asia 19:00–00:00; operar en London KZ 02:00–05:00 o NY AM 07:00–10:00. Día Forex 17:00–17:00 NY. Publicar máximo/mínimo asiático solamente cuando el rango se haya completado; no usar futuro. Longitud del rango `(AsiaHigh-AsiaLow)` entre `3*ATR14` y `16*ATR14`. Excluir VOLATILE. **BUY:** cierre M15 > AsiaHigh y desplazamiento desde AsiaHigh positivo y ≤1ATR. SELL análogo respecto a AsiaLow. Entrada mercado al cierre; SL en `(AsiaHigh+AsiaLow)/2`; TP1.5R. **Una operación candidata por día y dirección**. La fuente no exige que la vela anterior estuviera dentro del rango: llama “primera ruptura” al primer cierre elegible del día, no necesariamente a la primera ruptura cronológica. Implementar literal V0 y experimentar con filtro de cruce solo en V1.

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

### S6 — Approved interpretation

ea12-sessionbreak rev1, literal V0, chart-relative. 10000 USD. ATR14 > 1.5 times its 100-bar mean excludes entry. First eligible close consumes daily side even if not filled; one open position; flatten on the first tradable tick from five minutes before the declared session close (weekdays 16:54:50 NY, Friday 16:50 NY); evaluate on ticks, not chart-bar opens. RewardRisk {1,1.5,2}, MaxDisplacementATR {0.5,1,1.5}, MinRangeATR {2,3,4}, MaxRangeATR {12,16,20}. No V1 crossing filter.

## Tasks

- T1 S1,S2,S6 — intent and family lookup; parent; done.
- T2 S3,S4 — M15 profile and costs frozen; repeat fresh capture at T5; parent; done.
- T3 S2,S6 — portable source, typed design and tests; done (878cb5ea; native compile/static/smoke/semantic/mint passed in M15).
- T4 S1,S3,S5 — M15 mission and closure; parent; done (REJECTED optimization).
- T5 S1,S3,S5 — H1 exact reuse and cumulative closure; parent; done (INSUFFICIENT_EVIDENCE).
- T6 S1,S3,S4,S5 — Four M15 library-reuse RUNs (XAUUSD, XTIUSD, GBPUSD, USDJPY) of v-b5390671...; parent; done (4 REJECTED).

## Log

L1:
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

Estrategia en lenguaje natural/o referencia a EA de la biblioteca (http://localhost:5183/strategies): ### EA12 `sessionbreak` — ruptura rango asiático en killzone

**Modo:** solo scalp M15. **Horarios exactos Nueva York:** rango Asia 19:00–00:00; operar en London KZ 02:00–05:00 o NY AM 07:00–10:00. Día Forex 17:00–17:00 NY. Publicar máximo/mínimo asiático solamente cuando el rango se haya completado; no usar futuro. Longitud del rango `(AsiaHigh-AsiaLow)` entre `3*ATR14` y `16*ATR14`. Excluir VOLATILE. **BUY:** cierre M15 > AsiaHigh y desplazamiento desde AsiaHigh positivo y ≤1ATR. SELL análogo respecto a AsiaLow. Entrada mercado al cierre; SL en `(AsiaHigh+AsiaLow)/2`; TP1.5R. **Una operación candidata por día y dirección**. La fuente no exige que la vela anterior estuviera dentro del rango: llama “primera ruptura” al primer cierre elegible del día, no necesariamente a la primera ruptura cronológica. Implementar literal V0 y experimentar con filtro de cruce solo en V1.

L2: Aprobado tal cual.
L3: 624 DBs opened read-only, no failures or prior/measured matches, M15 0b7f3fc4 / H1 2da39565. Recheck if parameter types/names or capability set change.

L4: "Pipeline completo, hasta 24 h por misión" — 128 Model1, 2 Model4 revalidation, 1 final OOS, 1 drive and no retries per mission; stop on missing cost evidence or changed measured family.
L5: "Hasta 8,40 USD adicionales por lote y noche" — same incremental ceiling both runs; stop if fresh capture does not support it. Spread stress 0–4 points. Broker forex table and help.darwinex.com/execution-costs consulted 2026-12-01; public commission EUR 2.50/lot/side, variable swap; published figures do not authenticate account or historical costs.
L6: Doctor capture started on fresh M15 isolated DB. Profile declaration lists weekday trading ending 16:59:50 NY and Friday close 16:55 NY, both before the approved 17:00 flatten. No guarantee of execution at cutoff or no weekend gap; resolve close rule before authoring. No EA or backtest yet.

L7: "Intentar salir 5 minutos antes del cierre (recomendado)". Rule supersedes 17:00 flatten. M15 native Darwinex-Demo 2026-12-01: spread 4 pts, swaps -8.4/+1.3 pts (100000 units x 0.00001 USD = 1 USD/point/lot); commission 2.5 declared, not independently observed. Native validation froze approved incremental scenarios against profile 1 with zero campaigns.

L8: "50 USD proyectados; aceptar slippage en simulación". Initial quote-based risk; not a fill-to-stop guarantee. Five source, registration and portability contracts passed, ruff passed. M15 native runner launched; no verdict inferred.

L9: M15-001 REJECTED at optimization: all 81 points unprofitable with >=30 trades (optimization:rejected:all_points_unprofitable:points=81:min_trades=30). Compile/static/smoke/semantic/mint/generation/IS passed. IS base (RewardRisk 1.5, MaxDisplacementATR 1.0, MinRangeATR 3, MaxRangeATR 16): net -6,781.60 USD, PF 0.74, 775 trades / 1550 deals, DD 7,323.10 USD 69.96%, win 34.8%, avg win 71.41 / avg loss -48.21, payoff -8.75, stagnation 1372 d, final 3,218.40, traded 2022-01-03..2025-10-30. No Model4/OOS. Registration of exact version for H1 reuse started.
L10: Exact version v-b5390671a28bab38010a99f22f101403 (manifest d3e30127...) registered and qualified from M15-001. H1-001 fresh profile 2026-12-01T16:50Z: spread 3 pts, swaps -8.4/+1.3; same frozen stress. H1 launched in library mode with default inputs.
L11: H1 first launch refused by runner before campaign creation (bundle design timeframe M15 vs request H1; 0 campaigns); bundle rebuilt with design timeframe H1 as in EA13 H1; evidence retained as *-refused-timeframe*. H1-001 then: compile..mint, IS and optimization passed; drive stopped INCONCLUSIVE at OPTIMIZED (outcome INSUFFICIENT_EVIDENCE): InsufficientPointTradesError grid point 6 (MinRangeATR, offset 1) 26 trades < 30; retry_hint retry-will-not-help. IS base: net 167.21 USD, PF 1.14, 47 trades / 94 deals, DD 261.14 USD 2.57%, win 46.8%, avg win 62.69 / avg loss -46.07, payoff 3.56, stagnation 674 d, final 10,167.21, traded 2022-01-10..2025-10-29. No Model4/OOS; holdout not spent. Cumulative table via backend/var/missions/ea12_cumulative_table.py.
L12 (user): "vamos RuN 15M en XAUUSD XTIUSD GBPUSD USDJPY"
L13: T6 plan: same IS/OOS/MC/budgets/grid/default inputs; fresh profile and own empty DB per RUN; costs = approved EA06 per-asset incremental scenarios reused unchanged within their spread/swap approval ceilings (as EA13 T7); a breach pauses that RUN before campaign creation. Read-only prior-family check per symbol before launch.

L14: T6 batch (fresh profiles, own empty DBs, approved EA06 scenarios within ceilings: XAU spread 41 swaps -53.3/29.4; XTI 5, 42.3/-90.1; GBP 8, -3.8/-3.5; JPY 7, 8.0/-18.0; no technical failures). IS base point (RewardRisk 1.5, MaxDisplacementATR 1.0, MinRangeATR 3, MaxRangeATR 16): XAUUSD M15 REJECTED Monte Carlo profit_p10 -683.44 (-6.83%) < 1% after optimization, walk-forward and sensitivity passed (+2,101.36, PF 1.10, 785 tr, DD 13.27%, win 44.2%); XTIUSD M15 REJECTED optimization all 81 points unprofitable (-7,988.95, PF 0.68, 761 tr, DD 81.37%); GBPUSD M15 REJECTED optimization all 81 points unprofitable (-5,333.61, PF 0.77, 704 tr, DD 54.98%); USDJPY M15 REJECTED Monte Carlo profit_p10 -1,261.26 (-12.61%) < 1% after optimization, walk-forward and sensitivity passed (-612.51, PF 0.97, 795 tr, DD 22.26%). No Model4/OOS in any; holdouts not spent. 6 RUNs of v-b5390671..., 0 approved. Batch: backend/var/missions/ea12_asset_batch.sh; table: backend/var/missions/ea12_cumulative_table.py.
