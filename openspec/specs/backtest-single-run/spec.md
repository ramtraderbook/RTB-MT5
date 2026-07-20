# backtest-single-run Specification

## Purpose

Builds a tester-section-only terminal `.ini` and EA `.set`, launches one backtest via the guarded process runner, and verifies a report was produced. Never a live-trading configuration.

## Requirements

### Requirement: Numeric/Enum Fields Reject Invalid Runtime Values

The `deposit`, `leverage`, and `model` (tester model/account-type) parameters MUST be validated at runtime as strictly numeric (`deposit`, `leverage`) or a valid enum member (`model`); non-numeric or invalid values MUST be rejected before config generation. This structurally prevents string/CRLF injection through these fields, matching the existing control-character rejection applied to the string-typed fields.

#### Scenario: CRLF-injected deposit value rejected

- GIVEN a backtest request with `deposit="10000\r\nExtraKey=evil"`
- WHEN the request is validated
- THEN it is rejected with an explicit error before any `.ini` content is generated

#### Scenario: non-numeric leverage rejected

- GIVEN a backtest request with `leverage="abc"`
- WHEN the request is validated
- THEN it is rejected with an explicit error

#### Scenario: invalid model enum value rejected

- GIVEN a backtest request with a `model` value outside the valid tester-model enum
- WHEN the request is validated
- THEN it is rejected with an explicit error

#### Scenario: valid numeric/enum values pass through

- GIVEN a backtest request with `deposit=10000`, `leverage=100`, and a valid `model` enum value
- WHEN the request is validated
- THEN validation succeeds and config generation proceeds normally

### Requirement: Generated Config Contains Tester Section Only

The config generator MUST emit an `.ini` containing only the `[Tester]` section (and required non-trading terminal bootstrap keys); it MUST NOT emit any live-trading, account-login, or auto-trading-enable configuration.

#### Scenario: no live-trading keys present

- GIVEN a backtest request with symbol, period, EA, and date range
- WHEN the config generator builds the `.ini`
- THEN the resulting file contains a `[Tester]` section and no login/password/auto-trading keys

### Requirement: `Expert=` Is Relative To `MQL5\Experts`

The config generator MUST write the `.ini` `Expert=` value as a path relative to the terminal's `MQL5\Experts` directory, MUST NOT write an absolute filesystem path.

#### Scenario: Expert value is relative

- GIVEN a backtest request naming EA `RtbValidationEA` located at `<data_dir>\MQL5\Experts\RtbValidationEA.ex5`
- WHEN the config generator builds the `.ini`
- THEN `Expert=` is written as `RtbValidationEA` (or its relative subpath under `Experts`), not the absolute filesystem path

### Requirement: Job, Log, And Report Paths Handed To Tools Are Absolute

Every filesystem path passed to the terminal or MetaEditor process (job working directory, log file, and the `Report=` `.ini` key) MUST be an absolute path.

#### Scenario: absolute paths passed to the launched process

- GIVEN a backtest request being launched
- WHEN the runner invokes terminal64.exe
- THEN the job directory, log path, and `Report=` value handed to the process are all absolute paths

### Requirement: Backtest Request Passes Through the Launch Guard

Every backtest launch MUST be authorized by `tester-launch-guard` before terminal64.exe is invoked.

#### Scenario: guard refusal blocks backtest

- GIVEN a backtest request targeting a non-`research` terminal
- WHEN the backtest flow runs
- THEN the guard refuses and terminal64.exe is never launched

### Requirement: Successful Run Verifies a Report Was Produced

On process completion, the flow MUST locate the produced report as `<name>.htm` relative to the terminal's data directory (the location MT5 actually writes it to), not by checking for the absolute path given in the `.ini` `Report=` key — MT5 resolves `Report=` relative to the data directory regardless of what was written there. The flow MUST verify this resolved report file exists, together with any sibling PNG chart artifacts, before reporting success.

#### Scenario: report verified present via data-dir-relative resolution

- GIVEN a fake launcher that exits 0 and writes `<name>.htm` under the terminal data directory (not at the absolute `Report=` path string)
- WHEN the backtest flow runs
- THEN the result reports success, having located the report via the data-dir-relative path

#### Scenario: exit 0 but missing report is a failure

- GIVEN a fake launcher that exits 0 but writes no report file at the resolved data-dir-relative location
- WHEN the backtest flow runs
- THEN the result reports failure, not success

### Requirement: `.set` Reflects Only the Requested EA Inputs

The `.set` file generator MUST write only the EA input parameters supplied in the request, with no injected trading-account or execution parameters.

#### Scenario: set file matches requested inputs

- GIVEN a backtest request with a specific EA input parameter map
- WHEN the `.set` generator runs
- THEN the resulting `.set` file contains exactly those input keys/values
