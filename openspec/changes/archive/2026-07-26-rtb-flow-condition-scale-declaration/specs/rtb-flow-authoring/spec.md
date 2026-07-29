# Delta for RTB Flow Authoring

## ADDED Requirements

### Requirement: Design Contract Supports Optional Per-Key Condition Scale Declaration

The `AcceptanceExample` contract MUST accept an optional `condition_scales` field mapping condition keys to a declared scale kind: `price`, `indicator`, or `zero_centered`. Every key present in `condition_scales` MUST also be a key of that same example's `conditions`. When `condition_scales` is absent, no scale-consistency rule applies to that example. `StrategyDesign.schema_version` MUST widen to `Literal[1, 2]`; using `condition_scales` marks a design as version 2, but `schema_version` MUST NOT itself gate evaluator behavior.

#### Scenario: Declaration accepted for a subset of condition keys

- GIVEN an acceptance example whose `conditions` include "close" and "rsi_14"
- WHEN the design declares `condition_scales={"close": "price"}`
- THEN contract validation accepts the design

#### Scenario: Declaration for a key outside conditions is rejected

- GIVEN an acceptance example whose `conditions` include only "close"
- WHEN the design declares `condition_scales={"rsi_14": "indicator"}`
- THEN contract validation rejects the design and identifies the unknown key

#### Scenario: Absent declaration triggers no consistency rule

- GIVEN an acceptance example has no `condition_scales` field
- WHEN the design is validated
- THEN no subset-of-conditions rule is evaluated for that example

### Requirement: Registration Enforces Scale-Aware Explicit-Tolerance Ceilings, Fail-Closed, First Registration Only

`validate_strategy_design_for_registration()` MUST require a `condition_scales` declaration for any condition key whose `condition_tolerances` entry exceeds the strict price-grade ceiling for its scale kind (ceiling table mirrored exactly from the `rtb-flow-verification` capability's evaluator). A key absent from `condition_scales` MUST be evaluated against the strict price-grade ceiling. This gate MUST run only during first registration of a new design and MUST NOT re-run when an already-registered design is read back.

#### Scenario: Undeclared wide explicit tolerance is rejected at registration (R2-S2 regression)

- GIVEN a new design declares `condition_tolerances={"close": 0.02}` for an example expecting `close=1.085`, with no `condition_scales` entry for "close"
- WHEN the design is submitted for first registration
- THEN registration is rejected, identifying the undeclared, over-ceiling key

#### Scenario: Declared price scale still enforces the strict price ceiling

- GIVEN the same design instead declares `condition_scales={"close": "price"}`
- WHEN the design is submitted for first registration
- THEN registration is still rejected, because 0.02 exceeds the price scale's ~0.2% ceiling (~22 pips at 1.085)

#### Scenario: Declared indicator scale within its ceiling is accepted

- GIVEN a new design declares `condition_tolerances={"rsi_14": 0.9}` and `condition_scales={"rsi_14": "indicator"}` for an example expecting `rsi_14=70.0`
- WHEN the design is submitted for first registration
- THEN registration succeeds, because the declared indicator ceiling permits roughly one oscillator unit

#### Scenario: Gate does not re-run on read-back of a registered design

- GIVEN a design is already registered in storage
- WHEN that design is read back rather than re-registered
- THEN the scale-declaration registration gate is not evaluated

### Requirement: Pre-Change Stored Designs Remain Constructible on Read-Back

Every `strategy_designs` row persisted before this change MUST continue to construct successfully via `StrategyDesign.model_validate_json`, because `condition_scales` is optional and absent from all pre-change rows, and no new validator fires when the field is absent.

#### Scenario: Legacy design without condition_scales still constructs

- GIVEN a stored design's `design_json` predates the `condition_scales` field
- WHEN it is loaded via `StrategyDesign.model_validate_json`
- THEN construction succeeds and no scale-declaration validator raises
