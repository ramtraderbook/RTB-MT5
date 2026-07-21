# Delta for Research Orchestrator Driver

## MODIFIED Requirements

### Requirement: Full Gate-Chain Sequencing

`run_candidate_pipeline(conn, approved, candidate, deps, configs, retry_policy)` MUST drive an already-generated candidate through, in order: IS backtest → `ingest_report()` → in-sample optimization (`run_optimization()` bound to `train_start_utc`/`train_end_utc`) → `evaluate_optimization_gate()` → OOS backtest (using the freshly re-read effective params) → `ingest_report()` → `record_oos_result(backtest_id=…)` → real `run_walk_forward()` → walk-forward gate → real `run_sensitivity()` → sensitivity gate → `extract_pnl_series()` over the ingested OOS deals → Monte Carlo run → `montecarlo_gate(backtest_id=…)` → `freeze_approved_package()`. It MUST return a `PipelineOutcome` of `APPROVED`, `REJECTED_BY_GATE`, or `INCONCLUSIVE`.
(Previously: `BACKTESTED → OPTIMIZED` was a bare `transition()` stamp with no optimizer run and no evidence.)

#### Scenario: Full chain reaches APPROVED
- GIVEN a generated candidate with a compiled `.ex5` and params, and fakes that pass every stage
- WHEN `run_candidate_pipeline()` is called
- THEN the candidate reaches `APPROVED_FOR_DEMO`, an `approved_packages` row exists, and the outcome is `APPROVED`

#### Scenario: Optimization step runs and gates OPTIMIZED
- GIVEN a candidate in `BACKTESTED` with fakes that produce a selectable-best grid result
- WHEN the driver reaches its optimization step
- THEN `run_optimization()` executes over the train window only, `evaluate_optimization_gate()` persists the evidence, and the candidate reaches `OPTIMIZED`

## ADDED Requirements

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
