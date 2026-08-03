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
