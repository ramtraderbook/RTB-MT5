# Proposal: Earned-Domain Ceiling + Minting Evidence Floor

## Intent

Close the three items change `rtb-flow-indicator-domain-declaration`
left open (`CLAUDE.md` § "Residual, disclosed" and § "Follow-up, not
started").

**F1 — the misdeclaration residual.** A reading MISdeclared onto a WIDER
domain still buys a window up to the distance to that domain's boundary.
A `unit_interval`-shaped reading `e` in `[0.5, 1.0]` declared
`percent_0_100` with `tau = e` passes registration (the domain check
holds, since `0 <= e <= 100`) and buys `[0, 2e]`, which covers the
reading's entire true `[0, 1]` range — the same fully vacuous condition
P0-1 reported. Measured: `0.99` declared `unit_interval` gets ceiling
`0.01`; the same `0.99` declared `percent_0_100` gets `0.99` — 99x.

The prior change recorded this as unclosable "without inferring the
reading's true family, which is the magnitude heuristic obs #3352
refuted". That framing was too pessimistic, and this proposal says why:
inference is only forbidden because it can pick WRONG and grant a window
the reading never earned. A rule that uses magnitude ONLY to REDUCE a
ceiling — never to widen one, never to choose a family — carries none of
that risk.

**F2 — evidence quantity.** `freeze_and_mint` rejects
`REFUTED`/`INCONCLUSIVE`/`NOT_APPLICABLE`, but a design whose only
positive evidence is ONE matching bar mints. One observation cannot
distinguish "the declared rule fired" from "a coincidence on one bar".
Pre-existing, not introduced by either prior change.

**F3 — unbounded oscillators.** CCI, the MACD line, ATR and volume have
no bounded domain, so no domain-derived width term exists for them and
they have no `ConditionScale` member. Today an author must work that out
themselves.

## Scope

### In Scope

**F1 — the EARNED ceiling.** The bounded-domain width term becomes the
narrowest codebase-owned domain the reading is CONSISTENT WITH, rather
than the declared one. Declared domain still supplies the containment
terms and is still the admission gate. Since the declared domain always
contains the reading (registration enforces it), the earned width is
always `<=` the declared width, so this is strictly-stricter-or-equal.

**F2 — the minting EVIDENCE FLOOR.** `freeze_and_mint` additionally
requires at least one `VERIFIED` acceptance example resting on **two or
more** matching bars. The verdict lattice and `verify_semantic`'s
advisory outcome are UNCHANGED — this is a mint-gate-only rule, exactly
as audit finding G2.3's `NOT_APPLICABLE` rejection was. Per-example
matched-bar counts are surfaced in both tools' payloads.

**F3 — guidance, not a new member.** The `ConditionScale` docstring and
the registration refusal messages state where an unbounded reading
belongs: `price` when the reading stays away from zero (proportional,
unit-invariant), `zero_centered` when it crosses zero (flat, because
proportionality is undefined at zero).

### Out of Scope
- Any NEW `ConditionScale` member (see "Approach", F3 — a fabricated
  domain for CCI would be a false declaration by the codebase itself).
- The verdict lattice, `SemanticOutcome`, and `verify_semantic`'s
  advisory outcome — untouched.
- `price` / `zero_centered` ceilings, the default branch, the near-zero
  fallback, `schema_version` — untouched.
- Any trade/order capability — the safety invariant is untouchable.

## Capabilities

### New Capabilities
- None.

### Modified Capabilities
- `rtb-flow-verification`: the explicit-tolerance width term becomes the
  narrowest domain the reading is consistent with; minting requires a
  non-singleton positive observation.
- `rtb-flow-authoring`: registration mirrors the earned width term, and
  its refusal messages route unbounded readings to the right kind.

## Approach

### F1: magnitude may only SUBTRACT

The domains are NESTED: `[0, 1]` is a subset of both `[0, 100]` and
`[-1, 1]`. So a reading of `0.72` is simultaneously consistent with
`unit_interval`, `correlation` AND `percent_0_100` — the declaration
does not discriminate, and nothing in the design does either.

The project's standing posture for a non-discriminating declaration is
already fail-closed: an UNDECLARED key gets the strictest plausible
ceiling. F1 applies that same posture one level in — **a declaration
earns no more precision budget than the narrowest domain its own reading
is consistent with**:

```python
containing = [w for (lo, hi, w) in DOMAINS if lo <= expected <= hi]
earned_width = min(containing) if containing else declared_width
ceiling = max(ABS_TOL, min(earned_width,
                           expected - declared_lo,
                           declared_hi - expected))
```

**Why this is not the refuted heuristic.** Obs #3352 refuted using
magnitude to CHOOSE a regime, because choosing wrong grants a window the
reading never earned — that is how the flat 2% factor delivered 217 pips
where 22 were intended. Here magnitude never chooses a family and never
widens anything: `earned_width <= declared_width` always, so every
outcome is `<=` the previous formula's. The declared domain remains the
admission gate and still supplies containment. The rule can only be
wrong in the SAFE direction.

**Effect** (each row becomes a test):

| Reading | Declared | Before | After | Note |
|---------|----------|--------|-------|------|
| RSI `70.0` | `percent_0_100` | 1.0 | **1.0** | unchanged — the whole practical oscillator range |
| RSI `27.0` | `percent_0_100` | 1.0 | **1.0** | unchanged |
| Stoch `0.72` | `unit_interval` | 0.01 | **0.01** | unchanged |
| Stoch `0.72` | `percent_0_100` | 0.72 | **0.01** | **F1 closed** — misdeclaration buys nothing WITHIN the domain overlap |
| Stoch `0.99` | `percent_0_100` | 0.99 | **0.01** | **F1 closed** — within the overlap |
| Corr `-0.5` | `correlation` | 0.02 | **0.02** | unchanged — only `[-1,1]` contains it |
| Corr `0.98` | `correlation` | 0.02 | **0.01** | STRICTER (disclosed cost) |
| RSI `0.5` | `percent_0_100` | 0.5 | **0.01** | STRICTER (disclosed cost) |

**Disclosed cost, stated plainly** (corrected twice under Judgment Day —
fix round 1 moved these to the inclusive boundary, fix round 2 corrected
the quantifier itself). The change touches ONE thing, the WIDTH TERM:
for a `correlation` reading in `[0.0, 1.0]` it drops from `0.02` to
`0.01`, and for a `percent_0_100` reading in `[0.0, 1.0]` from `1.0` to
`0.01`.

The FINAL ceiling changes only where that width term actually BINDS.
Where containment already bound tighter, nothing changes at all —
verified: `correlation 0.98` changes (`0.02 -> 0.01`), `correlation
0.99` does not (containment already gave `0.01`); `percent_0_100 1.0`
changes (`1.0 -> 0.01`), `percent_0_100 0.005` does not (containment
already gave `0.005`). Every affected reading gets strictly less, never
more, and every rejection is at REGISTRATION with a message naming the
earned ceiling — never a silent refutation.

The resulting ceiling is NOT always `>= 1%` of the narrowest range: where
containment binds it can be smaller (`correlation 0.995 -> 0.005`). That
was equally true before this change — containment is untouched — so it
belongs to the containment rule, not to this change's cost.

A design that genuinely needs a wider window on such a reading has no
honest way to ask for one, and that is the intended answer: nothing in
the design distinguishes it from the misdeclaration this rule exists to
close.

**Considered alternative**: narrow only when the declared domain is
strictly wider AND containment binds. Rejected — at `correlation 0.98`
containment ties the width term, so the condition does not separate the
honest case from the misdeclared one; it adds a branch without adding
discrimination.

**Residual, disclosed (fix round 1, Judgment Day FIX 4 — not a defect,
do not "fix" by inference; alongside the existing residual this change
closes above).** "Misdeclaration buys nothing" holds ONLY within the
domain overlap — it is false just outside it. A reading of `1.01`
declared `percent_0_100` with an explicit tolerance of `1.0` still PASSES
registration: `1.01`'s only containing domain is `[0,100]` itself (no
narrower domain contains a reading `> 1.0`), so the earned width falls
back to the declared domain's own width, `1.0`; containment is
`min(1.01, 98.99) = 1.01`; the ceiling is `1.0`, which is not exceeded by
the requested `1.0`, so it grants the window `[0.01, 2.01]` — wide enough
to accept essentially every unit-interval reading. What F1 DOES deliver:
WITHIN the domain overlap, a misdeclaration earns exactly what the
honest declaration would have earned. What it does NOT deliver: immunity
when the author states a reading just OUTSIDE the narrower domain,
because the stated reading is itself a declaration, and nothing checks it
against reality. Closing this further would require inferring the
reading's TRUE family from its magnitude alone — the same heuristic obs
#3352 already refuted — so it is explicitly OUT OF SCOPE for this change
and is not addressed by any code in it.

### F2: two is the only principled floor

The floor is `2`, and the argument is structural rather than
statistical: **`1` is a singleton, and `2` is the smallest number that
requires the declared behaviour to REPEAT.** Every higher value (3, 5,
10) is tuning with no principled stopping point, and this codebase has
been burned by hand-picked constants whose justification did not survive
arithmetic. This change claims only what `2` actually buys: it rules out
minting on a single coincidental bar. It does NOT claim statistical
power.

Placement mirrors G2.3 exactly: the rule lives in the MINT GATE alone,
because minting is the one place "verified" is claimed as fact rather
than reported as advisory triage. `verify_semantic` keeps reporting the
honest outcome, now with per-example match counts so the thinness is
visible during triage instead of only at the gate.

**Considered alternative**: require EVERY `VERIFIED` example to be
non-singleton. Deferred — it punishes a design that already carries
strong repeated evidence on one example just because a second example
matched once. The payload surfaces the full per-example distribution, so
tightening later is a data-informed decision rather than a guess.

### F3: no fabricated domain

CCI is unbounded; it routinely exceeds `+/-100` and has no true range. A
member declaring, say, `[-200, 200]` would be the codebase making
exactly the kind of false domain declaration F1 exists to neutralise,
and a member with a hand-picked FLAT ceiling would reintroduce the
`_INDICATOR_SCALE_CEILING` defect P0-1 just retired. So no member is
added.

The existing vocabulary already covers these readings correctly; what is
missing is that it says so nowhere. `price` is the unbounded
PROPORTIONAL kind (0.2% of the reading, unit-invariant — a CCI of `150`
gets `0.3`), and `zero_centered` is the unbounded kind that CROSSES ZERO
(flat `0.1`, because a proportional term collapses at zero). Both facts
move into the `ConditionScale` docstring and into the refusal messages.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/flow/semantics.py` | Modified | Earned width term; per-example match counts already available |
| `backend/src/rtb/flow/validator.py` | Modified | Mirrored earned width term; refusal messages route unbounded readings |
| `backend/src/rtb/flow/models.py` | Modified | `ConditionScale` docstring states where unbounded readings belong |
| `backend/src/rtb/flow/verification.py` | Modified | Minting evidence floor; match counts in both payloads |
| `backend/tests/test_flow_{semantics,validator,models,verification}.py` | Modified | Earned-ceiling table, floor cases, message cases |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| Earned width breaks an honest design | Medium | Only for positive correlations and sub-1.0 percentages; both fail closed at REGISTRATION with the earned ceiling named, never silently |
| Evidence floor blocks a previously-mintable design | Medium | Intended. Mint-gate only, lattice untouched, G2.3 precedent; rejection payload names the per-example counts so the remedy is obvious |
| Ceiling copies drift | Low | Existing drift guard extended to the earned term and the domain-membership test |
| Earned term accidentally WIDENS a ceiling | Low | Structurally impossible (`min` over a set that always includes the declared width); pinned by a sweep test asserting the new ceiling is `<=` the old for every probe |

## Follow-ups (NOT in this change)

- Requiring EVERY `VERIFIED` example to be non-singleton (see F2's
  rejected alternative) — revisit once payload data exists.
- A member for unbounded oscillators, if a real bounded family turns up
  that `price`/`zero_centered` genuinely cannot serve.

## Rollback Plan

Revert the commit. No migration, no schema version bump, no stored row
written or rewritten. The earned-width and evidence-floor rules are both
strictly-stricter admission/gate rules, so reverting can only re-widen
what was already accepted before; no stored design becomes unreadable.
