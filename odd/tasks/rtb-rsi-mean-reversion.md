# RTB_RSI_MEAN_REVERSION — Cross-market closure

Portable MQL5 implementation and cross-market unattended evaluation of **EA 02 — RSI Mean Reversion (`RTB_RSI_MEAN_REVERSION`)** across EURUSD (`M15`, `H1`, `M5`) and cross-market `M5` (`XAUUSD`, `XTIUSD`, `GBPUSD`, `USDJPY`). Closed on 2026-12-15 by operator decision with zero OOS evaluations spent and zero approved candidates.

## Approved interpretation (`rtb-rsi-mean-reversion` v1)

Approved by operator on 2026-12-13 before authoring (`"Si apruebo."`).

- **Portability**: `_Symbol`, `PERIOD_CURRENT`, no hardcoded symbol, timeframe, or dates. Pip unit = `10 * SYMBOL_TRADE_TICK_SIZE`.
- **Evaluation timing**: closed bars (`shift 1` signal bar, `shift 2` prior bar) once per new chart bar; `max_positions = 1`.
- **Entry**:
  - BUY: `RSI(InpRsiPeriod)[2] < InpRsiOversold` AND `RSI(InpRsiPeriod)[1] >= InpRsiOversold` AND `Close[1] > EMA(InpTrendEmaPeriod)[1]`.
  - SELL: `RSI(InpRsiPeriod)[2] > InpRsiOverbought` AND `RSI(InpRsiPeriod)[1] <= InpRsiOverbought` AND `Close[1] < EMA(InpTrendEmaPeriod)[1]`.
- **Stop Loss & Exit**:
  - BUY SL: `max(min(Low[1..InpSwingPeriod]), Close[1] - InpMaxStopPips * pip_size)`.
  - SELL SL: `min(max(High[1..InpSwingPeriod]), Close[1] + InpMaxStopPips * pip_size)`.
  - No fixed TP, no trailing stop, no breakeven; SL fixed at entry.
  - Market exit at next bar open when `Close[1] >= EMA(InpExitEmaPeriod)[1]` (BUY) or `Close[1] <= EMA(InpExitEmaPeriod)[1]` (SELL).
  - Opposite-signal reversal permitted after confirmed close; EMA-only close leaves the position flat on that bar.
- **Risk**: `fixed_cash_risk = 50.0 USD` projected initial price-stop risk before commissions, swaps, slippage, and gaps via audited `Risk_LotForCashRisk` on `10,000 USD` captured capital.
- **Windows & pipeline pins**:
  - IS `2022-01-01T00:00:00Z`..`2025-10-31T00:00:00Z`; OOS `2025-11-01T00:00:00Z`..`2026-08-30T00:00:00Z`; `real-ticks-only`; `funnel-v1`; `zone-median-v2` (`radius = 0.5`); `oos_promotion_policy = professional`; `screening_opt_in = false` (unattended).
  - Centered 4-axis optimization grid (`3^4 = 81` points) and OAT sensitivity (`9` points): `InpRsiPeriod` (`14`: `10/14/18`, bounds `[6, 22]`), `InpRsiOversold` (`30`: `25/30/35`, bounds `[20, 40]`), `InpRsiOverbought` (`70`: `65/70/75`, bounds `[60, 80]`), `InpExitEmaPeriod` (`21`: `14/21/28`, bounds `[7, 35]`). Fixed: `InpTrendEmaPeriod = 100`, `InpSwingPeriod = 10`, `InpMaxStopPips = 40.0`.
  - Monte Carlo risk policy: `1,000` simulations (`cost`, `reorder`, `bootstrap`, `dropout`), `max_drawdown_pct = 25` (`P90`), `min_profit_p10_pct = 1`, `ruin_critical_loss_pct = 75`, `ruin_max_frequency_pct = 5`.

## Published Strategy Library versions

1. **Initial authored version** (qualified from `20261213-eurusd-m15-rsi-meanrev-003`):
   - `version_id`: `v-f21697e2920fb95c41bbe2624b4290ed`
   - `manifest_sha256`: `92abc6ae83ba112fa94587beaac50ca2b3dca5d20b7bf3767afcb77065705d87`
2. **Behavior-preserving diagnostic revision** (qualified from `20261213-eurusd-m5-rsi-meanrev-002`; skips `Signal_Log` on idle bars when `InpDiagnosticMode == true` so M5 3.8-year semantic capture stays under the 128 MB log cap without changing any trading logic):
   - `version_id`: `v-2aa7103885b363b83e3f6ac88d43548f`
   - `manifest_sha256`: `356b9f1f4d3dd2578f0725fbe127364e360d7b5027950f551c41b27868815fee`
   - Portable source archived at `backend/mql5/strategies/rtb_rsi_mean_reversion/rtb_rsi_mean_reversion.mq5`.

## Cost stress & data coverage verification

All missions passed fresh `rtb.doctor --prepare-professional-profile` (`real-ticks-only`) on `research_01` (`Darwinex-Demo`) with **0 missing minutes** across `2022-01-01`..`2026-08-30`. Current broker snapshots are not historical calibration; baseline recorded costs are not double-charged.

- **EURUSD**: fresh capture observed `swap_long = -9.0` (exceeding prior `8.8` ceiling); operator explicitly authorized updated incremental stress `0–4.0 pts` / `0–9.0 USD/lot/night` (ceilings `5.0 pts` / `9.0 USD/lot/night`) before campaign creation (`spread` observed `3.0 pts`, `swaps -9.0 / +2.0`).
- **XAUUSD**: reused previously authorized EA06 incremental scenario `0–23.0 pts` / `0–57.3 USD/lot/night` (ceilings `46.0 / 114.6`); fresh capture `spread 44.0 pts`, `swaps -57.4 / +32.9`.
- **XTIUSD**: reused previously authorized EA06 incremental scenario `0–3.0 pts` / `0–64.85 USD/lot/night` (ceilings `6.0 / 129.7`, uniform weekday multipliers); fresh capture `spread 4.0 pts`, `swaps +26.2 / -69.8`.
- **GBPUSD**: reused previously authorized EA06 incremental scenario `0–9.5 pts` / `0–3.9 USD/lot/night` (ceilings `19.0 / 7.8`); fresh capture `spread 6.0 pts`, `swaps -4.4 / -2.7`.
- **USDJPY**: reused previously authorized EA06 incremental scenario `0–8.0 pts` / `0–11.64 USD/lot/night` (ceilings `16.0 / 37.0`, `currency_profit = JPY`); fresh capture `spread 10.0 pts`, `swaps +9.3 / -19.4`.

## Cumulative results (computed from each mission database)

All baseline IS measurements below are Model1 (selection evidence, not approval) on `10,000.00 USD` opening capital over `2022-01-01`..`2025-10-31`. **Zero runs reached OOS (`0` OOS spend).**

| Asset | TF | Mission ID | Outcome | Stage / detail | IS Net (USD) | PF | Trades | Max DD % | Win rate |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| EURUSD | M15 | `20261213-eurusd-m15-rsi-meanrev-003` | `INSUFFICIENT_EVIDENCE` | `sensitivity` (`7 < 30` trades at `InpRsiPeriod +1`; opt winner `+$539.73`, PF `1.69`, 50 trades) | -439.93 | 0.80 | 78 | 9.67% | 44.87% |
| EURUSD | H1 | `20261213-eurusd-h1-rsi-meanrev-001` | `INSUFFICIENT_EVIDENCE` | `sensitivity` (`10 < 30` trades at `InpRsiPeriod +1`; opt winner `+$297.30`, PF `1.28`, 50 trades) | -13.21 | 0.98 | 23 | 2.78% | 43.48% |
| EURUSD | M5 | `20261213-eurusd-m5-rsi-meanrev-002` | `INSUFFICIENT_EVIDENCE` | `optimization` (`0/81` eligible; `1/81` positive at `+$8.51`, range `-$8,672.04`..`+$8.51`) | -1,490.56 | 0.56 | 127 | 15.17% | 48.82% |
| XAUUSD | M5 | `20261214-xauusd-m5-rsi-meanrev-001` | `INSUFFICIENT_EVIDENCE` | `optimization` (`0/81` eligible; `3/81` positive, range `-$8,185.22`..`+$17.02`) | -1,723.04 | 0.60 | 146 | 19.68% | 42.47% |
| XTIUSD | M5 | `20261214-xtiusd-m5-rsi-meanrev-001` | `INSUFFICIENT_EVIDENCE` | `optimization` (`0/81` eligible; `0/81` positive, range `-$9,434.09`..`$0.00`) | -3,351.76 | 0.31 | 172 | 33.66% | 33.72% |
| GBPUSD | M5 | `20261214-gbpusd-m5-rsi-meanrev-001` | `INSUFFICIENT_EVIDENCE` | `optimization` (`0/81` eligible; `0/81` positive, range `-$9,136.81`..`$0.00`) | -2,694.71 | 0.43 | 168 | 28.82% | 35.12% |
| USDJPY | M5 | `20261214-usdjpy-m5-rsi-meanrev-001` | Technical stop (`NEEDS_DECISION`) | `optimization` pass `71/81` (`owned terminal lease verification failed`; `0/70` positive, range `-$8,997.11`..`-$134.17`) | -884.80 | 0.83 | 221 | 14.69% | 45.25% |

## Closure decision

Closed on 2026-12-15 by operator decision (`"demos por cerrada la estrategia"`). Remaining `11/81` passes on `USDJPY M5` were not resumed because all `70/70` measured combinations were strictly negative and none of the 7 evaluated runs across 5 instruments and 3 timeframes showed robust edge.
