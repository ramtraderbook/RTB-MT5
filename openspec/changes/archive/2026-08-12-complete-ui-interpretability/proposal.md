# Proposal: Complete UI Interpretability

## Intent

Give the operator one honest explanation of every EA evaluation. Evidence is fragmented across JSON, transition logs, and reports; rejected and pre-candidate outcomes require manual reconstruction.

## Question round

Assumptions: persisted evidence is authoritative; absent, failed, and inconclusive stages remain distinct; comparison never invents rankings or missing metrics. Configurable rankings, retention, and exports are deferred.

## Scope

### In Scope
- Unified approved/rejected dossier with outcome, reason, stage timeline, and reports.
- All optimization attempts, including failed/unselectable attempts.
- Domain-labelled evidence with units, thresholds, verdicts, and unavailable-data explanations instead of raw JSON.
- Design-to-candidate lineage across generation, compilation, smoke, semantic verification, minting, and evaluation.
- Campaign comparison using comparable persisted metrics and unavailable values.
- Persistent disclosures that balance is not intratrade equity and Monte Carlo summaries are not full simulation paths.

### Out of Scope
- Capturing new MT5 equity-time-series or Monte Carlo path data.
- Changing gates, metric formulas, rankings, pipeline execution, or trading permissions.

## Capabilities

### New Capabilities
- `candidate-evaluation-dossier`: Lifecycle, interpretation, lineage, comparison, and limitations for EA outcomes.

### Modified Capabilities
- `web-api`: Expose read-only histories, explanations, lineage, and comparison projections.
- `frontend-api-client`: Type and validate the expanded operator projections.
- `frontend-shell`: Replace raw evidence with interpretive views.
- `storage-list-queries`: Read complete relevant histories without mutation.

## Approach

Build API read projections from persisted transitions, stage results, design identity, and report metadata. Render reusable components for metrics, timelines, reports, caveats, and comparison. Preserve source verdicts and nullability; never infer success from missing evidence.

## Affected Areas

| Area | Impact | Description |
|---|---|---|
| `backend/src/rtb/api/`, `backend/src/rtb/storage/` | Modified | Read projections and history queries |
| `frontend/src/api/` | Modified | Contracts and guards |
| `frontend/src/pages/`, `frontend/src/components/` | Modified/New | Dossier, lineage, comparison |

## Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| UI contradicts pipeline truth | Medium | Derive labels from persisted verdicts; parity tests |
| Partial evidence breaks views | Medium | Nullable projections and unavailable states |
| Large review surface | High | Deliver as reviewable SDD work units |

## Rollback Plan

Revert the additive read projections and frontend views; persisted research data and pipeline behavior remain unchanged.

## Dependencies

- Transition logs, stage repositories, design identities, and report sidecars.

## Success Criteria

- [ ] Every candidate outcome is explainable without inspecting raw JSON or the database.
- [ ] Failed, inconclusive, absent, and not-reached stages remain distinct.
- [ ] Design lineage and all relevant reports are reachable from campaign/candidate views.
- [ ] Campaign comparisons preserve metric provenance and missing values.
- [ ] Balance/equity and Monte Carlo limitations are unavoidable and accurate.
