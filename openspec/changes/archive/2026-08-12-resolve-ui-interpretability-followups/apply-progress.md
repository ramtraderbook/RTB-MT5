# Apply Progress

## Change

`resolve-ui-interpretability-followups`

## Mode

Standard mode (`strict_tdd: false`). All 5 tasks are complete.

## Completed Work

- Grouped matching reports into pipeline and exploratory/auxiliary sections.
- Distinguished catalogue loading, backend error, globally empty, and no-match states.
- Added visible comparison source text to every available or unavailable metric cell.
- Added presentation-only enum normalization for underscore-backed outcomes, statuses, objectives, and report kinds.
- Relabelled persisted MT5 drawdown as balance drawdown and Monte Carlo deal-path drawdown as realized-balance drawdown; retained the explicit limitation that intratrade equity is unavailable.

## Work Unit Evidence

| Evidence | Result |
|---|---|
| Focused tests | `cd frontend && npm test -- --run src/components/EvaluationDossier.test.tsx src/pages/CandidateDetailPage.test.tsx src/pages/DesignDetailPage.test.tsx src/pages/CampaignDetailPage.test.tsx` — exit 0; 4 files passed, 9 tests passed. |
| Runtime harness | The focused React/Vitest render suite exercises the request-state, grouping, comparison, dossier, and design-page runtime boundaries in jsdom — exit 0; 9/9 passed. |
| Frontend lint | `cd frontend && npm run lint` — exit 0; oxlint reported no findings. |
| Frontend build | `cd frontend && npm run build` — exit 0; TypeScript and Vite succeeded, 51 modules transformed. |
| Rollback boundary | Revert `frontend/src/components/{display,EvaluationDossier,CampaignComparison}.tsx`, `frontend/src/pages/DesignDetailPage.tsx`, and their four focused test files. This removes only presentation grouping/labels/provenance and no API, backend, or persisted semantics. |

## Deviations

None. The implementation remains frontend-only and preserves raw API values.
