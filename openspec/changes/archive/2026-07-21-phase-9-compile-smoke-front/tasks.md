# Tasks: Phase 9 — Compile + Smoke-Test Pipeline Front

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | ~340-420 (incl. mechanical `PipelineConfigs` test touch-ups) |
| 400-line budget risk | Medium |
| Chained PRs recommended | No |
| Suggested split | Single PR |
| Delivery strategy | ask-on-risk |
| Chain strategy | pending |

Decision needed before apply: Yes
Chained PRs recommended: No
Chain strategy: pending
400-line budget risk: Medium

`PipelineConfigs.smoke` is REQUIRED (no default) — every existing test/call site constructing `PipelineConfigs` needs one added `smoke=SmokeConfig(window_days=...)` line. This is mechanical (1 line/site) but fans out across most orchestrator-driver test modules from 9a/9b, which is the main line-count risk driver alongside the new `test_orchestrator_driver_front.py` file.

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | Whole front-wiring slice (tasks 1-6 below) as one PR | PR 1 | `./.venv/Scripts/python.exe -m pytest backend/tests/test_orchestrator_driver_front.py backend/tests/test_tester_compile.py backend/tests/test_campaign_pipeline.py -q` | `@pytest.mark.mt5live` gated live GENERATED→SMOKE_TEST_PASSED run (N/A in CI; run manually against a real research terminal only) | Revert the single PR; no schema/migration touched, `COMPILED`/`SMOKE_TEST_PASSED` remain plain pre-existing edges |

## Phase 1: Tester error split

- [x] 1.1 `backend/src/rtb/tester/errors.py`: add `class CompileLaunchError(CompileError):` directly after `CompileError`, docstring stating it is raised on MetaEditor launch/timeout only (never on a log-reported compile failure); add to `__all__`.
- [x] 1.2 `backend/src/rtb/tester/compile.py` (~224-232): change `raise CompileError(...) from exc` in the `except ProcessLaunchError` fold to `raise CompileLaunchError(...) from exc`, same message. Leave the log-missing/artifact-missing `CompileError` raises (~234+) and the guarded `process.launch()` choke point UNCHANGED.
- [x] 1.3 **MUST-VERIFY (safety)**: `compile_ea()` still spawns exclusively via `process.launch()` with the existing guarded `ApprovedTarget`/`check_exit_code=False` contract — no new spawn call, no new import.
- [x] 1.4 `backend/tests/test_tester_compile.py` (or existing compile test module): add unit test — fake `ProcessRunner` raising `ProcessLaunchError` (timeout/non-zero) → `compile_ea()` raises `CompileLaunchError`, `isinstance(exc, CompileError)` still true; separate test — missing log / missing `.ex5` artifact → still raises base `CompileError`.

## Phase 2: Campaign boundary writers

- [x] 2.1 `backend/src/rtb/campaign/pipeline.py`: add `record_compile_result(conn, *, campaign, candidate, usage, now_utc, ex5_path: Path | None = None, failure: str | None = None, reason="") -> Candidate`, mirroring `record_backtest_result` (pipeline.py:63) — exactly one of `ex5_path`/`failure` else `TypeError`; `ex5_path` must be `Path` (`TypeError` otherwise) → `transition(target=COMPILED, reason=reason or f"compile:ok:{ex5_path.name}")`; `failure` → `transition(target=CANDIDATE_REJECTED, reason=reason or "compile:rejected:" + failure[:500])`.
- [x] 2.2 `backend/src/rtb/campaign/pipeline.py`: add `record_smoke_result(conn, *, campaign, candidate, usage, report: BacktestReport, min_smoke_trades: int, now_utc, reason="") -> Candidate` — `isinstance(report, BacktestReport)` check (`TypeError` otherwise, mirrors `record_backtest_result`); `passed = report.metrics.total_trades >= min_smoke_trades` (writer-decided from the real report, not a flag); target `SMOKE_TEST_PASSED` else `CANDIDATE_REJECTED`; default reason `f"smoke:{{passed|rejected}}:trades={{n}}:min={{m}}"`. Do NOT call `ingest_report()`.
- [x] 2.3 `backend/tests/test_campaign_pipeline.py`: unit tests for both writers — exactly-one-of enforcement, `TypeError` on non-`Path`/non-`BacktestReport`, resulting `transition_log` target + reason string content, success/failure paths for each.

## Phase 3: Orchestrator config/artifacts

- [x] 3.1 `backend/src/rtb/orchestrator/models.py`: add `mq5_path: Path | None = None` to `CandidateArtifacts`, appended after `backtest_kwargs`.
- [x] 3.2 `backend/src/rtb/orchestrator/models.py`: add `SmokeConfig` frozen/slotted dataclass — `window_days: int`, `min_smoke_trades: int = 1`; `__post_init__` raises `OrchestratorError` unless both `>= 1` (mirror `RetryPolicy`, models.py:141).
- [x] 3.3 `backend/src/rtb/orchestrator/models.py`: add `smoke: SmokeConfig` (REQUIRED, no default) to `PipelineConfigs`, placed after `optimization`, before defaulted `oos_criterion`.
- [x] 3.4 `backend/src/rtb/orchestrator/models.py`: add `compile_ea_fn: CompileFn = compile_ea` to `TesterDeps` (`CompileFn = Callable[..., Path]`), same seam pattern as `run_backtest_fn`/`parse_report_fn`; add `RETRYABLE += (CompileLaunchError,)` (models.py:205).
- [x] 3.5 Mechanical: update every existing `PipelineConfigs(...)` construction site (test fixtures/helpers from 9a/9b) to pass `smoke=SmokeConfig(window_days=<n>)`. Grep `PipelineConfigs(` across `backend/tests/` and `backend/src/rtb/` first to enumerate exact call sites before editing.
- [x] 3.6 `backend/tests/test_orchestrator_models.py` (or equivalent): unit test `SmokeConfig.__post_init__` fail-closed on `window_days < 1` and `min_smoke_trades < 1`. (Implemented in `test_orchestrator_driver_front.py`; deviation: per explicit apply-time instruction the fail-closed boundary is `window_days <= 0` / `min_smoke_trades < 0`, so `min_smoke_trades == 0` is accepted — see Deviations.)

## Phase 4: Driver steps

- [x] 4.1 `backend/src/rtb/orchestrator/driver.py`: extend `_ENTRY_STATES` (driver.py:128) with `{GENERATED, COMPILED}`; update the entry-state docstring/error text and `orchestrator/errors.py`'s `UnsupportedEntryStateError` docstring accordingly.
- [x] 4.2 `backend/src/rtb/orchestrator/driver.py`: add `_step_generated(conn, *, approved, campaign, candidate, artifacts, usage, now_fn, deps)` — `artifacts.mq5_path is None` → raise `InputBindingError` (propagates, mirrors driver.py:470); `artifacts.mq5_path.with_suffix(".ex5") != artifacts.ex5_path` → `InputBindingError`; `cwd = artifacts.jobs_cwd / "compile"` if `jobs_cwd` set else `None`; call `deps.compile_ea_fn(approved, artifacts.mq5_path, cwd=cwd)`; `except CompileLaunchError: raise` (surfaces to `_run_with_retry` → RETRYABLE); `except CompileError as exc:` call `record_compile_result(..., failure=repr(exc))` and return; on success call `record_compile_result(..., ex5_path=produced)`.
- [x] 4.3 `backend/src/rtb/orchestrator/driver.py`: add `_step_compiled(conn, *, approved, campaign, candidate, params, artifacts, configs, usage, now_fn, deps)` — `from_date = _parse_date(campaign.train_start_utc)`; `to_date = min(from_date + timedelta(days=configs.smoke.window_days), _parse_date(campaign.train_end_utc))` (pure date arithmetic, no `now_fn`; clamp guarantees the window is always a prefix of the in-sample train window, never OOS); call `deps.run_backtest_fn(approved, artifacts.ex5_path, symbol=..., period=..., from_date=..., to_date=..., inputs=params, cwd=artifacts.jobs_cwd / "smoke", **artifacts.backtest_kwargs)`; `report = deps.parse_report_fn(report_path)`; call `record_smoke_result(conn, campaign=campaign, candidate=candidate, usage=usage, report=report, min_smoke_trades=configs.smoke.min_smoke_trades, now_utc=now_fn())`. Do NOT call `ingest_report()`.
- [x] 4.4 `backend/src/rtb/orchestrator/driver.py`: add two new dispatch arms (mirroring the existing `_run_with_retry(...)` call pattern at driver.py:634 etc.) before the `SMOKE_TEST_PASSED` arm, wired for `GENERATED`/`COMPILED`, resolving `params` via the existing `_resolve_effective_params` helper (original `params_json` at these two entry states).
- [x] 4.5 **MUST-VERIFY (safety)**: no dispatch arm, step, or seam mints an `ApprovedTarget` or imports `subprocess`/spawn primitives directly; every compile call goes through `deps.compile_ea_fn` → `compile_ea()` → guarded `process.launch()`.

## Phase 5: Tests

- [x] 5.1 `backend/tests/test_orchestrator_driver_front.py` (new): unit test `_step_generated` — compile success → `COMPILED`; `CompileError` (log-reported) → `CANDIDATE_REJECTED` via `REJECTED_BY_GATE` observed on loop re-read; `CompileLaunchError` → bounded retry → `INCONCLUSIVE`, state unchanged, attempts counted.
- [x] 5.2 Same file: unit test `_step_compiled` — smoke pass (`trades >= min_smoke_trades`) → `SMOKE_TEST_PASSED`; dud smoke (`trades < min_smoke_trades`) → `CANDIDATE_REJECTED`; execution hiccup (`BacktestError`/`ReportParseError`) → `INCONCLUSIVE`.
- [x] 5.3 Same file: smoke-window assertion — fake `run_backtest_fn` records its `from_date`/`to_date` args; assert the window is a clamped prefix of `train_start_utc..train_end_utc` and never extends into or past `train_end_utc` (never OOS).
- [x] 5.4 Same file: `mq5_path=None` at `GENERATED` entry → `InputBindingError`; suffix mismatch (`mq5_path.with_suffix(".ex5") != ex5_path`) → `InputBindingError`.
- [x] 5.5 Same file: integration test — full `GENERATED -> APPROVED_FOR_DEMO` chain driven end-to-end through `run_candidate_pipeline()` over fakes (`compile_ea_fn`, `run_backtest_fn`, `parse_report_fn`).
- [x] 5.6 Same file: `@pytest.mark.mt5live`-gated test — `GENERATED -> COMPILED -> SMOKE_TEST_PASSED` against a real research terminal (excluded from default `pytest` run per `addopts`).
- [x] 5.7 **MUST-VERIFY (safety)**: run the existing structural source-scan test (forbidden MT5 symbols under `backend/src/rtb/`) and confirm it stays green with no new matches. (Confirmed: `test_tester_structural_guard.py` — 18 passed.)
- [x] 5.8 Run full suite: `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q`. (1513 passed, 4 deselected.)

## Phase 6: Docs

- [x] 6.1 `docs/ROADMAP.md`: update Phase 9 status note — compile + smoke-test front wired (GENERATED→COMPILED→SMOKE_TEST_PASSED live), generation (`IDEA -> GENERATED`) still deferred/product-gated.

## Phase 7: Review

- [ ] 7.1 Run calibrated Judgment Day + `review-risk` + `review-reliability` lenses (hot-path: process-integration/spawn-adjacent diff) over the full slice; iterate corrections to green before merge. (Not run in this apply batch — reserved for the orchestrator's post-apply review step.)
