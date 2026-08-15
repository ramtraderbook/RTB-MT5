# Delta for Approved Package Freezing

## MODIFIED Requirements

### Requirement: Missing-Evidence Guard Fails Closed

The freeze gate MUST fail closed with a typed error and no mutation unless OOS, true walk-forward, sensitivity, Monte Carlo, causal validation, statistical sufficiency, tester-profile conformance, and dataset-consumption evidence all exist and pass conclusively. Legacy or unavailable evidence MUST NOT be projected as passing.

(Previously: approval required only the four OOS, walk-forward, sensitivity, and Monte Carlo pass rows.)

#### Scenario: Required evidence is missing

- GIVEN any required evidence record or conclusive pass is absent
- WHEN the freeze gate is evaluated
- THEN no package is written and the candidate does not reach `APPROVED_FOR_DEMO`

#### Scenario: Missing OOS evidence rejected

- GIVEN no conclusive passing OOS result exists
- WHEN the freeze gate is evaluated
- THEN it raises a typed error and performs no mutation

#### Scenario: Missing walk-forward evidence rejected

- GIVEN no conclusive true walk-forward result exists
- WHEN the freeze gate is evaluated
- THEN it raises a typed error and performs no mutation

#### Scenario: Missing sensitivity evidence rejected

- GIVEN no passing sensitivity result exists
- WHEN the freeze gate is evaluated
- THEN it raises a typed error and performs no mutation

#### Scenario: Missing Monte Carlo evidence rejected

- GIVEN no passing Monte Carlo result exists
- WHEN the freeze gate is evaluated
- THEN it raises a typed error and performs no mutation

#### Scenario: Complete evidence passes

- GIVEN every required record is conclusive, passing, and bound to the same candidate and profile
- WHEN the freeze gate is evaluated
- THEN normal atomic package creation may proceed

## ADDED Requirements

### Requirement: Complete Reproducible Manifest

The immutable manifest MUST include original instruction/hash, normalized request, design, contract/template versions, provider metadata when supplied, source/binary hashes, parameters by stage, tester profile and effective receipts, dataset identities, every trial and total search cost, robustness configuration, and relevant runtime/dependency versions.

#### Scenario: Manifest replay comparison

- GIVEN a frozen package is inspected later
- WHEN its manifest is validated
- THEN every decision-driving input and evidence identity is available without consulting mutable defaults
