# Verification Report - phase-9-compile-smoke-front

**Change**: phase-9-compile-smoke-front (SAFETY-RELEVANT)
**Mode**: hybrid (openspec file + Engram `sdd/phase-9-compile-smoke-front/verify`)
**Verdict**: PASS WITH WARNINGS - status `issues-found` (1 WARNING, 0 CRITICAL, 2 SUGGESTION)

## Ground-truth execution (run by verifier)

| Command | Result |
|---|---|
| `./.venv/Scripts/python.exe -m pytest -q` (full, NO --ignore) | **1541 passed, 5 deselected** (mt5live/real_terminal), 30.18s |
| `./.venv/Scripts/python.exe -m ruff check .` | **All checks passed!** |
| Targeted slice (front + compile + pipeline + structural guard) | 68 passed, 1 deselected |

Structural source-scan (`TestOrchestratorModuleCoveredByStructuralScan`,
test_permissions.py:497) green: `rtb.orchestrator` proven free of forbidden
trade/subprocess symbols, no `subprocess` import, tester reached only via guarded
entry points.

## Completeness

All tasks.md items `[x]` except **7.1 (review)**, reserved for the orchestrator's
post-apply review (executed: Judgment Day 2 blind judges + full 4R + focused safety
re-judge). No orphaned/partial work.

## Spec-scenario compliance (6 requirements, 15 scenarios)

### research-orchestrator-driver delta (5 req / 12 scenarios) - ALL COMPLIANT
- GENERATED entry, mq5_path unset -> InputBindingError, state unchanged: test_mq5_path_none_raises_input_binding_error
- Mismatched .mq5/.ex5 suffix -> InputBindingError: test_mq5_ex5_suffix_mismatch_raises_input_binding_error (+ non-.mq5 suffix hardening)
- Successful compile -> COMPILED: test_compile_success_transitions_to_compiled
- Genuine (base) CompileError -> CANDIDATE_REJECTED, no retry: test_compile_error_rejects_candidate_via_rejected_by_gate
- Launch/timeout subclass -> bounded retry -> INCONCLUSIVE, no mutation: test_compile_launch_error_retries_then_inconclusive_state_unchanged
- Passing smoke -> SMOKE_TEST_PASSED: test_smoke_pass_transitions_to_smoke_test_passed
- Dud smoke (< min) -> CANDIDATE_REJECTED: test_smoke_dud_rejects_candidate
- Smoke window in-sample only: test_smoke_window_is_clamped_prefix... + ..._clamps_at_train_end... (asserts 2020-01-01 -> 2020-01-11, < train_end 2021-01-01, < OOS 2021-06-01)
- Smoke execution hiccup -> INCONCLUSIVE, state unchanged: test_smoke_execution_hiccup_is_inconclusive_state_unchanged
- Gate FAIL not overridden / execution error retries: pre-existing walk-forward tests (unchanged)
- Structural scan covers rtb.orchestrator incl. compile/smoke: test_rtb_orchestrator_defines_no_forbidden_symbol + subprocess/guarded-entry tests
- Compile step never bypasses guarded choke-point: test_rtb_orchestrator_reaches_tester_only_via_guarded_entry_points + compile.py:260-269
- Full GENERATED -> APPROVED_FOR_DEMO chain over fakes: test_full_generated_to_approved_chain_over_fakes

### ea-compilation delta (1 req / 3 scenarios) - 2 COMPLIANT, 1 SPEC-TEXT STALE
- Genuine log-reported error -> base CompileError: COMPLIANT (compile.py:306-311)
- Launch timeout -> dedicated CompileLaunchError subclass: COMPLIANT (TestCompileLaunchErrorSplit, compile.py:270-282)
- Missing/unverified .ex5 -> base CompileError ("unchanged"): CONTRADICTED - see WARNING-1

## Reclassification enforcement (as required)

The apply-phase Judgment Day CRITICAL fix (Engram #3075) reclassified BOTH
"no log produced" (compile.py:284-293) and "clean 0-errors log but missing .ex5"
(compile.py:313-326) from base `CompileError` (permanent reject) to retryable
`CompileLaunchError`. Only a genuine LOG-REPORTED error (`_ZERO_ERRORS_PATTERN`
absent, compile.py:306) is a terminal candidate defect -> CANDIDATE_REJECTED. Every
environment/IO fault (launch timeout, foreign-terminal refusal, enum failure,
unreadable log, missing artifact, undeletable stale leftover) -> `CompileLaunchError`
-> RETRYABLE -> bounded retry -> INCONCLUSIVE, no mutation. `RETRYABLE`
(models.py:271-278) includes `CompileLaunchError`. Correct, safety-improving, fully
tested.

## Safety invariant - HOLDS

- No `subprocess` in `rtb.orchestrator` (structural test green).
- Driver never mints `ApprovedTarget` - `approved` is a caller-supplied param on
  every `_step_*`; `ApprovedTarget` imported for typing only.
- Compile spawns MetaEditor ONLY via `deps.compile_ea_fn` -> `compile_ea()` ->
  `_derive_metaeditor_target(approved)` -> guarded `process.launch(check_exit_code=False)`
  (compile.py:260-269). No new spawn surface.
- No foreign/`audit_readonly` targeting, no image-name kill, no trade-mutation
  method. No `Capability`/`MODE_CAPABILITIES`/schema/migration change (structural
  test `test_rtb_orchestrator_introduces_no_capability_enum...` green).
- `COMPILED`/`SMOKE_TEST_PASSED` remain plain table edges; writes go only through
  `record_compile_result`/`record_smoke_result`, never a direct driver
  `machine.transition()`.
- Re-judge confirmed guarded `process.launch()` block byte-for-byte unchanged.

## No generation / no strategy defaults - CONFIRMED

`SmokeConfig.window_days` REQUIRED (no default, models.py:209); `min_smoke_trades`
mechanical, fail-closed `>= 1` in BOTH `SmokeConfig.__post_init__` (models.py:212-220)
AND `record_smoke_result` (pipeline.py:221-233). No IDEA->GENERATED path. EA source,
ApprovedTarget, and smoke window all caller-supplied.

## Issues

### WARNING-1 - ea-compilation delta spec (and design) describe pre-fix behavior
The `ea-compilation` delta scenario 3 "Missing/unverified .ex5 remains the base
CompileError" and its requirement clause, plus design.md Architecture Decision row 2
("genuine log/artifact failures (no log, error lines, missing .ex5) keep raising base
CompileError"), encode the PRE-FIX classification. Shipped, tested code raises
`CompileLaunchError` for missing .ex5 and no-log
(test_missing_ex5_artifact_raises_compile_launch_error_not_candidate_reject). Spec/
design drift, NOT a code or safety defect - the code is the approved Judgment Day
CRITICAL fix. Stale text also persisted in Engram spec #3070. ACTION BEFORE ARCHIVE:
amend ea-compilation delta scenario 3 + requirement clause + design decision row 2 to
state missing/unverified .ex5 and no-log are environment faults -> retryable
`CompileLaunchError` (only a genuine log-reported error remains terminal base
`CompileError`). One-line doc correction; no code change.

### SUGGESTION-1 (pre-existing, non-blocking) - '0 errors' log-spoof residual
`compile.py` detects success via `_ZERO_ERRORS_PATTERN` over the MetaEditor log; a
log literally containing "0 errors, 0 warnings" satisfies it. Pre-existing property
of log-based success detection, NOT introduced here. Now bounded: a clean log with a
missing `.ex5` yields `CompileLaunchError` (retry/INCONCLUSIVE), not a false COMPILED.
Track as pre-existing follow-up; not a blocker.

### SUGGESTION-2 (doc nit) - stale tasks.md deviation note
tasks.md 3.6 note says `min_smoke_trades == 0` is accepted; current code fail-closes
on `min_smoke_trades < 1` in both `SmokeConfig` and `record_smoke_result`. Behavior is
stricter/safer than the note; update it.

## Verdict

Implementation matches intent, tasks complete (bar orchestrator-run review), safety
invariant holds, 14/15 spec scenarios have passing non-vacuous tests. The single
WARNING is a stale spec/design description of an approved safety fix - documentation
reconciliation, not a code fix. Recommend amending the ea-compilation delta spec +
design, then archive.
