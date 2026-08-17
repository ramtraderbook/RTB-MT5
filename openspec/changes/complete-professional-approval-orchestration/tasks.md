# Tasks: Complete Professional Approval Orchestration

## Review Workload Forecast

Estimated changed lines: 1,500–2,200 authored lines
Delivery strategy: auto-chain; PR 1a → PR 1b → PR 2 → PR 3 → PR 4 → PR 5
Budget: every implementation target stays ≤400 authored lines; reviewed SDD artifacts count separately only where repository convention permits.

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Focused test command | Runtime harness | Rollback boundary |
|---|---|---|---|---|
| 1a | Capture/doctor | `./.venv/Scripts/python.exe -m pytest backend/tests/test_profile_capture.py backend/tests/test_doctor.py -q` | `./.venv/Scripts/python.exe -m rtb.doctor --json` | Migration/probe/doctor |
| 1b | Selection/UI/docs | `./.venv/Scripts/python.exe -m pytest backend/tests/test_api_campaign_create.py -q` | `npm --prefix frontend run test:e2e -- professional-workflow.spec.ts` | Creation API/UI/guide |
| 2 | Receipts/statistics | `./.venv/Scripts/python.exe -m pytest backend/tests/test_professional_statistics.py backend/tests/test_professional_receipts.py -q` | `./.venv/Scripts/python.exe -m pytest backend/tests/test_professional_receipts_live.py -m real_terminal -q` | Receipts/trials/calculators |
| 3 | Causality | `./.venv/Scripts/python.exe -m pytest backend/tests/test_causal_observer.py backend/tests/test_orchestrator_driver.py -q` | `./.venv/Scripts/python.exe -m pytest backend/tests/test_causal_observer_live.py -m real_terminal -q` | Telemetry/observer/hook |
| 4 | WFO/coordinator | `./.venv/Scripts/python.exe -m pytest backend/tests/test_professional_walkforward.py backend/tests/test_professional_orchestrator.py -q` | `./.venv/Scripts/python.exe -m pytest backend/tests/test_professional_approval_live.py -m real_terminal -q` | WFO/coordinator |
| 5 | Proof/dossier/docs | `./.venv/Scripts/python.exe -m pytest backend/tests/test_professional_operator_flow.py backend/tests/test_tester_structural_guard.py -q` | `./.venv/Scripts/python.exe scripts/real_mt5_professional_fixture.py --json && npm --prefix frontend run test:e2e -- professional-workflow.spec.ts` | Projection/UI/fixture/docs |

## Phase 1a: Profile and Doctor (PR 1a)

- [x] 1.1 RED `test_profile_capture.py`: foreign PID; concurrent lease; spawn failure; timeout; child crash; ownership gap; missing declaration; immutable correction; foreign process survives.
- [x] 1.2 Create migration 037 provenance/supersession/operation tables; implement owned read-only `tester/profile_probe.py` and `doctor/{service,__main__}.py`.
- [x] 1.2a Corrective regression unit: register the read-only probe in the exact structural import boundary, include migration-037 tables in cumulative schema inventories, cover every new guarded identity/rowid, and advance gapless migration tripwires to 37.
- [x] 1.2b Independent profile-authority correction: require provenance-bound schema v2 with MT5 Model 4 for doctor readiness, validate v2 values through `TesterExecutionProfile`, reject semantically invalid fresh input without mutation, and project malformed historical v2 bindings as `LEGACY`/`INCONCLUSIVE`.

## Phase 1b: Guided Selection (PR 1b)

- [x] 1.3 RED API/React: reject raw JSON; show profiles/provenance/blockers; separate creation from activation.
- [x] 1.3a Regression alignment: update legacy operator/research API harnesses to seed and select an immutable READY schema-v2 Model-4 profile by ID without weakening raw-JSON rejection.
- [x] 1.4 Implement stored-profile API/React selection; document doctor, confirmation, and restart in `docs/GUIA_DE_USO.md`.

## Phase 2: Receipts and Statistics (PR 2)

- [x] 2.1 RED: incomplete attestation/trials, units/pairing, denominators, or stress are inconclusive; failed trials remain charged.
- [x] 2.2 Add two-stage receipt-v3 reservation/post-run evidence, atomic attempts, complete trials/search cost, and `analytics/professional.py` calculators.
- [x] 2.2a Final corrective round: charge canonical pre-dispatch reservations, bind typed observed period/parameters/window/report evidence by digest, refuse mismatch before mutation, and preserve exact replay idempotence.
- [x] 2.2b Independent receipt-ownership correction: add a stable pre-dispatch attempt nonce, require the numeric candidate row to match the reservation's domain identity inside the reservation transaction, enforce one global receipt claim, and preserve legal negative-rowid history without weakening reinsert guards.

## Phase 3: Causality (PR 3)

- [ ] 3.1 RED: future timestamps reject; missing/failed/prose-only evidence is inconclusive; unresolved causality launches no OOS.
- [ ] 3.2 Extend diagnostics/semantics; add digest-bound `flow/causal_observer.py` and enforce PASS pre-OOS.

## Phase 4: WFO and Coordination (PR 4)

- [ ] 4.1 RED: future selection, freeze mutation, incomplete trials, crash-after-freeze resume, and OOS-crash non-replay.
- [ ] 4.2 Persist WFO plan/trials/freeze/validation; implement rolling/anchored adapters, forward stitching, and resume.
- [ ] 4.3 Add `orchestrator/professional.py`; preserve the single driver, legacy route, write-once summary, and unchanged freeze.

## Phase 5: Projection and Proof (PR 5)

- [ ] 5.1 Add read-only dossier projections/frontend tests; API/React never launch testers or mutate evidence.
- [ ] 5.2 Prove TUI/LLM MCP stdio → driver → pinned MT5 → decision → real API/database → Playwright; drift is inconclusive.
- [ ] 5.3 Update `docs/{ARCHITECTURE,ROADMAP,GUIA_DE_USO}.md`; run pytest, ruff, frontend, migration, and no-order-mutation checks.
