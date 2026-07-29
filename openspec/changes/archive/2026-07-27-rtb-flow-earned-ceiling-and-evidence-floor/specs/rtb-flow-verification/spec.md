# Delta for RTB Flow Verification

## MODIFIED Requirements

### Requirement: Evaluator Clamps Explicit Tolerances by Declared Scale, Fail-Closed

`evaluate_semantics()` MUST clamp every explicit `condition_tolerances` value to a ceiling keyed to that key's DECLARED scale kind, never to the reading's bare numeric magnitude as a way of CHOOSING a scale regime.

For a bounded-domain kind the ceiling MUST be the minimum of the EARNED width term and the distance from the reading to each boundary of the DECLARED domain, floored at the module's absolute tolerance. The EARNED width term MUST be one percent of the width of the NARROWEST codebase-owned domain that CONTAINS the reading, falling back to the declared domain's own width when no domain contains it. The declared domain MUST continue to supply the containment terms and MUST remain the admission gate.

Because a registered design's reading always lies inside its declared domain, the earned width MUST always be less than or equal to the declared width; the resulting ceiling MUST therefore never exceed what the declared-width formula alone would have produced, for any input.

The domain table MUST remain codebase-owned and MUST NOT be declarable by a design author. The LEGACY `indicator` kind, `price`, `zero_centered`, the near-zero fallback and the outer maximum-tolerance clamp are unchanged. `rtb.flow.validator` MUST mirror this formula exactly, and the automated drift guard MUST cover the earned term.

#### Scenario: Misdeclaration within the domain overlap earns nothing

- GIVEN a reading of 0.99 declared as `percent_0_100`
- WHEN the explicit ceiling is computed
- THEN it is 0.01, the same ceiling an honest `unit_interval` declaration would receive
- AND the misdeclaration buys no wider window than the honest declaration, because 0.99 lies inside BOTH domains (the "domain overlap")

#### Scenario: Misdeclaration just outside the overlap still earns width (disclosed residual, out of scope)

- GIVEN a reading of 1.01 declared as `percent_0_100` with an explicit tolerance of 1.0
- WHEN the explicit ceiling is computed
- THEN it is 1.0, because no narrower codebase-owned domain contains 1.01, so the earned width term falls back to the declared domain's own width
- AND this is NOT a defect this change closes: the stated reading is itself a declaration, and nothing checks it against reality; closing it further would require inferring the reading's true family from magnitude alone, the heuristic obs #3352 already refuted

#### Scenario: A reading outside the overlap keeps its declared width

- GIVEN a reading of 70.0 declared as `percent_0_100`, contained by no narrower domain
- WHEN the explicit ceiling is computed
- THEN it is 1.0, unchanged

#### Scenario: A negative correlation keeps its declared width

- GIVEN a reading of -0.5 declared as `correlation`, contained only by `[-1, 1]`
- WHEN the explicit ceiling is computed
- THEN it is 0.02, unchanged

#### Scenario: The earned term can never widen a ceiling

- GIVEN any scale kind and any reading
- WHEN the ceiling is computed with the earned width term
- THEN it is less than or equal to the ceiling the declared width term alone would produce

## ADDED Requirements

### Requirement: Minting Requires Non-Singleton Positive Evidence

`freeze_and_mint()` MUST reject a design unless at least one acceptance example whose verdict is `VERIFIED` rests on two or more matching bars. One matching bar cannot distinguish the declared rule firing from a coincidence on a single bar; two is the smallest count that requires the declared behaviour to repeat.

Matching bars MUST be counted as DISTINCT `bar_time` values, never as a raw count of matched `SIGNAL_EVAL` records (fix round 1, Judgment Day FIX 1). `EvaluationTiming.TICK` is a legal `evaluate_on` value whose anti-lookahead check is an explicit no-op, so an honest tick design can legitimately emit multiple `SIGNAL_EVAL` records for the same bar; counting records rather than bars would let such a design clear the floor on repeated ticks of a single bar. A matched sequence with no resolvable `bar_time` MUST be DROPPED from the count (fix round 2, Judgment Day round 2 — fix round 1 mandated the opposite, on inverted reasoning). Because this count is only ever compared against the minimum as a LOWER BOUND, over-counting is the permissive direction and would let an evaluation with empty or incomplete records clear the floor on unresolvable sequences alone; under-counting can only cause a rejection or a repair, which is fail closed.

This rule MUST live in the minting gate AND in `rtb.flow.generation`'s bounded-generation loop's own SEMANTIC stage (fix round 1, Judgment Day FIX 2): a `VERIFIED` outcome that does not clear the evidence floor MUST be treated as repair-worthy by the generation loop, exactly like `REFUTED`/`INCONCLUSIVE`, rather than proceeding to a `GENERATED` success that `freeze_and_mint` would then refuse to mint. Both call sites MUST share one predicate rather than maintaining independent copies of the rule. The verdict lattice, `ExampleVerdict`, `SemanticOutcome` and `verify_semantic()`'s advisory outcome MUST all be unchanged. The rule MUST run AFTER the existing `REFUTED`/`INCONCLUSIVE`/`NOT_APPLICABLE` rejection at both call sites, so a design failing that check MUST still report that check's own reason.

Both `verify_semantic()` and `freeze_and_mint()` MUST report per-example matched DISTINCT-bar counts in their payloads, for every example rather than only verified ones, so thin evidence is visible during advisory triage. This addition MUST be additive: no existing payload key changes name, type or meaning.

#### Scenario: Minting refused on singleton evidence

- GIVEN a design whose only `VERIFIED` acceptance example matched exactly one bar
- WHEN `freeze_and_mint` runs
- THEN it rejects at stage `semantic`, mints nothing, and reports the per-example matched-bar counts

#### Scenario: Minting accepted on repeated evidence

- GIVEN a design whose `VERIFIED` acceptance example matched two bars
- WHEN `freeze_and_mint` runs
- THEN the evidence floor does not reject it

#### Scenario: One repeated example carries a singleton example

- GIVEN a design with one `VERIFIED` example matching one bar and another `VERIFIED` example matching two
- WHEN `freeze_and_mint` runs
- THEN the evidence floor does not reject it

#### Scenario: The floor never pre-empts an outcome rejection

- GIVEN a design whose semantic outcome is `REFUTED`
- WHEN `freeze_and_mint` runs
- THEN the rejection reports the outcome rejection, not the evidence floor

#### Scenario: Advisory verification stays advisory

- GIVEN a design whose only `VERIFIED` example matched one bar
- WHEN `verify_semantic` runs
- THEN it reports outcome `VERIFIED` unchanged, alongside the per-example matched-bar counts

#### Scenario: A tick design's repeated evaluation of one bar does not clear the floor

- GIVEN a `TICK`-mode design whose only `VERIFIED` acceptance example matched two `SIGNAL_EVAL` records that share the same `bar_time`
- WHEN `freeze_and_mint` runs
- THEN it rejects at stage `semantic`, because the two matched records resolve to exactly one distinct bar

#### Scenario: The generation loop's semantic gate agrees with the mint gate

- GIVEN a design whose only `VERIFIED` acceptance example matches a single bar on every generation attempt
- WHEN `rtb.flow.generation`'s bounded-generation loop runs
- THEN the loop treats the attempt as repair-worthy, exactly like `REFUTED`/`INCONCLUSIVE`, and never reports `GENERATED` success for it
