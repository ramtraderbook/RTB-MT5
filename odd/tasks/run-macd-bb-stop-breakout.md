# Family Closure: rtb-macd-bb-stop-breakout (v1 & v2)

## Scope

- **EA Family:** `rtb-macd-bb-stop-breakout` — generic MQL5 EAs (`_Symbol`, `PERIOD_CURRENT`; no hardcoded symbol, timeframe, or date literals), adapted from the Brent H1 two-layer breakout strategy: MACD `(24, 26, 9)` Main vs. Signal cross + Setup Bollinger Bands `(83, 2.1, PRICE_CLOSE)` safe-zone filter (`Open[1] < Upper` for long, `Open[1] > Lower` for short) + Entry Bollinger Bands `(101, 2.66)` Buy Stop / Sell Stop pending order valid for `22` bars with replacement allowed, `max_positions=1`, `SL = 2.1 * ATR(25)`, Friday forced exit at `>= 19:00`.
  - **`v1` (literal fixed-pip TP):** Preserves the fixed profit target `pt_pips=90`.
  - **`v2` (portable ATR-scaled TP):** Replaces the fixed-pip TP with `TP = 4.2 * ATR(25)` (`tp_atr_x10=42`) for cross-asset and multi-digit portability.
- **Markets Evaluated:**
  - `v1`: `EURUSD` (`M15`, `H1`), `XTIUSD`, `XAUUSD`, `GBPUSD`, `USDJPY` (`M15`) — `6` executed runs plus `2` retained pre-eval/tech-stop directories (`GBPUSD M15 -001`, `USDJPY M15 -001`). `SP500` was excluded because no local ticks exist on `Research-01` under `Darwinex-Demo`.
  - `v2`: `EURUSD`, `USDJPY`, `GBPUSD`, `XTIUSD`, `XAUUSD` on both `M15` (`5` executed runs) and `H1` (`5` executed runs) — `10` executed runs total.
- **Windows & Sizing:** IS `2022-01-01` to `2025-10-31` (`validation 2024-11-01` to `2025-10-31`), OOS `2025-11-01` to `2026-08-30`, USD `50` initial price-stop risk before costs on USD `10,000` simulated capital.
- **Monte Carlo & Pipeline Pins:** `desatendido`, `funnel-v1`, `real-ticks-only` (`0` missing minutes), `Darwinex-Demo` (build `6410`), `oos_promotion_policy: professional` (v4), `1000` MC simulations (`P95 DD <= 25%`, `P10 >= 1%`, ruin `75% / <= 5%`), full `3x3` two-axis optimization grids (`max_grid_points=9`, `selection="full"`, `zone-median-v2` radius `0.5`: `v1` `entry_bb_dev_x100 {236,266,296}` x `pt_pips {60,90,120}`; `v2` `entry_bb_dev_x100 {236,266,296}` x `tp_atr_x10 {32,42,52}`), `distribution-oat-v1` / `distribution-v1` sensitivity (`0.80` / `0.50`; `v1`: `dev ±15, pt ±15, sl ±3`; `v2`: `dev ±15, tp_atr_x10 ±5, sl_atr_x10 ±3`), WF `6` folds on `M15` and `5` folds on `H1` (`230d`, `10` trades, `0.60` / `0.50`).

## Qualified Strategy Library Versions

Both revisions are registered and technically qualified (`qualified = true`, `eligible_for_compatibility_execution = true`) in the Strategy Library:

| Version | Library Strategy ID | Version ID | Manifest SHA-256 | Status |
| --- | --- | --- | --- | --- |
| v1 | `strategy-20261228-eurusd-m15-macd-bb-stop-v1-001` | `v-fbdbbafed7f9311a662037076480b050` | `c465918c8e367f34e5d4253e89e0a3ba7afd6254008d935d3ed9b541c9f72b14` | qualified |
| v2 | `strategy-20261228-eurusd-m15-macd-bb-stop-v2-001` | `v-b0de709e8ca4b64ca408eaaf1d4d62a9` | `ea9964db2d4ff46becc08111037f472001ffcbfa4269d079c112b6ce360dd4b4` | qualified |

## Campaign Summary (v1)

All table metrics below are the **base in-sample backtest** (`2022-01-01..2025-10-31`, USD `10,000` capital). `6` executed runs, `0` OOS spent, `0` approved.

| Asset | TF | Mission ID | Outcome | Stop Stage | Base IS Net (USD) | PF | Trades | Max DD % | Win Rate | OOS |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| EURUSD | M15 | `20261228-eurusd-m15-macd-bb-stop-v1-001` | REJECTED | sensitivity | -3,136.33 | 0.78 | 337 | 35.33% | 17.80% | — |
| EURUSD | H1 | `20261228-eurusd-h1-macd-bb-stop-v1-001` | INSUFFICIENT_EVIDENCE | walkforward (fold 0: 9 < 10) | +1,020.57 | 1.33 | 100 | 3.68% | 36.00% | — |
| XTIUSD | M15 | `20261228-xtiusd-m15-macd-bb-stop-v1-001` | REJECTED | monte-carlo | -256.62 | 0.97 | 305 | 11.17% | 39.02% | — |
| XAUUSD | M15 | `20261228-xauusd-m15-macd-bb-stop-v1-001` | REJECTED | sensitivity | -262.86 | 0.90 | 382 | 4.97% | 86.91% | — |
| GBPUSD | M15 | `20261228-gbpusd-m15-macd-bb-stop-v1-001` | TECH_STOP | semantic (log identity changed) | — | — | — | — | — | — |
| GBPUSD | M15 | `20261228-gbpusd-m15-macd-bb-stop-v1-002` | REJECTED | walkforward | -650.40 | 0.95 | 353 | 18.36% | 23.23% | — |
| USDJPY | M15 | `20261228-usdjpy-m15-macd-bb-stop-v1-001` | PAUSED_PRE_EVAL | spread ceiling (18.0 > 16.0) | — | — | — | — | — | — |
| USDJPY | M15 | `20261228-usdjpy-m15-macd-bb-stop-v1-002` | REJECTED | monte-carlo | +2,864.69 | 1.22 | 357 | 9.21% | 26.05% | — |

- **`EURUSD M15` (`-001`, authored, `spread=6.0`, `swap=-7.0/+0.9`, `comm=2.5`):** `2022-01-05..2025-10-29`, Return/DD `-0.8364`, `674` deals, DD `3,749.80 USD`, stagnation `1,280.90d`, payoff `-9.31`, avg win/loss `+183.66/-48.14`, final `6,863.67 USD`. Grid `4/9` profitable; selected `{dev=236, pt=90}` (`+261.93 USD`, PF `1.01`, `496` trades, DD `18.74%`). Rejected at `sensitivity` (`3/6 = 0.50 < 0.80`, `median=-499.62 < 130.965`, `p25=-1,361.02 < 0`).
- **`EURUSD H1` (`-001`, reuse, `spread=5.0`, `swap=-7.0/+0.9`):** `2022-01-12..2025-10-30`, Return/DD `2.6645`, `200` deals, DD `383.03 USD`, stagnation `389.88d`, payoff `+10.21`, avg win/loss `+116.54/-47.30`, final `11,020.57 USD`. Grid `6/9` profitable (`{dev=296, pt=90}`: `+1,055.97 USD`, PF `1.64`, `58` trades, DD `2.52%`); sensitivity `PASS` (`6/6 = 1.00`, `+864.37..+1,087.63`). Stopped cleanly at WF fold 0 (`2022-01-01..2022-10-07`: `9` trades < `10`, `exit_code=4`, `retry-will-not-help`).
- **`XTIUSD M15` (`-001`, reuse, `spread=6.0`, `swap=+36.8/-90.3`, `comm=0.0025`, rollover `[0,1,1,1,1,1,0]`):** `2022-01-10..2025-10-28`, Return/DD `-0.2106`, `610` deals, DD `1,218.25 USD`, stagnation `697.29d`, payoff `-0.84`, avg win/loss `+72.51/-47.38`, final `9,743.38 USD`. Grid `3/9` profitable (`{dev=296, pt=90}`: `+574.20 USD`, PF `1.13`, `167` trades); sensitivity `PASS` (`0.8333`, `6/6` positive); WF `PASS` (`4/6 = 0.67`, share `0.3609`). Rejected at `monte-carlo` (`dd_p95=14.57%`, `ruin=0.0%`, `prob_end_negative=0.411`, `profit_p10=-772.94 / -7.73% < +1.0%`).
- **`XAUUSD M15` (`-001`, reuse, `spread=51.0`, `swap=-55.7/+31.3`, `comm=5.0`):** `2022-01-05..2025-10-27`, Return/DD `-0.5177`, `764` deals, DD `507.74 USD`, stagnation `1,013.52d`, payoff `-0.69`, avg win/loss `+7.36/-47.00` (inverted R:R from `$0.90` TP on 2-digit gold), final `9,737.14 USD`. Grid `1/9` profitable (`{dev=296, pt=120}`: `+51.82 USD`). Rejected at `sensitivity` (`3/6 = 0.50 < 0.80`, `median=-50.09`, `p25=-208.33`).
- **`GBPUSD M15` (`-002`, reuse, `spread=8.0`, `swap=-4.6/-2.6`, `comm=2.5`):** `2022-01-07..2025-10-30`, Return/DD `-0.3382`, `706` deals, DD `1,923.02 USD`, stagnation `1,344.50d`, payoff `-1.84`, avg win/loss `+162.82/-48.72`, final `9,349.60 USD`. Grid `4/9` profitable (`{dev=296, pt=120}`: `+2,691.57 USD`, PF `1.37`, `187` trades, DD `7.62%`); sensitivity `PASS` (`6/6 = 1.00`, `+1,947.03..+2,658.99`). Rejected at `walk-forward` (`4/6 = 0.67 >= 0.60`, `max_fold_profit_share = 0.5367 > 0.50`: `-67.78, +350.49, +382.10, +617.03, -71.33, +1,563.61`).
- **`USDJPY M15` (`-002`, reuse, `spread=7.0`, `swap=+37.5/-88.0`, `comm=2.5`):** `2022-01-03..2025-10-30`, Return/DD `2.2636`, `714` deals, DD `1,265.54 USD`, stagnation `393.84d`, payoff `+8.02`, avg win/loss `+175.92/-48.53`, final `12,864.69 USD`. Grid `9/9` profitable (`{dev=236, pt=60}`: `+4,465.44 USD`, PF `1.23`, `582` trades, DD `10.08%`); sensitivity `PASS` (`6/6 = 1.00`, `+2,529.49..+4,967.80`); WF `PASS` (`6/6 = 1.00`, share `0.3552`). Rejected at `monte-carlo` (`profit_p10=+390.98 / +3.91%`, `profit_p50=+3,254.73`, `ruin=0.0%`, `prob_end_negative=0.066`, `dd_p95=2,501.35 USD / 25.01% > 25.0%` — missed ceiling by USD `1.35`).
- **Retained pre-eval / tech-stop `v1` directories (`0` backtests, `0` OOS):** `20261228-gbpusd-m15-macd-bb-stop-v1-001` (`run_semantic` `GenerationConfigError: log identity changed` from transient MT5 journal rotation, superseded by clean `-002`) and `20261228-usdjpy-m15-macd-bb-stop-v1-001` (`PAUSED_PRE_EVAL`, late-NY rollover spread `18.0 > 16.0` ceiling, superseded by clean `-002` at `spread=7.0`).

## Campaign Summary (v2 — M15)

`5/5` `M15` runs executed cleanly using `v-b0de709e8ca4b64ca408eaaf1d4d62a9` (`28/45` profitable grid cells, `1` OOS spent, `0` approved).

| Asset | TF | Mission ID | Outcome | Stop Stage | Base IS Net (USD) | PF | Trades | Max DD % | Win Rate | Grid (3x3) | OOS |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- |
| EURUSD | M15 | `20261228-eurusd-m15-macd-bb-stop-v2-001` | REJECTED | sensitivity | -2,704.13 | 0.79 | 374 | 28.34% | 30.75% | 3/9 | — |
| USDJPY | M15 | `20261228-usdjpy-m15-macd-bb-stop-v2-001` | REJECTED | monte-carlo | +14.73 | 1.00 | 381 | 16.84% | 35.17% | 8/9 | — |
| GBPUSD | M15 | `20261228-gbpusd-m15-macd-bb-stop-v2-001` | REJECTED | walkforward | -951.58 | 0.92 | 375 | 14.90% | 34.40% | 3/9 | — |
| XTIUSD | M15 | `20261228-xtiusd-m15-macd-bb-stop-v2-001` | REJECTED | OOS | +924.04 | 1.10 | 303 | 7.75% | 37.62% | 5/9 | -425.24 (PF 0.67) |
| XAUUSD | M15 | `20261228-xauusd-m15-macd-bb-stop-v2-001` | REJECTED | walkforward | +733.71 | 1.07 | 351 | 11.49% | 36.75% | 9/9 | — |

- **`EURUSD M15 v2` (`authored`, `spread=4.0`):** Return/DD `-0.9543`, `748` deals, DD `2,833.63 USD`, stagnation `1,397.52d`, payoff `-7.23`, avg win/loss `+92.12/-48.32`, final `7,295.87 USD`. Grid `3/9` profitable (`dev=296`: `+0.36..+389.17`). Rejected at `sensitivity` (`4/6 = 0.67 < 0.80`, `p25=-43.40`).
- **`USDJPY M15 v2` (`reuse`, `spread=7.0`):** Return/DD `0.0076`, `762` deals, DD `1,927.71 USD`, stagnation `532.07d`, payoff `+0.04`, avg win/loss `+96.69/-48.42`, final `10,014.73 USD`. Grid `8/9` profitable (`{dev=236, tp=52}`: `+3,364.03 USD`, PF `1.17`, DD `8.58%`); sensitivity `PASS` (`0.83`); WF `PASS` (`5/6 = 0.83`, share `0.3145`). Rejected at `monte-carlo` (`dd_p95=24.59%`, `ruin=0.0%`, `profit_p10=-133.98 / -1.34% < +1.0%`).
- **`GBPUSD M15 v2` (`reuse`, `spread=6.0`):** Return/DD `-0.6237`, `750` deals, DD `1,525.64 USD`, stagnation `1,092.58d`, payoff `-2.54`, avg win/loss `+91.10/-48.59`, final `9,048.42 USD`. Grid `3/9` profitable (`dev=296`: `+494.49..+1,120.70`); sensitivity `PASS` (`0.83`). Rejected at `walk-forward` (`3/6 = 0.50 < 0.60`, share `0.4887`).
- **`XAUUSD M15 v2` (`reuse`, `spread=51.0`):** Return/DD `0.6089`, `702` deals, DD `1,204.89 USD`, stagnation `710.83d`, payoff `+2.09`, avg win/loss `+88.91/-46.54`, final `10,733.71 USD`. Grid `9/9` profitable (`+109.46..+1,956.70`, PF `1.02..1.16`); sensitivity `PASS` (`0.83`). Rejected at `walk-forward` (`3/6 = 0.50 < 0.60`, share `0.5285 > 0.50`).
- **`XTIUSD M15 v2` (`reuse`, `spread=6.0`) — holdout spent, REJECTED at Final OOS:**
  - **Base IS (`bt=1`, M1, `2022-01-10..2025-10-28`):** `+924.04 USD`, PF `1.10`, Return/DD `1.1141`, `303` trades (`606` deals), DD `829.39 USD` (`7.75%`), stagnation `507.47d`, payoff `+3.05`, WR `37.62%`, avg win/loss `+87.20/-47.01`, final `10,924.04 USD`.
  - **Pre-OOS gates:** Grid `5/9` profitable (`{dev=296, tp=52}`: `+2,028.56 USD`, PF `1.43`, DD `4.47%`); sensitivity `PASS` (`6/6 = 1.00`); WF `PASS` (`5/6 = 0.83`, share `0.2974`); MC `PASS` (`dd_p95=1,095.92 USD / 10.96%`, `profit_p10=+246.27 / +2.46%`, `profit_p50=+1,430.53`, `ruin=0.0%`, `prob_end_negative=0.055`).
  - **Model 4 `winner-revalidation` (`bt=9`, `PASS`, `2022-01-10..2025-10-24`):** `+1,927.57 USD`, PF `1.39`, Return/DD `3.9695`, `169` trades (`338` deals), DD `485.60 USD` (`3.91%`), stagnation `357.89d`, payoff `+11.41`, WR `37.87%`, avg win/loss `+107.59/-46.68`, final `11,927.57 USD`.
  - **Final `OOS` (`bt=10`, `REJECTED` v4, `2025-12-02..2026-08-25`):** `-425.24 USD`, PF `0.67`, Return/DD `-0.5858`, `35` trades (`70` deals), DD `725.90 USD` (`7.05%`), stagnation `194.12d`, payoff `-12.15`, WR `20.00%` (breakeven `27.29%`, 95% CI `6.75%..33.25%`), avg win/loss `+121.39/-44.89`, final `9,574.76 USD`. Failing condition: `net_profit_not_positive` (`search_cost=9`).

## Campaign Summary (v2 — H1)

`5/5` `H1` runs executed cleanly (`20/45` profitable grid cells, `4` REJECTED, `1` INSUFFICIENT_EVIDENCE, `0` OOS spent, `0` approved).

| Asset | TF | Mission ID | Outcome | Stop Stage | Base IS Net (USD) | PF | Trades | Max DD % | Win Rate | Grid (3x3) |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| EURUSD | H1 | `20261229-eurusd-h1-macd-bb-stop-v2-001` | INSUFFICIENT_EVIDENCE | walkforward (fold 0: 9 < 10) | +627.71 | 1.21 | 104 | 3.25% | 40.38% | 6/9 |
| USDJPY | H1 | `20261229-usdjpy-h1-macd-bb-stop-v2-001` | REJECTED | walkforward | -745.72 | 0.78 | 103 | 13.74% | 32.04% | 2/9 |
| GBPUSD | H1 | `20261229-gbpusd-h1-macd-bb-stop-v2-001` | REJECTED | sensitivity | +343.99 | 1.11 | 116 | 4.22% | 41.38% | 7/9 |
| XTIUSD | H1 | `20261229-xtiusd-h1-macd-bb-stop-v2-001` | REJECTED | optimization | -903.19 | 0.71 | 96 | 10.96% | 28.13% | 0/9 |
| XAUUSD | H1 | `20261229-xauusd-h1-macd-bb-stop-v2-001` | REJECTED | walkforward | +533.28 | 1.21 | 100 | 3.59% | 44.00% | 5/9 |

- **`EURUSD H1 v2` (`spread=5.0`):** Return/DD `1.7902`, `208` deals, DD `350.63 USD`, stagnation `431.93d`, payoff `+6.04`, avg win/loss `+87.91/-47.29`, final `10,627.71 USD`. Grid `6/9` profitable (`{dev=296, tp=52}`: `+968.09 USD`, PF `1.60`); sensitivity `PASS` (`6/6 = 1.00`). Stopped cleanly at WF fold 0 (`9` trades < `10`).
- **`USDJPY H1 v2` (`spread=9.0`):** Return/DD `-0.5231`, `206` deals, DD `1,425.71 USD`, stagnation `1,008.00d`, payoff `-7.24`, avg win/loss `+79.12/-47.15`, final `9,254.28 USD`. Grid `2/9` profitable (`{dev=236, tp=32}`: `+884.91 USD`); sensitivity `PASS` (`0.83`). Rejected at `walk-forward` (`2/5 = 0.40 < 0.60`, share `0.6745 > 0.50`).
- **`GBPUSD H1 v2` (`spread=7.0`):** Return/DD `0.7862`, `232` deals, DD `437.54 USD`, stagnation `1,217.48d`, payoff `+2.97`, avg win/loss `+75.33/-45.95`, final `10,343.99 USD`. Grid `7/9` profitable (`{dev=266, tp=42}`). Rejected at `sensitivity` (`4/6 = 0.67 < 0.80`).
- **`XTIUSD H1 v2` (`spread=5.0`):** Return/DD `-0.8237`, `192` deals, DD `1,096.46 USD`, stagnation `1,392.79d`, payoff `-9.41`, avg win/loss `+81.17/-43.07`, final `9,096.81 USD`. Rejected at `optimization` (`0/9`).
- **`XAUUSD H1 v2` (`spread=44.0`):** Return/DD `1.4128`, `200` deals, DD `377.47 USD`, stagnation `523.11d`, payoff `+5.33`, avg win/loss `+71.57/-43.91`, final `10,533.28 USD`. Grid `5/9` profitable (`{dev=266, tp=52}`: `+618.51 USD`, PF `1.24`); sensitivity `PASS`. Rejected at `walk-forward` (`3/5 = 0.60`, share `0.5273 > 0.50`).

## Key Empirical Findings & Closure Decision

- **Closure decision:** Family formally closed with **`16` executed runs** (`6` `v1` + `10` `v2`), **`1` OOS look spent** (`XTIUSD M15 v2`, REJECTED), **`0` approved strategies**, and **`0` unresolved technical faults**. No `v3` revision planned.
- **`v1` vs. `v2` portability:** Replacing fixed `pt_pips=90` with `TP = 4.2 * ATR(25)` fixed the inverted R:R defect on 2-digit `XAUUSD M15` (`$0.90` TP vs. `$47.00` avg loss; net `-262.86 -> +733.71 USD`, grid `1/9 -> 9/9`) and lifted `XTIUSD M15` from `-256.62 USD` (rejected at MC) to `+924.04 USD` passing grid, sensitivity, walk-forward, Monte Carlo, and Model 4 revalidation into OOS.
- **OOS & H1 behavior:** `XTIUSD M15 v2` failed clean OOS (`-425.24 USD`, PF `0.67`, `35` trades) because realized win rate fell to `20.00%` against a `27.29%` breakeven requirement. On `H1`, `v2` yielded `0` runs past walk-forward (`2/5` rejected at WF, `1/5` rejected at sensitivity, `1/5` rejected at optimization, `1/5` sparse-sample stop on `EURUSD H1`).
- **Operational notes:** `SP500` has no local tick data on `Research-01` under `Darwinex-Demo` (only 24 FX pairs plus `XAGUSD`, `XAUUSD`, `XTIUSD`). `GBPUSD M15 v1 -001` encountered a transient MT5 agent journal rotation (`log identity changed`) at `run_semantic` and was cleanly replaced by `-002`. `USDJPY M15 v1 -001` paused pre-eval due to the late-NY rollover spread guard (`18.0 > 16.0`) and was cleanly replaced by `-002` at `spread=7.0`. Both `EURUSD H1` runs stopped cleanly with `InsufficientFoldTradesError` (`fold 0: 9 < 10`, `exit_code=4`, `retry-will-not-help`).
- **Retained evidence:** All mission databases, logs, and publication receipts remain untouched under gitignored `backend/var/missions/20261228-*-macd-bb-stop-*`, `backend/var/missions/20261229-*-macd-bb-stop-*`, and `backend/var/reports/`.
