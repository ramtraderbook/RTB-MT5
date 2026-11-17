# 4UJ SMA48 + ATR cross — revision 1

`strategy.mq5` is a portable source example (operator-approved interpretation
`4uj-sma48-atr-cross` rev1), not a published library version and not an
approved-for-demo EA. `design.example.json` describes its verification claims;
its identifier is an example, not a mission identity.

Rules, evaluated at the close of bar [1] with entry at the next bar open:

- BUY: close > SMA(48) and ATR(14) crosses above its 14-period average.
- SELL: close < SMA(48) and ATR(14) crosses below its 14-period average.
- No entry in flat (`|SMA48[1] - SMA48[5]| < flat_atr_mult x ATR`) or speculation
  (signal bar range `> spec_atr_mult x ATR`).
- SL = max(`sl_min_pips`, distance to the signal-bar low/high), TP = `tp_pips`,
  breakeven at `be_trigger_pips` (SL to the open price, tighten only), USD 50
  projected price-stop risk, one position. One pip is 10 points on 3/5-digit quotes.
- Exit at the close of a bar beyond SMA(48) against the position; a full opposite
  signal on that bar reverses. An ATR cross alone never closes.

The source uses only the chart symbol and timeframe (`PERIOD_CURRENT`
dependencies), so it is not bound to an asset, timeframe or window. It writes one
compact `SIGNAL_EVAL` record per bar, after checked exit processing and before
entry, to keep diagnostic captures within the program's capture limit on lower
timeframes. `exit` reports checked flatness after an exit request.

## Checks

```text
./.venv/Scripts/python.exe -m pytest -q backend/tests/test_flow_four_uj_lifecycle.py
```

These are source contracts plus the public static-check and dependency
interfaces; they are not MQL execution or broker proof. Native compilation,
smoke and semantic verification are owned by the mission pipeline
(compile, `run_smoke`, `run_semantic`, `freeze_and_mint`).
