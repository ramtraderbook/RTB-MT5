# Tasks: Phase 6 — Approved-Package Freezing

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | PR1 ~150-200 (errors+manifest+tests), PR2 ~250-300 (migration 007+repo+structural-lock tests), PR3 ~150-200 (machine refusal+matrix), PR4 ~350-450 (gate+wiring+tests) |
| 400-line budget risk | High |
| Chained PRs recommended | Yes |
| Suggested split | PR1 -> PR2 -> PR3 -> PR4 |
| Delivery strategy | auto-chain |
| Chain strategy | stacked-to-main |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | Errors + pure manifest/checksum module | PR 1 | `pytest backend/tests/test_campaign_errors.py backend/tests/test_approval_manifest.py -q` | N/A -- pure functions, no DB/MT5 | Revert `errors.py` additions + `campaign/manifest.py` |
| 2 | Migration 007: `approved_packages` + evidence write-once triggers + structural lock trigger + repository | PR 2 | `pytest backend/tests/test_storage_schema_migration_007.py backend/tests/test_storage_campaigns.py -q` | N/A -- SQLite only | Revert migration 007 block + `ApprovedPackageRepository`; `user_version` returns to 6 |
| 3 | `transition()` refusal for `APPROVED_FOR_DEMO` | PR 3 | `pytest backend/tests/test_campaign_machine.py -q` | N/A -- pure state machine | Revert guard 2.5 in `machine.py` + matrix test branch |
| 4 | Freeze gate + public API wiring + structural recheck | PR 4 | `pytest backend/tests/test_approval_gate.py backend/tests/test_campaign_integration.py -q` | N/A -- SQLite/fakes only | Revert `approval_gate.py` + `__init__.py` exports; edge returns to gate-required-but-unimplemented |

## Phase 1: Errors (PR1)
- [x] 1.1 Modify `backend/src/rtb/campaign/errors.py`: add `IncompleteApprovalEvidenceError(CampaignError)` (missing/failed/mis-bound evidence, incl. `lineage_strategy_id != strategy.strategy_id`) and `ApprovalFreezeViolationError(CampaignError)` (mirrors `OOSWriteOnceViolationError`'s bypass-attempt shape)
- [x] 1.2 Export both from `backend/src/rtb/campaign/__init__.py` (`__all__` + import block)

## Phase 2: RED — Manifest Oracle (PR1)
- [x] 2.1 RED `backend/tests/test_approval_manifest.py`: hand-derived oracle -- hard-code the expected canonical JSON string literal for a tiny fixture, assert `canonical_manifest_json()` equals it byte-for-byte AND `package_sha256()` equals `hashlib.sha256(literal.encode()).hexdigest()` (spec: byte-identical manifest and checksum)
- [x] 2.2 RED: determinism -- same inputs called twice -> identical bytes/hash; inputs built with shuffled dict insertion order -> identical canonical bytes; any single field change -> different hash (spec: deterministic canonical manifest)
- [x] 2.3 RED: `hash_ea_source()` -- streamed hash equals `hashlib.sha256` oracle over same bytes; empty file and over-10-MiB file fail closed BEFORE read (`ValueError`); read-only, no mtime/content mutation (spec: same file -> same hash, modified file -> different hash)
- [x] 2.4 RED: `code_sha256` format guard -- non-64-hex/uppercase/short string -> `ValueError`

## Phase 3: GREEN — Manifest Module (PR1)
- [x] 3.1 Create `backend/src/rtb/campaign/manifest.py`: `MANIFEST_VERSION = 1`, pure `build_manifest(*, strategy, campaign, candidate, code_sha256, oos, walk_forward, sensitivity, monte_carlo) -> dict` per design's exact field layout (params_json verbatim, floats as `repr()`, `*_json` evidence columns embedded verbatim, no DB row ids) -- satisfies 2.1-2.2
- [x] 3.2 Implement `canonical_manifest_json(manifest) -> str` (`json.dumps(sort_keys=True, separators=(",", ":"))`, UTF-8) and `package_sha256(canonical_bytes) -> str` -- satisfies 2.1-2.2
- [x] 3.3 Implement `hash_ea_source(path: Path) -> str`: `stat()`-before-read 10 MiB bound (mirror `report.py`'s `_MAX_REPORT_SIZE_BYTES` pattern), streamed 64 KiB chunks, fail-closed empty/oversize -- satisfies 2.3
- [x] 3.4 Implement `code_sha256` format validator `^[0-9a-f]{64}$` used by the manifest builder/gate -- satisfies 2.4

## Phase 4: Verify (PR1)
- [x] 4.1 Run `pytest backend/tests/test_campaign_errors.py backend/tests/test_approval_manifest.py -q` -- all green
- [x] 4.2 Refactor for clarity only -- no behavior/byte-output change; re-run 4.1

## Phase 5: Foundation — Migration 007 (PR2)
- [x] 5.1 Modify `backend/src/rtb/storage/schema.py`: additive migration 007 -- STRICT `approved_packages` (`candidate_id UNIQUE REFERENCES candidates(id)`, `manifest_json`, `code_sha256`, `package_sha256`, `recorded_at_utc` all TEXT NOT NULL); triggers `approved_packages_no_update`, `approved_packages_no_delete`, `approved_packages_one_per_candidate`. DEVIATION: `approved_packages_insert_requires_approved_candidate` (BEFORE INSERT, candidate must already be `APPROVED_FOR_DEMO`) is NOT implemented -- it is structurally incompatible with 5.3's insert-before-update ordering (the user's explicit PR2 instructions, and 6.5/13.4's "insert package FIRST, then UPDATE candidate" requirement): at insert time the candidate is still `MONTE_CARLO_PASSED`, so this trigger would abort every legitimate freeze. The user's own PR2 enumeration omits this trigger entirely; only 5.3's structural lock (candidates-side) is required and implemented.
- [x] 5.2 Same migration 007: add `no_update`/`no_delete` triggers on `monte_carlo_results`, `walk_forward_results`, `sensitivity_results` (write-once hardening, mirrors `oos_results_no_update`/`_no_delete`)
- [x] 5.3 Same migration 007: **structural lock trigger** `candidates_approved_for_demo_requires_package` BEFORE UPDATE ON `candidates` -- `RAISE(ABORT)` when `NEW.state = 'APPROVED_FOR_DEMO'` and no `approved_packages` row exists for `NEW.id`, mirroring `candidates_oos_passed_requires_passed_result` (migration 002, `schema.py:302`)
- [x] 5.4 Bump `user_version` 6->7, append-only; migrations 001-006 SQL text byte-identical (add the migration-006 golden-hash pin alongside the existing 001-005 pins)
- [x] 5.5 Modify `backend/src/rtb/storage/campaigns.py`: add `ApprovedPackageRecord` + `ApprovedPackageRepository` (`insert`/`get`, nesting-aware -- joins an already-open transaction, mirrors `SensitivityResultRepository`)

## Phase 6: RED Tests — Migration 007 + Structural Lock (PR2)
- [x] 6.1 RED `backend/tests/test_storage_schema_migration_007.py`: `user_version` bumps 6->7, `approved_packages` exists, migrations 001-006 byte-identical/golden-hash-pinned, prior tables/rows unchanged (spec: migration is additive)
- [x] 6.2 RED: `approved_packages` write-once -- direct `UPDATE` blocked, direct `DELETE` blocked, second `INSERT` for same `candidate_id` blocked (spec: direct UPDATE/DELETE blocked, second insert rejected)
- [ ] 6.3 NOT IMPLEMENTED (deviation, see 5.1): `approved_packages_insert_requires_approved_candidate` does not exist -- see `TestStructuralLock` in `test_storage_schema_migration_007.py` for the structural-lock coverage that replaces it (candidates-side lock, requiring the package to exist BEFORE the candidate UPDATE, the opposite direction of this originally-specified trigger)
- [x] 6.4 RED: **the structural lock** -- a raw `UPDATE candidates SET state = 'APPROVED_FOR_DEMO'` with a passing `oos_results` row but NO `approved_packages` row is refused by the trigger; candidate remains `MONTE_CARLO_PASSED` (spec: "Raw UPDATE to APPROVED_FOR_DEMO without a package is refused")
- [x] 6.5 RED: insert-then-UPDATE ordering satisfies the lock -- inserting `approved_packages` first, then the candidate `UPDATE` to `APPROVED_FOR_DEMO`, succeeds (spec: "The freeze gate satisfies the lock by inserting the package first")
- [x] 6.6 RED: `monte_carlo_results`/`walk_forward_results`/`sensitivity_results` reject direct `UPDATE`/`DELETE` (write-once hardening)
- [x] 6.7 RED: `ApprovedPackageRepository.insert()` then `.get()` round-trips all columns
- [x] 6.8 RED: widen `backend/tests/test_storage_schema_migration_006.py`'s `latest_version() == 6` -> `>= 6` (the 004/005 precedent), migration 006's own SQL text/behavior untouched

## Phase 7: Verify — Storage (PR2)
- [x] 7.1 Run `pytest backend/tests/test_storage_schema_migration_006.py backend/tests/test_storage_schema_migration_007.py backend/tests/test_storage_campaigns.py -q` -- all green, golden hashes unchanged for 001-006

## Phase 8: RED Tests — Machine Refusal (PR3)
- [x] 8.1 RED `backend/tests/test_campaign_machine.py`: add matrix special-case branch for `target_state=APPROVED_FOR_DEMO` (mirrors the existing `OUT_OF_SAMPLE_PASSED` branch) -- `transition()` raises `ApprovalFreezeViolationError` before any table lookup, no state/`transition_log` mutation, candidate stays `MONTE_CARLO_PASSED` (spec: "APPROVED_FOR_DEMO refused via bare transition()")

## Phase 9: GREEN — Machine Refusal (PR3)
- [x] 9.1 Modify `backend/src/rtb/campaign/machine.py`: add guard directly after the OOS-lock refusal (mirrors `machine.py:88-93`) -- `if target is CandidateState.APPROVED_FOR_DEMO: raise ApprovalFreezeViolationError(...)`, unconditional, before `enforce_campaign_limits()`/table lookup -- satisfies 8.1
- [x] 9.2 Modify `backend/tests/test_campaign_integration.py`'s last hop (currently a bare `transition()` call to `APPROVED_FOR_DEMO`, lines ~345-359) to go through the freeze gate instead (seed the four evidence rows via repositories + a package)

## Phase 10: Verify (PR3)
- [x] 10.1 Run `pytest backend/tests/test_campaign_machine.py backend/tests/test_campaign_integration.py -q` -- all green (integration test's last hop pending PR4's gate; may stay red/skipped until PR4 lands if stacked strictly, otherwise land 9.2+PR4 together)

## Phase 11: RED Tests — Freeze Gate Guards (PR4)
- [x] 11.1 RED `backend/tests/test_approval_gate.py`: `candidate.campaign_id != campaign.id` -> `CandidateOwnershipError`, no write (spec: ownership mismatch rejected before any write)
- [x] 11.2 RED: `conn` already `in_transaction` -> raises immediately before any statement (spec: called inside open transaction fails loudly)
- [x] 11.3 RED: identity guard -- `candidate.lineage_strategy_id` is `None` or `!= strategy.strategy_id` -> `IncompleteApprovalEvidenceError`, no mutation
- [x] 11.4 RED: missing OOS evidence -> `IncompleteApprovalEvidenceError`, no mutation, no `approved_packages` row (spec: missing OOS evidence rejected)
- [x] 11.5 RED: missing walk-forward evidence -> `IncompleteApprovalEvidenceError`, no mutation (spec: missing walk-forward evidence rejected)
- [x] 11.6 RED: missing sensitivity evidence -> `IncompleteApprovalEvidenceError`, no mutation (spec: missing sensitivity evidence rejected)
- [x] 11.7 RED: missing Monte Carlo evidence -> `IncompleteApprovalEvidenceError`, no mutation (spec: missing Monte Carlo evidence rejected)
- [x] 11.8 RED: any of the four evidence rows present but `passed=0`, or OOS row bound to a different `candidate_id` -> `IncompleteApprovalEvidenceError`, no mutation

## Phase 12: RED Tests — Freeze Gate Happy Path + Atomicity (PR4)
- [x] 12.1 RED: happy path -- candidate `MONTE_CARLO_PASSED` with all four passing evidence rows -> candidate moves to `APPROVED_FOR_DEMO`, exactly one `approved_packages` row inserted, no numeric criterion applied (spec: freeze gate succeeds and drives the edge / evidence completeness not statistical criterion)
- [x] 12.2 RED: **insert-before-update ordering inside the gate's transaction** -- `approved_packages` row inserted BEFORE the candidate `UPDATE` to `APPROVED_FOR_DEMO` so the migration-007 structural lock trigger finds it (spec: "The freeze gate satisfies the lock by inserting the package first")
- [x] 12.3 RED: migration-002 OOS-lock trigger still fires on the gate's candidate `UPDATE` (spec: OOS-lock trigger still fires)
- [x] 12.4 RED: mid-write failure after the `approved_packages` insert but before commit (e.g. candidate UPDATE or `transition_log` append fails) -> full rollback, candidate stays `MONTE_CARLO_PASSED`, no orphaned `approved_packages` row, retry with same inputs succeeds and yields exactly one package row (spec: mid-write failure rolls back completely and retry succeeds)
- [x] 12.5 RED: freeze gate issues zero INSERT/UPDATE/DELETE against `oos_results`, `walk_forward_results`, `sensitivity_results`, `monte_carlo_results` -- read-only evidence access (spec: freeze gate never mutates evidence tables)
- [x] 12.6 RED: NO reject branch -- a missing-evidence failure never touches campaign state (spec: missing freeze evidence fails closed without rejecting the campaign)
- [x] 12.7 RED: package identity follows version -- candidate A (version 1) frozen, then independently changed candidate B (version 2) freezes -> second distinct `approved_packages` row, candidate A's row untouched (spec: a new version produces its own package, not an update)

## Phase 13: GREEN — Freeze Gate Implementation (PR4)
- [x] 13.1 Create `backend/src/rtb/campaign/approval_gate.py`: `freeze_approved_package(conn, *, campaign, candidate, strategy, code_sha256, usage, now_utc, reason="")` -- ownership guard, identity guard, `code_sha256` format guard, `conn.in_transaction` fail-loud guard, all before any DB read -- satisfies 11.1-11.3
- [x] 13.2 Implement `_validate_approval_evidence()` pure guard reading the four evidence repositories fresh (outside the transaction) and raising `IncompleteApprovalEvidenceError` on any missing/failed/mis-bound row -- satisfies 11.4-11.8
- [x] 13.3 Wire `build_manifest()`/`canonical_manifest_json()`/`package_sha256()` from `manifest.py`, then standalone `enforce_campaign_limits()` before the atomic block -- satisfies 12.1
- [x] 13.4 Implement the ONE `with transaction(conn):` block: fresh campaign-ACTIVE guard, fresh candidate-`MONTE_CARLO_PASSED` guard, `(MONTE_CARLO_PASSED, APPROVED_FOR_DEMO)` legality check, `ApprovedPackageRepository.insert()` FIRST, then plain candidate `UPDATE` to `APPROVED_FOR_DEMO`, then `transition_log` append -- NO reject branch -- satisfies 12.2-12.7

## Phase 14: Public API Wiring + Structural Recheck (PR4)
- [x] 14.1 Export `freeze_approved_package`, `build_manifest`, `canonical_manifest_json`, `package_sha256`, `hash_ea_source`, `IncompleteApprovalEvidenceError`, `ApprovalFreezeViolationError` from `backend/src/rtb/campaign/__init__.py`
- [x] 14.2 Re-run structural source-scan tests -- no forbidden trade/order-mutation symbols under `campaign/manifest.py` or `campaign/approval_gate.py` (spec: structural source-scan stays green)

## Phase 15: Verify + Cleanup (PR4)
- [x] 15.1 Run `pytest backend/tests/test_approval_gate.py backend/tests/test_approval_manifest.py backend/tests/test_campaign_machine.py backend/tests/test_campaign_integration.py backend/tests/test_storage_schema_migration_007.py -q` -- all green
- [x] 15.2 Run full backend suite (`pytest -q`) -- confirm no Phase 1-5 regressions; real-terminal E2E stays behind `@mt5live` (not exercised; freeze is pure DB + read-only file hash)
- [x] 15.3 Update `docs/ROADMAP.md`: mark Phase 6 COMPLETE, resolve standing follow-up (a)
