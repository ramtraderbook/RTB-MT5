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
introduces no new state, schema, or capability.

## Requirements

### Requirement: Full Gate-Chain Sequencing

`run_candidate_pipeline(conn, approved, candidate, deps, configs,
retry_policy)` MUST drive an already-generated candidate through, in order:
IS backtest → `ingest_report()` → in-sample optimization (`run_optimization()` bound to `train_start_utc`/`train_end_utc`) → `evaluate_optimization_gate()` → OOS backtest (using the freshly re-read effective params) → `ingest_report()` →
`record_oos_result(backtest_id=…)` → real `run_walk_forward()` →
walk-forward gate → real `run_sensitivity()` → sensitivity gate →
`extract_pnl_series()` over the ingested OOS deals → Monte Carlo run →
`montecarlo_gate(backtest_id=…)` → `freeze_approved_package()`. It MUST
return a `PipelineOutcome` of `APPROVED`, `REJECTED_BY_GATE`, or
`INCONCLUSIVE`.
(Previously: `BACKTESTED → OPTIMIZED` was a bare `transition()` stamp with no optimizer run and no evidence.)

#### Scenario: Full chain reaches APPROVED
- GIVEN a generated candidate with a compiled `.ex5` and params, and fakes that pass every stage
- WHEN `run_candidate_pipeline()` is called
- THEN the candidate reaches `APPROVED_FOR_DEMO`, an `approved_packages` row exists, and the outcome is `APPROVED`

#### Scenario: Optimization step runs and gates OPTIMIZED
- GIVEN a candidate in `BACKTESTED` with fakes that produce a selectable-best grid result
- WHEN the driver reaches its optimization step
- THEN `run_optimization()` executes over the train window only, `evaluate_optimization_gate()` persists the evidence, and the candidate reaches `OPTIMIZED`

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

A gate FAIL MUST be honored as-is: the driver returns `REJECTED_BY_GATE` and
MUST NOT override or retry the gate's own rejection. An execution error
(fold/grid-point/tester run failure, not a strategy failure) MUST trigger a
bounded auto-retry per `retry_policy` (default 2 attempts); if still failing,
the driver MUST return `INCONCLUSIVE`, leave the candidate in its prior
persisted state, MUST NOT set `CANDIDATE_REJECTED`, and MUST stop.

#### Scenario: Gate FAIL is not overridden
- GIVEN a candidate whose real walk-forward fold results fail the configured criterion
- WHEN the driver evaluates the walk-forward gate
- THEN the driver returns `REJECTED_BY_GATE` and does not retry or re-run the gate

#### Scenario: Execution error retries then surfaces INCONCLUSIVE without state mutation
- GIVEN a fake tester configured to raise `FoldExecutionError` on every attempt
- WHEN the driver runs walk-forward with `retry_policy` allowing 2 attempts
- THEN it retries up to 2 times, then returns `INCONCLUSIVE`, the candidate's persisted state is unchanged, and it is never set to `CANDIDATE_REJECTED`

### Requirement: Resume-on-Restart Is Idempotent

Re-invoking the driver on a candidate MUST re-read persisted state and MUST
NOT re-execute a write-once step already completed.

#### Scenario: Re-run resumes past a completed step
- GIVEN a candidate already at `OUT_OF_SAMPLE_PASSED` with its `oos_results` row written
- WHEN the driver is invoked again for that candidate
- THEN it does not re-run the OOS backtest or re-insert `oos_results`, and proceeds from walk-forward onward

### Requirement: Safety Invariant — Guarded Entry Points Only

The driver MUST spawn backtests only via existing guarded entry points
(`guard.approve()` research-mode-only → `process.launch()`). It MUST NOT call
`subprocess` directly, MUST NOT construct a trade-mutation surface, MUST NOT
target a foreign or `audit_readonly` terminal, and MUST NOT kill by image
name. It introduces no `Capability`, `MODE_CAPABILITIES`, schema, or
migration change, and imports no trade path.

#### Scenario: Structural scan covers the orchestrator package
- GIVEN the whole-tree structural source scans (mirroring the audit/api/portfolio precedent)
- WHEN `TestOrchestratorModuleCoveredByStructuralScan` runs
- THEN it asserts `rtb.orchestrator` contains no forbidden trade/subprocess symbols and imports no trade path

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
