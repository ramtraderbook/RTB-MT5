# CSBB — revision 1

This portable example is not a published or demo-approved EA. The example design is not a mission identity.

Fresh closed-bar CCI, stochastic and Bulls/Bears setups enter on the first tick of the next bar. A fresh opposite setup requests a checked close and reversal. The stop is 20 pips plus spread, the optional target defaults to 80 pips (centre of the tp_pips grid), and breakeven tightens at 30 pips. Sizing targets USD 50 projected price-stop risk, excluding costs and slippage. One pip is ten points on three- and five-digit quotes. Maximum one owned position.

The source uses chart symbol and timeframe. It emits one SIGNAL_EVAL per processed bar; `exit` means checked flatness after a reversal request. The source contracts below are not native compilation or broker execution proof:

```text
./.venv/Scripts/python.exe -m pytest -q backend/tests/test_flow_csbb_lifecycle.py
```
