# Historical report identity admission and truthful metric availability

## Objective and authorization

Implement the user's selected **C with A fallback**: producer-bound, independently checkable local archive identity may isolate a provably different report; unverifiable identity remains fail-closed. Repair independently reproduced declared-cost projection and missing-versus-invalid metric reasons. Do not turn historical byte identity into execution authentication.

User explicitly authorized verified fixes through the existing Pi ODD session, then selected this policy. Both earlier Judgment Day outcomes remain ESCALATED on their respective frozen candidates; this work is ordinary authorized ODD, not retroactive review corroboration.

## Scope and constraints

- Existing publisher: `ReportWriter.emit_backtest`; existing reader: `historical_report`.
- New versioned, bounded identity sidecar binds the exact report path/bytes/length and producer identity. Reuse existing evidence; optional execution/role/attempt/window fields remain unknown when not explicitly supported.
- Unkeyed local binding is not a signature and cannot resist an actor rewriting both report and metadata. Do not claim execution authentication.
- Missing sidecars keep existing legacy admission behavior: valid embedded identity remains usable; an unreadable/identity-unknown sibling still prevents admission. Invalid or stale metadata must never authorize skipping.
- An independently byte-verified different-identity binding can exclude a sibling with unreadable embedded data. If embedded identity is readable and contradicts metadata, refuse rather than prioritize either.
- Exact-target binding still requires existing payload/window/curve validation; duplicate/conflicting targets remain unavailable.
- Publish future metadata only through the normal producer seam. No legacy backfill, operational database access/migration, MT5/backtests, OOS consumption, campaigns, server launch, remote work or installation. GET/render paths remain read-only and process-free.
- Preserve all existing dirty work. No broad staging, resets, checkout, cleanup, baseline commits or publication.
- English technical artifacts; preserve neutral Spanish UI copy if touched.
- RDD is clone-local **off**; no automatic enablement or native review lifecycle.

## Design

A stdlib-only shared leaf provides a narrow sidecar schema and strict validation. The publisher writes new report bytes safely, then atomically publishes the sidecar last. Incomplete publication stays conservative; filename collisions do not overwrite existing reports. Separate the existing metrics sidecar from identity metadata.

Binding checks include exact version, allowed scalar/key shapes, identity, relative path, SHA-256, byte length, bounded reads, duplicate keys and confined paths. Reject symlink/reparse evidence where detected; do not claim protection against hostile concurrent filesystem replacement without OS-level proof. Missing/unknown currency, clock, costs and execution context stay unknown.

Declared costs retain original versus hypothetical adjusted bases, units and populations. Projection does not recompute economics or charge costs twice. Remove the inert empty-iterator condition without inventing mandatory historical fields.

## Task checklist and routing

All tasks use **delegated direct to the existing Pi**: new logic across producer/reader/tests, dependency mapping and test execution exceed the inline evidence/writer thresholds.

- [ ] **T1 — Bind future report publication.** Add shared bounded metadata schema, producer publication and fault/collision tests. Prove exact emitted bytes and absent optional identity states; do not invent run/attempt.
- [ ] **T2 — Admit historical evidence under C+A.** Integrate read-only validation and conservative fallback, artifact/API tests and operator documentation. Prove both positive isolated-foreign and negative unknown/stale/duplicate/contradictory cases.
- [ ] **T3 — Project truthful metrics.** Expose documented typed cost fields, distinguish missing from invalid values, and remove dead empty-any code with regression tests.
- [ ] **T4 — Independently verify and record delivery boundaries.** Parent risk assessment, separate verifier if high/unassessable, parent spotcheck, preserved baseline and exact own-delta review.

Task completion requires observed checks and a safe work-unit commit. Implementation and verification may be recorded as complete while commit/closure remains explicitly pending; do not check an item off prematurely.

## Exact allowed edit surfaces

- `backend/src/rtb/report_archive_binding.py` (new leaf)
- `backend/src/rtb/reporting/sink.py`
- `backend/src/rtb/storage/final_results_artifacts.py`
- `backend/tests/test_reporting.py`
- `backend/tests/test_report_archive_binding.py` (new isolated leaf tests if useful)
- `backend/tests/test_final_results_artifacts.py`
- `backend/tests/test_api_final_results_report.py`
- `frontend/report/final-results/page.test.mjs` (only consumer regression; no UI redesign)
- `docs/BACKTESTING.md`
- `odd/tasks/historical-report-identity-admission.md`
- `.rtb-oos-visual-check/judgment-day-02/authorized-fixes/` (new bounded baseline/delta/test evidence only)

No previously untracked source file is authorized for replacement beyond the explicit new-file entries. Any required additional surface must return to the coordinator before writing.

## Acceptance and checks

Use existing `.venv/Scripts/python.exe`, `PYTHONDONTWRITEBYTECODE=1`, temporary test databases/report roots, and no operational publication destination. Test-first: observe deterministic RED before each changed behavior, then GREEN and refactor without changing prior evidence.

Required focused/broader commands, with exact node selection recorded when using RED:
- `.venv/Scripts/python.exe -B -m pytest -q -p no:cacheprovider backend/tests/test_reporting.py backend/tests/test_report_archive_binding.py backend/tests/test_final_results_artifacts.py backend/tests/test_api_final_results_report.py backend/tests/test_final_results_sources.py backend/tests/test_api_candidate_role_snapshots.py backend/tests/test_api_final_results.py`
- `.venv/Scripts/python.exe -m ruff check backend/src/rtb/report_archive_binding.py backend/src/rtb/reporting/sink.py backend/src/rtb/storage/final_results_artifacts.py backend/tests/test_reporting.py backend/tests/test_report_archive_binding.py backend/tests/test_final_results_artifacts.py backend/tests/test_api_final_results_report.py`
- Frontend: the real consumer uses Vitest, not `node --test`. Use only the isolated configuration and command recorded in `authorized-fixes/independent-verification/REPORT.md`; the standard proof-producing gate remains a separate unverified check.
- `git diff --check -- <exact scoped paths>`

Omit the optional new test filename if not created and record that fact. Exclude known process-launching fixture tests unless separately authorized: `test_candidate_dossier_projects_signed_attempt_causality_without_tester_runtime` and `test_professional_dossier_projects_an_authenticated_persisted_true_wfo_fail`. Count exclusions honestly. Retained-extension proof-publication test may skip without a configured destination; never create production proof output to force a pass. The prior frozen atlas asset failure is not an established live-base failure; report any current failure honestly.

Runtime harness: normal report emission to a test temp root -> historical reader -> API projection from a temp DB. Negative controls cover binding corruption/staleness, conflicting identity, duplicate targets, missing metadata, oversized values/files and confinement. Report platform-specific reparse coverage limitations.

## Delivery strategy and baseline

- Forecast from Pi design: **260–440 authored additions+deletions**, excluding generated evidence. This is an estimate, not a cap: do not minify, omit tests or split artificially.
- Strategy: **ask-on-risk**. Chain choice is pending because the forecast can exceed 400; ask before any commit. No push/PR/merge is authorized.
- Existing branch: `fix/final-results-curve-metrics`; index was empty at entry.
- Shared reader, tests and docs already contain uncommitted prerequisite work. A standalone cost delta cannot currently stand against HEAD. Preserve before-write hashes and scoped baseline copies/diff; do not stage another owner's baseline to manufacture a complete commit.
- Safe commit ownership/chain decision is a delivery blocker, not permission to discard existing work. Source implementation and isolated tests are authorized; commits stay pending until coordinated.
- Latest Pi corrected delta against the prewriter baseline: 636 additions + 43 deletions, before this final coordinator-only progress update. Initial tracker creation is outside that writer-baseline count. Work-unit commit IDs: none.
- Review: RDD disabled/unmanaged. Independent verification still required after risk assessment; no fabricated PASS or Judgment Day approval.

## Implementation progress (pending delivery)

- T1: New `report_archive_binding` leaf and producer sidecar; actual HTML bytes are
  published atomically without overwrite before the metadata completion marker.
  Producer fields come from `RunIdentity`, checked against rendered identity.
  Scoped publisher tests passed (7); local binding strictness tests passed.
- T2: The initial "readable contradictions refuse" claim was incomplete: independent
  verification reproduced an original Windows symlink admitted after path resolution,
  and a readable contradictory identity skipped when an unrelated number was nonfinite.
  The bounded correction now checks original report/directory components before
  resolution and compares the readable foreign identity without applying economic
  numeric validation to the unrelated data. Genuinely unreadable byte-bound foreign
  reports can still be excluded; malformed target and legacy unknowns remain refused.
- T3: Declared-cost fields and missing-versus-invalid reasons were tested, but the
  prior claim that the inert `any(... for key in ())` block was removed was false.
  The bounded correction removes that exact block without making historical fields
  mandatory. No economic recomputation was added.
- Prior backend result was 300 passed, 1 skipped. Correction regressions observed
  RED (2 failed, 1 passed), then GREEN (5 passed); current combined backend is
  **303 passed, 1 skipped**, with Ruff and scoped `git diff --check` passing.
  All correction test output and temporary databases are under `authorized-fixes/correction/`.
- `node --test` cannot initialize the Vitest collector. An independent verifier ran
  an **isolated** frontend unit configuration: 64 passed, 3 skipped; that is not a
  full standard frontend gate PASS. The original Vitest global setup actually ran
  nested Python/pytest and mutated test proof artifacts outside `authorized-fixes/`,
  not merely attempted a producer. Independent forensics support test-created
  temporary DB/reports and do not establish production DB/MT5 operations; absent
  preincident snapshots prevent a categorical no-production claim. Incident outputs
  remain untouched and the standard frontend gate remains **unverified**.
- Original baseline and own-delta files remain immutable. Fresh correction-only and
  original-baseline-to-corrected delta evidence lives in `authorized-fixes/correction/`.
  No staging, commit, branch change, RDD lifecycle or deliberate operational run.
  Authored work exceeds 400 lines; dirty-baseline ownership and safe-delivery review
  slices are unresolved. T1–T3 remain unchecked pending a safe work-unit commit
  decision, despite the completed scoped functional verification below.

## Final independent verification

- Independent corrected-delta checks passed: both original defect probes now refuse;
  the valid byte-bound foreign control remains admitted; the dead block is absent.
- Five focused regressions passed, including actual Windows file/directory symlinks.
  Combined backend: **303 passed, 1 skipped, 1 warning**, with zero selected cases
  deselected by the forbidden-process filter. Ruff and scoped diff checks passed.
- Corrected source hashes and original baseline/delta evidence were unchanged during
  verification. Only this tracker is updated afterward to record the final result.
- Parent reran the correction's scoped Ruff command: **all checks passed**.
- Evidence: `authorized-fixes/independent-verification/final/REPORT.md` beneath the
  review-2 artifact directory. Frontend isolated **64 passed, 3 skipped** remains
  qualified evidence; the standard frontend gate remains unverified.
- RDD remains disabled/unmanaged. Risk assessment was high/unassessable because
  unrelated untracked enumeration exceeded its 8 MiB limit; independent checking
  was used rather than lowering the tier or enabling review.
- Pi is retained and both writer dispatches are settled/acknowledged. No source
  changes, staging, commits or publication followed the final verification.

## Recovery, progress and next step

Locator: `odd/tasks/historical-report-identity-admission.md`.
Engram mirror: `odd/historical-report-identity-admission/tasks`, project `rtb-mt5`.
Read back file and full mirror before source work. Refresh both after observed progress; preserve pending mirrors if transport fails.

Evidence:
- Reconciliation: `.rtb-oos-visual-check/judgment-day-02/reconciliation-temp/HANDOFF.md`.
- Design dispatch: `task_557268a383a7 / ctx_d9cee9bde7b7`, read-only succeeded, no source changes.
- Parent inspected publisher seam and confirmed existing non-atomic fresh report write and separate metrics sidecar.
- User policy selection: C, maintaining A when identity cannot be verified.

Next: Obtain the safe local commit-chain and prerequisite-baseline ownership decision
before work-unit closure. No publish/PR/merge is authorized. Full standard frontend
gate remains unverified; no Judgment Day or RDD approval is inferred.
