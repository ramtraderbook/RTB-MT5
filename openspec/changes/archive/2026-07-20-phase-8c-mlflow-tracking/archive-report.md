# Archive Report: Phase 8c — MLflow Experiment Tracking

**Change**: phase-8c-mlflow-tracking (MLflow Experiment Tracking — Non-Invasive Observer Library)
**Archive Date**: 2026-07-20
**Status**: COMPLETE
**Verdict**: PASS (verified, no CRITICAL or WARNING issues)

## Executive Summary

Phase 8c ships `rtb.tracking`, a non-invasive observer library that logs already-computed campaign evidence to MLflow for cross-run comparison. The implementation introduces zero edits to engine/gate/schema code, maintains full deterministic safety via the existing `run_hash()` convention, and logs artifacts using byte-exact VERBATIM discipline. Implemented over three commits (`4ea303a`, `65130c1`, `b8607ee`), reviewed via JD + risk + reliability lenses with one fix round, and verified PASS with 1321 tests green and ruff clean.

## What Shipped

### Core Library (`rtb.tracking`)
- **`store.py`**: repo-anchored `DEFAULT_TRACKING_ROOT` redirect to `backend/var/mlruns/`, with `tracking_uri()` and `configure_tracking()` helpers (never called at import time).
- **`translate.py`**: pure translation functions (`run_params()`, `run_metrics()`, `run_tags()`, `verbatim_artifacts()`) mapping frozen dataclass records to MLflow param/metric/tag/artifact dicts — zero MLflow imports.
- **`logger.py`**: `log_candidate_run()` sole integration point, building explicit `MlflowClient(tracking_uri=...)` per call, mirroring proposal's opt-in, side-effect-free design.
- **`__init__.py`**: public API re-exports.

### Testing & Demonstration
- **`test_tracking.py`**: unit tests (params/metrics/tags/artifacts, byte-exact VERBATIM read-back, no-input-mutation snapshot, hygiene/structural import scan, repo-root `mlruns/` prevention).
- **`test_tracking_demo.py`**: end-to-end demo driver duplicating `test_campaign_integration.py` fake runners, chaining real gates to `APPROVED_FOR_DEMO`, computing genuine `run_hash()` from backtest data, logging to `tmp_path` during pytest and `backend/var/mlruns/` for manual `mlflow ui` inspection.

### Dependency
- `mlflow>=3.1` in `pyproject.toml` (cp314 wheels verified during explore phase).

## Review Outcome

### Lenses Applied
- `review-reliability` (state/determinism/tests/regressions)
- `review-risk` (security/permissions/architecture/dependencies)

### Verdict
No CRITICAL or WARNING issues. One fix round (JD 1) with eight targeted corrections:

| FIX-ID | Issue | Resolution |
|--------|-------|-----------|
| FIX-1 | Store root must be repo-anchored, not `cwd`-relative; plain `Path("backend/var/mlruns").absolute()` silently writes outside `backend/var/` when called from mismatched cwd | `DEFAULT_TRACKING_ROOT` computed via `_REPO_ROOT / "backend" / "var" / "mlruns"` where `_REPO_ROOT = Path(__file__).resolve().parents[4]` (deterministic, mirrors `process.DEFAULT_JOBS_ROOT` pattern) |
| FIX-2 | Demo test was not demonstrating real `run_hash()` computation from backtest data; brittle string mock `'b' * 64` missed coverage | Demo driver now computes genuine `BacktestReport` + `StrategyBinding` → `run_hash()` and passes result; plain unit test keeps mock for structural coverage |
| FIX-4 | Candidate params were invisible in runs when `code_sha256` omitted; `params_json` was not parsed or logged | `run_params()` now parses `candidate.params_json` and adds each top-level scalar as `param.<key>`; non-scalar/over-long values skipped; verbatim artifact still logged separately, ensuring full-fidelity searchable coverage |
| FIX-5 | MLflow client fluent API (`mlflow.start_run()`, `set_tracking_uri()` at module level) left tracking URI bound to ambient process state at call time, leaking if two calls with different `tracking_root`s interleaved in tests or concurrent pipelines | `logger.log_candidate_run()` now builds `MlflowClient(tracking_uri=tracking_uri(tracking_root))` explicitly per call; each operation (experiment resolve, create_run, log_batch, log_artifact, set_terminated) issued through that client; no module-level fluent binding |
| FIX-6 | Plain `mlflow.log_text()` silently corrupts multi-line `*_json` artifacts on Windows; default newline translation converts embedded `\n` to `\r\n`, violating VERBATIM byte discipline | Introduced `_log_text_artifact_verbatim()` helper: local temp file written with `newline=""` + uploaded via `client.log_artifact()` (guarantees stored bytes `== input.encode("utf-8")` exactly; cross-platform safe) |
| FIX-7 | Monte-Carlo metrics logging was including identity/config keys (`seed`, `n_simulations`) that are not measurements; also including pre-fixed float fields (`passed`, `real_max_drawdown`) | `run_metrics()` now skips `_MC_RESERVED_METRIC_KEYS` (already pre-fixed) and `_MC_IDENTITY_CONFIG_KEYS` (identity/config); both remain fully recoverable from byte-verbatim `evidence/monte_carlo_result.json` artifact |
| FIX-8 | Run tags missing `rtb.candidate_state` — terminal state (e.g. `APPROVED_FOR_DEMO`) not browsable from MLflow UI | Added `rtb.candidate_state` tag from `candidate.candidate_state` enum value |

All fixes integrated into commits `4ea303a`, `65130c1`, `b8607ee` with tests green.

## Verification Report Summary

### Test Evidence
| Command | Result |
|---|---|
| `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` | **1321 passed, 1 deselected** (28.20s) |
| `./.venv/Scripts/python.exe -m ruff check backend/` | **All checks passed!** |
| Pre-run `mlruns/` check | none present |
| Post-run `mlruns/` check | no `./mlruns`, no `backend/var/mlruns` created (cwd guard verified) |

### Spec Compliance
- ✅ Non-invasive translation only: `git diff --stat` over all protected paths (campaign/robustness/walkforward/sensitivity/tester/storage/permissions/mcp/mt5client) = empty.
- ✅ Run and experiment granularity: `log_candidate_run()` calls `create_run()` exactly once per call; experiment get-or-create by `campaign.campaign_id`.
- ✅ Deterministic run identity: demo computes genuine `run_hash()` and asserts `run.data.tags["rtb.run_hash"]`.
- ✅ VERBATIM artifact serialization: byte-equality read-back test with embedded `\n` fixture green; `newline=""` + `log_artifact()` path confirmed.
- ✅ Local, gitignored tracking store: repo-anchored `_REPO_ROOT/backend/var/mlruns/`; cwd-guard test green; no stray dirs during full run.
- ✅ Safety surface unchanged: no trade symbol / `Capability` / schema/migration/golden change; source-scan + safety tests green within the 1321.
- ✅ Demonstration driver: chains real gates to `APPROVED_FOR_DEMO`; test asserts identity, params, all four evidence records, `manifest.json` artifact.

### Final Counts
| Metric | Value |
|--------|-------|
| Files added/modified | 7 (tracking/\*.py, test_tracking.py, test_tracking_demo.py, pyproject.toml) |
| Lines added | 1153 |
| Authored test coverage | 27/27 tasks complete, all `[x]` |
| Test suite result | 1321 passed, 1 deselected |
| Ruff checks | All passed |
| Engine/gate/schema diffs | Empty (non-invasive confirmed) |

## Commits

1. **`4ea303a`** (733 lines): Library foundation + unit tests
   - `rtb.tracking/{__init__,store,translate,logger}.py`
   - `test_tracking.py` (unit + hygiene tests)
   - `pyproject.toml` (+1 `mlflow>=3.1`)

2. **`65130c1`** (420 lines): Demo driver + E2E integration
   - `test_tracking_demo.py` (real gate chaining + `if __name__ == "__main__"` manual driver)

3. **`b8607ee`** (JD fix round 1 minimal): Design doc corrections + verification cleanup
   - `design.md` (updated to reflect FIX-1 through FIX-8 outcomes)

## Documented Follow-ups (Non-Blockers)

1. **Idempotency/dedup**: Re-logging the same candidate creates a duplicate MLflow run. `log_candidate_run()` always calls `create_run()`, never checks for an existing run by `rtb.run_hash`/`candidate_id` tags. A future orchestrator wiring this into a live pipeline would need its own dedup layer (e.g., search by tag before logging). Documented in design "Known Limitations".

2. **`mlflow` vs `mlflow-skinny`**: The full `mlflow` package (not `mlflow-skinny`) is the current dependency, pulling heavier transitives (scipy/sklearn/pyarrow) purely for install weight. The `mlflow ui` inspection workflow this design leans on needs the full package. A future dependency-reduction pass could revisit if UI requirement is dropped or moved to a separate tool invocation. Documented in design "Known Limitations".

3. **Pre-existing `CLAUDE.md` Python version doc note**: The project `CLAUDE.md` pins 3.12/3.13 but environment settled on 3.14. Out of scope for 8c; pre-existing housekeeping note for future maintenance.

## Archive Contents Verified

- ✅ `proposal.md` — change intent, scope, dependencies, success criteria.
- ✅ `design.md` — architecture decisions, file changes, testing strategy, threat matrix, migration/rollout.
- ✅ `tasks.md` — 27 tasks, all `[x]` complete; review forecast (Medium 400-line risk, single PR, auto-chain delivery strategy).
- ✅ `specs/experiment-tracking/spec.md` — 7 requirements with scenarios, defining non-invasive translation library contract.
- ✅ `verify-report.md` — PASS verdict, spec compliance matrix, non-invasiveness confirmed via `git diff`, no CRITICAL/WARNING, 2 documented follow-ups.

## Sync to Main Specs

**New capability**: `experiment-tracking`
- **Action**: Created `openspec/specs/experiment-tracking/spec.md` from change delta spec (fresh copy, no merge needed).
- **Requirements**: 7 core requirements (non-invasive translation, run/experiment granularity, deterministic identity, VERBATIM serialization, local store, safety surface, demo driver).

## Next Phase

Phase 8d (skfolio integration for portfolio optimization) remains. No blocking issues. Ready for next work unit.

---

**Archived by**: sdd-archive phase
**Archive folder**: `openspec/changes/archive/2026-07-20-phase-8c-mlflow-tracking/`
**SDD cycle complete**: ✅
