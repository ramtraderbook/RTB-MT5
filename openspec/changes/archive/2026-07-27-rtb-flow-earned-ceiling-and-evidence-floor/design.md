# Design: Earned-Domain Ceiling + Minting Evidence Floor

Closes the three items `rtb-flow-indicator-domain-declaration` left
open. F1 and F3 share the scale surface; F2 is the mint gate. They ship
together because all three are that change's disclosed remainder.

---

## Decision 1 (F1): the width term becomes the EARNED domain

**Decided:** the bounded-domain width term is keyed to the narrowest
codebase-owned domain the READING is consistent with, not to the
declared one. The declared domain keeps both other jobs — it is still
the admission gate (registration refuses a reading outside it) and it
still supplies the containment terms.

### 1.1 The formula

```python
def _bounded_domain_ceiling(expected, *, declared):
    declared_lo, declared_hi = _CONDITION_SCALE_DOMAINS[declared]
    containing = [
        _BOUNDED_DOMAIN_CEILING_FRACTION * (hi - lo)
        for (lo, hi) in _CONDITION_SCALE_DOMAINS.values()
        if lo <= expected <= hi
    ]
    earned_width = (
        min(containing) if containing
        else _BOUNDED_DOMAIN_CEILING_FRACTION * (declared_hi - declared_lo)
    )
    return max(
        _CONDITION_ABSOLUTE_TOLERANCE,
        min(earned_width, expected - declared_lo, declared_hi - expected),
    )
```

The `else` arm only fires for a reading outside EVERY domain, which
registration already refuses; it exists because this is a pure function
any caller may reach with such a value, and it keeps the result bounded
rather than `min()`-ing an empty sequence.

### 1.2 Why this cannot widen anything

`declared` always contains `expected` for any registered design, so
`declared`'s own width is a member of `containing`, so
`earned_width <= declared_width`. The rest of the expression is
unchanged. Therefore for every input the new ceiling is `<=` the old
one — pinned by an executable sweep, not merely argued.

This is the property that makes the change safe under the ALREADY
DECIDED P0-2 monotonicity contract (`rtb-flow-indicator-domain-
declaration` design.md § "Decision 1"): a strictly-stricter-or-equal
clamp can only shrink or hold a matching-bar set, so `* -> REFUTED`
remains impossible, and a `REFUTED -> VERIFIED` move is the already-
decided intended behaviour.

### 1.3 Why magnitude here is legitimate

Obs #3352 refuted magnitude as a way to CHOOSE a scale regime, because
choosing wrong grants a window the reading never earned — the flat 2%
factor delivering 217 pips where 22 were intended is that failure. The
earned-width rule never chooses a family and never widens: it subtracts
only. Its worst case is over-strictness, which fails closed at
registration with the earned number named.

### 1.4 Effect table (each row is a test)

| Reading | Declared | Containing domains | Earned | Containment | Before | After |
|---------|----------|--------------------|--------|-------------|--------|-------|
| `70.0` | `percent_0_100` | `[0,100]` | 1.0 | `min(70, 30)` | 1.0 | **1.0** |
| `27.0` | `percent_0_100` | `[0,100]` | 1.0 | `min(27, 73)` | 1.0 | **1.0** |
| `0.72` | `unit_interval` | all three | 0.01 | `min(0.72, 0.28)` | 0.01 | **0.01** |
| `0.72` | `percent_0_100` | all three | 0.01 | `min(0.72, 99.28)` | 0.72 | **0.01** |
| `0.99` | `percent_0_100` | all three | 0.01 | `min(0.99, 99.01)` | 0.99 | **0.01** |
| `-0.5` | `correlation` | `[-1,1]` | 0.02 | `min(0.5, 1.5)` | 0.02 | **0.02** |
| `0.98` | `correlation` | all three | 0.01 | `min(1.98, 0.02)` | 0.02 | **0.01** |
| `0.5` | `percent_0_100` | all three | 0.01 | `min(0.5, 99.5)` | 0.5 | **0.01** |
| `1.5` | `percent_0_100` | `[0,100]` | 1.0 | `min(1.5, 98.5)` | 1.0 | **1.0** |

Note the boundary: at `1.5` only `[0,100]` contains the reading, so the
full `1.0` is earned. The narrowing applies exactly where the domains
genuinely overlap.

### 1.5 Disclosed cost

Stated as a claim about the WIDTH TERM, which is the only thing this
change touches (fix round 2, Judgment Day round 2 -- both earlier
versions of this paragraph quantified over the reading ranges as if the
width term were always the BINDING term, which is false wherever
containment already bound tighter):

- For a `correlation` reading in `[0.0, 1.0]` the earned width term
  drops from `0.02` to `0.01`.
- For a `percent_0_100` reading in `[0.0, 1.0]` it drops from `1.0` to
  `0.01`.

The FINAL ceiling changes only where that width term actually binds.
Verified at the edges: `correlation 0.98` DOES change (`0.02 -> 0.01`),
`correlation 0.99` does NOT (containment `1 - 0.99 = 0.01` already bound
it to `0.01` before this change), `percent_0_100 1.0` DOES change
(`1.0 -> 0.01`), `percent_0_100 0.005` does NOT (containment `0.005`
already bound it). Every affected reading gets strictly less, never
more.

Do NOT claim the resulting ceiling is always at least 1% of the
narrowest range: where containment binds it can be smaller (`correlation
0.995 -> 0.005`). That was equally true BEFORE this change -- containment
is untouched here -- so it is a property of the containment rule, not a
cost this change introduces.

There is deliberately NO escape hatch: a design that needs more has
nothing in it that distinguishes it from the misdeclaration this rule
closes.

---

## Decision 2 (F2): a minting evidence floor of two

**Decided:** `freeze_and_mint` requires at least one `VERIFIED`
acceptance example resting on `>= 2` matching bars.

### 2.1 Why two, and why not a tuned number

`1` is a singleton — it cannot distinguish "the declared rule fired"
from "a coincidence on one bar". `2` is the smallest number that
requires the behaviour to REPEAT. Every larger value is tuning with no
principled stopping point, and a hand-picked constant whose
justification does not survive arithmetic is this project's documented
failure mode. The claim made here is exactly what `2` buys and no more:
it rules out minting on a single coincidental bar. It is NOT a claim of
statistical power.

### 2.2 Placement — mint gate only, lattice untouched

Mirrors audit finding G2.3 verbatim. `evaluate_semantics()`, the verdict
lattice, `ExampleVerdict` and `SemanticOutcome` are UNCHANGED, and
`verify_semantic` keeps reporting the honest advisory outcome. Only
`freeze_and_mint` — the one place "verified" is claimed as fact rather
than reported as triage — additionally refuses.

The check runs AFTER the existing outcome rejection, so a
`REFUTED`/`INCONCLUSIVE`/`NOT_APPLICABLE` design still reports its
existing stage and reason rather than being relabelled.

### 2.3 Data source

`SemanticEvaluation.example_matched_sequences` (`semantics.py:325`)
already carries the matched bar sequences per example, populated in
`evaluate_semantics()` at `semantics.py:683`. No new evaluator output is
needed:

```python
verified_counts = {
    example_id: len(evaluation.example_matched_sequences.get(example_id, ()))
    for example_id, verdict in evaluation.example_verdicts.items()
    if verdict is ExampleVerdict.VERIFIED
}
if not any(count >= _MINIMUM_VERIFIED_MATCHING_BARS for count in verified_counts.values()):
    -> reject, stage "semantic", with `verified_example_match_counts` in the payload
```

### 2.4 Payload

Both `verify_semantic` and `freeze_and_mint` gain
`example_match_counts` (every example, not only verified ones) so the
thinness of the evidence is visible during ADVISORY triage rather than
only at the closing gate. Additive: no existing key changes name, type
or meaning.

---

## Decision 3 (F3): no member for unbounded oscillators

**Decided:** add no `ConditionScale` member. Add guidance.

CCI has no true range — it routinely exceeds `+/-100`. A member
declaring a fabricated domain would be the CODEBASE making the same
false domain declaration Decision 1 exists to neutralise, and a member
with a hand-picked flat ceiling would reintroduce the
`_INDICATOR_SCALE_CEILING` defect P0-1 retired.

The existing vocabulary already serves these readings; nothing says so:

| Reading shape | Kind | Ceiling | Example |
|---------------|------|---------|---------|
| Unbounded, stays away from zero | `price` | 0.2% of the reading (unit-invariant, no outer clamp) | CCI `150.0` -> `0.3` |
| Unbounded, crosses zero | `zero_centered` | flat `0.1` (a proportional term collapses at zero) | MACD histogram |

This table moves into the `ConditionScale` docstring, and the
registration refusal messages for the legacy `indicator` kind and for an
out-of-domain reading both name it, so an author who reaches for a
bounded member with an unbounded reading is routed rather than left
guessing.

---

## What is NOT changed

- The verdict lattice, `ExampleVerdict`, `SemanticOutcome`,
  `evaluate_semantics()`'s outcome.
- `price` / `zero_centered` ceilings, the default (non-explicit) branch,
  the near-zero fallback, `_CONDITION_MAXIMUM_TOLERANCE`.
- `_CONDITION_SCALE_DOMAINS`' membership and values, and
  `_BOUNDED_DOMAIN_CEILING_FRACTION`.
- `schema_version`, any model field, any migration.
- The legacy `indicator` fail-closed path and its read-back safety.
