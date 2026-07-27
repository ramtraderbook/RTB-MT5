# Design: round 4 — Judgment Day round 2 findings

Two blind judges swept `main` @ 561ac93e with executable probes. Five findings,
all reproduced by the parent. Round 4 closes four of them. The fifth (JD2-4) is a
design question, not a bug, and is deliberately NOT fixed here — see § JD2-4.

## The pattern this round must not repeat

`_call_is_in_statement_position` has now failed in THREE consecutive rounds:
round 1 shipped five broken shapes, round 2 shipped four false positives, round 3
shipped one regression and five more false positives. Every round fixed the shapes
it was shown and opened others.

So round 4 changes the acceptance bar. It is not enough that the shapes listed
below behave correctly. Each fix must be accompanied by a **systematic sweep test**
— a cross-product corpus, not a handful of hand-picked vectors — because the last
three rounds all passed their hand-picked vectors and still shipped defects. Judge
A found JD2-3 by running 16 left operands x 5 operators; that is the standard now.

---

## JD2-1 (REGRESSION vs main) — an ordinary statement label is not a boundary

Measured with a side-by-side differential against `b0cafefc`:

```
lbl:
   CopyBuffer(g_ma_handle,0,0,3,ma_buffer);    HEAD: no finding   main: CAUGHT
```

**Root cause.** `_statement_span_start` advances past `case`/`default` labels only.
An ordinary `goto` label (`lbl:`) is also a statement boundary, but is not
recognised, so its `:` survives into the tail and `_CONSUMING_TAIL_CHARS` reads it
as a ternary — the discarded call is classified consumed.

Round 3 fixed exactly this class for `case (1):` and did not generalise it. The
same defect, one label form away.

**Fix.** Recognise a general statement label as a boundary: an identifier followed
by `:` at bracket depth zero, at the start of a statement, NOT followed by `:`
(which would be `::`) and not part of a ternary. The safe discriminator is
position: a label can only appear where a statement can start, which is exactly
what `_statement_span_start` already computes. Extend the existing case/default
advance to cover `<identifier> :` in that same position.

Guard against the obvious over-reach: `x ? a : b;` must NOT be read as a label,
and neither must a `::`-qualified name. Both go in the sweep.

## JD2-2 (EVASION, not a regression) — a comma that discards from AFTER the call

```
if(Context_IsNewBar(g_ctx), false) return;    evades NEWBAR_GATE_MISSING
if(CopyBuffer(...), false) return;            evades COPYBUFFER_UNCHECKED
```

**Root cause.** `_call_is_in_statement_position` short-circuits on `depth > 0`:
any call inside an unclosed bracket is deemed consumed. But a comma operator INSIDE
that same bracket group discards the left operand's value before the bracket closes.
Round 2's comma fix only looks BACKWARD for a trailing `,` — it can never see a
comma that discards the call's value from a position AFTER it.

Verified against `b0cafefc`: the base missed this too, so it is NOT a regression.
It is, however, absent from § R3-RESIDUALS, so it was neither closed nor
consciously accepted. That gap is the real defect.

**Fix.** Before returning "consumed" on `depth > 0`, scan FORWARD from the call's
closing parenthesis within the same bracket group. If the next significant token at
that group's own depth is a `,`, the call's value is discarded by the comma
operator and the classification is "discarded". Stop the scan at the group's
closing bracket.

Do not over-reach: a `,` that separates ARGUMENTS of an enclosing call is at the
argument list's depth, not the call's own group depth — `f(CALL(), x)` must stay
consumed. This distinction is the whole fix, and it goes in the sweep both ways.

## JD2-3 (FALSE POSITIVES) — a binary operand that is not a bare identifier

Five reproduced, all flagging correct code on BOTH FAIL-severity checks:

```
int zz = ma_buffer[0]        - CopyBuffer(...);
int zz = MathMax(1,2)        + CopyBuffer(...);
int zz = (1+2)               - CopyBuffer(...);
int zz = g_ctx.magic         + CopyBuffer(...);
int zz = ArraySize(buf)      + CopyBuffer(...);
```

`a + CALL` and `a * CALL` stay clean, which isolates the cause precisely.

**Root cause.** `_strip_trailing_simple_operand` matches only
`[A-Za-z_][A-Za-z0-9_]*$` or `[0-9][0-9.]*$`. An operand ending in `]`, `)` or a
`.`-qualified member returns `None`, the strip loop breaks with a tail ending in
`+`/`-`, and neither is in `_CONSUMING_TAIL_CHARS`, so it falls to the fail-closed
"discarded" default. `*`, `/`, `%` are unaffected because they ARE consuming tail
characters — which is why only `+`/`-` misbehave.

**Fix.** Teach the operand strip to consume a complete trailing operand, not just a
bare token: a balanced `]` group, a balanced `)` group, and a `.`/`->` member chain,
applied repeatedly (`a[0].b(1)[2]` is one operand). Reuse `_find_matching_open_paren`
and add its bracket sibling rather than writing a third scanner.

**Required sweep**: the cross-product of at least these left operands
— `a`, `1`, `1.5`, `a[0]`, `a[0][1]`, `f(1)`, `f(1,2)`, `(1+2)`, `((1))`,
`s.m`, `s.m[0]`, `s.f(1)`, `g_ctx.magic`, `ArraySize(buf)` —
with all five operators `+ - * / %`, asserted CONSUMED in an assignment RHS; plus
the same operands with the call as a bare discarded statement, asserted DISCARDED.

## JD2-5 (MINOR) — one call site R2-D did not sweep

`verification.py`'s `_receipt_directory_identity` still tests `stat.S_ISLNK`
directly and is therefore blind to a Windows junction, while R2-D swept five other
leaf checks in the same module onto `_is_symlink_or_junction`. Pre-existing
(byte-identical in the base), but it contradicts R2-D's own stated scope: "the
ancestor walk and every leaf check".

**Fix.** Route this call site through the same shared helper. One-line change plus
a test.

---

## JD2-4 — NOT fixed here, and why

The near-zero fallback introduces a 5000x cliff at `_ZERO_SCALE_THRESHOLD`:

```
expected 0.0009 -> ceiling 0.1
expected 0.0010 -> ceiling 0.00002
```

So a `macd_diff` reading of exactly `0.0` accepts a declared tolerance of 0.05,
while the same indicator reading `0.002` rejects it. Reproduced.

This is a DESIGN defect, and it is mine: the threshold at 1e-3 was arbitrary and
the worked table (FX, RSI, BTC) never exercised the band it created.

It is not fixed in this round because **there is no correct fix within the current
contract**. The root problem is that `expected` alone carries no scale information
near zero: for a reading of `0.002` the model cannot distinguish a MACD histogram
(natural scale ~1e-3, wants ~0.05 of slack) from a tiny price (wants ~1e-5). Any
continuous formula must be either too loose at FX scale or too tight at MACD scale;
smoothing the cliff only moves the wrongness around.

The honest resolutions are contract changes:
- let a design declare its condition's SCALE explicitly, alongside its tolerance; or
- accept the cliff and document that a zero-centred condition must be declared at
  exactly `0.0` to get the near-zero ceiling.

Both need their own design round. Fixing it silently here would be the third time
this program changed a tolerance constant instead of the model behind it.

**Interim**: the behaviour is fail-closed — it REJECTS legitimate tolerances rather
than accepting wrong ones — so nothing dishonest can be minted through it. Record it
in `design.md` § B1+B2 as a known open question with this analysis, and in
§ R3-RESIDUALS as item 7.

---

## Definition of green

- Every shape in JD2-1, JD2-2, JD2-3, JD2-5 behaves as specified.
- Every earlier round's catches and clean cases still behave identically — the full
  regression corpus from rounds 1-3 runs unchanged.
- The systematic sweeps pass, and are committed as standing tests, not run once.
- Full suite green against the 3133 baseline, no test deleted or weakened.
