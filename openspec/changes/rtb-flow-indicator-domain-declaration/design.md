# Design: Indicator Domain Declaration + Verdict-Monotonicity Decision

Resolves the two ESCALATED P0 questions from change
`rtb-flow-condition-scale-declaration`. Decision order matters: **Decision
1 (P0-2) is settled first**, because it states whether a corrected,
stricter window may legitimately move a verdict in the permissive
direction. Decision 2 (P0-1) shrinks a window again and depends on that
answer.

---

## Decision 1 (P0-2): `REFUTED -> VERIFIED` is INTENDED, and is pinned

**Decided: not a defect.** It is the honest consequence of an honest
ceiling, and it is pinned as behaviour.

### Rationale

1. **Tolerance defines the SCOPE of the claim.** An acceptance example
   states "on bars where `close ~= 1.085` +/- tau, the strategy signals
   LONG". A bar outside the window is not addressed by that claim.
2. **Evidence must be symmetric.** An out-of-scope bar cannot be evidence
   AGAINST a claim any more than it can be evidence FOR it. Using the
   retired wide window to refute while using the corrected narrow one to
   verify would make `tau` mean two different things depending on which
   way it cuts — the exact incoherence R2-S2 exposed.
3. **The old verdict was a FALSE refutation.** It refuted a design on a
   bar 100 pips from the only reading the design ever spoke about.
4. **No verdict is persisted.** `verify_semantic`
   (`verification.py:787`) and `freeze_and_mint` (`verification.py:917`)
   each re-run a fresh diagnostic backtest and call
   `evaluate_semantics()` from scratch. There is no stored verdict to
   flip and no history to contradict — the verdict is a pure function of
   (design, observed records).
5. **Evidence QUALITY rises.** Every bar that still counts is strictly
   closer to the stated reading.

### Rejected alternative

**Sticky `REFUTED`** (once refuted under any ceiling, never verifiable).
Rejected: it preserves false refutations permanently and makes the
verdict a function of ceiling HISTORY rather than of evidence — not
reproducible and not auditable by any caller.

### The contract, stated in full

For a monotonically stricter clamp (a change that can only shrink the
matching-bar set):

| Transition | Reachable? | Why |
|------------|-----------|-----|
| `* -> REFUTED` | **NO** | `REFUTED` needs a matching CONTRADICTING bar; a subset cannot contain a bar the superset lacked. **This is the safety-relevant half.** |
| `VERIFIED -> NOT_OBSERVED` | yes | The only agreeing bar drops out |
| `REFUTED -> NOT_OBSERVED` | yes | The only contradicting bar drops out |
| `REFUTED -> VERIFIED` | **yes — INTENDED** | Multi-bar: the contradicting bar drops out, an agreeing one survives |
| `VERIFIED -> REFUTED` | **NO** | Special case of `* -> REFUTED` |

### Implementation

Test-only. `TestNoNewRefutedMonotonicity`
(`backend/tests/test_flow_semantics.py` -- line-free reference; the class
moves as the file grows) has its docstring rewritten from "OPEN question
escalated to the maintainer" to the decided contract above, and gains the
previously-unpinned two-bar counterexample as an
executable pin. Production code is untouched by this decision.

---

## Decision 2 (P0-1): declare the DOMAIN, derive the ceiling

**Decided:** the flat `_INDICATOR_SCALE_CEILING = 1.0` is retired.
`indicator` is replaced by explicit-domain members whose ceiling is
DERIVED from a domain the codebase owns, plus a containment rule.

### 2.1 The domain table (codebase-owned, not author-declared)

```python
_BOUNDED_DOMAIN_CEILING_FRACTION = 0.01   # 1% of the declared domain's WIDTH

_CONDITION_SCALE_DOMAINS: Mapping[ConditionScale, tuple[float, float]] = {
    ConditionScale.PERCENT_0_100: (0.0, 100.0),
    ConditionScale.UNIT_INTERVAL: (0.0, 1.0),
    ConditionScale.CORRELATION:   (-1.0, 1.0),
}
```

Derived ceilings — hand-verified, and re-derived by an executable test
rather than re-typed as literals:

| Member | Domain | Width | `0.01 * width` |
|--------|--------|-------|----------------|
| `percent_0_100` | `[0, 100]` | 100.0 | **1.0** |
| `unit_interval` | `[0, 1]` | 1.0 | **0.01** |
| `correlation` | `[-1, 1]` | 2.0 | **0.02** |

`percent_0_100` reproduces the retired `1.0` EXACTLY for the family the
constant was designed around (RSI / Stochastic / MFI / Williams %R), so
this is a re-derivation of the intended behaviour, not a re-tuning of it.

**Why the author cannot widen it**: the author picks a MEMBER; the
domain belongs to the codebase. A scheme where the author declares
`(lo, hi)` directly was rejected in the proposal — a ceiling the author
sets is not a ceiling.

### 2.2 The ceiling formula

```python
lo, hi = _CONDITION_SCALE_DOMAINS[scale]
ceiling = min(
    _BOUNDED_DOMAIN_CEILING_FRACTION * (hi - lo),   # derived width term
    expected - lo,                                   # containment, low side
    hi - expected,                                   # containment, high side
)
return max(_CONDITION_ABSOLUTE_TOLERANCE, ceiling)
```

The containment terms require the two-sided acceptance window
`[expected - tau, expected + tau]` to lie inside the declared domain.

Worked cases (each becomes a test):

| Reading | Declared | Width term | Containment | Ceiling | Note |
|---------|----------|-----------|-------------|---------|------|
| RSI `70.0` | `percent_0_100` | 1.0 | `min(70.0, 30.0)` | **1.0** | honest, unaffected |
| RSI `27.0` | `percent_0_100` | 1.0 | `min(27.0, 73.0)` | **1.0** | honest, unaffected |
| Stoch `0.72` | `unit_interval` | 0.01 | `min(0.72, 0.28)` | **0.01** | honest, correct window |
| Stoch `0.72` | `percent_0_100` | 1.0 | `min(0.72, 99.28)` | **0.72** | MISdeclared — a declared `1.0` is REFUSED |
| Corr `0.98` | `correlation` | 0.02 | `min(1.98, 0.02)` | **0.02** | honest, at the edge |
| RSI `0.5` | `percent_0_100` | 1.0 | `min(0.5, 99.5)` | **0.5** | near-edge; a declared `1.0` is refused, fail-closed |

**Why containment is not the refuted magnitude heuristic**: magnitude is
never used to GUESS which scale a reading is on. It enters only as the
distance to a boundary the author EXPLICITLY declared. The rule is
internal consistency among three declared things — domain, reading,
tolerance — and it is falsifiable against the design's own bytes.

### 2.3 `indicator` becomes LEGACY

Three layers, deliberately different — this follows the R2-B lesson
verbatim (rules that would brick a stored design on read-back live at the
authoring boundary, never in the shape layer):

| Layer | Behaviour | Why |
|-------|-----------|-----|
| `models.py` (construction) | **Still legal.** `INDICATOR` stays an enum value forever | Any stored `design_json` carrying `"indicator"` must remain constructible via `model_validate_json()` — `extra="forbid"` + write-once `design_json` (migration 016) means removal would permanently brick that row with no repair path |
| `validator.py` (registration) | **REFUSED**, naming the three replacements | Admission-only; the ambiguous name is the defect, so authoring must state a domain |
| `semantics.py` (evaluation) | **Fail closed** to the strict `price`-grade ceiling — the same branch `scale is None` already takes | Never looser than the retired `1.0` — strictly stricter for `\|expected\| < 500`, equal to it at and above that threshold (`_CONDITION_MAXIMUM_TOLERANCE / _PRICE_SCALE_MAX_RELATIVE_TOLERANCE == 500`); it can only shrink or hold a match set, never grow it — safe under Decision 1's contract (CORRECTED, fix round 1: the prior wording claimed unconditional strictness) |

### 2.4 Registration checks added

In `validate_strategy_design_for_registration()` only:

1. `ConditionScale.INDICATOR` declared for any key -> reject, message
   names `percent_0_100` / `unit_interval` / `correlation`.
2. A declared bounded-domain key whose `conditions[key]` falls OUTSIDE
   its own declared domain -> reject (better than the silent `1e-6`
   collapse the formula would otherwise produce).
3. Existing rule kept: an explicit tolerance exceeding the ceiling ->
   reject; the message now reports which term bound it (width vs
   containment) so the remedy is unambiguous.

### 2.5 Mirroring and drift

`validator.py` mirrors `semantics.py` EXACTLY, as today. The existing
drift guard
(`test_flow_semantics.py::TestValidatorSemanticsConditionToleranceConstantsStayInSync`)
is extended to cover the domain table, the fraction constant, AND the
containment term, so a partial edit to one sibling fails.

### 2.6 What is NOT changed

- `price` (0.2% relative) and `zero_centered` (flat `0.1`) ceilings.
- The DEFAULT (non-explicit) tolerance branch.
- `_CONDITION_MAXIMUM_TOLERANCE`, the R2-C near-zero fallback, and the
  `scale is None` undeclared branch.
- `schema_version` — stays `Literal[1, 2]`. The new members are additive
  VALUES of the already-v2-gated `condition_scales` field, not a new
  field, so the existing "v2 required when scales are declared" rule
  covers them unchanged.
