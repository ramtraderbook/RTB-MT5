# Tasks: Complete Professional Approval Orchestration

## Review Workload Forecast

Estimated remaining change: 1,100-1,700 lines; each PR4a target <=400.
Delivery: auto-chain; PR4a-1 -> PR4a-2 -> PR4a-3 -> PR4b -> PR5, stacked to main.

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Focused test command | Runtime harness | Rollback boundary |
|---|---|---|---|---|
| PR4a-1 | Authority/projection and shared bypass gates | `.venv/Scripts/python.exe -m pytest backend/tests/test_profile_capture.py backend/tests/test_causal_observer.py backend/tests/test_approval_gate.py -q` | SQLite: append/reload authority; direct OOS/freeze refuse | Revert migration, projection, repository, gate calls; preserve rows |
| PR4a-2 | One attested diagnostic boundary | `.venv/Scripts/python.exe -m pytest backend/tests/test_professional_receipts.py backend/tests/test_causal_observer.py -q` | Owned fake tester: one spawn correlates report/log/receipt | Revert diagnostic contract, adapter, producer, and v2 derivation |
| PR4a-3 | Production root and exact replay | `.venv/Scripts/python.exe -m pytest backend/tests/test_orchestrator_bootstrap.py backend/tests/test_orchestrator_driver.py backend/tests/test_production_path_integration.py -q` | Real root + fake boundary: replay zero spawns; claimed crash refuses | Revert root/driver/replay wiring; retain evidence |
| PR4b | True WFO/resume | `.venv/Scripts/python.exe -m pytest backend/tests/test_walkforward_config.py backend/tests/test_walkforward_folds.py backend/tests/test_walkforward_runner.py backend/tests/test_orchestrator_driver.py -q` | Crash after plan/freeze/OOS; resume only unfinished work | Revert WFO composition; preserve charged trials/OOS |
| PR5 | Projection/proof/docs | `.venv/Scripts/python.exe -m pytest backend/tests/test_production_path_integration.py backend/tests/test_tester_structural_guard.py -q` | Pinned MT5, MCP stdio, real API/DB Playwright | Revert read projections and docs; preserve evidence |

## Completed Foundations

- [x] 1.1-1.4 PR1a/PR1b: profile provenance, doctor, guided immutable selection, docs.
- [x] 2.1-2.2b PR2: receipt v3, authenticated attempts, exclusive execution, statistics/search cost.

## Phase 3: Authenticated Causality

- [x] 3.1-3.2 PR3a: RED identity/coverage threats; canonical identity, manifest, order/window validation.
- [x] 3.3-3.4 PR3b: RED forgery/replay/direct-read threats; authenticated authority, coordinator contract, exact precondition.

## Phase 4: Producer, WFO, and Shared Gates

- [x] 4.1 PR4a-1 RED in `test_profile_capture.py`, `test_causal_observer.py`, and `test_approval_gate.py`: absent/drifted authority or either hash, malformed manifest/warm-up, invalid/ambiguous IANA time, and direct writer/freeze bypass refuse mutation.
- [x] 4.2 PR4a-1: add immutable authority migration/repository and dual-hash projection in `storage/{schema,campaigns}.py`; make `campaign/{service,approval_gate}.py` call the same reloading precondition.
- [x] 4.3 PR4a-2 RED: substitute each axis—attempt/reservation/receipt; report/log digests; campaign/candidate/design/code; profile hashes; terminal/dataset/parameters/period/window; authority bytes/digest—at every applicable receipt/outcome/envelope binding; none PASS.
- [x] 4.4 PR4a-2: implement one-claim diagnostics with explicit reservation, receipt, signed outcome, and signed-envelope bindings for every 4.3 axis.
- [ ] 4.5 PR4a-3 RED: repeat every 4.3 substitution through identical OOS/freeze checks; noncanonical bytes, ownership/claim/replay threats fail before spawn/OOS; exact replay does zero work.
- [ ] 4.6 PR4a-3: wire sole producer/replay and exhaustive canonical-rehash shared gate; preserve legacy routing.
- [ ] 4.7 PR4b RED: future selection, incomplete trials, freeze mutation, crash-after-freeze resume, and OOS replay fail closed.
- [ ] 4.8 PR4b: persist rolling/anchored plan, every trial, immutable selection, next-window validation, stitching, summary, and crash-safe resume through `walkforward/` and the coordinator.

## Phase 5: Projection and Proof

- [ ] 5.1 Add read-only dossiers; API/React never launch testers or write evidence.
- [ ] 5.2 Prove MCP/TUI -> driver -> pinned MT5 -> API/database -> Playwright; drift is inconclusive.
- [ ] 5.3 Update architecture/roadmap/use guide; run backend/frontend/static/migration/no-order checks.
