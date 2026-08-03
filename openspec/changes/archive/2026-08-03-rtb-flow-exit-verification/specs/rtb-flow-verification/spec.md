# Delta for RTB Flow Verification

## ADDED Requirements

### Requirement: Optional Reserved `exit` Key Parses to a Backward-Compatible Tri-State

`extract_signal_evals()` MUST recognize an OPTIONAL reserved
SIGNAL_EVAL payload key `exit`, distinct from the mandatory
`_RESERVED_SIGNAL_EVAL_KEYS`, and extract it to
`SignalEvalRecord.exit_reported: bool | None`. Present `exit=0` MUST
parse to `False`; present `exit=1` MUST parse to `True`; the key
ABSENT MUST parse to `None`; any other present value MUST raise
`DiagnosticParseError`. The key MUST NOT fall into `conditions`. Every
diagnostic-log fixture predating this change MUST continue to parse
unchanged.

The key's meaning is scoped to the RECORD, never to the whole bar: it
states what had happened **at the moment the Expert wrote this record**,
not what the bar eventually settled into. `exit=0` therefore means "no
release had occurred yet when this line was emitted" and MUST NOT be
read as "no release occurred on this bar". Nothing in this contract
pins WHERE in a bar an Expert emits its record — `Signal_Log` is a
generic string emitter and the emission point is the generated Expert's
own choice — so the two readings genuinely differ for any design whose
actions span the bar, such as one that retries an order the broker
refused. That is a real and measured case, not a hypothetical: a design
whose close was refused at the session boundary and succeeded on a
later retry inside the same bar correctly emits `exit=0`.

Consequences an author MUST work with rather than around:

- An `expected_exit` assertion is an assertion about the RECORD, and
  an author MUST narrow the example until it claims only that. The
  supported way is an ordinary (non-reserved) condition key of the
  Expert's own — `conditions` is free-form, so no further reserved
  vocabulary is needed. (An Expert may also choose to emit its record
  only after the bar's actions have settled, which makes the two
  readings coincide. That is an authoring option, NOT a requirement:
  nothing observes where an Expert emits, so this specification does
  not impose what it cannot check.)
- A refutation arising from this timing is CORRECT, not a false
  positive: the design claimed something wider than the record supports.

#### Scenario: exit reports the record's moment, not the bar's outcome
- GIVEN a design whose close is refused at the bar's first tick and
  succeeds on a retry later within the same bar
- WHEN that bar's SIGNAL_EVAL record is emitted before the retry lands
- THEN `exit_reported` is `False`
- AND an `expected_exit=True` example matching that bar is REFUTED
- AND that refutation is correct, because the assertion was about the
  record and the record is accurate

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
- GIVEN every diagnostic-log fixture that predates this change (none
  containing an `exit` key)
- WHEN each is parsed via `extract_signal_evals()`
- THEN parsing succeeds exactly as before and every resulting
  record's `exit_reported` is `None`

### Requirement: Exit Verdict Is Fail-Closed — Absence Is Evidence For Neither Side

`_verdict_for_matches()` MUST treat a matching record whose
`exit_reported` is PRESENT and contradicts `example.expected_exit` as
refuting the example, exactly like the existing long/short
contradiction check. When `expected_exit` is declared and every
matching record's `exit_reported` is `None` (absent), the verdict MUST
be a neither-verifying-nor-refuting outcome
(`ExampleVerdict.EXIT_UNOBSERVED`), never `VERIFIED`. Absence of
counter-evidence MUST NEVER be treated as evidence for the claim.

#### Scenario: A contradicting exit reading refutes
- GIVEN a matching record whose `exit_reported` is `False` and an
  example declaring `expected_exit=True`
- WHEN the verdict is computed
- THEN it is `REFUTED`

#### Scenario: Exit key absent on every matching record neither verifies nor refutes
- GIVEN an example declaring `expected_exit` and every matching
  record's `exit_reported` is `None`
- WHEN the verdict is computed
- THEN it is `EXIT_UNOBSERVED`, never `VERIFIED` and never `REFUTED`

#### Scenario: An agreeing exit reading is eligible evidence
- GIVEN at least one matching record whose `exit_reported` agrees with
  `expected_exit`, and no matching record contradicts it
- WHEN the verdict is computed
- THEN it is `VERIFIED`

#### Scenario: The measured D1 overstay episode now refutes
- GIVEN the measured EURUSD D1 diagnostic log containing a position
  outliving its exit rule, and an `expected_exit` acceptance example
  matching that episode's bars
- WHEN semantic verification runs
- THEN the outcome is `REFUTED`, not `VERIFIED`

### Requirement: The Evidence Floor Counts Exit-Bearing Bars Only, Through the Shared Predicate

An `expected_exit`-only `VERIFIED` example MUST count toward
`MINIMUM_VERIFIED_MATCHING_BARS`, but its count MUST be restricted to
DISTINCT `bar_time` values among matching records whose
`exit_reported` is present and agreeing — a condition-matching bar
lacking `exit_reported` MUST NOT contribute to this count.
`freeze_and_mint()` and `rtb.flow.generation`'s bounded-generation
loop MUST continue to consult the ONE shared
`reaches_the_evidence_floor()` predicate; this change MUST NOT
introduce a second, independent copy of the rule (audit finding F8's
contract).

#### Scenario: Exit-only evidence clears the floor on two exit-bearing bars
- GIVEN an `expected_exit`-only `VERIFIED` example resting on two
  distinct `bar_time`s whose matching records both carry an agreeing
  `exit_reported`
- WHEN `reaches_the_evidence_floor()` is evaluated
- THEN it returns `True`

#### Scenario: A condition-matching bar without the exit key does not count
- GIVEN an `expected_exit`-only `VERIFIED` example with one bar whose
  matching record carries an agreeing `exit_reported` and one other
  matching bar whose record has no `exit` key
- WHEN the floor count is computed
- THEN only the exit-bearing bar counts, and the floor is not cleared

#### Scenario: The generation loop agrees with the mint gate on exit-only evidence
- GIVEN a design whose only relevant evidence is one exit-bearing
  matching bar
- WHEN `rtb.flow.generation`'s bounded-generation loop runs
- THEN it treats the attempt as repair-worthy, exactly as
  `freeze_and_mint()` would reject it, via the same shared predicate
