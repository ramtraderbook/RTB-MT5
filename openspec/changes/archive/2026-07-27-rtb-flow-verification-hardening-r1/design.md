# Design: RTB-Flow verification-pipeline hardening (cross-agent round 1)

Only the five findings that carry a genuine contract decision are designed here
(A1, A2, B1, B2, B3). The other nine are mechanical and specified directly in
`tasks.md`.

---

## A1 — The new-bar gate must GOVERN execution, not merely appear

### The defect

`_check_newbar_gate` fires `NEWBAR_GATE_MISSING` only when
`_NEWBAR_GATE_PATTERN` (`\bContext_IsNewBar\s*\(`) finds nothing. Probe-confirmed
evasion: replacing the canonical

```mql5
if(!Context_IsNewBar(g_ctx))
   return;
```

with the dead statement `if(false) Context_IsNewBar(g_ctx);` passes the check
with zero findings. The design contract for `evaluate_on == closed_bar` is that
the strategy evaluates once per closed bar; a dead call satisfies the letter of
the check and none of its meaning.

### Decision — require the gate's RESULT to be CONSUMED

`Context_IsNewBar()` returns `bool`. A call whose return value is discarded
cannot gate anything, in any control-flow shape. So the check becomes two rules
rather than one:

1. **Presence (unchanged).** No `Context_IsNewBar(` occurrence at all ->
   `NEWBAR_GATE_MISSING` (FAIL). Only evaluated when
   `design.execution.evaluate_on == closed_bar`, as today.
2. **Consumption (new).** At least ONE occurrence must appear in value position
   — its result feeding a condition, a negation, an assignment, or a return. If
   every occurrence is in statement position, emit `NEWBAR_GATE_MISSING` with a
   message naming the dead-call reason.

Value position is determined by the nearest preceding non-whitespace character
of the call (over `code_view`, so comments and strings are already neutralised):

**SUPERSEDED (round 2, CRITICAL, design-round2.md § R2-A; documentation drift
corrected round 3, design-round3.md § R3-6, item 2) — the single-preceding-
character mechanism described by the table below was replaced ENTIRELY by
`_call_is_in_statement_position`'s STATEMENT-level classification. Five
distinct shapes broke the character-only view (a `case`/`default` label's own
`:`, a `!`/`,` prefix, a `return`'s alphanumeric tail, a cast's closing `)`) —
see design-round2.md § R2-A for the full reproduction and the replacement
algorithm. The table is kept below for historical context only; it does not
describe the shipped mechanism.**

| Preceding char | Position | Verdict |
|---|---|---|
| `(` `!` `=` `&` `|` `<` `>` `,` `?` `:` `+` `-` | value | consumed |
| `;` `{` `}` `)` or start-of-view | statement | dead |

`)` reads as statement position deliberately: that is exactly the
`if(cond) Context_IsNewBar(...);` body shape the evasion uses.

This same predicate is needed by A2, so it is implemented ONCE as a shared
helper, `_call_is_in_statement_position(code_view, call_start)`, and used by both
checks. One definition of "the result is thrown away", not two that can drift.

### Residual, stated rather than hidden

A constant-false guard around a CONSUMING call —
`if(false) { if(!Context_IsNewBar(g)) return; }` — still satisfies rule 2. Full
reachability analysis is a compiler's job, not a regex validator's. This design
does NOT claim to close it. Two things bound the residual: the semantic layer's
own `_check_anti_lookahead` independently refutes a design whose SIGNAL_EVAL
records carry `shift < 1`, and a literal `if(false)`/`if(0)` guard is itself
worth flagging. Adding a constant-false-guard check is deliberately deferred to
a follow-up rather than bundled here, because it needs its own false-positive
analysis against legitimate generated code and would widen this change's blast
radius for a strictly smaller residual than the one rule 2 closes.

**Residual, extended (round 2, SUGGESTION, design-round2.md § R2-G) — R2-A's
statement-level rewrite closes every shape this document originally analysed,
but names only the constant-false-guard case above. It does NOT, and cannot,
see two further shapes, stated here rather than left for a later round to
discover an incomplete residual list:**

1. **A consuming call inside provably-dead code** — the SAME constant-false
   residual above, generalised: `_call_is_in_statement_position()` reasons
   about a single statement's own local syntax (is the call's result
   discarded THERE), never about whether that statement is REACHABLE at all.
   `if(false) { bool fresh = Context_IsNewBar(g); }` classifies the call as
   CONSUMED (an assignment) — correctly, by this design's own local rule —
   even though the assignment itself never executes. Reachability analysis
   remains a compiler's job; the same two bounds above (`_check_anti_
   lookahead`, flagging a literal constant-false guard) apply identically.
2. **A consumed-but-unread assignment** — `bool b = Context_IsNewBar(g_ctx);`
   with `b` never subsequently read anywhere. This is CONSUMED by R2-A's own
   definition (the call's result is assigned, not discarded as a bare
   expression-statement), and correctly so: "is the result consumed" and "is
   the consumed value ever USED again" are two different questions, and this
   design only ever answered the first one. A dead-store/unused-variable
   analysis is a distinct class of check (data-flow across the REST of the
   function body, not a single statement's local syntax) and is out of scope
   here for the same reason full reachability analysis is.

**Residual, extended again (round 3, design-round3.md § R3-RESIDUALS,
item 10 of design-round3.md § R3-6) — round 3 closed the strict regression
and every false positive R2-A's own rewrite left open (R3-1 through R3-5),
but `_call_is_in_statement_position()` still answers exactly ONE question —
"is this call the outermost expression of a statement whose value is
discarded" — SYNTACTICALLY, per statement, never via reachability or
data-flow analysis. Three further shapes therefore evade it, every one of
which ALSO evaded `main`:**

3. **Redundant parentheses around a discarded call** — `(CopyBuffer(...));`.
   Depth tracking sees an unclosed `(` at the point the call is reached and
   reads it as an enclosing (consuming) expression, when the parenthesised
   group is in fact the WHOLE, still-discarded statement.
4. **A `for` INIT-clause call** — `for(CopyBuffer(...); i<n; i++)`. C-family
   semantics discard the init clause's own value, but syntactically it sits
   inside the SAME `for(` parentheses as an argument list or a condition —
   indistinguishable from those consuming shapes without knowing which
   CLAUSE of the header it is in. R3-4 closes the CONDITION and INCREMENT
   clauses (both were previously false positives); the INIT clause was
   never a false positive to begin with (both round 1's line-anchored
   pattern and `main`'s own predecessor missed it too), so leaving it open
   is not a regression against anything this program has ever shipped.
5. **An operator-statement discard** — `0 < CopyBuffer(...);`,
   `cond ? CALL() : 0;`. The tail ends in a consuming operator character, so
   the call reads as an operand of a larger expression — which it is; that
   the WHOLE expression is then discarded as a bare statement is a fact
   about the statement's own outer shape that the tail-character test does
   not reach (the same class of gap R3-3 closed for `+`/`-` specifically,
   generalised to every other binary/comparison/ternary operator).

**The standing decision (design-round3.md § R3-RESIDUALS).** Closing shapes
3-5 needs a real expression parser, not another special case bolted onto a
character/tail-based predicate that has already failed twice from exactly
that pattern of accretion (18 of 39 defects in the first two hardening
rounds, 13 of the round-2 findings fix-caused). That is a materially larger
change than anything in this program, would need its own design round, and
would trade a bounded, DOCUMENTED residual for a new and much larger surface
of its own. The residual is accepted as a deliberate, standing decision, not
an oversight. A sixth residual — a clamped explicit `condition_tolerances`
value not being surfaced in any result payload — belongs to B1, not to this
predicate; it is recorded in this document's own "B1 + B2" section under
design-round3.md § R3-7 rather than here.

---

## A2 — `COPYBUFFER_UNCHECKED` must not depend on line layout

### The defect

`_COPYBUFFER_STATEMENT_PATTERN` is anchored `^[ \t]*CopyBuffer...`, so the check
only sees a bare call when `CopyBuffer` is the first token on its physical line.
Two probe-confirmed evasions:

```mql5
int z = 0; CopyBuffer(h, 0, 0, 3, buf);   // prior statement, same line
if(true) CopyBuffer(h, 0, 0, 3, buf);     // wrapper
```

The anchor is not an accident — it is what keeps the CHECKED form
`if(CopyBuffer(...) < 3)` from false-positiving. The anchor is the wrong
mechanism for the right intent.

### Decision — replace the line anchor with the shared position predicate

Find every `\bCopyBuffer\s*\(` occurrence and classify it with the SAME
`_call_is_in_statement_position()` helper A1 introduces. Statement position means
the return value is discarded, which is precisely the defect
`COPYBUFFER_UNCHECKED` names. Line layout stops mattering entirely.

Verification of intent preservation, both directions:

**SUPERSEDED (round 2, CRITICAL, design-round2.md § R2-A; documentation drift
corrected round 3, design-round3.md § R3-6, item 2) — as with A1 above, "the
call is preceded by character X" is not how this predicate has decided
anything since round 2: it classifies the ENCLOSING STATEMENT, not the one
character before the call. The ROW OUTCOMES below are still accurate (each
one is proven, in the shipped mechanism's own terms, by `staticcheck.py`'s
A2 comment block and by `test_flow_staticcheck_evasion.py`'s
`TestA2CopybufferMustNotDependOnLineLayout`); only the "Preceding char"
column's framing is superseded.**

| Source | Preceding char | Result |
|---|---|---|
| `if(CopyBuffer(...) < 3)` | `(` | consumed — no finding (unchanged) |
| `CopyBuffer(...);` at line start | `;`/`{` | FAIL (unchanged) |
| `int z=0; CopyBuffer(...);` | `;` | FAIL (**newly caught**) |
| `if(true) CopyBuffer(...);` | `)` | FAIL (**newly caught**) |
| `const int n = CopyBuffer(...);` | `=` | consumed — no finding |

The `(?s:.*?)` multi-line argument tolerance that finding G4.4 added is no longer
needed: the new predicate looks BACKWARD from the call, so a call whose arguments
wrap onto further lines is classified identically. That regression risk is
covered by an explicit test.

---

## B1 + B2 — Condition tolerance must be proportional to scale, and explicit tolerance may only TIGHTEN

### The defect

Two halves of one modelling error.

**B1.** `_CONDITION_MAXIMUM_TOLERANCE = 1.0` is a FLAT absolute ceiling, so an
explicit `condition_tolerances` value is bounded by a constant that has no
relationship to the reading it bounds. Reproduced: `conditions={"close": 1.085}`
with `condition_tolerances={"close": 1.0}` matches any reading in
`[0.085, 2.085]`, where the default branch would have granted `0.005425`. This
contradicts `design-slice3.md` verbatim: *"it may never LOOSEN it beyond what
the default would have granted for the same reading."* The sharpest exploit is
multi-condition: loosen the price key, leave the oscillator key at default, and
the example reports VERIFIED for a price never observed while the oscillator
keeps the match set small and direction-consistent.

**B2.** The DEFAULT relative tolerance, 0.5%, is itself too loose at price
scale: 0.5% of 1.085 is 0.005425, so a claim of `1.085` matches an actual of
`1.090` — a 50-pip miss reads as a match with no explicit tolerance involved at
all.

### Decision — one proportional model, three constants

A single relative constant cannot serve both an FX price and a bounded
oscillator; that is the root cause, and prior rounds kept re-tuning the constant
instead of changing the shape. The shape changes here:

```
ABS_FLOOR      = 1e-6      # unchanged: never a zero-width comparison
DEFAULT_REL    = 0.001     # 0.1%  (was 0.005 / 0.5%)  -- B2
MAX_REL        = 0.02      # 2%    -- the proportional ceiling for explicit  -- B1
MAX_ABS        = 1.0       # unchanged backstop for large-magnitude readings

default_tolerance(expected)  = clamp(DEFAULT_REL * |expected|, ABS_FLOOR, MAX_ABS)
explicit_ceiling(expected)   = clamp(MAX_REL     * |expected|, ABS_FLOOR, MAX_ABS)
effective(expected, explicit) = clamp(explicit, ABS_FLOOR, explicit_ceiling(expected))
```

What this produces:

| Reading | default | explicit ceiling | old explicit ceiling |
|---|---|---|---|
| EURUSD 1.085 | 0.001085 (~11 pips) | 0.0217 (~22 pips) | **1.0 (~10 000 pips)** |
| RSI 27 | 0.027 | 0.54 | 1.0 |
| RSI 70 | 0.07 | 1.4 -> clamped 1.0 | 1.0 |
| BTCUSD 60000 | 1.0 (MAX_ABS) | 1.0 (MAX_ABS) | 1.0 |

The B1 exploit dies: at FX scale the widest window a design can hand itself is
~22 pips instead of a full big-figure-and-a-half. B2 dies with it: the default
tightens by 5x, so a 50-pip miss no longer matches by default.

**Why explicit is allowed to exceed the default at all.** `condition_tolerances`
exists because the magnitude heuristic cannot distinguish an FX price from an
oscillator reading — a design that legitimately needs about one RSI unit must be
able to say so. Forbidding any loosening would make the field useless for its
one purpose and push designs back onto a default that is wrong for their scale.
The guarantee that actually matters is not "explicit never loosens" but
"explicit is bounded PROPORTIONALLY, so no magnitude gets an absurd window".
`design-slice3.md`'s wording is therefore amended by this change rather than
merely satisfied — see the "contract amendment" note in `tasks.md`.

### Where it is enforced — both layers, independently

- `models.py` (`_condition_tolerances_within_scale_ceiling`, replacing the flat
  `_MAX_CONDITION_TOLERANCE` check) rejects an out-of-scale value at
  CONSTRUCTION time. It can do this because `conditions[key]` — the expected
  reading — lives on the same model, so the ceiling is computable there. The
  existing cross-field validator already guarantees every tolerance key is also
  a conditions key.
- `semantics._condition_matches()` clamps to the SAME ceiling independently,
  because it is a pure function any caller may feed a value that bypassed the
  shape gate. Unchanged discipline, new formula.

Both copies of the constants stay local per the module-local-constant convention
this codebase already documents (`models.py` must never import from
`semantics.py`; that would be circular). Drift is caught by a test asserting the
two modules' numeric values are identical, mirroring the existing `end`-sentinel
drift test.

**AMENDMENT (round 2, CRITICAL, design-round2.md § R2-B) — this section's
enforcement LOCATION is superseded; its NAME reference was also always wrong
(R2-G, design-round2.md § R2-G: the implemented method was `_check_condition_
tolerances_within_scale_ceiling`, not `_condition_tolerances_within_scale_
ceiling` as named above).** Enforcing this ceiling as a `models.py`
`model_validator` meant it ran on EVERY `AcceptanceExample` construction,
INCLUDING `StrategyDesign.model_validate_json()` read-back of an
already-registered, write-once `design_json` (migration 016) — see this
change's own § "R2-B" (design-round2.md) for the reproduced bricking defect.
The check now lives in `rtb.flow.validator._check_condition_tolerance_ceiling()`,
called ONLY from the new `validate_strategy_design_for_registration()` at the
authoring/registration boundary — never on read-back, never from `minting.py`'s
defensive re-check. The constants that used to live in `models.py` moved WITH
the check, into `validator.py`; the drift-guard test described above now
compares `validator.py` against `semantics.py`, not `models.py`.
`semantics._condition_matches()`'s own independent clamp is unchanged.

### Migration impact

**REPLACED, not amended (round 2, CRITICAL, design-round2.md § R2-B) — this
section was factually wrong, not merely incomplete; see design-round2.md
§ R2-B for the full reproduction and correction.** Read-back IS construction:
`StrategyDesign.model_validate_json(record.design_json)` (`verification.py`'s
`_load_design`, called by every `verify_*`/`freeze_and_mint`) re-runs every
`models.py` validator against an already-registered design. Enforcing this
ceiling there meant a design carrying `condition_tolerances={"close": 0.5}`
against `conditions={"close": 1.085}` — legal under the PREVIOUS flat-1.0
ceiling — raised `ValidationError` on every subsequent read, permanently
(migration 016 makes `design_json` write-once; the only recovery was
re-registration under a new `design_id`). The fix (design-round2.md § R2-B)
moves this ceiling, and the analogous B3/B5 admission rules, out of the
structural/construction-time path entirely, into `validate_strategy_design_
for_registration()` — called only at FIRST registration, never on read-back.

**Residual (round 3, design-round3.md § R3-7) — a design whose explicit
`condition_tolerances` value is silently CLAMPED to the proportional ceiling
at match time (`semantics._condition_matches()`, a grandfathered design that
predates the ceiling) is never told this happened: no field in the
`verify_semantic`/`freeze_and_mint` result payload distinguishes "matched at
the value you declared" from "matched only after being clamped tighter than
you declared". Surfacing that signal is a contract change to the semantic-
evaluation result, not an implementation detail, and needs its own design —
deliberately deferred, not overlooked.**

**Open question, NOT fixed (round 4, JD2-4, design-round4.md § JD2-4) — the
near-zero fallback (`_ZERO_SCALE_THRESHOLD = 1e-3`, `validator.py` and
`semantics.py`) introduces a 5000x cliff at that exact boundary:
`expected = 0.0009` gets the near-zero ceiling (`0.1`), while `expected =
0.0010` — one part in a thousand larger — gets the ordinary proportional
ceiling (`MAX_REL * 0.0010 = 0.00002`). A `macd_diff` reading of exactly
`0.0` therefore accepts a declared tolerance of `0.05`, while the same
indicator reading `0.002` rejects it. Reproduced by Judgment Day round 2.

This is a DESIGN defect in the B1+B2 model above, not a bug in its
implementation: near zero, `expected` alone carries no scale information —
for a reading of `0.002` the model cannot tell a MACD histogram (natural
scale ~1e-3, wants ~5% slack) from a genuinely tiny price (wants ~1e-5).
Any continuous formula built on `expected` alone is either too loose at FX
scale or too tight at MACD/oscillator-near-zero scale; smoothing the cliff
only relocates the wrongness, it does not remove it. The honest fixes are
both contract changes — either let a design declare its condition's SCALE
explicitly alongside its tolerance, or accept the cliff and document that a
zero-centred condition must be declared at exactly `0.0` to receive the
near-zero ceiling — and both need their own design round rather than a
fourth re-tuned constant. The behaviour is fail-closed in the meantime (it
REJECTS legitimate tolerances rather than accepting wrong ones), so nothing
dishonest can be minted through it while this stays open. Also recorded as
item 7 of design-round3.md's § R3-RESIDUALS.**

---

## B3 — `fixed_cash_risk` must declare its own risk envelope

### The defect

`_check_risk_sizing` evaluates a `fixed_cash_risk` design's lots against
`min_lot`/`max_lot` "wherever present". With NEITHER declared, the only rejection
left is a negative lot. Any positive lot whatsoever is consistent with the
declared policy, so the risk requirement is structurally unverifiable. The
traceability row reports this honestly (`NOT_CHECKED`) — the pipeline is not
lying — but a candidate mints with its risk rule never checked against anything.

### Decision — require at least one bound at the validator layer

`validate_strategy_design()` gains a rule: `mode == fixed_cash_risk` must
declare `min_lot`, `max_lot`, or both. Raises `ContradictionError`.

**AMENDMENT (round 2, CRITICAL, design-round2.md § R2-B; documentation drift
corrected round 3, design-round3.md § R3-6, item 3) — this rule does NOT live
in `validate_strategy_design()` (the STRUCTURAL function `minting.py` re-runs
defensively against an already-registered design's read-back). Enforcing it
there bricked a stored `fixed_cash_risk` design with no bounds at the very
END of `freeze_and_mint()`, after a full diagnostic backtest had already been
spent — see design-round2.md § R2-B. It now lives in
`validator._check_risk_envelope_declared()`, called ONLY from
`validate_strategy_design_for_registration()` at the authoring/registration
boundary, exactly like B1 and B5.**

This follows the precedent `models.py` already set for the `end` reserved key:
a design that CANNOT be verified is rejected at authoring time with a message
naming the reason, rather than minted and reported as unverified forever. It is
the validator's layer, not pydantic's, because it is a semantic policy rule and
`PositionSizing` alone cannot know it is being used as a design's risk rule.

Rejected alternative: recomputing the expected lot from `risk_per_trade` and the
observed records. The conversion needs the symbol's tick value and volume step,
which live in the terminal, not in the design — the Python layer cannot
reproduce `Risk_LotForCashRisk()` faithfully, and a half-faithful reimplementation
would produce false refutations, which is worse than the honest `NOT_CHECKED`.

`_risk_semantic_verdict()`'s `NOT_CHECKED` branch for "no bounds declared"
becomes unreachable for newly validated designs but is KEPT: `build_traceability_
entries()` is a pure function over any `StrategyDesign`, including ones
constructed directly in tests or by a future caller that bypassed the validator.
