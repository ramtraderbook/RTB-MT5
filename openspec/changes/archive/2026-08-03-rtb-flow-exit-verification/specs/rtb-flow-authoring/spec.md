# Delta for RTB Flow Authoring

## ADDED Requirements

### Requirement: Design Contract Supports an Optional Exit Expectation

The `AcceptanceExample` contract MUST accept an additive, optional
`expected_exit: bool | None` field. `expected_exit` set without
`conditions` MUST be rejected as meaningless, mirroring the existing
consistency rule for `expected_long_signal`/`expected_short_signal`;
`conditions` set with none of `expected_long_signal`,
`expected_short_signal`, or `expected_exit` set MUST likewise be
rejected. `exit` MUST be refused as a `conditions` key name, mirroring
the existing reserved `end` refusal — a condition literally named
`exit` would validate at construction and then be permanently
unverifiable against the reserved SIGNAL_EVAL key of the same name.

#### Scenario: expected_exit without conditions is rejected
- GIVEN an `AcceptanceExample` construction with `expected_exit=True`
  and `conditions=None`
- WHEN it is constructed
- THEN construction raises a validation error

#### Scenario: conditions with only expected_exit set is valid
- GIVEN an `AcceptanceExample` with `conditions` set and
  `expected_exit=True`, `expected_long_signal=None`,
  `expected_short_signal=None`
- WHEN it is constructed
- THEN construction succeeds

#### Scenario: exit is refused as a condition key at REGISTRATION, never at construction
- GIVEN an `AcceptanceExample` with `conditions={"exit": 1.0}`
- WHEN it is constructed
- THEN construction SUCCEEDS, because construction is also the read-back
  path and a stored design that already carried the key must stay
  loadable — `design_json` is write-once, so a construction-time refusal
  would brick such a row with no repair path
- AND WHEN the design carrying it is submitted to
  `validate_strategy_design_for_registration`
- THEN registration is refused, naming the key and stating that the
  remedy is renaming the condition

#### Scenario: Pre-change stored designs remain constructible
- GIVEN a stored design's `design_json` predates `expected_exit` and
  never carries it
- WHEN it is loaded via `StrategyDesign.model_validate_json`
- THEN construction succeeds and no `expected_exit` validator raises

### Requirement: `EXIT_EXPECTATION_UNREFERENCED` Static Check Gates Unfulfillable Exit Declarations

`run_static_checks()` MUST raise a FAIL-severity
`EXIT_EXPECTATION_UNREFERENCED` finding when a design declares any
acceptance example with `expected_exit` set and the generated
source's comment-free view never references the `exit` key. This
mirrors the shape-only, presence-not-dataflow spirit of
`PARAM_UNREFERENCED` (never dataflow analysis). A design with no
`expected_exit` examples MUST NOT trigger this check.

#### Scenario: Declared exit expectation with no source reference fails
- GIVEN a design with an acceptance example declaring `expected_exit`
  and source that never emits the `exit` key
- WHEN `run_static_checks()` runs
- THEN it reports a FAIL-severity `EXIT_EXPECTATION_UNREFERENCED`
  finding

#### Scenario: Declared exit expectation with a source reference passes
- GIVEN the same design with source that references the `exit` key
- WHEN `run_static_checks()` runs
- THEN no `EXIT_EXPECTATION_UNREFERENCED` finding is reported

#### Scenario: No exit expectation means the check never fires
- GIVEN a design with no `expected_exit` example
- WHEN `run_static_checks()` runs
- THEN `EXIT_EXPECTATION_UNREFERENCED` never appears in the findings
