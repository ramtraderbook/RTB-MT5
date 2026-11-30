# EA11 bbrevert — EURUSD M15 and H1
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

> Estrategia en lenguaje natural/o referencia a EA de la biblioteca (http://localhost:5183/strategies): ### EA11 `bbrevert` — reversión a banda media
>
> **Modos:** scalp M15 cooldown6; swing H4 cooldown5; daily D1 cooldown4. Bollinger20 desviación2, RSI14. Operar **solo** en RANGING (ADX<20, sin etiqueta VOLATILE), riesgo mínimo 0.5ATR, máximo 3ATR, RR mínimo1. **BUY:** Low[i] por debajo de banda inferior, Close[i] dentro por encima de inferior, RSI14[i]<40; SL=Low[i]-0.3ATR; **TP fijo = SMA20** (no TP 2R). SELL: High por arriba de banda superior, Close dentro por debajo de superior, RSI14>60, SL=High+0.3ATR, TP=SMA20. Si TP no está en lado correcto o RR<1 rechazar. “ADX>25 posterior” es invalidación textual, no exit V0.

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

### S6 — Confirmed interpretation (approved "si", see L2)

- Two RUNs: EURUSD M15 and EURUSD H1, IS 2022-01-01..2025-10-31, OOS 2025-11-01..2026-08-30, unattended (`desatendido`), OOS spend pre-authorized, isolated empty DB per RUN.
- Evaluate on closed bar i; market entry at next bar open. Indicators: Bollinger(20,2), SMA20 (middle band), RSI14, ADX14, ATR14.
- RANGING: ADX14[i] < 20 AND not VOLATILE, where VOLATILE := ATR14[i] > 1.5 × mean(ATR14 over last 100 bars).
- BUY: Low[i] < lower band, lower < Close[i] < SMA20, RSI14[i] < 40, SL = Low[i] − 0.3·ATR, TP = SMA20[i]. SELL mirrored (High > upper, SMA20 < Close < upper, RSI > 60, SL = High + 0.3·ATR, TP = SMA20).
- Reject: TP on wrong side of entry; risk distance < 0.5·ATR or > 3·ATR; RR < 1.
- One position at a time; cooldown in bars since last entry: M15 = 6, H1 = 5. Exit only by SL/TP; "ADX>25 posterior" is not an exit.
- Fixed cash risk 50 USD per trade (costs on top). Capital = captured profile deposit.
- Optimization axes (write-once): BB period {15,20,25}, BB deviation {1.8,2.0,2.2}, ADX < 20 fixed (9 points; operator correction L3).
- EA portable: no symbol/timeframe/date literals; registered once (M15 RUN), H1 RUN reuses the library version.

## Tasks

| ID | Specs | Route | Status | Commit |
|---|---|---|---|---|
| T1 | S1,S6 | inline | done | — | Prior-attempt check (read-only research.db) |
| T2 | S4 | inline | done | — | EURUSD cost research + frozen cost_stress |
| T3 | S2,S6 | inline | done | — | Author portable EA11 source + source tests |
| T4 | S1,S3,S6 | inline | done | — | M15 mission: profile, prepare, run, closure |
| T5 | S1,S3,S6 | inline | done | — | H1 mission (library reuse): prepare, run, closure |
| T6 | S5 | inline | done | — | Cumulative per-EA summary table from mission DBs |

## Log

- L1 (user, 2026-11-29): original request verbatim is quoted in S1-S5 above.
- L2 (user, 2026-11-29): "si" — approves the S6 interpretation as presented.

- L3: Operator selected “ADX < 20 fijo (recomendado)”. 9 BB configurations. T1 verified M15/H1 measured_count=0; T3 commit 4e82f6da. No native execution.
- L4: M15-001 REJECTED at optimization: all 9 BB points unprofitable with >=30 trades; IS -1,132.35 USD, PF 0.84, 189 trades, DD 17.40%, win 36.0%. No Model4/OOS.
- L5: Exact version v-c0e489d08fc96367858d922941663179 (manifest 97cb0668...) registered once and technically qualified. First registration attempt refused client-side by input kind schema; evidence retained.
- L6: H1-001 library reuse REJECTED at walk-forward: max_fold_profit_share 0.8352 > 0.65; sensitivity passed; IS +906.27 USD, PF 1.45, 70 trades, DD 4.07%, win 47.1%. No Model4/OOS. First launch refused in preflight by M15 design timeframe, no campaign; evidence retained.
- L7 (user): "tun XAUUSD  XTIUSD  GBPUSD USDJPY  15m"
- T7 [pending] S1,S3,S4,S5 — Four M15 library-reuse RUNs of v-c0e489d0... (XAUUSD, XTIUSD, GBPUSD, USDJPY), fresh profiles, approved per-asset cost scenarios as EA09, CooldownBars 6.
- L8: T7 batch: XAUUSD paused before campaign: fresh spread 51 > approved ceiling 46 (swaps within 114.6); new cost approval required. XTIUSD REJECTED optimization (IS -1,759.70, PF 0.65, 141 trades, DD 22.50%); GBPUSD REJECTED optimization (-1,794.45, PF 0.73, 177, DD 20.92%); USDJPY REJECTED optimization (-853.17, PF 0.88, 188, DD 10.78%). No Model4/OOS.
- L9 (user): "Aprobar techo de spread 51 y correrlo" — XAUUSD M15 spread ceiling 46 -> 51 for this RUN only, approved before any result; scenario values unchanged.
- L10: XAUUSD M15 REJECTED at optimization (9 points unprofitable); IS -2,763.06 USD, PF 0.54, 153 trades, DD 28.89%. No Model4/OOS.
