# Proposal: Phase 9 — Compile + Smoke-Test Pipeline Front

## Intent

`run_candidate_pipeline()` enters at `SMOKE_TEST_PASSED`; the two states in front are unwired: `GENERATED -> COMPILED` (compile — `compile_ea()` exists but nothing drives it) and `COMPILED -> SMOKE_TEST_PASSED` (no code at all). Wire the front so a PROVIDED candidate runs end-to-end to `APPROVED_FOR_DEMO`. Generation (`IDEA -> GENERATED`) stays deferred, product-gated, NO defaults.

## Scope

### In Scope
- Extend `_ENTRY_STATES` with `GENERATED` and `COMPILED`; add `_step_generated` and `_step_compiled` dispatch arms (mirror the 9a `_step_*` pattern, injected `now_fn`).
- `_step_generated`: `compile_ea()` on a caller-supplied `.mq5` — new `CandidateArtifacts.mq5_path: Path | None = None` (caller-minted seam, like `ApprovedTarget`; the driver never invents it; `None` at a `GENERATED` entry → `InputBindingError`; `mq5_path.with_suffix(".ex5")` must equal `artifacts.ex5_path`, fail-closed) — then transition to `COMPILED`.
- `_step_compiled`: SHORT in-sample sanity backtest via `deps.run_backtest_fn` over a prefix of `train_start..train_end` (never OOS, never the full IS window) → `SMOKE_TEST_PASSED` when trades ≥ threshold.
- New `SmokeConfig(window_days: int, min_smoke_trades: int = 1)` in `PipelineConfigs` — `window_days` REQUIRED (no default), `min_smoke_trades` a mechanical sanity constant, injectable; no strategy-encoding defaults.
- Failure model (mirrors 9a/9b): genuine compile error (log-reported) = terminal candidate defect → `CANDIDATE_REJECTED`; MetaEditor launch/timeout or backtest execution hiccup → `RETRYABLE`, bounded retry → `INCONCLUSIVE`, no mutation; zero/degenerate-trade smoke → `CANDIDATE_REJECTED`. Additive `CompileError` subclass for the launch path so the driver can classify (today `compile_ea()` folds `ProcessLaunchError` into `CompileError`).
- Rejects are plain reject-`transition()`s with a descriptive `reason` in `transition_log` — no new evidence table.
- Tests against fakes + gated `mt5live` path.

### Out of Scope
- Generation (`IDEA -> GENERATED`) — deferred, product-gated, no defaults.
- New gates, write-once locks, `Capability` members, schema/migrations — `COMPILED`/`SMOKE_TEST_PASSED` stay plain table edges.
- Any new spawn path — compile goes ONLY via `compile_ea()` → guard-approved research-only `ApprovedTarget` → `process.launch()`.

## Capabilities

### New Capabilities
- None.

### Modified Capabilities
- `research-orchestrator-driver`: entry contract extended to `GENERATED`/`COMPILED`; two front-step requirements; failure-classification additions.
- `ea-compilation`: launch/timeout failures distinguishable (retryable subclass) from genuine log-reported compile errors (terminal).

## Approach

Mirror 9a/9b exactly: state-dispatched steps, fresh per-iteration re-reads, `_run_with_retry` classification, writes only through sanctioned writers (`machine.transition()` for these plain edges; whether thin boundary writers in `campaign/pipeline.py` mirror `record_backtest_result()` is a design decision). Likely 1 PR.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/orchestrator/driver.py` | Modified | `_ENTRY_STATES`, `_step_generated`, `_step_compiled` |
| `backend/src/rtb/orchestrator/models.py` | Modified | `mq5_path` field, `SmokeConfig`, classification tuples |
| `backend/src/rtb/tester/errors.py`, `compile.py` | Modified | additive `CompileError` launch subclass |
| `backend/src/rtb/campaign/pipeline.py` | Possibly | boundary writers (design decision) |
| `backend/tests/` | New/Modified | fakes + gated live |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| Transient MetaEditor timeout misread as terminal reject | Med | subclass split; only log-reported errors reject |
| Smoke window/threshold becoming a hidden strategy default | Low | `window_days` required; `min_smoke_trades` mechanical + injectable |
| Spawn-boundary regression | Low | no new spawn path; structural source-scan already covers `rtb.orchestrator` |
| `.mq5`/`.ex5` artifact mismatch | Med | fail-closed `InputBindingError` suffix-equality check |

## Rollback Plan

Revert the single PR. No schema/migration touched; states and edges pre-exist, persisted candidates remain valid (a mid-front candidate simply needs manual advancement again, as today).

## Dependencies

- Phase 9a/9b driver (merged); `compile_ea()`/`run_backtest` (Phase 2).

## Success Criteria

- [ ] A `GENERATED` candidate with a supplied `.mq5` reaches `APPROVED_FOR_DEMO` or `CANDIDATE_REJECTED` through `run_candidate_pipeline()` alone (fakes).
- [ ] Source compile errors → `CANDIDATE_REJECTED`; launch timeout → `INCONCLUSIVE` with state unchanged.
- [ ] Smoke below `min_smoke_trades` → `CANDIDATE_REJECTED`; execution hiccup → `INCONCLUSIVE`.
- [ ] Full `pytest` + structural source-scan pass; no new spawn surface.
