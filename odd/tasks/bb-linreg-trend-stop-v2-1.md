# bb-linreg-trend-stop v2.1, H1, five assets

Revise the rejected `bb-linreg-range-stop` EA into the operator-approved v2.1 and run one
unattended mission per asset. Mission files live in the git-ignored `backend/var/missions/`.

## Specs

- **S1 Entry.** Bars are numbered by shift; shift 1 is the last completed bar. All H1.
  - Buy: open(2) < lower BB(50, 2.0) at shift 2, close(1) > SMA200, and
    (close(1) - SMA480) / ATR35 <= 7. Buy stop at LinReg17 endpoint (shift 1) + smallest
    high-low range of the 68 bars from shift 2.
  - Sell: open(2) > upper BB at shift 2, close(1) < SMA200, and
    (SMA480 - close(1)) / ATR35 <= 7. Sell stop at LinReg17 - largest of those ranges.
  - SMA200, SMA480 and ATR35 are simple averages ending at shift 1. No absolute value in
    the distance test: a price on the far side of SMA480 is allowed.
- **S2 Exit and risk.** SL 1.9 x ATR35, TP 5.6%, close after 24 completed bars or Friday
  19h (server), pending order expires after 36 bars, USD 50 risk, one position.
  Everything not named in S1/S2 keeps the v1 behaviour.
- **S3 Approved examples.** Action: every condition holds and price is 3 ATR beyond SMA480
  in the trade direction. No trade: the same, but 9 ATR beyond.
- **S4 Telemetry.** Keep `lot_ok` (from the XTIUSD v3 source) and require `lot_ok: 1.0` in
  both setup examples. Expose the trend and distance conditions so that each executable
  example's conditions fully determine its expected signal, on every asset.
- **S5 Portability.** The EA is never bound to an asset or timeframe. Source mode is
  declared per asset in `assets.json` as exactly `authored` or `library`. EURUSD runs first
  in `authored` mode; USDJPY, XTIUSD, XAUUSD, GBPUSD and AUDCAD reuse its exact published
  version in `library` mode (the stopped GBPUSD EA was never published). A library asset without both
  library arguments is refused and never falls back to authored; library arguments passed to
  an authored asset are ignored.
- **S6 Mission pins.** Same windows, limits, policies, budgets, 3x3 grid (`bb_period`
  40/50/60, `sl_atr_x10` 15/19/23), sensitivity and Monte Carlo criteria as v1. Same approved
  costs per asset: `assets.json` for GBPUSD, USDJPY, XTIUSD, XAUUSD and AUDCAD, and the
  `20261228-eurusd-h1-bb-linreg-range-003` mission for EURUSD. One OOS look per asset.
  SP500 is refused. The per-asset integer `attempt` (default 1) comes from
  `assets.json`. Prior-family policy stays `stop` by default for every asset; only an asset
  with a valid recorded `prior_family_approval` uses `prior_family_policy: "allow"` (GBPUSD),
  and `prior_family_unverified_policy` does not change. Client polling uses `max_polls` 3600
  at the unchanged 15 s interval (54,000 s), outlasting the 46,800 s campaign limit.
  Run order: EURUSD authored, then USDJPY, XTIUSD, XAUUSD, then GBPUSD -002, then AUDCAD -001.
- **S7 Identifiers.** Strategy `20261229-bb-linreg-trend-stop`, revision `v2.1`; missions
  `20261229-<symbol>-h1-bb-linreg-trend-<attempt:03d>` and candidates
  `20261229-<symbol>-h1-bb-linreg-trend-c<attempt:03d>`. EURUSD, USDJPY, XTIUSD, XAUUSD and
  AUDCAD use `-001`/`-c001`; GBPUSD uses `-002`/`-c002`.

## Tasks

- [x] T1 (S1-S7) EA source, mission generator and tests. Route: gentle-ai-worker.
- [x] T2 (S5, S6) EURUSD mission in `authored` mode, then publish the EA version. Route: parent runs.
- [x] T3 (S5, S6) USDJPY, XTIUSD, XAUUSD, then GBPUSD -002 missions in `library` mode, one at a time. Route: parent runs.
- [x] T4 Report v1 against v2.1. Route: parent.
- [x] T5 (S5, S6, S7) AUDCAD -001 mission in `library` mode; SP500 remains refused. Route:
  parent runs.

## Log

- L1 (operator): "V2 según los resultados de v1 y run en todos los activos en mención"
- L2 (operator): "Arregla lo que no paso la v2"
- L3 (operator, 2026-12-29): selected "Correr la V2.1 en los cinco activos": "Apruebo las
  reglas v2.1 mostradas, los mismos costos ya aprobados para cada activo y una mirada OOS por
  activo: GBPUSD, EURUSD, USDJPY, XTIUSD y XAUUSD en H1. Unas 5 a 16 horas de MT5, más la
  preparación."
- L4: offline simulation of v2.1, net USD over five assets: 2020-2021 +102; 2022-01 to 2024-10
  +1026; 2024-11 to 2025-10 +58 (61 trades). OOS 2025-11 to 2026-08 not looked at.

- L5 (operator, 2026-12-30): GBPUSD mission `20261229-gbpusd-h1-bb-linreg-trend-001`
  stopped for a technical reason after 3 of 9 screening points: the MT5 session opened and
  never logged an authorization, and the client hit `max_polls` 720 x 15 s = 3 h. It cannot
  be resumed, its EA was never published, and no OOS result was recorded. Approved repeat
  (recorded at 2026-12-30T07:00:42Z; the answer came shortly before this recording time):
  - Question: "GBPUSD V2.1 se cortó por una falla técnica en el punto 4 de 9, sin resultado OOS registrado, y no se puede retomar. ¿La repito desde cero, con las mismas reglas, costos y una única mirada OOS? Te pregunto porque la corrida cortada ya midió esta estrategia: base +363,75 USD y tres puntos con ganancia."
  - Answer: "Sí, repetir GBPUSD desde cero (recomendado)"
  - Option description: "Misión nueva -002, idéntica. No se ajusta nada según lo ya medido. Va al final, después de los otros cuatro activos."
  Changes: `max_polls` 3600 with 15 s polling (54,000 s > 46,800 s campaign limit);
  per-asset `attempt` (GBPUSD 2 -> `-002`/`-c002`, others default 1 -> `-001`/`-c001`);
  per-asset source mode (EURUSD authored, GBPUSD/USDJPY/XTIUSD/XAUUSD library);
  `prior_family_policy` stays `stop` except GBPUSD `allow` via the recorded
  `prior_family_approval`; `prior_family_unverified_policy` unchanged. Run order: EURUSD
  authored, then USDJPY, XTIUSD, XAUUSD, then GBPUSD -002.
- L6 (evidence, 2026-12-30): batch closed with 0 approvals and 0 OOS looks. Library version
  `v-a393866e443c5de2627532b168227c6f`, qualified by one operator-authorized post-mint smoke.
  EURUSD -001 no verdict (26 of 30 trades, sensitivity); USDJPY -001 no verdict (28 of 30,
  sensitivity); XTIUSD -001 REJECTED at sensitivity; XAUUSD -001 stopped at smoke (27 of 30);
  GBPUSD -002 no verdict (25 of 30, sensitivity). Swap rates applied by the tester differed
  between run days: GBPUSD -001 and -002 have identical deals, but total swap was
  USD -93.03 vs USD -7.77.
- L7 (operator, 2026-12-30T23:40:38Z; the answer came shortly before this recording time):
  AUDCAD H1 approved with the same V2.1 rules, USD 50 risk, the same dates as the other
  assets, and one OOS look (2025-11 to 2026-08) only if all prior stages pass. SP500
  excluded as not viable (real-tick history starts 2023-03-25; offline simulation gives 10
  trades 2023-04..2024-10).
  - Question: "¿Apruebas AUDCAD H1 con la V2.1 sin cambios, riesgo de USD 50, las mismas
    fechas que los otros activos y estos costos? Costos extra máximos para Monte Carlo:
    spread 6,0 puntos y swap USD 3,3 por lote y noche (50% de lo observado: 12 puntos y USD
    6,55). Comisión: 2,5 AUD por lote y orden, supuesta por la tarifa de los otros pares de
    divisas; la verifico antes de correr."
  - Answer: "Sí, con una mirada OOS (recomendado)"
  - Option description: "Aprueba reglas, costos y una única mirada OOS (2025-11 a 2026-08)
    si pasa todas las etapas previas. Unas 1 a 3 horas en la laptop."
  - Question: "¿Qué hacemos con SP500, si lo esperable es que no llegue a 30 operaciones?"
  - Answer: "No correrlo (recomendado)"
  - Commission check: help.darwinex.com/execution-costs states about 0.005% of nominal in
    the base currency for forex, i.e. 2.5 AUD per lot per order.
- L8 (evidence, 2026-12-30): AUDCAD mission `20261229-audcad-h1-bb-linreg-trend-001`
  REJECTED at classic walk-forward: `max_fold_profit_share: observed 0.7274; limit <= 0.5`.
  Compile, static, smoke, semantic, optimization and sensitivity passed. IS base
  (2022-01-01 to 2024-10-31): net USD 276.30, PF 1.29, 44 trades, max DD 4.34%. Grid
  (2022-01-01 to 2025-10-31): 5 of 9 points profitable; selected bb_period 50,
  sl_atr_x10 23. Fold nets: 307.98, -31.73, -36.65, 12.49, 102.95. No OOS result, 0 OOS
  looks spent. V2.1 total: 6 assets, 0 approvals, 0 OOS looks. SP500 not run.
