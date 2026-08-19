# Delta for Research Orchestrator Driver

## MODIFIED Requirements

### Requirement: Full Gate-Chain Sequencing

`run_candidate_pipeline()` MUST remain the single state-dispatch loop. Legacy unprofiled campaigns MUST retain their compatible path. Profile-bound campaigns MUST require owned pre-hash generated source/attestation-plan authority, independently observed decisive runs, complete trial/search-cost evidence, causal PASS before OOS, statistical OOS policy, true walk-forward, and one professional summary before unchanged freeze authority. Missing, echoed, foreign, drifted, or claimed-uncommitted prerequisites MUST return `INCONCLUSIVE` before reserving, launching, or spending OOS.

(Previously: the driver sequenced ordinary backtest, optimization, OOS, temporal-stability walk-forward, sensitivity, Monte Carlo, and freeze without composing all professional evidence.)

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

#### Scenario: Professional prerequisite is absent
- GIVEN a profile-bound candidate lacks required causal, trial, fidelity, or forward evidence
- WHEN the driver reaches the dependent stage
- THEN it returns `INCONCLUSIVE` without fabricating evidence or using another driver

#### Scenario: Generated attestation authority is absent
- GIVEN source, plan, profile, or pre-compile hash binding is absent or foreign
- WHEN the profile-bound driver starts decisive work
- THEN it refuses before OOS reservation or process launch

### Requirement: Resume-on-Restart Is Idempotent

Re-invoking the driver MUST re-read persisted state, attempt ownership, and canonical bindings. It MUST reuse verified committed evidence with zero spawn, MUST NOT redispatch claimed-uncommitted work without explicit recovery, MUST NOT repeat OOS or completed decisive work, and MUST append the summary only after referenced evidence is durable.

(Previously: resume skipped completed write-once state steps but did not define ordering for professional trial and summary evidence.)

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
