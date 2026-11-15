# Verify an EA's lifecycle, not just its entries

Before relying on a strategy verification, derive scenarios from the approved
interpretation and check both actions and no-action boundaries. Use hypothetical
inputs when preparing examples; do not present them as measured results.

## Scenario matrix

| Scenario | Check |
| --- | --- |
| Entry | An eligible signal can enter, and the declared position limit holds. |
| Held exit and reversal | With a position open, the exit is evaluated; an opposite setup follows the approved close-and-rearm rules. |
| Expiry | Test the last valid bar and the first expired bar, including a price trigger at the boundary. |
| Invalidation | An adverse condition cancels an armed entry before it can dispatch. |
| Concurrent events | Check the specified precedence when a new bar, exit, invalidation and trigger coincide. |
| Missing data | Failed required reads do not authorize a stale decision or dispatch. |
| Refused or uncertain operation | Check the result and resulting book before allowing further actions; do not infer a fill or flatness from a request alone. |

Adapt the matrix to the strategy. Include ordinary intra-bar operation and a
position that disappears through its protective stop when those behaviors apply.
The matrix is guidance, not a new automatic gate.

## Evidence and its limits

Use existing acceptance examples, including `expected_exit` where appropriate,
to express observable exit expectations. An absent exit observation cannot verify
an exit expectation. The `exit` value describes the record's observation point,
not necessarily the entire bar. EA-authored telemetry is self-reported: it does
not independently prove that the broker executed a close.

Static checks and source-contract tests can identify constrained source shapes,
but cannot establish arbitrary control flow or native execution. Native
compilation and controlled execution are separate evidence; broker behavior and
production readiness require their own authorized validation. Verification runs
check behavior, not economic performance or profitability. Preserve prior
results without treating them as proof that a corrected strategy was evaluated.
