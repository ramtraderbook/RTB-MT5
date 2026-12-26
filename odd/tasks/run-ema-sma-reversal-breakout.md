# Family Closure: rtb-ema-sma-reversal-breakout (v1)

## Scope

- **EA Family:** `rtb-ema-sma-reversal-breakout` — generic MQL5 EA (`_Symbol`, `PERIOD_CURRENT`, server-time inputs; no hardcoded symbols, timeframes, or date literals). Reversal breakout strategy: setup filter (`EMA(20)` falling and `Close[1] < SMA(30)[1]` for Long; `EMA(20)` rising and `Close[1] > SMA(30)[1]` for Short), pending STOP entries beyond `Highest/Lowest Open(30) +/- 0.50 * SmallestRange(25)` with 1-bar validity, duplicate trades disabled (`max_positions = 1`), and pending replacement allowed while flat; exits: fixed SL/TP (`30/100` pips default; operator-approved `200/500/200` pips = `$2/$5/$2` for `XAUUSD`), closed-bar trailing stop (`50` pips default / `200` pips on `XAUUSD`) with breakeven floor, `24`-bar time exit, and Friday `>= 20:00` server-time forced exit.
- **Markets Evaluated:** `EURUSD` (`H1` and `M15`), `XAUUSD` (`M15`), `USDJPY` (`M15`), `XTIUSD` (`M15`), and `GBPUSD` (`M15`) (`5` executed surfaces and `1` pre-eval weekend ceiling pause; `0` approved for demo; `0` OOS spent).
- **Windows & Sizing:** IS `2022-01-01` to `2025-10-31` (`validation 2024-11-01` to `2025-10-31`), OOS `2025-11-01` to `2026-08-30`, USD `50` initial price-stop risk per trade before costs on USD `10,000` simulated capital (`fixed_cash_risk`, `min_lot=0.01`, `max_lot=100.0`).
- **Monte Carlo Policy:** `1000` simulations (`cost`, `reorder`, `bootstrap`, `dropout` `0.1`), `P95` max drawdown `<= 25%`, `P10` net profit `>= 1%`, ruin `75%` critical loss `<= 5%`, with `Darwinex-Demo` incremental `cost_stress`.
- **Pipeline Pins:** `desatendido`, `funnel-v1`, `real-ticks-only`, `Darwinex-Demo` (build `6410`), `oos_promotion_policy: professional` (v4), `zone-median-v2` (radius `0.5`), `distribution-oat-v1` / `distribution-v1` (`0.80` profitable neighbors, `0.50` median retention), WF `5` folds on `H1` / `6` folds on `M15` (`230d`, `10` trades, `0.60`, `0.50`).

## Qualified Strategy Library Version

The `v1` revision is registered and technically qualified (`qualified = true`) in the Strategy Library (`0` static findings, `0` compile diagnostics; smoke, semantic, and post-mint smoke refresh passed):

| Version | Library Strategy ID | Version ID | Manifest SHA-256 | Status |
| --- | --- | --- | --- | --- |
| v1 | `strategy-20261226-eurusd-h1-esrb-v1-001` | `v-226448e46da49a6e3d4444fcd11ca818` | `b545a98983c0555b6226c41cd8e3d6efb8c468baa014e69115f6a44779b93238` | qualified |

## Campaign Summary (v1)

All table metrics below are the **base in-sample backtest** (not the optimized point), matching `scripts/ea_runs_summary.py` and `rtb.reporting.pipeline_summary.project`.

| Asset | TF | Mission ID | Outcome | Stop Stage | Base IS Net (USD) | PF | Trades | Max DD % | Win Rate | Capture Notes |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| EURUSD | H1 | `20261226-eurusd-h1-esrb-v1-001` | INSUFFICIENT_EVIDENCE | sensitivity | -163.08 | 0.66 | 15 | 1.99% | 26.67% | `spread=14.0` (weekend `<=20.0` override), `swap=-7.2/+1.1`, `comm=2.5` |
| EURUSD | M15 | `20261226-eurusd-m15-esrb-v1-001` | REJECTED | sensitivity | 404.13 | 1.29 | 88 | 2.72% | 52.27% | `spread=14.0` (weekend `<=20.0` override), `swap=-7.2/+1.1`, `comm=2.5` |
| XAUUSD | M15 | `20261226-xauusd-m15-esrb-v1-002` | INSUFFICIENT_EVIDENCE | walk-forward | 990.83 | 1.34 | 98 | 3.29% | 44.90% | `sl/tp/trail=200/500/200`, `spread=42.0`, `swap=0.0/0.0` (holiday), `comm=5.0` |
| USDJPY | M15 | `20261226-usdjpy-m15-esrb-v1-002` | REJECTED | sensitivity | 126.41 | 1.05 | 101 | 5.04% | 44.55% | `spread=110.0` (weekend `<=150.0` override), `swap=+7.2/-17.3`, `comm=2.5` |
| XTIUSD | M15 | `20261226-xtiusd-m15-esrb-v1-001 / -003` | NEEDS_DECISION | sensitivity / optimization | 285.39 | 1.07 | 139 | 9.13% | 34.53% | `spread=6.0`, `swap=+37.9/-89.2`, `comm=0.0025`; `900s` MT5 stall |
| GBPUSD | M15 | `20261226-gbpusd-m15-esrb-v1-001` | PAUSED | pre-eval ceiling | — | — | — | — | — | `spread=96.0 > 19.0` (weekend), `swap=0.0/0.0`, `0` campaigns |

- **`EURUSD H1`:** Base IS `-163.08 USD` (Return/DD `-0.82`, stagnation `686.21d`, payoff `-10.87`, avg win/loss `+80.44/-42.60`, traded `2022-08-17..2025-08-29`). Optimization selected `{ema:25, sma:24, open:30}`; stopped at sensitivity (`grid point 4 ('sma_period', offset 1)` had `10 < 30` trades).
- **`EURUSD M15`:** Base IS `+404.13 USD` (Return/DD `1.45`, stagnation `549.61d`, payoff `+4.59`, avg win/loss `+39.85/-32.22`). Optimization selected `{ema:25, sma:36, open:30}` (`+679.66`, PF `1.47`, `99` trades); rejected at sensitivity (`profitable_neighbor_fraction = 4/6 = 0.6667 < 0.80`; `sma=30` `-90.18`, `open=20` `-495.71`).
- **`XAUUSD M15` (`-002`):** Base IS `+990.83 USD` (Return/DD `2.83`, stagnation `283.02d`, payoff `+10.11`, avg win/loss `+90.15/-50.00`). Passed optimization (`11/12` selectable, `{ema:25, sma:36, open:40}`, `+619.25`, `68` trades) and **passed full sensitivity** (`6/6` neighbors profitable, PF `1.05..1.79`, `robust_point_fraction = 0.8333`). Stopped at walk-forward `fold 4` (`2024-07-23..2025-03-12`) with `4 < 10` trades (`INSUFFICIENT_EVIDENCE`). Holiday `swap=0.0/0.0` captured on `Darwinex-Demo` (incremental MC swap stress remained active).
- **`USDJPY M15` (`-002`, authorized retry with `1800s` timeout / `retry_budget=0`):** Base IS `+126.41 USD` (Return/DD `0.24`, stagnation `612.88d`, payoff `+1.25`). Optimization selected `{ema:20, sma:36, open:30}` (`+307.27`, PF `1.11`, `128` trades); rejected on all three `distribution-v1` sensitivity criteria (`profitable_neighbor_fraction = 3/6 = 0.50 < 0.80`, `median = 40.795 < 153.635`, `p25 = -112.3625 < 0`; `open=20` dropped to `-3,989.11`, DD `43.41%`).
- **`XTIUSD M15` (`-001` & `-003`):** Base IS `+285.39 USD` (Return/DD `0.29`, stagnation `956.84d`, payoff `+2.05`, avg win/loss `+97.68/-47.34`). `-001` passed optimization (`5/12` selectable, `{15,24,40}`, `+337.97`) and hit the `900s` tester timeout at `sensitivity:1` (`ema=10`); `-003` hit a `900s` MT5 report finalization stall (`report=present`) on optimization point 3, causing `StagedOptimizationBlocked` on automatic retry (`NEEDS_DECISION`, retained without a fourth attempt).
- **`GBPUSD M15` (`-001`):** Paused pre-eval on weekend spread ceiling (`96.0 > 19.0`, holiday `swap=0.0/0.0`, `0` campaigns, `0` backtests).
- **Superseded/aborted evidence retained:** `20261226-eurusd-h1-ema-sma-revbrk-001` (weekend ceiling pause), `-002` (elevated PowerShell `TokenOwner` smoke refusal), `20261226-eurusd-m15-ema-sma-revbrk-001` (unused PowerShell-owned dir), `20261226-xauusd-m15-esrb-v1-001` (materialization `signals.exit_description` mismatch, `0` backtests), `20261226-xtiusd-m15-esrb-v1-002` (`1.02 GB` live MT5 journal rotation at `run_semantic`, `0` backtests), and `20261226-usdjpy-m15-esrb-v1-001` (`900s` timeout at `sensitivity:1`).

## Key Empirical Findings & Status

- **Across `6` target asset/TF surfaces (`0` OOS spent):** `0` strategies were approved for demo.
- **Only `XAUUSD M15` (`200/500/200`) passed full sensitivity:** `6/6` profitable neighbors, base IS `+990.83 USD`, PF `1.34`, DD `3.29%`, before failing walk-forward sample density (`4 < 10` trades in fold 4).
- **Parameter fragility on FX:** Both FX `M15` sensitivity completions (`EURUSD M15` and `USDJPY M15`) showed a sharp parameter cliff when reducing `open_lookback` from `30` to `20`, while `EURUSD H1` was structurally too sparse (`15` IS trades over 3.8 years).
- **Retained evidence:** All mission databases, logs, reports, and publication receipts remain untouched under gitignored `backend/var/missions/` and `backend/var/reports/`.
- **Optional follow-up:** The qualified library version `v-226448e46da49a6e3d4444fcd11ca818` remains available if revisiting `GBPUSD M15` or `XAUUSD M15` (with live non-zero swaps) after Sunday market reopen, or if designing a `v2` that raises trade frequency on `XAUUSD` or replaces fixed-pip exits with ATR scaling.
