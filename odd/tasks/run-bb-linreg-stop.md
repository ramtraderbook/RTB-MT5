# Family Closure: bb-linreg-range-stop (v1) & bb-linreg-trend-stop (v2.1)

## Scope

- **EA Family:** `bb-linreg-range-stop` (v1) and its approved revision `bb-linreg-trend-stop` (v2.1). Generic MQL5 EAs (`_Symbol`, `PERIOD_CURRENT`; no hardcoded symbol, timeframe, or date literals). Pending STOP entries from Bollinger open extremes at shift 2, a linear-regression endpoint and the smallest/largest high-low range; `1.9 * ATR(35)` stop, `5.6%` price target, Friday 19:00 cutoff, pending order expiry after 36 bars, `USD 50` fixed cash risk on `USD 10,000` simulated capital, `max_positions = 1`.
  - **v1 (`Bollinger + LinReg Range Stop`):** BB deviation `2.4`, no trend or distance filter, exit after `14` completed bars.
  - **v2.1 (`Bollinger + LinReg Trend Stop`):** BB deviation `2.0`, SMA200 trend filter, signed SMA480 distance test in the trade direction `<= 7` ATR (price on the far side of SMA480 is allowed), exit after `24` completed bars; every other rule keeps v1 behaviour. Approved rules, approvals and log are in [bb-linreg-trend-stop-v2-1.md](bb-linreg-trend-stop-v2-1.md).
- **Markets Evaluated:**
  - `v1`: EURUSD H1/M15, GBPUSD H1, USDJPY H1, XAUUSD H1, XTIUSD H1 (`9` missions, including two retired technical stops and one separately minted XTIUSD source).
  - `v2.1`: EURUSD, GBPUSD (`-001` stopped, repeated as `-002`), USDJPY, XTIUSD, XAUUSD, AUDCAD, all H1 (`7` missions). `SP500` was not run: real-tick history starts `2023-03-25` (only `10` simulated trades `2023-04..2024-10`).
- **Windows, Sizing & Pipeline Pins:** IS `2022-01-01..2024-10-31` (validation `2024-11-01..2025-10-31`), OOS `2025-11-01..2026-08-30` (`1` OOS look per mission), `USD 10,000` capital, `USD 50` initial risk, `desatendido`, `funnel-v1`, `real-ticks-only`, `Darwinex-Demo`, `oos_promotion_policy: professional` (v4), `3x3` optimization grid `bb_period {40,50,60}` x `sl_atr_x10 {15,19,23}` (`zone-median-v2`, radius `0.5`, `max_grid_points=9`, `min_trades=30`), `distribution-oat-v1` / `distribution-v1` sensitivity (`0.80` profitable neighbors, `0.50` median retention, `30` trades per point), WF `5` folds on H1 (`230d`, `10` trades, `0.60` / `0.50`), MC `1000` simulations (`P95 DD <= 25%`, `P10 >= +1%`, ruin `75%` / `<= 5%`). EURUSD v2.1 used the v1 `-003` mission costs; GBPUSD, USDJPY, XTIUSD, XAUUSD and AUDCAD used the approved per-asset `assets.json` costs.

## Strategy Library Versions

| Version | Library Strategy ID | Version ID | Manifest SHA-256 | Status |
| --- | --- | --- | --- | --- |
| v1 | `strategy-20261228-eurusd-h1-bb-linreg-range-003` | `v-ce09617d9da79c3c5b71c809f60bd18d` | `59a7a30f21b2d6554812b38c677afd49a1d1fd3760be1605b82f22fbb42f9023` | qualified (do not use for demo or real) |
| v2.1 | `strategy-20261229-eurusd-h1-bb-linreg-trend-001` | `v-a393866e443c5de2627532b168227c6f` | `609d6783e05b98ba4486aa04ec510cd006afe739b39217f8be9864e4ac367f62` | qualified (do not use for demo or real) |

- `v2.1` was qualified by one operator-authorized post-mint smoke.
- `v1 XTIUSD -002` used a separately minted source with `lot_ok` telemetry; it is **not** published in the library.

## Campaign Summary (v1)

Base in-sample backtest metrics, matching `scripts/ea_runs_summary.py` and `scripts/run_unattended_mission.py --summary-only`.

| Asset | TF | Mission ID | Outcome | Stop Stage | Base IS Net (USD) | PF | Trades | Max DD % | Win Rate |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| EURUSD | H1 | `20261228-eurusd-h1-bb-linreg-range-001` | technical stop | retirement | — | — | — | — | — |
| EURUSD | H1 | `20261228-eurusd-h1-bb-linreg-range-002` | technical stop | retirement | — | — | — | — | — |
| EURUSD | H1 | `20261228-eurusd-h1-bb-linreg-range-003` | REJECTED | sensitivity | 31.62 | 1.01 | 159 | 7.17% | 48.4% |
| EURUSD | M15 | `20261228-eurusd-m15-bb-linreg-range-001` | REJECTED | optimization | -493.62 | 0.98 | 854 | 25.46% | 34.7% |
| GBPUSD | H1 | `20261228-gbpusd-h1-bb-linreg-range-001` | REJECTED | montecarlo | 875.56 | 1.30 | 168 | 2.70% | 54.8% |
| USDJPY | H1 | `20261228-usdjpy-h1-bb-linreg-range-001` | REJECTED | optimization | -1,189.37 | 0.74 | 155 | 14.63% | 31.0% |
| XAUUSD | H1 | `20261228-xauusd-h1-bb-linreg-range-001` | REJECTED | optimization | -594.75 | 0.83 | 149 | 10.85% | 40.9% |
| XTIUSD | H1 | `20261228-xtiusd-h1-bb-linreg-range-001` | technical stop | semantic | — | — | — | — | — |
| XTIUSD | H1 | `20261229-xtiusd-h1-bb-linreg-range-002` | REJECTED | sensitivity | -383.27 | 0.88 | 147 | 6.77% | 41.5% |

- **Retired technical stops:** `-001` stopped at smoke with `PendingRegistryRefusal` (ACL custody guard); `-002` stopped at semantic with `GenerationConfigError` (diagnostic capture refused: append exceeds capture limit). Neither is a strategy verdict.
- **XTIUSD `-001`:** stopped at semantic with lot `0` under `USD 50` risk and missing `lot_ok` telemetry; replaced by the separately minted `-002` (v3 source, not published).
- **Gate details:** EURUSD H1 rejected sensitivity (`profitable_neighbor_fraction 0.0 < 0.8`, baseline `-303.12`); EURUSD M15, USDJPY H1 and XAUUSD H1 rejected optimization (`0/9` profitable grid points); GBPUSD H1 rejected Monte Carlo (`profit_p10 = -4.33%`, required `>= +1%`).

## Campaign Summary (v2.1)

| Asset | TF | Mission ID | Outcome | Stop Stage | Base IS Net (USD) | PF | Trades | Max DD % | Win Rate |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| EURUSD | H1 | `20261229-eurusd-h1-bb-linreg-trend-001` | no verdict | sensitivity (26 trades) | 596.71 | 1.84 | 30 | 2.81% | 53.3% |
| GBPUSD | H1 | `20261229-gbpusd-h1-bb-linreg-trend-001` | technical stop | retirement (3/9 grid points) | 363.75 | 1.48 | 35 | 2.75% | 51.4% |
| GBPUSD | H1 | `20261229-gbpusd-h1-bb-linreg-trend-002` | no verdict | sensitivity (25 of 30) | 449.01 | 1.61 | 35 | 2.51% | 51.4% |
| USDJPY | H1 | `20261229-usdjpy-h1-bb-linreg-trend-001` | no verdict | sensitivity (28 of 30) | -236.07 | 0.78 | 32 | 5.90% | 28.1% |
| XTIUSD | H1 | `20261229-xtiusd-h1-bb-linreg-trend-001` | REJECTED | sensitivity | -141.35 | 0.86 | 36 | 4.61% | 33.3% |
| XAUUSD | H1 | `20261229-xauusd-h1-bb-linreg-trend-001` | no verdict | smoke (27 of 30 trades) | — | — | — | — | — |
| AUDCAD | H1 | `20261229-audcad-h1-bb-linreg-trend-001` | REJECTED | walk-forward | 276.30 | 1.29 | 44 | 4.34% | 43.2% |

- **GBPUSD `-001`:** MT5 session hung after `3` of `9` screening grid points; its job row still reports `running` (preserve as-is). The EA was never published; approved repeat `-002` is identical and started from scratch.
- **XAUUSD `-001`:** smoke produced `27` trades, below the required `30`, so it stopped as no verdict (too few trades, not a technical failure); no in-sample measurement.
- **AUDCAD `-001`:** rejected at classic walk-forward (`max_fold_profit_share = 0.7274`, limit `<= 0.5`).
- **Total v2.1:** `0` approvals, `0` OOS looks spent. `SP500` not run.

## Key Empirical Findings & Closure Decision

- **v2 history:** v2 (without the SMA480 cap) was only simulated offline; it lost in `2020-2021` and was replaced by v2.1. The v2.1 rules were chosen on `2022-2024`, so its IS improvement is not independent proof.
- **No verdict:** "no verdict" means the stage produced fewer than `30` trades (a sensitivity `InsufficientPointTradesError` or, for XAUUSD, a smoke run below `30` trades); it is neither approval nor rejection. `min_trades` must not be lowered.
- **Tester swap drift:** the tester applied different swap rates on different run days. GBPUSD `-001` and `-002` have identical deals, but total swap was `USD -93.03` vs `USD -7.77`, so small net differences between runs are not evidence.
- **Known unfixed kernel exposure (1.17.1):** `Risk_LotForCashRisk` can return a non-step-exact double while STOP volume is compared exactly. This is worked around in the EA by `NormalizeLotToVolumeStep`; the kernel itself was not changed.
- **Data consumption:** `2020-02` to `2025-10` is consumed as design data for this idea; OOS `2025-11-01` to `2026-08-30` was never read.
- **Disposition:** the family is **CLOSED** by operator decision `2026-12-31`. Do not relaunch it or lower `min_trades`. Both library versions remain published but must not be used for demo or real; a new hypothesis needs a new approval.
- **Risk:** the published library versions remain structurally reusable and the kernel lot-sizing exposure is unpatched; operational safeguards are policy-only (do not reuse either version for demo/real), and only the OOS window `2025-11-01..2026-08-30` remains unread for this idea, while `2020-02..2025-10` is consumed as design data.
- **Retained evidence:** mission databases, evidence and reports remain locally under git-ignored `backend/var/missions/` and `backend/var/reports/`; temporary scratch files are removed by the parent.
