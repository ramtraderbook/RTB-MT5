# RTB Flow Verification Specification

## Purpose

Provide fail-closed verification evidence for authored strategy artifacts while preserving the author-to-verify-to-mint workflow.

## Requirements

### Requirement: Trusted Compile Receipt Binds Current Source and Binary

After a successful `compile_project`, the system MUST compute SHA-256 digests for the authored `.mq5` source and produced `.ex5` binary and persist a deterministic receipt that binds the design/strategy identity and both digests. The receipt MUST be stored in verification-owned metadata outside the authoring-writable `Experts/` subtree and MUST be written or replaced only after successful compile artifact verification.

#### Scenario: Successful compile creates trusted evidence

- GIVEN a valid DRAFTED design with authored source
- WHEN `compile_project` succeeds and its output is verified
- THEN verification-owned metadata contains a receipt binding that design/strategy identity to the current source and binary digests
- AND the receipt is outside `Experts/`

### Requirement: Mint Requires a Current Trusted Compile Receipt

`freeze_and_mint` MUST require a trusted receipt and recompute the current source and binary digests. It MUST mint only when both digests and the bound design/strategy identity match the receipt. A missing receipt or any binding mismatch MUST raise the existing stale-artifact failure family and MUST create no mint state.

#### Scenario: Source replacement after compile fails closed

- GIVEN a design has a trusted receipt from a successful compile
- WHEN its `.mq5` source is replaced before `freeze_and_mint`
- THEN minting returns the stale-artifact failure
- AND no candidate or finalized design state is created

#### Scenario: Binary replacement after compile fails closed

- GIVEN a design has a trusted receipt from a successful compile
- WHEN its `.ex5` binary is replaced before `freeze_and_mint`
- THEN minting returns the stale-artifact failure
- AND no candidate or finalized design state is created

#### Scenario: Legacy sidecar cannot authorize minting

- GIVEN a DRAFTED design has no trusted receipt
- AND an authoring caller creates or modifies `Experts/*.ex5.srcsha256` to match current artifacts
- WHEN `freeze_and_mint` is requested
- THEN minting returns the stale-artifact failure
- AND no mint state is created

#### Scenario: Existing drafted work compiles without migration

- GIVEN an existing DRAFTED workspace with only legacy compile sidecar evidence
- WHEN `compile_project` successfully compiles and verifies its current artifacts
- THEN it receives a trusted receipt and may proceed through normal verification and minting
- AND no schema migration or automatic conversion of legacy sidecars occurs

### Requirement: Final Code Digest Uses Verified Binary Bytes

The final `code_sha256` MUST be derived from the `.ex5` bytes that match the trusted receipt. Existing bounded streaming and hash checks MUST be retained.

#### Scenario: Verified binary determines final code digest

- GIVEN the current source and binary both match a trusted receipt
- WHEN the design is frozen and minted
- THEN its final `code_sha256` is derived from the verified current `.ex5` bytes

### Requirement: Per-Design Root Symlinks Are Rejected

Every verification path that resolves a design root, including compile, static, smoke, semantic, and freeze paths, MUST reject a lexical `workspace_root/<design_id>` entry that is a symlink, even if its target resolves within the workspace. Safe-slug validation and resolved containment checks MUST remain independent defenses. A configured parent workspace junction or symlink MUST remain permitted.

#### Scenario: In-tree symlinked design root is refused

- GIVEN `workspace_root/<design_id>` is a symlink whose target is inside `workspace_root`
- WHEN a verification operation resolves that design
- THEN the operation rejects the design root
- AND it performs no design-file or database mutation

### Requirement: Verification Preserves No-Trade and Execution Exclusions

Verification changes MUST NOT add trade or order-mutation capability, live MT5 or MetaEditor end-to-end execution, schema migration, candidate lifecycle change, or terminal registry change.

#### Scenario: Verification repair remains non-trading

- GIVEN the repaired verification flow is inspected or exercised with unit-test fakes
- WHEN compile evidence and failure handling are evaluated
- THEN no trade/order-mutation interface or live terminal end-to-end execution is required or exposed

### Requirement: Evaluator Clamps Explicit Tolerances by Declared Scale, Fail-Closed

`evaluate_semantics()` MUST clamp every explicit `condition_tolerances` value to a ceiling keyed to that key's DECLARED scale kind, never to the reading's bare numeric magnitude as a way of CHOOSING a scale regime.

For a bounded-domain kind the ceiling MUST be the minimum of the EARNED width term and the distance from the reading to each boundary of the DECLARED domain, floored at the module's absolute tolerance. The EARNED width term MUST be one percent of the width of the NARROWEST codebase-owned domain that CONTAINS the reading, falling back to the declared domain's own width when no domain contains it. The declared domain MUST continue to supply the containment terms and MUST remain the admission gate.

Because a registered design's reading always lies inside its declared domain, the earned width MUST always be less than or equal to the declared width; the resulting ceiling MUST therefore never exceed what the declared-width formula alone would have produced, for any input.

The domain table MUST remain codebase-owned and MUST NOT be declarable by a design author. The LEGACY `indicator` kind, `price`, the near-zero fallback and the outer maximum-tolerance clamp are unchanged. `zero_centered` MUST NOT be flat across magnitudes: its ceiling MUST equal the ceiling the evaluator applies to an UNDECLARED condition — the near-zero constant only while the reading is near zero, price-grade proportional above it — so that declaring the scale never buys a wider window than declaring nothing. `rtb.flow.validator` MUST mirror this formula exactly, and the automated drift guard MUST cover the earned term.

#### Scenario: the declared zero_centered ceiling equals the undeclared one at every reading

- GIVEN any condition reading, near zero or far from it
- WHEN the evaluator computes the ceiling with `zero_centered` declared and with no scale declared
- THEN the two are numerically identical

#### Scenario: registration and evaluation agree on the same zero_centered reading

- GIVEN a `zero_centered` condition reading
- WHEN `rtb.flow.validator`'s admission ceiling and the evaluator's ceiling are compared
- THEN they are identical, so no design is admitted that then cannot verify

#### Scenario: Misdeclaration within the domain overlap earns nothing

- GIVEN a reading of 0.99 declared as `percent_0_100`
- WHEN the explicit ceiling is computed
- THEN it is 0.01, the same ceiling an honest `unit_interval` declaration would receive
- AND the misdeclaration buys no wider window than the honest declaration, because 0.99 lies inside BOTH domains (the "domain overlap")

#### Scenario: Misdeclaration just outside the overlap still earns width (disclosed residual, out of scope)

- GIVEN a reading of 1.01 declared as `percent_0_100` with an explicit tolerance of 1.0
- WHEN the explicit ceiling is computed
- THEN it is 1.0, because no narrower codebase-owned domain contains 1.01, so the earned width term falls back to the declared domain's own width
- AND this is NOT a defect this change closes: the stated reading is itself a declaration, and nothing checks it against reality; closing it further would require inferring the reading's true family from magnitude alone, the heuristic obs #3352 already refuted

#### Scenario: A reading outside the overlap keeps its declared width

- GIVEN a reading of 70.0 declared as `percent_0_100`, contained by no narrower domain
- WHEN the explicit ceiling is computed
- THEN it is 1.0, unchanged

#### Scenario: A negative correlation keeps its declared width

- GIVEN a reading of -0.5 declared as `correlation`, contained only by `[-1, 1]`
- WHEN the explicit ceiling is computed
- THEN it is 0.02, unchanged

#### Scenario: The earned term can never widen a ceiling

- GIVEN any scale kind and any reading
- WHEN the ceiling is computed with the earned width term
- THEN it is less than or equal to the ceiling the declared width term alone would produce

### Requirement: Verdict Monotonicity Under a Stricter Clamp

Any change that can only SHRINK the set of bars matching an acceptance example MUST NOT make a previously non-refuted example become `REFUTED`. `ExampleVerdict.REFUTED` requires a matching CONTRADICTING bar, and a subset of the previous matches cannot contain a bar the superset lacked. This is the safety-relevant half of the contract and MUST hold unconditionally.

A `REFUTED -> VERIFIED` transition IS permitted and is INTENDED. A tolerance defines the SCOPE of an acceptance example's claim, so a bar outside that window is addressed by the claim in neither direction: it MUST NOT count as evidence against the claim any more than it counts for it. A bar dropped by a stricter clamp MUST therefore be removed from BOTH roles. Verdicts MUST remain a pure function of the design and the observed records, and MUST NOT depend on the history of previous ceilings.

#### Scenario: Stricter clamp never creates a refutation

- GIVEN a design whose only matching bar AGREES with its expectation under a retired wider ceiling
- WHEN the same design and bar are evaluated under a stricter ceiling that drops the bar
- THEN the verdict is `NOT_OBSERVED` and is never `REFUTED`

#### Scenario: Stricter clamp may verify a previously refuted design

- GIVEN a design evaluated over two bars, one contradicting and one agreeing, both matching under a retired wider ceiling and therefore `REFUTED`
- WHEN a stricter ceiling drops only the contradicting bar
- THEN the verdict is `VERIFIED` and the design becomes mintable

#### Scenario: A dropped bar is evidence for neither side

- GIVEN the contradicting bar alone under the stricter ceiling
- WHEN the design is evaluated
- THEN the verdict is `NOT_OBSERVED`, proving the bar was removed from both roles

### Requirement: Minting Requires Non-Singleton Positive Evidence

`freeze_and_mint()` MUST reject a design unless at least one acceptance example whose verdict is `VERIFIED` rests on two or more matching bars. One matching bar cannot distinguish the declared rule firing from a coincidence on a single bar; two is the smallest count that requires the declared behaviour to repeat.

Matching bars MUST be counted as DISTINCT `bar_time` values, never as a raw count of matched `SIGNAL_EVAL` records (fix round 1, Judgment Day FIX 1). `EvaluationTiming.TICK` is a legal `evaluate_on` value whose anti-lookahead check is an explicit no-op, so an honest tick design can legitimately emit multiple `SIGNAL_EVAL` records for the same bar; counting records rather than bars would let such a design clear the floor on repeated ticks of a single bar. A matched sequence with no resolvable `bar_time` MUST be DROPPED from the count (fix round 2, Judgment Day round 2 — fix round 1 mandated the opposite, on inverted reasoning). Because this count is only ever compared against the minimum as a LOWER BOUND, over-counting is the permissive direction and would let an evaluation with empty or incomplete records clear the floor on unresolvable sequences alone; under-counting can only cause a rejection or a repair, which is fail closed.

This rule MUST live in the minting gate AND in `rtb.flow.generation`'s bounded-generation loop's own SEMANTIC stage (fix round 1, Judgment Day FIX 2): a `VERIFIED` outcome that does not clear the evidence floor MUST be treated as repair-worthy by the generation loop, exactly like `REFUTED`/`INCONCLUSIVE`, rather than proceeding to a `GENERATED` success that `freeze_and_mint` would then refuse to mint. Both call sites MUST share one predicate rather than maintaining independent copies of the rule. The verdict lattice, `ExampleVerdict`, `SemanticOutcome` and `verify_semantic()`'s advisory outcome MUST all be unchanged. The rule MUST run AFTER the existing `REFUTED`/`INCONCLUSIVE`/`NOT_APPLICABLE` rejection at both call sites, so a design failing that check MUST still report that check's own reason.

Both `verify_semantic()` and `freeze_and_mint()` MUST report per-example matched DISTINCT-bar counts in their payloads, for every example rather than only verified ones, so thin evidence is visible during advisory triage. This addition MUST be additive: no existing payload key changes name, type or meaning.

#### Scenario: Minting refused on singleton evidence

- GIVEN a design whose only `VERIFIED` acceptance example matched exactly one bar
- WHEN `freeze_and_mint` runs
- THEN it rejects at stage `semantic`, mints nothing, and reports the per-example matched-bar counts

#### Scenario: Minting accepted on repeated evidence

- GIVEN a design whose `VERIFIED` acceptance example matched two bars
- WHEN `freeze_and_mint` runs
- THEN the evidence floor does not reject it

#### Scenario: One repeated example carries a singleton example

- GIVEN a design with one `VERIFIED` example matching one bar and another `VERIFIED` example matching two
- WHEN `freeze_and_mint` runs
- THEN the evidence floor does not reject it

#### Scenario: The floor never pre-empts an outcome rejection

- GIVEN a design whose semantic outcome is `REFUTED`
- WHEN `freeze_and_mint` runs
- THEN the rejection reports the outcome rejection, not the evidence floor

#### Scenario: Advisory verification stays advisory

- GIVEN a design whose only `VERIFIED` example matched one bar
- WHEN `verify_semantic` runs
- THEN it reports outcome `VERIFIED` unchanged, alongside the per-example matched-bar counts

#### Scenario: A tick design's repeated evaluation of one bar does not clear the floor

- GIVEN a `TICK`-mode design whose only `VERIFIED` acceptance example matched two `SIGNAL_EVAL` records that share the same `bar_time`
- WHEN `freeze_and_mint` runs
- THEN it rejects at stage `semantic`, because the two matched records resolve to exactly one distinct bar

#### Scenario: The generation loop's semantic gate agrees with the mint gate

- GIVEN a design whose only `VERIFIED` acceptance example matches a single bar on every generation attempt
- WHEN `rtb.flow.generation`'s bounded-generation loop runs
- THEN the loop treats the attempt as repair-worthy, exactly like `REFUTED`/`INCONCLUSIVE`, and never reports `GENERATED` success for it

### Requirement: Pre-Change Stored Designs Remain Constructible on Read-Back

A stored design MUST remain constructible and evaluable after a ceiling change, and no example that was not previously `REFUTED` may become `REFUTED` on read-back.

For a ceiling that does not shrink uniformly, that guarantee MUST rest on the admission gate rather than on a claim of uniform tightening. Where a new ceiling is WIDER than the one in force when a design was admitted, the design's stored explicit tolerance was already bounded by the OLD ceiling, and the effective tolerance is `min(explicit, ceiling)` — so the effective window MUST be unchanged there, never widened.

(Added by change `flow-zero-centered-magnitude-aware`. Its first draft justified read-back safety by calling the change "a strictly-tightening clamp" and citing the existing monotonicity property. That was the right conclusion from the wrong premise: above roughly `|reading| = 50` the new `zero_centered` ceiling RISES from the old flat 0.1 to as much as 1.0. A blind judge caught it. The real guarantee is the gate lemma stated above, and it is now pinned by test rather than asserted in prose.)

#### Scenario: a design admitted under a lower ceiling does not widen

- GIVEN a stored design whose explicit tolerance was bounded by the ceiling in force at registration
- AND a reading where the new ceiling is higher than that old ceiling
- WHEN the effective tolerance is computed
- THEN it equals the stored explicit tolerance, exactly as before

#### Scenario: the widened region genuinely exists

- GIVEN the new ceiling formula
- THEN there is at least one reading at which it exceeds the old flat value, so the guarantee above is not vacuously true

### Requirement: Optional Reserved `exit` Key Parses to a Backward-Compatible Tri-State

`extract_signal_evals()` MUST recognize an OPTIONAL reserved SIGNAL_EVAL payload key `exit`, distinct from the mandatory `_RESERVED_SIGNAL_EVAL_KEYS`, and extract it to `SignalEvalRecord.exit_reported: bool | None`. Present `exit=0` MUST parse to `False`; present `exit=1` MUST parse to `True`; the key ABSENT MUST parse to `None`; any other present value MUST raise `DiagnosticParseError`. The key MUST NOT fall into `conditions`. Every diagnostic-log fixture predating this change MUST continue to parse unchanged.

The key's meaning is scoped to the RECORD, never to the whole bar: it states what had happened **at the moment the Expert wrote this record**, not what the bar eventually settled into. `exit=0` therefore means "no release had occurred yet when this line was emitted" and MUST NOT be read as "no release occurred on this bar". Nothing in this contract pins WHERE in a bar an Expert emits its record — `Signal_Log` is a generic string emitter and the emission point is the generated Expert's own choice — so the two readings genuinely differ for any design whose actions span the bar, such as one that retries an order the broker refused. That is a real and measured case, not a hypothetical: a design whose close was refused at the session boundary and succeeded on a later retry inside the same bar correctly emits `exit=0`.

Consequences an author MUST work with rather than around:

- An `expected_exit` assertion is an assertion about the RECORD, and an author MUST narrow the example until it claims only that. The supported way is an ordinary (non-reserved) condition key of the Expert's own — `conditions` is free-form, so no further reserved vocabulary is needed. (An Expert may also choose to emit its record only after the bar's actions have settled, which makes the two readings coincide. That is an authoring option, NOT a requirement: nothing observes where an Expert emits, so this specification does not impose what it cannot check.)
- A refutation arising from this timing is CORRECT, not a false positive: the design claimed something wider than the record supports.

#### Scenario: exit reports the record's moment, not the bar's outcome

- GIVEN a design whose close is refused at the bar's first tick and succeeds on a retry later within the same bar
- WHEN that bar's SIGNAL_EVAL record is emitted before the retry lands
- THEN `exit_reported` is `False`
- AND an `expected_exit=True` example matching that bar is REFUTED
- AND that refutation is correct, because the assertion was about the record and the record is accurate

#### Scenario: exit=1 parses to True

- GIVEN a SIGNAL_EVAL payload carrying `exit=1`
- WHEN it is parsed
- THEN `exit_reported` is `True`

#### Scenario: exit=0 parses to False

- GIVEN a SIGNAL_EVAL payload carrying `exit=0`
- WHEN it is parsed
- THEN `exit_reported` is `False`

#### Scenario: Absent key parses cleanly as not-stated

- GIVEN a SIGNAL_EVAL payload with no `exit` key
- WHEN it is parsed
- THEN parsing succeeds and `exit_reported` is `None`

#### Scenario: Malformed exit value fails closed

- GIVEN a SIGNAL_EVAL payload carrying `exit=maybe`
- WHEN it is parsed
- THEN `DiagnosticParseError` is raised

#### Scenario: Every stored diagnostic-log fixture still parses unchanged

- GIVEN every diagnostic-log fixture that predates this change (none containing an `exit` key)
- WHEN each is parsed via `extract_signal_evals()`
- THEN parsing succeeds exactly as before and every resulting record's `exit_reported` is `None`

### Requirement: Exit Verdict Is Fail-Closed — Absence Is Evidence For Neither Side

`_verdict_for_matches()` MUST treat a matching record whose `exit_reported` is PRESENT and contradicts `example.expected_exit` as refuting the example, exactly like the existing long/short contradiction check. When `expected_exit` is declared and every matching record's `exit_reported` is `None` (absent), the verdict MUST be a neither-verifying-nor-refuting outcome (`ExampleVerdict.EXIT_UNOBSERVED`), never `VERIFIED`. Absence of counter-evidence MUST NEVER be treated as evidence for the claim.

#### Scenario: A contradicting exit reading refutes

- GIVEN a matching record whose `exit_reported` is `False` and an example declaring `expected_exit=True`
- WHEN the verdict is computed
- THEN it is `REFUTED`

#### Scenario: Exit key absent on every matching record neither verifies nor refutes

- GIVEN an example declaring `expected_exit` and every matching record's `exit_reported` is `None`
- WHEN the verdict is computed
- THEN it is `EXIT_UNOBSERVED`, never `VERIFIED` and never `REFUTED`

#### Scenario: An agreeing exit reading is eligible evidence

- GIVEN at least one matching record whose `exit_reported` agrees with `expected_exit`, and no matching record contradicts it
- WHEN the verdict is computed
- THEN it is `VERIFIED`

#### Scenario: The measured D1 overstay episode now refutes

- GIVEN the measured EURUSD D1 diagnostic log containing a position outliving its exit rule, and an `expected_exit` acceptance example matching that episode's bars
- WHEN semantic verification runs
- THEN the outcome is `REFUTED`, not `VERIFIED`

### Requirement: The Evidence Floor Counts Exit-Bearing Bars Only, Through the Shared Predicate

An `expected_exit`-only `VERIFIED` example MUST count toward `MINIMUM_VERIFIED_MATCHING_BARS`, but its count MUST be restricted to DISTINCT `bar_time` values among matching records whose `exit_reported` is present and agreeing — a condition-matching bar lacking `exit_reported` MUST NOT contribute to this count. `freeze_and_mint()` and `rtb.flow.generation`'s bounded-generation loop MUST continue to consult the ONE shared `reaches_the_evidence_floor()` predicate; this change MUST NOT introduce a second, independent copy of the rule (audit finding F8's contract).

#### Scenario: Exit-only evidence clears the floor on two exit-bearing bars

- GIVEN an `expected_exit`-only `VERIFIED` example resting on two distinct `bar_time`s whose matching records both carry an agreeing `exit_reported`
- WHEN `reaches_the_evidence_floor()` is evaluated
- THEN it returns `True`

#### Scenario: A condition-matching bar without the exit key does not count

- GIVEN an `expected_exit`-only `VERIFIED` example with one bar whose matching record carries an agreeing `exit_reported` and one other matching bar whose record has no `exit` key
- WHEN the floor count is computed
- THEN only the exit-bearing bar counts, and the floor is not cleared

#### Scenario: The generation loop agrees with the mint gate on exit-only evidence

- GIVEN a design whose only relevant evidence is one exit-bearing matching bar
- WHEN `rtb.flow.generation`'s bounded-generation loop runs
- THEN it treats the attempt as repair-worthy, exactly as `freeze_and_mint()` would reject it, via the same shared predicate

### Requirement: Every Declared Exit Claim Must Be Observed Before Mint

Minting MUST block when any declared `expected_exit` is `EXIT_UNOBSERVED`, despite other evidence. Generation MUST classify it repair-required through the shared predicate.

#### Scenario: One unobserved exit blocks mint

- GIVEN one `EXIT_UNOBSERVED` exit claim
- WHEN eligibility is evaluated
- THEN minting refuses and repair remains required

#### Scenario: Designs without exit claims retain existing rules

- GIVEN no declared exit claim
- WHEN eligibility is evaluated
- THEN existing evidence-floor rules apply
