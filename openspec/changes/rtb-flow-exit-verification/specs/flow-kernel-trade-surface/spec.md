# Delta for Flow Kernel Trade Surface

## MODIFIED Requirements

### Requirement: Exit Signal Vocabulary Stays Unchanged (Non-Goal)

The system MUST NOT alter `SignalDecision` (remains `none | long |
short`). A bar on which the EA closes a position via
`Trade_CloseAllOwn` MUST still evaluate to `signal=none` — closing a
position is never itself a fourth `SignalDecision` value.

(Previously: this requirement ALSO stated "or add an exit-expectation
field to `AcceptanceExample`" and that a closing bar's `SIGNAL_EVAL`
line carries "no exit-specific field ... present or expected." Change
`rtb-flow-exit-verification` supersedes ONLY that half — see the ADDED
`AcceptanceExample.expected_exit` field and the optional reserved
`exit` SIGNAL_EVAL key under the `rtb-flow-authoring` and
`rtb-flow-verification` deltas of that change. The `SignalDecision`
half stated above is retained verbatim and unaffected.)

#### Scenario: A closing bar's SignalDecision is unaffected by the new exit field

- GIVEN a generated EA calls `Trade_CloseAllOwn(ctx)` on a bar and its
  `SIGNAL_EVAL` line now carries `exit=1`
- WHEN that bar's diagnostic line is parsed
- THEN `signal` is `none`, exactly as before the `exit` key existed
- AND the `exit` key's presence never creates or implies a fourth
  `SignalDecision` value

#### Scenario: SignalDecision vocabulary is unchanged

- GIVEN the change has landed
- WHEN `SignalDecision` is diffed against `main`
- THEN it still has exactly three members: `none`, `long`, `short`
