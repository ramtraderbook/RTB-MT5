# Design: round 2 — closing the defects the round-1 fixes caused

Six independent reviewers (2 blind Judgment Day judges + the 4R lens set) swept
the round-1 fix delta. Every finding below was reproduced by the parent with an
executable probe before being accepted. Two are CRITICAL and multiply corroborated.

The headline: **13 of the round-2 findings are fix-caused.** That is the same
pattern this project saw in its two prior hardening rounds (18 of 39). The fixes
are not wrong in intent; two of them are wrong in mechanism, and both mechanisms
were specified by round 1's own `design.md`. Those specifications were mine and
they were wrong. This document corrects them.

---

## R2-A (CRITICAL) — Single-character classification cannot decide "is this result discarded?"

### The defect

Round 1 replaced two checks with one shared predicate,
`_call_is_in_statement_position`, which classifies a call by its **nearest
preceding non-whitespace character**. Five distinct shapes break it. All five
were reproduced against `good.mq5`:

| Shape | Preceding char | Classified | Truth | Consequence |
|---|---|---|---|---|
| `case 1: CopyBuffer(...);` | `:` | consumed | **discarded** | evades A2 — and the OLD anchored pattern caught this |
| `switch(0){default: Context_IsNewBar(g);}` | `:` | consumed | **discarded** | evades A1 |
| `if(false) !Context_IsNewBar(g);` | `!` | consumed | **discarded** | evades A1 with one character |
| `d = true, Context_IsNewBar(g);` | `,` | consumed | **discarded** | evades A1 (comma operator) |
| `z = 1, CopyBuffer(...);` | `,` | consumed | **discarded** | evades A2 (comma operator) |
| `return Context_IsNewBar(g);` | `n` | discarded | **consumed** | FALSE POSITIVE on correct code |
| `int n = (int)CopyBuffer(...);` | `)` | discarded | **consumed** | FALSE POSITIVE on a cast |

The `case`-label row is a **strict regression**: round 1's own comment quotes the
superseded anchored pattern, which matched a line-start bare call inside a case
body and failed it. The rewrite lost that. We shipped a check weaker than the one
we replaced, in the exact scenario the check exists for.

### Root cause

One character carries no syntactic context. `:` serves both the ternary
(consuming) and the case label (discarding). `,` serves both an argument
separator (consuming) and the comma operator (discarding). `!`/`-`/`+` prefix an
expression that may itself be discarded. `)` closes both an `if(...)` condition
and a cast. A keyword like `return` has no punctuation at all.

### Decision — classify the STATEMENT, not the character

Invert the analysis. Instead of asking "what precedes this call", ask **"is this
call the outermost expression of a statement whose value is discarded?"**

The codebase already has the right primitive:
`_telemetry_forgery_statement_spans(code_view)` splits `code_view` into
`[start, end)` spans at every genuine top-level `;`. Build on it rather than
inventing a second notion of "statement".

Algorithm for a call at offset `call_start`:

1. Locate the statement span containing `call_start`. Extend the span's start
   past a leading `{`, `}`, or a `case <expr>:` / `default:` label — those are
   statement boundaries the `;` split does not produce.
2. Take the span text before the call. Strip, from the right: whitespace,
   comments, unary prefix operators (`!`, `-`, `+`, `~`), and complete cast
   prefixes (`(` type-name `)`).
3. Then classify what remains immediately before the call:
   - **Empty** -> the call is the whole statement -> **discarded**.
   - Ends with a top-level `,` whose left operand is a complete expression ->
     comma operator -> **discarded** (recurse: the tail of a comma statement is
     still the statement's discarded value).
   - Ends with the keyword `return` (word-boundary matched) -> **consumed**.
   - Ends with `=`, or with an unclosed `(`/`[` (argument list, index, or an
     enclosing condition), or with a binary operator -> **consumed**.
   - Anything else unrecognised -> **discarded** (fail closed: a FAIL finding on
     an unrecognised shape is safe; silently passing one is what got us here).

Note the direction of the fail-closed default flips versus round 1. Round 1
defaulted unrecognised shapes to *statement position*, which is also "fail
closed" for A2 but produced the `return` false positive. Under the new algorithm
`return` is recognised explicitly, so the unrecognised bucket is genuinely rare.

### Required: direct unit tests

`_call_is_in_statement_position` is load-bearing for TWO FAIL-severity checks and
currently has **zero direct unit tests** — it is exercised only indirectly. Every
row of the table above, plus every classification branch, gets a direct test.
That omission is why round 1 shipped with five broken shapes.

---

## R2-B (CRITICAL) — New admission rules run on read-back and permanently brick stored designs

### The defect

Round 1 implemented four new rules as **pydantic model validators**: B1 (tolerance
ceiling), B4 (bool in `conditions`), B5 (contradictory expectations), plus B3 in
the validator layer. Pydantic validators run on EVERY construction — including
`StrategyDesign.model_validate_json(record.design_json)`, which
`_load_design` calls at `verification.py:165` and `:780` for every
`verify_compile`/`verify_static`/`verify_smoke`/`verify_semantic`/`freeze_and_mint`.

Reproduced: a design with `conditions={"close": 1.085}` and
`condition_tolerances={"close": 0.5}` — **legal under the previous contract**
(0.5 <= the old flat 1.0 ceiling) — now raises `ValidationError` on read-back.

Because migration 016 made `strategy_designs.design_json` **write-once**, the row
cannot be repaired in place. The design becomes permanently unloadable by every
tool. The only recovery is re-registration under a new `design_id`.

B3 reaches the same dead end by a different route: `minting.py:252` re-runs
`validate_strategy_design` defensively at mint time, so a stored `fixed_cash_risk`
design with no bounds survives compile, static and smoke, then fails at the very
END of `freeze_and_mint` — after a full diagnostic backtest has been spent.

Round 1's `design.md` § "Migration impact" asserts: *"this gate is at construction
and at match time, not at read time."* That is factually wrong. Read-back IS
construction. The claim was mine and it was not checked against the code.

### Decision — separate ADMISSION policy from STRUCTURAL policy

`models.py`'s own docstring already states the principle round 1 violated: *"This
module is SHAPE/TYPE validation only; the SEMANTIC policy layer is
`rtb.flow.validator.validate_strategy_design()`."* A tolerance ceiling, a risk-
envelope requirement, and a contradictory-expectation rule are all **semantic
policy**, not shape. They were put in the wrong layer.

Two functions, explicitly named, no boolean mode flag:

- `validate_strategy_design(design)` — unchanged structural policy. Still called
  defensively by `minting.py`. Never gains a rule that a previously-legal stored
  design could fail.
- `validate_strategy_design_for_registration(design)` — calls the above, then
  applies the four NEW admission rules (B1 ceiling, B3 envelope, B4 bool, B5
  contradiction). Called ONLY from the authoring/registration boundary.

  **AMENDMENT (round 3, design-round3.md § R3-6, item 1):** only THREE of the
  four rules named above actually moved here — B1, B3, and B5. B4 (bool
  rejected in `AcceptanceExample.conditions`) was DELIBERATELY KEPT in
  `models.py` instead: see `models.py`'s own `_conditions_values_not_bool`
  docstring for why B4 does not share B1/B3/B5's read-back-bricking failure
  mode and cannot be relocated to a post-construction check without silently
  disabling it (a `mode="before"` field validator is the only place a raw
  JSON `True`/`False` is still distinguishable from `1.0`/`0.0` — pydantic's
  own coercion has already collapsed it by the time any later check could
  see it). This paragraph is left uncorrected in place, rather than rewritten
  to say "three", so a future round following THIS document literally does
  not conclude B4 was silently disabled by round 2 and "finish the move" —
  it was not moved, on purpose, and the reason is above.

Move B1's ceiling check, B4 and B5 out of `models.py`'s validators into that new
function. `models.py` keeps only shape (`conditions` non-empty, tolerance keys
subset of condition keys, tolerance strictly positive and finite, the `end`
reserved-key rule) — all rules a previously-legal design already satisfies.

### Why grandfathered stored designs stay safe

Nothing is weakened for them at the point that matters:

- **B1**: `semantics._condition_matches()` clamps to the proportional ceiling
  independently, at match time. A grandfathered design carrying a 0.5 tolerance
  simply does not get it — it gets the ceiling. The dishonest-verdict hole is
  closed by the clamp, not by the admission rule. The admission rule exists to
  fail fast at authoring, which is exactly where it now runs.
- **B3**: the traceability row already reports `NOT_CHECKED` honestly for a design
  with no declared envelope. Nothing claims verification that did not happen.
- **B4/B5**: a grandfathered design with a coerced bool or contradictory
  expectations still evaluates deterministically; B5's shape can only ever reach
  REFUTED or NOT_OBSERVED, never a false VERIFIED.

Round 1's "Migration impact" paragraph is REPLACED by this section, not amended —
it was wrong, not incomplete.

---

## R2-C (WARNING) — Proportionality is undefined at zero, and round 1 forced near-exact matching there

Reproduced: `conditions={"macd_diff": 0.0}` with `condition_tolerances={"macd_diff": 0.05}`
— legal before — is now rejected, and `_condition_matches(0.01, 0.0, explicit_tolerance=0.05)`
returns False. The ceiling `MAX_REL * |expected|` collapses to the 1e-6 floor.

A zero-centred indicator (MACD histogram, momentum, any difference series) carries
**no scale information in its expected value**, so a proportional ceiling is not
merely tight there — it is undefined. Forcing 1e-6 makes such an example
unsatisfiable against any real backtest.

### Decision — a near-zero fallback ceiling, bounded and explicit

```
ZERO_SCALE_THRESHOLD = 1e-3
ZERO_SCALE_CEILING   = 0.1

explicit_ceiling(expected) =
    ZERO_SCALE_CEILING                                   if |expected| < ZERO_SCALE_THRESHOLD
    clamp(MAX_REL*|expected|, ABS_FLOOR, MAX_ABS)        otherwise
```

At 1.085 the ceiling stays 0.0217 — the FX case is untouched, so R2-C does not
reopen B1. Only genuinely near-zero readings get the fixed 0.1 fallback, which is
bounded and an order of magnitude under the old flat 1.0. The discontinuity at the
threshold is real and is documented rather than smoothed: below it, proportionality
has nothing to be proportional to.

---

## R2-D (WARNING) — Windows junctions defeat the D2 containment fix

Verified on this machine (Windows Server 2022, CPython 3.14):

```
is_symlink(junction)      -> False    # the new D2 check is blind
os.path.islink(junction)  -> False    # the pre-existing leaf checks are blind
os.path.isjunction(junction) -> True  # the correct API exists and is unused
reads through the junction -> succeeds
```

A junction redirects a directory exactly like a symlink and, unlike a symlink,
requires **no privilege** to create on Windows — the project's actual deployment
platform. D2 closed the symlink door and left the junction window open.

Second defect in the same helper: `authoring._check_no_symlink_ancestor` tests
`current.exists()` BEFORE `islink()`, and `exists()` follows the link — so a
**dangling** symlink ancestor short-circuits and passes.

### Decision

Extend the ancestor walk and every leaf check to refuse a junction as well as a
symlink, via `os.path.isjunction` (available on the pinned 3.14; guard with
`getattr` for portability). Reorder the walk so the link test precedes the
existence test. Add a junction-specific test, skip-guarded only where `mklink /J`
is genuinely unavailable — NOT skipped on Windows, since Windows is where this
matters.

---

## R2-E (WARNING) — B2's tightening leaked into the risk-sizing check

`_check_risk_sizing` reuses `_condition_matches()` for its `fixed_lot` comparison,
so tightening the condition default 0.005 -> 0.001 silently tightened lot
comparison 5x. Reproduced: `lot=0.2995` against a declared `fixed_lot=0.30` — a
0.167% deviation of exactly the kind broker volume-step normalisation produces —
now REFUTES the whole design. Window went 0.0015 -> 0.0003.

Round 1's design scoped B1+B2 explicitly to acceptance-example condition matching
and never considered this caller.

### Decision

Give the risk check its own constant, `_LOT_RELATIVE_TOLERANCE = 0.005`,
preserving the pre-round-1 behaviour, and have `_check_risk_sizing` pass it
explicitly. Pin the boundary with a test — round 1 had none, which is why the
leak shipped.

---

## R2-F — Corrections to prose that claims protections which do not exist

This codebase treats a comment asserting a guard that is absent as a defect, not
a nit; migration 018 exists because of exactly that. Round 1 introduced four:

1. `models.py:107` claims BOTH `test_flow_models.py` and `test_flow_semantics.py`
   assert the cross-module constant drift guard. Verified: `test_flow_models.py`
   never imports `rtb.flow.semantics` and contains no such assertion. Fix: add the
   assertion there, or correct the comment. Prefer ADDING it — two modules
   mirroring constants deserve the guard named on both sides.
2. `test_flow_semantics.py:583,591` still say "0.5% default" in present tense; the
   shipped default is 0.1%.
3. `test_flow_semantics.py:611` — `test_explicit_condition_tolerance_overrides_the_
   default_to_require_tighter_precision` is now **vacuous**. Verified: the default
   window for `rsi=70.0` is 0.07 and the test vector's gap is 0.1, so the record is
   `NOT_OBSERVED` with or without the explicit tolerance. The test passes while
   demonstrating nothing. Re-pick a vector inside the default window and outside
   the explicit one, and assert both directions.
4. `design-slice3.md`'s amendment block quotes only the "never LOOSEN" clause,
   leaving four passages asserting the superseded model as current: the `0.005`
   code snippet at :442, present-tense "0.5% default" at :463-466/:505/:507, "the
   explicit branch is bound by `_CONDITION_MAXIMUM_TOLERANCE` (1.0)" at :488-489,
   and "the ceiling is not optional... can only ever make matching STRICTER" at
   :496/:512-513. The Open Questions bullet at :879-880 still says "1%" — a third,
   older value. Amend all of them under the same block.

## R2-G (SUGGESTION) — Residual completeness

- Add `HistoryDealSelect` and `HistoryOrderSelect` to the A3 deny set (both are
  real MQL5 natives; `\bHistorySelect\b` matches neither).
- `design.md`'s § A1 "Residual" names only the constant-false-guard shape. After
  R2-A it must also name what the statement-level analysis still cannot see:
  a consuming call inside provably-dead code, and a consumed-but-unread
  assignment (`bool b = Context_IsNewBar(g);` with `b` never read). State them;
  do not let the next round discover an incomplete residual statement.
- `design.md`:176 names `_condition_tolerances_within_scale_ceiling`; the
  implemented method is `_check_condition_tolerances_within_scale_ceiling`.
