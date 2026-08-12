# Tasks: Complete UI Interpretability

## Review Workload Forecast

| Field | Value |
|---|---|
| Changed lines | 1,400-2,000 |
| Budget risk | High |
| Chained PRs | Yes |
| Split | PR 1 -> PR 2 -> PR 3 -> PR 4 -> PR 5 |
| Delivery | auto-chain |
| Chain | stacked-to-main |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|---|---|---|---|---|---|
| 1 | Histories and projections | PR 1 | `.venv/Scripts/python -m pytest -q backend/tests/test_storage_campaigns.py backend/tests/test_api_projections.py` | TestClient fixtures | Storage reads and assembler |
| 2 | Additive dossier/comparison API | PR 2 | `.venv/Scripts/python -m pytest -q backend/tests/test_api_read.py` | Uvicorn + dossier/design/comparison GET smoke | New routes only |
| 3 | Typed client and fallback | PR 3 | `cd frontend && npm test -- src/api` | Mocked 200/404/malformed responses | API client files |
| 4 | Candidate/design dossier | PR 4 | `cd frontend && npm test -- CandidateDetailPage DesignDetailPage EvaluationDossier` | Vite campaign -> dossier -> report | Dossier views/routes |
| 5 | Campaign comparison | PR 5 | `cd frontend && npm test -- CampaignDetailPage CampaignComparison App` | Vite mixed-campaign smoke | Comparison view |

## Phase 1: Read Model Foundation (PR 1)

- [x] 1.1 RED: Test deterministic complete transition/design/optimization histories and SELECT-only behavior.
- [x] 1.2 Add reads in `backend/src/rtb/storage/{campaigns,strategy_designs}.py`.
- [x] 1.3 RED: Add `backend/tests/test_api_projections.py` cases for rejected optimization, legacy unknowns, and fixed truthful statuses.
- [x] 1.4 Add projection contracts and pure assembly in `backend/src/rtb/api/{models,projections}.py`.

## Phase 2: Read-only API (PR 2)

- [x] 2.1 RED: Extend `backend/tests/test_api_read.py` for encoded/unknown identifiers, pre-candidate failure, exact report slugs, and cross-campaign isolation.
- [x] 2.2 Add candidate/design dossier and campaign comparison GET routes in `backend/src/rtb/api/routes/campaigns.py`.
- [x] 2.3 Verify approved, rejected, partial, legacy, and no-mutation scenarios.

## Phase 3: Frontend Contracts (PR 3)

- [x] 3.1 RED: Test strict enums, nullable metrics, malformed payloads, and dossier-only 404 fallback.
- [x] 3.2 Implement contracts, guards, calls, and hooks in `frontend/src/api/{types,guards,candidates,campaigns,hooks}.ts`.

## Phase 4: Dossier UI (PR 4)

- [x] 4.1 RED: Test outcomes, attempts, thresholds/units, unavailable reasons, exact reports, and mandatory analytical disclosures.
- [x] 4.2 Create `frontend/src/components/EvaluationDossier.tsx`; integrate candidate and new design pages without primary raw JSON.
- [x] 4.3 Add encoded design routing in `frontend/src/App.tsx` and lineage navigation in campaign/candidate pages.

## Phase 5: Comparison and Closure (PR 5)

- [x] 5.1 RED: Test mixed/legacy rows, provenance/nulls, persisted order, no ranking, and failed-design navigation.
- [x] 5.2 Create `CampaignComparison.tsx` and integrate it into `CampaignDetailPage.tsx` with report links.
- [x] 5.3 Confirm no mutating formatter is configured; run `npm run lint`, then freeze the tree.
- [x] 5.4 Verify frontend tests/build/lint, focused backend tests, full pytest regression, and read-only DB invariants.
- [x] 5.5 Run API/UI smoke: start Uvicorn and Vite; navigate campaign -> failed design and campaign -> candidate -> report; record responses/screens.


## Verification Remediation (#4009)

- [x] R1 Rename failed optimization presentation to highest-scoring observed point and explicitly state it was not selectable.
- [x] R2 Include generation and approval in the fixed legacy fallback timeline.
- [x] R3 Link candidate dossiers back to their campaign.
- [x] R4 Prove exact-slug pre-candidate reports render as safe reachable links.

## Judgment Day Round 1 Correction

- [x] JD1 Derive candidate stages from exact success/rejection transitions, including compile, smoke, in-sample, transition-only optimization rejection, and IDEA rejection.
- [x] JD2 Project the exact design generation phase order without inferring unpersisted passes.
- [x] JD3 Preserve domain-readable gate operands and omit the unenforced Monte Carlo risk-of-ruin ceiling.
- [x] JD4 Translate populated legacy gate evidence and fall back from comparison-only 404s to candidate navigation.

## Judgment Day Final Fix Round 2

- [x] JD5 Preserve every scalar leaf of persisted optimization, walk-forward, sensitivity, and Monte Carlo structured evidence in domain-readable projections.
- [x] JD6 Expose the enforced Monte Carlo criterion as observed real maximum drawdown ≤ simulated dd_p90, with both operands and provenance.
- [x] JD7 Prove complete evidence and the Monte Carlo criterion are reachable through backend and rendered frontend paths.
