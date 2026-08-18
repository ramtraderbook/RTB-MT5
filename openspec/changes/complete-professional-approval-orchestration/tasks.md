# Tasks: Complete Professional Approval Orchestration

## Review Workload Forecast

Estimated remaining change: 900–1,300 authored lines; every review target ≤400.
Delivery strategy: auto-chain; PR3a → PR3b → PR4a → PR4b → PR5, each stacked to main.

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

### Work Units

| Unit | Goal / estimate | Focused evidence | Runtime / rollback |
|---|---|---|---|
| PR3a | Identity, manifest, validator (220–320) | `C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest backend/tests/test_causality.py -q` | N/A: pure validation / revert causal types+validator |
| PR3b | Authority, coordinator contract, shared precondition (260–380) | `C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest backend/tests/test_causal_observer.py backend/tests/test_orchestrator_driver.py -q` | SQLite integration, no MT5 / revert causal storage+contract |
| PR4a | Real producer and OOS/freeze wiring (300–400) | `C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest backend/tests/test_professional_orchestrator.py backend/tests/test_approval_gate.py -q` | receipt-bound fake tester / revert composition+wiring |
| PR4b | True WFO/resume (300–400) | `C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest backend/tests/test_professional_walkforward.py -q` | crash-boundary harness / revert WFO additions |
| PR5 | Proof/dossier/docs (≤400 per slice) | operator + structural suites | pinned MT5/Playwright / revert projections+docs |

## Completed Foundations

- [x] 1.1–1.4 PR1a/PR1b: profile provenance, doctor, guided immutable selection, docs.
- [x] 2.1–2.2b PR2: receipt v3, authenticated attempts, exclusive execution, statistics/search cost.

## Phase 3: Authenticated Causality

- [x] 3.1 **Supersedes unsafe staged PR3**: RED synthetic-2099, partial/duplicate/mixed/out-of-order manifest, and missing/mixed identity. Manual append/signature authority remains assigned to PR3b task 3.3.
- [x] 3.2 PR3a: add `CausalRunIdentity`, canonical exact dependency manifest, complete order/window validation.
- [x] 3.3 RED: arbitrary `CausalityResult`, replay, direct read, and absent coordinator authority cannot project PASS.
- [x] 3.4 PR3b: reuse PR2 `EvidenceAuthority`; authenticated append/read; minimal `ProfessionalEvidenceCoordinator` contract; fail closed without producer.

## Phase 4: Producer, WFO, and Shared Gates

- [ ] 4.1 RED: no honest producer, receipt/diagnostic drift, OOS-writer bypass, freeze bypass; all refuse before decisive mutation.
- [ ] 4.2 PR4a: derive/persist evidence at the real diagnostic/tester receipt boundary; call the same precondition from OOS writer and freeze.
- [ ] 4.3 RED: future selection, incomplete trials, freeze mutation, crash-after-freeze resume, OOS-crash non-replay.
- [ ] 4.4 PR4b: persist true rolling/anchored WFO plan, trials, freeze, validation, stitching, and resume through the same coordinator.

## Phase 5: Projection and Proof

- [ ] 5.1 Add read-only dossiers; API/React never launch testers or write evidence.
- [ ] 5.2 Prove MCP/TUI → driver → pinned MT5 → API/database → Playwright; drift is inconclusive.
- [ ] 5.3 Update architecture/roadmap/use guide; run backend/frontend/static/migration/no-order checks.
