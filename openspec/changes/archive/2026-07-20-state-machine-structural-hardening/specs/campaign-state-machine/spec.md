# Delta for Campaign State Machine

## MODIFIED Requirements

### Requirement: Only Table-Defined Transitions Succeed

A single transition table is the sole source of truth for legality for every edge except the write-once-locked edges below. Any transition (candidate or campaign) absent from the table, or attempted from a terminal state, MUST be rejected with an explicit error and MUST NOT mutate state. Five targets are refused by `machine.transition()` unconditionally, before any table lookup: `OUT_OF_SAMPLE_PASSED` (writable only via `record_oos_result()`), `WALK_FORWARD_PASSED` (writable only via the walk-forward gate, `walk-forward-robustness`), `SENSITIVITY_PASSED` (writable only via the sensitivity gate, `parameter-sensitivity-robustness`), `MONTE_CARLO_PASSED` (writable only via the Monte Carlo gate, `monte-carlo-robustness`), and `APPROVED_FOR_DEMO` (writable only via the approved-package freeze gate, `approved-package-freezing`). A `target_state` of any of these five MUST raise a typed error and MUST NOT mutate state, regardless of what the transition table would otherwise permit. The three robustness targets share one error type, `RobustnessGateWriteOnceViolationError` (a `CampaignError` subclass), distinguishing them from the OOS/freeze refusals while keeping each gate the sole path to its own state.
(Previously: only `OUT_OF_SAMPLE_PASSED` and `APPROVED_FOR_DEMO` were refused unconditionally; `WALK_FORWARD_PASSED`, `SENSITIVITY_PASSED`, and `MONTE_CARLO_PASSED` were table-permitted and reachable via a bare `transition()` call with zero gate evidence.)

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

## ADDED Requirements

### Requirement: RAISE Messages Are Single String Literals

A standing structural test MUST scan `backend/src/rtb/storage/schema.py` and assert that no `RAISE(` call contains a `||` string-concatenation operator, since SQLite versions below 3.47 do not accept a concatenation expression as `RAISE()`'s message argument. Every `RAISE(...)` message in the schema, including migration 008's new triggers, MUST be a single string literal.

#### Scenario: Lint scan passes with zero violations
- GIVEN the current `schema.py` source, including migration 008's new triggers
- WHEN the RAISE-lint test scans every `RAISE(` occurrence for `||`
- THEN it finds zero violations and the test passes

### Requirement: Migration 008 Is Additive and Forward-Only

Migration 008 (`user_version` 7→8) MUST add only new triggers — the robustness-chain UPDATE/INSERT guards — with no new tables or columns. Migrations 001-007 MUST remain byte-identical (007 golden-pinned).

#### Scenario: Migration applied on top of migration 007
- GIVEN the migration-007 schema is present
- WHEN migration 008 runs
- THEN `user_version` becomes 8, the new triggers exist, and all prior tables, columns, and rows are unchanged
