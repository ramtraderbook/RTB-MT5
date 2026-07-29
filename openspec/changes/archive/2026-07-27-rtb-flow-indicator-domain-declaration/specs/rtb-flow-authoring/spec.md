# Delta for RTB Flow Authoring

## MODIFIED Requirements

### Requirement: Design Contract Supports Optional Per-Key Condition Scale Declaration

The `AcceptanceExample` contract MUST accept an optional `condition_scales` field mapping condition keys to a declared scale kind. The vocabulary MUST be `price`, `zero_centered`, `percent_0_100`, `unit_interval`, `correlation`, and the LEGACY value `indicator`. Each of `percent_0_100`, `unit_interval` and `correlation` MUST be bound to a fixed numeric domain owned by the codebase (`[0, 100]`, `[0, 1]`, `[-1, 1]` respectively); an author MUST NOT be able to declare a domain, only to select a member. Every key present in `condition_scales` MUST also be a key of that same example's `conditions`. When `condition_scales` is absent, no scale-consistency rule applies to that example.

The legacy value `indicator` MUST remain a constructible enum value permanently, so that any already-persisted `design_json` carrying it can still be read back via `StrategyDesign.model_validate_json()`. The shape layer MUST NOT reject it.

`StrategyDesign.schema_version` remains `Literal[1, 2]`; the new members are additive VALUES of the existing version-2-gated field and MUST NOT require a further version.

#### Scenario: Explicit-domain member accepted

- GIVEN an acceptance example whose `conditions` include "stoch_k" with a reading of 0.72
- WHEN the design declares `condition_scales={"stoch_k": "unit_interval"}`
- THEN contract validation accepts the design

#### Scenario: Legacy indicator value still constructs

- GIVEN a stored `design_json` declaring `condition_scales={"rsi_14": "indicator"}`
- WHEN the design is read back via `StrategyDesign.model_validate_json()`
- THEN construction succeeds and no shape-layer rule rejects it

#### Scenario: Declaration for a key outside conditions is rejected

- GIVEN an acceptance example whose `conditions` include only "close"
- WHEN the design declares `condition_scales={"rsi_14": "percent_0_100"}`
- THEN contract validation rejects the design and identifies the unknown key

### Requirement: Registration Enforces Domain-Derived Explicit-Tolerance Ceilings, Fail-Closed, First Registration Only

`validate_strategy_design_for_registration()` MUST reject any `condition_tolerances` entry that exceeds the ceiling for its key's declared scale kind, using the ceiling formula mirrored EXACTLY from the `rtb-flow-verification` capability's evaluator. For a bounded-domain member the ceiling MUST be the smaller of one percent of the declared domain's width and the distance from the reading to the nearer domain boundary, so that the two-sided acceptance window lies inside the declared domain. The rejection message MUST identify which term bound the ceiling.

Registration MUST reject any key declared with the LEGACY `indicator` kind, and the message MUST name the explicit-domain replacements. Registration MUST reject a bounded-domain key whose `conditions` reading falls outside its own declared domain, reporting the key, the reading and the domain. A key absent from `condition_scales` MUST continue to be evaluated against the strict price-grade ceiling.

Every rule in this requirement MUST run only during first registration of a new design and MUST NOT re-run when an already-registered design is read back.

#### Scenario: Honest bounded-oscillator tolerance accepted

- GIVEN a condition key "rsi_14" with a reading of 70.0 declared as `percent_0_100`
- WHEN the design declares `condition_tolerances={"rsi_14": 1.0}`
- THEN registration accepts the design

#### Scenario: Misdeclared narrow-range reading is refused by containment

- GIVEN a condition key "stoch_k" with a reading of 0.72 declared as `percent_0_100`
- WHEN the design declares `condition_tolerances={"stoch_k": 1.0}`
- THEN registration rejects the design because the window would leave the declared domain
- AND the message identifies window containment as the binding term

#### Scenario: Legacy indicator kind refused at registration

- GIVEN a condition key declared as `indicator`
- WHEN the design is submitted for registration
- THEN registration rejects it and names `percent_0_100`, `unit_interval` and `correlation` as replacements

#### Scenario: Reading outside its own declared domain refused

- GIVEN a condition key "corr_20" with a reading of 1.4 declared as `correlation`
- WHEN the design is submitted for registration
- THEN registration rejects it and reports the key, the reading and the domain

#### Scenario: Registration rules never re-run on read-back

- GIVEN an already-registered design whose stored `design_json` declares the legacy `indicator` kind
- WHEN `verify_semantic` or `freeze_and_mint` loads it from storage
- THEN no registration rule fires and the design remains loadable
