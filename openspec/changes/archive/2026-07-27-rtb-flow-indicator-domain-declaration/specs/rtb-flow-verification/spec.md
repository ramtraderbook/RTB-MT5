# Delta for RTB Flow Verification

## MODIFIED Requirements

### Requirement: Evaluator Clamps Explicit Tolerances by Declared Scale, Fail-Closed

`evaluate_semantics()` MUST clamp every explicit `condition_tolerances` value to a ceiling keyed to that key's DECLARED scale kind, never to the reading's bare numeric magnitude.

For a bounded-domain kind (`percent_0_100`, `unit_interval`, `correlation`) the ceiling MUST be the minimum of one percent of the declared domain's WIDTH and the distance from the reading to each domain boundary, floored at the module's absolute tolerance. The domain table MUST be owned by the codebase, MUST be the single source from which the width term is derived, and MUST NOT be declarable by a design author.

The LEGACY `indicator` kind MUST fail closed to the same strict price-grade ceiling an UNDECLARED key receives. The evaluator MUST NOT reject it, because a design already persisted with that kind must stay evaluable.

`price`, `zero_centered`, the near-zero fallback and the outer maximum-tolerance clamp are unchanged. `rtb.flow.validator` MUST mirror this formula exactly, and an automated drift guard MUST prove the domain table, the width fraction and the containment term stay numerically identical across both modules.

#### Scenario: Derived ceiling for each bounded domain

- GIVEN the codebase-owned domain table
- WHEN the ceiling for each bounded-domain kind is computed for a centred reading
- THEN `percent_0_100` yields 1.0, `unit_interval` yields 0.01 and `correlation` yields 0.02
- AND each equals one percent of that domain's width

#### Scenario: Containment binds a misdeclared reading

- GIVEN a reading of 0.72 declared as `percent_0_100`
- WHEN the explicit ceiling is computed
- THEN it is 0.72, not the 1.0 width term, because the window must stay inside `[0, 100]`

#### Scenario: Legacy indicator evaluates as undeclared

- GIVEN a reading declared with the legacy `indicator` kind
- WHEN the explicit ceiling is computed
- THEN it equals the ceiling the same reading would receive with no declaration at all

## ADDED Requirements

### Requirement: Verdict Monotonicity Under a Stricter Clamp

Any change that can only SHRINK the set of bars matching an acceptance example MUST NOT make a previously non-refuted example become `REFUTED`. `ExampleVerdict.REFUTED` requires a matching CONTRADICTING bar, and a subset of the previous matches cannot contain a bar the superset lacked. This is the safety-relevant half of the contract and MUST hold unconditionally.

A `REFUTED -> VERIFIED` transition IS permitted and is INTENDED. A tolerance defines the SCOPE of an acceptance example's claim, so a bar outside that window is addressed by the claim in neither direction: it MUST NOT count as evidence against the claim any more than it counts for it. A bar dropped by a stricter clamp MUST therefore be removed from BOTH roles. Verdicts MUST remain a pure function of the design and the observed records, and MUST NOT depend on the history of previous ceilings.

#### Scenario: Stricter clamp never creates a refutation

- GIVEN a design whose only matching bar AGREES with its expectation under a retired wider ceiling
- WHEN the same design and bar are evaluated under a stricter ceiling that drops the bar
- THEN the verdict is `NOT_OBSERVED` and is never `REFUTED`

#### Scenario: Stricter clamp may verify a previously refuted design

- GIVEN a design evaluated over two bars, one contradicting and one agreeing, both matching under a retired wider ceiling and therefore `REFUTED`
- WHEN a stricter ceiling drops only the contradicting bar
- THEN the verdict is `VERIFIED` and the design becomes mintable

#### Scenario: A dropped bar is evidence for neither side

- GIVEN the contradicting bar alone under the stricter ceiling
- WHEN the design is evaluated
- THEN the verdict is `NOT_OBSERVED`, proving the bar was removed from both roles
