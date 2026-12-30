# Family Closure: rtb-us-trend-atr (v1, v2 & v3)

## Scope

- **EA Family:** `rtb-us-trend-atr` — generic MQL5 EAs (`_Symbol`, `PERIOD_CURRENT`; no hardcoded symbol, timeframe, or date literals), adapted portably from `1. Tendencia americana con ATR` (`STRAT-863a76fea798323d`). Closed-bar indicators: `EWMA(20)`, `EWMA(250)`, and `ATR(33)`. Enters long when `EWMA20 > EWMA250 + 5.0 * ATR(33)` and short when `EWMA20 < EWMA250 - 5.0 * ATR(33)`. Ratcheting trailing stop starts at `5.0 * ATR(33)` and never moves backward; no fixed TP (`tp=0.0`), `max_positions=1`, initial risk `USD 50` against `5.0 * ATR(33)` on `USD 10,000` simulated capital.
  - **`v1` (logical trailing stop + dual-condition exit):** Keeps `sl=0.0, tp=0.0` at the broker and exits only when both the ratcheting logical stop is broken AND the entry signal is off.
  - **`v2` (real broker SL, checked wrappers):** Places initial real broker SL at `5.0 * ATR(33)` via `Trade_OpenLongChecked`/`Trade_OpenShortChecked` and ratchets it with `Trade_TightenOwnStop`. Halted after discovering a permanent `g_trade_blocked = true` latch triggered by transient Boxing Day (`2022-12-26T23:55`) retcodes in `20/200` and `25/200`.
  - **`v3` (non-latching hardening):** Replaces checked entry wrappers with non-latching `Trade_OpenLong`/`Trade_OpenShort` (retaining real initial broker SL = `5.0 * ATR(33)`) and guards `Trade_TightenOwnStop` during rollover/holidays/wide spreads (`hour == 0`, `23:45+`, Friday `22:00+`, Dec 24–26/31, Jan 1–2, `spread > 2 * ATR`, `sl_dist >= max(stop_dist, 10 * tick_size)`).
- **Markets Evaluated:**
  - `v1`: `EURUSD`, `XAUUSD`, `XTIUSD`, `USDJPY`, and `GBPUSD` across `M15` and `H1` — `10` executed runs plus `1` retained pre-eval spread-ceiling hold (`20261229-eurusd-h1-us-trend-atr-v1-001`, spread `21` at `17:33 NY`).
  - `v2`: `USDJPY M15` — `1` executed run (`20261230-usdjpy-m15-us-trend-atr-v2-001`).
  - `v3`: `USDJPY H1`, `XAUUSD M15/H1`, `EURUSD M15/H1`, `XTIUSD M15/H1`, and `GBPUSD M15/H1` — `9` executed runs plus `1` retained compile-error directory (`20261230-usdjpy-h1-us-trend-atr-v3-001`, `dt_bar.month` typo fixed to `dt_bar.mon` in `-002`). `USDJPY M15` was excluded from `v3` because its OOS look was already spent in `v2`.
- **Windows, Sizing & Pipeline Pins:** `IS 2022-01-01..2025-10-31` (`validation 2024-11-01..2025-10-31`), `OOS 2025-11-01..2026-08-30` (1 OOS look per mission), `USD 10,000` capital, `USD 50` initial risk, `desatendido`, `funnel-v1`, `real-ticks-only` (`0` missing minutes across all windows), `Darwinex-Demo` (build `6410`), `oos_promotion_policy: professional` (v4), `3x3` optimization grid `ewma_fast_period {15,20,25}` x `ewma_slow_period {200,250,300}` (`zone-median-v2` radius `0.5`, `max_grid_points=9`), `distribution-oat-v1` / `distribution-v1` sensitivity (`0.80` / `0.50`; `v1`: `ewma_fast_period +-5, ewma_slow_period +-25, band_atr_x10 +-5`; `v2`/`v3`: `ewma_fast_period +-5, ewma_slow_period +-25, trail_atr_x10 +-5`), WF `6` folds on `M15` and `5` folds on `H1` (`230d`, `10` trades, `0.60` / `0.50`), MC `1000` simulations (`P95 DD <= 25%`, `P10 >= 1%`, ruin `75% / <= 5%`).

## Qualified Strategy Library Versions

All three revisions are registered and technically qualified in the Strategy Library:

| Version | Library Strategy ID | Version ID | Manifest SHA-256 | Status |
| --- | --- | --- | --- | --- |
| v1 | `strategy-20261229-eurusd-m15-us-trend-atr-v1-001` | `v-3975d0eb3619210b7048c8de0e31c2f0` | `327bac54ca1b0159f05c7c75cd6cf0c20525ac05be16c1f10274e3d2d84287fb` | qualified |
| v2 | `strategy-20261230-usdjpy-m15-us-trend-atr-v2-001` | `v-8ffce6cac78a7b13a686b29e19507385` | `268cecec926d1f5484fa1934762db0050b3ffe4a1ddb008263237e48aa4e7a0e` | qualified (DO NOT REUSE — Boxing Day `Trade_Block` latch) |
| v3 | `strategy-20261230-usdjpy-h1-us-trend-atr-v3-002` | `v-01b164e0479e856b8c5991dfba9f12c8` | `1ab8994528a436ca6ac947acae2202364c9e6b5fe5194e9ce6ca5a15b3028c7d` | qualified (clean — 92/92 runs unlatched) |

## Campaign Summary (v1)

All table metrics below are the **base in-sample backtest** (`2022-01-01..2025-10-31`, USD `10,000` capital). `10` executed runs, `10/10 REJECTED`, `0` OOS spent, `0` approved.

| Asset | TF | Mission ID | Outcome | Stop Stage | Spread / Swap | Base IS Net (USD) | PF | Trades | Max DD % | Win Rate | Grid (3x3) |
| --- | --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| EURUSD | M15 | `20261229-eurusd-m15-us-trend-atr-v1-001` | REJECTED | optimization | `6` / `-27.6, 2.8` | -2,383.50 | 0.79 | 473 | 30.87% | 29.39% | 0/9 (`-3,150.66..-1,765.56`) |
| EURUSD | H1 | `20261229-eurusd-h1-us-trend-atr-v1-002` | REJECTED | optimization | `15` / `-27.6, 2.8` | -1,508.41 | 0.54 | 123 | 17.10% | 33.33% | 0/9 (`-1,552.74..-880.20`) |
| XAUUSD | M15 | `20261229-xauusd-m15-us-trend-atr-v1-001` | REJECTED | montecarlo | `51` / `-236.0, 136.8` | 302.89 | 1.04 | 433 | 16.79% | 36.26% | 9/9 (`141.50..1,599.85`) |
| XAUUSD | H1 | `20261229-xauusd-h1-us-trend-atr-v1-001` | REJECTED | sensitivity | `51` / `-236.0, 136.8` | 262.06 | 1.14 | 94 | 5.22% | 36.17% | 4/9 (`-314.17..359.34`) |
| XTIUSD | M15 | `20261229-xtiusd-m15-us-trend-atr-v1-001` | REJECTED | optimization | `6` / `22.0, -75.2` | -2,228.77 | 0.80 | 538 | 29.71% | 28.62% | 0/9 (`-3,281.30..-1,796.76`) |
| XTIUSD | H1 | `20261229-xtiusd-h1-us-trend-atr-v1-001` | REJECTED | optimization | `6` / `22.0, -75.2` | -1,607.43 | 0.43 | 119 | 16.91% | 27.73% | 0/9 (`-1,719.34..-975.41`) |
| USDJPY | M15 | `20261229-usdjpy-m15-us-trend-atr-v1-001` | REJECTED | walkforward | `9` / `11.1, -22.6` | 2,238.28 | 1.23 | 428 | 9.47% | 36.45% | 9/9 (`2,114.96..2,966.56`) |
| USDJPY | H1 | `20261229-usdjpy-h1-us-trend-atr-v1-001` | REJECTED | walkforward | `8` / `11.1, -22.6` | 1,187.80 | 1.46 | 114 | 3.31% | 37.72% | 9/9 (`616.05..1,354.37`) |
| GBPUSD | M15 | `20261229-gbpusd-m15-us-trend-atr-v1-001` | REJECTED | optimization | `8` / `-18.4, -11.2` | -891.00 | 0.91 | 439 | 21.03% | 32.12% | 0/9 (`-2,478.08..-323.36`) |
| GBPUSD | H1 | `20261229-gbpusd-h1-us-trend-atr-v1-001` | REJECTED | optimization | `7` / `-18.4, -11.2` | -803.84 | 0.68 | 110 | 11.15% | 36.36% | 0/9 (`-885.47..-373.05`) |

- **Retained pre-eval hold:** `20261229-eurusd-h1-us-trend-atr-v1-001` (`spread=21` captured at `17:33 NY` vs `<= 8.0` ceiling). Replaced by `...-002` with explicit operator authorization to run with conservative `spread=15`.
- **Gate rejection details:** `XAUUSD M15` failed MC (`profit_p10 = -958.94 / -9.59%`, `dd_p95 = 2,172.27`); `XAUUSD H1` failed sensitivity (`median = 167.415 < 179.67`); `USDJPY M15` failed WF (`max_fold_profit_share = 0.5109 > 0.50`, `6/6` folds positive); `USDJPY H1` failed WF (`max_fold_profit_share = 0.6103 > 0.50`, `4/5` folds positive).
- **Logical-stop tail losses:** Because `v1` used `sl=0.0` with a dual-condition exit, losing trades exceeded the `USD 50` sizing reference when price broke the logical stop while the signal remained active (`USDJPY M15`: net deal `min -398.46`, `14` deals `< -60.00`; `USDJPY H1`: net deal `min -210.00`, `3` deals `< -60.00`; `XAUUSD M15`: net deal `min -89.69`, `9` deals `< -60.00`).

## Campaign Summary (v2 — USDJPY M15)

- **`20261230-usdjpy-m15-us-trend-atr-v2-001`** (`spread=8`, `swap=11.1/-22.6`, `comm=2.5`): **`REJECTED` at final `oos` (OOS SPENT)**.
  - **IS base (`bt=1`, `20/250`, unlatched, `max_t=2025-10-30T23:58:59`):** Net `+2,870.03`, PF `1.19`, `767` trades, DD `1,026.52` (`8.19%`), WR `35.98%`, net deal `min -50.79` (`0` deals `< -60.00`), swap `+131.10`, comm `-554.38`, grid `9/9` (`2,357.51..3,686.25`).
  - **Boxing Day `Trade_Block` latch defect:** `Trade_OpenLongChecked` permanently latched `g_trade_blocked = true` on `2022-12-26T23:55` in `20/200` and `25/200`, affecting `bt=2, 4, 6, 7, 8, 9` (`151–188` trades, fake PF `1.66–1.86`, `max_t=2022-12-26`). Those corrupted runs bypassed selection checks (`MC p10=+512.93`, `WF max_share=0.4372`) and reached final OOS.
  - **Final OOS (`bt=10`, `20/200`, unlatched, `max_t=2026-08-28T23:54:55`):** Net **`-825.59`**, gross `1,787.14 / -2,612.73`, PF **`0.68`**, `114` trades (`228` deals), expected payoff `-7.24`, DD `1,214.15` (`11.69%`), Ret/DD `-0.6800`, stagnation `189.28d`, `sharpe_per_trade = -0.1454`, `undeflated = 8.97%`, `deflated = 0.34%` (`10` funnel trials).

## Campaign Summary (v3)

`9/9` executed runs completed cleanly (`rc=0`), **`9/9 REJECTED`**, **`1` OOS spent** (`USDJPY H1`), **`0` approved**. All `92/92` audited runs/reports (`26` in batch 1 + `66` HTML reports in batch 2) are free of `Trade_Block` latches and have `0` closed deals `< -60.00`.

| Asset | TF | Mission ID | Outcome | Stop Stage | Spread / Swap | Base IS Net (USD) | PF | Trades | Max DD % | Win Rate | OOS Net / PF / Tr |
| --- | --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| USDJPY | H1 | `20261230-usdjpy-h1-us-trend-atr-v3-002` | REJECTED | oos | `8` / `11.1, -22.6` | 1,524.72 | 1.51 | 195 | 3.12% | 43.08% | `-540.15` / `0.40` / `45` |
| XAUUSD | M15 | `20261230-xauusd-m15-us-trend-atr-v3-001` | REJECTED | montecarlo | `44` / `-19.5, 11.3` | 1,776.34 | 1.14 | 741 | 12.21% | 35.76% | unavailable |
| XAUUSD | H1 | `20261230-xauusd-h1-us-trend-atr-v3-001` | REJECTED | walkforward | `44` / `-19.5, 11.3` | 1,298.63 | 1.65 | 152 | 1.88% | 41.45% | unavailable |
| EURUSD | M15 | `20261230-eurusd-m15-us-trend-atr-v3-001` | REJECTED | optimization | `3` / `-2.2, 0.1` | -2,487.90 | 0.85 | 812 | 34.26% | 31.77% | unavailable |
| EURUSD | H1 | `20261230-eurusd-h1-us-trend-atr-v3-001` | REJECTED | optimization | `3` / `-2.2, 0.1` | -1,054.81 | 0.71 | 180 | 11.79% | 31.11% | unavailable |
| XTIUSD | M15 | `20261230-xtiusd-m15-us-trend-atr-v3-001` | REJECTED | optimization | `5` / `1.2, -18.8` | -4,645.85 | 0.76 | 986 | 53.52% | 30.63% | unavailable |
| XTIUSD | H1 | `20261230-xtiusd-h1-us-trend-atr-v3-001` | REJECTED | optimization | `5` / `1.2, -18.8` | -1,361.20 | 0.57 | 169 | 14.28% | 30.18% | unavailable |
| GBPUSD | M15 | `20261230-gbpusd-m15-us-trend-atr-v3-001` | REJECTED | optimization | `7` / `-1.3, -1.3` | -1,661.53 | 0.89 | 745 | 24.01% | 33.29% | unavailable |
| GBPUSD | H1 | `20261230-gbpusd-h1-us-trend-atr-v3-001` | REJECTED | optimization | `6` / `-1.3, -1.3` | -1,134.47 | 0.70 | 175 | 15.61% | 30.29% | unavailable |

*Note: stagnation below is computed from the closed balance curve by `summarize_backtest_report`, not intratrade equity.*

- **`USDJPY H1 v3` (`authored`, `20261230-usdjpy-h1-us-trend-atr-v3-002`, `comm=2.5`):** IS base net `+1,524.72`, gross `4,520.31 / -2,995.59`, PF `1.51`, Ret/DD `4.1300`, `195` trades, DD `369.18` (`3.12%`), stagnation `301.59d`, payoff `+7.82`, WR `43.08%`, avg W/L `+52.47 / -26.50`, final `11,524.72`, net deal `min -50.06` (`0 < -60.00`), swap `+121.11`, comm `-61.68`, grid `9/9` (`981.14..1,904.90`). Model4 revalidation (`bt=9`): `+1,789.56`, PF `1.52`, `217` trades, DD `2.95%`. Passed MC (`p10=+410.91`, `dd_p95=790.00`) and WF (`prof_frac=0.8000`, `max_share=0.4641`). **Final OOS (`bt=10`, `2025-11-03..2026-08-10`, SPENT):** **`-540.15`**, gross `367.06 / -907.21`, PF **`0.40`**, `45` trades, payoff `-12.00`, DD `540.15` (`5.40%`), `sharpe_per_trade = -0.3798`, `undeflated = 1.65%`, `deflated = 0.03%` (`10` funnel trials). (Retained compile-error sibling: `20261230-usdjpy-h1-us-trend-atr-v3-001`.)
- **`XAUUSD M15 v3` (`reuse`, `comm=5.0`):** IS base net `+1,776.34`, gross `14,239.51 / -12,463.17`, PF `1.14`, Ret/DD `1.4475`, `741` trades, DD `1,227.18` (`12.21%`), stagnation `538.32d`, payoff `+2.40`, WR `35.76%`, avg W/L `+54.30 / -25.56`, final `11,776.34`, net deal `min -49.82` (`0 < -60.00`), swap `-135.78`, comm `-308.11`, grid `9/9` (`1,134.17..2,542.26`). Passed WF (`prof_frac=0.8333`, `max_share=0.3690`); rejected at **MC** (`profit_p10 = -368.03 / -3.68% < +1.0%`, `dd_p95 = 2,063.02`, ruin `0.0`).
- **`XAUUSD H1 v3` (`reuse`, `comm=5.0`):** IS base net `+1,298.63`, gross `3,293.17 / -1,994.54`, PF `1.65`, Ret/DD `6.7739`, `152` trades, DD `191.71` (`1.88%`), stagnation `220.06d`, payoff `+8.54`, WR `41.45%`, avg W/L `+53.19 / -21.88`, final `11,298.63`, net deal `min -46.28` (`0 < -60.00`), swap `-79.55`, comm `-25.27`, grid `9/9` (`317.13..1,298.63`). Rejected at **WF** (`prof_frac=0.8000`, `max_fold_profit_share = 0.5603 > 0.50`).
- **`EURUSD M15 v3` (`reuse`, `comm=2.5`):** IS base net `-2,487.90`, gross `14,410.71 / -16,898.61`, PF `0.85`, Ret/DD `-0.6611`, `812` trades, DD `3,763.23` (`34.26%`), stagnation `1,099.60d`, payoff `-3.06`, WR `31.77%`, avg W/L `+56.50 / -29.35`, final `7,512.10`, `min -50.00` (`0 < -60.00`), swap `-67.01`, comm `-793.72`, grid `0/9` (`-3,271.35..-1,193.90`).
- **`EURUSD H1 v3` (`reuse`, `comm=2.5`):** IS base net `-1,054.81`, gross `2,642.88 / -3,697.69`, PF `0.71`, Ret/DD `-0.8846`, `180` trades, DD `1,192.46` (`11.79%`), stagnation `1,148.48d`, payoff `-5.86`, WR `31.11%`, avg W/L `+47.79 / -29.25`, final `8,945.19`, `min -49.90` (`0 < -60.00`), swap `-36.84`, comm `-67.86`, grid `0/9` (`-1,336.39..-375.83`).
- **`XTIUSD M15 v3` (`reuse`, `comm=0.0025`):** IS base net `-4,645.85`, gross `14,371.44 / -19,017.29`, PF `0.76`, Ret/DD `-0.8270`, `986` trades, DD `5,617.67` (`53.52%`), stagnation `1,246.80d`, payoff `-4.71`, WR `30.63%`, avg W/L `+47.99 / -27.54`, final `5,354.15`, `min -50.00` (`0 < -60.00`), swap `-131.64`, comm `-228.51`, grid `0/9` (`-5,187.00..-4,212.15`).
- **`XTIUSD H1 v3` (`reuse`, `comm=0.0025`):** IS base net `-1,361.20`, gross `1,794.04 / -3,155.24`, PF `0.57`, Ret/DD `-0.9455`, `169` trades, DD `1,439.61` (`14.28%`), stagnation `1,376.38d`, payoff `-8.05`, WR `30.18%`, avg W/L `+36.01 / -26.55`, final `8,638.80`, `min -49.20` (`0 < -60.00`), swap `-78.07`, comm `-13.43`, grid `0/9` (`-1,559.22..-898.25`).
- **`GBPUSD M15 v3` (`reuse`, `comm=2.5`):** IS base net `-1,661.53`, gross `13,885.65 / -15,547.18`, PF `0.89`, Ret/DD `-0.6538`, `745` trades, DD `2,541.24` (`24.01%`), stagnation `1,115.49d`, payoff `-2.23`, WR `33.29%`, avg W/L `+56.59 / -30.22`, final `8,338.47`, `min -50.00` (`0 < -60.00`), swap `-68.38`, comm `-639.88`, grid `0/9` (`-3,883.80..-804.87`).
- **`GBPUSD H1 v3` (`reuse`, `comm=2.5`):** IS base net `-1,134.47`, gross `2,589.64 / -3,724.11`, PF `0.70`, Ret/DD `-0.6958`, `175` trades, DD `1,630.49` (`15.61%`), stagnation `1,130.59d`, payoff `-6.48`, WR `30.29%`, avg W/L `+49.42 / -30.00`, final `8,865.53`, `min -50.00` (`0 < -60.00`), swap `-34.84`, comm `-58.26`, grid `0/9` (`-1,171.20..-111.75`).

## Key Empirical Findings & Closure Decision

- **Closure decision:** Family formally closed with **`20` executed runs** (`10 v1` + `1 v2` + `9 v3`), **`20/20 REJECTED`**, **`2` OOS looks spent** (`USDJPY M15` in `v2` and `USDJPY H1` in `v3`, both rejected), **`0` approved strategies**, and **`0` unresolved technical faults** in `v3`. OOS remains virgin on `EURUSD`, `XAUUSD`, `XTIUSD`, and `GBPUSD`.
- **`v3` technical integrity:** Replacing `Trade_OpenLongChecked` with non-latching `Trade_OpenLong`/`Trade_OpenShort` plus rollover/holiday/spread-guarded `Trade_TightenOwnStop` eliminated both `v1` tail-loss overruns and the `v2` Boxing Day latch. Across all `92/92` audited `v3` backtests and HTML reports (`26` in batch 1 + `66` in batch 2), `0` `Trade_Block` latches occurred and `0` closed deals lost more than `USD 60.00` (worst closed deal `-50.06` on `USDJPY H1`, `-50.00` across `EURUSD`/`XTIUSD`/`GBPUSD`).
- **Structural lack of edge:** Darwinex swaps reverted from the Dec 29 year-end spike to normal levels on Dec 30 (`EURUSD -27.6/+2.8 -> -2.2/+0.1`, `XAUUSD -236.0/+136.8 -> -19.5/+11.3`, `XTIUSD +22.0/-75.2 -> +1.2/-18.8`, `GBPUSD -18.4/-11.2 -> -1.3/-1.3`), and `EURUSD`/`XTIUSD`/`GBPUSD` captured tight peak-liquidity spreads (`3..7` pts). Even under those favorable conditions, all `54/54` grid points on those three assets lost money, `XAUUSD` failed robustness (`MC` on `M15`, `WF` concentration on `H1`), and `USDJPY` collapsed in OOS on both timeframes (`PF 0.68` on `M15`, `PF 0.40` on `H1`).
- **Retained evidence:** All mission databases, logs, HTML reports, and publication receipts remain untouched under gitignored `backend/var/missions/20261229-*-us-trend-atr-*`, `backend/var/missions/20261230-*-us-trend-atr-*`, and `backend/var/reports/20261229-*-us-trend-atr-*` / `20261230-*-us-trend-atr-*`.
