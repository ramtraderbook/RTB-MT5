# MACD RSI Daily Trend — technical revision 3

> Relative links in this copy resolve from `backend/mql5/strategies/`, where the text originally lived.

`MacdRsiDailyTrend.mq5` preserves revision 2's trading rules and input defaults.
It is an authored source, not a compiled expert or a qualified library version.

## Timeframe contract

- MACD main/signal (closed bars 1 and 2), RSI and ATR follow the RUN timeframe.
- The daily SMA and daily close remain fixed at D1.
- Each MACD observation keeps its own buffer, shift, label and causal probe;
  they share the existing single MACD handle, not duplicated indicators.
- M30, M15 and H1 concrete plans and instrumentation have deterministic tests.
  These checks are not native MQL5 compilation, broker execution or profitability proof.

The technical revision replaces the local `tf` alias with direct `_Period`
constructor/context arguments and declares chart-relative dependencies explicitly.
Entry/exit decisions, sizing, position limits and revision 2's short-target
telemetry correction are unchanged. The old retained publication is not rewritten.

## Native use

Use the canonical authoring/verification and library-publication lifecycle.
This source requires its own compile, static, smoke, semantic and mint evidence;
its new source digest cannot inherit revision 2's qualification. After publication,
future RUNs select that exact version and validate their own profile and windows.
M15 readiness is not authorization to launch an M15 RUN. No live installation or
trading authority is granted by this file.

Tracking and verification: `odd/tasks/macd-rsi-chart-relative.md` at repository root.

# EMA5 LWMA75/85 MACD Cross — technical revision 2

`Ema5Lwma7585MacdCross.mq5` keeps revision 1's trading rules, inputs and handlers
byte-for-byte. Revision 1 already evaluated the runtime chart period; only its nine
`RTB_DEPENDENCY` verification declarations were literal `PERIOD_H1`, and a local `tf`
alias stood where the chart-relative contract requires `_Period`.

Revision 2 declares every observation `PERIOD_CURRENT` and passes `_Period` directly,
so one source can be validated on any RUN timeframe. It is an authored source, not a
qualified library version: it needs its own compile, static, smoke, semantic and mint
evidence. `backend/tests/test_ema_lwma_chart_relative_source.py` pins the equivalence
with the exported revision 1 and the H1/H4/M30 dependency plans; those checks are not
native compilation, broker execution or profitability proof.
