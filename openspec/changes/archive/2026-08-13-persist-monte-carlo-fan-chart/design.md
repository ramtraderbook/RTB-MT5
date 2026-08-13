# Design: Persist Monte Carlo Fan-Chart Evidence

## Technical Approach

Add a deterministic companion result to the existing seeded simulation, validate it before mutation, and persist it one-to-one with `monte_carlo_results`. The API reads stored evidence only; React validates the versioned envelope and renders the fan chart without interpolation or recomputation.

## Architecture Decisions

| Decision | Choice | Alternatives / rationale |
|---|---|---|
| Generation API | Add `run_monte_carlo_with_visualization()` returning aggregate result plus frozen artifact; retain `run_monte_carlo()` compatibility. The gate deterministically reruns and exactly validates both outside the transaction. | Avoid a second RNG stream or post-hoc reconstruction; preserves current aggregate/gate semantics. |
| Memory | Reuse the existing `N×T` simulated matrix and equity reduction. Compute seven per-column percentiles in bounded column chunks, copy only selected rows, then release arrays. Peak remains O(N×T), while persisted memory is O((bands+paths)×T). | Streaming quantiles change exact percentile semantics; permanently storing the matrix is unbounded. |
| Step semantics | Axis is integer trade-slot ordinal `0..T`; step 0 is starting balance. Dropout slots remain flat, never compressed, so all curves align. | Kept-trade indexing makes simulations incomparable and hides dropout timing. |
| Representative selection | Require at least 20 simulations before matrix allocation. Store 20–25 paths: one per simulation for N=20–24, otherwise 25 evenly spaced final-balance ranks sorted by `(final_balance, simulation_index)`. Selection consumes no RNG. | Fewer paths violate the approved evidence range; random samples consume/alter RNG; clustering adds dependency and drift. |
| Bounds | Version 1: maximum 4,096 trade steps, 25 representative paths, 135,168 numeric points, and 2 MiB canonical UTF-8 JSON. Reject non-finite, misaligned, or oversized artifacts before opening the transaction. | Explicit bounds make storage and client validation predictable. |
| Persistence | Migration 030 adds `monte_carlo_visualization_artifacts(candidate_id PRIMARY KEY/FK, schema_version, artifact_json, artifact_sha256, created_at_utc)` plus no-update/no-delete triggers. Gate order is result insert → artifact insert → candidate/campaign transitions/logs in the existing transaction. | Separate table keeps legacy `monte_carlo_results` rows valid and rollback atomic. |
| Provenance | Canonical fixed-key compact JSON includes seed, full config, SHA-256 of canonical `PnLSeries`, artifact SHA-256, engine schema/version, NumPy version, units, axis, observed curve, bands, and selected-path ranks/curves. | Historical display must not depend on later code or NumPy behavior. |
| Read/UI | `GET /candidates/{candidate_id}/monte-carlo-visualization` resolves the public candidate first and returns an availability envelope. Supported valid JSON is returned unchanged; absent, malformed, hash-mismatched, or unsupported rows return typed unavailability while dossier aggregates remain visible. | Never repair or run robustness code from GET. |

## Data Flow

```text
stored OOS deals + pinned config
  → seeded matrix → aggregates + bounded artifact → exact gate rerun
  → ONE SQLite transaction: monte_carlo_results → artifact → transitions
  → SELECT-only candidate endpoint → strict TS guard → accessible fan chart
```

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/robustness/{engine,models}.py` | Modify | Companion generation, canonical model, bounds and hashes |
| `backend/src/rtb/campaign/montecarlo_gate.py` | Modify | Exact artifact verification and atomic insert |
| `backend/src/rtb/storage/{schema,campaigns}.py` | Modify | Migration 030, record and repository |
| `backend/src/rtb/orchestrator/driver.py` | Modify | Generate and pass original-run artifact |
| `backend/src/rtb/api/{models,routes/campaigns.py,projections.py}` | Modify | Candidate-bound availability contract |
| `frontend/src/api/{types,guards,candidates,hooks}.ts` | Modify | Typed fetch and fail-closed validation |
| `frontend/src/components/MonteCarloFanChart.tsx` | Create | Responsive SVG plus table/text equivalent |
| `frontend/src/components/EvaluationDossier.tsx` | Modify | Fetch/render states; keep aggregate ladder fallback |

## Interfaces / Contracts

`MonteCarloVisualizationV1` has fixed `schema_version`, `step_axis`, `unit`, `observed`, ordered percentile curves, representative `{rank,index,values}` entries, and `provenance`. All curves have `len(step_axis)=T+1`; all numbers are finite. API returns `{status: available|legacy_absent|malformed|unsupported, artifact, reason}`.

## Testing Strategy

| Layer | Coverage |
|---|---|
| Unit | Golden byte identity; unchanged aggregates; percentile oracle; rank/tie determinism; flat dropout steps; bounds/non-finite rejection; memory-shape assertions |
| Storage/gate | Migration 029→030, legacy reads, triggers, hash mismatch, mid-write rollback, retry, one-row immutability |
| API | Public-candidate binding, SELECT-only/no engine calls, verbatim valid payload, each unavailable status |
| Frontend | Strict bounds/alignment/version guards; responsive SVG; bands/paths/units/provenance; keyboard/screen-reader table; loading/error/partial/legacy states |
| Regression | Full backend/frontend suites, Ruff, lint and build; independent fixed-seed artifact calculation |

## Threat Matrix

N/A — no routing framework, shell, subprocess, VCS/PR automation, executable classification, or process-integration boundary changes.

## Migration / Rollout

Migration 030 is additive and forward-only; no backfill. Deploy writer/storage before UI. Older candidates expose aggregates plus `legacy_absent`. Rollback removes readers/writer while leaving the inert additive table; never delete persisted evidence.

## Open Questions

None.
