# 01-readiness implementation report

## Status

**new bounded candidate pending fresh Judgment Day** — this candidate retains the previously approved readiness work and adds two explicitly authorized informational findings: the predeclared presence flag is now `immutable_robustness_config_pin`, and the frontend validates the complete optional preview contract at the API boundary. The working tree already contained the partial readiness implementation plus untracked `%TEMP%jd_scope.diff` and `docs/improvement-handoff/`; the unrelated diff and all handoff source documents were preserved. No commit, push, production database, terminal/audit execution, download, OOS spend, minting, or order operation occurred.

## Inputs and discoveries

Read completely:

- `docs/improvement-handoff/README.md`
- `docs/improvement-handoff/proposal.md`
- `docs/improvement-handoff/design.md`
- `docs/improvement-handoff/prompts/01-readiness.md`
- `docs/improvement-handoff/reports/README.md`

The existing readiness route was already a read projection but separately repeated the real-tick coverage predicate. `admit_candidate_drive()` remains the dispatch authority and repeats all admission checks. The existing predicate was read-only but returned no coverage table on success, so the smallest additive change was to return its already-built table without changing failures.

The round-1 inspection confirmed that execution fidelity is available from the write-once `campaign_execution_fidelity_policies` row and the selected pipeline profile. Campaign-scoped unattended OOS authorization and the applicability/answers for creation-time unattended operator decisions are not persisted. The correction therefore projects those facts as `unknown` with reasons instead of inferring authorization.

## Changed files and behavior

- `backend/src/rtb/operator_jobs/readiness.py`: added pure, non-authoritative complexity, tick-coverage, and unattended-prerequisite preview helpers. Coverage distinguishes complete (`covered`), incomplete (`missing`), and unavailable/incompatible authority (`unknown`). The unattended projection distinguishes execution-fidelity readiness from unpersisted authorization/decision facts.
- `backend/src/rtb/real_tick_admission.py`: successful read-only coverage validation now returns the existing sanitized availability table; callers that ignore it retain their behavior.
- `backend/src/rtb/api/routes/workflow.py`: `GET /candidates/{candidate_id}/readiness` exposes the current preview: structural complexity against the immutable campaign limit, requested terminal/profile/symbol/period/evaluation windows, persisted policy facts, coverage, and truthful unattended prerequisites. `immutable_robustness_config_pin` precisely names presence of `CampaignRobustnessConfigRecord`; persistence and policy are unchanged. It validates persisted and selected-profile `funnel-v1` facts but does not call `admit_candidate_drive()`.
- `backend/tests/test_real_tick_admission.py`: covers coverage states, complexity below/equal/above boundaries, immutable database bytes across preview, no dispatch or launcher call, and a covered preview becoming stale before the later dispatch. It also covers unknown unpersisted unattended facts, missing versus ready execution fidelity, and the supported first-drive case where the selected profile declares `funnel-v1` before the campaign row is pinned. The dispatch remains refused before a job launch.
- `frontend/src/api/workflow.ts`: types and validates the complete optional preview contract. Exact status enums, nullable values, requested scope, every window and missing range, coverage minute counts, predeclared fields, and optional unattended/fidelity records are checked before the page receives them. A legacy response with no `preview` remains accepted; a malformed or version-skewed preview is rejected at the API boundary.
- `frontend/src/pages/CandidateDetailPage.tsx` and `.test.tsx`: display the preview, including unattended unknown reasons and execution-fidelity source statuses, and explicitly state that dispatch rechecks authoritative conditions. The UI uses the accurately named immutable robustness-config pin. The `JD2-A-001` correction distinguishes unknown requested scope from a known window set, lists every requested start/end-exclusive range, and renders the available covered/tradable-minute evidence for each returned coverage row.

No API response model, candidate dossier projection, campaign-usage, M1-capacity, admission, minting, terminal, or mutable readiness-state behavior was changed.

## Verification

CWD: repository root unless stated otherwise.

```text
./.venv/Scripts/python.exe -m pytest -q backend/tests/test_real_tick_admission.py
```

Initial result: **7 passed**. After the `JD-A-001` correction: **10 passed**. The correction's strict RED run was **2 failed, 7 deselected** because `predeclared.unattended` was absent; the same focused selection then passed **2 passed, 7 deselected**. The final GREEN includes complete/incomplete/legacy coverage, 49/50/51 complexity boundaries, no preview dispatch/launcher invocation, byte-for-byte unchanged temporary database, stale-before-dispatch refusal, unpersisted prerequisite unknowns, and execution-fidelity source states.

```text
./.venv/Scripts/python.exe -m pytest -q backend/tests/test_api_operator_workflow.py backend/tests/test_m1_capacity.py
```

Result: **54 passed**. One pre-existing Starlette TestClient deprecation warning was emitted.

A diagnostic combined invocation adding `backend/tests/test_real_tick_admission.py` selected 64 tests and produced **63 passed, 1 failed**: the legacy-coverage case's physical database-byte assertion observed an order-dependent SQLite file-layout/checkpoint change. That same three-case test passed in isolation, and the complete focused module passed. This correction did not broaden into the unrelated test-order/physical-file issue.

```text
cd frontend && npm test -- CandidateDetailPage.test.tsx
```

Result before NEW Judgment Day: **20 passed**. The focused `JD-A-001` UI assertion first produced **1 failed, 19 skipped** because the unattended section was absent, then produced **1 passed, 19 skipped** after rendering the projection.

For `JD2-A-001`, the backend RED selection produced **3 failed, 7 deselected** because requested scope had no known/unknown status. The frontend RED selection produced **2 failed, 19 skipped** because exact ranges and covered-minute evidence were absent and unknown scope still rendered as zero windows. After the bounded correction:

```text
./.venv/Scripts/python.exe -m pytest -q backend/tests/test_real_tick_admission.py backend/tests/test_api_operator_workflow.py backend/tests/test_m1_capacity.py
```

Result: **64 passed**, with one pre-existing Starlette TestClient deprecation warning.

```text
cd frontend && npm test -- CandidateDetailPage.test.tsx
```

Result: **21 passed**. The added assertions cover a known non-empty requested range, its returned covered/tradable-minute evidence, and an unavailable profile rendered as unknown scope rather than zero windows.

```text
./.venv/Scripts/python.exe -m ruff check backend/src/rtb/api/routes/workflow.py backend/src/rtb/operator_jobs/readiness.py backend/src/rtb/real_tick_admission.py backend/tests/test_real_tick_admission.py
```

Result: **passed** after removing one extra import-block blank line found by the first focused run.

```text
cd frontend && npm run lint
```

Result: exit 0, with four existing `no-unsafe-optional-chaining` warnings in `CandidateDetailPage.test.tsx` (now at lines 189, 190, 728, and 731); this correction did not change those expressions.

```text
cd frontend && npm exec tsc -- --noEmit
```

Result: exit 0.

An independent read-only verifier reran the combined focused backend suite (**61 passed**), Ruff, the focused frontend suite (**20 passed**), and TypeScript (**exit 0**). It also confirmed by source inspection that readiness does not dispatch or launch, while dispatch independently rechecks stale authority. Verification left the working tree unchanged.

`git diff --check` exited 0. Git emitted line-ending conversion warnings for the two edited frontend files; no whole-file line-ending normalization was performed. The full backend suite and frontend E2E suite were not run; focused regression, lint, and type evidence is the available proof for this bounded unit. The order-dependent combined diagnostic above remains non-green and is reported rather than hidden.

## New candidate verification

```text
cd frontend && npm test -- workflow.test.ts CandidateDetailPage.test.tsx
```

RED: before the complete guard, 9 malformed nested-preview cases were accepted (`9 failed, 6 passed`). GREEN: after the guard, **36 passed**. The tests cover malformed statuses, coverage minutes and missing ranges, requested scope/windows, predeclared pin type, unattended status, nullable fidelity name, and a valid legacy response without `preview`.

```text
./.venv/Scripts/python.exe -m pytest -q backend/tests/test_real_tick_admission.py
```

GREEN: **10 passed** with one pre-existing Starlette TestClient deprecation warning. The readiness response asserts the exact `immutable_robustness_config_pin` name and rejects the retired name.

This is a new nine-file candidate and requires a fresh Judgment Day before commit; it is not a correction of the closed prior Judgment Day.

## Invariants and limitations

- Preview is observational. It reads current evidence and does not create a job, invoke `admit_candidate_drive()`, launch a terminal, mint, download data, or write readiness state.
- The later dispatch still evaluates its own admission checks. The changed-condition test proves a covered preview does not authorize a drive after profile authority becomes stale.
- No-trade capabilities, OOS safeguards, immutable campaign pins, and existing M1 capacity checks remain unchanged.
- Preview does not promise terminal availability, active-job exclusivity, runtime authority, OOS authorization, or any other dispatch-time condition. Unpersisted unattended OOS authorization and required operator decisions are explicitly `unknown`; those remain runtime/operator facts rather than inferred readiness.
- Top-level `ready` remains the existing immediate-drive preview and is not an unattended-mode declaration. The nested unattended status is independently `unknown` while required authorization/decision facts are not persisted.

## Rollback boundary and next step

Rollback is limited to the seven source/test/UI files listed above and this report; remove only those owned changes with a non-destructive review/edit process. Do not touch `%TEMP%jd_scope.diff` or handoff source documents.

The authorized `JD2-A-001` fix is ready for controller-owned scoped re-judgment. This fix agent did not launch re-judgment. `JD2-A-002` and `JD2-A-003` remain informational and unmodified. Stop here. Run prompt 02 only if the user explicitly supplies it.
