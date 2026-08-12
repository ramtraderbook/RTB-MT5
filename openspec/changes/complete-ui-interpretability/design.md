# Design: Complete UI Interpretability

## Technical Approach

Add SELECT-only projection endpoints beside the existing candidate/campaign reads. A backend assembler turns persisted designs, transitions, optimization attempts, gate rows, and report identities into explicit operator states; React renders those projections with domain components. Existing endpoints remain unchanged and act as a legacy fallback, while `/reports` remains the sole report catalogue.

## Architecture Decisions

| Decision | Alternatives considered | Choice and rationale |
|---|---|---|
| Additive dossier routes | Expand `CandidateDetailResponse`; assemble in React | Add `GET /candidates/{candidate_id}/dossier`, `GET /designs/{design_id}/dossier`, and `GET /campaigns/{campaign_id}/comparison`. This avoids redefining deployed contracts and centralizes truth-preserving interpretation beside the repositories. |
| Explicit lifecycle state | Infer from null evidence in the browser | Return each fixed stage as `passed`, `failed`, `inconclusive`, `unavailable`, or `not_reached`, with persisted reason/time/source. The assembler uses transitions and evidence; unknown legacy shapes become `unavailable`, never guessed. |
| Report catalogue reuse | Duplicate report scans in dossier endpoints | Projections return exact `report_slugs` (`design_id`, candidate public id). The client filters the existing guarded `/reports` response by exact slug, preserving its provenance, pipeline/exploratory classification, metrics, and safe server URLs. |
| Honest comparison | Rank candidates or substitute defaults | Return rows in persisted candidate order, nullable metric cells, source stage/report, and outcome. The table performs no sorting or scoring. |
| No schema migration | Add denormalized dossier tables | Add ordered repository reads and assemble on demand. Existing write-once evidence remains authoritative and rollback is code-only. |
| Legacy fallback | Fail the whole page if a new route is unavailable | On a dossier-route 404 only, adapt the existing detail/list response into an explicitly `legacy/unavailable` view. Other failures remain visible errors. |

## Data Flow

```text
SQLite designs/transitions/gate rows -> read repositories -> projection assembler -> API
                                                                         |
GET /reports ------------------------------------------------------------+-> React dossier/comparison
```

`TransitionLogRepository.list_for_candidate()` filters by numeric candidate id in append order. `StrategyDesignRepository.list_for_campaign()` returns every design, including `GENERATION_FAILED`; existing `get_by_candidate()` supplies candidate lineage. `OptimizationResultRepository.list_for_candidate()` already supplies every pass.

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/storage/campaigns.py` | Modify | Candidate transition read; reuse optimization history. |
| `backend/src/rtb/storage/strategy_designs.py` | Modify | Ordered campaign design read. |
| `backend/src/rtb/api/models.py` | Modify | Dossier, stage, lineage, attempt, provenance, limitation, and comparison models. |
| `backend/src/rtb/api/projections.py` | Create | Pure lifecycle/comparison assembly with legacy-safe nullability. |
| `backend/src/rtb/api/routes/campaigns.py` | Modify | Three additive read routes. |
| `frontend/src/api/{types,guards,candidates,campaigns,hooks}.ts` | Modify | Typed calls, strict enums, and 404-only legacy fallback. |
| `frontend/src/components/EvaluationDossier.tsx` | Create | Outcome, timeline, lineage, evidence, attempts, report links, limitations. |
| `frontend/src/components/CampaignComparison.tsx` | Create | Provenance-labelled nullable comparison table. |
| `frontend/src/pages/{CandidateDetailPage,CampaignDetailPage,DesignDetailPage}.tsx` | Modify/Create | Integrate dossier/comparison and pre-candidate design navigation. |
| `frontend/src/App.tsx` | Modify | Add encoded design-detail route. |

## Interfaces / Contracts

`StageProjection { key, status, label, reason?, occurred_at_utc?, source, metrics[], thresholds[] }`; metric cells carry `{ label, value, unit?, provenance, unavailable_reason? }`. Candidate dossiers include `outcome`, ordered `timeline`, `optimization_attempts[]`, `design`, `report_slugs[]`, and fixed analytical limitations. Campaign comparison includes `designs[]` so failures before minting remain navigable. Raw persisted payloads may remain diagnostic metadata but are never the primary surface.

## Testing Strategy

| Layer | What to Test | Approach |
|---|---|---|
| Unit | Stage mapping, rejection reason, unknown legacy rows, all optimization passes | Pure projection tests plus repository ordering/read-only assertions. |
| API integration | Approved, rejected-at-optimization, partial, pre-candidate failure, mixed legacy comparison, 404 | Real SQLite fixtures; snapshot exact status/provenance/nulls and verify no DB mutation. |
| Frontend | Runtime guards, 404 fallback, labels/units/thresholds, reports, disclosures, no primary raw JSON | Vitest/Testing Library for pages and components, including malformed enums and missing metrics. |
| E2E | Campaign -> failed design; campaign -> candidate -> report | Browser-level mocked API navigation; no MT5 run is required because execution is unchanged. |

Work-unit slices: (1) storage/API projections, (2) client contracts/fallback, (3) candidate/design dossier, (4) campaign comparison/report integration. Each slice targets under 400 authored changed lines with its tests; chain if forecast remains over budget.

## Threat Matrix

The design adds HTTP/React routes but no matrix-listed execution boundary. Documentation-like paths, Git selection, commit state, push state, and PR commands are all **N/A**: no executable classification, shell, subprocess, VCS, or PR automation changes. Route RED tests instead cover encoded identifiers, unknown ids, exact report-slug matching, and no cross-campaign leakage.

## Migration / Rollout

No migration required. Additive endpoints and 404-only fallback permit mixed-version rollout. Revert code to roll back; persisted research data is untouched.

## Open Questions

None.
