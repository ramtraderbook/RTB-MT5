# Research Orchestrator Driver Specification

## Purpose

Synchronous, single-candidate driver (`rtb.orchestrator`) that takes an
already-generated candidate through the full gate chain — IS/OOS backtests,
walk-forward, sensitivity, and Monte Carlo gates, and package freezing —
feeding every gate the candidate's REAL persisted inputs instead of the
fabricated evidence `test_campaign_integration.py` currently uses. This is
the load-bearing correctness contribution: gates only prove internal
consistency of whatever they receive, so binding real runner/ingest output
into every gate call is what closes the input-fabrication gap. The driver
composes existing sanctioned capabilities (`rtb.campaign`, `rtb.tester`,
`rtb.storage`, walk-forward/sensitivity/Monte Carlo robustness engines) and
introduces no new state, schema, or capability. The separate
`autonomous-research-loop` service composes registration/generation/minting
above this driver without widening its candidate-only contract.

## Requirements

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

### Requirement: Full Gate-Chain Sequencing

`run_candidate_pipeline()` MUST remain the single state-dispatch loop. Legacy unprofiled campaigns MUST retain their compatible path. Profile-bound campaigns MUST freeze one staged plan, complete Model 1 M1-OHLC screening, freeze its deterministic shortlist, reevaluate that exact shortlist in Model 4, and choose solely from Model 4 before Model 4-only WFO, causality, and OOS. The three optimization phases count as one logical pass. Missing, mutated, incomplete, foreign, drifted, or ambiguous evidence MUST return `INCONCLUSIVE` before OOS.

(Previously: profile-bound optimization dispatched one full Model 4 grid without staged screening/promotion.)

#### Scenario: Full chain reaches APPROVED
- GIVEN a generated candidate with a compiled `.ex5` and params, and fakes that pass every stage
- WHEN `run_candidate_pipeline()` is called
- THEN the candidate reaches `APPROVED_FOR_DEMO`, an `approved_packages` row exists, and the outcome is `APPROVED`

#### Scenario: Optimization step runs and gates OPTIMIZED
- GIVEN a candidate in `BACKTESTED` with fakes that produce a selectable-best grid result
- WHEN the driver reaches its optimization step
- THEN `run_optimization()` executes over the train window only, `evaluate_optimization_gate()` persists the evidence, and the candidate reaches `OPTIMIZED`

#### Scenario: Legacy campaign remains compatible
- GIVEN an unprofiled legacy campaign at a supported persisted state
- WHEN the standard driver resumes it
- THEN its existing route and write-once protections remain unchanged

#### Scenario: Profile-bound campaign reaches honest approval
- GIVEN complete passing attested evidence and a matching immutable profile
- WHEN the standard driver completes
- THEN the existing freeze gate may transition it to `APPROVED_FOR_DEMO`

#### Scenario: Screening completes and decisive ranking begins
- GIVEN every planned screening point and the frozen shortlist verify
- WHEN optimization resumes
- THEN only exact shortlist members dispatch in Model 4 and Model 1 rank cannot choose the winner

#### Scenario: Professional prerequisite is absent
- GIVEN a profile-bound candidate lacks required causal, trial, fidelity, or forward evidence
- WHEN the driver reaches the dependent stage
- THEN it returns `INCONCLUSIVE` without fabricating evidence or using another driver

#### Scenario: Generated attestation authority is absent
- GIVEN source, plan, profile, or pre-compile hash binding is absent or foreign
- WHEN the profile-bound driver starts decisive work
- THEN it refuses before OOS reservation or process launch

### Requirement: Input-Binding — Every Gate Receives Real Persisted Inputs

Every gate call MUST receive inputs derived from real runner output or real
ingested deals — never a fabricated or synthetic value. Walk-forward and
sensitivity gates MUST receive fold/grid results from real `run_walk_forward()`
/`run_sensitivity()` executions over the candidate's real `.ex5`/params. The
Monte Carlo `PnLSeries` MUST be produced by `extract_pnl_series()` over deals
from the candidate's own ingested OOS report, never a synthetic series.

#### Scenario: Persisted evidence traces to real runner output and real deals
- GIVEN a candidate driven to `APPROVED_FOR_DEMO` via the driver
- WHEN `oos_results.backtest_id` and `monte_carlo_results.backtest_id` are inspected
- THEN both are non-null and reference the candidate's own ingested OOS report — never a null or foreign id

### Requirement: Effective Params Are Re-Read Before Every Post-Optimization Step

The driver MUST NOT reuse the single `params = json.loads(candidate.params_json)` capture taken before the state-dispatch loop for any step after optimization. Before the OOS step (and every step after it), the driver MUST re-read the candidate's current effective params — the latest `passed=1` `optimization_results` row's best params if one exists, otherwise the original `params_json` — fresh, on each iteration.

#### Scenario: OOS step uses optimized params, not the stale pre-loop capture
- GIVEN a candidate whose optimization pass selected params different from its original `params_json`
- WHEN the driver reaches the OOS step
- THEN the OOS backtest is dispatched with the optimized params, not the params captured before the dispatch loop began

#### Scenario: No optimization evidence falls back to original params
- GIVEN a candidate with no `optimization_results` row (e.g. zero-selectable-points outcome, candidate stayed `BACKTESTED` and was later advanced by a retried pass, or optimization was skipped)
- WHEN the driver resolves effective params for any step
- THEN it uses the candidate's original `params_json` unchanged

### Requirement: Failure Model — Gate Rejection vs. Execution Error

A gate FAIL MUST be honored as-is: the driver returns `REJECTED_BY_GATE` and MUST NOT override or retry the gate's own rejection. A genuine compile defect (base, log-reported `CompileError`) and a dud smoke result (`trades < min_smoke_trades`) are terminal candidate defects and MUST be rejected — `CANDIDATE_REJECTED` with a descriptive `reason` — the same way a gate FAIL is honored, never retried. An execution error (fold/grid-point/tester run failure, a compile-launch hiccup, or a smoke-backtest execution hiccup — not a strategy or candidate failure) MUST trigger a bounded auto-retry per `retry_policy` (default 2 attempts); if still failing, the driver MUST return `INCONCLUSIVE`, leave the candidate in its prior persisted state, MUST NOT set `CANDIDATE_REJECTED`, and MUST stop.

#### Scenario: Gate FAIL is not overridden
- GIVEN a candidate whose real walk-forward fold results fail the configured criterion
- WHEN the driver evaluates the walk-forward gate
- THEN the driver returns `REJECTED_BY_GATE` and does not retry or re-run the gate

#### Scenario: Execution error retries then surfaces INCONCLUSIVE without state mutation
- GIVEN a fake tester configured to raise `FoldExecutionError` on every attempt
- WHEN the driver runs walk-forward with `retry_policy` allowing 2 attempts
- THEN it retries up to 2 times, then returns `INCONCLUSIVE`, the candidate's persisted state is unchanged, and it is never set to `CANDIDATE_REJECTED`

### Requirement: Resume-on-Restart Is Idempotent

Re-invoking the driver MUST re-read persisted stage, per-point ownership, and canonical roots. It MUST reuse committed screening/decisive/WFO points with zero spawn, refuse claimed-uncommitted work without authenticated recovery, and MUST NOT repeat validation, OOS, or completed work. Summary MUST follow durable evidence.

(Previously: resume did not address staged per-point authorities or shortlist replay.)

#### Scenario: Re-run resumes past a completed step
- GIVEN a candidate already at `OUT_OF_SAMPLE_PASSED` with its `oos_results` row written
- WHEN the driver is invoked again for that candidate
- THEN it does not re-run the OOS backtest or re-insert `oos_results`, and proceeds from walk-forward onward

#### Scenario: Crash after a decisive commit
- GIVEN a decisive receipt committed before a crash but its state response did not return
- WHEN the driver resumes
- THEN it verifies and reuses the receipt without redispatch

#### Scenario: Crash before summary commit
- GIVEN all component evidence is durable and no summary exists
- WHEN the driver resumes
- THEN it appends exactly one summary and continues to the existing freeze gate

#### Scenario: Crash after claim before commit
- GIVEN a decisive attempt is claimed-uncommitted
- WHEN the driver resumes
- THEN it refuses redispatch and preserves the OOS look

### Requirement: Safety Invariant — Guarded Entry Points Only

The driver MUST spawn backtests only via existing guarded entry points (`guard.approve()` research-mode-only → `process.launch()`), and MUST compile only via `compile_ea()` through a caller-minted, guard-approved research-only `ApprovedTarget` → `process.launch()` — the same single choke-point, no new spawn path. It MUST NOT call `subprocess` directly, MUST NOT construct a trade-mutation surface, MUST NOT target a foreign or `audit_readonly` terminal, and MUST NOT kill by image name. Adding the `GENERATED`/`COMPILED` front introduces no `Capability`, `MODE_CAPABILITIES`, schema, or migration change — both remain plain state-table edges.

#### Scenario: Structural scan covers the orchestrator package
- GIVEN the whole-tree structural source scans (mirroring the audit/api/portfolio precedent)
- WHEN `TestOrchestratorModuleCoveredByStructuralScan` runs
- THEN it asserts `rtb.orchestrator` contains no forbidden trade/subprocess symbols and imports no trade path, including the new compile/smoke steps

#### Scenario: Compile step never bypasses the guarded choke-point
- GIVEN `_step_generated` compiling a candidate's `.mq5`
- WHEN the compile call is traced
- THEN MetaEditor is launched only via `compile_ea()` → guard-approved `ApprovedTarget` → `process.launch()`, never `subprocess`

### Requirement: Deterministic Given Identical Inputs and Fakes

Given identical candidate inputs and fake-tester configuration, repeated
pipeline runs MUST produce the same outcome and the same persisted evidence.

#### Scenario: Repeated run against fakes is deterministic
- GIVEN the same candidate and fake-tester configuration run twice from a fresh state
- WHEN both runs complete
- THEN both produce the same `PipelineOutcome` and equivalent persisted evidence

### Requirement: Tested Against Fakes; Live Run Gated

The driver's logic MUST be validated entirely against the existing fake-tester DI in default `pytest`. A genuine live/unattended run against a real `research` terminal MUST be gated behind a dedicated marker (mirroring `mt5live`/`real_terminal`) and MUST NOT run in default test collection.

#### Scenario: Default test run needs no live terminal
- GIVEN default `pytest` invocation with no real MT5 terminal present
- WHEN the orchestrator test suite runs
- THEN all non-live tests pass and any live E2E test is skipped/excluded by its marker

### Requirement: The Driver Pins a Campaign's Tick Dataset When a Terminal Directory Is Declared
`run_candidate_pipeline()` MUST verify declared tick data before dispatch; failure MUST preserve state.
(Previously: optional.)
#### Scenario: Omitted
- GIVEN no source declaration
- WHEN the pipeline starts
- THEN it fails before dispatch
#### Scenario: Identical
- GIVEN unchanged source
- WHEN driven again
- THEN exactly one matching pin exists
#### Scenario: Moved
- GIVEN pinned data changed
- WHEN driving starts
- THEN mismatch prevents mutation

### Requirement: Dispatch and Resume Are Safe
The driver MUST preflight processes and reuse interrupted evidence.
#### Scenario: Closed
- GIVEN a closed campaign
- WHEN dispatch is reached
- THEN nothing launches
#### Scenario: Interrupted
- GIVEN committed stage evidence
- WHEN driving resumes
- THEN evidence is reused
