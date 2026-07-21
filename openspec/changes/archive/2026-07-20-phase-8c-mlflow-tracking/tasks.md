# Tasks: Phase 8c — MLflow Experiment Tracking (Non-Invasive Observer Library)

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | ~320-380 (4 new src files ~140, 2 new test files ~180, pyproject +1) |
| 400-line budget risk | Medium |
| Chained PRs recommended | No |
| Suggested split | Single PR |
| Delivery strategy | auto-chain |
| Chain strategy | stacked-to-main |

Decision needed before apply: No
Chained PRs recommended: No
Chain strategy: stacked-to-main
400-line budget risk: Medium

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | `rtb.tracking` package + full test suite + `mlflow` dep | PR 1 | `./.venv/Scripts/python.exe -m pytest backend/tests/test_tracking.py backend/tests/test_tracking_demo.py -q` | `./.venv/Scripts/python.exe backend/tests/test_tracking_demo.py` (writes `backend/var/mlruns/`, inspect via `mlflow ui --backend-store-uri file:backend/var/mlruns`) | Delete `backend/src/rtb/tracking/`, both test files, the `mlflow` line in `pyproject.toml`, and `backend/var/mlruns/` |

## Phase 1: Foundation

- [x] 1.1 Add `mlflow>=3.1` to `[project.dependencies]` in `pyproject.toml` (alphabetical slot after `mcp`, before `numpy`).
- [x] 1.2 Create `backend/src/rtb/tracking/__init__.py` re-exporting `configure_tracking`, `tracking_uri`, `DEFAULT_TRACKING_ROOT`, `log_candidate_run`.
- [x] 1.3 Create `backend/src/rtb/tracking/store.py`: `DEFAULT_TRACKING_ROOT = Path("backend/var/mlruns")`; `tracking_uri(root) -> str` returns `Path(root).absolute().as_uri()`; `configure_tracking(root=DEFAULT_TRACKING_ROOT) -> None` calls `mlflow.set_tracking_uri(tracking_uri(root))`. No call at import time.

## Phase 2: Pure Translation (RED then GREEN)

- [x] 2.1 RED — `backend/tests/test_tracking.py`: assert `tracking_uri(DEFAULT_TRACKING_ROOT)` is an absolute `file://` URI ending in `backend/var/mlruns` (module import must not create the directory).
- [x] 2.2 GREEN — confirm 1.3 satisfies 2.1; add stdlib-only assertions (no mlflow import needed for this test).
- [x] 2.3 RED — `test_tracking.py`: assert `translate.run_params(strategy, campaign, candidate)` returns identity fields + candidate scalars (ints native, `complexity_score` via `repr()`) matching fixture values.
- [x] 2.4 GREEN — create `backend/src/rtb/tracking/translate.py` (no `mlflow` import): `run_params()`, `run_metrics()`, `run_tags()`, `verbatim_artifacts()` mirroring `build_manifest()`'s field mapping; `run_metrics()` namespaces `oos.*`/`wf.*`/`sens.*`/`mc.*` (mc.* from read-only `json.loads(monte_carlo.result_json)`), floats + `passed` as 0.0/1.0.
- [x] 2.5 RED — `test_tracking.py`: assert `translate.verbatim_artifacts(...)` returns each `*_json` column as the exact input string (byte `==`), never re-serialized.
- [x] 2.6 GREEN — confirm 2.4 satisfies 2.5.
- [x] 2.7 RED — `test_tracking.py`: assert calling every `translate.*` function does not mutate the input `Strategy`/`Campaign`/`Candidate`/evidence-record objects (snapshot-equality before/after).
- [x] 2.8 GREEN — confirm pure functions in 2.4 satisfy 2.7 (no in-place edits, only reads).
- [x] 2.9 RED — `test_tracking.py`: hygiene/structural test — static import scan of `backend/src/rtb/tracking/*.py` allowing only stdlib, `mlflow`, `rtb.storage.{campaigns,repositories}`, `rtb.campaign.manifest`, `rtb.robustness.models`; fail on any gate/machine/service/pipeline/mt5client import (mirror `test_permissions.py` regex-scan style); assert `translate.py` specifically imports no `mlflow`.
- [x] 2.10 GREEN — confirm 2.4's translate.py import set satisfies 2.9.

## Phase 3: Logger + Store Integration (RED then GREEN)

- [x] 3.1 RED — `test_tracking.py`: using a `tmp_path` store via `configure_tracking(tmp_path)`, call `logger.log_candidate_run(...)` with fixture `Strategy`/`Campaign`/`Candidate`/`OOSResult`/`WalkForwardResultRecord`/`SensitivityResultRecord`/`MonteCarloResultRecord`; read back via `mlflow.tracking.MlflowClient` and assert one run under one experiment named `campaign.campaign_id`, run name `candidate.candidate_id`, tags `rtb.strategy_id`/`rtb.run_hash`/optional `rtb.code_sha256` present.
- [x] 3.2 GREEN — create `backend/src/rtb/tracking/logger.py`: `log_candidate_run(*, strategy, campaign, candidate, oos, walk_forward, sensitivity, monte_carlo, code_sha256=None, backtest_run_hash=None, tracking_root=DEFAULT_TRACKING_ROOT) -> str`; calls `configure_tracking(tracking_root)`, resolves/creates experiment by `campaign.campaign_id`, opens `mlflow.start_run(run_name=candidate.candidate_id)`, logs `translate.run_params/run_metrics/run_tags`, logs `verbatim_artifacts()` entries and `manifest.json` (when `code_sha256` given) via `mlflow.log_text` — never `log_dict`.
- [x] 3.3 RED — `test_tracking.py`: read-back byte-equality test — fetch each logged `*_json` artifact from the tmp store and assert it equals the original input string byte-for-byte (proves `log_text`, catches an accidental `log_dict` regression).
- [x] 3.4 GREEN — confirm 3.2 satisfies 3.3.
- [x] 3.5 RED — `test_tracking.py`: assert no `./mlruns` (repo-root-relative) and no `backend/var/mlruns` directory is created anywhere during the full `test_tracking.py` run (cwd guard — every test must configure a `tmp_path` store).
- [x] 3.6 GREEN — audit all tests in `test_tracking.py` to confirm each passes an explicit `tmp_path`-derived `tracking_root`; fix any test that omits it.

## Phase 4: Demo Driver (E2E)

- [x] 4.1 RED — `backend/tests/test_tracking_demo.py`: define `drive_candidate_to_approved(tmp_path) -> str` (returns run_id) duplicating the fake-runner helpers from `test_campaign_integration.py` (no cross-import, per its convention) to chain real gates (`rtb.campaign`, `rtb.robustness`, `rtb.walkforward`, `rtb.sensitivity`) to `APPROVED_FOR_DEMO`, then call `logger.log_candidate_run(..., tracking_root=tmp_path)`.
- [x] 4.2 GREEN — implement the driver; add `test_demo_driver_logs_full_chain(tmp_path)` calling it and asserting via `MlflowClient` that the run holds identity, all four evidence sub-records' metrics, and the manifest artifact.
- [x] 4.3 Add `if __name__ == "__main__":` entry to `test_tracking_demo.py` that runs the same driver against `backend/var/mlruns/` (via `pytest.MonkeyPatch()`-based `tracking_root` override) for manual `mlflow ui --backend-store-uri file:backend/var/mlruns` inspection — never executed by pytest's default collection path.

## Phase 5: Verification & Cleanup

- [x] 5.1 Run full suite: `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` — must be green. (1314 passed, 1 deselected)
- [x] 5.2 Run `ruff check backend/src/rtb/tracking backend/tests/test_tracking.py backend/tests/test_tracking_demo.py` — must be clean. (All checks passed)
- [x] 5.3 Confirm zero diffs in `rtb.campaign`, `rtb.robustness`, `rtb.walkforward`, `rtb.sensitivity`, `rtb.tester` (`git diff --stat` limited to those paths). (empty diff, confirmed)
- [x] 5.4 Confirm `test_permissions.py`'s whole-tree source-scan and any golden-hash tests still pass unmodified (no forbidden trade symbol picked up in `rtb/tracking/`). (part of the 1314 green suite)
- [x] 5.5 Record final changed-line count (`git diff --stat`) against the 400-line budget; note actual vs. forecast. (actual: 1153 lines added across 7 files vs. forecast ~320-380 — exceeded Medium-risk forecast by ~3x; delivered as 2 stacked commits on `main` instead of 1: commit `4ea303a` (733 lines: library + unit tests) and commit `65130c1` (420 lines: demo driver), each an independently green, self-contained slice)
