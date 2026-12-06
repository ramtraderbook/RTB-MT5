# EA31337 Pinbar (spinning top) — EURUSD M15 and H1
Research preparation and evaluation of one portable EA version in two isolated unattended missions.
The M15 RUN authors and registers the EA once; the H1 RUN reuses that exact library version.
Template: odd/tasks/ea31337-dema.md, odd/tasks/ea31337-mfi.md, odd/tasks/ea31337-rsi.md and backend/var/missions/ea31337_dema_*.{sh,py} (same operator flow).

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

> Estrategia en lenguaje natural/o referencia a EA de la biblioteca (http://localhost:5183/strategies):  ### 6) RTB_EA31337_Pinbar (spinning top)
>
> - **Inputs:** `Pinbar_Indi_Pattern_Shift=1` (vela cerrada para patrón), RSI20 close, CCI18 typical, ATR14 (presente pero no es requisito con `open_method=2`); apertura método2/nivel1,6, cierre método2/nivel2,4.
> - **BUY:** patrón `PATTERN_1CANDLE_IS_SPINNINGTOP` en la vela evaluada; `RSI[0]<20*1.6=32`; `CCI[0]<18*1.6=28.8`.
> - **SELL:** mismo patrón; `RSI[0]>100−20*1.6=68`; `CCI[0]>28.8`.
> - **CERRAR BUY:** por patrón spinning top con `RSI[0]>100−20*2.4=52`, `CCI[0]>18*2.4=43.2`. **CERRAR SELL:** mismo patrón con `RSI[0]<48`, `CCI[0]<43.2`. El patrón utiliza el desplazamiento del indicador `1` mientras RSI/CCI se evalúan en `0`, tal como el fuente.
> - **ALERTA:** `Pinbar` es el nombre, pero el predicado implementado es `spinning top`; es obligatorio recuperar y verificar `PatternCandle1.CheckPattern` del framework.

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

- T1 [S1-S2,S4] Done — Upstream verification, prior check (0 measured across 656 DBs / 678 sources), portable EA authoring (`ea31337_pinbar.mq5`), offline preflight tests (4 passed, ruff clean), and M15/H1 preparation.
- T2 [S1-S3] Done — M15-001 stopped at smoke (PowerShell TokenOwner `S-1-5-32-544`, 0 backtests); clean Git Bash mission `20261205-eurusd-m15-ea31337-pinbar-002` completed and ended REJECTED at `sensitivity` (L4).
- T3 [S1-S2] Done — Exact version registered and qualified from M15-002 (`v-7ff03bf494ad6f9295a1a279820e1c7b`, manifest `754afc78ee01c6bb74fe6d003adf90831b78ebbda6c8f59e3f4f928368d3b949`) and bound unchanged to H1.
- T4 [S1-S3] Done — H1 library-reuse mission `20261205-eurusd-h1-ea31337-pinbar-001` passed optimization, sensitivity and walk-forward, then ended REJECTED at `monte-carlo` (`profit_p10`, L5).
- T5 [S5] Done — Cumulative table script `backend/var/missions/ea31337_pinbar_cumulative_table.py` (ruff clean) and full closure report delivered.

## Log

### L1 — Upstream verification (EA31337)

- `EA31337/Strategy-Pinbar` (`master` @ `298137e6b30759e114c95b2c47a914c7325cbed2`), `Stg_Pinbar.mqh`:
  - `Pinbar_SignalOpenMethod = 2`, `Pinbar_SignalOpenLevel = 1.6f`, `Pinbar_SignalCloseMethod = 2`, `Pinbar_SignalCloseLevel = 2.4f`.
  - `Pinbar_MaxSpread = 4.0`, `Pinbar_OrderCloseLoss = 80`, `Pinbar_OrderCloseProfit = 80`, `Pinbar_OrderCloseTime = -30`.
  - `Pinbar_Indi_Pattern_Shift = 1`, `Pinbar_Indi_RSI_Period = 20` (`PRICE_CLOSE`, shift `0`), `Pinbar_Indi_CCI_Period = 18` (`PRICE_TYPICAL`, shift `0`), `Pinbar_Indi_ATR_Period = 14` (inactive under method `2` since `METHOD(2, 0)` is false and `METHOD(2, 1)` is true).
  - `SignalOpen(BUY)`: `CheckPattern(PATTERN_1CANDLE_IS_SPINNINGTOP)` AND `RSI < RsiPeriod * level` AND `CCI < CciPeriod * level`.
  - `SignalOpen(SELL)`: `CheckPattern(PATTERN_1CANDLE_IS_SPINNINGTOP)` AND `RSI > 100 - RsiPeriod * level` AND `CCI > CciPeriod * level`.
  - `Strategy::SignalClose(_cmd, method, level)` delegates to `SignalOpen(NegateOrderType(_cmd), method, level)`.
- `EA31337/EA31337-classes` (`dev` @ `b43f9905dfe8c06118ac229773995578d0e13cb3`), `Pattern.struct.h` L283-287 & `Bar.struct.h` L157-190:
  - `PATTERN_1CANDLE_IS_SPINNINGTOP`: `_c.GetBodyInPct() < 30 && _c.GetWickLowerInPct() > 20 && _c.GetWickUpperInPct() > 20`.
  - `range = high - low`; if `range <= 0`, all percentages return `0` (so predicate is `false`).
  - Otherwise `body_pct = 100 / range * |close - open|`, `wick_lw_pct = 100 / range * (min(open, close) - low)`, `wick_up_pct = 100 / range * (high - max(open, close))`.

### L2 — Prior-art check and interpretation decisions (`rtb-ea31337-pinbar` rev1)

- Prior check read-only across 656 local DBs and 678 cross-sources (`config/final-results-sources.json`): 0 prior attempts, 0 measured, 0 unverified sources.
  - M15 fingerprint: `ff4759cf7ba7c66b7d04f981faeeacc7a7250cc0ca42c14e23cff30ade03700b`
  - H1 fingerprint: `9cf1f455df8cb589c4e66762545b5e7f7c4967dfa313378c74156ea29a86e1e9`
- Mode `desatendido`; OOS spend pre-authorized by S1; capital 10000 USD as in prior EURUSD RUNs; professional OOS policy, funnel-v1, screening disabled.
- Costs: reuse the previously authorized EURUSD incremental cost scenario (`spread_extra 0–4 points`, `swap_extra 0–8.40 USD/lot/night`, ceilings `4 / 8.4`, reference `20261202-eurusd-m15-ea31337-rsi-003/evidence/cost-policy-freeze.json`), admitted against fresh `research_01` / `Darwinex-Demo` Doctor captures before each mission with automatic refusal on mismatch.
- Closed-bar shift preservation: evaluate once per new chart bar; RSI(RsiPeriod, PRICE_CLOSE) and CCI(CciPeriod, PRICE_TYPICAL) read MT5 shift 1 (last closed bar), and the spinning top predicate reads MT5 shift `1 + PatternShift` (shift 2 when `PatternShift = 1`), preserving the exact 1-bar offset from `Stg_Pinbar.mqh` without bar-0 lookahead.
- Risk and exits: one own position, 80-pip broker SL/TP, 30-bar time exit, 4-pip max spread filter, USD 50 initial stop risk via `Risk_LotForCashRisk`, conservative close on unknown entry age after restart.
- Grid (81 pts): `RsiPeriod` {16, 20, 24} (sensitivity step 2, [14, 26]) x `OpenLevel` {1.4, 1.6, 1.8} (sensitivity step 0.2, [1.2, 2.0]) x `CloseLossPips` {40, 80, 120} (sensitivity step 20, [20, 140]) x `CloseTimeBars` {20, 30, 40} (sensitivity step 10, [10, 50]). Fixed: `CciPeriod=18`, `CloseLevel=2.4`, `PatternShift=1`, `CloseProfitPips=80`, `MaxSpreadPips=4.0`, `RiskUsd=50.0`. Every point in optimization and sensitivity satisfies `RsiPeriod * OpenLevel <= 48 < 50`.

### L3 — M15 technical stop (environment custody check)

- Mission `20261205-eurusd-m15-ea31337-pinbar-001`:
  - Fresh `research_01` / `Darwinex-Demo` Doctor capture completed (`2026-12-05T18:33:49.052036Z`, profile SHA `844fbf5bdab45c3203ce0f847ef144c3e112e052c7fd66d9da6377aad2ba8623`): `spread_points = 4`, `swap_long = -8.2`, `swap_short = 1.2`, all 7 real-tick windows covered with zero missing ranges.
  - Approved EURUSD incremental cost scenario frozen unchanged (`spread_extra 0–4 points`, `swap_extra 0–8.4 USD/lot/night`, ceilings `4 / 8.4`).
  - `compile_project`: **PASSED** (0 diagnostics).
  - `run_static_checks`: **PASSED** (0 findings).
  - `run_smoke`: **TECHNICAL STOP** — `PendingRegistryRefusal: pending object is not current-user owned` (`backend/src/rtb/tester/pending_registry.py:64-70`).
  - Root cause: current session runs with an elevated Windows token (`TokenUser = S-1-5-21-...-500`, `TokenOwner = S-1-5-32-544` `BUILTIN\Administrators`), so newly created job directories receive owner `S-1-5-32-544`, which fails `pending_registry.py`'s strict `owner == TokenUser` custody check. (By contrast, yesterday's `20261204-eurusd-m15-ea31337-dema-001` ran via Git Bash and its `tester_jobs/{smoke,insample,exploratory}` are owned by `S-1-5-21-...-500`.)
  - Persisted DB state: campaign `ACTIVE`, design `DRAFTED`, 0 candidates minted, 0 backtests, 0 OOS spent. H1 mission was not launched.
  - Required next step: run a fresh isolated M15 mission (`20261205-eurusd-m15-ea31337-pinbar-002`) from a **non-elevated** shell so `TokenOwner == TokenUser`, then register the qualified version and run H1.

### L4 — M15-002 closure (Git Bash)

- Mission `20261205-eurusd-m15-ea31337-pinbar-002`, candidate `20261205-eurusd-m15-ea31337-pinbar-c002`, ran under Git Bash (`TokenOwner == TokenUser`).
- Cost freeze: approved EURUSD incremental scenario unchanged (`spread_extra 0–4 pts`, `swap_extra 0–8.4 USD/lot/night`), fresh `research_01` / `Darwinex-Demo` snapshot (`spread 4 pts`, `swaps -8.2/1.2`).
- Passed compile, static, smoke, semantic, mint, in-sample and optimization (best M1 point: `RsiPeriod=24, OpenLevel=1.8, CloseLossPips=120, CloseTimeBars=40`, net `+280.95 USD`, PF `1.04`, 2,206 trades, DD `2.70%`).
- Ended **REJECTED** at `sensitivity` (exit 3; 0 OOS spent): `profitable_neighbor_fraction = 0.625` (< 0.8), `median_neighbor_net_profit = 97.30` (< 140.475), `p25_neighbor_net_profit = -519.19` (< 0).
- Base IS (`10,000 USD`): net `-1,020.63 USD`, PF `0.77`, return/DD `-0.94`, 558 trades / 1,116 deals, max DD `1,087.53 USD` (`10.85%`), stagnation `1,388.21` days, expected payoff `-1.83 USD`, win rate `49.64%`, avg win `12.94` / avg loss `-15.75 USD`, final balance `8,979.37 USD`, traded `2022-01-03 07:30..2025-10-30 05:15`.

### L5 — Exact version registration and H1-001 closure (library reuse)

- Registered qualified local version from M15-002: `v-7ff03bf494ad6f9295a1a279820e1c7b`, manifest `754afc78ee01c6bb74fe6d003adf90831b78ebbda6c8f59e3f4f928368d3b949`, source sha256 `42f220c9766a3e08a0a66aa0d09a34520f873d5ae54d60719dda9e7bb4692a2c`.
- Mission `20261205-eurusd-h1-ea31337-pinbar-001`, candidate `20261205-eurusd-h1-ea31337-pinbar-c001`, reused the exact registered version unchanged. Fresh `research_01` / `Darwinex-Demo` profile `634ee8ad...` (`2026-12-05T21:33:37Z`): `spread 4 pts`, `swaps -8.2/1.2`, approved EURUSD incremental scenario frozen unchanged.
- Passed compile, static, smoke, semantic, mint, in-sample, optimization (best M1 point: `RsiPeriod=16, OpenLevel=1.8, CloseLossPips=40, CloseTimeBars=20`, net `+990.45 USD`, PF `1.27`, 206 trades, DD `4.95%`), sensitivity (`passed`, `robust_point_fraction = 0.75`), and walk-forward (`passed`, `profitable_fold_fraction = 0.6667`, `max_fold_profit_share = 0.6099`).
- Ended **REJECTED** at `monte-carlo` (exit 3; 0 OOS spent): `profit_p10 = -83.79 USD` (`-0.84%` of `10,000 USD` < `1.0%` required; `dd_p90 = 797.61 USD` / `7.98%`, `profit_p50 = +791.69 USD`).
- Base IS (`10,000 USD`): net `+34.79 USD`, PF `1.01`, return/DD `0.07`, 193 trades / 386 deals, max DD `486.85 USD` (`4.86%`), stagnation `524.54` days, expected payoff `+0.18 USD`, win rate `53.37%`, avg win `26.67` / avg loss `-28.80 USD`, final balance `10,034.79 USD`, traded `2022-01-07 22:00..2025-10-22 20:00`.
- Both EURUSD RUNs (M15 and H1) rejected; zero OOS spent; zero approved.

### L6 — Operator request (verbatim)

"run XAUUSD XTIUSD GBPUSD USDJPY 1h"

Interpretation: four new isolated H1 library-reuse missions `20261205-{xauusd,xtiusd,gbpusd,usdjpy}-h1-ea31337-pinbar-001` in the requested order (`XAUUSD` -> `XTIUSD` -> `GBPUSD` -> `USDJPY`), reusing unchanged `v-7ff03bf494ad6f9295a1a279820e1c7b` / manifest `754afc78ee01c6bb74fe6d003adf90831b78ebbda6c8f59e3f4f928368d3b949`. Same IS/OOS windows (`2022-01-01..2025-10-31` / `2025-11-01..2026-08-30`), USD 10,000 capital, USD 50 risk, Monte Carlo policy, 81-point grid, unattended `funnel-v1` `professional` policy, disabled screening, and OOS authorization. Costs reuse the previously approved EA06 per-asset incremental scenarios and ceilings (`XAUUSD 46/114.60`, `XTIUSD 6/129.70`, `GBPUSD 19/7.8`, `USDJPY 16/37`), admitted against fresh `research_01` Doctor captures before each mission with automatic refusal on mismatch (0 campaigns). Offline preflight passed for all four (`ea31337_pinbar_batch_preflight.py`).

### L7 — XAUUSD -001 pause, XTIUSD -001 technical stop, and operator follow-up authorization

- `20261205-xauusd-h1-ea31337-pinbar-001`: paused before campaign creation (0 campaigns) at `validate_costs.py`: fresh weekend snapshot `spread = 90` points exceeded ceiling `46` (`swaps -53.6/29.2` within `114.6`).
- `20261205-xtiusd-h1-ea31337-pinbar-001`: froze costs (`spread 6 pts`, `swaps 46.5/-92.3`), passed compile through IS (`net -72.21 USD`, `PF 0.98`, `173` trades, `DD 10.54%`), then ended `NEEDS_DECISION` (`ProcessLaunchError: owned market-data API could not initialize`, exit `1`, 0 OOS spent).
- Operator authorization (verbatim): `"ok para XAUUSD Y XTIUSDD... CUADNO TERMINES GBPUSD Y USDJPY"`
  - Authorizes launching `20261205-xauusd-h1-ea31337-pinbar-002` (observation ceiling updated to `90` points for Pinbar XAUUSD only before any XAUUSD campaign/result exists; EA06 incremental stress `0–23 pts` / `0–57.30 USD/lot/night` and swap ceiling `114.60` unchanged) and `20261205-xtiusd-h1-ea31337-pinbar-002` (clean technical retry with `prior_family_policy: "allow"`, unchanged EA06 costs/ceilings `6/129.70`) after GBPUSD and USDJPY complete.
- Follow-up operator authorization (verbatim): `"si, luego USDJPY"` — authorizes `20261205-usdjpy-h1-ea31337-pinbar-002` (clean technical retry of `USDJPY-001` with `prior_family_policy: "allow"`, unchanged EA06 costs/ceilings `16/37`) after `XTIUSD-002`.

### L8 — Final H1 cross-market batch closure (`v-7ff03bf494ad6f9295a1a279820e1c7b`)

All 4 requested H1 cross-market assets completed using the exact registered version `v-7ff03bf494ad6f9295a1a279820e1c7b` / manifest `754afc78ee01c6bb74fe6d003adf90831b78ebbda6c8f59e3f4f928368d3b949`:

- **GBPUSD H1 (`-001`):** **REJECTED** at `oos` (`oos:failed` under professional v4; OOS spent). Passed optimization, sensitivity, walk-forward, Monte Carlo (`profit_p10 = +183.04 USD`), and Model 4 winner revalidation. IS base: `+171.18 USD`, PF `1.06`, `191` trades, DD `4.54%`, win `50.8%`. Final OOS: `+128.10 USD`, PF `1.40`, `34` trades, DD `0.76%`, win `64.71%` — failed `profitable_subperiod_fraction_below_minimum` (< 0.60) and `significance_crosses_breakeven` (95% CI `[48.64%, 80.77%]` crosses breakeven `56.62%`).
- **XAUUSD H1 (`-002`, authorized 90-pt weekend spread ceiling, EA06 stress unchanged):** **`INSUFFICIENT_EVIDENCE`** at screening (`NoSelectablePointError: screening grid is not a sufficiently measured finite loss`; 0 OOS spent). IS base: `-682.95 USD`, PF `0.79`, `109` trades, DD `7.39%`, win `50.5%`.
- **XTIUSD H1 (`-002`, authorized technical retry of `-001`):** **`INSUFFICIENT_EVIDENCE`** at `sensitivity` (`InsufficientPointTradesError: OpenLevel -1 produced 18 trades < 30`; 0 OOS spent). Passed optimization; IS base `-72.21 USD`, PF `0.98`, `173` trades, DD `10.54%`, win `50.9%`.
- **USDJPY H1 (`-002`, authorized technical retry of `-001`):** **REJECTED** at `optimization` (`all_points_unprofitable: 0/81 profitable with >= 30 trades`; 0 OOS spent). IS base: `-539.99 USD`, PF `0.90`, `255` trades, DD `15.79%`, win `51.0%`.

Summary across the entire `RTB_EA31337_Pinbar` (`v-7ff03bf494ad6f9295a1a279820e1c7b`) campaign (EURUSD M15/H1 + XAUUSD/XTIUSD/GBPUSD/USDJPY H1): 0 approved, 1 OOS spent (GBPUSD H1, rejected), all others rejected or inconclusive pre-OOS. Cumulative table computed read-only via `backend/var/missions/ea31337_pinbar_cumulative_table.py`.





