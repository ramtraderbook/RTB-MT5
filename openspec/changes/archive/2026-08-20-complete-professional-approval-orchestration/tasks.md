# Tasks: Complete Professional Approval Orchestration

## Review Workload Forecast

Forecast: 2,700-3,970 lines; 11 slices, each 120-400.

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High
Delivery strategy: auto-chain

### Suggested Work Units

| Unit (lines) | Focused test | Runtime | Rollback |
|---|---|---|---|
| PR5a ledger (260-380) | `pytest backend/tests/test_storage_schema_migration_043.py -q` | v42->43/reopen/race | migration/repository |
| PR5b promotion (220-340) | `pytest backend/tests/test_optimization_promotion.py -q` | golden replay | promotion |
| PR5c exploratory (280-400) | `pytest backend/tests/test_exploratory_receipt.py -q` | owned Model1 bars | exploratory receipt |
| PR5d coordinator (300-400) | `pytest backend/tests/test_staged_optimization_resume.py -q` | crash/retry/replay | coordinator |
| PR5e gate (220-340) | `pytest backend/tests/test_optimization_gate.py -q` | fidelity rerank | gate |
| PR5f WFO (280-400) | `pytest backend/tests/test_professional_walkforward_resume.py -q` | frozen folds | WFO adapter |
| PR5g lineage (300-400) | `pytest backend/tests/test_professional_evidence.py backend/tests/test_api_projections.py -q` | dossier replay | lineage/projection |
| PR5h pin (260-390) | `pytest backend/tests/test_tester_tickdata.py backend/tests/test_tick_attestation.py -q` | scoped readbacks | manifest-v2 |
| PR5i ownership (180-300) | `pytest backend/tests/test_profile_capture.py backend/tests/test_tester_structural_guard.py -q` | owned/foreign probe | process seam |
| PR5j live (280-400) | `pytest backend/tests/test_production_path_integration.py -m real_terminal -q` | Research-01/API/browser | gated proof |
| PR5k closure (120-220) | `pytest backend/tests -q` | full/no-order | docs/checks |

## Completed Foundations

- [x] 1.1-4.8d Provenance, profiles, causality, receipts, owned Model4, and boundaries.
- [x] 4.8e-4.8l Generation authority and owned/composite attestation.
- [x] 4.9-4.12 Strict production/OOS gates and true-WFO resume.
- [x] 5.1 Read-only API/React dossier.

## Phase 5: Staged Fidelity and Proof

- [x] 5.2a RED migration 043: mutation, duplicate authority, ambiguous recovery, and legacy impersonation refuse.
- [x] 5.2b GREEN `storage/{schema,evidence}.py`: append-only staged authorities/repositories.
- [x] 5.2c RED promotion: quantization, plateaus, ties, non-finite, `K/minK`, diversity, byte replay.
- [x] 5.2d GREEN `optimization/{models,config,promotion}.py`: canonical promotion-v1 policy/root.
- [x] 5.2e RED exploratory receipt: require owned Model1/M1/window/bar/report; reject drift/decisive use.
- [x] 5.2f GREEN `tester/exploratory.py`: reproducible `M1OhlcDatasetIdentity` and non-decisive receipt.
- [x] 5.2g RED coordinator: every crash boundary, charged retry, ambiguous claim, zero-spawn replay.
- [x] 5.2h GREEN orchestrator: one-pass claims/recovery, screening, promotion, decisive resume.
  - [x] 5.2i RED gate: incomplete/mixed shortlist, Model1 winner, inflated best, non-Model4 winner refuse.
  - [x] 5.2j GREEN optimization gate: recompute complete Model4 shortlist; count one accepted pass.
  - [x] 5.2k RED WFO: future/expanded shortlist, incomplete retry, validation replay, Model1 refuse.
  - [x] 5.2l GREEN WFO: frozen-shortlist-only Model4 training/validation and selections.
- [x] 5.2m RED lineage/dossier: missing roots/attempts/categories/retries or contradiction is inconclusive.
- [x] 5.2n GREEN evidence/API/React: categorized cost and complete lineage; never recompute PASS.
- [x] 5.2o RED pin: incomplete/expanded scope or relevant drift refuses; unrelated mutation stable.
- [x] 5.2p GREEN tester/campaign: scoped pre/consumed/post proof; verify partial code.
- [x] 5.2q RED ownership: external ctypes, foreign/incomplete owner, bounds, timeout, partial/substituted read refuse.
- [x] 5.2r GREEN process/profile seam: centralize Windows operations; verify partial seam/cleanup.
- [x] 5.2s RED/PROOF controlled non-edge same candidate: MCP through nine transitions in one DB, authenticated receipts, read-only API, GET-only Playwright, and drift=no package.
- [x] 5.2t GREEN Research-01 technical proof: ownership, evaluation-scoped pin, independent Model1/Model4 observation, drift/fail-closed, timings and no-order evidence; record PASS/REJECT/INCONCLUSIVE honestly without requiring profitable edge or real approval.
- [x] 5.3 Docs and full backend/frontend/static/migration/rollback/diff/no-order verification, explicitly separating controlled approval-path evidence from real-terminal edge-neutral evidence.
