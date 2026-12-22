# Family Closure: rtb-keltner-pulse (v1–v5)

## Scope

- **EA Family:** `rtb-keltner-pulse` — generic MQL5 EA (`_Symbol`, `PERIOD_CURRENT`, server-time inputs; no hardcoded symbols, timeframes, or date literals).
- **Markets Evaluated:** `EURUSD`, `GBPUSD`, `USDJPY`, `XTIUSD`, `XAUUSD` across `M15` and `H1` (`v1`–`v4`), followed by `XTIUSD M15` (`v5`).
- **Windows & Sizing:** IS `2022-01-01` to `2025-10-31`, OOS `2025-11-01` to `2026-08-30`, USD 50 initial price-stop risk per trade before costs on USD 10,000 simulated capital (`fixed_cash_risk`, `min_lot=0.01`, `max_lot=100.0`).
- **Monte Carlo Policy:** `1000` simulations (`cost`, `reorder`, `bootstrap`, `dropout` `0.1`), `P90` max drawdown `<= 25%`, `P10` net profit `>= 1%`, ruin `75%` critical loss `<= 5%`.

## Qualified Strategy Library Versions

All five revisions are registered and technically qualified (`qualified = true`, `eligible_for_compatibility_execution = true`) in the operational Strategy Library (`http://127.0.0.1:8010/strategy-library?include_sources=true`):

| Version | Design / Library ID | Version ID | Status |
| --- | --- | --- | --- |
| v1 | `strategy-20261219-eurusd-m15-keltner-pulse-v1-003` | `v-ad486082b8bc26700e0eb2ee641fdb52` | qualified |
| v2 | `strategy-20261220-eurusd-m15-keltner-pulse-v2-001` | `v-1f4de1c1e72f0d7bf1ee798583b96b77` | qualified |
| v3 | `strategy-20261220-eurusd-m15-keltner-pulse-v3-001` | `v-5ad1768113486c14b56159bdeafa888a` | qualified |
| v4 | `strategy-20261221-eurusd-m15-keltner-pulse-v4-002` | `v-2f733afd0ab3586a7b80f3e8ac6fa557` | qualified |
| v5 | `strategy-20261222-xtiusd-m15-keltner-pulse-v5-002` | `v-7efd9c94af4d417177678f7ffd445bbb` | qualified |

## Version Progression Summary

### v1–v3
- **v1:** Closed with 0 approved candidates across the 10-RUN batch; `USDJPY M15` (`20261219-usdjpy-m15-keltner-pulse-v1-c001`) reached OOS and was `rejected`.
- **v2:** Closed with 0 approved candidates and 0 OOS spent (4 H1 RUNs stopped with `< 30` trades, 1 transient mint error retried cleanly).
- **v3:** Closed with 0 approved candidates and 0 OOS spent (6 `CANDIDATE_REJECTED`, 4 `INSUFFICIENT_EVIDENCE` due to H1 sensitivity sample starvation at `kc_period=10` and premature fixed-R/ATR trailing exits).

### v4 (R-normalized trailing + widened KC bounds, 10 RUNs)
`v4` normalized trailing activation to real initial stop risk (`1.5R`, `2.0*ATR` closed-bar leash) and re-centered KC optimization bounds (`kc_period=25` `[15..45]`, `kc_mult_x10=20` `[14..29]`). All 10 RUNs passed initial IS and optimization (`0` `INSUFFICIENT_EVIDENCE`):

| Asset | TF | Verdict | Stopping Stage | Selected IS Net (USD) | PF | Trades | Max DD % | Win Rate | OOS Net (USD) | PF OOS | Trades OOS |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| EURUSD | M15 | REJECTED | Walk-Forward | 1303.11 | 1.13 | 357 | 9.51% | 42.02% | — | — | — |
| EURUSD | H1 | REJECTED | Sensitivity | 315.29 | 1.06 | 189 | 5.66% | 39.15% | — | — | — |
| GBPUSD | M15 | REJECTED | Sensitivity | 650.79 | 1.07 | 333 | 15.48% | 40.24% | — | — | — |
| GBPUSD | H1 | REJECTED | Monte Carlo | 901.70 | 1.48 | 85 | 2.86% | 51.76% | — | — | — |
| USDJPY | M15 | REJECTED | Walk-Forward | 3616.22 | 1.45 | 307 | 3.89% | 46.25% | — | — | — |
| USDJPY | H1 | REJECTED | Walk-Forward | 2184.57 | 1.26 | 305 | 11.10% | 41.31% | — | — | — |
| XTIUSD | M15 | POSITIVE_INCONCLUSIVE | Out-of-Sample | 2462.14 | 1.35 | 274 | 4.32% | 44.53% | 484.20 | 1.32 | 60 |
| XTIUSD | H1 | REJECTED | Sensitivity | 325.03 | 1.13 | 105 | 5.23% | 39.05% | — | — | — |
| XAUUSD | M15 | REJECTED | Walk-Forward | 1554.41 | 1.12 | 428 | 7.05% | 39.25% | — | — | — |
| XAUUSD | H1 | REJECTED | Walk-Forward | 1310.26 | 1.86 | 88 | 2.68% | 55.68% | — | — | — |

- **XTIUSD M15 (`20261221-xtiusd-m15-keltner-pulse-v4-001`):** Passed Optimization (`kc_period=20, kc_mult_x10=23, sl_atr_x10=25`), Sensitivity (`0.6667`), Walk-Forward (`5/6 = 0.8333`, max fold share `0.3129`), Monte Carlo (`profit_p10=233.40`, `dd_p90=1214.50`, `risk_of_ruin=0.0`), and Model 4 Winner Revalidation (`1969.05 USD`, PF `1.28`, `270` trades). In OOS (`2025-11-01`..`2026-08-30`) it earned `+484.20 USD` (`PF 1.32`, `60` trades) and cleared all rules except statistical significance (`43.33%` vs `36.74%` breakeven, 95% CI `30.79%..55.87%`, `~217` trades needed). OOS is consumed; eligible only for optional demo observation.

### v5 (Dual continuation anchor on XTIUSD M15)
- **Mission:** `20261222-xtiusd-m15-keltner-pulse-v5-002` (clean Git Bash retry after `-001` pre-mint complexity/ownership stops).
- **Hypothesis:** Replace pure `D1 High[1]/Low[1]` STOP anchor with `MathMax(D1 High[1], bar1.high)` / `MathMin(D1 Low[1], bar1.low)` to capture continuation breakouts blocked in `v4` by `distance <= 0`.
- **Outcome:** `REJECTED` (`CANDIDATE_REJECTED`) at Optimization (`all_points_unprofitable`: `0/12` grid points profitable with `>= 30` trades). Semantic checks verified `255` long and `405` short continuation anchors, and `initial_is` nearly doubled trades (`784` vs `406`), but expectancy inverted cleanly (`-2287.93 USD`, `PF 0.90`, max DD `31.75%`, win rate `37.24%`). OOS was not reached. Proves extended continuations already past `D1 High[1]/Low[1]` carry negative expectancy on `XTIUSD M15`.

## Final Results & Catalog Verification

- **Both Final Results Pages:** `FinalResultsPage` (`/final-results`) and `/reports/final-results.html` share `/final-results-report` (`source_coverage` healthy). Both list `20261221-xtiusd-m15-keltner-pulse-v4-c001` (`XTIUSD M15`, `verdict=positive_inconclusive`) and `20261219-usdjpy-m15-keltner-pulse-v1-c001` (`USDJPY M15`, `verdict=rejected`), and both detail endpoints (`/final-results/sources/...` and `/final-results-report/sources/...`) serve HTTP 200. (Note: the header link `Approved results report` filters by `?verdict=approved`, so `positive_inconclusive` requires clearing the filter or selecting `Positivo no concluyente`.)
- **Closure Decision:** Family closed with 0 approved strategies (`XTIUSD M15` `v4` remains optional for demo observation).
