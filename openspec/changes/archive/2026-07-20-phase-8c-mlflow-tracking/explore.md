# Exploration — Phase 8c: MLflow experiment tracking

Read-only exploration. No implementation. Grounded in the real codebase.

## Central finding (confirmed, not assumed)

**There is no campaign orchestrator anywhere in `backend/src/rtb/`.**
`docs/ROADMAP.md` states it plainly ("the gates are only called from tests
today"), and a repo-wide grep for "orchestrat" finds only prose/forward-looking
docstrings. The ONLY place all campaign stages chain end-to-end
(`run_research_pipeline` → `record_oos_result` → walk-forward / sensitivity /
Monte-Carlo gates → `freeze_approved_package`) is
`backend/tests/test_campaign_integration.py` — a TEST. `rtb.tester.pipeline`'s
`run_research_pipeline()` is the only shipped multi-stage composition and it
stops at "parse the backtest report" — it never touches campaign/robustness
state.

**Consequence:** 8c cannot "instrument the live pipeline" — there is no live
production execution path to hook. The honest scope is a logging LIBRARY that a
test / manual driver / future orchestrator invokes with already-computed
results.

## Dependency gate — CLEARED

`pip install --only-binary=:all: mlflow` (and `skfolio`) resolves fully on the
3.14 venv — cp314 wheels exist for mlflow and all transitive deps
(scikit-learn 1.9.0, scipy 1.18.0, pyarrow, matplotlib, cryptography…). The
`docs/ARCHITECTURE.md` wheel gate is now executed and passes; no re-pin to 3.13.
`mlflow` is not yet a `pyproject.toml` dependency.

## What 8c can log (grounded)

- Each robustness gate (`campaign/{montecarlo,walk_forward,sensitivity,approval}_gate.py`)
  already RETURNS a fully-formed, JSON-serializable result/record on success and
  failure, and none accepts a caller hook — so a layer that logs the RETURN
  VALUE needs ZERO edits to any gate.
- `campaign/manifest.py:193-264` (`build_manifest()`) is already the canonical
  "everything this run stands behind" snapshot (identity, VERBATIM candidate
  params, `code_sha256`, all four evidence sub-dicts) — maps almost 1:1 onto an
  MLflow run (params / metrics / artifacts).
- `storage/ingest.py:123` (`run_hash()`) is the existing content-hash convention
  (sha256 of canonical JSON, sort_keys, floats via `repr()`) to REUSE for run
  identity — do not invent a second hashing scheme.
- `robustness/models.py` (`MonteCarloResult.to_dict()`) is the Monte-Carlo metric set.
- Source-scan: `test_permissions.py` rglobs the whole `backend/src/rtb` tree, so
  a new `rtb.tracking` package is automatically covered.

## Recommendation — Approach 1: non-invasive observer library

A new `rtb.tracking` package that:
- Depends on `mlflow` (add to `pyproject.toml`).
- Exposes PURE translation functions from already-computed
  `Candidate`/`Campaign`/`Strategy`/evidence-record objects (+ `MonteCarloResult.to_dict()`)
  into `mlflow.start_run()` + `log_param`/`log_metric`/`log_dict` calls — reusing
  `run_hash()` for run identity and `manifest.py`'s VERBATIM-`*_json`/`repr()`-float
  discipline for artifact logging.
- Writes to a LOCAL file store under a gitignored `backend/var/mlruns/`
  (matches the `backend/var/` gitignore precedent and the `rtb.api`
  local-single-user precedent); sqlite tracking backend deferred.
- Ships with a demonstration / manual driver (mirroring
  `test_campaign_integration.py`'s gate-chaining) proving the library works
  end-to-end against real gate calls, WITHOUT requiring the orchestrator.
- Is optional and side-effect-free: logging must NOT perturb the deterministic
  runs (no seed/state mutation, no effect on computed results).

Makes ZERO edits to any safety-reviewed engine/gate file; no schema / migration
/ golden-hash / `Capability` change; automatically covered by the source-scan.

### Rejected alternatives
- **Invasive instrumentation** (thread an observer callback into each gate
  signature): touches 4 Judgment-Day-reviewed gate modules for a feature with no
  live caller — disproportionate review risk, premature.
- **Defer 8c entirely**: the library, hashing conventions, and demo driver are
  buildable and valuable independent of the orchestrator's future shape.

## Honest scope statement (for the proposal — do NOT overclaim)

8c is a non-invasive `rtb.tracking` MLflow logging LIBRARY + a demonstration
driver — NOT full live-pipeline auto-instrumentation (blocked on the nonexistent
orchestrator). The proposal must not claim it "wires into the live research
pipeline."

## Forks (for the proposal)
1. Run/experiment granularity: per-candidate vs per-gate-evaluation vs per-campaign.
2. Tracking store: local file `backend/var/mlruns/` (recommended) vs sqlite backend (defer).
3. Demo driver vs auto-instrumentation (auto-instrumentation deferred until the orchestrator).

## Risks
- Granularity is a real design decision (defer to design).
- MLflow's default `./mlruns` write location MUST be redirected under the
  gitignored `backend/var/` (not the repo root).
- mlflow pulls scikit-learn/scipy/pyarrow transitively (size/time only, resolvable).
- The demo driver (not the library API) may need reshaping when a real
  orchestrator lands — low, isolated risk.

## Next

`sdd-propose` (scoped to the non-invasive library + demo driver).
