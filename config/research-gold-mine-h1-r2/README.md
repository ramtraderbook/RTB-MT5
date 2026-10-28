# Gold Mine revision 2 — TP-normalized EA source

`strategy.mq5` here is the reserved artifact for approved **Gold Mine revision 2**
(library name Gold Mine), planned RUN `20261021-xauusd-h1-gold-mine-r2-001`
(SHA-256 `50db432572b1922e4a61378aa6624be729f0519b05f3cdbba0017e5e5d759695`).

## What changed from revision 1 — exactly one thing

Derived from the preserved revision-1 dependency-corrected artifact
(`config/research-gold-mine-h1-r1-dependencies/strategy.mq5`, SHA-256
`e9a8c53249e89fd847f03ff4ac906f43793a244624f3310678be2f1d5cd24250`) by the
**single user-approved change**: the take-profit is now NORMALIZED to a valid
runtime broker tick-grid price **toward the entry** (long: floor, short: ceil),
instead of refusing an off-grid middle band.

| Aspect | Revision 1 | Revision 2 |
|---|---|---|
| TP policy | exact middle band; off-grid REFUSES | normalize toward entry (long floor / short ceil) |
| On-grid middle band | used exactly | preserved exactly (tolerance `tick*1e-8`; no gratuitous full-tick shift) |
| Adjustment size | n/a | strictly less than one tick |
| Target-ahead + RR ≥ 3 | on raw middle band | rechecked on the NORMALIZED TP |
| Stop, distance risk, floor-30 sizing, entry rules, one-position contract, no-exit claim | — | byte-identical, unchanged |
| Seven canonical `RTB_DEPENDENCY` H1 lines (warmup 32) | — | byte-identical, unchanged |

Approved arithmetic (generic grid, no asset-specific digits): buy entry 100,
SL 99 (one 0.01 tick beyond the extreme), tick 0.01 — middle **103.005 → TP
103.00** allows exactly 3R; middle **102.999 → TP 102.99** refuses (2.99 < 3).
The target is never widened and the stop never tightened to force eligibility.

## Honest audit surface

`SIGNAL_EVAL` additionally emits `raw_target_grid_ok` (was the raw middle band
already on the grid?), `tp_raw`, `tp_normalized` and `target_adjustment`
(signed, normalized − raw); `goldmine_trade` reports the dispatched normalized
`tp`. `target_grid_ok` now asserts the NORMALIZED target's grid validity. The
EA still emits no `exit` key and makes no claim about unobserved broker
releases; `Risk_LotForCashRisk` still runs with `0.0, 0.0` design clamps
(risk fields 0.01/100 are THIS XAUUSD run's provisional declarations,
fresh-observed at capture, never source clamps).

## Status

Preparation only — no native compile, backtest, stdio or database operation is
authorized by this artifact. Native verification belongs to the GM-9 sanctioned
run. `strategy-design.json` is the typed design declaration, mirrored into the
mission bundle template at
`backend/var/missions/20261021-xauusd-h1-gold-mine-r2-001/`.
