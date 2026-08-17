# Delta for Research Orchestrator Driver

## MODIFIED Requirements

### Requirement: Full Gate-Chain Sequencing

`run_candidate_pipeline()` MUST remain the single state-dispatch loop. Legacy unprofiled campaigns MUST retain their existing compatible path. Profile-bound campaigns MUST additionally coordinate attested decisive runs, complete trial/search-cost evidence, causal PASS before OOS, statistical OOS policy, true walk-forward, and one professional summary before invoking the unchanged freeze authority. Missing or drifted prerequisites MUST return `INCONCLUSIVE` before spending OOS.

(Previously: the driver sequenced ordinary backtest, optimization, OOS, temporal-stability walk-forward, sensitivity, Monte Carlo, and freeze without composing all professional evidence.)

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

### Requirement: Resume-on-Restart Is Idempotent

Re-invoking the driver MUST re-read persisted state and attempt identities. It MUST reuse verified committed evidence, MUST NOT repeat OOS or completed decisive work, and MUST append the professional summary only after all referenced evidence is durable.

(Previously: resume skipped completed write-once state steps but did not define ordering for professional trial and summary evidence.)

#### Scenario: Crash after a decisive commit
- GIVEN a decisive receipt committed before a crash but its state response did not return
- WHEN the driver resumes
- THEN it verifies and reuses the receipt without redispatch

#### Scenario: Crash before summary commit
- GIVEN all component evidence is durable and no summary exists
- WHEN the driver resumes
- THEN it appends exactly one summary and continues to the existing freeze gate
