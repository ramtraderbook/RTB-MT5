# Delta for mt5-readonly-client

## ADDED Requirements

### Requirement: Cold-Start Connect Uses Portable Mode And An Extended IPC Timeout

`connect()` MUST pass `portable=True` to the underlying MT5 initialization call and MUST use an IPC timeout longer than the library default when establishing a cold-start connection (no already-initialized terminal instance in the process). This addresses a confirmed real-terminal failure where the default timeout produced IPC error `-10005` on cold start.

#### Scenario: cold-start connect passes portable=True and an extended timeout

- GIVEN no prior MT5 initialization exists in the process (cold start)
- WHEN `connect()` is called against a research terminal
- THEN the underlying initialize call receives `portable=True` and an IPC timeout value greater than the library default

#### Scenario: cold-start connect against a slow-to-respond terminal still succeeds within the extended timeout

- GIVEN a fake/mocked initialize call that only succeeds after a delay shorter than the extended timeout but longer than the library default timeout
- WHEN `connect()` is called
- THEN the connection succeeds, since the extended timeout accommodates the delay that would otherwise produce a `-10005` IPC timeout
