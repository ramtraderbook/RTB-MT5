# Proposal: Persist Monte Carlo Fan-Chart Evidence

## Intent

Preserve enough evaluation-time Monte Carlo evidence to show an auditable time-indexed fan chart without reconstructing discarded simulations, rerunning analysis when a dossier opens, or storing every simulated path.

## Proposal Question Round

Approved assumptions: the artifact is immutable and candidate-scoped; legacy candidates remain readable with an unavailable explanation; balance paths are indexed by trade step rather than wall-clock time; percentile bands are p05/p10/p25/p50/p75/p90/p95; 20-30 representative paths are selected deterministically; malformed or unsupported artifact versions fail closed in API/UI while existing aggregate evidence remains visible.

## Scope

### In Scope
- Generate a compact, versioned artifact during Monte Carlo evaluation containing the observed balance curve, per-step percentile bands, deterministic representative paths, seed, complete config, input hash, and engine/NumPy versions.
- Persist the artifact atomically with candidate Monte Carlo evidence and expose it through a candidate-specific SELECT-only API contract.
- Validate typed client data and render an accessible fan chart with provenance, units, loading/error/unavailable states, and legacy fallback.

### Out of Scope
- Persisting every simulated path or recomputing simulations on reads.
- Changing Monte Carlo gates, thresholds, resampling semantics, OOS consumption, or trading permissions.
- Backfilling legacy candidates.

## Capabilities

### New Capabilities
- `monte-carlo-visualization-artifact`: Deterministic generation, bounded persistence, versioning, integrity metadata, and retrieval of fan-chart evidence.

### Modified Capabilities
- `monte-carlo-robustness`: Produce visualization evidence from the same seeded simulation run without changing aggregate verdicts.
- `candidate-evaluation-dossier`: Expose available path evidence truthfully while preserving legacy limitations.
- `web-api`: Add a candidate-scoped read-only artifact projection.
- `frontend-api-client`: Type and validate the versioned artifact contract.
- `frontend-shell`: Render the observed curve, percentile bands, and representative paths as an accessible fan chart.

## Approach

Derive the compact artifact from the in-memory simulation matrix before it is discarded, use deterministic representative-path selection, bind it to canonical input/config hashes, and store it with the evaluation transaction. Serve persisted bytes only; never invoke robustness computation from the API.

## Affected Areas

| Area | Impact | Description |
|---|---|---|
| `backend/src/rtb/robustness/` | Modified | Compact artifact generation |
| `backend/src/rtb/storage/` | Modified | Migration and immutable repository |
| `backend/src/rtb/api/` | Modified | Read-only projection |
| `frontend/src/api/`, `frontend/src/components/` | Modified | Validation and fan chart |

## Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Artifact size or drift | Medium | Fixed percentile/path bounds, schema version, deterministic golden tests |
| Misleading chart semantics | Medium | Label balance/trade-step axes and disclose representative sampling |
| Atomicity regression | Low | Commit artifact with existing Monte Carlo evidence transaction |

## Rollback Plan

Revert readers, renderer, writer, repository, and additive migration code; leave already-persisted immutable artifacts ignored by older code.

## Dependencies

- Existing seeded Monte Carlo matrix and candidate evaluation transaction.

## Success Criteria

- [ ] Repeated identical evaluations produce byte-identical bounded artifacts.
- [ ] API reads perform no simulation or mutation.
- [ ] UI renders truthful fan charts and safe legacy/unavailable states.