# Delta for backtest-single-run

## ADDED Requirements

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

## MODIFIED Requirements

### Requirement: Successful Run Verifies a Report Was Produced

On process completion, the flow MUST locate the produced report as `<name>.htm` relative to the terminal's data directory (the location MT5 actually writes it to), not by checking for the absolute path given in the `.ini` `Report=` key — MT5 resolves `Report=` relative to the data directory regardless of what was written there. The flow MUST verify this resolved report file exists, together with any sibling PNG chart artifacts, before reporting success.
(Previously: verified only that the expected report file existed at the location implied by the request, without accounting for `Report=` being resolved relative to the terminal data directory rather than treated as absolute.)

#### Scenario: report verified present via data-dir-relative resolution

- GIVEN a fake launcher that exits 0 and writes `<name>.htm` under the terminal data directory (not at the absolute `Report=` path string)
- WHEN the backtest flow runs
- THEN the result reports success, having located the report via the data-dir-relative path

#### Scenario: exit 0 but missing report is a failure

- GIVEN a fake launcher that exits 0 but writes no report file at the resolved data-dir-relative location
- WHEN the backtest flow runs
- THEN the result reports failure, not success
