# Apply Progress: Complete Professional Approval Orchestration

**Change**: complete-professional-approval-orchestration
**Mode**: Standard (strict TDD disabled; mapped process threats used RED-first tests)
**Status**: Generation-first G1/G2, PR4a production composition, and PR4b true walk-forward/resume are implemented. Phase 5 remains pending.

## Completed Tasks

- [x] 1.1 Nine process/profile safety cases were introduced RED-first and are GREEN.
- [x] 1.2 Migration 037, the ownership-contained read-only profile probe, and doctor CLI are implemented.
- [x] 1.2a All 13 repository-wide regressions introduced by PR 1a are corrected without weakening the no-trade boundary.
- [x] 1.2b Doctor and campaign authority now require semantically valid provenance-bound schema-v2 Model-4 profiles; malformed history remains bound but cannot become decisive.
- [x] 1.3 API/React reject raw profile JSON, project provenance/blockers, and keep creation separate from activation.
- [x] 1.3a Legacy operator/research API harnesses now seed a READY schema-v2 Model-4 profile through `ExecutionProfileRepository` and select its immutable ID; the intentional raw-JSON rejection coverage remains unchanged.
- [x] 1.4 Campaign creation selects a compatible stored immutable profile; the user guide covers doctor declarations, confirmation, explicit binding, and MCP/TUI restart.
- [x] 2.1 Receipt/statistics threats were introduced RED-first and are GREEN.
- [x] 2.2 Receipt v3 uses distinct canonical pre-dispatch reservations and typed post-run evidence, migration 038 provides the atomic attempt ledger, and complete search cost plus fail-closed professional calculators are implemented.
- [ ] 3.1 Superseded: the original RED set omitted synthetic-2099, exact dependency coverage, mixed identity, manual append, and writer/freeze bypass threats.
- [ ] 3.2 Superseded: the staged observer/preflight is not authoritative because no production caller binds diagnostics to the PR2 attempt/receipt authority.
- [x] 3.1 PR3a RED cases cover synthetic-2099, partial, duplicate, mixed/extra, out-of-order coverage, and missing/mixed identity.
- [x] 3.2 PR3a adds frozen canonical `CausalRunIdentity`, ordered exact dependencies, and pure complete order/window validation without adding an authority or decisive gate.
- [x] 3.3 PR3b RED cases prove arbitrary PASS, raw SQL/direct read, identity replay, and absent coordinator authority cannot authorize OOS.
- [x] 3.4 PR3b reuses PR2 `EvidenceAuthority` for a versioned authenticated envelope, deterministic append/read revalidation, the minimal coordinator contract, and a fail-closed exact shared precondition.
- [x] 4.11 PR4b RED covers future-informed selection, incomplete receipt-bound trials, immutable freeze mutation, crash-after-freeze resume, and exact completed replay with zero trial/validation dispatch.
- [x] 4.12 PR4b persists a campaign-pinned rolling/anchored plan, charged complete training trials, frozen per-fold selection, immediate next-window validation, validation-only stitching, a write-once PASS summary, and composes the producer before causality/OOS in `run_candidate_pipeline()`.

## RED / GREEN Evidence

| Task | RED | GREEN | Refactor / normalization |
|---|---|---|---|
| 1.1 | `pytest backend/tests/test_profile_capture.py -q` failed collection with `ModuleNotFoundError: rtb.tester.profile_probe`. | Focused profile/doctor suite: `10 passed in 1.53s`; expanded migration/operator suite: `55 passed in 5.10s`. | Ruff import normalization applied before final read-only checks; final Ruff and diff checks are clean. |
| 1.2 | The RED cases proved there was no capture boundary or doctor entrypoint. | Scratch migration 036→037 reports version 37, integrity `ok`, attestation `verified`, rowids `clean`; scratch doctor harness reports `ready: true`, schema 37. | Kept the operation boundary additive and below the 400-line review budget. |

## Work Unit Evidence

| Evidence | Result |
|---|---|
| Focused tests | `C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest backend/tests/test_profile_capture.py backend/tests/test_doctor.py backend/tests/test_storage_schema_migration_027.py backend/tests/test_storage_schema_migration_028.py backend/tests/test_professional_operator_flow.py -q` → `55 passed in 5.10s`. |
| Runtime harness | Scratch-only v36 database migrated with `python -m rtb.storage.migration_cli migrate --db <temp>` → version 37, integrity/attestation/rowids clean. `python -m rtb.doctor --json --registry config/terminals.yaml --database <temp>/scratch.db --pipeline <temp>/pipeline.yaml` → `ready: true`, zero blockers. No live `research.db` or credentials were read. |
| Structural safety | `pytest backend/tests/test_tester_structural_guard.py backend/tests/test_tester_write_containment_structural.py backend/tests/test_flow_staticcheck.py -q` → `344 passed in 2.82s`; foreign processes are inventory-only and never signalled. |
| Normalization / static checks | `python -m ruff check backend/src backend/tests` → clean; `git diff --check` → clean. |
| Rollback boundary | Revert migration 037 declaration, ownership-evidence accessor, `tester/profile_probe.py`, `doctor/`, the two focused tests, and schema-version assertion updates. Existing profile/binding rows and all prior behavior remain untouched. |

## Corrective Work Unit 1a-R Evidence

| Evidence | Result |
|---|---|
| Focused regressions | The exact 13 formerly failing test nodes now report `13 passed in 3.03s`. |
| Full backend regression | `python -m pytest -q` with bytecode and pytest cache disabled reports `5741 passed, 9 deselected in 226.76s`. The only warnings are the documented upstream Starlette/httpx and MLflow deprecations. |
| Static checks | Full Ruff reports `All checks passed!`; full Pyright reports `0 errors, 0 warnings, 0 informations`; `git diff --check` reports no whitespace errors (Git only reports the repository's expected LF-to-CRLF checkout notices). |
| Runtime harness | N/A: this corrective unit changes structural allowlists, migration inventory assertions, and SQLite insert guards only. It has no MT5/runtime process boundary, and the full scratch-database migration/attestation paths are covered by the green backend suite. No live database, terminal, credentials, or order capability was touched. |
| Rollback boundary | Revert only the 13 regression-test compatibility edits plus the migration-037 rowid/guard additions in `schema.py`; the underlying PR 1a profile capture implementation and all earlier migrations remain intact. |

## Independent Corrective Work Unit 1a-A Evidence

| Evidence | Result |
|---|---|
| RED tests | The initial authority scenarios reported `3 failed, 6 passed`: negative-deposit v2 input was persisted and its historical projection was `CURRENT`; the first Model-1 fixture also exposed that fresh v2 acceptance already rejects it. Reproducing Model-1 as a valid historical v2 row then reported `1 failed`, proving doctor incorrectly returned ready. |
| Focused tests | The corrected authority nodes report `9 passed in 1.62s`; the profile/doctor/operator regression set reports `67 passed in 6.95s`. Fresh negative-deposit input leaves `tester_execution_profiles` empty, while malformed historical bindings retain their profile ID and project `LEGACY`/`INCONCLUSIVE`. |
| Full backend regression | Canonical Python 3.14 environment with bytecode/cache disabled reports `5757 passed, 9 deselected in 244.33s`. Warnings are the documented upstream Starlette/httpx and MLflow deprecations. |
| Static checks | Full Ruff reports `All checks passed!`; full Pyright reports `0 errors, 0 warnings, 0 informations`; `git diff --check` reports no whitespace errors, only expected LF-to-CRLF checkout notices. |
| Runtime harness | N/A: this unit validates pure SQLite readiness and immutable profile authority only. It does not cross an MT5 process/runtime boundary and did not read a live database, terminal, credentials, or order capability. |
| Rollback boundary | Revert only the Model-4 doctor guard, lazy canonical v2 value hydration in `storage/campaigns.py`, the three focused regression scenarios, and this 1.2b evidence. Existing profile identities and campaign bindings remain intact. |

## Workload / PR Boundary

- Mode: stacked-to-main, auto-chain.
- Current work unit: PR 1b, guided selection/API/React/docs.
- Boundary: starts with doctor-produced immutable profiles; ends with read-only list/detail projections, stored-ID campaign binding, explicit activation, and updated operator guidance.
- Authored review delta: exactly 400 additions plus deletions, excluding already-reviewed SDD planning artifacts per the forecast convention.
- Independent 1.2b corrective delta: 71 authored changed lines (68 additions, 3 deletions), within the 400-line limit.
- PR 1b authored implementation/tests/docs delta: 396 additions plus deletions; SDD evidence artifacts are tracked separately.

## Work Unit 1b Evidence

| Evidence | Result |
|---|---|
| RED tests | Before production changes, `test_api_campaign_create.py` reported `16 failed, 43 passed`: stored IDs were rejected, profile projection routes were absent, and creation still required raw JSON. |
| Focused tests | Canonical Python: `pytest backend/tests/test_api_campaign_create.py -q` -> `58 passed`; focused React/API Vitest -> `36 passed` across 2 files. |
| Relevant regression | Campaign/API/read/operator/structural selection -> `146 passed`; this includes the sanctioned mutation-route guard, preserving exactly five POST actions. |
| Full frontend | Vitest `393 passed` across 38 files; Oxlint clean; TypeScript/Vite production build succeeded. |
| Runtime harness | `npm --prefix frontend run test:e2e -- professional-workflow.spec.ts` -> `2 passed` in Chromium against route-fulfilled fake API; no live MT5/database/order boundary. |
| Static checks | Full Ruff and `git diff --check` clean. Scoped changed API Pyright: `0 errors, 0 warnings, 0 informations`. Full Pyright reports the same environment baseline on both `origin/main` and this worktree: `1744 errors, 3 warnings`; no delta. |
| Rollback boundary | Revert the profile list/detail projection, stored-ID creation binding, React picker/tests, and guide edits. Doctor-created profiles and PR 1a storage remain intact. |

## Corrective Work Unit 1b-R Evidence

| Evidence | Result |
|---|---|
| RED regression | The first full backend run reported `26 failed, 5741 passed, 9 deselected`: 19 operator/research API failures were caused by legacy fixtures still sending removed raw `execution_profile` JSON; 7 unrelated process/subprocess failures came from an overlapping timed-out pytest process and did not reproduce after isolation. |
| Focused tests | `python -m pytest backend/tests/test_api_operator_workflow.py backend/tests/test_api_research_requests.py -q` -> `20 passed`; the relevant campaign/operator/research API set -> `81 passed`. |
| Full backend regression | Canonical Python with bytecode and pytest cache disabled -> `5767 passed, 9 deselected in 245.80s`. Only documented upstream Starlette/httpx and MLflow deprecation warnings remain. |
| Static checks | Full Ruff -> `All checks passed!`; scoped Pyright for the affected API harnesses -> `0 errors, 0 warnings, 0 informations`; `git diff --check` -> clean apart from expected LF-to-CRLF checkout notices. |
| Runtime harness | N/A: this correction changes only test fixture setup. TestClient covers the real FastAPI/SQLite integration boundary; no live MT5 process, database, credential, or order capability is involved. |
| Rollback boundary | Revert only `backend/tests/test_api_operator_workflow.py` and this 1.3a evidence. The production stored-profile selection behavior and its intentional raw-JSON rejection tests remain intact. |
| Incremental review delta | `55 additions, 4 deletions` in one test harness, below the 400-line budget. |

## Environment Note

The worktree-local `.venv` is a junction to the canonical project environment. Tests that deliberately compare the literal executable path against `os.path.realpath(sys.executable)` must be invoked through the canonical target path; the same expanded suite passes there. This is a harness-path identity issue, not a product failure.

## Work Unit 2 Evidence

| Evidence | Result |
|---|---|
| RED tests | `test_professional_receipts.py` and `test_professional_statistics.py` failed collection with two import errors because the attempt repository and analytics module did not exist. |
| Focused tests | Canonical Python with bytecode/cache disabled: `pytest backend/tests/test_professional_receipts.py backend/tests/test_professional_statistics.py -q` -> `8 passed in 1.29s`. |
| Relevant regression | Professional receipt/evidence plus cumulative schema/migration/operator coverage -> `247 passed`; the first full run exposed four migration-inventory/tail regressions, whose exact nodes then reported `26 passed`. |
| Full backend regression | Canonical Python with bytecode/cache disabled and pytest cache disabled -> `5776 passed, 9 deselected in 273.32s`. Only documented upstream Starlette/httpx and MLflow deprecation warnings remain. |
| Independent calculation | A separate `statistics.fmean`/manual-equity script produced trades `4`, expectancy `5.0`, stressed expectancy `3.0`, drawdown `4.545454545454546%`, concentration `0.6666666666666666`, profitable quartiles `0.5`, and IS degradation `0.5`, matching the focused test. |
| Runtime harness | N/A: `backend/tests/test_professional_receipts_live.py` and any matching professional receipt live fixture are absent. Per the work-unit boundary, no substitute live MT5 run was improvised; no terminal, live `research.db`, credentials, or order capability was touched. |
| Static checks | Full Ruff and `git diff --check` clean. Full Pyright is unchanged from `main`: both report `1746 errors, 3 warnings`; no delta. |
| Rollback boundary | Revert migration 038 and its cumulative inventory/version tripwires, receipt-v2/run identity wiring, professional attempt repository, pure professional analytics, and their focused tests. Existing migration-034 evidence, profiles, bindings, and historical receipts remain intact. |
| Workload | Exactly 400 authored implementation/test additions plus deletions; SDD evidence artifacts remain outside the implementation review count per the accepted forecast convention. |

### Design deviation

The attempt table is migration 038 rather than the design's migration-037 placeholder because versions 037 and its profile-capture tables are already deployed on `main`; altering an applied migration would strand existing version-37 databases. The rollout remains additive and preserves all history.

### PR 2 final bounded correction (Judgment Day round 2/2)

The single pseudo-identity was replaced with an honest two-stage contract. `ReservationIdentity` contains only known requested facts and is canonically hashed into the charged `DISPATCHED` attempt. `PostRunEvidence` contains the reservation digest and typed observed terminal, dataset, model, period, effective EA parameters, actual window, and report digest. Commit validates semantic and cryptographic binding before mutation; exact committed replay remains verification-idempotent. RED-first coverage includes mismatched reservation, effective inputs, actual window, and report digest.

| Evidence | Result |
|---|---|
| RED | Focused receipt/evidence collection failed with missing `PostRunEvidence`/`ReservationIdentity` imports before implementation. |
| Focused | Professional receipts, statistics, and evidence: `31 passed`. |
| Relevant | Professional plus attempt-memory and cumulative migration suites: `712 passed`. |
| Full backend | `5785 passed, 9 deselected`; only pre-existing dependency deprecation warnings. |
| Static | Full backend/tests Ruff clean; Pyright `0 errors`; `git diff --check` clean. |
| Safety | No live MT5/database, credentials, orders, staging, commit, push, or review actions were performed. |

## Independent Corrective Work Unit 2-R Evidence

The exhausted review lineage was closed through a new, separately bounded correction. Each `ReservationIdentity` now receives a 128-bit nonce before dispatch, so distinct real executions have distinct canonical identities while copying or replaying the same reservation stays stable. Reservation resolves the numeric candidate row and compares its domain `candidate_id` inside the same write transaction. Migration 038 structurally makes receipt digests globally unique, covers that identity in the write-once trigger, and qualifies only its rowid arm with `NEW.rowid>0`, preserving legal negative-rowid history without reopening `INSERT OR REPLACE` bypasses.

| Evidence | Result |
|---|---|
| RED | Focused receipt/migration run before production changes: `6 failed, 8 passed`. Failures independently proved absent nonce uniqueness, accepted candidate mismatch, untyped absent-candidate failure, two sequential/global receipt claims, two concurrent winners, and negative-rowid insert wedging. |
| Focused | `pytest backend/tests/test_professional_receipts.py backend/tests/test_storage_schema_migration_038.py -q` -> `15 passed in 1.87s`. |
| Relevant | Professional, attempt-memory, and every cumulative migration suite -> `748 passed in 45.77s`. |
| Full backend | Canonical Python from repository root, with `OPENBLAS_NUM_THREADS=1`, bytecode/cache disabled -> `5793 passed, 9 deselected in 224.27s`; only the documented upstream Starlette/httpx and MLflow deprecation warnings remain. An earlier invocation from the `backend/` directory failed collection because the repository-root package path was absent; the required canonical root invocation above is green. |
| Static | Full Ruff -> `All checks passed!`; Pyright `--project pyproject.toml` -> `0 errors, 0 warnings, 0 informations`; `git diff --check` -> clean except expected LF-to-CRLF checkout notices. |
| Runtime harness | N/A: the correction is confined to canonical identities and SQLite transaction/schema enforcement. Deterministic on-disk two-connection concurrency, scratch migration 37->38, attestation, negative-rowid history, and `INSERT OR REPLACE` are exercised by the focused tests. No MT5 process, live database, credentials, or order capability was touched. |
| Rollback boundary | Revert the unstaged changes in `storage/{evidence,schema}.py`, `tester/receipt.py`, the receipt and migration-038 tests, task 2.2b, the ordering/spec clarifications, and this evidence section. The staged PR 2 candidate and all prior work units remain unchanged. |

### Workload boundary

- Mode: independent corrective work unit on the PR 2 stacked branch.
- Production behavior: three authorized findings only; unrelated one-judge observations remain untouched.
- Staging/index: preserved at tree `72e4df33e98a29a0ce6acee2d51c9d042ff8dbb3`; all correction edits remain unstaged for independent review.

## Remaining Tasks

- [ ] Phase 5 projection/proof/docs.

## Rejected Work Unit 3 Evidence (Historical, Non-Authorizing)

| Evidence | Result |
|---|---|
| RED tests | The first focused run failed collection with `ModuleNotFoundError: rtb.flow.causal_observer`, before any production change. The mapped cases cover future timestamps, per-indicator warm-up, prose-only/missing/malformed diagnostics, digest/code drift, internally inconsistent persisted observations, and pre-OOS dispatch blocking. |
| Focused and relevant tests | Canonical Python with `OPENBLAS_NUM_THREADS=1` and bytecode/cache disabled: causality, diagnostics, semantics, driver, and every migration suite -> `948 passed in 42.81s`. The smallest runtime-bound harness -> `2 passed in 1.36s`. |
| Full backend regression | With `PYTHONPATH` pinned to this worktree's `backend/src`, canonical Python, `OPENBLAS_NUM_THREADS=1`, bytecode/cache disabled: `5831 passed, 9 deselected in 232.40s`. The prior red exposed two real eager imports: the tester backtest imported `storage.evidence` for typing and the tester receipt imported `audit.window` for UTC parsing; both transitively loaded `rtb.analytics`, pandas, and NumPy. The repository's editable environment otherwise resolves subprocess imports to the root checkout, not this worktree. |
| Import-isolation correction | The exact analytics-free guard plus professional receipt/evidence/backtest coverage reports `99 passed in 13.93s`; a direct worktree-pinned import probe reports no leaked modules (`[]`). The guard was not skipped, weakened, or xfailed: the evidence repository import is type-only and receipt UTC parsing remains strict without importing the analytics-owned audit package. |
| Static checks | Ruff on every changed Python path -> `All checks passed!`; Pyright `--project pyproject.toml` -> `0 errors, 0 warnings, 0 informations`; `git diff --check` clean except expected LF-to-CRLF checkout notices. Repository-wide Ruff additionally finds three pre-existing import-order findings under archived `openspec/.../evidence` scripts, outside this work unit. |
| Migration scratch / attestation | No migration was required. A scratch empty database migrated to v38 and verified with integrity `ok`, attestation `verified`, rowids `clean`; direct checks report `user_version=38`, `negative_rowids=0`, and 210 schema rows. |
| Runtime / real MT5 | Deterministic runtime harness proves the observer persists a digest-bound PASS and the real single driver refuses unresolved causality before its tester seam. `backend/tests/test_causal_observer_live.py` is absent, so the specified pinned real-terminal fixture is N/A and no substitute MT5 run, live database, credentials, or order path was improvised. |
| Rollback boundary | Revert `flow/causal_observer.py`, the additive causal `SIGNAL_EVAL` parser fields, causal result/persistence revalidation, the one driver pre-OOS hook/error classification, the two focused test additions, the type-only tester evidence import, and the receipt-local strict UTC parser. Migration 038, professional receipts, legacy unprofiled routing, and all prior evidence remain intact. |
| Workload | The staged PR3 target was exactly 400 authored implementation/test lines, but passing tests did not establish authoritative origin or complete coverage. It remains uncommitted and cannot be treated as complete. |

### Supersession notes

Judgment Day proved a self-consistent row could be fabricated, one observation could imply full coverage, synthetic future/out-of-order evidence could PASS, and `observe_causality()` had no production caller. The replacement plan reuses PR2 `EvidenceAuthority`, brings forward only the coordinator contract in PR3, and defers the honest receipt-bound producer plus shared OOS-writer/freeze wiring to PR4. Until then, profile-bound campaigns fail closed; legacy routing remains unchanged.


## Work Unit PR3a Evidence

| Evidence | Result |
|---|---|
| RED | `pytest backend/tests/test_causality.py -q` failed collection with `ImportError: cannot import name 'CausalDependency'`, before production changes. |
| Focused | Canonical Python with worktree `PYTHONPATH` and `OPENBLAS_NUM_THREADS=1`: `pytest backend/tests/test_causality.py -q` -> `14 passed in 1.02s`. |
| Migration regression | Causality plus every `test_storage_schema_migration_*.py` module -> `636 passed in 36.62s`; PR3a adds no migration and preserves migration 035 behavior. |
| Full backend | `pytest -q -p no:cacheprovider` -> `1 failed, 5829 passed, 9 deselected in 233.23s`. The only failure is the HEAD baseline analytics-free tester facade guard: HEAD `tester/backtest.py` imports `storage.evidence` and HEAD `tester/receipt.py` imports `audit.window`, which load `rtb.analytics,pandas,numpy`. It reproduces alone and is outside the authorized pure-causality PR3a boundary. |
| Static | Full backend/tests Ruff -> `All checks passed!`; configured Pyright -> `0 errors`; `git diff --check` -> clean except expected LF-to-CRLF checkout notices. |
| Runtime harness | N/A: PR3a is deliberately a pure frozen-type and deterministic-validator foundation. It has no process, SQLite writer, coordinator, OOS, MT5, credential, or order boundary. |
| Rollback boundary | Revert only `causality/{__init__,models,validator}.py`, the PR3a cases in `test_causality.py`, task 3.1/3.2 checkboxes, and this evidence. No schema, stored evidence, gate, driver, observer, or tester behavior changes. |

### PR3a workload boundary

- Mode: auto-chain, stacked-to-main; PR3a only.
- Authored implementation/test delta: 263 additions plus 1 deletion across four paths, below the 400-line budget.
- The unsafe staged PR3 implementation was superseded in the worktree; its non-PR3a production/test paths match `HEAD`. The pre-existing index remains unchanged at `b5b1b179cf32dbb15e35c3927cc7a08082870735` for parent normalization.

## Work Unit PR3b Evidence

| Evidence | Result |
|---|---|
| RED | Before production changes, `pytest backend/tests/test_causal_observer.py backend/tests/test_orchestrator_driver.py -q -p no:cacheprovider` failed collection because `AuthenticatedCausalityEnvelope` did not exist. The mapped cases cover forged result objects, raw SQL/direct reads, identity replay, missing authority, and the valid authenticated path. |
| Focused | Canonical Python with bytecode/cache disabled: `pytest backend/tests/test_causal_observer.py backend/tests/test_orchestrator_driver.py -q -p no:cacheprovider` -> `70 passed in 5.55s`. Causality/coordinator/driver/campaign-service/approval regression -> `153 passed in 9.54s`. |
| Full backend | Canonical Python with `OPENBLAS_NUM_THREADS=1`, bytecode/cache disabled -> `5834 passed, 9 deselected in 233.47s`. Only documented upstream Starlette/httpx and MLflow deprecation warnings remain. The prior full run's sole failure was a test-isolation defect caused by an ambient authority environment variable; explicit environment removal made the absent-authority threat deterministic without changing production behavior. |
| Runtime harness | A standalone in-memory SQLite harness constructed the real repository/coordinator, signed and appended exact evidence, then revalidated the shared PASS precondition -> `AUTHENTICATED_PASS_OK; SQLITE_MEMORY_ONLY; MT5_NOT_ACCESSED`. No live database, terminal, credential, or order capability was accessed. |
| Static checks | Full backend/tests Ruff -> `All checks passed!`; production-scope Pyright for causality/coordinator -> `0 errors, 0 warnings, 0 informations`; `git diff --check` clean except expected LF-to-CRLF checkout notices. Repository-wide Pyright remains an unconfigured baseline (`config.yaml` declares no type checker) and reports 1778 unrelated errors. |
| Rollback boundary | Revert `causality/{__init__,models,storage}.py`, `orchestrator/professional.py`, the PR3b changes in `test_causality.py`, `test_causal_observer.py`, task 3.3/3.4 checkboxes, and this evidence. PR3a pure validation and PR1/PR2 authority remain intact. |
| Workload | Auto-chain stacked-to-main PR3b only: 394 authored implementation/test additions plus deletions, below the 400-line review budget. |

### PR3b design conformance

The implementation matches the approved split: PR3b establishes authority, coordinator, authenticated storage, and the exact precondition but intentionally supplies no diagnostic producer and does not wire OOS/freeze call sites. Profile-bound work therefore fails closed until PR4a; legacy unprofiled campaigns still pass through unchanged.

## Work Unit PR4a-1 Evidence
| Evidence | Result |
|---|---|
| RED / focused / runtime / static / rollback / workload | RED: profile projection collection failed with missing authority APIs. Focused: `pytest test_profile_capture.py test_causal_observer.py test_approval_gate.py` -> 67 passed; expanded migration/service regression -> 142 passed. Runtime: SQLite authority reload plus direct OOS/freeze bypass -> 3 passed. Static: Ruff and scoped causality Pyright clean; diff check clean. Rollback: revert migration 039, projection/authority repositories, authenticated reloader and two gate call sites; append-only rows remain. Auto-chain PR4a-1 implementation/tests plus this evidence and task checkboxes: 400 authored additions+deletions. |

## Work Unit PR4a-2 Evidence
| Evidence | Result |
|---|---|
| RED / focused | Initial focused collection failed because `run_attested_diagnostic` was absent. Final receipt/causal suite: 55 passed; impacted receipt/model/migration suite: 60 passed. |
| Runtime / static | Owned fake diagnostic proves one spawn, exact replay zero spawns, timeout charging, and claimed-crash refusal. Ruff clean; scoped new-boundary Pyright: 0 errors. |
| Rollback / workload | Revert receipt v4 bindings, causal-v2 identity, diagnostic coordinator, tests, and 4.3-4.4 marks; retain PR4a-1 authority. PR4a-2 is 388 authored additions+deletions. |

### PR4a-2 Judgment Day correction R1
| Finding | RED | GREEN / refactor |
|---|---|---|
| JD-R1-1 dependency warm-up | Per-dependency constructor absent. | Required/available counts are signed per manifest observation and insufficient values REJECT. |
| JD-R1-2 log attribution | Cross-run bundle reached receipt validation. | Canonical diagnostic bundle binds attempt/reservation/receipt and solely derives metadata. |
| JD-R1-3 replay | Signed envelope drift bypassed attempt comparison. | Replay reconstructs every identity from authenticated attempt material; 10 drift axes refuse with zero spawn. |
| JD-R1-4 v3 compatibility | Real canonical v3 fixture failed parsing. | Authenticated v3 load/commit/read passes; new reservations still require v4 authority fields. |

## Work Unit PR4a-3a Evidence

| Evidence | Result |
|---|---|
| TDD | Safety net: 87 passed. RED: two tests failed because `execute_attested_backtest` was absent. GREEN/refactor: ledger-free success/failure cases pass; wrapper delegates once while retaining its single lifecycle. |
| Focused/runtime | `pytest test_professional_evidence.py test_tester_backtest.py test_professional_receipts.py` -> 121 passed. Injected owned runner proves one spawn, receipt facts, zero attempt rows from the primitive, and private-EX5 cleanup on failure. |
| Static | Focused Ruff clean; scoped Pyright has no new errors; `git diff --check` clean apart from checkout line-ending notices. |
| Rollback/workload | Revert `tester/backtest.py`, focused tests, and 4.5-4.6 marks; no schema/evidence rows change. Auto-chain PR4a-3a remains under 400 authored lines. |

## Partial Work Unit PR4a-3b-1 Evidence

| Evidence | Result |
|---|---|
| TDD / runtime | Safety net: 48 passed. RED failed collection without `rtb.tester.attestation`. GREEN: 20 golden/threat tests; impacted suite: 103 passed. Generated MQL and independent Python agree on explicit header/field grammar; injected ticks prove signed-zero, duplicate/order, and `volume_real` drift behavior. |
| Boundary | Exact Python canonicalizer/frame verifier plus generated MQL byte/hash core only. Tasks 4.7-4.8 remain pending for generated actual-input/session serialization and compile/live `CopyTicksRange` parity. Rollback both new files and this section. |

## Work Unit PR4a-3b-2 Evidence

| Evidence | Result |
|---|---|
| TDD | Safety net: 23 passed. RED failed collection without the independent `CopyTicksRange` API; the DST threat then failed collection without server-window conversion. GREEN/refactor: 27 focused tests pass. |
| Runtime / static | Injected pinned `CopyTicksRange` proves one call and exact golden digest; generated MQL reads strategy inputs and sessions in-spawn. Impacted suite: 75 passed. Ruff and scoped Pyright clean; diff check clean. No MetaEditor/live terminal was used because this non-capital unit has no gated terminal fixture. |
| Rollback / workload | Revert only PR4a-3b-2 changes in `tester/attestation.py`, its tests, 4.7-4.8 marks, and this evidence; 3b-1 grammar remains. Auto-chain slice remains below 400 authored lines. |

### PR4a-3b-2 Judgment Day correction R1

The independent provider now receives an explicit authoritative `COPY_TICKS_*` selection flag as its required fourth argument and reads all eight named fields directly from real NumPy structured rows. Decisive frame verification requires Model 4 and expected observed START facts at every call site, eliminating the optional omission bypass. Focused and impacted suites remain green; Ruff, scoped Pyright, and diff check are clean.

### PR4a-3b-2 Judgment Day correction R2

Selection flags are exact non-boolean integers in the installed official set `{-1, 1, 2}`. The runtime harness uses `COPY_TICKS_ALL=-1`; `0`, `3`, `0xFFFF`, and `bool` refuse before provider dispatch. Focused: 31 passed; impacted: 79 passed.
### PR4a-3b2/3b3 evidence
Focused receipt/attestation/backtest: 165 passed; non-capital wire harness PASS; runner/log attribution, receipt-v5 bindings, canonical v4 bytes, decision-time `CopyBuffer`, adjacent `iTime` boundaries, and irregular calendar/DST cases pass. Wire correction emits locale-free ISO seconds and canonical timeframe domains; arbitrary timeframe tokens refuse. Ruff/Pyright/diff clean; rollback is the 3b2/3b3 code, tests, task marks, and this evidence.

## Partial Work Unit PR4a-3c-1 Evidence
RED: the standard driver had no authenticated producer seam. GREEN: profile-bound `OPTIMIZED` work invokes one producer and the shared exhaustive precondition before OOS; producer/crash/drift refusal is `INCONCLUSIVE` with zero OOS spawn, while legacy routing is unchanged. The shared OOS/freeze precondition now rehashes the complete authority/reservation/receipt/outcome/envelope chain and exact warm-up manifest. Focused: 140 passed; impacted root/integration: 50 passed. Rollback `causality/storage.py`, the driver/model seam, focused tests, and this section. Tasks 4.9-4.10 remain open pending the concrete production diagnostic adapter/composition root.

### PR4a-3c-1 Judgment Day correction R1
Professional OOS/freeze authorization now requires an authenticated schema-v5 receipt; fully signed v4 and missing/substituted v5 delivered-stream count/digest/frame fields refuse. Historical v3/v4 parsing remains unchanged. RED reproduced v4 authorization; GREEN focused shared-gate cases: 2 passed.


## Work Unit PR4b Evidence

| Evidence | Result |
|---|---|
| RED | `C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest backend/tests/test_professional_walkforward_resume.py -q` failed collection with `ImportError: cannot import name 'ForwardValidationOutcome'` before implementation. |
| Focused | Professional WFO, legacy WFO, bootstrap, driver, approval, and schema coverage: `277 passed in 9.75s`. The smaller PR4b/driver/bootstrap set reports `121 passed in 6.74s`; checkpoint/attempt-memory coverage reports `80 passed in 7.05s`; every migration/attestation/CLI test reports `649 passed in 43.16s`. |
| Runtime harness | Real `run_candidate_pipeline()` with an in-memory SQLite database and owned fake tester proves true WFO producer -> authenticated causality -> exactly one OOS tester call. Production-path and campaign integration harnesses report `17 passed in 5.97s`. No live MT5, live database, credentials, or order capability was accessed. |
| Full backend | First full run exposed 38 migration inventory/version guards; after updating those explicit v40 authorities, a second run exposed the one attempt-memory table inventory. After that exact correction, canonical Python 3.14 with `OPENBLAS_NUM_THREADS=1`, bytecode/cache disabled reports `5959 passed, 9 deselected in 243.33s`; only documented upstream Starlette/httpx and MLflow deprecation warnings remain. |
| Static | Scoped Ruff reports `All checks passed!`; `git diff --check` is clean apart from expected checkout line-ending notices. No configured type checker exists. |
| Rollback | Revert migration 040, `walkforward/professional.py` checkpoint/coordinator additions, optional pipeline config/producer seam, the pre-OOS driver composition, focused tests, and tasks 4.11-4.12 marks. Existing temporal-stability rows and migration-035 summaries remain readable. |
| Workload | Auto-chain, stacked-to-main. The real PR4b delta exceeds one 400-line review slice, so delivery must use two conceptual work units: PR4b-a durable checkpoint/coordinator core; PR4b-b driver/config composition plus integration tests. No Git operations were performed by this executor. |

### PR4b design conformance

The plan is frozen before any trial dispatch. Every planned trial must persist finite metrics, a lowercase SHA-256 receipt identity, and `search_cost_charged=true`; selection is limited to a completed planned trial and to that fold's training dates. Selection and validation checkpoints are write-once. Resume canonical-rehashes the plan, reuses committed trials/selections/validations, refuses mutation, and a completed result returns without invoking trial, selection, or validation callbacks. Only validation metrics are stitched. For configured profile-bound campaigns, the driver requires the producer and a canonical PASS summary before causal authorization and the one OOS look; legacy/unconfigured routing remains compatible and still cannot satisfy the professional freeze without true-WFO PASS evidence.


## Generation-first / PR4a / PR4b Remediation Evidence

| Evidence | Result |
|---|---|
| RED-first threat cases | G1a initially failed collection because `rtb.storage.generation_attempts` did not exist; G1b dependency-plan tests initially failed because the parser did not exist; G2a failed because process-owner sealing was absent; PR4b initially failed collection because `ForwardValidationOutcome` did not exist. The added cases cover missing/foreign/failed generation authority, lifecycle and dependency drift, reconstructed spawn evidence, composite substitution, incomplete/future selection, freeze mutation, claimed-uncommitted resume, non-forward stitching, and completed replay. |
| Focused implementation | Generation: `77 passed in 3.10s`; autonomous wiring: `16 passed in 2.30s`; owned process/backtest/receipt: `204 passed in 21.61s`; WFO resume: `9 passed`; root/driver/WFO/receipt: `118 passed`; combined affected suite: `471 passed in 43.05s`. |
| Production composition harness | `backend/tests/test_professional_producers.py` drives the actual `_build_tester_deps()` composition and `run_candidate_pipeline()` with SQLite generation/attempt/checkpoint authorities. Only the external MT5 process boundary is injected; one true-WFO plan runs every training trial, freezes selection, validates the contiguous next window, authenticates PASS, authorizes causality, and permits one OOS dispatch. Exact replay invokes zero boundary callbacks. |
| Full backend regression | Canonical Python: `python -m pytest backend/tests -q` -> `5977 passed, 9 deselected, 1629 warnings in 276.71s`. The first run found two legacy one-argument `_build_tester_deps` seam regressions; restoring the production call to that compatible seam made the exact nodes pass (`2 passed`) before the full green rerun. |
| Static / build | `python -m ruff check backend/src backend/tests` -> `All checks passed!`; `python -m compileall -q backend/src backend/tests` -> exit 0; `git diff --check` -> exit 0 with only expected LF-to-CRLF notices. |
| Runtime safety | No live terminal, credentials, production database, order capability, Git operation, review, push, or commit was used. The independent observer consumes same-spawn journal append plus injected `CopyTicksRange`; absent observations fail closed rather than being reconstructed from request echo. |
| Workload | Auto-chain, stacked-to-main. The cumulative remediation is intentionally divided into the planned autonomous conceptual slices G1a, G1b, G2a, G2b, PR4a-3c, and PR4b; each has its own rollback boundary and focused evidence. No Git operations were performed by this executor. |

### Crash-safety and replay guarantees

Generation success is selected only from one persisted successful attempt after exact EX5 rehash. Owned process identity contains spawn-time facts only; the process owner seals journal/report observations after a gap-free completion. Professional receipt schema v6 binds and canonically rehashes generation authority plus the owned-artifact composite. Training and validation claims are durable before external dispatch; a claimed-uncommitted resume refuses until an explicit recovery record is present. Completed replay validates the complete persisted plan, charged trials, immutable selection, validation receipts, checkpoint chain, authenticated professional attempts, and PASS summary before returning without callbacks or OOS replay.

## Critical Verification Remediation

| Evidence | Result |
|---|---|
| RED | Partial-resume adversarial test failed because persisted TRIAL checkpoints were consumed before authority validation. The vertical root harness then completed all causal/WFO evidence but failed freeze with `no complete professional approval evidence`, proving the approval row was unreachable. |
| GREEN | Every loaded TRIAL and VALIDATION is now resolved through `ProfessionalAttemptRepository.require_passing_attempt` and receipt identity comparison. The driver appends exactly one canonical, lineage-bound four-PASS approval row after every gate and immediately before freeze. |
| Production composition | `_build_tester_deps()` constructs `OwnedMt5ProfessionalBoundary` with the configured terminal data root. The boundary uses the reviewed read-only MetaTrader5 tick provider, dynamic owned process/report sealing, independent journal observer, dataset snapshots, and real attested backtest adapter; it no longer reads `artifacts.backtest_kwargs`. The actual root/pipeline harness reaches `APPROVED` with only the external MT5 boundary injected. |
| Focused / adversarial | Persisted-foreign WFO, v6 receipt, root composition, owned process, attestation, and permissions suites pass. The focused impacted run reports `448 passed in 35.49s`; the structural permissions suite reports `108 passed`. |
| Full / static / build | `python -m pytest backend/tests -q` -> `5980 passed, 9 deselected in 273.96s`. Full Ruff -> clean. Configured Pyright 1.1.411 -> `0 errors`. `compileall` and `git diff --check` -> exit 0 (line-ending notices only). |
| Rollback boundary | Revert persisted-checkpoint authentication, approval-row composition, owned MT5 boundary/root wiring, dynamic report discovery, schema-v6 causal requirement, and their focused tests. Generation-first and earlier professional primitives remain independently revertible. |

## Executable Judgment Day R1 — durable final OOS

| Evidence | Result |
|---|---|
| RED / threat | The vertical root test reproduced a process crash after the owned final-OOS response but before candidate-stage ingestion; the former route had no `final_oos_fn` or durable professional attempt. |
| GREEN | Profile-bound final OOS now reserves and claims durably before the owned MT5 boundary, commits its authenticated receipt and complete parsed report before ingestion, and includes the final-OOS attempt in the frozen professional lineage. Committed replay reauthenticates the reservation/outcome and reuses the report with zero boundary calls; claimed-uncommitted state refuses pending explicit recovery. Legacy unprofiled dispatch is unchanged. |
| Focused | `pytest backend/tests/test_professional_producers.py backend/tests/test_orchestrator_driver.py backend/tests/test_professional_receipts.py backend/tests/test_professional_operator_flow.py -q` -> `139 passed in 11.20s`. |
| Full / static | `pytest backend/tests -q` -> `5980 passed, 9 deselected in 250.51s`; full Ruff clean; Pyright 1.1.411 reports 0 errors; compileall and diff check exit 0. Frontend `npm run build` passes after `npm ci`. |
| Scope / workload | Bounded to the jointly confirmed final-OOS defect. No one-judge suspect was changed. Relative to target `7bf493ae`, the executable/test delta is 249 additions and 30 deletions across six paths, below one 400-line review slice. No Git, review, push, or live MT5 action was performed. |

## Executable Judgment Day R2 — final OOS authority closure

| Evidence | Result |
|---|---|
| RED / threats | Campaign-race and claimed-recovery tests initially failed collection because `FinalOosRepository` did not exist. The scoped cases now cover legacy unbound resume, authenticated binding substitution, sealed response crash/reconciliation, append-only abandonment/replacement, and a two-candidate same-campaign race. |
| Binding | Every profile-bound resume with persisted OOS state reauthenticates one active PASS attempt and its immutable receipt/report/outcome/backtest/run-hash/OOS-result/metrics binding before any further dispatch. Missing legacy rows and substituted bindings return INCONCLUSIVE with zero OOS redispatch and are never retro-certified. |
| Recovery | Same-owner claimed execution reuses an authenticated sealed response. Otherwise production proves the exact owner tree absent and no report before appending an authenticated ABANDONED event and minting a distinct linked attempt; claims are never cleared or reused. |
| Concurrency | Migration 042 atomically inserts the campaign owner and root attempt in one immediate transaction. The two-connection race proves one owner, one claim, one simulated external spawn, and one pre-claim refusal. |
| Validation | Focused affected suite: `224 passed in 19.39s`; migration suite: `622 passed in 40.68s`; final full backend: `5983 passed, 9 deselected in 253.99s`. Ruff clean; Pyright 1.1.411 has 0 errors; compileall, frontend build, and diff check pass. |
| Scope | Only the three accepted R2 final-OOS findings were changed. Relative to target `8461409d`, the complete R2 artifact is 923 additions and 81 deletions across 23 paths, so delivery must retain conceptual boundaries for migration/repository authority, producer/driver composition, and threat/migration tests. No Git, review, push, live MT5, or prior one-judge suspect was touched. |

## Atomic final-OOS projection follow-up

| Evidence | Result |
|---|---|
| RED / crash injection | The production composition test first crashed immediately after candidate-stage ingest and observed a persisted `out-of-sample` backtest, proving the projection committed before the OOS result and binding. The final cases inject a crash after ingest and another after OOS result/state but before binding; each now observes no candidate-stage backtest, no OOS result, no binding, and the candidate still `OPTIMIZED`. |
| Atomic boundary | The authenticated `final-oos` attempt remains separately committed. A single outer nesting-aware SQLite transaction now owns `ingest_report()`, `record_oos_result()` plus the candidate transition, `FinalOosRepository.append_binding()`, and the final authenticated binding check. Nested repositories join the outer transaction and issue no hidden commit. |
| Zero-spawn resume | After each injected rollback, the same vertical `run_candidate_pipeline()` composition reconstructs the complete derived projection from the already authenticated attempt and finishes atomically. The external boundary call ledger contains exactly one `final-oos` spawn across the initial execution, two injected projection crashes, and final completion. |
| Focused / runtime | Exact vertical crash test: `1 passed in 1.54s`. Affected driver/campaign/ingest/final-OOS suite: `122 passed in 9.77s`. |
| Full / static / build | `python -m pytest backend/tests -q` with `OPENBLAS_NUM_THREADS=1` -> `5983 passed, 9 deselected, 1629 warnings in 261.73s`; full Ruff -> `All checks passed!`; configured Pyright 1.1.411 -> `0 errors, 0 warnings, 0 informations`; compileall and frontend `npm run build` exit 0. An intentionally over-broad `pyright backend` invocation reported the repository's unconfigured baseline errors; rerunning the configured root command passed. |
| Rollback / scope | Revert only `_persist_profiled_final_oos_projection()` and its call-site adjustment in `driver.py`, the owning-transaction prechecked-limits seam in `campaign/service.py`, the two crash phases in `test_professional_producers.py`, and this evidence section. The append-only ABANDONED path and all unrelated one-judge suspects were not changed. No Git, review, push, or live MT5 action was performed. |

## Fresh full-review R1 — checkpoint-derived WFO summary

| Evidence | Result |
|---|---|
| RED exploit | A self-consistent replacement of persisted fold metrics and aggregate totals, including a recomputed `result_sha256`, was accepted by completed replay with zero callbacks. Exact RED: `test_completed_replay_refuses_self_consistent_substituted_summary_without_callbacks` failed with `DID NOT RAISE FoldExecutionError`. |
| Canonical reconstruction | `_build_authenticated_checkpoint_result()` now reconstructs ordered windows, immutable selections, validation metrics, evidence kind, folds, and aggregate totals exclusively from digest-verified PLAN/TRIAL/SELECTION/VALIDATION checkpoints after authenticating every external attempt/receipt. First PASS append and completed replay use the same builder. |
| Summary / freeze gate | `require_authenticated_true_walk_forward_result()` rehydrates the canonical config, rebuilds the authenticated result, and requires byte equality with the stored result plus its digest. The professional approval composition invokes it immediately before writing the summary and freezing approval. |
| Adversarial coverage | Self-consistent substitutions of fold metrics/totals, window data, or selected parameters are all refused before any trial, selection, validation, or external spawn: `3 passed in 1.36s`. |
| Focused / full | WFO resume, production composition, driver, and final-OOS authority: `89 passed in 8.01s`. Full backend: `5986 passed, 9 deselected, 1629 warnings in 261.13s`. |
| Static / build / scope | Full Ruff clean; configured Pyright 1.1.411 reports 0 errors; compileall, frontend build, and `git diff --check` exit 0. Only WFO canonical reconstruction, its pre-freeze call, the exploit test, and this evidence were changed. Judge-A-only pre-seal OOS recovery and unrelated code were not touched. No Git, review, push, or live MT5 action was performed. |
