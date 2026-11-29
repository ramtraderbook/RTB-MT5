# Research results ledger

This page lists what RTB-MT5 measured on the strategies (Expert Advisors) it researched: every candidate that reached the single, write-once **final out-of-sample (OOS)** evaluation, with its persisted verdict and OOS figures. It is generated from the program's own read-only final-results catalogue (`GET /final-results-report`), so the numbers are the stored evidence, not hand-copied values.

> **Disclaimer.** These are historical backtest research results produced by MetaTrader 5's Strategy Tester. They are not financial advice, not a recommendation to trade, and past performance does not predict future results. `APPROVED_FOR_DEMO` only means a candidate cleared the program's gates and became eligible for a human review on a demo account; RTB-MT5 never trades live.

## How to read this ledger

Each candidate follows the funnel described in [BACKTESTING.md](../docs/BACKTESTING.md): Model1 (1-minute OHLC) exploration and optimization on the in-sample window, pre-OOS robustness (sensitivity, walk-forward, Monte Carlo), a decisive Model4 (real ticks) revalidation, and finally **one** Model4 out-of-sample run on a reserved slice of past data. The OOS figures below come from that last run; the account currency is USD.

- **APPROVED_FOR_DEMO**: every final-OOS condition passed.
- **Positive, inconclusive** (`CANDIDATE_POSITIVE_INCONCLUSIVE`): profitable OOS whose only failing condition is that the hit-rate confidence interval still crosses breakeven - neither approval nor rejection.
- **Rejected at final OOS**: at least one condition failed (the failing condition codes are listed).

Many more ideas were rejected **before** the OOS look (at optimization, sensitivity, walk-forward, Monte Carlo or revalidation) or stopped for technical reasons. Those are documented run by run in the research closures [`odd/tasks/run-*.md`](../odd/tasks/) (for example [run-eurusd-donchian-breakout.md](../odd/tasks/run-eurusd-donchian-breakout.md)), which also record in-sample figures.

## Summary (snapshot of the catalogue: 32 final OOS evaluations)

| Outcome | Count |
|---|---|
| APPROVED_FOR_DEMO | 5 |
| Positive, inconclusive | 3 |
| Rejected at final OOS | 24 |
| **Total** | **32** |

Approved candidates: `20261108-usdjpy-h1-sqx-1103-mom-stoch-002` (USDJPY H1); `20261102-xauusd-h1-macd-rsi-004` (XAUUSD H1); `20260920-xauusd-h1-turtle-donchian-design-006` (XAUUSD H1); `20260908-gbpjpy-h1-r2-corrected-reader-001` (GBPJPY H1); `xauusd-h4-macd-rsi-v3` (XAUUSD H4).

Some older evaluations predate the stored OOS metric record; their figures read "not stated" rather than being recomputed.

## Final out-of-sample evaluations

| Outcome | Symbol | TF | Strategy | OOS net (USD) | OOS PF | OOS trades | OOS max DD % | Failing conditions | OOS recorded | Logic summary |
|---|---|---|---|---|---|---|---|---|---|---|
| APPROVED_FOR_DEMO | GBPJPY | H1 | `20260908-gbpjpy-h1-r2-corrected-reader-001` | 146.76 | 1.23 | 20 | 3.13 | - | 2026-09-09 | On a completed H1 bar, previous close <= current broker-day standard daily R2 and the signal close > R2; enter long at the next H1 open only if entry > stop and... |
| APPROVED_FOR_DEMO | USDJPY | H1 | `20261108-usdjpy-h1-sqx-1103-mom-stoch-002` | 418.13 | 1.92 | 36 | 1.75 | - | 2026-11-09 | Momentum above StdDev for 8 bars, slow Stochastic %D below fast %K for 7 bars and the previous weekly close crossing below Parabolic SAR; mirrored short (effect... |
| APPROVED_FOR_DEMO | XAUUSD | H1 | `20260920-xauusd-h1-turtle-donchian-design-006` | 867.32 | 3.73 | 18 | 1.72 | - | 2026-09-20 | On the first executable tick of a new H1 bar, while flat, enter long only if Close[1] > max(High[2]..High[21]) and Close[1] > SMA200 of completed closes. There ... |
| APPROVED_FOR_DEMO | XAUUSD | H1 | `20261102-xauusd-h1-macd-rsi-004` | 1,181.93 | 1.65 | 82 | 4.34 | - | 2026-11-02 | At the first tick of a new runtime-chart bar, long if MACD main-minus-signal at shift1 is positive and at shift2 nonpositive, RSI14 shift1 strictly greater than... |
| APPROVED_FOR_DEMO | XAUUSD | H4 | `xauusd-h4-macd-rsi-v3` | 3,038.87 | 1.87 | 75 | 6.64 | - | 2026-08-05 | Long when the last closed H4 bar turned MACD main - signal positive from non-positive, RSI(InpRsiPeriod) on that bar is above InpRsiMidline, the last CLOSED dai... |
| Positive, inconclusive | USDJPY | H1 | `20261119-usdjpy-h1-double-macd-v2-run-001` | 938.95 | 1.26 | 120 | 10.30 | `significance_crosses_breakeven` | 2026-11-19 | Fresh signal: close vs SMA(60), senior MACD sign and side of its signal, junior MACD sign or rising/falling near zero. |
| Positive, inconclusive | USDJPY | H1 | `20261119-usdjpy-h1-double-macd-v3-run-001` | 1,068.41 | 1.32 | 111 | 9.12 | `significance_crosses_breakeven` | 2026-11-19 | Fresh signal: close vs SMA(60), SMA(60) slope over slope_bars bars, senior MACD sign and side of its signal, junior MACD sign or rising/falling near zero. |
| Positive, inconclusive | XAUUSD | H1 | `20261119-xauusd-h1-ssma-ha-rsi-stoch-run-001` | 457.20 | 1.54 | 33 | 1.58 | `significance_crosses_breakeven` | 2026-11-20 | Trend filter (close vs SMMA) + Heikin Ashi colour + RSI and Stochastic crosses from the extreme zones within signal_window bars. |
| Rejected at final OOS | EURUSD | D1 | `rsi2-connors-d1-v3` | -27.88 | 0.90 | 28 | 1.15 | - | 2026-08-04 | Long when the last closed bar's RSI(InpRsiPeriod) is below InpRsiBuyLevel, that bar closed above SMA(InpMaPeriod), nothing is open, and the fixed cash risk size... |
| Rejected at final OOS | EURUSD | H1 | `20261108-eurusd-h1-sqx-psar-weekly-001` | -215.36 | 0.74 | 36 | 3.98 | `net_profit_not_positive` | 2026-11-08 | EMA-of-extreme breakout confirmed by Parabolic SAR beyond the open range and a seven-bar previous-week range filter; symmetric long and short, opposite signal r... |
| Rejected at final OOS | EURUSD | H1 | `20261124-eurusd-h1-ict-sweep-fvg-r2-run-001` | -390.30 | 0.39 | 14 | 3.90 | `net_profit_not_positive` | 2026-11-24 | Liquidity sweep of Asia/previous-day/swing level, then displacement + MSS + FVG in a killzone; emulated limit at the FVG midpoint filled on ticks within the exp... |
| Rejected at final OOS | EURUSD | H1 | `20261124-eurusd-h1-ict-sweep-fvg-run-001` | -380.20 | 0.57 | 20 | 3.95 | `net_profit_not_positive` | 2026-11-24 | Liquidity sweep of Asia/previous-day/swing level, then displacement + MSS + FVG in a killzone; emulated limit at the FVG midpoint filled on ticks within the exp... |
| Rejected at final OOS | EURUSD | M15 | `20261122-eurusd-m15-envelopes-run-001` | -626.13 | 0.74 | 100 | 7.34 | `net_profit_not_positive` | 2026-11-22 | Closed-bar Envelopes body breakout confirmed by an early MACD histogram of the same sign; virtual limit entry on a pullback beyond the signal candle extreme. |
| Rejected at final OOS | EURUSD | M15 | `20261124-eurusd-m15-ict-sweep-fvg-r2-ea-001` | -399.43 | 0.43 | 16 | 4.99 | `net_profit_not_positive` | 2026-11-24 | Liquidity sweep of Asia/previous-day/swing level, then displacement + MSS + FVG in a killzone; emulated limit at the FVG midpoint filled on ticks within the exp... |
| Rejected at final OOS | GBPJPY | H1 | `20260913-gbpjpy-h1-r2-runtime-pilot-design-002` | 192.01 | 1.33 | 19 | 3.12 | `significance_crosses_breakeven` | 2026-09-13 | On a completed H1 bar, previous close <= current broker-day standard daily R2 and signal close > R2; enter long at next H1 open only if entry > stop and no symb... |
| Rejected at final OOS | GBPJPY | H1 | `20260916-gbpjpy-h1-ema-cross-2y-001` | -84.86 | 0.70 | 18 | 1.53 | `net_profit_not_positive` | 2026-09-16 | On the first tick of a new H1 bar, emit a long signal only when flat at bar start, EMA20[2] <= EMA50[2], and EMA20[1] > EMA50[1]. |
| Rejected at final OOS | GBPUSD | H1 | `20261111-gbpusd-h1-ninja-gchannel-cross-001` | 248.50 | 1.50 | 18 | 1.91 | `profitable_subperiod_fraction_below_minimum`, `significance_crosses_breakeven` | 2026-11-11 | Channel colour flip and Ninja signal cross in the same direction within 2 bars, oscillator inside the +-0.2 box; enter on the bar of the second event. |
| Rejected at final OOS | USDJPY | H1 | `20260922-usdjpy-h1-turtle-donchian-design-001` | -438.54 | 0.78 | 54 | 6.72 | `net_profit_not_positive` | 2026-09-23 | On the first executable tick of a new H1 bar, while flat, enter long only if Close[1] > max(High[2]..High[21]) and Close[1] > SMA200 of completed closes. There ... |
| Rejected at final OOS | USDJPY | H1 | `20261109-usdjpy-h1-tdi-ha-stoch-001` | -626.95 | 0.82 | 135 | 14.36 | `net_profit_not_positive` | 2026-11-10 | Closed-bar TDI green/red cross confirmed by Stochastic %K side of 50, Heikin-Ashi colour and green versus yellow TDI line, inside the server-hour session; symme... |
| Rejected at final OOS | USDJPY | H1 | `20261122-usdjpy-h1-envelopes-run-001` | -549.75 | 0.61 | 53 | 6.44 | `net_profit_not_positive` | 2026-11-23 | Closed-bar Envelopes body breakout confirmed by an early MACD histogram of the same sign; virtual limit entry on a pullback beyond the signal candle extreme. |
| Rejected at final OOS | USDJPY | H1 | `20261125-usdjpy-h1-donchian-run-001` | -170.75 | 0.96 | 137 | 9.66 | `net_profit_not_positive` | 2026-11-26 | Close breaks the prior N-bar Donchian channel in the EMA100 direction outside ranging/volatile regimes. |
| Rejected at final OOS | USDJPY | H1 | `20261126-usdjpy-h1-retest-run-001` | -1,313.46 | 0.43 | 53 | 13.70 | `net_profit_not_positive` | 2026-11-27 | Donchian channel breakout followed, within retest_wait bars, by a retest of the broken level that holds on closes, confirmed by a directional bar closing beyond... |
| Rejected at final OOS | USDJPY | H4 | `20261117-usdjpy-h4-three-rsi-run-002` | -254.11 | 0.90 | 83 | 11.09 | `net_profit_not_positive` | 2026-11-17 | New RSI ordering with close and SMA slope confirmation. |
| Rejected at final OOS | USDJPY | H4 | `20261118-usdjpy-h4-double-macd-run-001` | -375.65 | 0.73 | 53 | 6.43 | `net_profit_not_positive` | 2026-11-19 | Fresh signal: close vs SMA(60), senior MACD sign and junior MACD sign or rising/falling near zero. |
| Rejected at final OOS | USDJPY | M15 | `20261115-usdjpy-m15-esadx-run-001` | -797.66 | 0.73 | 125 | 12.31 | `net_profit_not_positive` | 2026-11-16 | Closed-bar EMA channel cross, close beyond channel, rising ADX above 15 and recent aligned DI cross; market entry at next bar open. |
| Rejected at final OOS | XAUUSD | H1 | `20261025-xauusd-h1-macd-rsi-002` | 543.02 | 1.27 | 84 | 3.31 | `significance_crosses_breakeven` | 2026-10-25 | At the first tick of a new runtime-chart bar, long if MACD main-minus-signal at shift1 is positive and at shift2 nonpositive, RSI14 shift1 strictly greater than... |
| Rejected at final OOS | XAUUSD | H1 | `20261126-xauusd-h1-retest-run-001` | -290.61 | 0.83 | 59 | 4.16 | `net_profit_not_positive` | 2026-11-26 | Donchian channel breakout followed, within retest_wait bars, by a retest of the broken level that holds on closes, confirmed by a directional bar closing beyond... |
| Rejected at final OOS | XAUUSD | H4 | `20261023-xauusd-h4-macd-rsi-003` | 423.97 | 3.00 | 10 | 1.24 | `significance_crosses_breakeven` | 2026-10-23 | At the first tick of a new runtime-chart bar, long if MACD main-minus-signal at shift1 is positive and at shift2 nonpositive, RSI14 shift1 strictly greater than... |
| Rejected at final OOS | XAUUSD | H4 | `20261120-xauusd-h4-ssma-ha-rsi-stoch-run-001` | 20.56 | 1.24 | 3 | 0.86 | `profit_concentration_exceeds_maximum`, `profitable_subperiod_fraction_below_minimum`, `in_sample_degradation_exceeds_maximum`, `normal_approximation_inadequate`, `significance_crosses_breakeven` | 2026-11-20 | Trend filter (close vs SMMA) + Heikin Ashi colour + RSI and Stochastic crosses from the extreme zones within signal_window bars. |
| Rejected at final OOS | XAUUSD | H4 | `xauusd-h4-macd-rsi-v1` | -45.57 | 0.00 | 1 | 0.46 | - | 2026-08-05 | Long when the last closed H4 bar turned MACD main - signal positive from non-positive, RSI(InpRsiPeriod) on that bar is above InpRsiMidline, the last CLOSED dai... |
| Rejected at final OOS | XTIUSD | H1 | `20260922-xtiusd-h1-turtle-donchian-design-001` | 903.73 | 1.59 | 63 | 3.04 | `significance_crosses_breakeven` | 2026-09-22 | On the first executable tick of a new H1 bar, while flat, enter long only if Close[1] > max(High[2]..High[21]) and Close[1] > SMA200 of completed closes. There ... |
| Rejected at final OOS | XTIUSD | H1 | `20260928-xtiusd-h1-pivot-r2-design-002` | 25.58 | 1.03 | 31 | 3.87 | `in_sample_degradation_exceeds_maximum`, `significance_crosses_breakeven` | 2026-09-28 | Map iTime(H1,1) to its D1 with iBarShift(D1,signal_time,false), use preceding D1 (+1) for P=(H+L+C)/3 and R2=P+(H-L); enter long if Close[1]>R2 while flat, at n... |

## Where the EA source code lives

- [`strategies/`](../strategies/) - portable, versioned exports of library strategies (each folder has a README with version, hashes, kernel and inputs). A technical export is not a market approval.

  [`strategy-20260925-xauusd-h1-turtle-donchian-001`](../strategies/strategy-20260925-xauusd-h1-turtle-donchian-001/), [`strategy-20260925-xauusd-h1-turtle-donchian-002`](../strategies/strategy-20260925-xauusd-h1-turtle-donchian-002/), [`strategy-20260928-xtiusd-h1-pivot-r2-design-004`](../strategies/strategy-20260928-xtiusd-h1-pivot-r2-design-004/), [`strategy-20260929-xtiusd-h1-pivot-r2-design-001`](../strategies/strategy-20260929-xtiusd-h1-pivot-r2-design-001/), [`strategy-20260930-audcad-h1-pivot-r2-design-001`](../strategies/strategy-20260930-audcad-h1-pivot-r2-design-001/), [`strategy-20261015-xauusd-h1-bb-atr-r2-001`](../strategies/strategy-20261015-xauusd-h1-bb-atr-r2-001/), [`strategy-20261021-xauusd-h1-gold-mine-002`](../strategies/strategy-20261021-xauusd-h1-gold-mine-002/), [`strategy-20261021-xauusd-h1-gold-mine-r2-001`](../strategies/strategy-20261021-xauusd-h1-gold-mine-r2-001/), [`strategy-20261022-xauusd-h4-macd-rsi-002`](../strategies/strategy-20261022-xauusd-h4-macd-rsi-002/), [`strategy-20261025-xauusd-h1-macd-rsi-002`](../strategies/strategy-20261025-xauusd-h1-macd-rsi-002/), [`strategy-20261027-eurusd-h1-ema-lwma-macd-001`](../strategies/strategy-20261027-eurusd-h1-ema-lwma-macd-001/), [`strategy-20261029-eurusd-h1-puria-001`](../strategies/strategy-20261029-eurusd-h1-puria-001/), [`strategy-20261030-eurusd-h1-kumo-breakout-003`](../strategies/strategy-20261030-eurusd-h1-kumo-breakout-003/), [`strategy-20261030-eurusd-h1-momentum-elder-001`](../strategies/strategy-20261030-eurusd-h1-momentum-elder-001/), [`strategy-20261031-eurusd-h1-holy-grail-001`](../strategies/strategy-20261031-eurusd-h1-holy-grail-001/), [`strategy-20261031-xauusd-m30-macd-rsi-001`](../strategies/strategy-20261031-xauusd-m30-macd-rsi-001/), [`strategy-20261101-eurusd-h4-ema-lwma-macd-portable-001`](../strategies/strategy-20261101-eurusd-h4-ema-lwma-macd-portable-001/)

- [`backend/mql5/strategies/`](../backend/mql5/strategies/) - authored EA sources and example designs: `csbb_cci_stoch_bears_bulls`, `ema4_13_50_stoch_sequence`, `four_uj_sma48_atr_cross`, `nr7`, `sma_two_groups_fan`.

- [`backend/mql5/kernel/`](../backend/mql5/kernel/) - the audited MQL5 kernel every generated EA includes.


## Regenerating

With the API running (`python -m rtb.api --db research.db`), the catalogue is `GET http://127.0.0.1:8010/final-results-report?limit=25&offset=N`; the web UI shows the same data under **Final results**.
