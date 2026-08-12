# Tasks: Close P0-P2 Audit Backlog

## Review Workload Forecast

Estimated changed lines: 900-1,300
Delivery strategy: auto-chain; WU1 -> WU2 -> WU3 -> WU4
Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: feature-branch-chain
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|---|---|---|---|---|---|
| 1 | Usage/exit gate | PR1, tracker base | `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_campaign_usage.py backend/tests/test_flow_verification.py` | Hand-check `2+3+2+3+2+1+1=14.0` | campaign/flow/MCP files |
| 2 | Deal fidelity | PR2, PR1 base | `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_storage_ingest.py backend/tests/test_analytics_pairing.py` | Tester-report round-trip | clock/storage/analytics/reporting |
| 3 | Terminal preflight | PR3, PR2 base | `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_tester_process.py backend/tests/test_mcp_launcher.py` | Owned-PID fake lifecycle | tester/MCP files |
| 4 | Migration/frontend | PR4, PR3 base | `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_storage_migration_cli.py` | Actual DB restore drill + 8 MT5 E2E | CLI/config/DB swap |

## Phase 1: Authoritative Enforcement

- [x] 1.1 RED: test ignored caller extras, concurrent row ordinals, deterministic `14.0`, and repeatability in `test_campaign_usage.py`/`test_mcp_verification.py`.
- [x] 1.2 GREEN: update `campaign/{limits,usage}.py`, `storage/strategy_designs.py`, `flow/{verification,minting}.py`, and `mcp/verification.py` to derive and persist all usage from the stored design row.
- [x] 1.3 RED: add unobserved-exit and no-exit-control cases to `test_flow_{generation,verification}.py`.
- [x] 1.4 GREEN: add one `flow/semantics.py` predicate; enforce it in generation/minting before the evidence floor.

## Phase 2: Evidence Fidelity

- [x] 2.1 RED: test unknown-offset round-trip without a public UTC label, UTC audit, linkage, identity-less overlap degradation, identified overlap, and non-overlap.
- [x] 2.2 GREEN: add `clock.py` basis/value types; wire storage, audit, analytics, and reporting without schema 30 or timezone inference.

## Phase 3: Process and Migration Safety

- [x] 3.1 RED: test exact-path incumbent refusal, lifecycle/cleanup failures, and zero signals to unrelated PIDs.
- [x] 3.2 GREEN: implement owned-process context in `tester/process.py` and research-only preflight in `mcp/__main__.py`; cleanup failure blocks lazy serving.
- [x] 3.3 RED: create `test_storage_migration_cli.py` for migration and restore destination symlink/WAL refusal, 26->29, pre/post-swap injected failures, collision-safe artifact retention, and byte-exact restore.
- [x] 3.4 GREEN: create `storage/migration_cli.py` with migrate/verify/restore, SHA-256 backup, attestation, integrity, rowid audit, and no down-migration.
- [x] 3.5 RED/GREEN: capture default Vitest failure, set `test.maxWorkers=1` in `vite.config.ts`, then pass test/lint/build.

## Phase 4: Normalize, Validate, Deliver

- [x] 4.1 Before freeze only, run needed `ruff check --fix` on touched paths; never `ruff format`; confirm diff/modes.
- [x] 4.2 Run focused tests, full `pytest -q`, read-only Ruff, frontend test/lint/build, structural no-trade scan, and the independent `14.0` calculation.
- [x] 4.3 Stop consumers; checkpoint the WAL-backed schema-29 state into `RTB-MT5/research.db`, create and hash-verify the offline backup, verify ledger/integrity/rowids, and prove isolated restore byte-equality. The prior schema-26 observation described the main file before its committed WAL state was checkpointed; no second 26->29 migration was required.
- [x] 4.4 Export documented `RTB_*` opt-ins; collect `pytest -m "mt5live or real_terminal"` as exactly 8 tests, then run all 8 green.
- [x] 4.5 Freeze; run one immutable Judgment Day receipt with two blind judges and at most two fix/re-judgment rounds; re-review any changed byte.
- [x] 4.6 Stage reviewed paths individually; validate the approved receipt at `post-apply`, `pre-commit`, `pre-push`, `pre-pr`, and `release`.
- [x] 4.7 Commit conventionally; push, fast-forward merge/push main, and verify the remote. Worktree and branch cleanup is a parent orchestration postcondition performed after the repository-local archive mutation.
