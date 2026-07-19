# ea-compilation Specification

## Purpose

Compiles a `.mq5` Expert Advisor to `.ex5` via MetaEditor, routed through the launch guard and process control runner.

## Requirements

### Requirement: Compile Request Passes Through the Launch Guard

Every compile request MUST be authorized by `tester-launch-guard` before MetaEditor is invoked.

#### Scenario: guard refusal blocks compile

- GIVEN a compile request targeting an `audit_readonly` terminal
- WHEN the compile flow runs
- THEN the guard refuses and MetaEditor is never launched

### Requirement: Successful Compile Produces a Verified `.ex5`

On success, the compile flow MUST verify the expected `.ex5` file exists at the expected output path before reporting success.

#### Scenario: ex5 verified present

- GIVEN a `.mq5` source and a fake launcher that writes a valid `.ex5` and exits 0
- WHEN the compile flow runs
- THEN the result reports success only after confirming the `.ex5` file exists

#### Scenario: exit 0 but missing ex5 is a failure

- GIVEN a fake launcher that exits 0 but does not produce the expected `.ex5`
- WHEN the compile flow runs
- THEN the result reports failure, not success, because output verification failed

### Requirement: Compile Errors Are Surfaced From Logs

The compile flow MUST parse MetaEditor's log output for compile errors/warnings and include them in the result when compilation fails.

#### Scenario: compile error extracted from log

- GIVEN a fake launcher producing a MetaEditor log containing an error line
- WHEN the compile flow runs and compilation fails
- THEN the result includes the extracted error message(s) from the log
