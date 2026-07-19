# backtest-single-run Specification

## Purpose

Builds a tester-section-only terminal `.ini` and EA `.set`, launches one backtest via the guarded process runner, and verifies a report was produced. Never a live-trading configuration.

## Requirements

### Requirement: Generated Config Contains Tester Section Only

The config generator MUST emit an `.ini` containing only the `[Tester]` section (and required non-trading terminal bootstrap keys); it MUST NOT emit any live-trading, account-login, or auto-trading-enable configuration.

#### Scenario: no live-trading keys present

- GIVEN a backtest request with symbol, period, EA, and date range
- WHEN the config generator builds the `.ini`
- THEN the resulting file contains a `[Tester]` section and no login/password/auto-trading keys

### Requirement: Backtest Request Passes Through the Launch Guard

Every backtest launch MUST be authorized by `tester-launch-guard` before terminal64.exe is invoked.

#### Scenario: guard refusal blocks backtest

- GIVEN a backtest request targeting a non-`research` terminal
- WHEN the backtest flow runs
- THEN the guard refuses and terminal64.exe is never launched

### Requirement: Successful Run Verifies a Report Was Produced

On process completion, the flow MUST verify the expected report file exists in the job's isolated working directory before reporting success.

#### Scenario: report verified present

- GIVEN a fake launcher that exits 0 and writes the expected report file
- WHEN the backtest flow runs
- THEN the result reports success only after confirming the report file exists

#### Scenario: exit 0 but missing report is a failure

- GIVEN a fake launcher that exits 0 but writes no report file
- WHEN the backtest flow runs
- THEN the result reports failure, not success

### Requirement: `.set` Reflects Only the Requested EA Inputs

The `.set` file generator MUST write only the EA input parameters supplied in the request, with no injected trading-account or execution parameters.

#### Scenario: set file matches requested inputs

- GIVEN a backtest request with a specific EA input parameter map
- WHEN the `.set` generator runs
- THEN the resulting `.set` file contains exactly those input keys/values
