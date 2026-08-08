```yaml
schema: gentle-ai.verify-result/v1
evidence_revision: sha256:4b7540cd4fc4a1dcce42bdd707be6f61e7a5d2054086048bd3a0f054b1fa828e
verdict: pass_with_warnings
blockers: 0
critical_findings: 0
requirements: 10/10
scenarios: 21/21
test_command: .venv/Scripts/python.exe -m pytest -q
test_exit_code: 0
test_output_hash: sha256:8c5fa49e4463530d6c4ec7ff6b19741c1e338035eb258bacb108c1402f425ff0
build_command: cd frontend && npm run build
build_exit_code: 0
build_output_hash: sha256:1cfa83e54e722cb3f4e73eb1c17644119ffd76ec0e5d833601287f1bfd90b588
```

## Verification Report

**Change**: `close-priority-backlog-1-6`  
**Version**: SQLite schema 29
**Mode**: Standard, full spec-driven re-verification
**Verified implementation revision**: `94ed9ff5fdff0e55668599bf1a0ffb26ba7fd5c8`

This independent re-verification consumed failed evidence revision
`sha256:89c9925fcee45b978929330f3a22b10ccc5f86f7fd8e95914d101cda119784ba`
and remediation revision
`sha256:009c9f1649569b9b3c37532fed51e20194a6191f43d1530cb5ed82cf7844ca42`.
Both preimages still reproduce those exact hashes. No product code was modified;
new verifier-only artifacts and exact command outputs are under
`reverification-evidence/`.

### Completeness

| Metric | Value |
|---|---:|
| Tasks total | 17 |
| Tasks complete | 17 |
| Tasks incomplete | 0 |
| Requirements total | 10 |
| Fully compliant requirements | 10 |
| Scenarios total | 21 |
| Compliant scenarios | 21 |

All task boxes are checked, so full verification was permitted.

### Build and Test Execution

| Command | Exit | Result | Exact output |
|---|---:|---|---|
| `.venv/Scripts/python.exe -m pytest -q` | 0 | 5452 passed, 8 deselected, 1597 dependency-owned warnings in 149.96s | `backend-pytest.txt`, SHA-256 `8c5fa49e4463530d6c4ec7ff6b19741c1e338035eb258bacb108c1402f425ff0` |
| `.venv/Scripts/python.exe -m ruff check backend/src backend/tests` | 0 | All checks passed | `ruff.txt`, SHA-256 `82b3e6a6c090a57601d22943bd23fca9218d1031dbe5a7b754092f9a156b4f18` |
| `cd frontend && npm test` | 0 | 29 files and 330 tests passed; no React `act` warning | `frontend-vitest.txt`, SHA-256 `0d09363af0dfbc4743c97e117cac4e3727d139112d6db558e204bb4640e13434` |
| `cd frontend && npm run build` | 0 | TypeScript and Vite build passed | `frontend-build.txt`, SHA-256 `1cfa83e54e722cb3f4e73eb1c17644119ffd76ec0e5d833601287f1bfd90b588` |
| Former-critical targeted set (six explicit tests) | 0 | 6 passed in 1.15s | `critical-remediation.txt`, SHA-256 `908ff405f1c49cab98abaea7f2bd63e2d6a537fa8dc9426bb5394fc343c7856a` |
| `.venv/Scripts/python.exe openspec/changes/close-priority-backlog-1-6/reverification-evidence/runtime-harness.py` | 0 | Fresh/upgraded/blessed/refused migration, attestation, rowid, and unchanged-original checks passed | `runtime-harness.txt`, SHA-256 `491865271b6b496510709ec164ef882c6f7910290e9166fe49206c4aaa10811d` |

**Coverage**: not available. `pytest-cov` is not installed and the project has no
coverage threshold. Frontend build artifacts remained deterministic:
`dist/index.html` SHA-256
`80084f0d1b1f7538f8f993b05907e3d25dda23eedca3e2061fc057fd95eaa4d7` and
`dist/assets/index-oGiLxTQK.js` SHA-256
`2e15ff35a69e70d6c3e8f303304689c92e5a9253d93b4dbb3706efa145c6ded2`.

### Runtime Migration and Integrity Evidence

- A fresh database reached v29, attested `verified`, produced a `clean` rowid
  verdict, had zero missing/uncheckable guarded identities, and had canonical
  schema SHA-256
  `2371f07ddaad9f22c841fc039ae734b265b2e0813286c241aee724879ca09aaf`.
- A v27 database containing `deals.id=-1` upgraded to v29; a subsequent normal
  insert succeeded, attestation verified, and the rowid audit remained clean.
- A deliberately incomplete `PRIMARY KEY`/`UNIQUE(code)` guard was repaired at
  v29. The new UNIQUE arm refused `INSERT OR REPLACE`, no guarded identity was
  missing, and blessed-genesis attestation verified.
- An expression UNIQUE identity that cannot be derived safely raised
  `UnsupportedMigrationShapeError`; schema version stayed 28, canonical schema
  bytes were unchanged, and no version-29 ledger row was committed.
- Read-only `research.db` (v26) and `backend/var/rtb.db` (v20) both attested and
  audited clean. Backup copies upgraded to v29 with verified attestation, clean
  rowid audits, and zero missing identities. Original DB/WAL/SHM snapshots were
  byte-identical before and after the harness.

### Former CRITICAL Findings

1. **C1 — RESOLVED.** Migration 029 now derives every guarded INTEGER PRIMARY
   KEY and column-based UNIQUE identity, repairs missing predicates, refuses
   unrepresentable expression identities before mutation, and makes v29+
   attestation fail on a later incomplete arm. Five discriminating tests and the
   independent runtime harness passed.
2. **C2 — RESOLVED.** `docs/ARCHITECTURE.md` now distinguishes reconstructable
   MT5-returned history from unavailable deals and unknowable peaks. The
   documentation contract test passed in both the focused set and full suite.

### Spec Compliance Matrix

| Requirement | Scenario | Passing runtime evidence | Result |
|---|---|---|---|
| Audit drawdown uses opening and prior peak | Mid-position | `test_audit_runner.py::TestPreWindowPeakReachesTheDrawdownSeries::test_window_drawdown_uses_the_relevant_pre_window_peak` | ✅ COMPLIANT |
| Audit drawdown uses opening and prior peak | Baseline | `test_analytics_deals.py::TestWindowOpeningBalance::test_a_full_history_caller_is_byte_identical_to_before` | ✅ COMPLIANT |
| Documented limitation states only what holds | Accurate limitation | `test_documentation_contracts.py::test_audit_history_limitation_distinguishes_reconstructed_from_unavailable` | ✅ COMPLIANT |
| Research requires declared tick source | Missing | `test_orchestrator_launcher.py::test_tick_source_argument_is_required_before_launcher_dispatch`; driver omission regression | ✅ COMPLIANT |
| Windowed analytics accepts opening/prior peak | Opening decline | `test_analytics_deals.py::TestWindowOpeningBalance::test_with_the_opening_level_the_decline_is_measured` | ✅ COMPLIANT |
| Windowed analytics accepts opening/prior peak | Omitted | `test_analytics_deals.py::TestWindowOpeningBalance::test_a_full_history_caller_is_byte_identical_to_before` | ✅ COMPLIANT |
| Windowed analytics accepts opening/prior peak | Isolation | `test_analytics_deals.py::TestWindowOpeningBalance::test_a_prior_peak_above_the_window_opening_seeds_drawdown_only` | ✅ COMPLIANT |
| Windowed analytics accepts opening/prior peak | Lower context | `test_analytics_deals.py::TestWindowOpeningBalance::test_a_prior_peak_below_relevant_window_levels_changes_nothing` | ✅ COMPLIANT |
| Grid points have canonical evidence | Inconsistent | `test_sensitivity_gate.py::TestEvidenceBindingGuard` tampering regressions | ✅ COMPLIANT |
| Grid points have canonical evidence | Resume | `test_sensitivity_runner.py::TestPartialGridResume::test_retry_dispatches_only_points_missing_from_durable_evidence`; orchestrator retry regression | ✅ COMPLIANT |
| Execution provenance is atomic | Failure | `test_orchestrator_driver.py::test_oos_ingest_and_candidate_stage_provenance_are_atomic` | ✅ COMPLIANT |
| Execution provenance is atomic | Reuse | `test_storage_ingest.py::TestCandidateStageContextBinding::test_identical_context_reuses_the_backtest_and_stage` | ✅ COMPLIANT |
| Dispatch and resume are safe | Closed | `test_orchestrator_driver.py::test_closed_campaign_refuses_every_single_process_dispatch_before_it_runs` | ✅ COMPLIANT |
| Dispatch and resume are safe | Interrupted | `test_orchestrator_driver.py::test_oos_step_crash_after_ingest_resumes_from_durable_provenance_without_redispatch` | ✅ COMPLIANT |
| Driver pins declared tick dataset | Omitted | `TestTickDatasetPinningSeam::test_omitting_the_parameter_launches_nothing_and_preserves_state` | ✅ COMPLIANT |
| Driver pins declared tick dataset | Identical | `TestTickDatasetPinningSeam::test_declared_directory_pins_once_across_two_drives` | ✅ COMPLIANT |
| Driver pins declared tick dataset | Moved | `TestTickDatasetPinningSeam::test_moved_dataset_stops_before_any_state_advance` | ✅ COMPLIANT |
| Async dispatch does not block | Concurrent | `TestSdkDispatchConcurrencyAndParity::test_blocking_sdk_dispatch_does_not_stall_the_event_loop` plus serialization tests | ✅ COMPLIANT |
| Async dispatch does not block | Parity | SDK/direct envelope and exception parity regressions | ✅ COMPLIANT |
| Superseding migrations remain attestable | Supersession | superseding-DDL, blessed-live-deviation, rollback, and runtime-upgrade evidence | ✅ COMPLIANT |
| Superseding migrations remain attestable | Missing arm | missing UNIQUE/PRIMARY repair, post-v29 attestation refusal, expression-refusal tests, and runtime harness | ✅ COMPLIANT |

**Compliance summary**: 21/21 scenarios and 10/10 requirements compliant.

### Correctness (Static Evidence)

| Requirement | Status | Notes |
|---|---|---|
| Windowed audit drawdown | ✅ Implemented | Audit reconstructs opening and relevant prior peak; analytics seeds drawdown only. |
| Accurate audit limitation | ✅ Implemented | Documentation and contract test identify the reconstructable/unavailable boundary. |
| Declared tick source | ✅ Implemented | Public driver and CLI refuse omission before dispatch. |
| Deal analytics context | ✅ Implemented | Finite optional levels affect only drawdown. |
| Sensitivity canonical evidence | ✅ Implemented | Context is hashed/persisted, stored metrics are reloaded, and only missing points dispatch. |
| Atomic execution provenance | ✅ Implemented | Backtest ingestion and candidate-stage/context binding share one transaction. |
| Dispatch/resume safety | ✅ Implemented | Every external process has a fresh closed-campaign preflight; committed OOS evidence is reused. |
| Nonblocking MCP | ✅ Implemented | SDK dispatch runs in a worker thread behind per-server serialization. |
| Superseding attestation | ✅ Implemented | Live-copy prediction attests exact superseding DDL results. |
| Derived PK/UNIQUE completeness | ✅ Implemented | Migration 029 repairs derivable gaps and attestation/refusal paths fail closed. |

### Coherence (Design)

| Decision | Followed? | Notes |
|---|---|---|
| Reuse contextual `candidate_backtests` stages | ✅ Yes | OOS and sensitivity evidence use the designed write-once identity. |
| Hash sensitivity context and reload metrics | ✅ Yes | Runner callbacks and gate validation match the design. |
| Require tick source at the public boundary | ✅ Yes | Driver and CLI reject omission. |
| Hash superseding DDL on a live database copy | ✅ Yes | Attestation predicts SQLite's exact result without live mutation. |
| Derive every guarded primary/unique identity | ✅ Yes | Migration 029 completes the migration-028 repair surface. |
| Thread-offload SDK dispatch with per-server serialization | ✅ Yes | Direct/wire outcome contracts remain covered. |
| Add optional prior peak balance | ✅ Yes | Only drawdown consumes it. |

### Issues Found

#### CRITICAL

None.

#### WARNING

1. The backend suite still emits 1597 dependency-owned deprecations from the
   FastAPI/Starlette `httpx` transition and MLflow's `codecs.open()` use. No
   locally owned collection warning reappeared.
2. No coverage plugin or project threshold exists, so runtime scenario coverage
   is proven by named passing tests rather than a percentage.
3. `openspec/config.yaml` still records the pre-remediation baseline of 5446
   selected tests and says full execution is reserved for task 5.2; the current
   measured result is 5452 selected tests and the independent suite has run.
4. `docs/ROADMAP.md`'s global policy still says Judgment Day and 4R are always
   combined, while this change's explicit policy and current workflow require one
   authority, Judgment Day only. This is a documentation-policy inconsistency,
   not an implementation defect.

#### SUGGESTION

1. Update lifecycle wording (`re-verification pending`) and measured counts when
   the parent records Judgment Day/archive completion; do not rewrite this
   verifier's frozen evidence preimage.

### Verdict

**PASS WITH WARNINGS**

All 17 tasks, 10 requirements, and 21 scenarios are complete and supported by
current passing runtime evidence. Both former CRITICAL findings are resolved.
The remaining items are non-blocking dependency/tooling/documentation follow-ups;
the parent may proceed to the single planned Judgment Day authority.
