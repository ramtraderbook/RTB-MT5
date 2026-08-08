# Tasks: Close Priority Backlog 1–6

## Review Workload Forecast

| Field | Value |
|---|---|
| Estimated changed lines | 1,200–1,800 (352 committed; 524 uncommitted) |
| 400-line budget risk | High |
| Chained PRs recommended | Yes |
| Suggested split | PR 1 → PR 2 → PR 3 → PR 4 → PR 5 → PR 6 |
| Delivery strategy | auto-chain |
| Chain strategy | feature-branch-chain |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: feature-branch-chain
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Likely PR/base | Focused test command | Runtime harness | Rollback boundary |
|---|---|---|---|---|---|
| 1 | Provenance, OOS reuse, closed preflights | PR 1 / tracker (`49e800f7`, complete) | `pytest backend/tests/test_storage_ingest.py backend/tests/test_orchestrator_driver.py -q` | Crash/resume test | Revert `49e800f7` |
| 2 | Resumable sensitivity evidence | PR 2 / PR 1 | `pytest backend/tests/test_sensitivity_models.py backend/tests/test_sensitivity_gate.py backend/tests/test_orchestrator_driver.py -q` | Partial-grid resume test | Context columns/callbacks/gate |
| 3 | Mandatory tick-source declaration | PR 3 / PR 2 | `pytest backend/tests/test_orchestrator_driver.py backend/tests/test_orchestrator_launcher.py -q` | CLI prelaunch refusal | Driver/CLI wiring |
| 4 | Superseding attestation and rowid guards | PR 4 / PR 3 | `pytest backend/tests/test_storage_schema_migration_019.py backend/tests/test_storage_rowid_audit.py backend/tests/test_storage_attestation.py -q` | Fresh and v26 SQLite replay | Migrations 027–028 |
| 5 | Drawdown and nonblocking MCP | PR 5 / PR 4 | `pytest backend/tests/test_analytics_deals.py backend/tests/test_audit_runner.py backend/tests/test_mcp_server.py -q` | Concurrent SDK ticker | Analytics/audit/MCP |
| 6 | Warnings, docs, final proof | PR 6 / PR 5 | `pytest -q`; `ruff check backend/src backend/tests`; `npm test`; `npm run build` | Attestation/rowid audits | Tests/docs |

## Phase 1: Provenance and Dispatch Safety

- [x] 1.1 RED: prove atomic failure/reuse, OOS crash-resume, and zero launch for every closed-campaign state in `test_{storage_ingest,orchestrator_driver}.py`.
- [x] 1.2 GREEN: implement `CandidateStageBinding`, conflict handling, OOS reuse, and dispatch preflights (`49e800f7`).
- [x] 1.3 RED: prove omitted/moved source or invalid window launches nothing and preserves state; identical source stays single-pinned.
- [x] 1.4 GREEN: require and wire `tick_pin_terminal_dir` in `driver.py` and `orchestrator/__main__.py`.

## Phase 2: Sensitivity Evidence

- [x] 2.1 RED: prove metric/context conflicts fail closed and retry executes only missing grid points.
- [x] 2.2 GREEN: persist contextual `sensitivity:{index}` bindings, hash context, reload canonical metrics, and resume callbacks.
- [x] 2.3 REFACTOR: consolidate evidence validation and document required `GridPointResult.backtest_id`.

## Phase 3: Storage Integrity

- [x] 3.1 RED: prove live-copy lineage/tamper detection and fail a planted incomplete PK/UNIQUE rowid guard.
- [x] 3.2 GREEN: implement migrations 027–028, live-database-copy hashing, and derived trigger repair.
- [x] 3.3 Verify fresh/v26 replay, blessed deviations, rollback restoration, attestation, and rowid audits.

## Phase 4: Analytics and MCP

- [x] 4.1 RED: prove drawdown isolation/lower context and MCP concurrency, serialization, envelope/exception parity.
- [x] 4.2 GREEN: add finite `prior_peak_balance`, wire audit window context, and offload SDK dispatch with per-server serialization.

## Phase 5: Closure

- [x] 5.1 Remove measured backend/frontend warning causes without suppression; update `docs/ROADMAP.md` and affected contracts.
- [x] 5.2 Run focused/full implementation verification and migration/runtime harnesses; hand off independent `sdd-verify` and parent-orchestrated Judgment Day as post-apply gates.

## Phase 6: Independent-Verify Remediation

- [x] 6.1 C1 RED/GREEN: construct a deliberately incomplete PK/UNIQUE guard, derive every guarded INTEGER PRIMARY KEY and UNIQUE identity, repair missing arms in attested migration 029, and refuse unrepairable expression identities before schema/version/ledger mutation.
- [x] 6.2 C2 RED/GREEN: document that only MT5-returned history can be reconstructed while unavailable deals and their peaks remain unknowable; pin the boundary with a documentation contract test.
- [x] 6.3 VERIFY: pass focused storage/docs tests, the storage-wide suite, Ruff, and a runtime harness covering fresh v29, missing-arm repair, fail-closed refusal, copied live-database upgrades, and byte-unchanged originals.

## Post-Apply Gates

Task 6.3 completes the focused remediation boundary only. Independent
`sdd-verify` must now re-verify failed evidence revision
`sha256:89c9925fcee45b978929330f3a22b10ccc5f86f7fd8e95914d101cda119784ba`;
parent-orchestrated Judgment Day remains required after that passes. The
`sdd-apply` executor launches or adjudicates neither gate.
