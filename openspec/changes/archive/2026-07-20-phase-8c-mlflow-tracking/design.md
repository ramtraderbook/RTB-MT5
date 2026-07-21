# Design: Phase 8c — MLflow Experiment Tracking (Non-Invasive Observer Library)

## Technical Approach

A new `backend/src/rtb/tracking/` package translating already-computed, frozen record objects (`Strategy`, `Campaign`, `Candidate`, `OOSResult`, `WalkForwardResultRecord`, `SensitivityResultRecord`, `MonteCarloResultRecord`) into one MLflow run per candidate, under one experiment per campaign, in a local file store at `backend/var/mlruns/`. Zero edits to gate/engine code; the mapping mirrors `build_manifest()` 1:1.

## Architecture Decisions

| Decision | Choice | Rejected | Rationale |
|---|---|---|---|
| Module layout | `tracking/{__init__,store,translate,logger}.py` — `translate.py` is pure (no mlflow import); only `logger.py` calls mlflow | single module | Pure translation is unit-testable without an MLflow store; mirrors manifest.py's pure-function precedent |
| Store redirect | `store.DEFAULT_TRACKING_ROOT = _REPO_ROOT / "backend" / "var" / "mlruns"`, `_REPO_ROOT` derived from `Path(__file__).resolve().parents[4]` (repo-anchored, JD fix round 1 FIX-1 — a plain `Path("backend/var/mlruns").absolute()` resolves against the caller's cwd, silently writing outside `backend/var/` when invoked from elsewhere); `tracking_uri(root)` returns `Path(root).absolute().as_uri()`; `configure_tracking(root)` calls `mlflow.set_tracking_uri()` explicitly (still exported as a standalone convenience, no longer called by `log_candidate_run()` itself — see "MLflow client binding" below) | `MLFLOW_TRACKING_URI` env var | Programmatic and deterministic; no ambient env dependence; follows `process.DEFAULT_JOBS_ROOT` relative-default-made-absolute precedent. Never configured at import time. `.gitignore:51` (`backend/var/`) covers it — confirmed |
| MLflow client binding | `logger.log_candidate_run()` builds `MlflowClient(tracking_uri=tracking_uri(tracking_root))` and issues every operation (experiment resolution, `create_run`, `log_batch`, `log_artifact`, `set_terminated`) through that explicit client — never the ambient-global fluent `mlflow.start_run`/`log_params`/`log_metrics`/`set_tags`/`log_text` API (JD fix round 1 FIX-5) | fluent `mlflow.start_run()` + module-global `mlflow.set_tracking_uri()` | The original fluent implementation bound `MlflowClient()` to whatever the ambient global tracking URI happened to be at call time — a latent cross-test/concurrency leak if two calls with different `tracking_root`s interleave. The client-bound rewrite makes each call self-contained; `MLFLOW_ALLOW_FILE_STORE` `setdefault` remains the one unavoidable process-global touch (mlflow's own file-store opt-in gate) |
| Verbatim artifacts | Every `*_json` column (now including `candidate.params_json`, JD fix round 1 FIX-4) logged via a byte-exact local-temp-file (`newline=""`) + `MlflowClient.log_artifact()` (JD fix round 1 FIX-6) | `mlflow.log_dict`; plain `mlflow.log_text` | `log_dict` re-serializes and would break the VERBATIM byte discipline; plain `mlflow.log_text` opens its temp file with DEFAULT newline translation, which silently corrupts embedded `\n` into `\r\n` on Windows for any multi-line `*_json` value — the `newline=""` local write + `log_artifact` upload guarantees stored bytes `== input.encode("utf-8")` exactly |
| Run identity | Caller passes optional `backtest_run_hash: str` (the persisted `backtests.run_hash` / `run_hash()` output) → tag `rtb.run_hash`. Library never hashes anything itself | recomputing hashes in tracking | `run_hash()` needs `BacktestReport + StrategyBinding`, which the records don't carry; passing the existing value reuses the convention without a second scheme |
| Naming | Experiment name = `campaign.campaign_id`; run name = `candidate.candidate_id`; tags `rtb.strategy_id`, `rtb.candidate_state` (JD fix round 1 FIX-8), `rtb.run_hash`, optional `rtb.code_sha256` | per-gate runs | 1 run/candidate, 1 experiment/campaign (proposal decision); stable text ids, never DB integer PKs (manifest precedent); `rtb.candidate_state` makes the candidate's terminal state (e.g. `APPROVED_FOR_DEMO`) directly browsable from the run |
| Candidate params | `run_params()` parses `candidate.params_json` and adds each top-level scalar entry as a namespaced `param.<key>` (non-scalar/over-long values skipped, JD fix round 1 FIX-4) | leaving `params_json` unparsed | Previously `params_json` appeared nowhere in the run when `code_sha256` was omitted (no manifest artifact either); scalar params plus the always-logged verbatim `evidence/candidate_params.json` artifact together guarantee full-fidelity, browsable coverage |
| Monte-Carlo metric hygiene | `run_metrics()`'s `mc.*` unpack loop skips `_MC_RESERVED_METRIC_KEYS` (`passed`, `real_max_drawdown` — already fixed above the loop) and `_MC_IDENTITY_CONFIG_KEYS` (`seed`, `n_simulations` — identity/config, not measurements) (JD fix round 1 FIX-7) | logging every numeric `result_json` field unconditionally | Metrics are for numeric measurements; `seed`/`n_simulations` are simulation identity/config and remain fully recoverable from the byte-verbatim `evidence/monte_carlo_result.json` artifact instead |
| Manifest artifact | When `code_sha256` given, log `canonical_manifest_json(build_manifest(...))` via the same byte-exact `log_artifact` path as verbatim artifacts, as `manifest.json` | rebuilding a snapshot shape | `build_manifest`/`canonical_manifest_json` are PURE (no DB/clock/mutation) — legal imports; artifact bytes re-hash to `package_sha256` |
| mlflow dep | `mlflow>=3.1` in `[project.dependencies]` | upper bound, dev-extra | Lower-bound-only matches every existing dep; cp314 wheels verified in explore; heavy transitives (scipy/sklearn/pyarrow) are install-weight only |
| Demo driver | `backend/tests/test_tracking_demo.py`: reusable `drive_candidate_to_approved()` chaining the REAL gates via duplicated fake-runner helpers (per `test_campaign_integration.py`'s no-cross-import convention); pytest path uses `tmp_path` store (CI-safe, runs by default); `if __name__ == "__main__":` entry runs the same driver into `backend/var/mlruns/` via standalone `pytest.MonkeyPatch()` for manual `mlflow ui` inspection; computes a REAL `rtb.storage.ingest.run_hash()` from the fake backtest's actual `BacktestReport` + a `StrategyBinding`, passed as `backtest_run_hash` (JD fix round 1, demo run_hash coverage) | script in src, mark-gated test; fabricated run-hash string | Src must not contain fakes; no real terminal needed so no marker; one driver serves CI and manual demo; genuine-data `run_hash()` coverage complements the fabricated `'b' * 64` used by the plain unit test |

## Data Flow

    gates (unchanged) ──return──> frozen records ──> translate.py (pure dicts)
                                                          │
    store.configure_tracking(root) ──uri──> logger.log_candidate_run ──> file store
                                                          │              backend/var/mlruns/ (or tmp)

Mapping: params = identity + candidate scalars (`complexity_score` via `repr()`, ints native, browse-only parse of `params_json`); metrics = floats + `passed` as 0.0/1.0, namespaced `oos.*`/`wf.*`/`sens.*`/`mc.*` (incl. read-only `json.loads(result_json)` → all `MonteCarloResult.to_dict()` floats); artifacts = verbatim `*_json` columns under `evidence/` + `manifest.json`.

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/tracking/__init__.py` | Create | Public API re-exports |
| `backend/src/rtb/tracking/store.py` | Create | `DEFAULT_TRACKING_ROOT`, `tracking_uri()`, `configure_tracking()` |
| `backend/src/rtb/tracking/translate.py` | Create | Pure: `run_params()`, `run_metrics()`, `run_tags()`, `verbatim_artifacts()` |
| `backend/src/rtb/tracking/logger.py` | Create | `log_candidate_run()` — the only mlflow-calling module |
| `backend/tests/test_tracking.py` | Create | Unit + hygiene tests |
| `backend/tests/test_tracking_demo.py` | Create | Demo driver + E2E test |
| `pyproject.toml` | Modify | Add `mlflow>=3.1` |

## Interfaces / Contracts

```python
def log_candidate_run(
    *, strategy: Strategy, campaign: Campaign, candidate: Candidate,
    oos: OOSResult, walk_forward: WalkForwardResultRecord,
    sensitivity: SensitivityResultRecord, monte_carlo: MonteCarloResultRecord,
    code_sha256: str | None = None, backtest_run_hash: str | None = None,
    tracking_root: str | Path = DEFAULT_TRACKING_ROOT,
) -> str:  # MLflow run_id
```

Side-effect freedom: all inputs are `frozen=True, slots=True` dataclasses (structural immutability); translation does read-only `json.loads`; no module-level mutable state; the only writes are MLflow's own, confined under `tracking_root` inside a `mlflow.start_run()` context.

## Testing Strategy

| Layer | What | Approach |
|---|---|---|
| Unit | `tracking_uri` absolute file-URI; default ends `backend/var/mlruns` (no write) | pure assertions |
| Unit | params/metrics/tags/artifacts for known fixture records | tmp store; read back via `MlflowClient`; artifact bytes `==` input strings (byte-equal proves VERBATIM) |
| Unit | No input mutation; no `./mlruns` or `backend/var/mlruns` created during tests | snapshot equality + cwd guard |
| Hygiene | `rtb/tracking/*.py` static import allowlist: stdlib, `mlflow`, `rtb.storage.{campaigns,repositories}`, `rtb.campaign.manifest`, `rtb.robustness.models` — no gate/machine/service/pipeline/mt5client | regex scan, mirrors `test_permissions.py` style |
| E2E | Real gate chain → `log_candidate_run` → read-back asserts | demo driver on `tmp_path` |

Existing safety source-scan (`test_permissions.py` rglob) auto-covers the new package.

## Threat Matrix

N/A — no routing, shell, subprocess, VCS/PR automation, executable-file classification, or process-integration boundary. MLflow file store writes only.

## Migration / Rollout

No migration. No schema, golden-hash, or `Capability` change. Rollback = delete package + tests + dep line + `backend/var/mlruns/`.

## Known Limitations / Follow-ups

Confirmed but out of scope for JD fix round 1 (documented here per that
round's disposition, not implemented):

- **Idempotency/dedup.** Re-logging the same candidate creates a
  duplicate MLflow run (`log_candidate_run()` always calls
  `client.create_run()`, never checks for an existing run with the same
  `rtb.run_hash`/`candidate_id`). A future orchestrator wiring this into
  a live pipeline would need its own dedup layer (e.g. search by tag
  before logging) — this library intentionally stays a thin, stateless
  translator.
- **`mlflow` vs `mlflow-skinny`.** The full `mlflow` package (not
  `mlflow-skinny`) is the current dependency, pulling in heavier
  transitives (scipy/sklearn/pyarrow) purely for install weight — the
  `mlflow ui` inspection workflow this design leans on needs the full
  package. A future dependency-reduction pass could revisit this if the
  UI requirement is dropped or moved to a separate tool invocation.

## Open Questions

None.
