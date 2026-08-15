```yaml
schema: gentle-ai.verify-result/v1
evidence_revision: sha256:84be743606ce1bc3492dbbb4f2b58c1d147181ba05f3af70861ba6b690bc2274
verdict: pass_with_warnings
blockers: 0
critical_findings: 0
requirements: 32/32
scenarios: 61/61
test_command: uv run --locked --all-extras python -m pytest -q ; uv run --locked --all-extras python -m pytest -q backend/tests/test_ci_migrations.py ; uv run --locked --all-extras python -m pytest -q backend/tests/test_permissions.py backend/tests/test_connection_proxy.py ; cd frontend && npm test ; npm run test:e2e ; independent statistics hand-check
test_exit_code: 0
test_output_hash: sha256:53efd73f7f43399e09bf9fa982b4653c330638056918dbc03a72eb6ca3a02697
build_command: uv lock --check ; uv run --locked --all-extras ruff check backend/src backend/tests ; uv run --locked --all-extras pyright --project pyproject.toml ; clean locked wheel build/install/import ; cd frontend && npm ci ; npm run lint ; npm run build ; npm audit --audit-level=high
build_exit_code: 0
build_output_hash: sha256:e21c13de9c7ab43f9e0f0f5eb1c5d502f132a4c1ddf6b8f70460d1a265cebbaa
```

## Verification Report

**Change**: `professional-fidelity-pipeline`  
**Target**: `25c696e511a9ae5b0dbca79ff2ca2bdcaf10d018`  
**Base**: `origin/main` at `917a93e437c61bef325757b8d12a87d3d50e8471`  
**Review authority**: new projection-contract lineage APPROVED (Engram #4272)  
**Version**: OpenSpec delta; SQLite schema 36  
**Mode**: Standard (`strict_tdd: false`)

### Completeness

| Metric | Value |
|---|---:|
| Tasks total | 19 |
| Tasks complete | 19 |
| Tasks incomplete | 0 |
| Requirements | 32/32 |
| Scenarios | 61/61 |

### Build and Test Execution

| Gate | Exit | Runtime evidence |
|---|---:|---|
| Python lock drift | 0 | 120 packages resolved; raw output `sha256:5c16b4af8f7a53eb4dd4d42d2cb8b330afd8dda723819af39373a82b3f08647a` |
| Full backend | 0 | 5709 passed, 9 policy-deselected, 1629 upstream warnings; `sha256:0ec5328180849019102d5c63bc9072ecf7cfbe7cdf073bd1db8e13678a1b352b` |
| Migration matrix/attestation | 0 | Empty, v30, and v32 to latest: 3 passed; integrity, migration attestation, and rowid audit verified; `sha256:74ad6d0664b6589b7a9df470a2dd5c783169db38f966e9e77d61928a164250bd` |
| No-trade structural/runtime boundary | 0 | 123 passed; `sha256:bd330e9ee9405ace3520deb993ccd648cb475faf26535d78207467a2137f20db` |
| Ruff | 0 | All checks passed; `sha256:a4443afdcfb6d7363adb285762515ccf7cf50473b1a05c20c1a50f6bed4d26b0` |
| Scoped Pyright | 0 | 0 errors, warnings, or informations; `sha256:c584b21ee012de391dc2799d5455db619d3fefbb192ab07ea4ba83fb0d704c14` |
| Clean package build/install/import | 0 | Wheel built, hash-locked runtime install into clean Python 3.14 venv, isolated `import rtb` passed; `sha256:2dc77300ee5b92473f1338d0a8ca7d688db9b14929139b9a460caa43b296b711` |
| Frontend install/audit | 0 | 127 packages installed; 0 vulnerabilities; `npm ci` `sha256:065343953760fe8e580fd78d8bf406f62e99002692c1c1f98b7dd732a9b6b5aa`; audit `sha256:4b02d4a3c23d969c46bd2041360f80bfcb1fe760d9db864009acdd710f9de601` |
| Frontend unit/component | 0 | 38 files, 379 passed; `sha256:0de529b0d129602ca221d18ebf7c5c91b5c01772042b039758b8b56ed96a4028` |
| Frontend lint | 0 | Oxlint passed; `sha256:5124e8631b8e9e44034b9eebb711b635045507a11c25ead22f8b61ae34043a4f` |
| Frontend typecheck/build | 0 | TypeScript and Vite passed; 58 modules; `sha256:7656cefdc72ba3a54dbac6357ba6e68d413972ba426ab4d1eb96887ee36726b4` |
| Browser E2E + axe assertions | 0 | 2 Chromium journeys passed; `sha256:59df2bd85c473c104be92f89b8f1c7ea738d10b9514ac44ad57e3574c3cb3d3f` |
| Independent calculated value | 0 | `statistics.mean/stdev` hand path and production `sharpe_ratio([1,2,3])` both returned exactly 2; `sha256:708cf6636a4f05826663f067d85879844cef4e01081f7df2c95d3f46a9706b2e` |

Coverage instrumentation is not configured; scenario compliance is established by passing runtime tests rather than a percentage claim.

### Canonical Verification Evidence Preimages

The following LF-terminated UTF-8 blocks are the exact canonical preimages for the envelope hashes.

**Test output preimage** (`sha256:53efd73f7f43399e09bf9fa982b4653c330638056918dbc03a72eb6ca3a02697`):

```text
target=25c696e511a9ae5b0dbca79ff2ca2bdcaf10d018
uv run --locked --all-extras python -m pytest -q | exit=0 | raw_sha256=0ec5328180849019102d5c63bc9072ecf7cfbe7cdf073bd1db8e13678a1b352b | 5709 passed, 9 deselected, 1629 warnings
uv run --locked --all-extras python -m pytest -q backend/tests/test_ci_migrations.py | exit=0 | raw_sha256=74ad6d0664b6589b7a9df470a2dd5c783169db38f966e9e77d61928a164250bd | 3 passed
uv run --locked --all-extras python -m pytest -q backend/tests/test_permissions.py backend/tests/test_connection_proxy.py | exit=0 | raw_sha256=bd330e9ee9405ace3520deb993ccd648cb475faf26535d78207467a2137f20db | 123 passed
cd frontend && npm test | exit=0 | raw_sha256=0de529b0d129602ca221d18ebf7c5c91b5c01772042b039758b8b56ed96a4028 | 38 files, 379 passed
cd frontend && npm run test:e2e | exit=0 | raw_sha256=59df2bd85c473c104be92f89b8f1c7ea738d10b9514ac44ad57e3574c3cb3d3f | 2 passed
uv run --locked --all-extras python -c <independent statistics hand-check> | exit=0 | raw_sha256=708cf6636a4f05826663f067d85879844cef4e01081f7df2c95d3f46a9706b2e | hand=2, production=2
```

**Build output preimage** (`sha256:e21c13de9c7ab43f9e0f0f5eb1c5d502f132a4c1ddf6b8f70460d1a265cebbaa`):

```text
target=25c696e511a9ae5b0dbca79ff2ca2bdcaf10d018
uv lock --check | exit=0 | raw_sha256=5c16b4af8f7a53eb4dd4d42d2cb8b330afd8dda723819af39373a82b3f08647a | resolved 120 packages
uv run --locked --all-extras ruff check backend/src backend/tests | exit=0 | raw_sha256=a4443afdcfb6d7363adb285762515ccf7cf50473b1a05c20c1a50f6bed4d26b0 | all checks passed
uv run --locked --all-extras pyright --project pyproject.toml | exit=0 | raw_sha256=c584b21ee012de391dc2799d5455db619d3fefbb192ab07ea4ba83fb0d704c14 | 0 errors, 0 warnings, 0 informations
uv build --wheel; locked hashed install into clean Python 3.14 venv; import rtb | exit=0 | raw_sha256=2dc77300ee5b92473f1338d0a8ca7d688db9b14929139b9a460caa43b296b711 | wheel built, 111 locked runtime packages installed, clean import passed
cd frontend && npm ci | exit=0 | raw_sha256=065343953760fe8e580fd78d8bf406f62e99002692c1c1f98b7dd732a9b6b5aa | 127 packages, 0 vulnerabilities
cd frontend && npm run lint | exit=0 | raw_sha256=5124e8631b8e9e44034b9eebb711b635045507a11c25ead22f8b61ae34043a4f | passed
cd frontend && npm run build | exit=0 | raw_sha256=7656cefdc72ba3a54dbac6357ba6e68d413972ba426ab4d1eb96887ee36726b4 | TypeScript and Vite passed, 58 modules
cd frontend && npm audit --audit-level=high | exit=0 | raw_sha256=4b02d4a3c23d969c46bd2041360f80bfcb1fe760d9db864009acdd710f9de601 | 0 vulnerabilities
```

The `evidence_revision` preimage is: target, base, authority `Engram#4272 APPROVED`, `requirements=32/32`, `scenarios=61/61`, and the two canonical hashes above, each as an LF-terminated `key=value` line.

### Spec Compliance Matrix

| Capability | Scenario | Passing runtime evidence | Result |
|---|---|---|---|
| approved-package-freezing | Required evidence is missing | `test_post_migration_unbound_campaign_cannot_gain_legacy_authority` | COMPLIANT |
| approved-package-freezing | Missing OOS evidence rejected | `test_missing_oos_evidence_rejected` | COMPLIANT |
| approved-package-freezing | Missing walk-forward evidence rejected | `test_missing_walk_forward_evidence_rejected` | COMPLIANT |
| approved-package-freezing | Missing sensitivity evidence rejected | `test_missing_sensitivity_evidence_rejected` | COMPLIANT |
| approved-package-freezing | Missing Monte Carlo evidence rejected | `test_missing_monte_carlo_evidence_rejected` | COMPLIANT |
| approved-package-freezing | Complete evidence passes | `test_evidence_complete_candidate_freezes_no_numeric_criterion` | COMPLIANT |
| approved-package-freezing | Manifest replay comparison | `test_stored_package_self_verifies_against_the_persisted_manifest` | COMPLIANT |
| authoring-guidance | Request assistance | `test_authoring_guidance_projects_persisted_request_readiness` | COMPLIANT |
| authoring-guidance | Recipe assistance | `test_authoring_guidance_projects_persisted_request_readiness` | COMPLIANT |
| authoring-guidance | Missing prerequisite | `test_api_refuses_key_subject_conflict_and_invalid_advance` | COMPLIANT |
| autonomous-research-loop | Automatic request completes safely | `test_injected_backend_interpreter_drives_automatic_and_staged_without_fake_job_ids` | COMPLIANT |
| autonomous-research-loop | Fresh design completes safely | `test_autonomous_request_resume_does_not_repeat_interpretation` | COMPLIANT |
| autonomous-research-loop | Staged request pauses | `test_autonomous_resume_refuses_changed_subject_and_uses_persisted_mode` | COMPLIANT |
| autonomous-research-loop | Boundary failure stops progression | `test_audit_readonly_target_is_refused_before_persistence` | COMPLIANT |
| autonomous-research-loop | Resume staged request | `test_staged_resume_commits_only_next_checkpoint_and_never_reinterprets` | COMPLIANT |
| backtest-single-run | Effective configuration matches | `test_attested_backtest_samples_effective_configuration_after_tester` | COMPLIANT |
| backtest-single-run | MT5 substitutes an execution setting | `test_attested_backtest_refuses_post_run_effective_drift` | COMPLIANT |
| campaign-tick-data-pinning | Dataset remains stable | `test_receipt_attests_representative_contract_cost_session_and_timezone_drift` | COMPLIANT |
| campaign-tick-data-pinning | Cache changes during execution | `test_receipt_fails_closed_for_mutated_ticks_and_effective_model_mismatch` | COMPLIANT |
| candidate-evaluation-dossier | Approval blocked by fidelity | `test_oos_promotion_distinguishes_economic_failure_from_inconclusive` and `EvaluationDossier.test.tsx` | COMPLIANT |
| candidate-evaluation-dossier | Legacy candidate | `test_legacy_campaign_projects_without_fabricating_profile_authority` and `EvaluationDossier.test.tsx` | COMPLIANT |
| candidate-evaluation-dossier | Forward chain review | `test_select_freeze_forward_stitches_only_validation_metrics` and dossier API tests | COMPLIANT |
| causal-strategy-validation | Future value influences a signal | `test_future_value_read_is_typed_rejection_with_timestamp` | COMPLIANT |
| causal-strategy-validation | Evidence cannot be established | `test_absent_warmup_metadata_is_inconclusive` and `test_empty_observation_evidence_is_inconclusive` | COMPLIANT |
| causal-strategy-validation | Selection requests future metrics | `test_future_informed_plan_is_refused_before_selection` | COMPLIANT |
| engineering-quality-gates | Ordinary pull request | `test_windows_ci_runs_every_declared_gate_and_isolates_real_mt5` plus executed deterministic gates | COMPLIANT |
| engineering-quality-gates | Lock drift | `test_python_lock_and_scoped_type_gate_are_explicit` plus `uv lock --check` | COMPLIANT |
| engineering-quality-gates | Typed scope regression | executed scoped Pyright and `test_python_lock_and_scoped_type_gate_are_explicit` | COMPLIANT |
| experiment-tracking | Multi-trial optimization | `test_trial_repository_is_append_only_and_search_validation_rejects_bad_rows` and full tracking suite | COMPLIANT |
| experiment-tracking | Stage refusal | `test_drive_candidate_emits_typed_refusal_without_raw_failure` | COMPLIANT |
| frontend-api-client | Contract parity | `researchRequests.test.ts` production action/no-job projection test | COMPLIANT |
| frontend-api-client | Invalid attribution | `CandidateDetailPage.test.tsx` stale-candidate rejection tests | COMPLIANT |
| frontend-api-client | Invalid lifecycle value | `researchRequests.test.ts` unsupported lifecycle test | COMPLIANT |
| frontend-api-client | Retry after transport loss | `ResearchRequestsPage.test.tsx` stable retry-key test | COMPLIANT |
| frontend-shell | Edited candidate differs from route | `AuditRunPage.test.tsx` exact submitted attribution and Playwright audit journey | COMPLIANT |
| frontend-shell | Duplicate click | `AuditRunPage.test.tsx` one-active-request test | COMPLIANT |
| frontend-shell | BLOCKED verdict displays as a result | `AuditRunPage.test.tsx` BLOCKED-result test | COMPLIANT |
| frontend-shell | Server-side errors surface distinctly | `AuditRunPage.test.tsx` typed 4xx/5xx tests | COMPLIANT |
| frontend-shell | Keyboard workflow | `App.test.tsx` landmarks and Playwright keyboard/axe journey | COMPLIANT |
| natural-language-research-request | Complete instruction | `test_instruction_hash_uses_exact_original_bytes` and staged API journey | COMPLIANT |
| natural-language-research-request | Material ambiguity | `test_material_ambiguity_pauses_without_authoring` | COMPLIANT |
| natural-language-research-request | Equivalent injected provider | `test_provider_metadata_does_not_change_canonical_request_behavior` | COMPLIANT |
| oos-write-once-lock | Marginal positive profit | `test_oos_promotion_distinguishes_economic_failure_from_inconclusive` | COMPLIANT |
| oos-write-once-lock | Metric cannot be computed | `test_oos_promotion_distinguishes_economic_failure_from_inconclusive` | COMPLIANT |
| oos-write-once-lock | Failed causal preflight | `test_oos_preflight_fails_before_dispatch_without_causal_pass` | COMPLIANT |
| optimization-gate | Complete search evidence | `test_trial_repository_is_append_only_and_search_validation_rejects_bad_rows` | COMPLIANT |
| optimization-gate | Trial evidence is incomplete | `test_trial_repository_is_append_only_and_search_validation_rejects_bad_rows` | COMPLIANT |
| pipeline-drive-jobs | Duplicate submission | `test_duplicate_admission_is_idempotent_and_key_subject_conflict_is_refused` | COMPLIANT |
| pipeline-drive-jobs | Reused key changes candidate | `test_drive_idempotency_survives_completion_and_refuses_subject_change` | COMPLIANT |
| pipeline-drive-jobs | UI route changes | `test_operator_job_event_uses_persisted_attribution_without_process_details` and CandidateDetail route-binding tests | COMPLIANT |
| tester-execution-profile | Reuse unchanged profile | `test_campaign_creation_binds_profile_atomically_and_reuses_identity` | COMPLIANT |
| tester-execution-profile | Execution assumptions drift | `test_bound_profile_drift_is_refused_without_mutation` | COMPLIANT |
| tester-execution-profile | Fast exploratory model | `test_decisive_model_one_is_inconclusive` | COMPLIANT |
| walk-forward-robustness | Anchored forward chain | `test_anchored_windows_expand_train_and_advance_forward_only` | COMPLIANT |
| walk-forward-robustness | Future-informed selection | `test_future_informed_selection_refused_before_forward_evaluation` | COMPLIANT |
| walk-forward-robustness | Legacy passing row | `test_legacy_fold_result_is_explicit_temporal_stability` and causal legacy gate test | COMPLIANT |
| web-api | Evidence reads remain mutation-free | `test_returns_stored_campaigns_unmodified` and API projection suite | COMPLIANT |
| web-api | Operator-job read reconciles lifecycle evidence | operator workflow reconcile-on-read tests in full backend suite | COMPLIANT |
| web-api | Mutation boundary | `test_no_route_maps_to_a_mutation_verb`, `test_no_route_exposes_an_edit_or_removal_verb`, and 123-test no-trade gate | COMPLIANT |
| web-api | Staged advance | `test_staged_api_journey_is_attributed_and_idempotent` | COMPLIANT |
| web-api | Invalid stage advance | `test_api_refuses_key_subject_conflict_and_invalid_advance` | COMPLIANT |

**Compliance summary**: 61/61 scenarios compliant.

### Correctness and Design Coherence

| Decision | Status | Verification |
|---|---|---|
| Immutable Model 4 profile and boundary attestation | Followed | Frozen canonical profiles, campaign binding, post-run effective probe, and dataset drift tests pass. |
| Additive legacy-safe schema | Followed | Migrations 33-36 are additive; empty/v30/v32 matrix reaches attested latest without fabricated authority. |
| Complete trials/manifests and fail-closed approval | Followed | Append-only trial evidence, search-cost recomputation, professional policy, freeze guards, and manifest replay pass. |
| Causal and true forward-only validation | Followed | Causality refusal/inconclusive distinction and rolling/anchored select-freeze-forward tests pass. |
| Provider-neutral natural-language boundary | Followed | Dependencies are injected; original instruction/hash, normalized artifacts, assumptions, ambiguities, and checkpoints are persisted. |
| Attributed/idempotent operations and accessible UI | Followed | API/job identity, nullable job versus action identity, duplicate suppression, keyboard, axe, and exact audit attribution pass. |
| Locked Windows quality gates and safe telemetry | Followed | uv lock, CI structure, scoped Pyright, clean package install, secret-safe fail-open events, and frontend gates pass. |
| Structural no-trade invariant | Preserved | Dedicated 123-test permission/proxy gate and the complete backend regression suite pass; no live MT5 or capital boundary was accessed. |

Proposal, specs, design, tasks, source, cumulative apply-progress Engram #4253, and approved correction authority #4272 are coherent at the immutable target. No unchecked task, untested scenario, design-breaking deviation, or critical contradiction was found.

### Issues Found

**CRITICAL**: None.  
**WARNING**:
1. Nine `mt5live`/`real_terminal` tests were intentionally deselected by the default project configuration. The CI definition keeps them isolated behind the explicit protected demo-runner dispatch, as required; this verification did not access real MT5.
2. Backend execution reported 1629 dependency deprecation warnings: one FastAPI/Starlette `httpx` compatibility warning and MLflow `codecs.open` warnings. They are upstream and did not alter results.

**SUGGESTION**: Track upstream dependency migrations separately; do not suppress the warnings or weaken the deterministic gates.

### Verdict

**PASS WITH WARNINGS** - all 19 tasks, 32 requirements, and 61 scenarios have current passing runtime evidence on the exact approved target. Full backend/frontend regression, migrations, lock drift, lint, scoped typing, clean package import, browser accessibility journey, independent metric calculation, and the no-trade boundary are green. The only warnings are policy-expected real-terminal deselection and upstream deprecations.
