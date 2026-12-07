# EA31337 Stochastic — EURUSD M15 and H1
Research preparation and evaluation of one portable EA version in two isolated unattended missions.
The M15 RUN authors and registers the EA once; the H1 RUN reuses that exact library version.
Template: odd/tasks/ea31337-pinbar.md, odd/tasks/ea31337-dema.md, odd/tasks/ea31337-mfi.md, odd/tasks/ea31337-rsi.md and backend/var/missions/ea31337_pinbar_*.{sh,py} (same operator flow).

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

> Estrategia en lenguaje natural/o referencia a EA de la biblioteca (http://localhost:5183/strategies): ### 7) RTB_EA31337_Stochastic
>
> - **Inputs:** K8, D12, slowing12, MODE_EMA, LOW/HIGH, `open_method=0`, `level=24`; filtro apertura0; tick32.
> - **BUY:** mínimo de línea principal en cuatro observaciones `<26`, `main[0]>signal[0]`, tanto main como signal ascendentes, crecimiento del signal sobre 3 barras `>2.4%`.
> - **SELL:** máximo de principal en 4 observaciones `>74`, `main[0]<signal[0]`, ambas descendentes y variación porcentual del signal bajo el umbral de método `IsDecByPct(2.4)`.
> - **SALIDAS:** inversa con método/nivel de cierre `0/24`.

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

- T1 [S1-S2,S4] Done — Upstream verification, prior-family check (0 measured across 666 DBs / 688 cross-sources), portable EA authoring (`ea31337_stochastic.mq5`), offline preflight tests (4 passed, ruff clean), and M15/H1 preparation.
- T2 [S1-S3] Blocked (technical `NEEDS_DECISION`) — M15 unattended mission (`20261206-eurusd-m15-ea31337-stochastic-001`) passed compile through IS and 36/81 staged points, then stopped on dispatch 37 with `ProcessLaunchError` (`IPC recv failed` -> `owned terminal lease verification failed`; 0 OOS spent; L3).
- T3 [S1-S2] Done — Exact local version registered and qualified from M15 (`v-38ee319936d62beca32ef6a25729bee2`, manifest `eb9e0b9d5a6ed33a12c901510d974e92674e67041b862673c8b314ee5f802e1c`) and bound unchanged to H1.
- T4 [S1-S3] Blocked (technical `NEEDS_DECISION`) — H1 library-reuse mission (`20261206-eurusd-h1-ea31337-stochastic-001`) passed compile through IS and 48/81 staged points, then stopped on dispatch 49 with `ProcessLaunchError: owned terminal lease verification failed` (0 OOS spent; L4).
- T5 [S5] Done — Cumulative table script (`backend/var/missions/ea31337_stochastic_cumulative_table.py`, ruff clean) and closure report delivered.

## Log

### L1 — Upstream verification (EA31337)

- `EA31337/Strategy-Stochastic` (`master` @ `c4e212c3b5e91cbbbaa82b7b2a2f26e995b12284`), `Stg_Stochastic.mqh`:
  - `Stochastic_Indi_Stochastic_KPeriod = 8`, `DPeriod = 12`, `Slowing = 12`, `MA_Method = MODE_EMA` (1), `Price_Field = STO_LOWHIGH` (0), `Shift = 0`.
  - `SignalOpenMethod = 0`, `SignalOpenLevel = 24`, `SignalOpenFilterMethod = 0`, `SignalOpenFilterTime = 3`, `SignalCloseMethod = 0`, `SignalCloseLevel = 24`, `TickFilterMethod = 32`, `MaxSpread = 4.0`, `OrderCloseLoss = 80`, `OrderCloseProfit = 80`, `OrderCloseTime = -30`.
  - `SignalOpen(BUY)`: `GetMin(_shift, 4) < 50 - _level`, `signal < main`, `IsIncreasing(1, LINE_MAIN, _shift)`, `IsIncreasing(1, LINE_SIGNAL, _shift)`, `IsIncByPct(_level / 10, LINE_SIGNAL, _shift, 3)`.
  - `SignalOpen(SELL)`: `GetMax(_shift, 4) > 50 + _level`, `signal > main`, `IsDecreasing(1, LINE_MAIN, _shift)`, `IsDecreasing(1, LINE_SIGNAL, _shift)`, `IsDecByPct(_level / 10, LINE_SIGNAL, _shift, 3)`.
  - `Strategy::SignalClose(_cmd, method, level)` delegates to `SignalOpen(NegateOrderType(_cmd), method, level)`.
- `EA31337/EA31337-classes` (`dev` @ `b43f9905dfe8c06118ac229773995578d0e13cb3`), `IndicatorData.mqh` L219–388 and `Math.h` L78–89:
  - `IsIncByPct(_pct, mode, _shift, 3)`: `Math::ChangeInPct(entry[_shift + 3][mode], entry[_shift][mode], true) > _pct`.
  - `IsDecByPct(_pct, mode, _shift, 3)`: `Math::ChangeInPct(entry[_shift + 3][mode], entry[_shift][mode], true) < _pct` (literal positive threshold `< +2.4` at default level 24, not `< -2.4`).
  - `Math::ChangeInPct(v1, v2, true)`: `0` when `v1==0 && v2==0`, `1` when exactly one is `0`, else `(v2 / v1) - 1`; signed `+fabs` if `v2 > v1` else `-fabs`; multiplied by `100`.
  - Note: upstream `IndicatorData::GetMin/GetMax` scans all `_max_modes` (`main` and `signal`), whereas S2 explicitly specifies `mínimo de línea principal en cuatro observaciones <26` and `máximo de principal en 4 observaciones >74`. The authored EA follows S2 explicitly (min/max of `main[0..3]`).

### L2 — Prior-art check and interpretation decisions (`rtb-ea31337-stochastic` rev1)

- Prior check read-only across 666 local DBs and 688 cross-sources (`config/final-results-sources.json`): 0 prior attempts, 0 measured, 0 unverified sources.
  - M15 fingerprint: `ed644f32a19b3ed15a23031b87bacbe3abdf9c7e1b12d830d41cce8d30bb8654`
  - H1 fingerprint: `977ca347b5a9c427ed0dc204dce9bd39b8941b6bebeaeaae899c734e2655d0a3`
- Mode `desatendido`; OOS spend pre-authorized by S1; capital 10,000 USD; professional OOS policy (`funnel-v1`), screening disabled.
- Costs: reused unchanged the previously authorized EURUSD incremental cost scenario (`spread_extra 0–4 points`, `swap_extra 0–8.40 USD/lot/night`, ceilings `4 / 8.4`, reference `20261202-eurusd-m15-ea31337-rsi-003/evidence/cost-policy-freeze.json`), admitted against fresh `research_01` / `Darwinex-Demo` Doctor captures before each mission with automatic refusal on mismatch.
- Closed-bar shift preservation: evaluates once per new chart bar on `_Symbol` / `PERIOD_CURRENT`; reads `iStochastic` buffer 0 (`main`) and buffer 1 (`signal`) on MT5 shifts `1..4` (series indices `0..3`), `KPeriod=8`, `DPeriod=12`, `Slowing=12`, `MODE_EMA`, `STO_LOWHIGH`.
- Risk and exits: one own position, 80-pip broker SL/TP, 30-bar time exit, 4-pip max spread filter, USD 50 projected initial price-stop risk via `Risk_LotForCashRisk`, conservative close on unknown entry age after restart.
- Grid (81 pts): `KPeriod` {6, 8, 10} (sensitivity step 2, [4, 12]) x `OpenLevel` {20, 24, 28} (sensitivity step 4, [16, 32]) x `CloseLossPips` {40, 80, 120} (sensitivity step 20, [20, 140]) x `CloseTimeBars` {20, 30, 40} (sensitivity step 10, [10, 50]). Fixed: `DPeriod=12`, `Slowing=12`, `StochMaMethod=1`, `StochPriceField=0`, `CloseLevel=24`, `CloseProfitPips=80`, `MaxSpreadPips=4.0`, `RiskUsd=50.0`.
- Source hashes: SHA-256 `e9db3364d694e04295d447acb8bb56777869d26c81875d5e2d7b6db769be1e8a`, git blob `4f7bd549e52cf2cd963aba5546a03ff4f41d0795`. Offline tests (`backend/tests/test_ea31337_stochastic_preparation.py`): 4 passed, `ruff` clean.

### L3 — M15-001 technical stop (`NEEDS_DECISION`, 0 OOS spent)

- Mission `20261206-eurusd-m15-ea31337-stochastic-001`, candidate `20261206-eurusd-m15-ea31337-stochastic-c001`, ran under Git Bash (`TokenOwner == TokenUser`).
- Fresh `research_01` / `Darwinex-Demo` profile `4e04c7f7b27f...` (`2026-12-06T15:58:15.419969Z`): `spread 4 pts`, `swaps -8.2 / 1.2`, all 7 real-tick windows covered (`0` missing ranges), approved EURUSD incremental scenario frozen unchanged.
- Passed `compile` (`0` diagnostics), `static` (`0` findings), `smoke` (`1,976` trades), `semantic` (`VERIFIED`: `eligible-long=849`, `eligible-short=1127`, `no-raw-long=88508`, `no-raw-short=88508`, `0` structural violations), `mint`, `generation`, and base `in-sample` (`BACKTESTED`).
- Base IS (`10,000 USD`, default params `K8/D12/Slow12/Open24/SL80/TP80/Time30`): net `-2,740.38 USD`, PF `0.80`, return/DD `-0.94`, `1,976` trades / `3,952` deals, max DD `2,928.32 USD` (`28.95%`), stagnation `1,339.87` days, expected payoff `-1.39 USD`, win rate `49.85%`, avg win `11.23` / avg loss `-13.17 USD`, final balance `7,259.62 USD`, traded `2022-01-03 07:45:00..2025-10-30 23:59:59`.
- Stopped technically during Model 1 screening after `36/81` completed staged outcomes (`0/36` profitable, range `-5,217.17` to `-204.68 USD`), failing on dispatch `37` with `ProcessLaunchError`: `owned market-data transient session recovery exhausted (symbol='EURUSD', start=2023-02-08T00:00:00Z, end=2023-03-11T00:00:00Z, timeframe=1, attempts=1, provider_error=code=-10002, message='IPC recv failed', reconnect_attempts=1, reconnect_error='owned terminal lease verification failed')` at `backend/src/rtb/tester/process.py:2065` during `bar_probe("post")`.
- Outcome: `NEEDS_DECISION` (`technical_execution_failure`), `0` OOS spent. Not an economic rejection; retry requires operator Decision 4 authorization (`prior_family_policy: "allow"`).

### L4 — Exact version registration and H1-001 technical stop (`NEEDS_DECISION`, 0 OOS spent)

- Registered and qualified exact local version from M15-001: `v-38ee319936d62beca32ef6a25729bee2`, manifest `eb9e0b9d5a6ed33a12c901510d974e92674e67041b862673c8b314ee5f802e1c`, source sha256 `e9db3364d694e04295d447acb8bb56777869d26c81875d5e2d7b6db769be1e8a`.
- Mission `20261206-eurusd-h1-ea31337-stochastic-001`, candidate `20261206-eurusd-h1-ea31337-stochastic-c001`, reused the exact version unchanged. Fresh `research_01` / `Darwinex-Demo` profile `8c9cb4bbd3e6...` (`2026-12-06T17:26:04.722977Z`): `spread 4 pts`, `swaps -8.2 / 1.2`, all 7 real-tick windows covered (`0` missing ranges), approved EURUSD incremental scenario frozen unchanged.
- Passed `compile`, `static`, `smoke`, `semantic`, `mint`, `generation`, and base `in-sample` (`BACKTESTED`).
- Base IS (`10,000 USD`): net `-380.94 USD`, PF `0.95`, return/DD `-0.35`, `543` trades / `1,086` deals, max DD `1,077.30 USD` (`10.72%`), stagnation `1,387.21` days, expected payoff `-0.70 USD`, win rate `52.67%`, avg win `24.35` / avg loss `-27.36 USD`, final balance `9,619.06 USD`, traded `2022-01-03 05:00:00..2025-10-29 18:00:00`.
- Stopped technically during Model 1 screening after `48/81` completed staged outcomes (`6/48` profitable, range `-1,488.87` to `+471.92 USD`), failing on dispatch `49` with `ProcessLaunchError: owned terminal lease verification failed` at `backend/src/rtb/tester/process.py:2065` during `bar_probe("post")`.
- Outcome: `NEEDS_DECISION` (`technical_execution_failure`), `0` OOS spent. Not an economic rejection; paused pending operator decision on tester lease defect vs clean technical retries (`-002`).

### L5 — Tester process-inventory transient retry fix and authorized `-002` retries

- Operator confirmed fixing the tester defect before relaunching `-002` (`"si"`).
- Root cause confirmed from H1 `-001` traceback: `backend/src/rtb/process_inventory.py` (`list_terminal_processes` / `list_processes` / `list_process_names` / `process_info`) failed without retry when Windows PowerShell exited with `returncode == 1` and exact stderr `"Thread failed to start."`, bubbling up through `require_owned_terminal_lease` (`backend/src/rtb/tester/process.py:2065`) as `ProcessLaunchError("owned terminal lease verification failed")`.
- Minimal bounded fix in `backend/src/rtb/process_inventory.py`: `_run_powershell` retries up to 3 attempts total (`0.25s`, `0.50s` backoff) ONLY for exact `returncode == 1` + `stderr.strip() == "Thread failed to start."`, remaining strictly fail-closed on exhaustion and failing fast on attempt 1 for every other exit code, stderr, timeout, OS error, or malformed JSON.
- Verification: `backend/tests/test_process_inventory.py` + `test_m1_identity_retry.py` + `test_owned_process.py` + `test_permissions.py` + `test_tester_backtest.py` + `test_tester_compile.py` + `test_tester_log_retention.py` + `test_ea31337_stochastic_preparation.py` — `353 passed`, `ruff check` clean.
- Clean library-reuse technical retries prepared (`prior_family_policy: "allow"`, `prior_family_unverified_policy: "stop"`, unchanged `v-38ee319936d62beca32ef6a25729bee2` / manifest `eb9e0b9d5a6ed33a12c901510d974e92674e67041b862673c8b314ee5f802e1c`, unchanged EURUSD costs/ceilings `4 / 8.4`, fresh Doctor capture required):
  - `20261206-eurusd-h1-ea31337-stochastic-002` (`ea31337_stochastic_run_h1_002.sh`)
  - `20261206-eurusd-m15-ea31337-stochastic-002` (`ea31337_stochastic_run_m15_002.sh`)

### L6 — H1 `-002` technical stop and host virtual-memory exhaustion root cause

- Mission `20261206-eurusd-h1-ea31337-stochastic-002` (`v-38ee319936d62beca32ef6a25729bee2`) passed fresh profile capture (`spread 4 pts`, `swaps -8.2 / 1.2`), compile, static, smoke, semantic, mint, and base IS (`net -380.94 USD`, `PF 0.95`, `543` trades, `DD 10.72%`, identical to `-001`), then stopped in `pin` (`read_owned_m1_identity`) after 11 minutes with `NEEDS_DECISION` (`ProcessLaunchError`: `code=-10002, 'IPC recv failed'` -> `reconnect_error='owned terminal lease verification failed'`; `0` OOS spent).
- Confirmed system-level root cause (read-only host diagnostics + MT5 terminal log `C:\MT5\Research-01\logs\20261206.log`):
  - At `14:27:14.857`, MT5 logged **`0 / 63 Gb memory`**.
  - `Win32_OperatingSystem`: `63.8 GB` physical (`6.6 GB` free), `123.3 GB` virtual commit limit (`4.7 GB` free — ~96% committed).
  - Foreign `python.exe` processes (`94` instances totaling `78.9 GB` commit) are exhausting the host commit limit, led by:
    - `PID 166856` (`46.99 GB` commit / `32.03 GB` WS): `RTB-Flow-v1.0` Orca `nautilus-1231` pytest (`test_build_cache_nautilus_cli_honesty.py`, started `14:15:30`).
    - `PID 450580` (`14.67 GB` commit): `RTB-MT5\.worktrees\run-trade-metrics` pytest (started `12:54:03`).
- Under commit-charge exhaustion, Windows refuses new thread stacks (`powershell.exe` `Thread failed to start.`) and MT5 IPC stalls (`-10002 IPC recv failed`). Per project safety rules, foreign processes were not terminated.
- `M15 -002` was intentionally held back until host memory pressure is cleared.

### L7 — H1 `-003` economic closure (`REJECTED` at `sensitivity`, 0 OOS spent)

- Mission `20261206-eurusd-h1-ea31337-stochastic-003`, candidate `20261206-eurusd-h1-ea31337-stochastic-c003`, reused exact version `v-38ee319936d62beca32ef6a25729bee2` / manifest `eb9e0b9d5a6ed33a12c901510d974e92674e67041b862673c8b314ee5f802e1c` cleanly after host memory clearance and the `process_inventory.py` fix.
- Fresh `research_01` / `Darwinex-Demo` profile `4e4647cca7c3...` (`2026-12-06T19:56:47.909286Z`): `spread 4 pts`, `swaps -8.2 / 1.2`, all 7 real-tick windows covered (`0` missing ranges), approved EURUSD incremental scenario frozen unchanged.
- Passed `compile`, `static`, `smoke`, `semantic`, `mint`, `generation`, base `in-sample`, and `optimization` (`81/81` completed without technical failures; `9/81` profitable).
  - Shortlist: (1) `KPeriod=6, OpenLevel=24, CloseLossPips=40, CloseTimeBars=40` (`+471.92 USD`, PF `1.04`, `509` trades, DD `924.20 USD` / `8.41%`, objective `0.510625`); (2) `KPeriod=10, OpenLevel=24, CloseLossPips=120, CloseTimeBars=40` (objective `0.205755`).
- Ended **REJECTED** at `sensitivity` (exit `3`, economic rejection, `0` OOS spent): `robust_point_fraction = 0.125` (only `3/8` neighbors profitable: `KPeriod=4: +545.96`, `CloseTimeBars=30: +44.80`, `CloseTimeBars=50: +144.80`; negative neighbors: `KPeriod=8: -753.36`, `OpenLevel=20: -724.42`, `OpenLevel=28: -0.93`, `CloseLossPips=20: -1,455.18`, `CloseLossPips=60: -31.59`).
- Base IS (`10,000 USD`): net `-380.94 USD`, PF `0.95`, return/DD `-0.35`, `543` trades / `1,086` deals, max DD `1,077.30 USD` (`10.72%`), stagnation `1,387.21` days, expected payoff `-0.70 USD`, win rate `52.67%`, avg win `24.35` / avg loss `-27.36 USD`, final balance `9,619.06 USD`, traded `2022-01-03 05:00..2025-10-29 18:00`.
- Next: `20261206-eurusd-m15-ea31337-stochastic-002` scheduled automatically for `18:22 America/New_York` after the `16:45–18:20` broker rollover guard closes.

### L8 — M15 `-002` pre-mint log-rollover stop and M15 `-003` launch

- Mission `20261206-eurusd-m15-ea31337-stochastic-002` passed fresh profile capture, cost freeze, compile, static, smoke, and semantic (`VERIFIED`: `849` long, `1,127` short, `88,508` no-raw, `0` violations), then failed pre-mint at `freeze_and_mint` (`GenerationConfigError: diagnostic capture refused: incomplete or changed log (log identity changed)`): `Agent-127.0.0.1-3000\logs\20261206.log` crossed ~1 GiB and MetaTester replaced it mid-capture (`0` candidates minted, `0` IS backtests, `0` OOS spent).
- Under quiet-terminal check (`0` running `terminal64`/`metatester64`), invoked `rtb.tester_log_retention.rotate_oversized_current_logs` (rotated `Tester\logs\20261206.log` at `988.9 MB` to `20261206-rtb-rotated-183024051063.log`, `0` failures).
- Prepared and launched clean technical retry `20261206-eurusd-m15-ea31337-stochastic-003` (`ea31337_stochastic_run_m15_003.sh`), reusing exact version `v-38ee319936d62beca32ef6a25729bee2`.

### L9 — M15 `-003` cost-freeze refusal (0 campaigns, paused for operator decision)

- Mission `20261206-eurusd-m15-ea31337-stochastic-003` paused before campaign creation (`0` campaigns, `0` backtests, `0` OOS spent) at `validate_costs.py`:
  - `REFUSED: fresh spread 5 / swaps -8.2/1.2 exceed the approval ceilings 4/8.4; a new approval is required` (Sunday early Asian session, `18:36 America/New_York`).
- Per S4 and operator protocol, ceilings were NOT altered automatically; paused pending operator decision.

### L10 — Operator request: cross-market H1 batch (`XAUUSD`, `XTIUSD`, `GBPUSD`, `USDJPY`)

- Operator stopped `20261207-eurusd-m15-ea31337-stochastic-001` (cancelled during Doctor before campaign creation; `0` campaigns, `0` backtests, `0` OOS) and requested verbatim: `"deten y corre run XAUUSD, XTIUSD, GBPUSD, USDJPY 1h"`.
- Prepared four isolated H1 library-reuse missions in requested order (`20261207-{xauusd,xtiusd,gbpusd,usdjpy}-h1-ea31337-stochastic-001`), reusing unchanged `v-38ee319936d62beca32ef6a25729bee2` / manifest `eb9e0b9d5a6ed33a12c901510d974e92674e67041b862673c8b314ee5f802e1c`.
- Same IS/OOS windows (`2022-01-01..2025-10-31` / `2025-11-01..2026-08-30`), USD 10,000 capital, USD 50 risk, Monte Carlo policy (`25% / 1% / 75% / 5%`), 81-point grid, unattended `funnel-v1` `professional` policy, disabled screening, OOS pre-authorized, `prior_family_policy: "stop"`, `prior_family_unverified_policy: "stop"`.
- Costs reuse the previously authorized EA06 per-asset incremental scenarios and ceilings (`XAUUSD 46/114.60`, `XTIUSD 6/129.70`, `GBPUSD 19/7.8`, `USDJPY 16/37`), admitted against fresh `research_01` Doctor captures before each mission with automatic refusal on mismatch (`0` campaigns).
- Offline preflight passed for all four (`ea31337_stochastic_batch_preflight.py`, `ruff` clean). Batch launched via `ea31337_stochastic_asset_batch_h1.sh` under Git Bash (`prior_check.py --period H1` runs per symbol before each mission).

### L11 — Cross-market H1 batch closure (`v-38ee319936d62beca32ef6a25729bee2`)

Batch ran overnight (`00:07–09:35 UTC`, `9h27m51s`) with zero technical failures across all three executed assets (`0` OOS spent; `0` approved):

- **XAUUSD H1 (`20261207-xauusd-h1-ea31337-stochastic-001`)**: paused before campaign creation (`0` campaigns, `0` backtests, `0` OOS) at `validate_costs.py`: fresh Sunday-evening spread `49` points exceeded EA06 ceiling `46` (swaps `-53.6 / 29.2` within `114.6`).
- **XTIUSD H1 (`20261207-xtiusd-h1-ea31337-stochastic-001`)**: **REJECTED** at `optimization` (`all_points_unprofitable`: `0/81` profitable with >= 30 trades; best `-533.92`, worst `-5,800.24 USD`; `0` OOS spent). Fresh cost capture `2026-12-07T00:24:28Z`: `spread 6 pts`, `swaps 46.5 / -92.3` (ceilings `6 / 129.7`). Base IS (`10,000 USD`): net `-2,721.75 USD`, PF `0.81`, return/DD `-0.90`, `565` trades / `1,130` deals, max DD `3,026.19 USD` (`30.26%`), stagnation `1,392.61` days, payoff `-4.82`, win rate `45.13%`, avg win `47.60` / avg loss `-45.96 USD`, final balance `7,278.25 USD`, traded `2022-01-04 10:00..2025-10-24 14:33`.
- **GBPUSD H1 (`20261207-gbpusd-h1-ea31337-stochastic-001`)**: **REJECTED** at `sensitivity` (`0` OOS spent): `profitable_neighbor_fraction = 0.5 < 0.8`, `median_neighbor_net_profit = -10.635 < 52.185`, `p25_neighbor_net_profit = -115.15 < 0` (`robust_point_fraction = 0.25`). Optimization passed with `3/81` profitable points (best `KPeriod=6, OpenLevel=28, CloseLossPips=120, CloseTimeBars=40`, net `+104.37` / `+112.70 USD`). Fresh cost capture `2026-12-07T03:29:47Z`: `spread 7 pts`, `swaps -3.7 / -3.5` (ceilings `19 / 7.8`). Base IS (`10,000 USD`): net `-533.93 USD`, PF `0.94`, return/DD `-0.46`, `554` trades / `1,108` deals, max DD `1,153.14 USD` (`10.86%`), stagnation `896.47` days, payoff `-0.96`, win rate `51.99%`, avg win `28.84` / avg loss `-31.95 USD`, final balance `9,466.07 USD`, traded `2022-01-05 01:00..2025-10-29 21:39`.
- **USDJPY H1 (`20261207-usdjpy-h1-ea31337-stochastic-001`)**: **REJECTED** at `sensitivity` (`0` OOS spent): `profitable_neighbor_fraction = 0.375 < 0.8`, `median_neighbor_net_profit = -141.07 < 282.62`, `p25_neighbor_net_profit = -619.8875 < 0` (`robust_point_fraction = 0.25`). Optimization passed with `7/81` profitable points (best `KPeriod=8, OpenLevel=20, CloseLossPips=40, CloseTimeBars=30`, net `+565.24 USD`). Fresh cost capture `2026-12-07T06:51:01Z`: `spread 8 pts`, `swaps 8.4 / -18.4` (ceilings `16 / 37`). Base IS (`10,000 USD`): net `-1,252.47 USD`, PF `0.90`, return/DD `-0.62`, `615` trades / `1,230` deals, max DD `2,036.09 USD` (`20.36%`), stagnation `1,397.90` days, payoff `-2.04`, win rate `48.62%`, avg win `37.10` / avg loss `-37.11 USD`, final balance `8,747.53 USD`, traded `2022-01-03 14:00..2025-10-29 21:37`.

Cumulative table projected read-only via `backend/var/missions/ea31337_stochastic_cumulative_table.py`.
