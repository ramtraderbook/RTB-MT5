# Delta for Web API

## MODIFIED Requirements

### Requirement: Read Endpoints Are Strictly Read-Only

Read endpoints MUST NOT mutate state. Sanctioned mutations SHALL be limited to campaign creation, audit execution, next-start binding, drive-job creation, and confined bundle export; none may edit pins, evidence, frozen rows, or baselines.

(Previously: workflow mutations beyond campaign creation and audit execution were absent.)

#### Scenario: Reads remain mutation-free
- GIVEN persisted workflow data
- WHEN a list or detail route is called
- THEN stored data is returned without mutation

#### Scenario: Mutation boundary
- GIVEN the registered routes
- WHEN inspected
- THEN no evidence, pin, package-row, or baseline edit exists

## ADDED Requirements

### Requirement: Safety boundaries

Workflow actions MUST preserve loopback and no-trade guarantees, use closed arguments, avoid `rtb.tester` imports, and MUST NOT kill discovered processes.

#### Scenario: Structural scan
- GIVEN the workflow API
- WHEN scanned
- THEN no tester import, arbitrary command, order capability, or process-kill surface exists
