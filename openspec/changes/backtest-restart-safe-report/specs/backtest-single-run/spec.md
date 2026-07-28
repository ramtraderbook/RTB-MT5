# Delta: backtest-single-run

## MODIFIED Requirements

### Requirement: Successful Run Verifies a Report Was Produced

On process completion, the flow MUST locate the produced report as `<name>.htm` relative to the terminal's data directory (the location MT5 actually writes it to), not by checking for the absolute path given in the `.ini` `Report=` key — MT5 resolves `Report=` relative to the data directory regardless of what was written there. The flow MUST verify this resolved report file exists, together with any sibling PNG chart artifacts, before reporting success.

Process exit and report production are NOT the same event. When the terminal hands its job off to a pending MT5 LiveUpdate, the spawned process exits `0` within milliseconds without running the tester, and a restarted build writes the report seconds later. The flow MUST therefore treat the report file — the signal it already declares it trusts — as the completion signal it waits on, for a BOUNDED period after the spawned process exits.

The wait MUST be bounded in wall-clock time and MUST be caller-configurable. A report already present when the process exits MUST be returned immediately, without waiting. The wait MUST only ever DELAY a failure: expiry with no report MUST raise the same failure, of the same type, as a report that was absent at exit — it MUST NOT convert any failure into a success.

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
