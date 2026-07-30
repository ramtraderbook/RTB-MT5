# rtb-flow-authoring (delta)

## ADDED Requirements

### Requirement: The `zero_centered` Ceiling Consults the Reading

The tolerance ceiling for a declared `zero_centered` condition scale MUST depend on the reading, and MUST NOT be a flat value applied at every magnitude.

It MUST equal the ceiling applied to an UNDECLARED condition: the flat near-zero ceiling where the reading is too close to zero for proportionality to mean anything, and the price-grade proportional ceiling above that, subject to the same outer clamp.

Consequently, declaring `zero_centered` MUST NEVER buy a wider acceptance window than declaring no scale at all. This is the same safety property the demotion of the LEGACY `indicator` kind established.

(No base requirement of this name exists, so this is ADDED rather than MODIFIED -- a blind judge caught the mislabel, which would have left the delta with no merge target at archive time. Previously: `zero_centered` returned the near-zero constant unconditionally — the only scale branch that never consulted the reading, which is the property that retired `_INDICATOR_SCALE_CEILING`. Measured, declaring it bought up to 5000x more tolerance than failing closed for readings in roughly [1e-3, 50). The constant was justified for the near-zero regime and applied at every magnitude; the SCOPE was wrong, not the constant. Near zero the two ceilings were already identical, so the regime the scale exists for is unchanged.)

#### Scenario: away from zero the declared ceiling equals failing closed

- GIVEN an acceptance example whose condition reading is not near zero
- AND `zero_centered` declared for that condition
- WHEN the tolerance ceiling is computed
- THEN it equals the ceiling computed for the same reading with no scale declared

#### Scenario: the near-zero regime is unchanged

- GIVEN a condition reading close enough to zero that proportionality is meaningless
- AND `zero_centered` declared for it
- THEN the ceiling is the flat near-zero ceiling, as before

#### Scenario: a declaration never buys more than failing closed

- GIVEN any condition reading
- WHEN the `zero_centered` ceiling and the undeclared ceiling are compared
- THEN the declared ceiling is never greater than the undeclared one

#### Scenario: registration and verification agree exactly

- GIVEN any condition reading with `zero_centered` declared
- WHEN the ceiling used at REGISTRATION and the ceiling used at VERIFICATION are compared
- THEN they are numerically identical, so no design can be admitted that then cannot verify

#### Scenario: an already-registered design remains evaluable

- GIVEN a design already registered with a `zero_centered` tolerance wider than the new ceiling
- WHEN it is read back and evaluated
- THEN it remains constructible, its tolerance is clamped rather than refused, and no previously non-refuted example becomes REFUTED
