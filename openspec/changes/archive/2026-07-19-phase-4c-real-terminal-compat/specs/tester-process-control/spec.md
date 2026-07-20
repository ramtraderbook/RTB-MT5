# Delta for tester-process-control

## ADDED Requirements

### Requirement: Launch Command Includes `/portable`

Every terminal64.exe launch invoked by the runner MUST include the `/portable` command-line flag so the terminal reads/writes its data folder in portable mode rather than the shared per-Windows-user data folder.

#### Scenario: /portable present on the launch command

- GIVEN a backtest or compile launch request
- WHEN the runner builds the terminal64.exe command line
- THEN `/portable` is present among its arguments

### Requirement: Preflight Detects An Already-Running Terminal And Refuses

Before launching, the runner MUST check whether a terminal64.exe instance is already running against the target data directory. If a running instance is detected that is NOT a process this system itself spawned and is tracking, the runner MUST refuse the launch attempt with a clear, typed, retryable error — it MUST NOT wait on, signal, or terminate that instance. The operator may retry once the conflicting instance is cleared. If the running instance IS a process this system spawned and is tracking (its own recorded PID), the runner MAY wait for that PID instead of refusing.

#### Scenario: foreign already-running terminal causes refusal, not a kill

- GIVEN a terminal64.exe process already running against the target data directory, which this system did not spawn
- WHEN a new backtest launch is attempted against that data directory
- THEN the launch is refused with a clear, typed error identifying the conflict, no process is killed or signaled, and the same request MAY be retried later once the operator clears the conflict

#### Scenario: our own tracked instance is waited on, not refused

- GIVEN a terminal64.exe process already running against the target data directory whose PID matches this system's own recorded spawn for that data directory
- WHEN a new launch targeting the same data directory is attempted
- THEN the runner MAY wait on that tracked PID rather than refusing, and never enumerates or kills any other process to proceed

## MODIFIED Requirements

### Requirement: The Launcher Never Touches A Process It Did Not Spawn

The runner MUST NOT terminate, signal, or otherwise act on any process it did not itself spawn — including a foreign, pre-existing instance of the same executable (e.g. another already-running research terminal, or a terminal belonging to a different installation entirely). Exclusivity conflicts against such a foreign process MUST be resolved by the preflight already-running-terminal check refusing the launch attempt (never by killing the foreign process); this codebase intentionally contains no code path that kills a process it did not spawn. Only a PID this system itself spawned and tracks may ever be waited-on or terminated.
(Previously: stated the never-touch-foreign-process invariant and its reactive kill-time guarantee only; now explicitly ties it to the new preflight detect-and-refuse mechanism as the resolution path for exclusivity conflicts, and states the "only our own tracked PID" scope explicitly.)

#### Scenario: a foreign, unrelated process survives a timeout/kill on our own spawned process

- GIVEN a foreign process that this system did not spawn is running concurrently
- WHEN this system's own spawned process times out and its tree is killed
- THEN the foreign process is left completely untouched and remains running

#### Scenario: exclusivity conflict resolved by refusal, never by killing

- GIVEN a foreign terminal64.exe already running against the target data directory at preflight time
- WHEN the runner attempts to launch a new job against that same data directory
- THEN the runner refuses the attempt with a retryable error instead of killing, signaling, or waiting indefinitely on the foreign process
