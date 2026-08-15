# Proposal: Professional Fidelity Pipeline

## Intent

Make RTB-MT5 reproducible and operator-friendly, with demo approvals supported by causal, execution-faithful evidence. Preserve MT5 authority and the structural prohibition on order mutation.

## Scope

### In Scope
- Write-once tester profiles; decisive evaluations require real-tick Model 4 and verified dataset identity.
- Complete experiment manifests, per-trial evidence, stronger statistical promotion gates, causal validation, and true rolling/anchored walk-forward optimization.
- Provider-neutral natural-language requests with staged or automatic execution.
- Correct frontend attribution, duplicate prevention, workflow UX, accessibility, and end-to-end tests.
- Reproducible Python locking, Windows CI, structured observability, and gradual static typing.

### Out of Scope
- Live-order capabilities, capital deployment, or changing terminal permissions.
- Replacing MT5, external engines, portfolio automation, empirical slippage, advanced Monte Carlo, or distributed infrastructure.

## Capabilities

### New Capabilities
- `tester-execution-profile`: Immutable execution assumptions and tester provenance.
- `causal-strategy-validation`: Lookahead, warm-up, timeframe alignment, and forward-only evaluation.
- `natural-language-research-request`: Typed conversion from instructions to validated designs.

### Modified Capabilities
- `backtest-single-run`, `campaign-tick-data-pinning`: Attest the dataset and model consumed.
- `approved-package-freezing`, `experiment-tracking`, `candidate-evaluation-dossier`: Preserve reproducible lineage and trial evidence.
- `optimization-gate`, `oos-write-once-lock`, `walk-forward-robustness`: Apply statistical, fail-closed promotion rules.
- `autonomous-research-loop`, `authoring-guidance`: Support resumable automatic and staged request execution.
- `frontend-shell`, `frontend-api-client`, `pipeline-drive-jobs`, `web-api`: Provide attributed, duplicate-safe, accessible workflows.

## Approach

Add forward-only migrations and domain contracts, then route gates, orchestration, API, and UI through them. Deterministic validators decide; AI interprets and proposes. Preserve legacy evidence through compatibility projections.

## Affected Areas

| Area | Impact | Description |
|---|---|---|
| `backend/src/rtb/` | Modified | Profiles, gates, orchestration, API, telemetry |
| `backend/tests/` | Modified | Unit, integration, migration, invariant tests |
| `frontend/src/` | Modified | Safe actions and professional workflow UI |
| `.github/workflows/`, dependency metadata | New | Reproducible CI and typing gates |

## Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Approval changes invalidate legacy assumptions | High | Additive schema and legacy/inconclusive projections |
| MT5 environment variance breaks reproducibility | High | Attest effective configuration and fail closed |
| Broad change overwhelms review | High | Chained, independently verified work units |

## Rollback Plan

Revert work units independently; retain additive migrations and use compatibility readers. Never delete evidence or downgrade the database.

## Dependencies

- Windows runner for opt-in real-MT5 validation; existing Python 3.14 and Node toolchains.

## Success Criteria

- [ ] Demo approval is impossible without real-tick, causally valid, statistically sufficient, reproducible evidence.
- [ ] Natural-language requests run automatically or by resumable stages.
- [ ] Operator actions are correctly attributed, duplicate-safe, accessible, and end-to-end tested.
- [ ] Backend, frontend, migration, safety, CI, lint, build, and gradual type gates pass.
