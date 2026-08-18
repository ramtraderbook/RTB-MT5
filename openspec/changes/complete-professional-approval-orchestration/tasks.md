# Tasks: Complete Professional Approval Orchestration

## Review Workload Forecast

Remaining: 1,200-1,800 lines; each PR4a-3 unit <=400.
Delivery: auto-chain; PR4a-3a -> 3b -> 3c -> PR4b -> PR5, stacked to main.

Apply decision: No
Chained PRs: Yes
Chain strategy: stacked-to-main
Budget risk: High

### Suggested Work Units

| Unit / dependency | Focused test | Runtime harness | Rollback |
|---|---|---|---|
| 3a / completed 4.4 | `.venv/Scripts/python.exe -m pytest backend/tests/test_tester_backtest.py backend/tests/test_professional_receipts.py -q` | Owned registered executable: one spawn; compatible wrapper | Revert primitive/wrapper; no schema change |
| 3b / 3a | `.venv/Scripts/python.exe -m pytest backend/tests/test_causal_observer.py backend/tests/test_tester_profile.py -q` | `.venv/Scripts/python.exe -m pytest backend/tests/test_orchestrator_live_e2e.py -m real_terminal -q`: pinned MT5 stream equals `CopyTicksRange` | Revert MQL protocol, canonicalizers, verifier; retain 3a |
| 3c / 3b | `.venv/Scripts/python.exe -m pytest backend/tests/test_orchestrator_bootstrap.py backend/tests/test_orchestrator_driver.py backend/tests/test_approval_gate.py backend/tests/test_production_path_integration.py -q` | Real root + owned fake tester: replay zero spawns | Revert adapter/root/gates; retain evidence |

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
- [x] 4.5 PR4a-3a RED: second lifecycle owner, double spawn, foreign PID, lease, ownership gap, spawn failure, timeout, crash, or claimed retry refuses before spawn/mutation.
- [x] 4.6 PR4a-3a: extract ledger-free one-spawn primitive in `tester/backtest.py`; keep `run_attested_backtest()` ledger-owning and backward-compatible.
- [ ] 4.7 PR4a-3b RED: missing/duplicate/reordered/noncanonical START/END, identity/runtime/session/DST drift, and tick golden bytes, boundary widths/signedness, endian, -0, nonfinite refusal, duplicate/order, cache, or `volume_real`-only substitution cannot attest Model 4.
- [ ] 4.8 PR4a-3b: generate bound MQL START/END attestation; hash exact `RTBTICK\0`/schema header plus fixed full-`MqlTick` IEEE-bit records and independently verify pinned `CopyTicksRange` uint64 count/digest in Python.
- [ ] 4.9 PR4a-3c RED: substitute report/log/frame or every 4.3 axis through receipt/outcome/envelope/OOS/freeze; direct bypass refuses, claimed work never redispatches, exact replay spawns zero.
- [ ] 4.10 PR4a-3c: atomically wire persisted authority in `orchestrator/{models,__main__,driver}.py`; canonical-rehash every binding in the shared OOS/freeze precondition.
- [ ] 4.11 PR4b RED: future selection, incomplete trials, freeze mutation, crash-after-freeze resume, and OOS replay fail closed.
- [ ] 4.12 PR4b: persist rolling/anchored plan, trials, immutable selection, next-window validation, stitching, summary, and crash-safe resume through `walkforward/`/coordinator.

## Phase 5: Projection and Proof

- [ ] 5.1 Add read-only dossiers; API/React never launch or write.
- [ ] 5.2 Prove MCP/TUI -> driver -> pinned MT5 -> API/database -> Playwright; drift is inconclusive.
- [ ] 5.3 Update architecture/roadmap/guide; run backend/frontend/static/migration/no-order checks.
