# Family Closure: rtb-ichimoku-tema-breakout (v1–v3)

## Scope

- **EA Family:** `rtb-ichimoku-tema-breakout` — generic MQL5 EA (`_Symbol`, `PERIOD_CURRENT`, server-time inputs; refuses `>= D1`; no hardcoded symbols, timeframes, or date literals).
- **Markets Evaluated:** `EURUSD` (`H1` and `M15` in `v1`), `GBPUSD` (`H1`), `USDJPY` (`H1`), `XTIUSD` (`H1`), and `XAUUSD` (`H1`) across `v1`–`v3` (`11` completed RUNs, `0` approved for demo).
- **Windows & Sizing:** IS `2022-01-01` to `2025-10-31` (`validation 2024-11-01` to `2025-10-31`), OOS `2025-11-01` to `2026-08-30`, USD `50` initial price-stop risk per trade before costs on USD `10,000` simulated capital (`fixed_cash_risk`, `min_lot=0.01`, `max_lot=100.0`).
- **Monte Carlo Policy:** `1000` simulations (`cost`, `reorder`, `bootstrap`, `dropout` `0.1`), `P95` max drawdown `<= 25%`, `P10` net profit `>= 1%`, ruin `75%` critical loss `<= 5%`, with `Darwinex-Demo` incremental `cost_stress`.
- **Pipeline Pins:** `desatendido`, `funnel-v1`, `oos_promotion_policy: professional` (v4), `zone-median-v2` (radius `0.5`, shortlist `k=2`), `distribution-oat-v1` / `distribution-v1` (`0.80` profitable neighbors, `0.50` median retention), WF `5` folds on `H1` (`230d`, `10` trades, `0.66`, `0.45`).

## Qualified Strategy Library Versions

All three revisions are registered and technically qualified (`qualified = true`) in the Strategy Library:

| Version | Library Strategy ID | Version ID | Manifest SHA-256 | Status |
| --- | --- | --- | --- | --- |
| v1 | `strategy-20261224-eurusd-h1-ichimoku-tema-breakout-003` | `v-ed2b35e291a1f0bceac51e485140eb9e` | `db6564343aba7e26647c04bd60510b48d62c6e025b0309e861ae71e55ccee95e` | qualified |
| v2 | `strategy-20261225-eurusd-h1-itb-v2-001` | `v-9b9c9a6eda0e6a5727062347f8d43cee` | `bc81909ec41311279610a4ee5c99c40f9a9ec31dd021ebc456262aaaf0b32292` | qualified |
| v3 | `strategy-20261225-xtiusd-h1-itb-v3-001` | `v-90df62cf6d755dda5bfd2d440b07a0df` | `2688faa083fc921218f77bc7e3f2f059e7ee8fe9656d2baa23eaaeb2e570883e` | qualified |

## Version Progression Summary

All table metrics below are the **base in-sample backtest** (not the optimized point), matching `scripts/ea_runs_summary.py` and `rtb.reporting.pipeline_summary.project`.

### v1 (Fixed-pip SL/TP, lagging TEMA anchor — 6 completed RUNs)

Fixed `35/195` pip SL/TP (operator-approved `350/1950` pips for `XAUUSD` only), `TEMA(14) +/- buffer*BBWR*TEMA` pending STOP, `24`-bar expiry, `36`-bar time exit, Friday `19:00` exit.

| Asset | TF | Mission ID | Outcome | Rejection Stage | Base IS Net (USD) | PF | Trades | Max DD % | Win Rate | OOS Net | PF OOS | Trades OOS |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| EURUSD | H1 | `20261224-eurusd-h1-ichimoku-tema-breakout-003` | REJECTED | sensitivity | -380.69 | 0.95 | 295 | 14.20% | 38.3% | — | — | — |
| EURUSD | M15 | `20261224-eurusd-m15-itb-v1-001` | REJECTED | sensitivity | -1,084.80 | 0.94 | 1012 | 18.10% | 45.4% | — | — | — |
| GBPUSD | H1 | `20261224-gbpusd-h1-itb-v1-001` | REJECTED | sensitivity | -175.27 | 0.98 | 324 | 22.53% | 30.9% | — | — | — |
| USDJPY | H1 | `20261224-usdjpy-h1-itb-v1-001` | REJECTED | walkforward | 1,294.40 | 1.13 | 306 | 14.91% | 31.0% | — | — | — |
| XTIUSD | H1 | `20261224-xtiusd-h1-itb-v1-002` | REJECTED | oos | 5,146.36 | 1.43 | 325 | 11.17% | 24.9% | -21.99 | 0.99 | 75 |
| XAUUSD | H1 | `20261224-xauusd-h1-itb-v1-002` | REJECTED | sensitivity | -389.25 | 0.97 | 337 | 18.41% | 16.3% | — | — | — |

- **`XTIUSD H1` (`-002`, authorized retry after `-001` crash):** Passed optimization (`{14,3,14}`), sensitivity (`0.8333`), walk-forward (`5/5 = 1.0`, max fold share `0.3412`), Monte Carlo (`dd_p95=2331.56 / 23.32%`, `profit_p10=+1347.48 / 13.47%`, `risk_of_ruin=0.0%`), and decisive Model 4 revalidation (`PASS`). In Final OOS (`2025-11-01`..`2026-08-30`, 1 look spent) it ended at `-21.99 USD` (`PF 0.99`, `75` trades, `15/75 = 20.00%` vs `20.11%` breakeven, 95% CI `10.95%..29.05%`, `likely_inconclusive` vs `191` advisory trades).
- **Capture notes:** Both `XTIUSD H1 -002` and `XAUUSD H1 -002` captured holiday `swap_long/short = 0.0/0.0` on `Darwinex-Demo` (incremental MC swap stress remained active).
- **Superseded/aborted evidence retained:** `20261224-eurusd-h1-ichimoku-tema-breakout-001`, `-002`, `20261224-eurusd-m15-ichimoku-tema-breakout-001`, `20261224-xtiusd-h1-itb-v1-001`, and `20261224-xauusd-h1-itb-v1-001`.

### v2 (Leading-edge anchor, ATR SL, R-multiple TP, delayed `+1.5R / 1.5 ATR` trailing — 3 completed RUNs, 2 paused)

Replaced fixed-pip SL/TP with `sl_atr_x10 * ATR(14)` (grid `{12,15,18}`), `tp_r_x10 * SL` (grid `{25,35,45}`), leading-edge `max/min(Close[1], TEMA(14)[1])` STOP anchor (`buffer_mult_x100` grid `{10,20,30}`), and delayed closed-bar ATR trailing stop (`+1.5R` activation, breakeven floor, `1.5*ATR` trail). Executed `2026-12-25` under operator-authorized holiday spread ceiling override (option B).

| Asset | TF | Mission ID | Outcome | Rejection Stage | Base IS Net (USD) | PF | Trades | Max DD % | Win Rate | Capture Notes |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| EURUSD | H1 | `20261225-eurusd-h1-itb-v2-001` | REJECTED | optimization | -176.57 | 0.98 | 344 | 10.79% | 32.6% | `spread=14.0` (holiday), `swap=0.0/0.0` |
| GBPUSD | H1 | `20261225-gbpusd-h1-itb-v2-001` | PAUSED | pre-eval ceiling | — | — | — | — | — | `spread=96.0 > 40.0`, `0` campaigns |
| USDJPY | H1 | `20261225-usdjpy-h1-itb-v2-001` | PAUSED | pre-eval ceiling | — | — | — | — | — | `spread=110.0 > 40.0`, `0` campaigns |
| XTIUSD | H1 | `20261225-xtiusd-h1-itb-v2-001` | REJECTED | walkforward | 1,649.98 | 1.19 | 296 | 6.32% | 37.5% | normal (`spread=6.0`, `swap=+37.9/-89.2`) |
| XAUUSD | H1 | `20261225-xauusd-h1-itb-v2-001` | REJECTED | walkforward | 1,165.00 | 1.13 | 304 | 10.20% | 35.2% | `spread=42.0`, `swap=0.0/0.0` (holiday) |

- **`XTIUSD H1`:** Passed optimization (`{15,35,10}`), sensitivity (`0.8333`), and achieved `5/5` profitable walk-forward folds; rejected solely on `max_fold_profit_share = 0.4832 > 0.45`.
- **`XAUUSD H1`:** Flipped from `v1` (`-389.25`, PF `0.97`, DD `18.41%`, WR `16.3%`, sens rejected) to `+1,165.00` (PF `1.13`, DD `10.20%`, WR `35.2%`, sens `1.0` passed); rejected at walk-forward (`3/5 = 0.60`, `max_fold_profit_share = 0.6652`).

### v3 (Tenkan/Kijun alignment + min Kumo thickness `0.3 ATR` + wider exits — 2 completed commodities RUNs)

Added `Tenkan[1] >/< Kijun[1]` alignment, `|SpanA[1]-SpanB[1]| >= 0.3 * ATR(14)` minimum Kumo thickness, wider TP (`tp_r_x10` grid `{30,40,50}`), wider trailing (`+2.0R / 2.0 ATR`), and `48`-bar time exit. Executed under normal `Darwinex-Demo` ceilings (operator option A while FX remained closed for the Friday/Christmas weekend until Sunday `2026-12-27 17:05 NY`).

| Asset | TF | Mission ID | Outcome | Rejection Stage | Base IS Net (USD) | PF | Trades | Max DD % | Win Rate | Capture Notes |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| XTIUSD | H1 | `20261225-xtiusd-h1-itb-v3-001` | REJECTED | sensitivity | 635.68 | 1.12 | 174 | 6.23% | 33.9% | normal (`spread=6.0`, `swap=+37.9/-89.2`) |
| XAUUSD | H1 | `20261225-xauusd-h1-itb-v3-002` | REJECTED | walkforward | 249.84 | 1.05 | 170 | 9.63% | 32.4% | `spread=42.0`, `swap=0.0/0.0` (holiday) |

- **`XTIUSD H1`:** Rejected at sensitivity (`median_neighbor_net_profit: 481.29 < 536.755`; opt `{15,30,30}`).
- **`XAUUSD H1`:** `-001` hit transient `ProcessLaunchError('owned terminal cleanup failed at sanitized final inventory')` (`NEEDS_DECISION`, retained as evidence); authorized retry `-002` passed opt (`{12,30,10}`) and sensitivity (`1.0`), then rejected at walk-forward (`3/5 = 0.60`, `max_fold_profit_share = 0.5583`).
- **FX weekend pause:** `20261225-eurusd-h1-itb-v3-001` and `-002` paused cleanly pre-eval (`spread=14.0 > 8.0`, swaps restored `-7.2/+1.1`, `0` campaigns).

## Key Empirical Findings & Status

- **Across `11` completed RUNs (`v1`–`v3`):** `0` strategies approved for demo; `1` RUN (`XTIUSD H1 v1`) reached Final OOS (`-21.99 USD`, inconclusive sample).
- **`v2` outperformed both `v1` and `v3`:** `v2` fixed `v1`'s fixed-pip cross-asset brittleness (halving `XTIUSD` DD and flipping `XAUUSD` profitable with `1.0` sensitivity), whereas `v3`'s entry filters cut `~43%` of trades and sharply degraded IS on both commodities (both `v3` optimizations selected the minimum `3.0R` TP).
- **Retained evidence:** All mission databases, logs, and publication receipts remain untouched under gitignored `backend/var/missions/`.
- **Optional follow-up:** If revisiting after Sunday `2026-12-27 17:05 NY` (`22:05 UTC`) market reopen, `v2` (`v-9b9c9a6eda0e6a5727062347f8d43cee`) remains qualified for clean FX runs on `EURUSD`, `GBPUSD`, and `USDJPY` (and `XAUUSD` with real swaps).
