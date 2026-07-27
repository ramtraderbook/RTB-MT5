# Design: round 3 — final, scoped

Twelve independent reviewers across two verification rounds. Round 3 closes the
one regression versus `main`, the four false positives round 2 introduced, and the
documentation drift. It deliberately does NOT chase the three pre-existing
residuals — see § R3-RESIDUALS for why, and why that is a decision rather than an
omission.

**Scope discipline**: every item below has an identified root cause and a
contained fix. Nothing else is touched. The predicate has now failed twice by
accreting special cases; round 3 fixes causes, not symptoms, and then stops.

---

## R3-1 (REGRESSION vs main) — a parenthesized case label is not recognised

Measured, not inferred:

```
switch(x){ case (1):
      CopyBuffer(g,0,0,3,b);        <- main's anchored pattern CAUGHT this
   }                                   the current branch EVADES it
```

`main`'s superseded pattern `^[ \t]*CopyBuffer\s*\(...\);\s*$` matched because the
call starts its line. The current classifier misses it because
`_CASE_OR_DEFAULT_LABEL_PATTERN = r"\bcase\s+[^:;{}()]*:|\bdefault\s*:"` excludes
`(` and `)` from the label's expression class, so `case (1):` never matches, the
label's `:` survives into the tail, and `:` reads as a ternary — consumed.

The same-line layout `case (1): CopyBuffer(...);` also evades, but `main` missed
that one too, so only the two-line layout is a regression.

**Root cause**: the label expression class was written to be conservative and
became wrong. A `case` expression in MQL5 is a constant expression that may
legally contain parentheses and `::`.

**Fix**: widen the label expression to allow balanced parentheses and `::`, while
still refusing to run past `;`, `{` or `}`. Match `\bcase\b` up to its own
terminating `:` at bracket depth zero rather than by a character-class exclusion.
Add `case (1):`, `case X::Y:` and `case 1 + 1:` to the direct unit tests.

## R3-2 (FALSE POSITIVE) — a cast after a keyword is not stripped

`return (int)CopyBuffer(h,0,0,3,b);` is flagged `COPYBUFFER_UNCHECKED`, and the
equivalent gate shape falsely fires `NEWBAR_GATE_MISSING` on correct code.

**Root cause**: `_is_operand_boundary` rejects the cast prefix because the
character before `(` is `n` — the tail of the `return` keyword — and it treats any
alphanumeric as "an operand precedes, so this paren is a call, not a cast". The
helper's own docstring lists `return (int)CALL()` as a supported shape, so the
code contradicts its stated contract.

**Fix**: before rejecting on an alphanumeric predecessor, check whether the word
ending there is a KEYWORD (`return`, `case`, and the other statement keywords that
can precede an expression). A keyword is not an operand. Extract the word with a
word-boundary scan and test it against a small keyword set. Add
`return (int)CALL()` and `= (int)(uint)CALL()` (nested cast) to the tests.

## R3-3 (FALSE POSITIVE) — binary `+`/`-` stripped as if unary

`int t = a + CopyBuffer(h,0,0,3,b);` is flagged. `_strip_trailing_noise` peels the
`+` unconditionally, leaving the tail `int t = a`, which ends in an identifier
character and falls to the fail-closed "discarded" default.

**Root cause**: `+`/`-` are ambiguous. Round 2 documented the ambiguity in a
comment and then resolved it in the wrong direction.

**Fix**: strip `+`/`-` as unary ONLY when what precedes them (after whitespace) is
itself an operand boundary — i.e. when they genuinely have no left operand. If a
left operand is present, the operator is binary, the call is an operand of a
larger expression, and the classification must be decided by what precedes that
expression. Add both `a + CALL();` (discarded) and `int t = a + CALL();`
(consumed) so the two directions are pinned against each other.

## R3-4 (FALSE POSITIVE) — for-header semicolons split the statement

`for(int i=0; CopyBuffer(h,0,0,3,b) > 0; i++){}` is flagged. Statement spans come
from `_telemetry_forgery_statement_spans`, which splits at EVERY `;` with no
bracket awareness, so the `for` header's own semicolons cut the statement and the
enclosing `for(` lands in a different span. The call then sees empty preceding
text and reads as discarded.

**Root cause**: round 2 built on a primitive whose contract does not hold for this
input, and a comment in that primitive asserts "a `;` that survives into
`code_view` is always a genuine top-level statement terminator" — which is false
for a `for` header.

**Fix**: make the statement split BRACKET-AWARE — split only at a `;` at paren and
bracket depth zero. This is a correction to the shared primitive, so verify the
telemetry-forgery check that already depends on it is unaffected (a `;` inside
parentheses was never a statement boundary for its purposes either, so this
strictly improves it; pin it with a test either way). Correct the false comment.
Add all three for-clause positions (init, condition, increment) to the tests.

Note this also closes Judge B's `for(CALL(); ...)` init-clause finding for the
CONDITION and INCREMENT positions. The INIT position stays open — see
§ R3-RESIDUALS.

## R3-5 (FALSE POSITIVE) — an initializer-list comma reads as the comma operator

`int c[2] = {0, CopyBuffer(h,0,0,3,b)};` is flagged. `_statement_span_start`
advances past `{`, discarding the initializer context, so the remaining `0, `
ends in `,` and hits the comma-operator rule.

**Fix**: only advance past `{` when it is a BLOCK brace, not an initializer brace.
An initializer brace is preceded (after whitespace) by `=` or `,`; a block brace is
preceded by `)`, `;`, `{`, `}`, or `else`/`do`. Add the initializer vector plus a
block-brace control to the tests.

## R3-6 — documentation drift (10 items)

This project treats prose asserting an absent protection as a defect; migration
018 exists for that reason. Round 2 introduced ten:

1. `design-round2.md` § R2-B still instructs moving FOUR rules including B4, and
   defines the registration gate as applying four. Three shipped; B4 deliberately
   stayed. Amend with the reason, so a future round following the doc literally
   does not silently disable B4.
2. `design.md` § A1's "nearest preceding non-whitespace character" table and § A2's
   "Preceding char" verification table — the mechanism R2-A replaced entirely.
   Mark superseded, pointing at design-round2.md § R2-A.
3. `design.md` § B3 still says `validate_strategy_design()` gains the rule; R2-B
   moved it to the registration gate.
4. `minting.py:73` calls `validate_strategy_design` "the PRIMARY admission gate at
   `draft()`'s CALL SITE" — that call site now runs the registration gate.
5. `models.py:92` cross-references "the condition-tolerance constants above",
   which R2-B removed from that module entirely.
6. `validator.py:55` counts B4 among the relocated rules, then thirteen lines
   later correctly explains why B4 stayed. Make the opening consistent.
7. `test_flow_semantics.py:712` cites `test_flow_models.py`'s ceiling class as
   proof of a construction-time rejection; that class now pins the opposite.
8. `test_flow_semantics.py:799` says the call "bypasses `models.py`'s
   construction-time shape gate"; the gate bypassed is now the registration one.
9. `staticcheck.py:821` explains A2 in round 1's superseded preceding-character
   terms, 60 lines after the R2-A comment explaining why one character cannot
   decide it.
10. `design.md` § A1's Residual list must gain the shapes § R3-RESIDUALS names.

## R3-7 — one operator-experience fix

`validator.py`'s B1 rejection names the offending key and value but not the
computed ceiling, which the same function already calculates and discards. The
authoring loop is bounded; an operator (or the LLM driving it) must currently
reverse-engineer the formula to produce a compliant value. Include the per-key
ceiling in the message.

**Deliberately NOT done**: surfacing a "your tolerance was clamped" signal in the
`verify_semantic`/`freeze_and_mint` result payload. Resilience is right that a
grandfathered design silently gets the ceiling with no indication, but adding a
field to the semantic-evaluation result is a contract change that needs its own
design. Recorded in § R3-RESIDUALS as known and deferred, not overlooked.

---

## R3-RESIDUALS — the known limits of this approach, stated deliberately

These are NOT closed, and closing them is not planned. They are recorded here so
the next audit compares against the intended contract instead of rediscovering
them as findings.

`_call_is_in_statement_position` decides ONE question: is this call's result
discarded by the statement it sits in. It answers that syntactically, per
statement. It does not, and will not, perform reachability or data-flow analysis.
The following therefore evade it, and every one of them ALSO evaded `main`:

1. **Redundant parentheses around a discarded call** — `(CopyBuffer(...));`. Depth
   tracking sees an unclosed `(` and reads it as an enclosing expression.
2. **A `for` INIT-clause call** — `for(CopyBuffer(...); i<n; i++)`. C-family
   semantics discard the init clause's value, but syntactically it is inside the
   `for(` parentheses, which is the same shape as an argument list.
3. **An operator-statement discard** — `0 < CopyBuffer(...);`, `cond ? CALL() : 0;`.
   The tail ends in a consuming operator, so the call reads as an operand of a
   larger expression — which it is; that the whole expression is then discarded is
   a statement-level fact the tail test does not reach.
4. **A consuming call inside provably-dead code** — `if(false){ bool f = CALL(); }`.
   Reachability is a compiler's job.
5. **A consumed-but-never-read assignment** — `bool b = CALL();` with `b` unused.
   Dead-store analysis is a distinct class of check.
6. **A clamped explicit tolerance is not surfaced** in any result payload (R3-7).
7. **The near-zero tolerance cliff at `_ZERO_SCALE_THRESHOLD`** (round 4, JD2-4,
   design-round4.md § JD2-4) — the B1+B2 proportional model's near-zero
   fallback creates a 5000x ceiling discontinuity exactly at `expected = 1e-3`
   (`0.0009` gets ceiling `0.1`; `0.0010` gets ceiling `0.00002`), because
   `expected` alone carries no scale information near zero and cannot
   distinguish a MACD histogram from a genuinely tiny price. Reproduced,
   deliberately NOT fixed — see design.md § B1+B2's own "Open question"
   paragraph for the full analysis. This residual belongs to the tolerance
   model (B1+B2), not to `_call_is_in_statement_position`; it is listed here
   because this is this program's one standing register of accepted,
   deliberately-open gaps.

Bounds on the residual: the semantic layer's `_check_anti_lookahead` independently
refutes a design whose SIGNAL_EVAL records carry `shift < 1`, so a strategy that
merely FAKES having a new-bar gate still has to produce honest closed-bar
telemetry to reach a VERIFIED verdict.

**The standing decision.** Shapes 1-3 are closable only by giving this validator a
real expression parser. That is a materially larger change than anything in this
program, it would need its own design round, and it trades a bounded, documented
residual for a new and much larger surface of its own. The residual is accepted.
If a future round wants to close them, it should propose the parser explicitly and
argue the trade — not accrete a sixth, seventh and eighth special case into a
predicate that has already failed twice from exactly that.
