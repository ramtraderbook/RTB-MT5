# Tasks: flow-zero-centered-magnitude-aware

## 1. The ceiling

- [x] 1.1 Extract the UNDECLARED/LEGACY fallback body as
  `_undeclared_condition_tolerance_ceiling()` in `rtb.flow.semantics`.
- [x] 1.2 Make the `ZERO_CENTERED` branch defer to it, so the two are
  the SAME CODE rather than two copies that agree today.
- [x] 1.3 Mirror both in `rtb.flow.validator`, per that module's
  standing convention. Registration admits on the validator's copy and
  verification evaluates on `semantics`', so a divergence would admit a
  design that then cannot verify.
- [x] 1.4 Record in the code WHY this is a scope correction rather than
  an overturned decision — `design.md § "Decision 1"` (same constant, no
  new one) and the spec's flat-ceiling ban are BOTH satisfied, and near
  zero the two ceilings were already identical.

## 2. Tests

- [x] 2.1 Away from zero, `zero_centered` equals the fail-closed ceiling
  — ten magnitudes including negatives.
- [x] 2.2 Near zero it is unchanged at the flat ceiling: the regime the
  scale exists for must not be tightened.
- [x] 2.3 The safety property: `zero_centered <= undeclared` at every
  magnitude, pinning that a declaration can never buy more than failing
  closed.
- [x] 2.4 The specific reported numbers as a regression guard: 0.01 now
  buys 2e-05 (was 0.1), 0.5 now buys 0.001 (was 0.1).
- [x] 2.5 `semantics` and `validator` proven numerically identical.
- [x] 2.6 Full suite (3887 passed, from 3861) + `ruff check .`.

## 3. Read-back safety, verified not assumed

- [x] 3.1 The ceiling CLAMPS (`min(explicit_tolerance, ceiling)`), never
  refuses, so an already-registered design stays constructible and
  evaluable with a narrower effective window.
- [x] 3.2 A strictly-tightening clamp can move a verdict to
  `NOT_OBSERVED` but never to `REFUTED` — the monotonicity property
  change `rtb-flow-indicator-domain-declaration` already decided and
  pinned, whose reasoning applies unchanged to this identical shape.
  `TestNoNewRefutedMonotonicity` still passes.
- [x] 3.3 The live database carries ZERO designs using `zero_centered`,
  so nothing on this deployment is affected either way.

## 3b. Judgment Day corrections (applied)

Round 1: no CRITICAL. Both judges independently flagged the stale
author-facing "flat" documentation; one judge alone found the rest, and
one of those was the most important finding of the round.

- [x] 3b.1 **The read-back proof rested on a FALSE premise.** It called
  this "a strictly-tightening clamp" and cited the existing monotonicity
  property. But above roughly `|reading| = 50` the new ceiling RISES
  from the old flat 0.1 to as much as 1.0 — right conclusion, wrong
  reasoning. The real guarantee is the ADMISSION-GATE lemma: the
  pre-change gate refused any `zero_centered` tolerance above 0.1, so a
  stored design has `explicit <= 0.1`, and wherever the ceiling rose it
  rose to at least 0.1, so `min(explicit, ceiling)` still selects
  `explicit`. Now PINNED by test across the widened region, plus a
  guard proving that region is non-empty so the lemma cannot go vacuous.
- [x] 3b.2 `ConditionScale`'s docstring still said `ZERO_CENTERED` was
  "flat, unchanged" and "flat `0.1`" — author-facing, spec-governed, and
  made false by this change. Corrected in both places, plus the
  registration refusal message that routes an author to `zero_centered`
  and the two module comments that said it reuses the constant
  "verbatim".
- [x] 3b.3 The authoring delta declared `## MODIFIED Requirements` for a
  requirement name that does not exist in the base spec — it would have
  had no merge target at archive time. Relabelled `ADDED`.
- [x] 3b.4 No `rtb-flow-verification` delta shipped, although this
  change modifies EVALUATOR behaviour and that registry's requirement
  still listed `zero_centered` among the kinds that are "unchanged".
  Added, along with the read-back requirement stating the gate lemma.
- [x] 3b.5 The coverage claim was literally false. A pre-existing
  cross-module sweep DOES exercise `zero_centered` at 0.5, 27.0, 70.0
  and beyond; it is blind because it asserts only that `validator` and
  `semantics` agree with EACH OTHER, and two mirrored copies of a wrong
  ceiling agree perfectly. Corrected in the proposal and in the test
  docstring — the accurate version is the more useful lesson.
- [x] 3b.6 Renamed `test_zero_centered_scale_ceiling_is_flat_point_one`,
  whose name asserted a property the code no longer has and which passed
  only because its reading is `0.0`.

## 4. Notes

- The change broke no existing test. Every pre-existing `zero_centered`
  test used a reading of exactly `0.0` — inside the near-zero regime
  where old and new are identical. The gap lived entirely outside their
  coverage, which is why it survived review. Same shape as the audit
  drawdown defect closed earlier this session.
- Chosen by the maintainer from three options. The rejected two:
  author-declared amplitude with an earned-ceiling clamp (more
  expressive, and NOT spec-forbidden — the ban is on the CODEBASE
  inventing a domain, not the author declaring one — but it reintroduces
  the misdeclaration problem the earned-ceiling work already had to
  neutralise, for a use case not yet in production); and
  accept-and-document, which leaves a known 5000x hole.
