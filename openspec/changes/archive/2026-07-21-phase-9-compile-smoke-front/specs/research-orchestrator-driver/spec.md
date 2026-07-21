# Delta for research-orchestrator-driver

## ADDED Requirements

### Requirement: Entry Contract Extended to GENERATED and COMPILED

`_ENTRY_STATES` MUST include `GENERATED` and `COMPILED` in addition to the existing entry states. `CandidateArtifacts.mq5_path: Path | None` MUST be caller-supplied (a caller-minted seam, like `ApprovedTarget`) — the driver MUST NOT invent it. Entering at `GENERATED` with `mq5_path` unset MUST fail closed with `InputBindingError`, never a crash or silent skip. When set, `mq5_path.with_suffix(".ex5")` MUST equal `artifacts.ex5_path` or the driver MUST raise `InputBindingError`.

#### Scenario: GENERATED entry without mq5_path fails closed
- GIVEN a candidate entering at `GENERATED` with `CandidateArtifacts.mq5_path` unset
- WHEN `run_candidate_pipeline()` is invoked
- THEN it raises `InputBindingError` and the candidate's persisted state is unchanged

#### Scenario: Mismatched .mq5/.ex5 suffix pair fails closed
- GIVEN a candidate whose `mq5_path.with_suffix(".ex5")` does not equal `artifacts.ex5_path`
- WHEN the driver resolves the compile step's inputs
- THEN it raises `InputBindingError` before invoking `compile_ea()`

### Requirement: Compile Step Drives GENERATED → COMPILED

`_step_generated` MUST call `compile_ea()` on the candidate's caller-supplied `.mq5` through a caller-minted `ApprovedTarget`, then transition to `COMPILED` on success via `machine.transition()` (a plain edge — no new gate, evidence table, or write-once lock). Generation (`IDEA→GENERATED`) is out of scope; this step never invents EA source.

#### Scenario: Successful compile advances to COMPILED
- GIVEN a candidate at `GENERATED` with a valid `.mq5`/`ApprovedTarget` and a fake compiler that succeeds
- WHEN the driver runs `_step_generated`
- THEN `compile_ea()` is called once and the candidate transitions to `COMPILED`

#### Scenario: Genuine compile defect rejects the candidate
- GIVEN a fake compiler that raises the base, log-reported `CompileError` (not the launch subclass)
- WHEN the driver runs `_step_generated`
- THEN the candidate transitions to `CANDIDATE_REJECTED` with a descriptive `reason`, and the driver does not retry

#### Scenario: Launch/timeout hiccup retries without mutation
- GIVEN a fake compiler that raises the launch-failure `CompileError` subclass on every attempt
- WHEN the driver runs `_step_generated` under `retry_policy`
- THEN it retries up to the bound, then returns `INCONCLUSIVE` with the candidate's persisted state unchanged, never `CANDIDATE_REJECTED`

### Requirement: Smoke-Test Step Drives COMPILED → SMOKE_TEST_PASSED

`_step_compiled` MUST run a SHORT, IN-SAMPLE-ONLY sanity backtest via `deps.run_backtest_fn` over a prefix of `train_start_utc..train_end_utc` sized by caller-required `SmokeConfig.window_days` (no default) — never the full IS window used at `BACKTESTED`, never OOS. A run producing `trades >= min_smoke_trades` (default `1`, a mechanical sanity constant, not a strategy default) MUST transition to `SMOKE_TEST_PASSED`; a dud (`< min_smoke_trades`) MUST reject; an execution hiccup MUST retry-then-`INCONCLUSIVE`. This is a plain reject/transition edge — no evidence table, no write-once lock, no anti-overfitting gate.

#### Scenario: Passing smoke run advances to SMOKE_TEST_PASSED
- GIVEN a candidate at `COMPILED` and a fake backtest producing trades >= `min_smoke_trades`
- WHEN the driver runs `_step_compiled`
- THEN the candidate transitions to `SMOKE_TEST_PASSED`

#### Scenario: Dud smoke run rejects the candidate
- GIVEN a fake backtest producing fewer trades than `min_smoke_trades`
- WHEN the driver runs `_step_compiled`
- THEN the candidate transitions to `CANDIDATE_REJECTED` with a descriptive `reason`

#### Scenario: Smoke window is in-sample only
- GIVEN a candidate at `COMPILED` with `train_start_utc`/`train_end_utc` and `SmokeConfig.window_days`
- WHEN the driver builds the smoke backtest window
- THEN the window is a prefix of the train range only and never overlaps the OOS range

## MODIFIED Requirements

### Requirement: Failure Model — Gate Rejection vs. Execution Error

A gate FAIL MUST be honored as-is: the driver returns `REJECTED_BY_GATE` and MUST NOT override or retry the gate's own rejection. A genuine compile defect (base, log-reported `CompileError`) and a dud smoke result (`trades < min_smoke_trades`) are terminal candidate defects and MUST be rejected — `CANDIDATE_REJECTED` with a descriptive `reason` — the same way a gate FAIL is honored, never retried. An execution error (fold/grid-point/tester run failure, a compile-launch hiccup, or a smoke-backtest execution hiccup — not a strategy or candidate failure) MUST trigger a bounded auto-retry per `retry_policy` (default 2 attempts); if still failing, the driver MUST return `INCONCLUSIVE`, leave the candidate in its prior persisted state, MUST NOT set `CANDIDATE_REJECTED`, and MUST stop.
(Previously: covered only gate FAIL vs. execution error for the BACKTESTED-and-later chain; now also covers the front's compile-defect and dud-smoke terminal rejects.)

#### Scenario: Gate FAIL is not overridden
- GIVEN a candidate whose real walk-forward fold results fail the configured criterion
- WHEN the driver evaluates the walk-forward gate
- THEN the driver returns `REJECTED_BY_GATE` and does not retry or re-run the gate

#### Scenario: Execution error retries then surfaces INCONCLUSIVE without state mutation
- GIVEN a fake tester configured to raise `FoldExecutionError` on every attempt
- WHEN the driver runs walk-forward with `retry_policy` allowing 2 attempts
- THEN it retries up to 2 times, then returns `INCONCLUSIVE`, the candidate's persisted state is unchanged, and it is never set to `CANDIDATE_REJECTED`

### Requirement: Safety Invariant — Guarded Entry Points Only

The driver MUST spawn backtests only via existing guarded entry points (`guard.approve()` research-mode-only → `process.launch()`), and MUST compile only via `compile_ea()` through a caller-minted, guard-approved research-only `ApprovedTarget` → `process.launch()` — the same single choke-point, no new spawn path. It MUST NOT call `subprocess` directly, MUST NOT construct a trade-mutation surface, MUST NOT target a foreign or `audit_readonly` terminal, and MUST NOT kill by image name. Adding the `GENERATED`/`COMPILED` front introduces no `Capability`, `MODE_CAPABILITIES`, schema, or migration change — both remain plain state-table edges.
(Previously: covered only backtest spawning for the BACKTESTED-and-later chain; now also covers the front's compile spawning through the same guarded choke-point.)

#### Scenario: Structural scan covers the orchestrator package
- GIVEN the whole-tree structural source scans (mirroring the audit/api/portfolio precedent)
- WHEN `TestOrchestratorModuleCoveredByStructuralScan` runs
- THEN it asserts `rtb.orchestrator` contains no forbidden trade/subprocess symbols and imports no trade path, including the new compile/smoke steps

#### Scenario: Compile step never bypasses the guarded choke-point
- GIVEN `_step_generated` compiling a candidate's `.mq5`
- WHEN the compile call is traced
- THEN MetaEditor is launched only via `compile_ea()` → guard-approved `ApprovedTarget` → `process.launch()`, never `subprocess`
