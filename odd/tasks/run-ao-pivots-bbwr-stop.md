# Family Closure: rtb-ao-pivots-bbwr-stop (v1 & v2)

## Scope

- **EA Family:** `rtb-ao-pivots-bbwr-stop` — generic MQL5 EAs (`_Symbol`, `PERIOD_CURRENT`; no hardcoded symbol, timeframe, or date literals; refuses chart timeframes `>= D1`), adapted portably from `EJ_15_201514104_S_SM_CF_SQ4`. Closed-bar entry signal (`shift=1`): Awesome Oscillator falling/rising (`AO[1] < AO[2]` for long, `AO[1] > AO[2]` for short) combined with causal broker-server Daily Pivot `P(day) = (PrevDayH + PrevDayL + PrevDayC) / 3.0` evaluated as `sqIsFalling(6, shift=5, allowSameValues=true)` with strict net drop `P[5] < P[10]` (mirror for short). Places a `Buy Stop` at `SMA(40)[1] - (bbwr_mult_x100/100) * BBWidthRatio(353, 2.0)[1] * (100 * pip)` or `Sell Stop` at `SMA(40)[1] + offset` via `Trade_PlaceOwnStop`, valid `139` bars, pending replacement allowed once confirmed canceled, `max_positions=1`, no market chase, Friday `>= 21:00` server time forced exit/cancel/block.
  - **`v1` (signal-off exit, wide SL):** Preserves `SL = 9.3 * ATR(37)`, no fixed TP (`tp=0.0`), and closed-bar signal-off exit via `Trade_CloseAllOwn`.
  - **`v2` (portable ATR bracket, no signal-off):** Removes the signal-off early exit and replaces `SL = 9.3 * ATR(37)` with `SL = 2.5 * ATR(37)` (`sl_atr_x10=25`) and `TP = 4.0 * ATR(37)` (`tp_atr_x10=40`).
- **Markets Evaluated:**
  - `v1`: `EURUSD` (`M15` authored, `H1` library reuse), `XAUUSD` (`H1`), `XTIUSD` (`H1`), `GBPUSD` (`H1`), and `USDJPY` (`H1`) — `6` executed runs plus `2` retained pre-eval/custody-stopped directories (`20261229-eurusd-m15-ao-pivots-bbwr-v1-001`, `-002`).
  - `v2`: `EURUSD` (`H1` authored), `XAUUSD` (`H1`), `XTIUSD` (`H1`), `GBPUSD` (`H1`), and `USDJPY` (`H1`) — `5` executed runs.
  - `SP500` was excluded because no local ticks exist on `Research-01` under `Darwinex-Demo` (`24` FX pairs plus `XAGUSD`, `XAUUSD`, `XTIUSD` only).
  - Companion prompt strategy `EU_15_111517128_S_Op_CF_SQ3` remained parked because its core entry condition was missing from the source text.
- **Windows & Sizing:** IS `2022-01-01` to `2025-10-31` (`validation 2024-11-01` to `2025-10-31`), OOS `2025-11-01` to `2026-08-30`, USD `50` initial price-stop risk before costs on USD `10,000` simulated capital.
- **Monte Carlo & Pipeline Pins:** `desatendido`, `funnel-v1`, `real-ticks-only` (`0` missing minutes across all windows), `Darwinex-Demo` (build `6410`), `oos_promotion_policy: professional` (v4), `1000` MC simulations (`P95 DD <= 25%`, `P10 >= 1%`, ruin `75% / <= 5%`), full `3x3` two-axis optimization grids (`max_grid_points=9`, `selection="full"`, `zone-median-v2` radius `0.5`: `v1` `sma_period {30,40,50}` x `sl_atr_x10 {73,93,113}`; `v2` `sl_atr_x10 {20,25,30}` x `tp_atr_x10 {30,40,50}`), `distribution-oat-v1` / `distribution-v1` sensitivity (`0.80` / `0.50`; `v1`: `sma_period +-5, sl_atr_x10 +-10, bbwr_mult_x100 +-30`; `v2`: `sl_atr_x10 +-3, tp_atr_x10 +-5, sma_period +-5`), WF `6` folds on `M15` and `5` folds on `H1` (`230d`, `10` trades, `0.60` / `0.50`).

## Qualified Strategy Library Versions

Both revisions are registered and technically qualified (`qualified = true`, `eligible_for_compatibility_execution = true`) in the Strategy Library:

| Version | Library Strategy ID | Version ID | Manifest SHA-256 | Status |
| --- | --- | --- | --- | --- |
| v1 | `strategy-20261229-eurusd-m15-apb-v1-001` | `v-9a1d41ab0447d1deea77728aab1678a2` | `6c7540745c3649a6a0840cef484a0477c454f867829b08e58ef78a4403ae8de7` | qualified |
| v2 | `strategy-20261229-eurusd-h1-apb-v2-001` | `v-fb8f75168a573cae7aa3d7f98edacb76` | `71c941e36f18ed088b3b7ac87ffff32985b1c650aa96cf3a7cc60badbe9d9448` | qualified |

## Campaign Summary (v1)

All table metrics below are the **base in-sample backtest** (`2022-01-01..2025-10-31`, USD `10,000` capital). `6` executed runs, `0` OOS spent, `0` approved.

| Asset | TF | Mission ID | Outcome | Stop Stage | Base IS Net (USD) | PF | Trades | Max DD % | Win Rate | Grid (3x3) | OOS |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- |
| EURUSD | M15 | `20261229-eurusd-m15-apb-v1-001` | REJECTED | sensitivity | -198.40 | 0.67 | 446 | 2.26% | 45.96% | 3/9 | — |
| EURUSD | H1 | `20261229-eurusd-h1-apb-v1-001` | REJECTED | optimization | -203.51 | 0.77 | 457 | 2.49% | 44.20% | 0/9 | — |
| XAUUSD | H1 | `20261229-xauusd-h1-apb-v1-001` | REJECTED | sensitivity | -61.36 | 0.84 | 269 | 0.96% | 44.98% | 1/9 | — |
| XTIUSD | H1 | `20261229-xtiusd-h1-apb-v1-001` | REJECTED | optimization | -274.83 | 0.51 | 340 | 2.77% | 34.12% | 0/9 | — |
| GBPUSD | H1 | `20261229-gbpusd-h1-apb-v1-001` | REJECTED | montecarlo | -17.47 | 0.98 | 457 | 0.90% | 46.83% | 4/9 | — |
| USDJPY | H1 | `20261229-usdjpy-h1-apb-v1-001` | REJECTED | walkforward | -93.74 | 0.89 | 427 | 1.22% | 46.60% | 3/9 | — |

- **`EURUSD M15` (`authored`, `spread=3.0`, `swap=-7.0/+0.9`, `comm=2.5`):** `2022-01-03..2025-10-30`, Return/DD `-0.8778`, `892` deals, DD `226.03 USD`, stagnation `1,269.18d`, payoff `-0.44`, avg win/loss `+2.16/-1.89`, final `9,801.60 USD`. Grid `3/9` profitable (only `sma_period=30`: `+0.41..+2.20`); selected `{sma=30, sl=113}` (`+2.20 USD`, score `0.058682`). Rejected at `sensitivity` (`1/6 = 0.1667 < 0.80`, `median=-14.67 < 1.1`, `p25=-61.8225 < 0`).
- **`EURUSD H1` (`reuse`, `spread=3.0`, `swap=-7.0/+0.9`, `comm=2.5`):** `2022-01-03..2025-10-30`, Return/DD `-0.8174`, `914` deals, DD `248.97 USD`, stagnation `1,393.00d`, payoff `-0.45`, avg win/loss `+3.52/-3.23`, final `9,796.49 USD`. Rejected at `optimization` (`0/9`, `-230.78..-17.69 USD`, PF `0.77..0.97`).
- **`XAUUSD H1` (`reuse`, `spread=44.0`, `swap=-55.7/+31.3`, `comm=5.0`):** `2022-01-03..2025-08-21`, Return/DD `-0.6375`, `538` deals, DD `96.25 USD`, stagnation `751.13d`, payoff `-0.23`, avg win/loss `+2.80/-2.52`, final `9,938.64 USD`. Grid `1/9` profitable (`{sma=30, sl=113}`: `+8.82 USD`, PF `1.03`). Rejected at `sensitivity` (`3/6 = 0.50 < 0.80`, `median=0.71 < 4.41`, `p25=-9.6125 < 0`).
- **`XTIUSD H1` (`reuse`, `spread=4.0`, `swap=+36.8/-90.3`, `comm=0.0025`, rollover `[0,1,1,1,1,1,0]`):** `2022-01-03..2025-10-29`, Return/DD `-0.9904`, `680` deals, DD `277.49 USD`, stagnation `1,395.00d`, payoff `-0.81`, avg win/loss `+2.46/-2.51`, final `9,725.17 USD`. Rejected at `optimization` (`0/9`, `-399.81..-99.58 USD`, PF `0.51..0.72`).
- **`GBPUSD H1` (`reuse`, `spread=6.0`, `swap=-4.6/-2.6`, `comm=2.5`):** `2022-01-04..2025-10-24`, Return/DD `-0.1927`, `914` deals, DD `90.68 USD`, stagnation `1,021.92d`, payoff `-0.04`, avg win/loss `+3.31/-2.63`, final `9,982.53 USD`. Grid `4/9` profitable (`{sma=50, sl=113}`: `+102.31 USD`, PF `1.18`, score `2.258`); sensitivity `PASS` (`5/6 = 0.8333`); WF `PASS` (`4/5 = 0.80`, share `0.4353`: `+24.16, +14.97, +56.62, -27.75, +34.31`). Rejected at `monte-carlo` (`profit_p10=-69.45 / -0.69% < +1.0%`, `dd_p95=153.24 / 1.53%`, `profit_p50=+37.55`, `prob_end_negative=0.324`, `ruin=0.0%`).
- **`USDJPY H1` (`reuse`, `spread=7.0`, `swap=+37.5/-88.0`, `comm=2.5`):** `2022-01-05..2025-10-30`, Return/DD `-0.7704`, `854` deals, DD `121.67 USD`, stagnation `723.42d`, payoff `-0.22`, avg win/loss `+4.01/-3.62`, final `9,906.26 USD`. Grid `3/9` profitable (`{sma=50, sl=73}`: `+162.88 USD`, PF `1.16`, score `1.7151`); sensitivity `PASS` (`5/6 = 0.8333` profitable under `distribution-v1`). Rejected at `walk-forward` (`3/5 = 0.60`, `max_fold_profit_share = 0.7795 > 0.50`: `-11.24, +40.89, +9.59, +178.41, -33.27`).
- **Retained pre-eval / custody-stopped `v1` directories (`0` measurement backtests, `0` OOS):** `20261229-eurusd-m15-ao-pivots-bbwr-v1-001` (used `--capture-professional` instead of `--prepare-professional-profile`, causing `authorize_unattended_mission` to reject pre-existing campaign row) and `20261229-eurusd-m15-ao-pivots-bbwr-v1-002` (created from elevated PowerShell with `BUILTIN\Administrators` owner, refused at `run_smoke` by `pending_registry.py`). Replaced cleanly by `20261229-eurusd-m15-apb-v1-001` under Git Bash custody (`TokenOwner == TokenUser`).

## Campaign Summary (v2 — H1)

`5/5` `H1` runs executed cleanly (`EURUSD` authored, remaining `4` exact immutable reuse of `v-fb8f75168a573cae7aa3d7f98edacb76`). `5/45` profitable grid points, `0` OOS spent, `0` approved.

| Asset | TF | Mission ID | Outcome | Stop Stage | Base IS Net (USD) | PF | Trades | Max DD % | Win Rate | Grid (3x3) |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| EURUSD | H1 | `20261229-eurusd-h1-apb-v2-001` | REJECTED | optimization | -527.24 | 0.95 | 403 | 15.58% | 40.94% | 0/9 |
| XAUUSD | H1 | `20261229-xauusd-h1-apb-v2-001` | REJECTED | optimization | -1,127.92 | 0.88 | 359 | 16.04% | 38.16% | 0/9 |
| XTIUSD | H1 | `20261229-xtiusd-h1-apb-v2-001` | REJECTED | optimization | -1,555.70 | 0.86 | 403 | 17.48% | 37.97% | 0/9 |
| GBPUSD | H1 | `20261229-gbpusd-h1-apb-v2-001` | REJECTED | sensitivity | -1,001.42 | 0.91 | 401 | 12.69% | 40.40% | 1/9 |
| USDJPY | H1 | `20261229-usdjpy-h1-apb-v2-001` | REJECTED | sensitivity | -498.21 | 0.95 | 374 | 11.66% | 41.18% | 4/9 |

- **`EURUSD H1 v2` (`authored`, `spread=4.0`, `swap=-27.6/+2.8`, `comm=2.5`):** `2022-01-03..2025-10-30`, Return/DD `-0.3045`, `806` deals, DD `1,731.73 USD`, stagnation `432.89d`, payoff `-1.31`, avg win/loss `+67.64/-45.97`, final `9,472.76 USD`. Rejected at `optimization` (`0/9`, `-1,352.31..-221.78 USD`, PF `0.90..0.98`).
- **`XAUUSD H1 v2` (`reuse`, `spread=42.0`, `swap=-236.0/+136.8`, `comm=5.0`):** `2022-01-03..2025-10-17`, Return/DD `-0.6655`, `718` deals, DD `1,694.90 USD`, stagnation `1,015.12d`, payoff `-3.14`, avg win/loss `+62.19/-40.26`, final `8,872.08 USD`. Rejected at `optimization` (`0/9`, `-1,410.25..-867.58 USD`, PF `0.82..0.92`).
- **`XTIUSD H1 v2` (`reuse`, `spread=5.0`, `swap=+22.0/-75.2`, `comm=0.0025`, rollover `[0,1,1,1,1,1,0]`):** `2022-01-03..2025-10-30`, Return/DD `-0.8700`, `806` deals, DD `1,788.21 USD`, stagnation `1,080.77d`, payoff `-3.86`, avg win/loss `+62.18/-42.91`, final `8,444.30 USD`. Rejected at `optimization` (`0/9`, `-2,474.97..-519.39 USD`, PF `0.80..0.95`).
- **`GBPUSD H1 v2` (`reuse`, `spread=5.0`, `swap=-18.4/-11.2`, `comm=2.5`):** `2022-01-04..2025-10-24`, Return/DD `-0.7829`, `802` deals, DD `1,279.05 USD`, stagnation `1,389.01d`, payoff `-2.50`, avg win/loss `+64.97/-45.24`, final `8,998.58 USD`. Grid `1/9` profitable (`{sl=30, tp=50}`: `+100.12 USD`, PF `1.01`). Rejected at `sensitivity` (`1/6 = 0.1667 < 0.80`, `median=-581.18 < 50.06`, `p25=-854.0575 < 0`).
- **`USDJPY H1 v2` (`reuse`, `spread=8.0`, `swap=+11.1/-22.6`, `comm=2.5`):** `2022-01-05..2025-10-30`, Return/DD `-0.4244`, `748` deals, DD `1,173.99 USD`, stagnation `692.16d`, payoff `-1.33`, avg win/loss `+63.98/-45.06`, final `9,501.79 USD`. Grid `4/9` profitable (selected `{sl=20, tp=40}`: `+158.45 USD`, PF `1.01`; max `{sl=20, tp=50}`: `+767.86 USD`, PF `1.07`). Rejected at `sensitivity` (`3/6 = 0.50 < 0.80`, `median=-111.645 < 79.225`, `p25=-315.9875 < 0`).

## Key Empirical Findings & Closure Decision

- **Closure decision:** Family formally closed with **`11` executed runs** (`6` `v1` + `5` `v2`), **`11/11 REJECTED`**, **`0` OOS looks spent**, **`0` approved strategies**, and **`0` unresolved technical faults**. No `v3` revision planned.
- **`v1` vs. `v2`:** `v1` combined a wide `9.3 * ATR(37)` stop (tiny lot sizes) with an immediate `signal-off` exit, producing micro-trade turnover (`avg win +2.16..+4.01 USD`, `avg loss -1.89..-3.62 USD`). `v2` removed `signal-off` and installed a portable `SL=2.5*ATR(37) / TP=4.0*ATR(37)` bracket, eliminating the sizing/exit artifact (`avg win +62.18..+67.64 USD`, `avg loss -40.26..-45.97 USD`) and improving PF on `4/5` H1 assets (`EURUSD 0.77->0.95`, `XAUUSD 0.84->0.88`, `XTIUSD 0.51->0.86`, `USDJPY 0.89->0.95`). Despite proper risk/reward geometry, `0/5` `v2` base IS backtests were profitable, only `5/45` grid points were profitable, and realized win rates (`38%–41%`) remained below breakeven after costs — confirming no edge in the `AO + Daily Pivot + SMA/BBWR` entry signal.
- **Operational notes:** All successful mission directories, `--init-db`, `rtb.doctor --prepare-professional-profile`, `scripts/run_unattended_mission.py`, and publication scripts ran under Git Bash custody (`TokenOwner == TokenUser`). `SP500` has no local tick data under `Darwinex-Demo`. Year-end rollover swaps elevated live `EURUSD`, `XAUUSD`, and `GBPUSD` captures during `v2`, all remaining inside operator-approved admission ceilings.
- **Retained evidence:** All mission databases, logs, HTML reports, and publication receipts remain untouched under gitignored `backend/var/missions/20261229-*-apb-*`, `backend/var/missions/20261229-eurusd-m15-ao-pivots-bbwr-v1-*`, and `backend/var/reports/`.
