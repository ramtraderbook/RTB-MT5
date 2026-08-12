# Proposal: Complete P3 Product and Observability

## Intent

Automatically carry one System A design through bounded generation, authoritative minting, and the existing evaluation pipeline. Persist each report's search cost so generated and live indexes expose the individual report's Deflated Sharpe evidence.

## Scope

### In Scope
- Add a resumable design-to-terminal orchestration service.
- Keep provider/model selection injected; dispatch the candidate driver once after minting.
- Persist typed search-cost evidence in `.metrics.json`; expose it through the index snapshot and `GET /reports`.
- Preserve research-only safety, bounded retries, old reports, and fail-soft listings.

### Out of Scope
- Provider/model defaults, campaign sweeps, trading/deployment, migrations, or recalculating old reports.
- Changing `run_candidate_pipeline()`'s candidate-only entry contract.

## Capabilities

### New Capabilities
- `autonomous-research-loop`: One-design orchestration, resume, failure outcomes, and exact-once driver handoff.
- `report-search-cost-index`: Sidecar, API, and index contracts for stamped trial count and paired undeflated/deflated confidence.

### Modified Capabilities
None; flow, driver, minting, and candidate CLI contracts remain authoritative.

## Approach

Compose existing registration, generation, failure-recording, and minting above the driver. Reuse launcher preparation/staging instead of copying refusal ordering; dispatch from persisted state. Serialize `SearchCostReport` into separate typed fields in the current sidecar. Readers validate fields independently and render both confidences with the approximation caveat.

## Affected Areas

| Area | Impact | Description |
|---|---|---|
| `backend/src/rtb/orchestrator/` | New/Modified | Autonomous service; shared drive preparation |
| `backend/src/rtb/reporting/`, `rtb/reports_root.py` | Modified | Search-cost sidecar contract |
| `backend/src/rtb/api/`, `frontend/report/index/` | Modified | Live/snapshot aggregate exposure |
| Tests | Modified | State, parity, degradation, and metric proof |

## Proposal question round

Resolved from conventions: one design; caller-supplied generation dependencies; persisted-state resume; existing pre-mint refusals.

## Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Crash/race across DB and workspace stages | High | Fresh state reads, typed conflicts, exact-once dispatch tests |
| Safety-order duplication | Medium | Extract and reuse launcher preparation |
| Mixed-type or legacy sidecars break listings | Medium | Separate typed fields and fail-soft readers |

## Rollback Plan

Revert the new orchestration layer and additive index fields. The candidate CLI and sidecars remain valid; old readers ignore added keys. No data rollback is required.

## Dependencies

- RTB-Flow, guarded research adapters, candidate driver, and caller-supplied generator.

## Success Criteria

- [ ] A design reaches a terminal pipeline outcome without manual handoff.
- [ ] Restart skips durable work and never dispatches the driver twice.
- [ ] Generation failures persist correctly and never mint a candidate.
- [ ] Sidecar, snapshot, and API agree on trial count and paired confidences; legacy/corrupt sidecars remain listable.
- [ ] Independent Deflated Sharpe matches the index; focused, regression, frontend, and lint suites pass.
