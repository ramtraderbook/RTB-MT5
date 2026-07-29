# Delta for RTB Flow Verification

## ADDED Requirements

### Requirement: Semantic Evaluator Clamps Explicit Tolerance by Declared Scale, Fail-Closed for Undeclared Keys

`evaluate_semantics` MUST clamp any condition key's explicit `condition_tolerances` entry to a ceiling determined by that key's declared scale kind:

| Scale kind | Ceiling |
|---|---|
| `price` | ~0.2% relative (~22 pips at 1.085) |
| `indicator` | relative factor clamped to 1.0 absolute (~one oscillator unit) |
| `zero_centered` | flat 0.1 absolute |
| undeclared (no `condition_scales` entry) | strict price-grade ceiling (fail-closed) |

This ceiling MUST apply uniformly for every scale kind and MUST NOT vary by `schema_version`.

#### Scenario: Undeclared explicit tolerance cannot verify a 100-pip miss (R2-S2 regression)

- GIVEN an acceptance example expects `close=1.085` with `condition_tolerances={"close": 0.02}` and no `condition_scales` entry for "close"
- WHEN `evaluate_semantics` checks a backtest bar with `close=1.095`
- THEN the evaluator does not treat that condition as verified
- AND the resulting verdict is not `VERIFIED`

#### Scenario: Declared price scale still caps at the price ceiling

- GIVEN the same example instead declares `condition_scales={"close": "price"}`
- WHEN `evaluate_semantics` checks the `close=1.095` bar
- THEN the evaluator still does not treat the condition as verified, because 0.02 exceeds the ~0.2% price ceiling

#### Scenario: Declared indicator scale verifies within one oscillator unit

- GIVEN an acceptance example expects `rsi_14=70.0` with `condition_tolerances={"rsi_14": 0.9}` and `condition_scales={"rsi_14": "indicator"}`
- WHEN `evaluate_semantics` checks a bar with `rsi_14=70.8`
- THEN the evaluator treats the condition as verified, because 0.8 is within the clamped indicator ceiling

### Requirement: Evaluator and Registration Gate Ceilings Stay Numerically Identical

The scale-keyed ceiling formula in the semantic evaluator (`semantics.py`) and the registration validator (`validator.py`) MUST compute numerically identical ceiling values for every scale kind, including the undeclared/fail-closed case. An automated drift guard MUST enforce this invariant.

#### Scenario: Drift guard proves ceiling agreement across all scale kinds

- GIVEN the price, indicator, zero_centered, and undeclared ceiling formulas in both modules
- WHEN the drift guard test compares their outputs across a fixed set of representative expected values
- THEN every scale kind produces a numerically identical ceiling in both modules
