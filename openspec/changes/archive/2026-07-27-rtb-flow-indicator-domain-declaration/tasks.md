# Tasks: Indicator Domain Declaration + Verdict-Monotonicity Decision

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | Production ~150, tests ~250, total ~400 |
| 400-line budget risk | Medium |
| Chained PRs recommended | No |
| Delivery strategy | single |
| Review authority | **Judgment Day** (blind dual review) |

Rationale for Judgment Day over a single `gentle-ai` lens: this change
edits the gate that decides whether a strategy may MINT — a
fidelity/determinism surface — and it resolves two questions a prior
Judgment Day left ESCALATED with the judges split. The applying model is
excluded from the judging panel.

Rationale for a single unit (no chain): Decision 1 is test-only and
Decision 2's safety argument DEPENDS on Decision 1 being pinned in the
same tree. Splitting them would land a stricter ceiling while its
justifying contract is still unpinned.

---

## 1. Decision 1 (P0-2) — verdict monotonicity, test-only

- [x] 1.1 Rewrite `TestNoNewRefutedMonotonicity`'s docstring
      (`backend/tests/test_flow_semantics.py` -- line-free reference, the
      class moves as the file grows) from "OPEN question escalated to
      the maintainer" to the DECIDED contract, carrying the symmetry
      argument and the full reachability table (design.md
      § "Decision 1").
- [x] 1.2 Keep both existing tests unchanged (`* -> REFUTED` half).
- [x] 1.3 Add `test_multi_bar_refuted_becomes_verified_is_intended`: the
      exact two-bar counterexample from the docstring — stored v1 design,
      no `condition_scales`, `conditions={"close": 1.085}`,
      `condition_tolerances={"close": 0.02}`, `expected_long_signal=True`;
      bar A `close=1.0950` SHORT, bar B `close=1.0855` LONG. Assert the
      verdict is `VERIFIED` and the outcome is `SemanticOutcome.VERIFIED`,
      with the symmetry rationale in the test docstring.
- [x] 1.4 Add `test_out_of_scope_bar_is_evidence_for_neither_side`: the
      SAME contradicting bar A alone yields `NOT_OBSERVED`, proving the
      dropped bar was removed from BOTH roles, not just the refuting one.

## 2. Decision 2 (P0-1) — shape layer (`models.py`)

- [x] 2.1 Add `ConditionScale` members `PERCENT_0_100 = "percent_0_100"`,
      `UNIT_INTERVAL = "unit_interval"`, `CORRELATION = "correlation"`.
- [x] 2.2 Rewrite the `ConditionScale` docstring: each member states its
      DOMAIN; `INDICATOR` is marked LEGACY with the read-back rationale
      (stays constructible forever, refused at registration only).
- [x] 2.3 Do NOT add any construction-time rejection of `INDICATOR` —
      R2-B: a rule that would brick a stored design on read-back must not
      live in the shape layer.
- [x] 2.4 Confirm `schema_version` stays `Literal[1, 2]` and that the
      existing "v2 required when scales are declared" rule covers the new
      members with no edit.

## 3. Decision 2 — evaluator (`semantics.py`)

- [x] 3.1 Add `_BOUNDED_DOMAIN_CEILING_FRACTION = 0.01` and
      `_CONDITION_SCALE_DOMAINS` (design.md § 2.1), with a comment
      deriving `1.0 / 0.01 / 0.02` from the widths and recording that
      `percent_0_100` reproduces the retired `_INDICATOR_SCALE_CEILING`
      exactly.
- [x] 3.2 Retire `_INDICATOR_SCALE_CEILING`; replace the
      `scale is ConditionScale.INDICATOR` branch in
      `_explicit_condition_tolerance_ceiling()` with the bounded-domain
      branch (width term + both containment terms, floored at
      `_CONDITION_ABSOLUTE_TOLERANCE`).
- [x] 3.3 Route legacy `INDICATOR` into the SAME fail-closed path as
      `scale is None` (strict price-grade), with a comment explaining why
      the evaluator must not simply reject it.
- [x] 3.4 Leave `PRICE`, `ZERO_CENTERED`, the near-zero fallback and the
      `_CONDITION_MAXIMUM_TOLERANCE` outer clamp untouched.

## 4. Decision 2 — registration gate (`validator.py`)

- [x] 4.1 Mirror §3.1-3.3 VERBATIM (same constants, same branch order).
- [x] 4.2 Reject any declared `ConditionScale.INDICATOR`, naming the
      three replacements and their domains in the message.
- [x] 4.3 Reject a bounded-domain key whose `conditions[key]` lies
      outside its own declared domain, reporting key, reading and domain.
- [x] 4.4 Extend the existing over-ceiling message to report WHICH term
      bound the ceiling (domain width vs window containment) so the
      remedy is unambiguous.
- [x] 4.5 Keep every new rule inside
      `validate_strategy_design_for_registration()` — never on read-back.

## 5. Tests

- [x] 5.1 `test_flow_models.py`: the three new members construct and
      round-trip through `model_validate_json()`; a stored design
      carrying `"indicator"` still constructs (read-back pin).
- [x] 5.2 `test_flow_semantics.py`: every row of design.md § 2.2's worked
      table as an explicit case, including the MISdeclared
      `percent_0_100` stochastic at `0.72` -> ceiling `0.72`.
- [x] 5.3 `test_flow_semantics.py`: derive each ceiling FROM the domain
      table (`0.01 * (hi - lo)`) rather than re-typing `1.0 / 0.01 /
      0.02`, so the table stays the single source of truth.
- [x] 5.4 `test_flow_semantics.py`: pin that legacy `INDICATOR` evaluates
      identically to `scale=None` for the same reading.
- [x] 5.5 Extend the drift guard
      (`TestValidatorSemanticsConditionToleranceConstantsStayInSync`) to
      the domain table, the fraction, and the containment term.
- [x] 5.6 `test_flow_validator.py`: registration refuses legacy
      `INDICATOR`; refuses an out-of-domain reading; refuses a tolerance
      bound by containment; ACCEPTS an honest RSI `70.0` at `1.0`.
- [x] 5.7 Independent verification: hand-compute the three derived
      ceilings and the containment cases; assert the code matches.

## 6. Specs

- [x] 6.1 `specs/rtb-flow-authoring/spec.md` delta — MODIFIED
      requirements for the scale vocabulary and the registration gate.
- [x] 6.2 `specs/rtb-flow-verification/spec.md` delta — MODIFIED ceiling
      requirement + ADDED verdict-monotonicity requirement.

## 7. Evidence

- [x] 7.1 Full `pytest` suite green (baseline: 3400 passed; now 3425
      passed, 7 deselected).
- [x] 7.2 `ruff check` clean (baseline: All checks passed; still All
      checks passed).
- [x] 7.3 Independent numeric verification recorded (task 5.7).
