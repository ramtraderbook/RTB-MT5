# Tasks: Complete Professional Approval Orchestration

## Review Workload Forecast

Remaining: 1,200-1,800 lines; every unit <=400.
Delivery: auto-chain; PR4a-3b3 fresh review -> 3c -> PR4b -> PR5.

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

### Suggested Work Units

| Unit / dependency | Focused test | Runtime harness | Rollback |
|---|---|---|---|
| 3b-3 fresh review / 3b-2 | `.venv/Scripts/python.exe -m pytest backend/tests/test_tick_attestation.py -q` | `.venv/Scripts/python.exe -m pytest backend/tests/test_orchestrator_live_e2e.py -m real_terminal -q`: MN1/gap/DST boundaries | Revert 4.8c-d full candidate (<=400); retain 3b-2 |
| 3c / 3b-3 | `.venv/Scripts/python.exe -m pytest backend/tests/test_orchestrator_bootstrap.py backend/tests/test_orchestrator_driver.py backend/tests/test_approval_gate.py backend/tests/test_production_path_integration.py -q` | Real root + owned fake tester: replay zero spawns | Revert adapter/root/gates |

## Completed Foundations

- [x] 1.1-3.4 PR1-PR3: profile/receipt provenance, causal identity, authenticated precondition.

## Phase 4: Producer, WFO, and Shared Gates

- [x] 4.1-4.2 PR4a-1: authority/precondition RED; immutable dual-hash authority and shared gate.
- [x] 4.3 PR4a-2 RED: substitute each axis—attempt/reservation/receipt; report/log digests; campaign/candidate/design/code; profile hashes; terminal/dataset/parameters/period/window; authority bytes/digest—at every applicable receipt/outcome/envelope binding; none PASS.
- [x] 4.4 PR4a-2: bind one-claim reservation, receipt, outcome, and envelope.
- [x] 4.5-4.6 PR4a-3a: ownership/lifecycle RED; ledger-free one-spawn primitive and compatible wrapper.
- [x] 4.7 PR4a-3b RED: malformed START/END or runtime/session/DST/tick drift cannot attest Model 4.
- [x] 4.8 PR4a-3b: emit bound frames; verify canonical full-`MqlTick` stream against pinned `CopyTicksRange`.
- [ ] 4.8a PR4a-3b2 RED in `test_tick_attestation.py`, `test_tester_backtest.py`, and `test_professional_receipts.py`: missing/reordered/substituted per-dependency `source_open`, `source_close`, availability, decision-server-time, or warm-up; substituted stream/frame digests; and zero/multiple runner or log attribution refuse.
- [x] 4.8b PR4a-3b2: extend `tester/{attestation,backtest,receipt}.py` END/verifier and receipt/post-run/result with stream count/digest and frame digest; capture exactly one same-spawn report, frames, attributed log, and receipt.
- [x] 4.8c PR4a-3b3 RED in `test_tick_attestation.py`: MN1/calendar duration, gaps/DST, and absent next-newer boundary refuse; `PeriodSeconds`-derived close is never accepted.
- [x] 4.8d PR4a-3b3: in `tester/attestation.py`, read `source_close` from real `iTime(pinned timeframe, shift-1)`; require `shift>0`, `close>open`, and `close<=decision_server_time`; missing/out-of-order boundaries fail closed without `PeriodSeconds` arithmetic.
- [ ] 4.9 PR4a-3c RED: substitute report/log/frame or every 4.3 axis through receipt/outcome/envelope/OOS/freeze; direct bypass refuses, claimed work never redispatches, exact replay spawns zero.
- [ ] 4.10 PR4a-3c: atomically wire persisted authority in `orchestrator/{models,__main__,driver}.py`; canonical-rehash every binding in the shared OOS/freeze precondition.
- [ ] 4.11 PR4b RED: future selection, incomplete trials, freeze mutation, crash-after-freeze resume, and OOS replay fail closed.
- [ ] 4.12 PR4b: persist rolling/anchored plan, trials, immutable selection, next-window validation, stitching, summary, and crash-safe resume through `walkforward/`/coordinator.

## Phase 5: Projection and Proof

- [ ] 5.1 Add read-only dossiers; API/React never launch or write.
- [ ] 5.2 Prove MCP/TUI -> driver -> pinned MT5 -> API/database -> Playwright; drift is inconclusive.
- [ ] 5.3 Update architecture/roadmap/guide; run backend/frontend/static/migration/no-order checks.
