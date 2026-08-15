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

On process completion, the flow MUST locate the produced report as `<name>.htm` relative to the terminal's data directory (the location MT5 actually writes it to), not by checking for the absolute path given in the `.ini` `Report=` key — MT5 resolves `Report=` relative to the data directory regardless of what was written there. The flow MUST verify this resolved report file exists before reporting success, and MUST copy any sibling PNG chart artifacts alongside it.

Process exit and report production are NOT the same event. When the terminal hands its job off to a pending MT5 LiveUpdate, the spawned process exits `0` within milliseconds without running the tester, and a restarted build writes the report seconds later. The flow MUST therefore treat the report file — the signal it already declares it trusts — as the completion signal it waits on, for a BOUNDED period after the spawned process exits.

The wait MUST be bounded in wall-clock time and MUST be caller-configurable. A report already present when the process exits MUST be returned immediately, without waiting. The wait MUST only ever DELAY a failure: expiry with no report MUST raise the same failure, of the same type, as a report that was absent at exit. It MUST NOT convert into a success any failure that would not otherwise have become one — a run whose report genuinely arrives during the wait SUCCEEDS, and that is the whole point; what MUST NOT happen is a success declared without a real report on disk.

The bound's value semantics are part of the contract, not an implementation detail. A bound of zero MUST restore the original single-look check, and callers rely on that. A non-finite bound MUST be refused into that same single-look check rather than honoured, because a wait that cannot end is not a bounded wait.

While waiting, the file is being written by a process the flow never spawned, so mere appearance MUST NOT satisfy the check: the flow MUST observe a stable, non-zero size across consecutive samples before copying the report.

That requirement REDUCES the chance of handing the parser a partially-written report; it does not eliminate it, and MUST NOT be read as if it did. A writer that stalls for longer than the sampling interval can present the same size twice while still truncated. Proving write completion would need a handle-quiescence signal that is not available to this flow, so the residual is accepted and disclosed rather than claimed away.

#### Scenario: report verified present via data-dir-relative resolution

- GIVEN a fake launcher that exits 0 and writes `<name>.htm` under the terminal data directory (not at the absolute `Report=` path string)
- WHEN the backtest flow runs
- THEN the result reports success, having located the report via the data-dir-relative path

#### Scenario: exit 0 but missing report is a failure

- GIVEN a fake launcher that exits 0 but writes no report file at the resolved data-dir-relative location
- WHEN the backtest flow runs
- THEN the result reports failure, not success

#### Scenario: a report written after the process exited is still picked up

- GIVEN a fake launcher that exits 0 without writing a report
- AND the report appears at the resolved data-dir-relative location while the flow is waiting, within the configured bound
- WHEN the backtest flow runs
- THEN the result reports success and returns the copied report

#### Scenario: expiry with no report is still a failure

- GIVEN a fake launcher that exits 0 and a report that never appears
- WHEN the backtest flow runs with a non-zero wait bound
- THEN the wait terminates at the bound and the result reports the same failure as an immediately-absent report

#### Scenario: a report still being written is not copied early

- GIVEN a fake launcher that exits 0 without writing a report
- AND the report then appears and GROWS between consecutive samples
- WHEN the backtest flow runs
- THEN the copied report is the settled content, never the partial prefix

#### Scenario: a report already present when the process exits costs no wait

- GIVEN a fake launcher that exits 0 and writes the report before exiting
- WHEN the backtest flow runs
- THEN the report is returned without the flow sleeping at all

#### Scenario: an empty report never satisfies the wait

- GIVEN a fake launcher that exits 0 without writing a report
- AND a zero-byte report file then appears and stays zero-byte across consecutive samples
- WHEN the backtest flow runs
- THEN the zero-byte file does not satisfy the check, and only the later non-empty content is copied

#### Scenario: a non-finite or non-positive bound never waits

- GIVEN a fake launcher that exits 0 and writes no report
- WHEN the backtest flow runs with a bound that is infinite, not-a-number, negative, or zero
- THEN the flow performs the single-look check without sleeping, and reports the same failure

### Requirement: `.set` Reflects Only the Requested EA Inputs

The `.set` file generator MUST write only the EA input parameters supplied in the request, with no injected trading-account or execution parameters.

#### Scenario: set file matches requested inputs

- GIVEN a backtest request with a specific EA input parameter map
- WHEN the `.set` generator runs
- THEN the resulting `.set` file contains exactly those input keys/values

### Requirement: Effective Tester Execution Receipt

Every run MUST persist or return a canonical receipt linking the requested profile, effective tester configuration, terminal/build identity, report identity, and tick-dataset attestation. A decisive run MUST fail closed before promotion when effective values are missing, differ from the bound profile, or do not prove Model 4 real-tick execution.

#### Scenario: Effective configuration matches

- GIVEN MT5 completes under the bound profile
- WHEN the run receipt is verified
- THEN every decisive field and dataset digest matches and the receipt is eligible for gates

#### Scenario: MT5 substitutes an execution setting

- GIVEN the requested and effective model, symbol contract, or account assumptions differ
- WHEN the receipt is verified
- THEN the run is `INCONCLUSIVE` and cannot satisfy a decisive gate
