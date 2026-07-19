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

The runner MUST enforce a caller-specified timeout and terminate the process if exceeded.

#### Scenario: process killed on timeout

- GIVEN a launched process that does not exit within the configured timeout
- WHEN the timeout elapses
- THEN the runner terminates the process and reports a timeout outcome, not a hang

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
