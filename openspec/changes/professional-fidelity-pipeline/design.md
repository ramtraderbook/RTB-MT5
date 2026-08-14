# Design: Professional Fidelity Pipeline

## Technical Approach

Extend the existing write-once SQLite/domain pipeline rather than adding a second engine. New evidence is captured at the MT5 boundary, propagated through gates and manifests, and projected to API/UI. Deterministic policy decides promotion; provider-neutral AI only converts instructions into a validated `StrategyRequest`/`StrategyDesign`. Delivery is a chained series of reversible work units.

## Architecture Decisions

| Decision | Choice | Alternatives / rationale |
|---|---|---|
| Execution fidelity | Add immutable, versioned `TesterExecutionProfile` plus per-run `TesterAttestation`; decisive stages require Model 4 and matching pre/post dataset hashes. | Defaults or campaign flags are mutable/implicit. A typed profile makes effective MT5 inputs and provenance hashable. |
| Compatibility | Add migrations 33+ only; legacy rows project as `LEGACY`/`INCONCLUSIVE` and can never gain new approval authority. | Backfill would fabricate evidence; destructive migration violates write-once history. |
| Approval evidence | Persist every trial and a canonical experiment manifest; promotion policy evaluates trades, costs, drawdown, concentration, IS degradation, DSR/search cost, causality, and WFO. Missing evidence fails closed. | Aggregate-only evidence cannot measure selection bias or reproduce decisions. |
| Temporal validation | Retain the current disjoint-fold result as `temporal_stability`; add rolling/anchored train-select-freeze-forward windows and concatenate forward-only outcomes. | Renaming preserves legacy semantics; silently redefining existing rows would corrupt lineage. |
| Natural language | Introduce `ResearchRequestInterpreter` protocol returning typed request + assumptions/ambiguities; deterministic validators persist accepted contracts and enqueue resumable stages. | Direct prompt-to-MQL5 couples providers and bypasses reviewable intent. |
| Operations/UI | Reuse durable `operator_jobs`, add idempotency/action-subject binding, request endpoints and structured events; React consumes backend workflow projections. | Browser-only exclusion cannot prevent duplicate durable effects. |
| Engineering gates | Lock Python dependencies with hashes, add Windows CI and gradual Pyright scopes; preserve Ruff without adopting formatting. | Global strict typing/formatting creates unrelated churn. |

## Data Flow

```text
Natural instruction -> interpreter -> typed request -> deterministic validation
  -> persisted design -> generation/minting -> durable stage job
  -> MT5 profile + dataset precheck -> trial attestations -> causal/WFO gates
  -> canonical manifest -> APPROVED_FOR_DEMO -> dossier/API -> workflow UI
```

Every boundary carries `campaign_id`, `candidate_id`, `design_id`, `job_id`, stage, attempt, profile hash, and evidence hash. MLflow remains an observer, never source of truth.

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/tester/profile.py`, `causality/`, `requests/`, `telemetry/` | Create | Profiles/attestations, causal checks, provider boundary, structured events |
| `backend/src/rtb/storage/schema.py`, `campaigns.py`, new repositories | Modify/Create | Additive profile, request, trial, WFO, manifest and idempotency persistence |
| `backend/src/rtb/tester/{backtest,config_gen,tickdata}.py` | Modify | Require profiles; attest effective configuration and dataset before/after decisive runs |
| `backend/src/rtb/{campaign,walkforward,orchestrator,tracking}/` | Modify | Strong gates, true WFO, resumable staged/automatic request flow, lineage |
| `backend/src/rtb/api/{models,projections,routes}/` | Modify | Request/job/dossier contracts and attributed idempotent actions |
| `frontend/src/{App,api,pages,components,styles}/` | Modify/Create | Workflow shell, decision summary/timeline, safe pending actions, accessibility |
| `pyproject.toml`, lockfile, `.github/workflows/ci.yml` | Modify/Create | Pyright, reproducible installs, Windows backend/frontend/build/migration gates |
| `backend/tests/`, `frontend/src/**/*.test.tsx`, `frontend/e2e/` | Modify/Create | Unit, migration, integration, accessibility and Playwright coverage |

## Interfaces / Contracts

`TesterExecutionProfile` is frozen and canonically hashed; it includes model, deposit/currency/leverage, terminal/build/agent, broker/server, symbol specification/suffix, account mode, costs, sessions/timezone, and dataset identity. `ResearchExecutionMode = AUTOMATIC | STAGED`; stage transitions are write-once/idempotent. WFO records paired train/forward windows, selected parameters, selection evidence, and forward results.

## Testing Strategy

| Layer | Approach |
|---|---|
| Unit | Canonical hashes, profile/policy validation, causal alignment, window generation, statistics and compatibility projections |
| Integration | Migrations from empty and v30/v32, append-only guards, job idempotency, API attribution, manifest reproduction |
| E2E | Fake-MT5 full request journey; Playwright + axe; opt-in real-terminal Model 4 attestation and independent metric fixture |

## Threat Matrix

| Boundary | Applicability | Response / RED tests |
|---|---|---|
| Documentation-like paths | N/A: no executable classification |
| Git repository selection | N/A: no VCS routing |
| Commit state | N/A: no commit automation |
| Push state | N/A: no push automation |
| PR commands | N/A: no PR automation |
| MT5 tester process/config | Applicable | Existing guarded launcher remains sole choke point; reject model/profile/dataset mismatch before promotion. RED tests cover Model 1 decisive run, mutated ticks, effective-config mismatch, missing report attestation, and safe typed failure. |

## Migration / Rollout

Preflight backup and attestation, then migrate v30/v32 forward under existing atomic ledger rules. Release chained slices: (1) schema/profiles, (2) attestations/manifests/gates, (3) causal/WFO, (4) request orchestration/API/jobs, (5) frontend/E2E, (6) lock/CI/typing/telemetry. Each slice stays independently green and rollback reverts code only; additive evidence tables remain. Existing approvals display as legacy, never rewritten.

## Open Questions

None blocking; operational thresholds are versioned policy values with conservative defaults and test-pinned provenance.
