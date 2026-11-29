# Step 04 reliability — bounded closure report

## Status: correction round 1 complete; scoped re-judgment pending

**Scope:** the current six-file orchestrator code/test diff only: terminal retry guidance after mixed transient and terminal nonretryable failures. Step 03 was published at `e144a577`; prior handoff evidence records final external Judgment Day approval, although `03-statistical-assessment.md` leaves that final handoff external. This report does not advance Step 05.

## Judgment Day initial review and correction round 1

The initial review was bound to frozen tree `3609771f02bdacbd04643fa0e8491006d40fd9ac` over base HEAD `e144a5772065e3ffe29622020718669c7acc392b`. The controller authorized only these corroborating severe findings:

| ID | Severity | Frozen location | Frozen claim |
| --- | --- | --- | --- |
| `JD-A-001` | HIGH | `backend/src/rtb/orchestrator/models.py:259` | Adding `terminal_retry_disposition` before the existing `retry_hint` field breaks legacy positional `PipelineOutcome` construction, which can omit an OOS continuation hint and misclassify the pause. |
| `JD-B-001` | MEDIUM | `backend/src/rtb/orchestrator/models.py:259` | The inserted field silently changes the public dataclass positional signature; an eighth positional retry hint no longer serializes as the explicit continuation instruction. |

Correction round 1 preserves the complete preexisting positional signature by appending `terminal_retry_disposition` after `retry_hint`. A focused regression constructs `PipelineOutcome` with the preexisting eight positional arguments and proves `confirm-oos-spend` serializes unchanged. Existing keyword-based typed-disposition behavior remains unchanged.

Focused causal evidence: before the field reorder, the new positional regression failed with `KeyError: 'retry_hint'` (`1 failed in 2.16s`). After the reorder, that regression plus the narrow retryable and nonretryable explicit-disposition serialization regressions passed (`3 passed in 2.20s`). Ruff passed on the two touched Python files. Tracked and standalone-report whitespace checks were clean; the standalone check emitted only the expected LF-to-CRLF warning.

This correction is awaiting scoped re-judgment of exactly `JD-A-001` and `JD-B-001`. No Judgment Day approval is claimed.

The fix corrects the orientation of retry guidance from the actual terminal failure after prior transient failures. It does not alter persistence, schema, API, UI, gates, OOS authority, financial verdicts, or historical replay. Existing ownership, pause, watchdog, and recovery mechanisms were exercised through isolated fixtures; they were not extended or measured as an integrated production reliability path.

**Working tree/CWD:** `main`; `C:/Users/Administrator/Desktop/RTB-MT5`. Before Judgment Day correction, the six-file code/test diff was `+85/-69 = 154`; after preserving positional compatibility and adding its focused regression, the final approved code/test diff is `+103/-69 = 172`. Both are historical measurements of their respective candidate trees and remain within the 400-line unit budget; this report is separate.

## Implemented shared-root fix

`TerminalRetryDisposition` is a typed terminal fact with `RETRYABLE` and `NONRETRYABLE` members. The flow is deliberately explicit:

1. `driver._run_with_retry()` classifies the exception which ended the step and stores the disposition on `_InconclusiveStop`.
2. `run_candidate_pipeline()` carries it into `PipelineOutcome`.
3. `bootstrap.outcome_to_document()` gives that typed terminal fact precedence when choosing `retry_hint`.
4. Legacy direct `PipelineOutcome` constructions keep `terminal_retry_disposition=None` and use the compatible `attempts >= max_attempts` fallback.

Thus a retryable failure exhausted at the bound yields `retry-may-help`; a terminal nonretryable failure yields `retry-will-not-help` even if earlier retries made the attempt count reach the bound. `test_orchestrator_bootstrap.py::TestOutcomeToDocument::test_nonretryable_terminal_fact_overrides_attempt_ceiling` pins the former mislabelled shape; `test_orchestrator_driver.py::test_mixed_retryable_then_nonretryable_reports_true_attempt_count` and `::test_retryable_error_exhausted_returns_inconclusive_no_mutation` pin both dispositions.

The remaining limit is intentional and disclosed: broad `BacktestError` classification is best-effort. `BacktestLaunchError` is narrower but remains a `BacktestError`; it and a genuine no-report failure remain retryable-classified. There is no discriminator or production frequency evidence that would justify changing this taxonomy.

## Coverage and retained boundaries

This table characterizes existing mechanisms at their tested component boundaries. It is not evidence of one complete modern-supervisor traversal: the recovery fixtures include legacy recovery paths, while pause fixtures exercise recorder/launcher contracts rather than the full detached-owner lifecycle.

| Requested class | Isolated fixture / source authority | Bounded conclusion |
| --- | --- | --- |
| Contention and duplicate prevention | `test_api_operator_workflow.py::test_drive_preserves_oos_confirmation_and_deduplicates_active_terminal`; `operator_jobs.admission` / durable job repository | Repeated active-drive requests return one job and launch once. |
| Supervisor loss | `test_operator_job_recovery.py::test_recovery_marks_proven_absent_legacy_job_lost_and_preserves_evidence`; `supervisor._reconcile_owned_job()` | The legacy recovery fixture records proven owner absence as `lost` and preserves existing evidence; it does not traverse the complete modern supervisor. |
| Restart reconciliation | `test_operator_job_recovery.py::test_restart_reconciliation_appends_without_replacing_legacy_error`; `supervisor.reconcile_running_jobs()` | The legacy restart fixture appends diagnostic context without replacing prior error evidence; it is component evidence, not an end-to-end restart measurement. |
| Stalled progress | `test_operator_job_watchdog.py::test_incident_mt5_idle_while_python_progresses_would_not_be_terminated`, `::test_stall_evidence_is_persisted_and_read_back_before_kill_authority`, `::test_progress_during_evidence_sampling_disarms_termination`; `watchdog.is_stalled()` / `capture_stall_decision()` | A phase-specific timeout needs persisted/read-back evidence; resumed progress disarms termination. |
| Uncertain-completion reconciliation | `test_operator_job_recovery.py::test_recovery_refuses_blockers_atomically`; `supervisor._reconcile_owned_job()` | The isolated recovery boundary refuses ambiguous/live/foreign blockers without mutation; this does not reproduce a complete uncertain modern-owner termination. |
| Bounded transient retry | `test_orchestrator_driver.py::test_retryable_error_exhausted_returns_inconclusive_no_mutation`; `driver._run_with_retry()` | Retry budget is bounded and leaves the candidate at its prior state on exhaustion. |
| New-decision pause | `test_operator_job_progress.py::test_authenticated_pause_records_incident_and_conservative_exposure_wording`, `::test_authenticated_screening_pause_has_no_divergence_incident`, `::test_launcher_records_oos_pause_without_mislabeling_screening`; `progress.OperatorJobProgressRecorder` | Recorder/launcher fixtures keep divergence, screening, and OOS-consent pause records distinct; they do not execute the complete supervisor lifecycle. |

Recovery isolation is narrower than whole-database byte identity. `test_orchestrator_integration.py::TestResumeOnRestartIdempotency::test_resume_from_out_of_sample_passed_does_not_redo_oos_and_proceeds` proves a candidate already at `OUT_OF_SAMPLE_PASSED` makes no OOS backtest call and retains one OOS backtest row. `test_operator_job_outcomes.py::test_candidate_terminal_state_does_not_reinterpret_bound_oos_decision` proves a later candidate terminal state does not reevaluate the persisted financial OOS decision. These tests support no OOS replay and no financial-rejection reinterpretation, not a claim that every database byte is identical.

## Root-cause ranking and timing boundaries

Only the evidenced shared root was implemented: terminal attempt count was being used as retry guidance after a mixed retry sequence. It is ranked first by deterministic reproducibility and direct operator-guidance impact, not by production frequency; no production frequency data was inspected or claimed. The broad `BacktestError` ambiguity is unresolved and non-actionable without a reliable discriminator and frequency/cost evidence.

Defensible pre-existing timing boundaries are: queue/admission creation; owner execution start/finish; heartbeat/progress records; phase-specific watchdog timeout; reconciliation observation; and authenticated decision pause. Step 04 added no timing instrumentation or operational duration measurement. `watchdog.is_stalled()` defines a configured threshold crossing from the latest progress record; it does not reveal the exact physical stall onset. Owner death is observed when named-owner reconciliation finds absence; it is not a measured death timestamp. Manual intervention duration and external effects are unknown.

Concrete durations are fixture/configuration values only, not production reliability measurements: watchdog tests use 3,600 seconds for MT5, 60 seconds for tick evidence, and a 0.01-second sample; the suites below took their recorded command durations. No queue wait, real MT5 stall/restart, owner-death latency, human intervention duration, or production reliability rate was measured.

## Pre-review verification and historical evidence

All recorded commands used `C:/Users/Administrator/Desktop/RTB-MT5` and the locked environment. The current final affected suites passed: `173 passed in 28.50s`. The exact report-cited isolated selector passed: `16 passed, 1 warning in 6.88s` (Starlette/httpx deprecation). Ruff over all six changed code/test files passed, and tracked `git diff --check` is clean.

The verifier found a stale `models.py` attempts-contract claim. Its correction was documentation-only; it did not reveal or change behavioral failure. That pre-Judgment-Day candidate measured `+85/-69`; the final approved `+103/-69` code/test measurement additionally includes the positional-compatibility correction and focused regression recorded below.

The following are historical evidence, not current-final commands: writer affected suites `173 passed in 31.20s`; prior independent affected suites `173 passed in 29.93s`; prior corrected class selection `20 passed in 7.49s` with one dependency deprecation warning; and the initial independent selector's node-id typo (exit 4, no tests collected), superseded by its corrected run.

`git diff --check` examines tracked changes and therefore excludes this untracked report. This report is separately checked with `git diff --no-index --check -- /dev/null docs/improvement-handoff/reports/04-reliability.md`; observed exit 1 is expected because it compares content against `/dev/null`. The command emitted only Git's LF-to-CRLF working-copy warning, with no whitespace diagnostic. Normal markdown readback and line count are also recorded after this update.

The pre-review bounded verification passed for the retry-guidance change and the cited fixture boundaries. It is not a Judgment Day approval. No global/full-suite or production-reliability pass is claimed. Each requested class has relevant isolated component evidence, but not one uniform architectural depth or an integrated modern-supervisor traversal. Runtime observations remain pending: real Windows owner death, MT5 stalls/restarts, production contention/frequency, and operational intervention duration were not run or inferred.

## Incident, rollback, and boundaries

An empty untracked root path named `=` appeared during the work. Its provenance is uncertain; the user explicitly authorized its removal. It is absent now, and no other unexpected path was observed.

Rollback is non-destructive review/edit limited to the six listed orchestrator/test files; no schema or data rollback exists because none changed. No automatic commit, push, or Step 05 action occurred. The historical MCP scanner defect is separate and out of scope.

## Next boundary

Stop after correction round 1 evidence is returned for scoped re-judgment. The next numbered prompt requires explicit user supply; this report grants no Step 05 methodological change, runtime operation, commit, or push.
