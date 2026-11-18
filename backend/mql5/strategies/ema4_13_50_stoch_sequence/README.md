# ema4-13-50-stoch-sequence revision 1

Generic, chart-relative EA (no symbol, timeframe or date is fixed). Approved interpretation: see
`odd/tasks/run-eurusd-ema4-13-50-stoch.md` S6.

- Indicators on closed bars, close price: EMA(4), EMA(13), EMA(50); Stochastic(12, 9, 5, SMA, close/close).
- BUY: EMA4 crosses above EMA50 (arm); EMA13 crosses above EMA50 on that bar or within `seq_window` bars; %K closed
  below `oversold` within the last `stoch_lookback` bars, is now above it, rising and above %D. Market entry on the
  first tick of the next bar, one trade per sequence. SELL is the mirror (`overbought`).
- SL: the farther of `sl_min_pips` and the EMA50 of the signal bar. Breakeven at `be_pips`, then tighten-only trailing
  to the EMA50 each new bar. No TP. Fixed cash risk (`InpRiskPerTrade`, at most USD 50); costs are separate.
- Exit: %K crosses below %D above `exit_level` (long) or above %D below `100 - exit_level` (short). A full opposite
  setup on the exit bar reverses; otherwise the EA only closes.
- One `SIGNAL_EVAL` per closed bar with key=value telemetry (`long_ready`, `short_ready`, `long_kd_block`,
  `long_untriggered`, `exit_requested`, `exit`).
