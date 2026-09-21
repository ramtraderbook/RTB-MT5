# Unattended Mission Production Integration

## Objective

Make the supported unattended mission workflow compose through professional profile preparation, atomic mission campaign creation, public terminal outcomes, pre-dispatch final-OOS authority, shared durable budgets, native pipeline execution, and read-only results.

## Scope and safety

- General production integration only; no strategy- or symbol-specific behavior.
- Strict regression-first development against public composition roots and native internal services.
- Fake only external terminal/data, compiler/tester, and language-generation boundaries.
- No operational campaign/profile capture, MT5/MetaEditor execution, broker orders, OOS consumption, historical database mutation, dependency installation, commit, or push.
- Preserve the existing combined professional capture-and-campaign workflow and all unrelated worktree changes.
- Migrations are append-only and tested only on disposable databases.

## Work units

- [x] **T1 — Reproduce and map the four gaps.** Added named strict-RED tests; no production code was changed.
- [x] **T2 — Add supported professional profile-only preparation.** Reused owned capture, post-observation dataset-manifest capture, professional/real-tick validation, provenance, and selectable-profile checks without creating a campaign. The combined capture-and-campaign path now composes that preparation, and mission authorization remains the sole campaign writer.
- [x] **T3 — Connect native outcomes and pre-OOS intent.** Migration 076 binds mission authorization to campaign/request and at most one candidate/job; mission-bound admission reserves FINAL_OOS transactionally before launch. Public API and MCP drive paths prove the launched job already has its durable effect/binding, duplicate requests launch once, native facts determine outcomes, and migration-076 upgrade attests.
- [x] **T4 — Add shared durable pre-dispatch budgets.** Implement mission-scoped configurable limits for Model1, Model4 revalidation, final OOS, drive admissions, global transient retries, and elapsed execution; reserve before effects, retain uncertain consumption, survive restart, and integrate authoring/driver/job paths.
  - [x] **T4a — Durable contract and atomic reservation ledger.** Frozen optional `MissionExecutionBudgetLimits` is content-bound in `MissionAuthorization`; migration 079 adds the append-only, write-authorized ledger; `MissionCoordinator`/`MissionRepository` reserve atomically before dispatch. Budgetless legacy missions return a typed unbounded result without a ledger row.
  - [x] **T4b — Native driver and professional producer enforcement.** Mission-bound admission reserves `DRIVE_ADMISSION` transactionally before launch and keeps exact replay idempotent. The authenticated composition-root reserver reaches smoke, in-sample, grid, sensitivity, walk-forward, funnel Model1, winner-revalidation Model4, final OOS, driver retries, and winner technical retries. Professional producers receive that authority explicitly rather than querying an environment; reservation IDs are derived from durable subject identity, never a read-before-reserve ordinal. The supervised grammar accepts the optional mission argument without broadening other roots.
  - [x] **T4c — Mission-bound MCP verification enforcement.** `run_smoke`, `run_semantic`, and `freeze_and_mint` reserve `MODEL1` before their tester seam only for campaigns bound by `unattended_mission_campaign_bindings`. Bound calls require matching `mission_id` and non-empty `idempotency_key`; a fresh reservation proceeds, legacy-unbounded compatibility remains, and an exact reservation replay is refused before the public operation can dispatch. Reservation intent binds operation/campaign/design to the trusted current compile receipt's source and binary digests, so changed authored bytes cannot reuse prior intent. Focused public-handler coverage proves semantic and freeze diagnostic-seam reservation, shared exhaustion with a pre-existing driver reservation, handler-level restart persistence, concurrent last-unit admission, and changed artifact identity conflict before a second dispatch. Compile and static remain unreserved; missionless calls retain their legacy compatibility path.
  - [x] **T4d — Preserve microsecond reservation clocks.** Migration 080 supersedes the migration-079 reservation ledger table without changing 079 bytes. It preserves rowids and every existing row/constraint/trigger, retains whole-second UTC values, and accepts canonical six-digit UTC microseconds. `MissionRepository` writes microseconds so restart-based wall-clock enforcement cannot lose the first tester-dispatch fraction. The existing fractional deadline RED is green; migration upgrade, attestation, canonical schema equivalence, and retry-attempt ContextVar coverage remain verified.
- [x] **T5 — Prove the connected process path.** Restored the legacy-helper public stdio native-outcome matrix (economic → `REJECTED`, insufficient → `INSUFFICIENT_EVIDENCE`, technical → `NEEDS_DECISION`, approved → `APPROVED`) and its native fact seeding branch. The connected path authorizes finite limits, runs smoke/semantic/mint before recording `AUTHOR_VERIFIED`, asserts three `MODEL1` plus one `DRIVE_ADMISSION` ledger rows, and confirms restart creates no reservation. The dedicated two-Model1 test proves freeze-and-mint is refused before its diagnostic seam: semantic is the sole marker, no candidate is minted, the ledger remains at two, and launch is absent. The simple `--db` + `--generation-root` helper invocation and its restart test remain restored.
- [x] **T6 — Normalize, document, and independently verify.** Updated the existing unattended-mission sections in `CLAUDE.md`, `docs/ARCHITECTURE.md`, and `docs/GUIA_DE_USO.md` with the profile-only preparation route, one-campaign authorization path, durable budget/replay rules, native outcomes, compatibility boundary, and no-trading invariant. No volatile schema version was added. The final adversarial review is clean; the complete non-operational backend suite passes in bounded shards, the migration and Ruff gates pass, and frontend Vitest is explicitly unavailable because this isolated worktree has no installed frontend dependencies.
- [x] **T7 — Close late T3 verification gaps.** Pin every mission-bound admission replay exit and mismatch refusal, and require a terminal successful native job before APPROVED_FOR_DEMO plus exact OOS evidence can approve the mission. Re-verify the connected stdio path and all three migration-078 mission/kind/state trigger predicates, plus focused lint, without live MT5.
- [x] **T8 — Reusable public MCP mission client.** `rtb.mcp.unattended_client.UnattendedMissionClient` now owns the single fail-fast public-tool sequence, and `scripts/run_unattended_mission.py` is the thin closed-JSON stdio launcher. It validates all locally knowable mission authorization, identity, binding, structural-complexity, domain-verdict, pending-effect, response-byte, workspace, and progress contracts before the corresponding effect; it never supplies `complexity_score`, retries a failed tool, or re-drives a job. The launcher confines mutable paths to an explicit local root, refuses the global binding, writes atomic success/error evidence, and always starts `python -m rtb.mcp` with an explicit local binding and reports disabled. Disposable process acceptance fakes only compiler/tester/job-owner boundaries. Pilots 003/004 and operational databases remain untouched.

## T8 acceptance map

- [x] The historical pilot004 ordering is pinned: binding precedes `check_prior_attempts`; every malformed/refused response stops all later calls instead of indexing absent complexity data.
- [x] Successful ordering is preview → authorize → bind/identity check → prior-attempt/complexity validation → authoring effect → request/design/write/compile/static/smoke/semantic/mint → author submission → pipeline effect → drive/progress/native submission.
- [x] MCP transport errors, empty/non-text/multi-content payloads, invalid JSON, non-object payloads, missing/non-boolean/false `ok`, malformed fields, negative domain verdicts, and identity drift retain tool/stage/original error evidence and stop subsequent calls.
- [x] Complexity must be finite, available, consistent with the campaign ceiling, and not above it. No caller-supplied fallback or hardcoded mint score is accepted.
- [x] The happy path preserves campaign, profile, workspace, mission, request, design, candidate, job, pending-effect, exact provider-result bytes, and native evidence identities through terminal result; progress errors and bounds stop rather than wait forever or re-drive.
- [x] Tests invoke the production client implementation. Real-entry stdio coverage runs `python -m rtb.mcp` with a temporary database/workspace and real binding/complexity validation; only external compiler/tester/job-owner behavior is simulated.
- [x] Verification is complete: focused client/runner/stdio **96 passed** under final independent APPROVED review; full backend **8301 passed, 14 deselected**; frontend Vitest **620 passed**; Ruff passed; Pyright reported zero findings; and `git diff --check` reported no whitespace errors (five LF→CRLF warnings outside the T8 file scope; this run alone does not establish when they originated). The executable remains deliberately provider-neutral and does not resume/recover a stopped mission; a fresh authorized campaign is still required after a terminal client or mission failure.

## TDD and verification

- Strict RED → GREEN → TRIANGULATE → REFACTOR.
- Backend runner: `C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q <scope>` from this worktree.
- Migration gate required for every new migration: `C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_local_migration_gates.py`.
- Lint gate: `C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m ruff check <changed Python paths>`.
- `ruff format` is not a project gate.
- Real-terminal tests remain excluded and must be reported as unexecuted.

## Review workload

High. The work crosses persistence, MCP contracts, capture, authoring, operator jobs, driver/OOS authority, projections, tests, and documentation. Keep each work unit independently reviewable; do not compress code/tests to reduce line count.

## Issue → production path → failing test map

| Gap | Production path exercised | Named RED | Observed failure |
| --- | --- | --- | --- |
| Profile-only preparation | Doctor professional-capture service with fake owned capture, then selectable-profile check | `test_profile_only_professional_preparation_leaves_campaign_creation_to_mission_authorization` | Supported capture creates one campaign (`assert 1 == 0`) before mission authorization can own it. |
| Public outcomes | Fresh MCP stdio process: preview → authorize → pull/submit authoring → pull/submit pipeline evidence | `test_public_stdio_pipeline_evidence_selects_terminal_outcome_without_oos` (`economic-rejection`, `insufficient-evidence`, `technical-uncertain`) | Public submission does not expose a native persisted pipeline terminal transition (`KeyError: 'state'`); economic rejection, insufficient evidence, and uncertainty remain unconnected. |
| Pre-OOS intent | Public candidate drive API and native job-launch seam | `test_mission_bound_oos_intent_is_required_before_candidate_job_launch` (`missing`, `expired`, `revoked`, `candidate-mismatch`) | The drive DTO rejects the mission authority as `extra_forbidden`, not as a mission-bound OOS-intent refusal; no supported binding/reservation exists. |
| Shared budgets | Public `MissionAuthorization` contract and future reservation authority | `test_mission_authorization_exposes_configurable_pre_dispatch_budget_contract` (`n-minus-one`, `n`, `n-plus-one`); `test_budget_reservation_is_atomic_restart_durable_and_stops_external_calls` | `execution_budget` is rejected as an extra input; `MissionExecutionBudget` is not exported. The latter names the required concurrent-last-unit, restart, global-retry, and no-call behavior. |

### RED evidence

Command run from this worktree:

```text
C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_doctor.py backend/tests/test_unattended_mission_stdio.py backend/tests/test_api_operator_workflow.py backend/tests/test_unattended_mission_budgets.py
```

Exact result summary:

```text
12 failed, 66 passed, 1 warning in 57.06s
```

Failure identities:

```text
test_profile_only_professional_preparation_leaves_campaign_creation_to_mission_authorization: assert 1 == 0
test_public_stdio_pipeline_evidence_selects_terminal_outcome_without_oos[economic-rejection]: KeyError: 'state'
test_public_stdio_pipeline_evidence_selects_terminal_outcome_without_oos[insufficient-evidence]: KeyError: 'state'
test_public_stdio_pipeline_evidence_selects_terminal_outcome_without_oos[technical-uncertain]: KeyError: 'mission'
test_mission_bound_oos_intent_is_required_before_candidate_job_launch[missing|expired|revoked|candidate-mismatch]: expected mission-bound final-OOS intent refusal; got RequestValidationError extra_forbidden
test_mission_authorization_exposes_configurable_pre_dispatch_budget_contract[n-minus-one|n|n-plus-one]: execution_budget Extra inputs are not permitted
test_budget_reservation_is_atomic_restart_durable_and_stops_external_calls: ImportError: MissionExecutionBudget is not exported
```

No implementation begins until the corresponding public-path test is observed failing for the intended reason.

### Final-suite regression correction (in progress)

RED observed with the exact clean worktree runner:

```text
PYTHONPATH='backend/src;backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_drive_workspace_binding.py backend/tests/test_storage_schema_migration_022.py backend/tests/test_storage_schema_migration_075.py backend/tests/test_storage_schema.py backend/tests/test_local_migration_gates.py
26 failed, 97 passed, 1 warning in 48.36s
```

The failures were the two `--mission-id` closed-grammar cases plus their 24 option-injection parametrizations, and the structural rowid audit identifying both migration-076 binding tables. Migration 081 is append-only and adds domain plus explicit-positive-rowid reinsert guards; historical migration text remains unchanged. At this checkpoint T6 remained open until the full suite passed.

Focused GREEN observed after completing domain-identity coverage:

```text
PYTHONPATH='backend/src;backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_storage_schema_migration_075.py backend/tests/test_drive_workspace_binding.py
72 passed, 1 warning in 26.20s
```

The full-suite command was started with the same runner and reached 74% without a failure, but the execution harness timed it out at 1200 seconds before pytest reported a final result. At this checkpoint T6 remained open pending a complete rerun.

### Final adversarial blocker correction (strict TDD; checkpoint before T6 closure)

RED observed before the correction with the focused public suite: terminal stdio callers failed with `KeyError: 'native_pipeline_evidence_sha256'`, and the results viewer still claimed missions had no campaign foreign key. The new preflight seam test was retained as a regression guard; the pre-existing implementation already produced zero reservations for a missing artifact because its handler boundary did not reach the mocked external seam, so it was not counted as RED evidence.

GREEN / triangulation observed:

```text
PYTHONPATH='C:/Users/Administrator/Desktop/RTB-MT5-mission-integration/backend/src;C:/Users/Administrator/Desktop/RTB-MT5-mission-integration/backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_unattended_mission.py backend/tests/test_unattended_mission_stdio.py backend/tests/test_mcp_verification.py backend/tests/test_api_results_viewer.py
105 passed, 1 warning in 64.81s
```

Public progress now supplies the persisted native digest only for the exact mission-bound terminal job. MODEL1 reservation wraps the actual smoke/diagnostic seam, FINAL_OOS no longer becomes a generic coordinator pending action, and the viewer projects the bound campaign public ID while retaining null for historical unbound rows. At this checkpoint T6 remained unchecked pending its required full-suite verification.

### T4a strict TDD evidence

RED observed after rewriting `backend/tests/test_unattended_mission_budgets.py` against disposable SQLite plus the public authorization/coordinator/repository seam:

```text
ImportError: cannot import name 'MissionExecutionBudgetKind' from 'rtb.mission'
```

GREEN / triangulation observed with explicit worktree `PYTHONPATH`:

```text
PYTHONPATH=backend/src:backend C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_unattended_mission_budgets.py backend/tests/test_storage_schema.py backend/tests/test_storage_schema_migration_075.py
34 passed in 23.69s

PYTHONPATH=backend/src:backend C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_unattended_mission.py backend/tests/test_local_migration_gates.py
33 passed, 1 warning in 24.96s
```

Coverage proves N-1/N/N+1 for every count, the first-tester-dispatch clock and later deadline refusal, durable restart, exact/conflicting replay, concurrent last-unit serialization, retained reservation consumption, budgetless legacy behavior, malformed limits, and no external boundary reached after reservation refusal. Migration 079 is append-only; earlier migration bytes were not changed.

Final focused verification:

```text
PYTHONPATH=backend/src:backend C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_unattended_mission_budgets.py backend/tests/test_unattended_mission.py backend/tests/test_storage_schema.py backend/tests/test_storage_schema_migration_075.py backend/tests/test_local_migration_gates.py
67 passed, 1 warning in 48.76s

PYTHONPATH=backend/src:backend C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m ruff check backend/src/rtb/mission/__init__.py backend/src/rtb/storage/missions.py backend/src/rtb/storage/schema.py backend/tests/test_unattended_mission_budgets.py backend/tests/test_unattended_mission.py backend/tests/test_storage_schema.py backend/tests/test_storage_schema_migration_075.py backend/tests/test_local_migration_gates.py
All checks passed!
```

### T4d strict TDD evidence

RED observed against the already-added fractional deadline-after-reopen test before migration 080:

```text
PYTHONPATH='C:/Users/Administrator/Desktop/RTB-MT5-mission-integration/backend/src;C:/Users/Administrator/Desktop/RTB-MT5-mission-integration/backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_unattended_mission_budgets.py::test_fractional_tester_deadline_survives_reopen_without_losing_precision
1 failed: mission execution wall-clock budget has expired at started_at + 9.999999 seconds because migration 079 and the storage writer truncated `reserved_at_utc` to seconds.
```

GREEN / migration triangulation:

```text
PYTHONPATH='C:/Users/Administrator/Desktop/RTB-MT5-mission-integration/backend/src;C:/Users/Administrator/Desktop/RTB-MT5-mission-integration/backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_unattended_mission_budgets.py backend/tests/test_storage_schema.py backend/tests/test_storage_schema_migration_075.py backend/tests/test_local_migration_gates.py
43 passed in 36.93s
```

Migration 080 rebuilds the ledger safely, retains a whole-second row byte-for-byte including rowid, accepts canonical microseconds, and its upgrade attests. Existing boundary-upgrade and clean/previous-version paths retain canonical schema equivalence. The retry-attempt ContextVar tests also passed: `3 passed in 3.25s`.

### T4b strict TDD evidence

RED was captured before the grammar/authentication completion with the exact focused mission-bound suite:

```text
8 failed, 364 passed, 3 deselected, 1 warning
```

The failures proved the old closed argv grammar rejected `--mission-id` before native admission and that legacy composition seams did not accept the new authenticated producer authority. The narrow grammar extension first exposed mission authority validation, then the reservation reader was corrected to preserve budgetless legacy authorization payloads.

GREEN / triangulation with the explicit worktree `PYTHONPATH`:

```text
PYTHONPATH='backend/src;backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_unattended_mission_budgets.py backend/tests/test_api_operator_workflow.py backend/tests/test_orchestrator_driver.py backend/tests/test_professional_producers.py backend/tests/test_optimization_runner.py backend/tests/test_sensitivity_runner.py backend/tests/test_walkforward_runner.py backend/tests/test_production_path_integration.py backend/tests/test_local_migration_gates.py
378 passed, 3 deselected, 1 warning in 138.97s

PYTHONPATH='backend/src;backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_local_migration_gates.py
6 passed in 8.70s

PYTHONPATH='backend/src;backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m ruff check <T4b allowed Python paths>
All checks passed!
```

### T4c strict TDD evidence

RED observed before implementation:

```text
PYTHONPATH='backend/src;backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_mcp_verification.py::TestMissionBoundAuthoringBudgetContract
1 failed: run_smoke did not expose mission_id/idempotency_key in its public tool schema.
```

GREEN / focused triangulation observed after implementation:

```text
PYTHONPATH='backend/src;backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_mcp_verification.py backend/tests/test_unattended_mission_budgets.py
70 passed in 34.13s
```

The added adapter coverage proves a bound smoke dispatch reserves before the patched external seam, exact replay consumes one ledger row and returns a structured error before a second public-operation dispatch, and omitted/mismatched mission identity reaches no semantic seam or ledger row. Existing durable-budget coverage retains restart and concurrent-last-unit serialization.

Coverage completion against the existing implementation (no production correction was required):

```text
PYTHONPATH='backend/src;backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_mcp_verification.py backend/tests/test_unattended_mission_budgets.py
76 passed in 35.46s

PYTHONPATH='backend/src;backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m ruff check backend/src/rtb/mcp/verification.py backend/src/rtb/storage/missions.py backend/tests/test_mcp_verification.py backend/tests/test_unattended_mission_budgets.py
All checks passed!
```

The focused handler tests cover semantic reservation before its diagnostic seam, `freeze_and_mint` reservation before its diagnostic seam, shared `MODEL1` exhaustion across a pre-existing driver reservation and distinct authoring tools, handler-level persistence after SQLite reopen, concurrent handler last-unit serialization before the smoke seam, and changed compiled/source identity rejecting a reused idempotency key before its second smoke dispatch. Compile/static and missionless behavior remain outside the reservation path.

### Reservation replay correction strict TDD evidence

RED observed before the correction:

```text
PYTHONPATH=backend/src:backend ../RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_mcp_verification.py::TestMissionBoundAuthoringBudgetContract::test_smoke_exact_reservation_replay_refuses_before_a_second_dispatch backend/tests/test_orchestrator_driver.py::test_mission_composition_reserver_replay_refuses_before_second_tester_dispatch
2 failed: MCP returned `status: ok` on exact replay and the composition-root callback allowed a second tester dispatch.
```

GREEN observed after both call sites fail closed on `MissionExecutionBudgetReservation.replayed`:

```text
PYTHONPATH=backend/src:backend ../RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_mcp_verification.py::TestMissionBoundAuthoringBudgetContract::test_smoke_exact_reservation_replay_refuses_before_a_second_dispatch backend/tests/test_orchestrator_driver.py::test_mission_composition_reserver_replay_refuses_before_second_tester_dispatch
2 passed in 1.72s
```

The previous claim that exact reservation replay invokes the public operation twice is retracted. Admission/job replay returning an already-existing job is outside this correction.

### T3 evidence (in progress)

RED observed:

```text
C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_unattended_mission_stdio.py::test_public_stdio_pipeline_evidence_selects_terminal_outcome_without_oos backend/tests/test_api_operator_workflow.py::test_mission_bound_oos_intent_is_required_before_candidate_job_launch
7 failed: stdio exposed no native terminal state; drive rejected the authority field as extra_forbidden.
```

### Final-review reconciliation coverage (production correction pending)

The final-review correction needs an explicit reconciliation regression suite. The new disposable-database tests use the production mission and operator-job repositories to prove that an exact mission-bound FINAL_OOS intent does not make a dispatched `PIPELINE_ADMITTED` coordinator action uncertain, whether its native job is running or terminal. The stdio public-progress/pull assertion proves the terminal native digest remains observable without submission consuming the pipeline action. A separate repository-backed UNCERTAIN coordinator effect must still fail closed.

RED observed with the exact clean worktree runner:

```text
PYTHONPATH='backend/src;backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_unattended_mission.py backend/tests/test_unattended_mission_stdio.py
3 failed, 36 passed, 1 warning in 36.67s
```

Failure identities:

```text
test_reconcile_preserves_pending_pipeline_while_exact_final_oos_drive_is_running: reconcile transitions ACTIVE/authoring_verified to NEEDS_DECISION despite the exact FINAL_OOS intent and running native job.
test_reconcile_preserves_terminal_native_evidence_until_pipeline_submission: reconcile transitions ACTIVE/authoring_verified to NEEDS_DECISION before pipeline evidence submission.
test_reconcile_marks_an_uncertain_coordinator_action_needs_decision: reconcile leaves a repository-recorded UNCERTAIN coordinator action ACTIVE instead of failing closed.
```

The public stdio observation test passes: terminal digest is exposed by progress and pull returns the existing `PIPELINE_ADMITTED` pending action without submission.

GREEN observed after the narrow reconciliation correction:

```text
PYTHONPATH='backend/src;backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_unattended_mission.py backend/tests/test_unattended_mission_stdio.py
39 passed, 1 warning in 36.47s
```

`MissionRepository` now projects open `DISPATCHED` and `UNCERTAIN` coordinator effects while still excluding `FINAL_OOS`. Reconciliation fails closed for `UNCERTAIN`; it preserves only a `DISPATCHED` `PIPELINE_ADMITTED` effect with the exact persisted native-drive binding, including valid pre-OOS bindings whose `final_oos_effect_id` is null, independent of whether the bound job is active or terminal. It derives no outcome or acknowledgement: public progress/pull exposes terminal evidence and explicit evidence submission remains the advancement authority. Other dispatched coordinator effects continue to transition to `NEEDS_DECISION`.

### T3 GREEN evidence

Focused coverage proves the real-process stdio native outcome matrix (economic rejection, insufficient evidence, technical failure, approval), driver-bound OOS approval evidence, authoring-stage restart, concurrent identical FINAL_OOS reservation, public API/MCP mission-bound drive admission with reservation visible at launch, duplicate idempotency, and migration-076--078 upgrade attestation. Reservation requires an ACTIVE mission with `authoring_verified` readiness and a DISPATCHED `PIPELINE_ADMITTED` effect; it never uses the retired `ready_for_pipeline_admission` readiness. Active-job reuse compares the full mission-bound intent.

Additional T3 negative coverage proves that an `APPROVED_FOR_DEMO` candidate with a structurally exact OOS binding cannot approve the mission after its native job is lost, and that migration 078 rejects an authorized raw binding whose effect is not that mission's DISPATCHED `FINAL_OOS` effect.

### T2 GREEN evidence

```text
C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_doctor.py backend/tests/test_professional_capture_service.py backend/tests/test_unattended_mission.py
51 passed, 1 warning in 25.80s

C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m ruff check backend/src/rtb/doctor/__main__.py backend/src/rtb/doctor/professional_capture.py backend/tests/test_doctor.py backend/tests/test_professional_capture_service.py backend/tests/test_unattended_mission.py
All checks passed!
```

T2 retains the existing RED at `test_profile_only_professional_preparation_leaves_campaign_creation_to_mission_authorization` (`assert 1 == 0`) and turns it green through `prepare_professional_profile()`. The focused coverage also preserves combined-capture compatibility, rejects incomplete/legacy/mismatched profile evidence, proves profile preparation then mission preview/authorization creates exactly one campaign, and retains invalid-preview/no-write and concurrent idempotent authorization coverage.

### T5 seam RED → GREEN evidence (partial)

Current focused verification after restoring legacy helper compatibility and correcting connected ordering/budget assertions:

```text
PYTHONPATH='C:/Users/Administrator/Desktop/RTB-MT5-mission-integration/backend/src;C:/Users/Administrator/Desktop/RTB-MT5-mission-integration/backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_unattended_mission_stdio.py
3 passed, 1 warning in 9.55s
```

T5 completion verification:

```text
PYTHONPATH='C:/Users/Administrator/Desktop/RTB-MT5-mission-integration/backend/src;C:/Users/Administrator/Desktop/RTB-MT5-mission-integration/backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_unattended_mission_stdio.py
8 passed, 1 warning in 20.62s
```

The eight tests are the launch seam, legacy restart, four terminal-outcome cases, connected happy/restart, and Model1 exhaustion.

The connected stdio acceptance requires a deterministic launch observation point while preserving production admission. The first narrow RED asserts that `ResearchWorkflowContext` exposes its own launch seam:

```text
PYTHONPATH='C:/Users/Administrator/Desktop/RTB-MT5-mission-integration/backend/src;C:/Users/Administrator/Desktop/RTB-MT5-mission-integration/backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_unattended_mission_stdio.py::test_research_workflow_context_exposes_injectable_production_launch_seam
1 failed: ResearchWorkflowContext had no launch_fn field.
```

GREEN after adding the `launch_fn` context field, defaulted to production `launch_job`, and passing it directly to `admit_candidate_drive()`:

```text
PYTHONPATH='C:/Users/Administrator/Desktop/RTB-MT5-mission-integration/backend/src;C:/Users/Administrator/Desktop/RTB-MT5-mission-integration/backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_unattended_mission_stdio.py
6 passed, 1 warning in 14.67s
```

This is only the launch-seam prerequisite. The full T5 connected authoring/mint/drive/restart and budget-exhaustion flows remain unchecked.

### T2 CLI correction evidence

The profile-only CLI now reports `profile_preparation: "completed"` while preserving the independently evaluated `ready: false` and campaign blockers. It exits 0 because preparation succeeded; the non-JSON form says `PROFILE PREPARED; CAMPAIGN READINESS BLOCKED: ...` rather than claiming readiness.

```text
C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_doctor.py
19 passed, 1 warning in 7.20s

C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m ruff check backend/src/rtb/doctor/__main__.py backend/tests/test_doctor.py
All checks passed!
```

### T5 independent blocker correction

RED observed with the clean worktree `PYTHONPATH` before the test-only corrections:

```text
PYTHONPATH='C:/Users/Administrator/Desktop/RTB-MT5-mission-integration/backend/src;C:/Users/Administrator/Desktop/RTB-MT5-mission-integration/backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_unattended_mission_stdio.py backend/tests/test_mcp_research_workflow.py backend/tests/test_one_session_research_flow.py
4 failed, 33 passed, 1 warning in 23.23s
```

The launch-injection regression exposed the dataclass-default capture (`observed == []`). The three rebind-routing regressions reached the new mission Model1 reservation helper through `object()` connections (`AttributeError: 'object' object has no attribute 'execute'`).

GREEN observed after the test-only fixes:

```text
PYTHONPATH='C:/Users/Administrator/Desktop/RTB-MT5-mission-integration/backend/src;C:/Users/Administrator/Desktop/RTB-MT5-mission-integration/backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_unattended_mission_stdio.py backend/tests/test_mcp_research_workflow.py backend/tests/test_one_session_research_flow.py
37 passed, 1 warning in 20.95s

PYTHONPATH='C:/Users/Administrator/Desktop/RTB-MT5-mission-integration/backend/src;C:/Users/Administrator/Desktop/RTB-MT5-mission-integration/backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m ruff check backend/tests/helpers/unattended_mission_stdio_server.py backend/tests/test_unattended_mission_stdio.py backend/tests/test_mcp_research_workflow.py backend/tests/test_one_session_research_flow.py
All checks passed!
```

The stdio fake now loads, asserts, finishes, and mutates the exact launch callback job ID and records it with the exact candidate. The connected test compares that record to `drive_candidate`'s returned `job_id`. The MCP admission test injects `launch_fn` into `ResearchWorkflowContext`; routing tests suppress only the irrelevant verification reservation helper and leave production test-double behavior unchanged.

### Final severe findings correction (strict TDD; checkpoint before T6 closure)

RED observed with the exact clean worktree runner:

```text
PYTHONPATH='backend/src;backend' ../RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_api_operator_workflow.py::test_bound_campaign_drive_requires_exact_mission_before_job_or_reservation backend/tests/test_mcp_research_workflow.py::test_research_mcp_bound_campaign_refuses_missing_or_mismatched_mission_before_launch backend/tests/test_orchestrator_driver.py::test_direct_cli_mission_binding_refuses_omission_or_mismatch_before_composition backend/tests/test_unattended_mission.py::test_reconcile_preserves_pending_pipeline_while_exact_pre_oos_drive_is_running backend/tests/test_unattended_mission.py::test_reconcile_preserves_terminal_pre_oos_native_evidence_until_pipeline_submission
7 failed, 1 warning in 7.57s
```

Omission created API/MCP jobs; mismatches reached the later final-OOS check; direct CLI had no binding check; and a NULL `final_oos_effect_id` pre-OOS native binding was not recognized during reconciliation.

GREEN / triangulation observed:

```text
PYTHONPATH='backend/src;backend' ../RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_api_operator_workflow.py backend/tests/test_mcp_research_workflow.py backend/tests/test_orchestrator_driver.py backend/tests/test_unattended_mission.py backend/tests/test_unattended_mission_budgets.py
248 passed, 1 warning in 140.78s

PYTHONPATH='backend/src;backend' ../RTB-MT5/.venv/Scripts/python.exe -m ruff check backend/src/rtb/operator_jobs/admission.py backend/src/rtb/orchestrator/__main__.py backend/src/rtb/storage/missions.py backend/tests/test_api_operator_workflow.py backend/tests/test_mcp_research_workflow.py backend/tests/test_orchestrator_driver.py backend/tests/test_unattended_mission.py backend/tests/test_unattended_mission_budgets.py
All checks passed!
```

Admission now centrally refuses any mission-bound campaign unless `mission_id` exactly equals its immutable campaign binding, before job creation, reservation, or launch. The direct CLI composition root repeats that pre-write refusal for admission bypasses. Missionless campaigns remain compatible. Reconciliation now recognizes a structurally joined pre-OOS native drive binding with NULL final-OOS effect as observation authority, while retaining the dispatched FINAL_OOS requirement when an effect is present. Running and terminal native jobs both preserve the dispatched `PIPELINE_ADMITTED` effect pending explicit evidence submission.

### Final-review professional producer budget seam correction

RED observed before implementation:

```text
PYTHONPATH='backend/src;backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_tester_exploratory.py
2 failed: execute_exploratory_backtest() got an unexpected keyword argument 'before_dispatch'.
```

GREEN / triangulation observed:

```text
PYTHONPATH='backend/src;backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_tester_exploratory.py backend/tests/test_professional_producers.py backend/tests/test_production_path_integration.py backend/tests/test_orchestrator_driver.py backend/tests/test_unattended_mission_budgets.py
263 passed, 3 deselected, 1 warning in 90.33s

PYTHONPATH='backend/src;backend' C:/Users/Administrator/Desktop/RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_exploratory_receipt.py backend/tests/test_tester_exploratory.py backend/tests/test_tester_attestation.py
17 passed in 1.19s
```

`MODEL1`, `MODEL4_REVALIDATION`, and `FINAL_OOS` now provide their existing stable reservation subjects as `before_dispatch` callbacks. The owned Model1 and Model4 tester seams invoke those callbacks only after their preflight succeeds and immediately before the tester runner; replay or exhaustion therefore reaches no tester seam. `TRANSIENT_RETRY` remains pre-retry authority. Production-path fakes invoke the same callback when simulating tester dispatch.

### Final shard stale-fixture correction

The rebind-routing fixture now uses a frozen dataclass with the replaceable verification-dependency fields (`tag`, `compile_fn`, `smoke_fn`, and `diagnostic_backtest_fn`) instead of a `SimpleNamespace`. The isolated profile-drift CLI test bypasses only the independently covered direct-CLI mission guard, retaining its assertion that profile drift refuses before pipeline dispatch. No production code changed.

```text
PYTHONPATH='backend/src;backend' ../RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_one_session_research_flow.py::test_real_server_rebind_resolves_b_for_verification_and_refuses_stale_a backend/tests/test_one_session_research_flow.py::test_real_server_rebind_routes_every_design_keyed_handler_through_b backend/tests/test_one_session_research_flow.py::test_real_server_rebind_serializes_dispatch_and_keeps_prior_attempts_cross_campaign backend/tests/test_orchestrator_cli.py::test_durable_profile_sha_refuses_drift_before_pipeline_dispatch
4 passed in 1.23s

PYTHONPATH='backend/src;backend' ../RTB-MT5/.venv/Scripts/python.exe -m pytest -q backend/tests/test_one_session_research_flow.py backend/tests/test_orchestrator_cli.py
31 passed in 2.86s

PYTHONPATH='backend/src;backend' ../RTB-MT5/.venv/Scripts/python.exe -m ruff check backend/tests/test_one_session_research_flow.py backend/tests/test_orchestrator_cli.py
All checks passed!
```

### Full-suite verification before T7 test-only closure

The configured non-operational backend suite was split only to stay inside the execution harness timeout. Together the four top-level shards and nested portfolio suite covered every then-current `backend/tests/test_*.py` and `backend/tests/portfolio/test_*.py` file. This run predates T7's additions to two test files and this task record; no production source changed afterward:

```text
A-F:       2619 passed, 4 deselected
G-M:        548 passed, 1 deselected
N-S:       3697 passed, 7 deselected
T-Z:       1111 passed, 2 deselected
Portfolio:  100 passed
Total:     8075 passed, 14 deselected
```

Final gates:

```text
backend/tests/test_local_migration_gates.py: 6 passed
ruff check .: All checks passed!
git diff --check: passed (line-ending warnings only)
final adversarial review: PASS, no severe candidate-caused findings
```

Post-suite focused evidence against the current production bytes closed the later review points:

- **102 passed** — current T3 public mission/replay/outcome scope, including T7.
- **28 passed** — current retry-attempt, microsecond timestamp/migration, and migration-gate scope.
- **7 passed** — current Model1/professional preflight → reservation → immediate-dispatch ordering.

These scopes overlap and MUST NOT be added to each other or to 8,075 as a unique test total. They qualify the exact current candidate where late tests changed; they do not claim a second full-suite run.

The default configuration excluded real-terminal/MT5 tests; no live MT5, broker, Model4, or OOS execution was performed. Frontend Vitest was not run because this isolated worktree has no installed frontend dependencies and dependency installation was prohibited.
