# Tasks: Earned-Domain Ceiling + Minting Evidence Floor

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | Production ~160, tests ~280, total ~440 |
| 400-line budget risk | High |
| Chained PRs recommended | No |
| Delivery strategy | single |
| Review authority | **Judgment Day** (blind dual review) |

Judgment Day, not a single lens: this touches the MINT GATE (the one
place "verified" is claimed as fact) and the explicit-tolerance ceiling —
both fidelity/determinism surfaces — and exceeds 400 lines. The applying
model is excluded from the judging panel.

Single unit, no chain: F1 and F3 are the same surface, and F2's evidence
floor is the other half of the same "how much does a VERIFIED actually
prove" question. Splitting would land a stricter ceiling while the
evidence question it exposes stays open.

---

## 1. F1 — earned-domain width term (`semantics.py`)

- [x] 1.1 Replace the bounded-domain branch's width term in
      `_explicit_condition_tolerance_ceiling()` with the earned width
      (design.md § 1.1): the min over every `_CONDITION_SCALE_DOMAINS`
      entry that CONTAINS `expected`, falling back to the declared
      domain's own width when no entry contains it.
- [x] 1.2 Keep the containment terms keyed to the DECLARED domain,
      unchanged.
- [x] 1.3 Comment must record: why magnitude here is legitimate (it only
      subtracts, never chooses a family and never widens — design.md
      § 1.3), and that `earned <= declared` is structural because the
      declared domain always contains the reading.
- [x] 1.4 Do NOT change `_CONDITION_SCALE_DOMAINS`,
      `_BOUNDED_DOMAIN_CEILING_FRACTION`, `price`, `zero_centered`, the
      near-zero fallback, the legacy `indicator` path, or the default
      branch.

## 2. F1 — mirrored gate (`validator.py`)

- [x] 2.1 Mirror §1 VERBATIM (same helper shape, same branch order).
- [x] 2.2 Extend the over-ceiling refusal message so it names the EARNED
      domain when the earned width is narrower than the declared one —
      an author who misdeclared must be able to see that their reading
      is also consistent with a narrower kind.
- [x] 2.3 Update `_bounded_domain_ceiling_binding_term()` to distinguish
      three binding terms now: "domain width", "earned domain width",
      "window containment".

## 3. F3 — guidance (`models.py`, `validator.py`)

- [x] 3.1 `ConditionScale` docstring gains design.md § Decision 3's
      table: unbounded readings that stay away from zero use `price`;
      unbounded readings that cross zero use `zero_centered`. State
      explicitly that NO member is added for CCI/MACD-line and why (a
      fabricated domain would be the codebase's own false declaration).
- [x] 3.2 The legacy-`indicator` refusal message and the out-of-domain
      refusal message both route unbounded readings to `price` /
      `zero_centered`.

## 4. F2 — minting evidence floor (`verification.py`)

- [x] 4.1 Add `_MINIMUM_VERIFIED_MATCHING_BARS = 2` with the structural
      justification (design.md § 2.1): `1` is a singleton, `2` is the
      smallest number requiring the behaviour to REPEAT; every larger
      value is untethered tuning. Claim exactly that and no more.
- [x] 4.2 In `freeze_and_mint` ONLY, AFTER the existing
      `REFUTED`/`INCONCLUSIVE`/`NOT_APPLICABLE` rejection, reject when no
      `VERIFIED` example has `>= 2` matching bars. Stage `"semantic"`,
      with an explanatory `message` and `verified_example_match_counts`.
- [x] 4.3 Add `example_match_counts` (ALL examples) to BOTH
      `verify_semantic`'s and `freeze_and_mint`'s payloads. Additive
      only — no existing key changes name, type or meaning.
- [x] 4.4 Do NOT touch `evaluate_semantics()`, the verdict lattice,
      `ExampleVerdict`, `SemanticOutcome`, or `verify_semantic`'s
      `outcome`. Mint-gate only, G2.3 precedent.

## 5. Tests

- [x] 5.1 `test_flow_semantics.py`: every row of design.md § 1.4 as an
      explicit case, including all four UNCHANGED rows and the `1.5`
      boundary row where only `[0,100]` contains the reading.
      (`TestEarnedDomainCeilingTable`.)
- [x] 5.2 `test_flow_semantics.py`: a sweep asserting the NEW ceiling is
      `<=` the OLD formula's for every (scale, reading) probe — pins
      "cannot widen" as executable, not merely argued. Compute the old
      formula inline in the test.
      (`TestEarnedDomainCeilingNeverWidensTheOldCeiling`.)
- [x] 5.3 Extend the drift guard to the earned term: a probe set that
      catches a hand-edit applying the earned width in only one module,
      including readings inside AND outside the domain overlap.
      (`TestValidatorSemanticsConditionToleranceConstantsStayInSync
      .test_earned_width_term_stays_in_sync_inside_and_outside_the_
      domain_overlap`; the pre-existing exhaustive functional sweep in
      the same class already implied this, this method names the F1
      vectors explicitly.)
- [x] 5.4 `test_flow_validator.py`: registration refuses the misdeclared
      `0.99`-as-`percent_0_100` with `tau = 0.99`; ACCEPTS honest RSI
      `70.0` at `1.0`; message names the earned domain and the binding
      term. (`TestEarnedDomainNamedInTheRejectionMessage`.)
- [x] 5.5 `test_flow_verification.py`: minting REJECTED when the only
      `VERIFIED` example matched exactly 1 bar; ACCEPTED at 2; a design
      with one singleton-verified AND one 2-bar-verified example is
      ACCEPTED; the floor never fires before the outcome rejection.
      (`TestFreezeAndMintRequiresNonSingletonEvidence`.)
- [x] 5.6 `test_flow_verification.py`: `example_match_counts` present and
      correct in both payloads; no pre-existing key changed.
- [x] 5.7 `test_flow_models.py`: `ConditionScale` docstring guidance
      present (assert the routing words, not the whole prose).
      (`TestConditionScaleDocstringRoutesUnboundedReadings`.)
- [x] 5.8 Independent verification: hand-compute every earned ceiling in
      design.md § 1.4 and the two floor boundaries; assert code matches.
      Cross-checked against a standalone interpreter session (matches
      design.md § 1.4 exactly) in addition to the pinned tests above.

## 6. Specs

- [x] 6.1 `specs/rtb-flow-verification/spec.md` — MODIFIED ceiling
      requirement (earned width) + ADDED minting evidence floor.
      (Already present in the change folder from proposal authoring;
      verified consistent with the shipped implementation — no edit
      needed.)
- [x] 6.2 `specs/rtb-flow-authoring/spec.md` — MODIFIED registration
      requirement (earned width mirrored, messages route unbounded).
      (Same as 6.1 — verified consistent, no edit needed.)

## 7. Evidence

- [x] 7.1 Full `pytest` green (baseline: 3425 passed). CORRECTED (fix
      round 1, Judgment Day FIX 3 -- the prior entry here was FALSE in
      the shipped tree, not merely stale): `backend/tests/
      test_mcp_verification.py` IS in this change's scope, not outside
      it. That file keeps its OWN independent copy of the shared
      `_verifying_diagnostic_log()` fixture shape (deliberately, not by
      oversight -- these are MCP-DISPATCH tests, proving `freeze_and_mint`
      routes and that campaign closed/limit errors map to structured
      payloads, never evidence QUANTITY), and it WAS bumped from one
      matching record to two matching bars in this SAME change, exactly
      like `test_flow_verification.py`'s own copy of the fixture -- see
      `_verifying_diagnostic_log()`'s own docstring in that file, which
      names this change explicitly. The gate is GREEN, not blocked: full
      `pytest` passes clean (`--ignore=test_mcp_server.py`), including
      every `test_mcp_verification.py` case this entry previously listed
      as failing.
- [x] 7.2 `ruff check` clean (baseline: All checks passed). Confirmed:
      `All checks passed!`.
- [x] 7.3 Independent numeric verification recorded (task 5.8).
