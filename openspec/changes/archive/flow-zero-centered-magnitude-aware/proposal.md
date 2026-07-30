# Proposal: Make `zero_centered`'s Ceiling Consult the Reading

## Intent

`zero_centered` returned `_ZERO_SCALE_CEILING` (0.1) unconditionally —
the only branch of `_explicit_condition_tolerance_ceiling()` that never
consulted `expected`. That is verbatim the property which retired
`_INDICATOR_SCALE_CEILING` as escalated finding P0-1.

## Reproduced

| `expected` | undeclared (fail closed) | `zero_centered` | ratio |
|---|---|---|---|
| 0.0004 | 0.1 | 0.1 | 1x |
| 0.01 | 2e-05 | 0.1 | **5000x** |
| 0.5 | 0.001 | 0.1 | 100x |
| 1.0 | 0.002 | 0.1 | 50x |
| 30.0 | 0.06 | 0.1 | 1.67x |
| 100.0 | 0.2 | 0.1 | 0.5x |

So DECLARING the scale bought a WIDER window than declaring nothing, for
any reading in roughly [1e-3, 50). At FX MACD-line scale an example
claiming `macd == 0.0004` verified on bars reading −0.09 through +0.09 —
including a sign flip, 225x the declared reading. The example asserted
nothing.

## The diagnosis: the scope was wrong, not the constant

`_ZERO_SCALE_CEILING` is justified for the NEAR-ZERO regime, where
proportionality has nothing to be proportional to. `zero_centered`
applied it at EVERY magnitude. But a reading of 30.0 is not near zero by
any reading of the word, and admits proportional tolerance exactly as a
price of 30.0 does. `zero_centered` is special only where its own
justification applies.

## Why this reconciles the two records rather than overturning either

Two recorded decisions appeared to conflict, which is why this was
escalated for a decision rather than fixed by inference:

- `semantics.py` / `design.md § "Decision 1"`: `zero_centered` reuses
  this exact ceiling **on purpose**, "instead of introducing a new
  constant". **Still true** — same constant, none added.
- `openspec/specs/rtb-flow-authoring/spec.md`: a hand-picked **flat**
  ceiling reintroduces the retired flat-ceiling defect. **Now
  satisfied** — the ceiling consults the reading.

Near zero the declared and undeclared ceilings were ALREADY identical,
so the regime `zero_centered` exists for is untouched. Only the range
where the constant's justification stops applying is tightened.

## Change

The branch defers to the same strict, magnitude-aware ceiling the
UNDECLARED fallback uses, extracted as
`_undeclared_condition_tolerance_ceiling()` so the two are the SAME CODE
rather than two copies that agree today. Mirrored in
`rtb.flow.validator`, per that module's standing convention —
registration admits on the validator's copy and verification evaluates
on `semantics`', so a divergence would admit a design that then cannot
verify. A test pins their equality directly.

## Consequence, stated plainly

`zero_centered` now buys **nothing**: it is exactly equal to failing
closed at every magnitude, never looser and never stricter. It survives
as a declaration of intent and as a registration/routing signal — the
shape `indicator`'s demotion took, minus the refusal.

Rejected alternatives, both offered before this was chosen: an
author-declared amplitude with an earned-ceiling clamp (more expressive,
not spec-forbidden since the ban is on the CODEBASE inventing a domain,
but it reintroduces the misdeclaration problem the earned-ceiling work
already had to neutralise, for a use case not yet in production); and
accept-and-document, which leaves a known 5000x hole.

## Read-back safety (the R2-B lesson)

No stored design becomes unconstructible or newly refuted:

- The ceiling **clamps** (`min(explicit_tolerance, explicit_ceiling)`),
  it never refuses, so an already-registered design stays evaluable with
  a narrower effective window.
- **The first draft of this section was wrong, and a blind judge caught
  it.** It called this "a strictly-tightening clamp" and leaned on the
  monotonicity property `rtb-flow-indicator-domain-declaration` pinned.
  But this change does NOT shrink uniformly: above roughly
  `|reading| = 50` the new ceiling RISES from the old flat 0.1 to as
  much as 1.0. Right conclusion, wrong reasoning.

  What actually holds depends on the ADMISSION GATE. The pre-change
  registration check refused any `zero_centered` tolerance above 0.1, so
  every STORED design has `explicit <= 0.1`; the effective tolerance is
  `min(explicit, ceiling)`, and wherever the ceiling rose it rose to at
  least 0.1, so the `min` still selects `explicit` and the effective
  window is unchanged rather than widened. Widening is reachable only by
  a caller that bypassed the gate — which `_condition_matches` itself
  documents as possible and which no production path does.

  That lemma is now PINNED by test across the widened region, together
  with a guard proving the widened region genuinely exists so the lemma
  cannot become vacuous.
- The live database carries **zero** designs using `zero_centered`, so
  nothing on this deployment is affected either way.

New registrations with a too-wide tolerance ARE refused. That is the
intended tightening, not a side effect.

## Verification

- 3908 backend tests pass (from 3861), `ruff check .` clean.
- `zero_centered` proven equal to the fail-closed ceiling at ten
  magnitudes including negatives, and `<=` it everywhere — the safety
  property `indicator`'s demotion established.
- The near-zero regime pinned unchanged at 0.1.
- The read-back gate lemma pinned across the widened region, with a
  guard proving that region is non-empty so the lemma is not vacuous.
- `semantics` and `validator` proven numerically identical across every
  scale and reading tested.

## Note on coverage

The change broke no existing test, and the reason is sharper than the
first draft of this section claimed. That draft said every pre-existing
`zero_centered` test used a reading of exactly `0.0`; a blind judge
showed that is false. A pre-existing cross-module sweep DOES exercise
`zero_centered` at 0.5, 27.0, 70.0, 2000.0 and negatives.

It could not catch the defect because of WHAT it asserts, not which
values it feeds: it checks only that `validator` and `semantics` agree
with each other. Two mirrored copies of a wrong ceiling agree perfectly.
The only pre-existing tests asserting a `zero_centered` ceiling VALUE
use a reading of `0.0`, inside the near-zero regime where old and new
are identical.

That is the more useful lesson: a test can sweep exactly the right
inputs and still be blind, if the property it asserts is symmetry
between two implementations rather than correctness of either.
