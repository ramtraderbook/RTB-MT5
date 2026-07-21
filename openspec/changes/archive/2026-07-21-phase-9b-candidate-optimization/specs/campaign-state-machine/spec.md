# Delta for Campaign State Machine

## MODIFIED Requirements

### Requirement: Only Table-Defined Transitions Succeed

A single transition table is the sole source of truth for legality for every edge except the write-once-locked edges below. Any transition (candidate or campaign) absent from the table, or attempted from a terminal state, MUST be rejected with an explicit error and MUST NOT mutate state. Six targets are refused by `machine.transition()` unconditionally, before any table lookup: `OUT_OF_SAMPLE_PASSED` (writable only via `record_oos_result()`), `OPTIMIZED` (writable only via the optimization gate, `optimization-gate` — including its own `OPTIMIZED -> OPTIMIZED` self-loop for multi-pass), `WALK_FORWARD_PASSED` (writable only via the walk-forward gate, `walk-forward-robustness`), `SENSITIVITY_PASSED` (writable only via the sensitivity gate, `parameter-sensitivity-robustness`), `MONTE_CARLO_PASSED` (writable only via the Monte Carlo gate, `monte-carlo-robustness`), and `APPROVED_FOR_DEMO` (writable only via the approved-package freeze gate, `approved-package-freezing`). A `target_state` of any of these six MUST raise a typed error and MUST NOT mutate state, regardless of what the transition table would otherwise permit. `OPTIMIZED` shares the same `RobustnessGateWriteOnceViolationError` family as the three robustness targets, since it is likewise gate-guarded, evidence-first, write-once-per-pass.
(Previously: `OPTIMIZED` was table-permitted and reachable via a bare `transition()` call with zero optimizer evidence — the 9b bare-stamp edge.)

#### Scenario: Legal transition succeeds
- GIVEN a candidate in `COMPILED`
- WHEN its smoke test executes and passes
- THEN it moves to `SMOKE_TEST_PASSED`

#### Scenario: Illegal skip transition rejected
- GIVEN a candidate in `GENERATED`
- WHEN a direct transition to `BACKTESTED` is requested (skipping COMPILED/SMOKE_TEST_PASSED)
- THEN the request is rejected with an explicit error and the candidate remains `GENERATED`

#### Scenario: Transition from a terminal state rejected
- GIVEN a candidate in `APPROVED_FOR_DEMO`
- WHEN any further transition is requested
- THEN it is rejected and the state is unchanged

#### Scenario: APPROVED_FOR_DEMO refused via bare transition()
- GIVEN a candidate in `MONTE_CARLO_PASSED`
- WHEN `machine.transition()` is called directly with `target_state=APPROVED_FOR_DEMO`, bypassing the freeze gate
- THEN it raises a typed error before any table lookup, no state or `transition_log` row is written, and the candidate remains `MONTE_CARLO_PASSED`

#### Scenario: Robustness PASSED targets refused via bare transition()
- GIVEN a candidate in `OUT_OF_SAMPLE_PASSED`, `WALK_FORWARD_PASSED`, or `SENSITIVITY_PASSED` respectively
- WHEN `machine.transition()` is called directly with `target_state` set to `WALK_FORWARD_PASSED`, `SENSITIVITY_PASSED`, or `MONTE_CARLO_PASSED` (matching each prior state), bypassing the corresponding gate
- THEN it raises `RobustnessGateWriteOnceViolationError` before any table lookup, no state or `transition_log` row is written, and the candidate remains at its prior state

#### Scenario: OPTIMIZED refused via bare transition(), including the self-loop
- GIVEN a candidate in `BACKTESTED`, or already in `OPTIMIZED` seeking a second pass
- WHEN `machine.transition()` is called directly with `target_state=OPTIMIZED`, bypassing `evaluate_optimization_gate()`
- THEN it raises `RobustnessGateWriteOnceViolationError` before any table lookup, no state or `transition_log` row is written, and the candidate remains at its prior state
