# rtb-flow-verification (delta)

## MODIFIED Requirements

### Requirement: Evaluator Clamps Explicit Tolerances by Declared Scale, Fail-Closed

The domain table MUST remain codebase-owned and MUST NOT be declarable by a design author. The LEGACY `indicator` kind, `price`, the near-zero fallback and the outer maximum-tolerance clamp are unchanged. `zero_centered` MUST NOT be flat across magnitudes: its ceiling MUST equal the ceiling the evaluator applies to an UNDECLARED condition — the near-zero constant only while the reading is near zero, price-grade proportional above it — so that declaring the scale never buys a wider window than declaring nothing. `rtb.flow.validator` MUST mirror this formula exactly, and the automated drift guard MUST cover the earned term.

(Previously this requirement listed `zero_centered` among the kinds that were "unchanged", which described a ceiling that returned the near-zero constant at EVERY magnitude — the only branch that never consulted the reading, and the property that retired `_INDICATOR_SCALE_CEILING`. Leaving this text as-is would have left the registry asserting the pre-change flat behaviour while the evaluator was magnitude-aware.)

#### Scenario: the declared ceiling equals the undeclared one at every reading

- GIVEN any condition reading, near zero or far from it
- WHEN the evaluator computes the ceiling with `zero_centered` declared and with no scale declared
- THEN the two are numerically identical

#### Scenario: registration and evaluation agree on the same reading

- GIVEN a `zero_centered` condition reading
- WHEN `rtb.flow.validator`'s admission ceiling and the evaluator's ceiling are compared
- THEN they are identical, so no design is admitted that then cannot verify

### Requirement: Pre-Change Stored Designs Remain Constructible on Read-Back

A stored design MUST remain constructible and evaluable after a ceiling change, and no example that was not previously `REFUTED` may become `REFUTED` on read-back.

For a ceiling that does not shrink uniformly, that guarantee MUST rest on the admission gate rather than on a claim of uniform tightening. Where a new ceiling is WIDER than the one in force when a design was admitted, the design's stored explicit tolerance was already bounded by the OLD ceiling, and the effective tolerance is `min(explicit, ceiling)` — so the effective window MUST be unchanged there, never widened.

(Added by change `flow-zero-centered-magnitude-aware`. Its first draft justified read-back safety by calling the change "a strictly-tightening clamp" and citing the existing monotonicity property. That was the right conclusion from the wrong premise: above roughly `|reading| = 50` the new `zero_centered` ceiling RISES from the old flat 0.1 to as much as 1.0. A blind judge caught it. The real guarantee is the gate lemma stated above, and it is now pinned by test rather than asserted in prose.)

#### Scenario: a design admitted under a lower ceiling does not widen

- GIVEN a stored design whose explicit tolerance was bounded by the ceiling in force at registration
- AND a reading where the new ceiling is higher than that old ceiling
- WHEN the effective tolerance is computed
- THEN it equals the stored explicit tolerance, exactly as before

#### Scenario: the widened region genuinely exists

- GIVEN the new ceiling formula
- THEN there is at least one reading at which it exceeds the old flat value, so the guarantee above is not vacuously true
