# Delta for RTB Flow Authoring

## MODIFIED Requirements

### Requirement: Registration Enforces Domain-Derived Explicit-Tolerance Ceilings, Fail-Closed, First Registration Only

`validate_strategy_design_for_registration()` MUST reject any `condition_tolerances` entry that exceeds the ceiling for its key's declared scale kind, using the ceiling formula mirrored EXACTLY from the `rtb-flow-verification` capability's evaluator — including the EARNED width term, which is one percent of the width of the narrowest codebase-owned domain containing the reading.

When the earned width is narrower than the declared domain's own width, the rejection message MUST name the narrower kind the reading is also consistent with, so an author who misdeclared can see why the ceiling is tighter than the declared domain suggests. The message MUST identify which term bound the ceiling, distinguishing the declared domain width, the earned domain width, and window containment.

Registration MUST continue to reject the LEGACY `indicator` kind and a reading falling outside its own declared domain. Both of those messages MUST additionally route an UNBOUNDED reading to the correct existing kind: `price` when the reading stays away from zero, `zero_centered` when it crosses zero.

Every rule in this requirement MUST run only during first registration and MUST NOT re-run on read-back.

#### Scenario: Misdeclared narrow-range reading refused by the earned width

- GIVEN a condition key with a reading of 0.99 declared as `percent_0_100`
- WHEN the design declares a tolerance of 0.99
- THEN registration rejects it because the earned ceiling is 0.01
- AND the message names `unit_interval` as the narrower kind the reading is consistent with

#### Scenario: Honest bounded-oscillator tolerance still accepted

- GIVEN a condition key with a reading of 70.0 declared as `percent_0_100`
- WHEN the design declares a tolerance of 1.0
- THEN registration accepts the design

#### Scenario: Refusal messages route unbounded readings

- GIVEN a design refused for declaring the legacy `indicator` kind, or for a reading outside its declared domain
- WHEN the rejection message is produced
- THEN it names `price` for unbounded readings away from zero and `zero_centered` for unbounded readings crossing zero

### Requirement: Design Contract Supports Optional Per-Key Condition Scale Declaration

The `AcceptanceExample` contract MUST accept an optional `condition_scales` field mapping condition keys to a declared scale kind, with the vocabulary and codebase-owned domains established by change `rtb-flow-indicator-domain-declaration`, unchanged by this change.

The `ConditionScale` documentation MUST state where an UNBOUNDED reading belongs — `price` for a reading that stays away from zero, `zero_centered` for one that crosses zero — and MUST state that no member is added for unbounded oscillators such as CCI or the MACD line, because a fabricated domain would be a false declaration made by the codebase itself and a hand-picked flat ceiling would reintroduce the retired flat-ceiling defect.

#### Scenario: Unbounded-reading guidance is discoverable

- GIVEN an author with a CCI reading and no bounded domain that fits it
- WHEN they consult the `ConditionScale` documentation
- THEN it routes them to `price` or `zero_centered` and explains why no CCI member exists
