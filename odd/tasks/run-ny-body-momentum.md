# Family Closure: rtb-ny-body-momentum (v1 & v2)

## Scope

- **EA Family:** `rtb-ny-body-momentum` — generic MQL5 EAs (`_Symbol`, `PERIOD_CURRENT`; no hardcoded symbol, timeframe, or date literals; refuse chart timeframes `>= D1`), adapted from the "Momentum de Vela de 1 Minuto (@NQ)" concept (El psicologo del trading, `WHz0gWcEpWE`).
  - **`v1` (baseline ATR-normalized port):** Closed-bar candle-body momentum continuation inside `09:30-12:00` `America/New_York` (`server_to_ny_hours=7`). Preserves original `5:15:20:40` (`0.25:0.75:1.0:2.0`) proportions via `ATR(14)`: bullish closed bar with body in `[body_min_atr_x100/100, body_max_atr_x100/100) * ATR(14)` (`[0.25, 0.75)`) opens `LONG`; bearish closed bar opens `SHORT` (symmetric resolution of ambiguous ASR short-side wording). Fixed `SL = 1.0 * ATR(14)` (`sl_atr_x10=10`), `TP = 2.0 * ATR(14)` (`tp_atr_x10=20`), time exit after `max_hold_minutes=60` via `Trade_CloseAllOwn`, `max_positions=1`, USD `50` initial price-stop risk before costs on USD `10,000` simulated capital (`Trade_OpenLongChecked` / `Trade_OpenShortChecked` called directly inside `OnTick()`).
  - **`v2` (structural revision):** Trend-aligned NY-session momentum expansion inside `08:00-12:00` `America/New_York` (`server_to_ny_hours=7`). Adds `EMA(50)` regime filter (`Close[1] > EMA[1]` for `LONG`, `< EMA[1]` for `SHORT`), prior-bar expansion breakout (`Close[1] > High[2]` / `< Low[2]`), wider body range `[0.35, 1.20) * ATR(14)` (`body_min_atr_x100=35`, `body_max_atr_x100=120`), wider exits (`SL = 1.5 * ATR`, `TP = 3.0 * ATR`), timeframe-portable `max_hold_bars=6` time exit, and bounded `SIGNAL_EVAL` logging.
- **Markets Evaluated:**
  - `v1`: `EURUSD` (`M15`, `H1`), `XAUUSD` (`H1`), `XTIUSD` (`H1`), `GBPUSD` (`H1`) (`5` executed runs; `EURUSD M5` stopped technically at `semantic`; `USDJPY H1` paused pre-eval on swap ceiling).
  - `v2`: `EURUSD`, `XAUUSD`, `XTIUSD`, `GBPUSD`, `USDJPY` (`H1`, `5` executed runs; `USDJPY |swap| <= 95.0` explicitly authorized).
- **Windows & Sizing:** IS `2022-01-01` to `2025-10-31` (`validation 2024-11-01` to `2025-10-31`), OOS `2025-11-01` to `2026-08-30`, USD `50` initial price-stop risk before costs on USD `10,000` simulated capital.
- **Monte Carlo & Pipeline Pins:** `desatendido`, `funnel-v1`, `real-ticks-only`, `Darwinex-Demo` (build `6410`), `oos_promotion_policy: professional` (v4), `1000` MC simulations (`cost`, `reorder`, `bootstrap`, `dropout` `0.1`, `P95 DD <= 25%`, `P10 >= 1%`, ruin `75% / <= 5%`) with per-market incremental `cost_stress`, standing full `3x3` two-axis optimization grid (`max_grid_points=9`, `selection="full"`, `zone-median-v2` radius `0.5`: `v1` `body_min_atr_x100 {15,25,35}` x `tp_atr_x10 {15,20,25}`; `v2` `body_min_atr_x100 {20,35,50}` x `tp_atr_x10 {20,30,40}`), `distribution-oat-v1` / `distribution-v1` (`0.80` / `0.50`, `step=5`), WF `6` folds on `M15`/`M5` and `5` folds on `H1` (`230d`, `10` trades, `0.60` / `0.50`).

## Qualified Strategy Library Versions

Both revisions are registered and technically qualified (`qualified = true`, `eligible_for_compatibility_execution = true`) in the Strategy Library (`0` static findings, `0` compile diagnostics; smoke and semantic passed):

| Version | Library Strategy ID | Version ID | Manifest SHA-256 | Status |
| --- | --- | --- | --- | --- |
| v1 | `strategy-20261228-eurusd-m15-ny-body-mom-v1-003` | `v-9b71eadce93fb412b84ad18d60097dcc` | `50436d999bf39ac3c787db643cc75ceb8b566b8e3d11326e5704b9072db67014` | qualified |
| v2 | `strategy-20261228-eurusd-h1-ny-body-mom-v2-001` | `v-101295ae46bc7cf034d2ae6861aa9dbf` | `7b96fec07a866ccea86f2dc4539258ea0c929741b0cca5ed892f3b1b3cb34b6d` | qualified |

## Campaign Summary (v1)

All table metrics below are the **base in-sample backtest** (`2022-01-01..2025-10-31`, USD `10,000` capital), matching `scripts/ea_runs_summary.py`.

| Asset | TF | Mission ID | Outcome | Stop Stage | Base IS Net (USD) | PF | Trades | Max DD % | Win Rate | OOS |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| EURUSD | M15 | `20261228-eurusd-m15-ny-body-mom-v1-004` | REJECTED | optimization | -8,317.76 | 0.83 | 2035 | 86.56% | 43.9% | — |
| EURUSD | M5 | `20261228-eurusd-m5-ny-body-mom-v1-001` | TECH_STOP | semantic (128 MiB cap) | — | — | — | — | — | — |
| EURUSD | H1 | `20261228-eurusd-h1-ny-body-mom-v1-001` | REJECTED | optimization | -242.91 | 0.97 | 632 | 8.55% | 50.0% | — |
| XAUUSD | H1 | `20261228-xauusd-h1-ny-body-mom-v1-001` | REJECTED | walkforward | -215.56 | 0.97 | 649 | 10.10% | 49.2% | — |
| XTIUSD | H1 | `20261228-xtiusd-h1-ny-body-mom-v1-001` | REJECTED | sensitivity | -743.31 | 0.93 | 571 | 13.47% | 46.8% | — |
| GBPUSD | H1 | `20261228-gbpusd-h1-ny-body-mom-v1-001` | REJECTED | optimization | -1,116.00 | 0.87 | 656 | 16.54% | 48.9% | — |
| USDJPY | H1 | `20261228-usdjpy-h1-ny-body-mom-v1-001` | PAUSED_PRE_EVAL | swap ceiling (-88.0) | — | — | — | — | — | — |

- **`EURUSD M15` (`-004`, `spread=4`, `swap=-7.2/1.1`, `comm=2.5`):** Return/DD `-0.9202`, `4,070` deals, DD `9,038.91 USD`, stagnation `1,381.01d`, payoff `-4.09`, net WR `42.65%` (breakeven `47.25%`, `-4.19 SE`), avg win/loss `+48.00/-40.40`, final `1,682.24 USD`, recorded commissions `-5,258.88 USD`, swap `0.00 USD`, median hold `0.0414d` (~60 min). Grid `0/9` profitable (`-8,891.57..-5,880.01`, PF `0.82..0.89`).
- **`EURUSD M5` (`-001`, `spread=5`, `swap=-7.2/1.1`):** Passed `compile`, `static`, and `smoke` (`smoke_diagnostics=false`), stopped at `run_semantic` (`GenerationConfigError: append exceeds capture limit`) because `v1` emits `SIGNAL_EVAL` on every closed bar including outside `09:30-12:00 NY`, exceeding `MAX_DIAGNOSTIC_CAPTURE_LIMIT_BYTES = 134217728` (`0` backtests, `0` OOS spent).
- **`EURUSD H1` (`-001`, `spread=5.0`, `swap=-7.2/1.1`, `comm=2.5`):** Return/DD `-0.2689`, `1,264` deals, DD `903.32 USD`, stagnation `980.00d`, payoff `-0.38`, net WR `47.94%`, avg win/loss `+26.72/-24.52`, final `9,757.09 USD`, comm `-1,130.41`, swap `-4.32`. Grid `0/9` profitable (`-848.08..-161.84`, PF `0.92..0.98`).
- **`XAUUSD H1` (`-001`, `spread=43.0`, `swap=0.0/0.0`, `comm=5.0`):** Return/DD `-0.2028`, `1,298` deals, DD `1,062.69 USD`, stagnation `1,103.96d`, payoff `-0.33`, net WR `48.84%`, avg win/loss `+24.17/-22.27`, final `9,784.44 USD`, comm `-577.17`, swap `0.00`. Grid `3/9` profitable; selected `{body_min=15, tp=25}` (`+223.72 USD`, PF `1.02`, `768` trades). Passed `sensitivity`. Rejected at `walk-forward`: `2/5 = 0.40 < 0.60`, `max_fold_profit_share = 0.7426 > 0.50` (`+286.64`, `-237.23`, `+827.17`, `-653.06`, `-41.62`).
- **`XTIUSD H1` (`-001`, `spread=5.0`, `swap=+37.9/-89.2`, `comm=0.0025`, rollover `[0,1,1,1,1,1,0]`):** Return/DD `-0.5158`, `1,142` deals, DD `1,441.09 USD`, stagnation `497.00d`, payoff `-1.30`, net WR `46.76%`, avg win/loss `+35.05/-32.89`, final `9,256.69 USD`, comm `-234.91`, swap `0.00`. Grid `2/9` profitable; selected `{body_min=35, tp=15}` (`+365.27 USD`, PF `1.05`, `447` trades). Rejected at `sensitivity` (`4/6 = 0.6667 < 0.80`, `p25_neighbor_net_profit = -190.64 < 0`).
- **`GBPUSD H1` (`-001`, `spread=8.0`, `swap=-4.6/-2.6`, `comm=2.5`):** Return/DD `-0.6665`, `1,312` deals, DD `1,674.37 USD`, stagnation `1,385.04d`, payoff `-1.70`, net WR `46.95%`, avg win/loss `+25.13/-24.34`, final `8,884.00 USD`, comm `-1,053.03`, swap `0.00`. Grid `0/9` profitable (`-1,257.97..-768.14`, PF `0.86..0.89`).
- **`USDJPY H1` (`-001`, `spread=11.0`, `swap=+37.5/-88.0`):** Paused pre-eval (`campaigns=0`, `0` backtests, `0` OOS) because `swap_short=-88.0` exceeded the approved `|85.0|` ceiling.
- **Retained pre-eval `EURUSD M15 v1` directories (`0` backtests, `0` OOS):** `20261228-eurusd-m15-ny-body-mom-v1-001` (`--capture-professional` campaign row collision + finding B5 dual-false no-trade examples), `-002` (`PendingRegistryRefusal` in elevated PowerShell before switching to Git Bash), and `-003` (authored/verified/published `v1`, stopped pre-backtest on `body_min` sensitivity `step=10`).

## Campaign Summary (v2)

All `5` `H1` runs executed cleanly (`RUNNER_EXIT=0`, `0` technical faults, `0` OOS spent) using exact immutable reuse of `v-101295ae46bc7cf034d2ae6861aa9dbf` (`EURUSD` authored, other four reused).

| Asset | TF | Mission ID | Outcome | Stop Stage | Base IS Net (USD) | PF | Trades | Max DD % | Win Rate | Grid (3x3) |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| EURUSD | H1 | `20261228-eurusd-h1-ny-body-mom-v2-001` | REJECTED | optimization | -2,363.52 | 0.82 | 612 | 24.06% | 41.0% | 0/9 (`-2,946..-1,575`) |
| XAUUSD | H1 | `20261228-xauusd-h1-ny-body-mom-v2-001` | REJECTED | optimization | -787.72 | 0.94 | 612 | 19.79% | 45.4% | 0/9 (`-1,181..-764`) |
| XTIUSD | H1 | `20261228-xtiusd-h1-ny-body-mom-v2-001` | REJECTED | optimization | -3,667.51 | 0.76 | 596 | 36.68% | 38.1% | 0/9 (`-3,895..-1,983`) |
| GBPUSD | H1 | `20261228-gbpusd-h1-ny-body-mom-v2-001` | REJECTED | optimization | -1,535.79 | 0.88 | 626 | 17.17% | 44.2% | 0/9 (`-2,334..-778`) |
| USDJPY | H1 | `20261228-usdjpy-h1-ny-body-mom-v2-001` | REJECTED | optimization | -2,471.47 | 0.82 | 670 | 26.08% | 44.3% | 0/9 (`-2,973..-2,228`) |

- **`EURUSD H1 v2` (`spread=4.0`, `swap=-7.0/+0.9`, `comm=2.5`):** Return/DD `-0.9823`, `1,224` deals, DD `2,406.23 USD`, stagnation `1,399.00d`, payoff `-3.86`, net WR `40.52%`, avg win/loss `+44.67/-35.16`, final `7,636.48 USD`, comm `-760.40`, swap `-155.80`.
- **`XAUUSD H1 v2` (`spread=41.0`, `swap=-55.7/+31.3`, `comm=5.0`):** Return/DD `-0.3836`, `1,224` deals, DD `2,053.41 USD`, stagnation `1,308.79d`, payoff `-1.29`, net WR `43.46%`, avg win/loss `+42.08/-35.51`, final `9,212.28 USD`, comm `-387.19`, swap `-239.92`.
- **`XTIUSD H1 v2` (`spread=5.0`, `swap=+36.8/-90.3`, `comm=0.0025`):** Return/DD `-1.0000`, `1,192` deals, DD `3,667.51 USD`, stagnation `1,398.74d`, payoff `-6.15`, net WR `38.26%`, avg win/loss `+51.19/-40.40`, final `6,332.49 USD`, comm `-187.09`, swap `-313.42`.
- **`GBPUSD H1 v2` (`spread=7.0`, `swap=-4.6/-2.6`, `comm=2.5`):** Return/DD `-0.8853`, `1,252` deals, DD `1,734.74 USD`, stagnation `1,385.19d`, payoff `-2.45`, net WR `43.45%`, avg win/loss `+42.13/-35.59`, final `8,464.21 USD`, comm `-712.61`, swap `-178.58`.
- **`USDJPY H1 v2` (`spread=7.0`, `swap=+37.5/-88.0`, `comm=2.5`, authorized `|swap| <= 95.0`):** Return/DD `-0.9403`, `1,340` deals, DD `2,628.43 USD`, stagnation `1,393.88d`, payoff `-3.69`, net WR `44.03%`, avg win/loss `+36.03/-32.78`, final `7,528.53 USD`, comm `-695.94`, swap `-316.49`.

## Key Empirical Findings & Closure Decision

- **Closure decision:** Family formally closed with **`0` approved strategies**, **`0` OOS looks spent**, and **`10/10` executed runs rejected before Monte Carlo/Model 4/OOS**. No `v3` revision planned.
- **Empirical pattern:** Across `10` executed runs and `90` optimization grid cells (`v1` + `v2`), **`0/10` base IS runs were profitable** and only **`5/90` grid points** (`3/9` `XAUUSD H1 v1`, `2/9` `XTIUSD H1 v1`) were positive — both failing robustness (`walk-forward` and `sensitivity`). In `EURUSD M15 v1`, losses (`-8,317.76 USD`) exceeded commissions (`-5,258.88 USD`), leaving `-3,058.88 USD` gross loss. In `v2`, adding `EMA(50)` trend alignment, prior-bar breakout, wider stops (`1.5/3.0 ATR`), and a `6`-bar hold degraded performance across every asset (`5/5` rejected at `optimization`, `0/45` profitable) and added `-155.80` to `-316.49 USD` in rollover swaps.
- **Operational notes:** Run mission scaffolding, `rtb.doctor --prepare-professional-profile` (never `--capture-professional`), `scripts/run_unattended_mission.py`, and Strategy Library publication inside Git Bash so `<HOST>\<USER>` owns pending objects (`TokenOwner == TokenUser`). Dual-direction no-trade `acceptance_examples` must set only one expected signal `false` (finding B5). Bound `SIGNAL_EVAL` logging (`v2`) avoids the hardcoded `128 MiB` `run_semantic` diagnostic capture limit on lower timeframes.
- **Retained evidence:** All mission databases, logs, and publication receipts remain untouched under gitignored `backend/var/missions/` and `backend/var/reports/`.
