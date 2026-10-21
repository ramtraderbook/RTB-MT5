# H1 BB-ATR portable r1 — declared instrument distance unit

`strategy.mq5` here is the approved XAUUSD H1 BB-ATR r2 source with ONE runtime
instrument restriction removed and ONE declared distance unit added. Trading
rules, risk sizing, ownership/pending custody, exit observation, timeframes and
every other input are unchanged. It is source review evidence only: not
compiled, not registered, not qualified on any instrument.

## Quick path

1. Copy this `strategy.mq5` into a generation workspace through the sanctioned
   MCP write path (it is not compiled here).
2. Declare the unit for the instrument you intend to test:
   `InpPipsPerPriceUnit = 10.0` for gold (explicit default, same price scale as
   the original), `InpPipsPerPriceUnit = 10000.0` for EURUSD when declaring
   the conventional 0.0001 pip, subject to the observed instrument contract.
3. Compile and qualify natively, per instrument, before believing any result.

## The declared contract

| Topic | Decision |
|---|---|
| Unit | `input double InpPipsPerPriceUnit = 10.0` — pip count in ONE price unit |
| Pip price | `1.0 / InpPipsPerPriceUnit`, initialized and validated once in `Unit_Init` |
| Stop band | `30.0 / InpPipsPerPriceUnit` .. `200.0 / InpPipsPerPriceUnit`, e.g. gold `3.0 .. 20.0`, EURUSD `0.003 .. 0.020` |
| Bounds computed by division | division reproduces the original literal endpoints exactly; reusing the reciprocal for them is not equivalent in general |
| TP / BE / trail | unchanged pip arithmetic, now multiplied by the declared reciprocal |
| Inference | none: never from symbol name, digits, price magnitude or tick size |
| Tick size | used only to VALIDATE the declaration: the pip must span at least one tick, and pip plus both bounds must land on the observed grid |
| Fail closed | non-positive, non-finite, overflowing, underflowing, sub-tick or tick-incompatible units refuse at `OnInit` |

Do not edit the default to make a specific instrument pass: the default is a
gold-equivalent statement, not a universal broker contract. Supply the
instrument's own declared unit from the invocation.

## Immutable original

`config/research-20261018-xauusd-h1-bb-atr-own-close-observe/strategy.mq5`,
sha256 `b4cc81fe8ca832daf50b01222caa00addcd7573607a8f5b52d8540b604f5dae7`,
is unmodified and stays the historical record for the approved XAUUSD evidence.
This revision is a derivative copy, not a replacement.

## Verification boundaries

`backend/tests/test_h1_bb_atr_portability.py` asserts the transformation against
that pinned original (LF line endings preserved) and mirrors the extracted
constants and predicates in Python. Those tests do NOT compile or execute MQL5,
so they cannot prove compilation, native runtime behaviour, broker compatibility,
per-instrument qualification, or any economic performance. Native qualification
remains separately authorized work.
