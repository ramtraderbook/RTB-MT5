# tester-process-control Specification

## Purpose

Dependency-injected subprocess runner used exclusively by the launch guard's choke point to execute terminal64.exe/metaeditor64.exe. Testable without any real terminal installed.

## Requirements

### Requirement: Process Launch Is Dependency-Injected

The process runner MUST be invoked through an injectable interface so callers can substitute a fake launcher in tests without spawning a real process.

#### Scenario: fake launcher used in unit tests

- GIVEN a fake launcher implementing the runner interface
- WHEN a compile or backtest flow is exercised with the fake injected
- THEN the flow completes using only the fake, and no real subprocess is created

### Requirement: Launch Enforces a Timeout

The runner MUST enforce a caller-specified timeout. When the timeout is exceeded, the runner MUST terminate the ENTIRE process tree — the launched process and all of its descendants (e.g. spawned agent processes such as metatester64.exe) — not merely the top-level process, and MUST perform a bounded drain of that tree's output so the timeout path cannot hang.

#### Scenario: process tree killed on timeout

- GIVEN a launched process that spawns child processes and does not exit within the configured timeout
- WHEN the timeout elapses
- THEN the runner terminates the launched process AND all of its descendants, and reports a timeout outcome, not a hang

#### Scenario: bounded drain never hangs

- GIVEN a process tree killed after timeout, including an unresponsive descendant
- WHEN the runner waits for output drain after the kill
- THEN the drain completes within a bounded time regardless of descendant responsiveness — it never blocks indefinitely

#### Scenario: no orphaned descendants after a timeout kill

- GIVEN a timeout-triggered kill of a process tree
- WHEN the runner reports its outcome
- THEN no descendant process of that tree remains running, and no descendant holds a lock on the job's working directory or history data

### Requirement: Each Job Runs in an Isolated Working Directory

The runner MUST execute each launch in a per-job working directory isolated from other jobs and from the terminal's shared data folder, under the target research terminal's data folder (portable-mode style).

#### Scenario: two concurrent-in-time jobs do not share files

- GIVEN two separate launch jobs against the same research terminal
- WHEN each is executed
- THEN each receives its own working directory path under the terminal's data folder, and files written by one are not visible in the other's directory

### Requirement: Logs Are Captured

The runner MUST capture stdout, stderr, and any terminal-produced log files for the job into the job's working directory.

#### Scenario: log capture available after run

- GIVEN a completed job (success or failure)
- WHEN the caller inspects the job result
- THEN captured stdout/stderr and terminal log file contents are available for that job

### Requirement: Non-Zero Exit Is Surfaced, Not Swallowed

The runner MUST report a non-zero process exit code as a failed outcome with the exit code included, never as a silent success.

#### Scenario: non-zero exit reported as failure

- GIVEN a fake launcher configured to return exit code 1
- WHEN the runner processes the result
- THEN the job result reports failure with exit code 1

### Requirement: Real-Terminal E2E Is Gated and Skipped by Default

A real-terminal end-to-end test MUST exist but MUST be marked so it is skipped by default in environments without MT5 installed.

#### Scenario: E2E skipped without terminal

- GIVEN a CI or local environment with no MT5 installation
- WHEN the test suite runs
- THEN the real-terminal E2E test is skipped, and the rest of the suite passes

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

### Requirement: Process Termination Is PID-Scoped To Our Own Spawn, Never Image-Name

The runner MUST terminate ONLY the exact process (and its descendant tree) that its own `subprocess.Popen` call spawned, identified by that call's own returned PID. The runner MUST NEVER terminate a process by image/executable name (e.g. a broad `terminal64.exe`/`metatester64.exe` name-based kill), and MUST NEVER enumerate and kill other running processes matching those names. No module anywhere in the codebase may contain an image-name-based or enumerate-and-kill process-termination call. This invariant exists because a prior real-terminal validation run used an image-name-based kill and terminated the user's OTHER, unrelated, live-strategy MT5 terminal — an unrelated installation, not the one this system spawned (incident recorded in Engram `rtb-mt5/terminal-isolation-process-kill`).

#### Scenario: process-tree kill targets only our own spawned PID

- GIVEN a process this system spawned via its own launch call
- WHEN that process times out and is killed
- THEN the termination call targets exactly the PID this system's own spawn call returned (and that PID's descendant tree), never an image/executable name and never a PID this system did not itself spawn

#### Scenario: structural guard forbids image-name kill anywhere in the codebase

- GIVEN the full source tree under `backend/src/rtb`
- WHEN a standing structural scan runs
- THEN it finds zero occurrences of an image-name-based or enumerate-and-kill process-termination pattern in any module

### Requirement: The Launcher Never Touches A Process It Did Not Spawn

The runner MUST NOT terminate, signal, or otherwise act on any process it did not itself spawn — including a foreign, pre-existing instance of the same executable (e.g. another already-running research terminal, or a terminal belonging to a different installation entirely). Exclusivity conflicts against such a foreign process MUST be resolved by the preflight already-running-terminal check refusing the launch attempt (never by killing the foreign process); this codebase intentionally contains no code path that kills a process it did not spawn. Only a PID this system itself spawned and tracks may ever be waited-on or terminated.

#### Scenario: a foreign, unrelated process survives a timeout/kill on our own spawned process

- GIVEN a foreign process that this system did not spawn is running concurrently
- WHEN this system's own spawned process times out and its tree is killed
- THEN the foreign process is left completely untouched and remains running

#### Scenario: exclusivity conflict resolved by refusal, never by killing

- GIVEN a foreign terminal64.exe already running against the target data directory at preflight time
- WHEN the runner attempts to launch a new job against that same data directory
- THEN the runner refuses the attempt with a retryable error instead of killing, signaling, or waiting indefinitely on the foreign process
