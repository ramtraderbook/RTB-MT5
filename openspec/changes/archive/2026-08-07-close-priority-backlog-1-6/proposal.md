# Proposal: Close Priority Backlog 1–6

## Intent

Close the six highest-priority integrity and operability gaps verified against `main@21be1e66`. Prevent duplicate or invalid research execution, bind every decision to durable evidence, harden schema attestation, and remove known audit/runtime blind spots without weakening terminal isolation.

## Scope

### In Scope
- Make OOS and sensitivity execution restart-safe with atomic candidate-stage provenance, persisted point context, metric revalidation, and reuse after partial failure.
- Refuse every costly dispatch when its campaign is closed; require callers to declare the campaign tick-data source before research execution.
- Support attestation for schema rows superseded by migrations and correct remaining non-positive-rowid guard arms.
- Correct windowed drawdown context, keep synchronous MCP work off the async event loop, align documentation, and eliminate actionable backend/frontend test warnings.

### Out of Scope
- Changing research thresholds, state-machine edges, or the no-trade terminal invariant.
- Lower-priority audit items such as position-ID parity, timestamp provenance, real hedging fixtures, generation/complexity scoring, or search-index sidecars.

## Capabilities

### New Capabilities
None.

### Modified Capabilities
- `research-orchestrator-driver`: require safe preflights, declared tick source, and restart-safe expensive stages.
- `report-ingestion`: atomically bind execution context and candidate-stage provenance to ingested runs.
- `parameter-sensitivity-robustness`: persist, validate, and resume every grid point from canonical evidence.
- `campaign-tick-data-pinning`: make source declaration mandatory before research dispatch.
- `storage-migration-attestation`: hash migrations that supersede existing schema rows and repair guarded identities.
- `deal-analytics`, `audit-verdict`: preserve the relevant pre-window equity peak for drawdown.
- `rtb-mcp`: execute blocking dispatch without blocking the SDK event loop.

## Approach

Extend existing repositories and gates rather than add parallel execution paths. Use transactional provenance, content-addressed execution context, live-schema-copy attestation, derived guard discovery, and focused regression tests. Preserve completed work already on `fix/priority-backlog-1-6` and deliver reviewable units.

## Affected Areas

| Area | Impact | Description |
|---|---|---|
| `backend/src/rtb/{orchestrator,sensitivity,storage}` | Modified | Dispatch, evidence, resume, migrations |
| `backend/src/rtb/{audit,analytics,mcp}` | Modified | Drawdown and async boundary |
| `backend/tests`, `frontend` | Modified | Regression and warning cleanup |
| `docs`, `openspec` | Modified | Contracts and truthful status |

## Proposal question round

Assumptions for review: all research drives fail before dispatch without a declared tick source; warning cleanup changes no product behavior; unrelated audited deferrals remain deferred. The user authorized these decisions and may correct them before specs.

## Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Durable evidence or attestation regression | Medium | Migration replay, tamper, crash/retry, and full-suite tests; final Judgment Day |

## Rollback Plan

Revert each behavior-focused commit. Restore the database from the pre-migration backup if migration 027+ was applied; never edit attestation rows in place.

## Dependencies

- Existing SQLite backup/attestation workflow and research-only tester guards.

## Success Criteria

- [ ] Every item 1–6 has executable regression coverage and truthful documentation.
- [ ] Full backend/frontend tests, lint, build, migration replay, and rowid audit pass without actionable warnings.
- [ ] Judgment Day reports no unresolved blocking finding.
