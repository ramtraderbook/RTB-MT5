# Delta for ea-compilation

## ADDED Requirements

### Requirement: Launch Failures Are Distinguishable From Genuine Compile Errors

`compile_ea()` MUST raise a dedicated transient `CompileError` subclass (`CompileLaunchError`) for every ENVIRONMENT/infrastructure fault — a `process.launch()` timeout or refusal, a missing/unreadable compile log, or a clean-log-but-missing `.ex5` artifact — distinct from the base `CompileError`, which is raised ONLY for a genuine log-reported compile failure (a MetaEditor log whose error lines describe the candidate's own malformed source). This split is the load-bearing correctness contribution: a genuinely malformed strategy ALWAYS yields a log WITH error lines, so "no log at all" or "clean log yet no artifact" cannot be caused by the candidate's own source and MUST NOT terminally reject it. It lets the caller (the orchestrator driver) classify a retryable launch/execution hiccup separately from a terminal candidate defect, without changing `compile_ea()`'s guarded-choke-point spawn path — the `process.launch()` invocation and its approval/timeout/kill semantics are UNCHANGED.

#### Scenario: Genuine log-reported error is the base CompileError
- GIVEN a `.mq5` source and a fake launcher producing a MetaEditor log that reports a genuine compile error
- WHEN `compile_ea()` runs
- THEN it raises the base `CompileError`, not the transient `CompileLaunchError` — this is the sole terminal candidate defect

#### Scenario: Launch timeout/refusal is the transient CompileLaunchError
- GIVEN a fake launcher whose underlying `process.launch()` raises `ProcessLaunchError` (a timeout, a foreign-terminal refusal, or a process-enumeration failure)
- WHEN `compile_ea()` runs
- THEN it raises the transient `CompileLaunchError`, distinguishable from a genuine compile failure

#### Scenario: Missing log or missing .ex5 is the transient CompileLaunchError
- GIVEN a fake launcher that writes no compile log at all, or exits with a clean "0 errors" log but does not produce the expected `.ex5` artifact
- WHEN `compile_ea()` runs
- THEN it raises the transient `CompileLaunchError` (an environment/infrastructure fault, retryable), NOT the base `CompileError` — so a possibly-good candidate is never permanently rejected for an environment fault

#### Scenario: Unreadable log or undeletable stale artifact is the transient CompileLaunchError
- GIVEN a compile log that cannot be decoded (`UnicodeDecodeError`/`OSError`), or a stale leftover log/artifact that cannot be unlinked before launch (`PermissionError`)
- WHEN `compile_ea()` runs
- THEN it raises the transient `CompileLaunchError` rather than letting the IO error escape uncaught — the fault never crashes the unattended driver

#### Scenario: A non-.mq5 source is a caller contract violation, rejected before any filesystem mutation
- GIVEN a caller passing a source path whose suffix is not `.mq5` (e.g. an existing `.ex5` file)
- WHEN `compile_ea()` runs
- THEN it raises `ValueError` BEFORE the pre-launch stale-artifact cleanup and before any `process.launch()` — the caller's file is never unlinked and MetaEditor is never spawned
