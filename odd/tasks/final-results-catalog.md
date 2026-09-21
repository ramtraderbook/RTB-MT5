# Final Results Visual Report

## Objective

Deliver the user-approved visual final-results report as a real read-only HTML application at `/reports/final-results.html`, served by the normal RTB API on port 8010 without Vite, a second server, manual regeneration, or a dependency on the external design-preview folder.

## Problem

The existing `/final-results` JSON catalogue and React views expose truthful final-evaluation data, but they do not deliver the approved report-oriented hierarchy, phase-aware balance inspection, strategy explanation, or standalone report-origin experience. The generated reports index and the JSON endpoints are separate contracts and must remain compatible.

## Why

Operators need to identify completed evaluations by asset and verdict, inspect real OOS and selected Model4 IS evidence without confusing independent executions, understand the strategy and evaluation path, and follow provenance without opening multiple technical reports.

## Approved reference

`C:/Users/Administrator/AppData/Local/RTB-MT5/design-previews/final-results-20260920-v2/index.html`

The reference controls visual hierarchy and interaction only. All fixture values, dates, strategy descriptions, verdict reasons, and curves are illustrative and must never become production evidence.

## Scope

- Serve exact HTML at `/reports/final-results.html` from the configured API database and report origin.
- Preserve `/reports/index.html`, `/final-results`, and `/final-results/{candidate_id}` contracts.
- Extend the evidence read model only through candidate/campaign/stage-bound persisted evidence.
- Add Spanish professional catalogue and dossier presentation with real filters, pagination, direct links, and back-navigation state.
- Present final OOS, selected Model4 IS, and an honest comparison of independent IS/OOS executions when evidence exists.
- Present strategy design/source provenance, effective execution context, stage journey, documents, and limitations without fabricated data.
- Package definitive assets under `frontend/report/` through the existing wheel mechanism.
- Add visible navigation from the reports surface.
- Activate only through the approved API-only restart after all operational gates pass.

## Constraints

- Preserve all unrelated dirty work; no reset, stash, cleanup, commit, push, or remote publication.
- Do not run campaigns, backtests, gates, producers, exports, MT5, migrations, or historical viewer recovery.
- Do not restart Vite, MT5, the historical viewer, or other sessions.
- Keep `rtb.api` free of transitive `rtb.reporting` and `rtb.tester` imports.
- New GET paths are SELECT-only and must not regenerate reports or create/migrate databases.
- Include only complete approved or final economic rejected evaluations under the persisted campaign modality.
- Keep recorded verdict, journey completion, evidence integrity, and optional artifact/chart availability separate.
- Use persisted stage/backtest/attempt identities; never substitute `candidate.params_json`, latest workspace source, sibling OOS, or unrelated campaign evidence.
- Reuse canonical persisted metrics; JavaScript must not calculate financial metrics, gates, or approval rules.
- Balance curves are realized balance unless independently authenticated equity samples exist.
- Independent IS/OOS runs keep their own capital, dates, drawdown, and discontinuity; no synthetic continuous account or global ratio.
- Missing evidence is unavailable, not zero.
- Visible UI is professional Spanish; code, identifiers, comments, tests, and technical documentation remain English unless extending an established Spanish operator document.
- Do not overwrite `frontend/dist`; browser tests use isolated output and owned processes.

## Test mode

No repository/session setting enables strict TDD. Use ordinary behavior-first checks with focused tests added alongside each implementation slice. Required runner: `./.venv/Scripts/python.exe -m pytest` for backend and the existing frontend test runner for report assets.

## Tasks

- [x] **FR-01 — Build the truthful final-evaluation JSON foundation.** Implement complete-evaluation eligibility, exact OOS provenance, filters, counters, pagination, detail projection, and existing React consumers.
- [x] **FR-02 — Validate and publish the existing React catalogue foundation.** Verify backend/frontend suites, publish the approved React build, safely migrate `research.db` to schema 85, restart only the API, and validate four real evaluations.
- [x] **FR-03 — Add the API-safe visual-report data contract.** Project candidate-bound catalogue mini-series and phase-aware dossier evidence (selected Model4 IS, final OOS, independent combined context, strategy design/source provenance, stage parameters/windows/capital, reports, and explicit unavailable states) without changing existing JSON DTOs or importing reporting/tester into API.
- [x] **FR-04 — Serve and package the standalone report.** Add an exact `/reports/final-results.html` HTML route before the generic report route, an API-safe asset/template boundary, packaged source/wheel assets, CSP/path confinement, and reports-index navigation while preserving `/reports/index.html`.
- [x] **FR-05 — Implement the approved catalogue and dossier presentation.** Reproduce the approved hierarchy with Spanish UI, URL-backed filters/pagination, real grouped cards and mini-curves, approved/rejected dossiers, phase selector, independent combined view, strategy/evaluation sections, disclosures, and no duplicated full metric components.
- [x] **FR-06 — Implement accessible chart inspection and resilient states.** Add nearest-record tooltips, synchronized balance/drawdown markers, pointer/touch/keyboard/Escape support, range guards, responsive/mobile/200% reflow, focus visibility, and truthful empty/no-match/error/unavailable states.
- [x] **FR-07 — Prove evidence, architecture, packaging, and regressions.** Run focused backend/read-only/security/import-boundary tests, report-asset tests, existing JSON/React regressions, temporary packaging/build checks, isolated browser tests, visual screenshot comparison against the approved reference, and read-only evidence spot checks for one approved and one rejected evaluation.
- [x] **FR-08 — Activate through the guarded API-only path.** Recheck exact process/configuration, no campaigns/jobs/writers, schema compatibility with no pending migrations, and unchanged DB/registry; then run only `./.venv/Scripts/python.exe scripts/dev.py --only api` and validate the real URL, filters, approved/rejected dossiers, curves, metrics, logs, and service isolation.
- [x] **FR-09 — Close documentation and continuity.** Update operator documentation, this tracker, Engram decisions/evidence, changed-file summary, limitations, screenshots, and final operational status without claiming unavailable evidence.

## Acceptance criteria

- `http://127.0.0.1:8010/reports/final-results.html` returns HTML and works without Vite.
- Catalogue counts and groups cover the full filtered result set; pagination never truncates truth.
- Direct detail links, reload, filters, and back-navigation work.
- Approved and rejected results retain their recorded verdict and exact candidate/campaign/OOS binding.
- OOS, selected Model4 IS, and independent combined views change metrics, dates, context, capital, balance, and drawdown coherently.
- No chart joins independent capital resets or labels realized balance as floating equity.
- Strategy explanations and parameters come from persisted selected design/source/execution evidence or state their absence.
- Existing JSON routes, reports index/history, isolated viewer contracts, and relevant tests remain compatible.
- Assets resolve in checkout and packaged layouts without API imports of reporting/tester.
- Mobile, effective 200% zoom, keyboard, pointer, touch, focus, CSP, escaping, and path safety checks pass.
- Required screenshots use real or controlled test evidence and visually match the approved hierarchy.
- Operational activation either completes through the exact guarded API-only path or reports one concrete blocker without touching services.

## Progress and verification evidence

### Completed foundation

- Backend foundation: 8,334 tests passed previously; Ruff passed.
- Frontend foundation: 632 tests passed; lint passed with previously recorded warnings.
- Existing `/final-results` API and Vite proxy expose four real evaluations: two approved and two rejected.
- `research.db` was natively migrated from schema 75 to 85 with integrity `ok`, attestation `verified`, rowids `clean`, and preserved pre-existing table hashes.
- Existing published `frontend/dist` hashes were preserved after operational validation.

### Current implementation

- Approved v2 reference, memories #8830/#8837/#8841, current dirty state, route/asset/read-model boundaries, and evidence limitations inspected.
- No live overlap was established: advertised peer sessions rejected direct messages and writers ran sequentially in the shared worktree.
- Broad read-only mapping completed through `gentle-ai-explore`.
- FR-03 through FR-09 are complete. Live real-data defects in rejected/unavailable-state rendering, catalogue metric fallback, and completion-date mapping were corrected and independently reverified.
- Focused backend verification: 195 passed; Ruff passed.
- Executable report-asset verification: 7 Node tests passed, including 6 jsdom behavior tests.
- Final-OOS presentation requires exact persisted binding/receipt/Model4 evidence. Selected Model4 IS metadata is authenticated, while its curve remains explicitly limited because the schema has no attempt-to-backtest foreign key.
- Standalone HTML and closed same-origin module assets are protected by route ordering, explicit allowlists, CSP, TestClient coverage, source/package fallback, and fresh-process API import checks.
- FR-07 broad backend verification passed 8,344 tests with 14 gated tests deselected; Ruff passed; wheel packaging/fallback passed; frontend passed 639 tests with only four pre-existing lint warnings. Final owned-browser verification passed 56/56 checks, Axe reported zero violations across catalogue/approved/rejected/mobile, no overflow or unexpected events remained, and the seven required screenshots materially matched approved v2.
- Final isolated visual evidence: `C:/Users/Administrator/AppData/Local/RTB-MT5/final-results-verification/20260920T193049Z/`.
- Definitive FR-08 live verification passed 44/44 browser checks with four real evaluations, recorded OOS metrics and localized completion dates on every card, exact approved OOS curve correspondence, truthful unavailable rejected/IS states, zero Axe violations or console errors, unchanged 16-table source digests, schema 85, zero active jobs, and Vite isolation. Evidence: `C:/Users/Administrator/AppData/Local/RTB-MT5/final-results-published/20260920T202347Z/`.

## Review workload

This is a large multi-area feature. Keep one implementation writer in the shared worktree and split work conceptually into evidence contract, standalone route/assets, interactive UI, verification, and guarded activation. The approximately 400 changed-line heuristic is advisory only; do not omit tests, accessibility, or evidence guards to reduce line count. No commits unless explicitly requested.

## Next step

No implementation step remains. The standalone report is available at `http://127.0.0.1:8010/reports/final-results.html`; future changes require a new bounded work unit.
