# Proposal: Phase 8c — MLflow Experiment Tracking (Non-Invasive Observer Library)

## Intent

Campaign evidence (OOS, walk-forward, sensitivity, Monte-Carlo) is computed and persisted, but there is no experiment-tracking view for comparing candidates across runs. 8c adds MLflow tracking as a pure observer library. Honest scope: there is **no campaign orchestrator** in `backend/src/rtb/` (gates are only chained by `backend/tests/test_campaign_integration.py`), so this is a logging LIBRARY plus a demonstration driver — **not** live-pipeline auto-instrumentation.

## Scope

### In Scope
- New `rtb.tracking` package: pure translation functions from already-computed `Candidate`/`Campaign`/`Strategy`/evidence-record objects (+ `MonteCarloResult.to_dict()`) into MLflow `start_run`/`log_param`/`log_metric`/`log_dict` calls.
- Reuse `storage/ingest.py` `run_hash()` for run identity and `campaign/manifest.py`'s VERBATIM-`*_json`/`repr()`-float discipline for artifact logging (no second hashing/serialization scheme).
- Local file tracking store redirected to gitignored `backend/var/mlruns/` (never MLflow's default `./mlruns` at repo root; `.gitignore:51` already covers `backend/var/`).
- Manual demonstration driver mirroring `test_campaign_integration.py`'s gate-chaining, proving end-to-end logging against real gate calls.
- `mlflow` dependency in `pyproject.toml` (cp314 wheels confirmed resolvable).
- Tests; new package is automatically covered by the existing safety source-scan.

### Out of Scope
- ZERO edits to safety-reviewed engine/gate code (`rtb.campaign`, `rtb.robustness`, `rtb.walkforward`, `rtb.sensitivity`, `rtb.tester`).
- No schema/migration, golden-hash, or `Capability` changes.
- Deferred: auto-instrumentation (until an orchestrator exists), MLflow Model Registry, sqlite tracking backend, any UI wiring.

## Capabilities

### New Capabilities
- `experiment-tracking`: non-invasive MLflow logging of per-candidate campaign evidence to a local file store.

### Modified Capabilities
- None.

## Approach

Observer pattern: gates already return fully-formed JSON-serializable records and accept no hooks, so a layer logging RETURN VALUES needs zero engine edits. **Granularity decision: one MLflow run per CANDIDATE**, grouped under one experiment per campaign/strategy — this mirrors `build_manifest()`, the canonical per-candidate evidence snapshot (identity + params + four evidence sub-dicts), giving a 1:1 params/metrics/artifacts mapping. Logging is optional and side-effect-free: no seed/state mutation, no effect on computed results or determinism.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/tracking/` | New | Translation functions + store config |
| `backend/tests/` | New | Unit tests + demo driver |
| `pyproject.toml` | Modified | Add `mlflow` |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| MLflow writes `./mlruns` at repo root | Med | Explicit tracking-URI redirection to `backend/var/mlruns/`; test asserts it |
| Demo driver reshaping when orchestrator lands | Low | Driver isolated from library API |
| Heavy transitive deps (scipy/sklearn/pyarrow) | Low | Install-size only; wheels verified |

## Rollback Plan

Delete `backend/src/rtb/tracking/`, its tests/driver, and the `mlflow` dependency; remove `backend/var/mlruns/`. No engine, schema, or hash surface touched — rollback is a pure deletion.

## Dependencies

- `mlflow` (PyPI, cp314 wheels verified).

## Success Criteria

- [ ] Demo driver logs a full candidate run (params, gate metrics, manifest artifact) to `backend/var/mlruns/` via real gate calls.
- [ ] `pytest` green; safety source-scan passes over `rtb.tracking`; zero diffs in engine/gate files.
- [ ] Run identity uses `run_hash()`; artifacts preserve VERBATIM/`repr()` discipline.

## PR Breakdown

Single PR: `rtb.tracking` library + tests + demo driver + `mlflow` dependency. Forecast within the 400-line authored budget; re-forecast at sdd-tasks.
