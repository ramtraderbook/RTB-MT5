# Spec-Merge Report — Condition Scale Declaration

- **status:** delta specs merged into `openspec/specs/`; change folder deliberately
  NOT archived
- **change:** `rtb-flow-condition-scale-declaration`
- **merged:** 2026-07-27
- **branch:** `chore/openspec-registry-condition-scales`

## Why this report exists separately from an archive report

`tasks.md` is 26 ticked / 0 open and the implementation is on `main`, but
`openspec/specs/` carried no mention of `condition_scales` at all — the shipped
requirements were absent from the registry. That is the same defect closed for
the two group-B changes in commit `4d55b3d1`.

The change is nevertheless NOT archived here. `2026-07-27-rtb-storage-migration-attestation/archive-report.md:212-217`
records a deliberate prior decision to leave this change active pending a
maintainer ruling on two escalated points (the flat indicator ceiling, and the
`REFUTED -> VERIFIED` monotonicity question — both restated in `CLAUDE.md`).
Merging the registry text does not resolve either, so archiving would overstate
what was decided. The registry now records what shipped; the change stays open
for the decisions that are still open.

## Delta specs merged

| Delta | Destination | Kind |
|---|---|---|
| `specs/rtb-flow-authoring/spec.md` | `openspec/specs/rtb-flow-authoring/spec.md` | 3 ADDED requirements |
| `specs/rtb-flow-verification/spec.md` | `openspec/specs/rtb-flow-verification/spec.md` | 2 ADDED requirements |

Both are pure additions. No existing requirement in either destination file
mentions tolerances or ceilings, so nothing was modified or removed — verified by
`rg -n "tolerance|ceiling|0\.02|2%"` over both files before the merge (zero hits).
The nine pre-existing requirements across the two files are untouched.

## Corrections applied during the merge — READ THIS

The merged text is **not byte-identical** to the delta. Six claims in the delta
did not match the shipped code, or omitted a rule the code enforces. The delta
files are left verbatim in this folder as the historical record.

1. **`indicator` was described as proportional. It is FLAT.** The delta's ceiling
   table said `indicator` is a "relative factor clamped to 1.0 absolute". The
   shipped branch is `return _INDICATOR_SCALE_CEILING` — a bare `1.0` that never
   reads `expected` (`semantics.py:297-298`, `validator.py:176-177`), and the
   constant's own comment is emphatic that it is "a FLAT ceiling, not a
   proportional one ... deliberately NOT expressed that way"
   (`semantics.py:181-189`). Merging the delta wording would have written a
   proportional requirement into the registry for a flat implementation — and
   would have obscured the very point that is currently ESCALATED.

2. **"Undeclared = strict price-grade ceiling" is false in both tails.** The delta
   (and the source comments) describe the undeclared branch as fail-closed to the
   `price` ceiling. The two branches are only identical over `1e-3 <= abs(e) <= 500`.
   Measured against the shipped functions:

   | reading | `price` ceiling | undeclared ceiling |
   |---|---|---|
   | 0.0005 | `1e-06` | `0.1` |
   | 1.085 | `0.00217` | `0.00217` |
   | 499.0 | `0.998` | `0.998` |
   | 60000.0 | `120.0` | `1.0` |

   Undeclared is 120x STRICTER at BTCUSD scale (the outer `_CONDITION_MAXIMUM_TOLERANCE`
   clamp, which `price` deliberately drops) and 100,000x LOOSER below the near-zero
   threshold (the R2-C fallback to `_ZERO_SCALE_CEILING`, which `price` does not
   get). The registry now states the undeclared branch as its own formula rather
   than as a synonym for `price`. See "Escalated" below — the near-zero direction
   is a real fail-closed inversion, not just a wording problem.

3. **Two enforced shape rules were missing.** The delta required only "keys of
   `condition_scales` must be a subset of `conditions`". The code also rejects a
   present-but-empty mapping (`models.py:631-638`) and a `condition_scales`
   declaration on an example with no `conditions` at all (`models.py:695-698`).
   Both are now requirements with scenarios.

4. **The `schema_version == 2` registration rule was buried, not required.** The
   delta mentioned it only as prose inside the contract requirement ("using
   `condition_scales` marks a design as version 2"). It is an enforced admission
   gate with its own error (`validator.py:541-566`, wired at `:586`). It is now
   stated as a rule of the registration requirement, with its own scenario.

5. **A scenario asserted an outcome its own inputs could not produce.** The delta's
   "Declared indicator scale within its ceiling is accepted" scenario declares
   `condition_scales` but never states `schema_version=2` — with `schema_version=1`
   that registration is REJECTED by the gate in correction 4, so the scenario as
   written was false. The two scenarios that declare scales now state
   `schema_version=2` explicitly.

6. **The drift-guard requirement understated the shipped guard.** The delta asked
   only that the two modules "compute numerically identical ceiling values". The
   shipped guard is two tests: constant-by-constant equality, AND a functional
   sweep over the ceiling functions themselves across 4 scale kinds x 9 readings,
   added specifically because constant equality pins the numbers but not the
   branch structure (`test_flow_semantics.py:973-1061`). The requirement now
   demands both, and names branch structure as the thing the sweep protects.

Two further edits are cosmetic: the ceiling table gained explicit formulas
alongside the prose approximations, and the registration requirement's title
dropped the redundant "Fail-Closed" now that the undeclared branch is stated
explicitly (correction 2).

## Correction applied after the bounded review (round 1)

The merged text was reviewed under gentle-ai lineage `review-ee089a9d8c501714`
(native risk classification: medium; one lens, `review-reliability`). It confirmed
the ceiling table, both mirrored implementations, the drift guard, the three model
shape rules, both registration gates, every numeric anchor, and all six corrections
above against the shipped code, and found no contradiction with the nine
pre-existing requirements. It raised one accuracy defect, which is fixed:

7. **An absolute claim that the undeclared branch itself violates.** The merged
   text said the ceiling is computed "never from the reading's bare numeric
   magnitude", and a scenario asserted "no branch of the formula inspects
   magnitude to choose a kind". The undeclared branch does exactly that: it tests
   `abs(e) < _ZERO_SCALE_THRESHOLD` to pick the `0.1` fallback over the
   price-grade formula (`semantics.py:322-323`, `validator.py:189-190`) — the same
   mechanism escalated below. In a requirement whose entire premise is that
   magnitude discrimination was REFUTED, a false absolute is precisely the failure
   mode being guarded against. The rule is now scoped to what actually holds —
   magnitude never selects WHICH formula applies for a DECLARED kind, while a
   formula may itself be proportional — the undeclared exception is stated
   explicitly with both divergence directions, and the scenario is reworded to
   match.

## Independent verification of the merged ceiling table

The table in `openspec/specs/rtb-flow-verification/spec.md` was transcribed BY
HAND back into a standalone function and swept against BOTH shipped
implementations — 4 scale kinds x 15 readings (including `0.0`, both sides of the
`1e-3` near-zero threshold, both sides of the `500.0` clamp crossover, and
negative readings), 60 pairs, all equal. The three numeric anchors quoted in the
merged scenarios (`0.00217` at 1.085 for `price` and for undeclared, `1.0` for
`indicator`) were recomputed by hand and matched. The three VERIFIED /
not-VERIFIED scenarios were re-run through the real `_condition_matches`, and
each produced the outcome the scenario claims.

## Escalated — NOT fixed here

**The undeclared branch is not fail-closed near zero.** Correction 2 above is a
documentation fix; the behaviour behind it is arguably a defect. An author who
DECLARES `price` on a reading of `0.0005` gets a ceiling of `1e-6`. An author who
declares NOTHING for that same reading gets `0.1` — a window 100,000x wider. The
undeclared path is supposed to be the strictest plausible reading precisely
because the author never stated a scale (`semantics.py:317-321`), and here it is
the loosest of the three non-indicator options.

The mechanism is understood: the undeclared branch inherits R2-C's near-zero
fallback, which exists so an explicitly declared tolerance on a zero-centred
reading is not silently collapsed to `1e-6`. That rationale applies to a DECLARED
`zero_centered` key. Whether it should also apply to an UNDECLARED one is a
design decision this change never made, and closing it would change admission
behaviour — out of scope for a registry sync. Recorded here rather than silently
dropped.

This sits alongside, and is independent of, the two points already escalated in
`CLAUDE.md` for this change.
