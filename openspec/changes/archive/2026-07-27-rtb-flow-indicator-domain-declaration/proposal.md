# Proposal: Indicator Domain Declaration + Verdict-Monotonicity Decision

## Intent

Resolve the **two escalated P0 questions** left open by change
`rtb-flow-condition-scale-declaration` (Judgment Day, ESCALATED — see
`CLAUDE.md` § "Open, escalated"). Both are design decisions, not bugs
with an obvious fix, and neither can be settled by tightening a number.

**P0-1 — `_INDICATOR_SCALE_CEILING` is a flat `1.0` that never consults
the reading** (`semantics.py:189`, mirrored `validator.py:138`). The
judges split CRITICAL/WARNING, which is why it escalated. An HONEST
`indicator` declaration on any oscillator outside the 0-100 family buys
a window wider than the reading's entire range: a normalised 0-1
stochastic reading `0.72` with `condition_tolerances={"stoch": 1.0}`
gets a `[-0.28, 1.72]` acceptance window — every possible value of that
indicator matches, so the condition asserts nothing. A correlation in
`[-1, 1]` gets half its range in each direction. Bounding the ceiling by
the reading's *magnitude* is exactly the heuristic the predecessor change
exists to reject (obs #3352), so the fix must come from somewhere else.

**P0-2 — `REFUTED -> VERIFIED` is reachable.** The safety-relevant half
(`* -> REFUTED` impossible under a stricter clamp) holds. But a stored
design evaluated over multiple bars can move `REFUTED -> VERIFIED` when
the stricter clamp drops the contradicting bar and keeps an agreeing
one, so a design that could not mint before the predecessor change now
can. Whether that is a defect or the honest consequence of a tighter
ceiling was left undecided, and `TestNoNewRefutedMonotonicity`
deliberately left it UNPINNED.

P0-2 must be decided FIRST: it is the general question "is it legitimate
for a corrected, stricter window to change a verdict in the permissive
direction?". P0-1 shrinks a window again, so it cannot be shipped
honestly while the answer is open.

## Scope

### In Scope

**P0-2 (decision + pin).** Record `REFUTED -> VERIFIED` as INTENDED, on
the symmetry argument (below), and pin the previously-unpinned two-bar
counterexample as a behavioural test. No production code changes.

**P0-1 (decision + enforcement).** Replace the single vague `indicator`
scale with explicit-domain members whose ceiling is DERIVED from the
domain the codebase defines, plus a window-containment rule:
- New `ConditionScale` members `percent_0_100`, `unit_interval`,
  `correlation`, each bound to a fixed domain owned by the codebase (an
  author cannot invent a domain, so the ceiling can never be widened by
  declaration).
- Ceiling for a bounded-domain scale = `1%` of the domain's WIDTH,
  additionally clamped so the two-sided acceptance window stays inside
  the domain.
- `indicator` becomes LEGACY: still constructible (read-back safety),
  refused at REGISTRATION with an actionable remedy, and fail-closed to
  the strict `price`-grade ceiling at evaluation.
- Registration rejects a declared reading that falls outside its own
  declared domain.
- `validator.py` mirrors `semantics.py` verbatim; the existing numeric
  drift guard is extended to every new member.

### Out of Scope
- `price` and `zero_centered` ceilings — unchanged.
- The DEFAULT (non-explicit) tolerance branch — unchanged.
- `schema_version` — stays `Literal[1, 2]`; the new members are
  additive VALUES of the existing v2-gated `condition_scales` field.
- Minimum-evidence-quantity gating (see Follow-ups) — pre-existing and
  orthogonal.
- Any trade/order capability — the safety invariant is untouchable.
- Rewriting stored `strategy_designs` rows (write-once, never touched).

## Capabilities

### New Capabilities
- None.

### Modified Capabilities
- `rtb-flow-authoring`: the design contract gains explicit-domain scale
  kinds; registration refuses the legacy `indicator` kind and refuses a
  reading declared outside its own domain.
- `rtb-flow-verification`: the semantic evaluator derives the explicit
  ceiling from the declared domain and keeps the acceptance window
  inside it; the verdict-monotonicity contract is stated in full.

## Approach

### P0-2: the symmetry argument

An acceptance example's tolerance defines the SCOPE of its claim — "on
bars where `close ~= 1.085` +/- tau, the strategy signals LONG". A bar
outside that window is not addressed by the claim at all.

Evidence must therefore be symmetric: a bar that is out of scope cannot
count as evidence AGAINST the claim any more than it can count FOR it.
Keeping the retired wide window for refutation while using the corrected
narrow one for verification would make `tau` mean two different things
depending on which way it cuts — precisely the incoherence R2-S2
exposed. The old `REFUTED` was a FALSE refutation: it refuted a design on
a bar 100 pips away from the only reading that design ever spoke about.

Safety holds independently. No verdict is ever persisted:
`verify_semantic` (`verification.py:787`) and `freeze_and_mint`
(`verification.py:917`) each re-run a fresh diagnostic backtest and
evaluate from scratch, so no recorded judgment is flipped. And every bar
that still counts under the corrected ceiling is strictly CLOSER to the
stated reading, so a `VERIFIED` reached this way rests on higher-quality
evidence, not lower.

**Considered alternative**: make `REFUTED` sticky (once refuted under any
ceiling, never verifiable). Rejected — it preserves false refutations
forever and makes the verdict a function of ceiling history rather than
of evidence, which no caller can reproduce or audit.

### P0-1: declare the DOMAIN, derive the ceiling

The predecessor change's principle is right and is kept: declare the
scale, never infer it. Its defect is that `indicator` is an
under-specified NAME attached to an over-specified CONSTANT — the
declaration says "it is an indicator", the ceiling assumes "it is on
0-100". The gap between those two is the entire finding.

So the declared thing becomes the DOMAIN, and the ceiling is derived
from it:

| Scale | Domain | Width | Ceiling (1% of width) |
|-------|--------|-------|-----------------------|
| `percent_0_100` | `[0, 100]` | 100 | **1.0** |
| `unit_interval` | `[0, 1]` | 1 | **0.01** |
| `correlation` | `[-1, 1]` | 2 | **0.02** |

`percent_0_100` reproduces today's `1.0` EXACTLY for the RSI / Stochastic
/ MFI / Williams %R family the constant was designed around, so the
intended behaviour is preserved rather than re-tuned; the other two are
DERIVED by the same formula instead of hand-picked.

The domains are owned by the codebase, not by the author. An author
selects a member; they cannot invent a wider domain to buy a wider
ceiling. That closes the circularity that sinks any scheme where the
author declares the bound directly (a ceiling the author sets is not a
ceiling).

**Window containment.** A derived ceiling alone does not close the
reported hole, because a 0-1 reading MISdeclared as `percent_0_100` would
still buy `1.0`. So the acceptance window must also lie inside the
declared domain: `tau <= min(expected - lo, hi - expected)`. The
misdeclared stochastic at `0.72` then gets `min(1.0, 0.72, 99.28) =
0.72`, and its declared `1.0` is REFUSED at registration. An honest RSI
at `70.0` gets `min(1.0, 70.0, 30.0) = 1.0` — unaffected.

This is NOT the refuted magnitude heuristic. Magnitude is never used to
GUESS which scale a reading is on; it enters only as the distance to a
boundary the author explicitly declared. The check is internal
consistency between three declared things — domain, reading, tolerance —
and it is falsifiable against the design's own bytes.

**Residual, stated plainly**: no declaration scheme can defend against a
false declaration. What this change DOES deliver: (a) an HONEST
declaration now gets the correct, narrow window for its own family (a
0-1 stochastic declared `unit_interval` gets a ceiling of `0.01`, not the
retired flat `1.0`); (b) a misdeclaration becomes a FALSE STATEMENT on
the record (auditable) rather than an ambiguity the schema invited; and
(c) the specific reported `tau = 1.0` case — 0-1 stochastic or
`[-1, 1]` correlation declared with an explicit tolerance of `1.0` — is
refused at registration.

What it does NOT deliver: immunity to a misdeclaration onto a WIDER
domain. The vacuity class survives — a 0-1 stochastic reading `e` in
`[0.5, 1.0]` misdeclared `percent_0_100` with `condition_tolerances`
`tau = e` still PASSES registration (the domain check holds since
`0 <= e <= 100`, and the ceiling is `min(1.0, e, 100 - e) == e >= tau`),
buying the window `[0, 2e]`, which covers the reading's entire true
`[0, 1]` range — a fully vacuous condition. Verified: `0.99` declared
`unit_interval` gets ceiling `0.01`; the same `0.99` misdeclared
`percent_0_100` gets `0.99` — 99x wider. (CORRECTED, fix round 1: the
prior wording overclaimed that "the exact reported cases ... are
refused" without qualifying that this only holds at the specific
declared tolerance `1.0`.)

**Considered alternative**: a free-form `condition_ranges` map letting the
author declare `(lo, hi)` per key. Rejected — it hands the ceiling back to
the author, reintroducing the circularity in a new coat; a closed
vocabulary keeps the bound with the codebase. Adding an unbounded
oscillator (CCI, MACD line) stays a deliberate project decision — a new
member with a deliberate domain — not an author's runtime choice.

**Read-back compatibility (R2-B lesson)**: `indicator` stays a legal enum
VALUE forever, so any stored `design_json` carrying it remains
constructible via `model_validate_json()`. Its refusal lives ONLY in
`validate_strategy_design_for_registration()` — the authoring boundary —
and never on read-back. At evaluation it fails closed to the strict
`price`-grade ceiling, which is never looser than today's `1.0` —
strictly stricter for every `|expected| < 500`, and equal to it (not
below it) at and above that threshold, since `0.002 * 500 == 1.0` is
exactly where the outer `_CONDITION_MAXIMUM_TOLERANCE` clamp starts
binding (verified: `expected=499.0 -> 0.998`, `expected=500.0 -> 1.0`,
`expected=60000.0 -> 1.0`). The monotonicity conclusion is UNAFFECTED —
"shrink or stay equal" is what P0-2's decided contract needs, and that
still holds; this is a wording correction, not a safety change.
(CORRECTED, fix round 1: the prior wording claimed unconditional
strictness, which is false for `|expected| >= 500`.)

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/flow/models.py` | Modified | Three explicit-domain `ConditionScale` members; `indicator` marked legacy |
| `backend/src/rtb/flow/semantics.py` | Modified | Domain table + derived ceiling + containment clamp |
| `backend/src/rtb/flow/validator.py` | Modified | Mirrored ceiling; registration refuses legacy `indicator` and out-of-domain readings |
| `backend/tests/test_flow_semantics.py` | Modified | Derived-ceiling cases; extended drift guard; P0-2 monotonicity pin |
| `backend/tests/test_flow_validator.py` | Modified | Registration refusal cases |
| `backend/tests/test_flow_models.py` | Modified | Enum-value/construction cases |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| Ceiling copies drift between `semantics.py` and `validator.py` | Low | Extend the existing numeric drift guard to every member AND to the containment term |
| A design registered with `indicator` re-verifies stricter | Low | Shrink-or-equal (never growing) — strictly shrinking for `\|expected\| < 500`, and exactly equal at and above it, where the outer `_CONDITION_MAXIMUM_TOLERANCE` clamp meets the retired `1.0`; either way `* -> REFUTED` is impossible, which is all P0-2's decided contract needs. Covered by that contract and its pinned tests. (CORRECTED, fix round 2: this cell was the last site still asserting unconditional strictness.) |
| Containment refuses an honest reading near a domain edge (RSI < 1.0) | Low | Fail-closed at REGISTRATION with an actionable message, never a silent refutation; author lowers the tolerance |
| Pinning `REFUTED -> VERIFIED` freezes the wrong answer | Low | The pin records the symmetry argument in the test itself; reversing it is a deliberate change, not an accident |

## Follow-ups (NOT in this change)

- **Evidence QUANTITY.** A stricter window shrinks how many bars count,
  so a `VERIFIED` may rest on fewer bars. This risk is PRE-EXISTING (one
  matching agreeing bar has always sufficed) and is not introduced here.
  A minimum-observed-bars gate for minting is a separate decision.
- **Unbounded oscillators.** CCI / MACD-line style readings have no
  member; they must use `zero_centered` (flat `0.1`, conservative) until
  a member with a deliberate domain is added.

## Rollback Plan

Revert the commit. The three new enum members are additive values; no
migration, no schema version bump, no stored row is written or rewritten
by this change. If any `strategy_designs.design_json` row has been
persisted carrying a NEW member value, the same one-way rule the
predecessor change documented applies (`extra="forbid"` would reject an
unrecognised value on read-back) — check with:

```sql
SELECT COUNT(*) FROM strategy_designs
WHERE design_json LIKE '%percent_0_100%'
   OR design_json LIKE '%unit_interval%'
   OR design_json LIKE '%correlation%';
```
