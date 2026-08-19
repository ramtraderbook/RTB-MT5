# Tasks: Complete Professional Approval Orchestration

## Review Workload Forecast

Estimate: 1,600-2,200 lines; slices <=400. Chain G1a -> G1b -> G2a -> G2b -> PR4a-3c -> PR4b -> PR5.

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

### Suggested Work Units

| Unit (estimate) | Focused test command | Runtime harness | Rollback boundary |
|---|---|---|---|
| G1a ledger (180-280) | `.venv/Scripts/python.exe -m pytest backend/tests/test_generation_attempt_storage.py -q` | Same test: repair and seed/status crashes | Revert attempt migration/repository |
| G1b instrumentation (240-360) | `.venv/Scripts/python.exe -m pytest backend/tests/test_flow_generation.py -q` | `.venv/Scripts/python.exe -m pytest backend/tests/test_flow_generation_live.py -m real_terminal -q`: repaired EA generate/compile | Revert bundle/deps/goldens; retain G1a |
| G2a ownership (200-320) | `.venv/Scripts/python.exe -m pytest backend/tests/test_owned_process.py backend/tests/test_tester_process.py -q` | Fake Job/PID-creation, lease, journal/report snapshots | Revert process evidence API |
| G2b observer (240-360) | `.venv/Scripts/python.exe -m pytest backend/tests/test_tick_attestation.py backend/tests/test_tester_backtest.py backend/tests/test_professional_receipts.py -q` | `.venv/Scripts/python.exe -m pytest backend/tests/test_orchestrator_live_e2e.py -m real_terminal -q`: owned Model 4 | Revert observer/receipt; retain G2a |
| PR4a-3c (250-380) | `.venv/Scripts/python.exe -m pytest backend/tests/test_professional_receipts.py backend/tests/test_orchestrator_driver.py backend/tests/test_approval_gate.py -q` | Production root + fake tester: replay spawns zero | Revert adapters/root/gates |
| PR4b (280-390) | `.venv/Scripts/python.exe -m pytest backend/tests/test_professional_walkforward_resume.py backend/tests/test_orchestrator_driver.py -q` | Owned fake tester: rolling/anchored crash-resume and one OOS | Revert WFO records/coordinator |

## Completed Foundations

- [x] 1.1-4.8d: provenance, causality, authenticated bindings, owned Model 4, calendar boundaries.

## Phase 4: Generation, Producer, WFO, and Shared Gates

- [x] 4.8e G1a RED in `backend/tests/test_generation_attempt_storage.py`: success/selection reject missing, duplicate, foreign-attempt/seed, EX5-drift authority and non-success; code-status crash resumes.
- [x] 4.8f G1a GREEN in `storage/{schema,generation_attempts}.py`: append authority/status; enforce exact cardinality/bindings; rehash committed EX5 before success; forbid failed/aborted selection.
- [x] 4.8g G1b RED in `backend/tests/test_flow_generation.py`: invalid lifecycle/probes, injection, drift, or failed-attempt selection refuses before compile/mint.
- [x] 4.8h G1b GREEN in flow generation/deps and tester attestation: instrument pre-hash; resume seed; append code/status; select one success.
- [x] 4.8i G2a RED in `test_owned_process.py`/`test_tester_process.py`: origin rejects post-run facts; owner sealing rejects foreign origin, reused PID, lease drift, timeout, or gap without foreign termination.
- [x] 4.8j G2a GREEN in `owned_process.py`/`tester/process.py`: launcher emits spawn-only identity; process owner seals journal-after/report evidence against its digest.
- [x] 4.8k G2b RED in attestation/backtest/receipt tests: reconstructed origin, snapshot rewrite, artifact/composite substitution, or foreign seal never commits.
- [x] 4.8l G2b GREEN in `tester/{attestation,backtest,receipt}.py`: canonical composite digest propagates observer -> receipt -> commit and is rehashed at each boundary.
- [x] 4.9 PR4a-3c RED: substitute bindings through receipt/outcome/envelope/OOS/freeze; bypass/redispatch refuse; replay spawns zero.
- [x] 4.10 PR4a-3c GREEN in `backend/src/rtb/orchestrator/{models,__main__,driver}.py`: wire strict adapters and shared canonical-rehash precondition before OOS.
- [x] 4.11 PR4b RED in `backend/tests/test_professional_walkforward_resume.py`: future/incomplete selection, freeze mutation, claimed validation, crash/replay, or non-forward stitching refuses.
- [x] 4.12 PR4b GREEN in `backend/src/rtb/walkforward/professional.py`, driver, and schema: freeze plan; persist trials/cost, selection, next validation, stitching, summary, and resume.

## Phase 5: Projection and Proof

- [ ] 5.1 Add read-only dossiers; API/React never launch or write.
- [ ] 5.2 Prove MCP/TUI -> driver -> pinned MT5 -> API/database -> Playwright; drift is inconclusive.
- [ ] 5.3 Update docs; run backend/frontend/static/migration/no-order checks.
