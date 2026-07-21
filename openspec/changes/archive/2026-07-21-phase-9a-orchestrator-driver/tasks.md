# Tasks: Phase 9a — Single-Candidate Orchestrator Driver

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | ~650-750 (2 packages of new source + 3 test files + scan-coverage class + ROADMAP note) |
| 400-line budget risk | High |
| Chained PRs recommended | Yes |
| Suggested split | PR 1 (driver core) -> PR 2 (integration + safety + gated-live) |
| Delivery strategy | auto-chain |
| Chain strategy | stacked-to-main |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

**SAFETY-CRITICAL note**: this change touches `rtb.orchestrator`'s only spawn
path into the tester. Regardless of the line-count outcome above, review is
FULL Judgment Day + 4R (`review-risk`, `review-resilience`, `review-readability`,
`review-reliability`) on both PRs — the size-based lens table does not reduce
this.

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | Driver core: models, retry classification, state-dispatch loop, unit tests over fakes | PR 1 | `pytest backend/tests/test_orchestrator_driver.py -q` | N/A — no real terminal touched in PR1; fakes only | `backend/src/rtb/orchestrator/`, `backend/tests/test_orchestrator_driver.py` deletable as a unit |
| 2 | E2E integration, structural-scan coverage, gated live E2E, ROADMAP note | PR 2 | `pytest backend/tests/test_orchestrator_integration.py backend/tests/test_permissions.py -q` | `pytest -m real_terminal backend/tests/test_orchestrator_live_e2e.py` (skipped by default; requires a real research terminal) | `backend/tests/test_orchestrator_integration.py`, `test_orchestrator_live_e2e.py`, the added `test_permissions.py` class, and the ROADMAP line are independently revertible without touching PR1 |

## Phase 1: PR1 — Models, Errors, Retry Policy (RED first)

- [x] 1.1 Create `backend/src/rtb/orchestrator/__init__.py` (empty package marker).
- [x] 1.2 Create `backend/src/rtb/orchestrator/errors.py`: `OrchestratorError`, `UnsupportedEntryStateError`, `InputBindingError`.
- [x] 1.3 Write RED test in `backend/tests/test_orchestrator_driver.py`: `run_candidate_pipeline()` on a candidate with `state` outside `{SMOKE_TEST_PASSED..MONTE_CARLO_PASSED}` raises `UnsupportedEntryStateError`, no mutation, no transition-log row.
- [x] 1.4 Create `backend/src/rtb/orchestrator/models.py`: `OutcomeKind` (`APPROVED`/`REJECTED_BY_GATE`/`INCONCLUSIVE`), `PipelineOutcome` (frozen, slots — `kind`, `final_state`, `oos_backtest_id`, `stopped_at`, `failure`, `attempts`), `RetryPolicy` (frozen, `max_attempts: int = 2`), `CandidateArtifacts`, `PipelineConfigs` (with `oos_criterion` default `default_oos_criterion`), `TesterDeps` (defaults `run_backtest`, `parse_report`).
- [x] 1.5 GREEN: make 1.3 pass via the entry-state guard in `driver.py` (stub loop is fine at this point).

## Phase 2: PR1 — State-Dispatch Loop, Happy-Path Steps

- [x] 2.1 Write RED unit test: candidate at `SMOKE_TEST_PASSED` drives one iteration — fake `run_backtest_fn`/`parse_report_fn` invoked with `from_date=train_start_utc`/`to_date=train_end_utc`, `cwd=jobs_cwd/"insample"`; `ingest_report()` then `record_backtest_result()` called; candidate reaches `BACKTESTED`.
- [x] 2.2 Create `backend/src/rtb/orchestrator/driver.py`: `run_candidate_pipeline()` skeleton — re-read `CandidateRepository.get()` fresh each iteration, dispatch on `candidate.state`, loop until terminal/INCONCLUSIVE. Implement the `SMOKE_TEST_PASSED` branch to satisfy 2.1.
- [x] 2.3 Write RED test + GREEN implementation: `BACKTESTED` branch calls `machine.transition(target_state=OPTIMIZED, reason="optimize:stamp (no optimizer engine; 9b)")`.
- [x] 2.4 Write RED test + GREEN implementation: `OPTIMIZED` branch runs OOS backtest (`cwd=jobs_cwd/"oos"`, dates from `oos_start_utc`/`oos_end_utc`), ingests, calls `record_oos_result(backtest_id=ingest.backtest_id, passed=configs.oos_criterion(report.metrics))`; assert `oos_results.backtest_id` is non-null and equals `ingest.backtest_id`.
- [x] 2.5 Write RED test + GREEN implementation: `OUT_OF_SAMPLE_PASSED` branch builds fold windows via `generate_fold_windows(train_start_utc, oos_start_utc, configs.walk_forward)`, calls real `run_walk_forward(...)`, then `evaluate_walk_forward_gate(..., criterion=walk_forward_criterion_from_config(configs.walk_forward))`.
- [x] 2.6 Write RED test + GREEN implementation: `WALK_FORWARD_PASSED` branch builds `generate_perturbation_grid(params, configs.sensitivity)`, calls real `run_sensitivity(...)`, then `evaluate_sensitivity_gate(..., criterion=sensitivity_criterion_from_config(configs.sensitivity))`.
- [x] 2.7 Write RED test + GREEN implementation: `SENSITIVITY_PASSED` branch reads `OOSResultRepository(conn).get(campaign.id)`, raises `InputBindingError` if `oos is None or oos.candidate_id != candidate.id or oos.backtest_id is None`; else `DealRepository(conn).list_for_backtest(oos.backtest_id)` -> `extract_pnl_series()` -> `run_monte_carlo()` -> `real_dd = BacktestRepository(conn).get(oos.backtest_id).max_drawdown` -> `evaluate_monte_carlo_gate(backtest_id=oos.backtest_id, real_max_drawdown=real_dd, ...)`; seed via `derive_seed(campaign.campaign_id, candidate.candidate_id)` when `configs.monte_carlo.seed is None`.
- [x] 2.8 Write RED test + GREEN implementation: `MONTE_CARLO_PASSED` branch calls `freeze_approved_package()`; loop epilogue maps `APPROVED_FOR_DEMO` -> `PipelineOutcome(APPROVED, oos_backtest_id=...)`.
- [x] 2.9 Write RED test + GREEN implementation: loop epilogue maps a fresh-read `CANDIDATE_REJECTED` state -> `PipelineOutcome(REJECTED_BY_GATE, stopped_at=<step>)` with no further driver action (gate's own rejection stands; no override, no retry, no re-run).

## Phase 3: PR1 — Retry Classification (one RED test per failure branch)

- [x] 3.1 Write RED test: fake tester raises `FoldExecutionError` on first attempt, succeeds on second — driver retries the SAME step once and reaches `WALK_FORWARD_PASSED` (`attempts=2` on the eventual outcome's step, or verified via call count).
- [x] 3.2 Write RED test + GREEN implementation: `RETRYABLE = (FoldExecutionError, GridPointExecutionError, BacktestError, ReportParseError)` retried up to `retry_policy.max_attempts`; exhausted -> `PipelineOutcome(INCONCLUSIVE, failure=repr(exc), attempts=n)`, candidate's persisted state UNCHANGED (re-read and assert equals prior state), never `CANDIDATE_REJECTED`.
- [x] 3.3 Write RED test + GREEN implementation: `NONRETRYABLE_INCONCLUSIVE = (InsufficientFoldTradesError, InsufficientPointTradesError, FoldWindowError, GridSpecError, EmptyInputError, DegradedInputError, InsufficientTradesError, RobustnessError)` raised -> immediate `INCONCLUSIVE` with `attempts=1`, no retry attempted (assert fake call count == 1).
- [x] 3.4 Write RED test + GREEN implementation: an unclassified exception (e.g. `CampaignError` guard refusal, bare `TypeError`) propagates unchanged out of `run_candidate_pipeline()` — not swallowed into `INCONCLUSIVE`, not retried.
- [x] 3.5 Write RED test: determinism — running the pipeline twice from a fresh identical starting DB snapshot with the same fakes/`now_fn`/`configs` produces the same `PipelineOutcome` and equivalent persisted evidence (transition-log rows, `oos_results`/`monte_carlo_results` values).

## Phase 4: PR1 — Closing Checklist

- [x] 4.1 Run `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` — full suite green (1372 passed, 1 deselected).
- [x] 4.2 Run `ruff check backend/src/rtb/orchestrator backend/tests/test_orchestrator_driver.py` — clean.
- [x] 4.3 Confirm changed-line count for PR1 and note it in the PR description; confirm no `Capability`/`MODE_CAPABILITIES`/schema/migration file touched. (~1550 added lines across 4 new source files + 1 new test file — above the original ~PR1 share of the 650-750 estimate; noted as a risk in apply-progress/report, no schema/Capability file touched.)
- [x] 4.4 Confirm `@real_terminal`/`mt5live`-marked tests are absent from PR1 (none added yet) and default collection is unaffected.

## Phase 5: PR2 — End-to-End Integration Over Fakes

- [x] 5.1 Write RED integration test in `backend/tests/test_orchestrator_integration.py`: full `SMOKE_TEST_PASSED` -> `APPROVED_FOR_DEMO` chain via one `run_candidate_pipeline()` call, driven by the same fake-tester DI contract as `test_campaign_integration.py` (`FakeCompileRunner`/`FakeBacktestRunner`, real `run_research_pipeline()`); assert outcome `APPROVED`. **Deviation**: implemented against the `TesterDeps.run_backtest_fn`/`parse_report_fn` seam directly (same fake-tester DI contract layer PR1's unit tests use, and the exact layer the design's own Testing Strategy table calls "Same fakes") rather than the ProcessRunner-level `FakeCompileRunner`/`FakeBacktestRunner` + real HTML parsing — the checked-in `real_backtest_report.htm` fixture those classes produce is a genuine capture with `total_net_profit=-5.06`/1 trade, which cannot be reused across every IS/OOS/WF-fold/sensitivity-point call in one happy path without failing every downstream min-trades/profitability gate. `run_walk_forward()`/`run_sensitivity()`/`run_monte_carlo()` are still exercised as REAL runners/engine; only the report-generation/HTML-parsing layer is faked, exactly as in PR1.
- [x] 5.2 Assert `oos_results.backtest_id` and `monte_carlo_results.backtest_id` are both non-null and equal to the same ingested OOS report's id (not fabricated, not a foreign id).
- [x] 5.3 Assert the persisted Monte Carlo evidence's PnL series traces to `DealRepository(conn).list_for_backtest(oos.backtest_id)` — real ingested OOS deals, never a synthetic series.
- [x] 5.4 Assert the transition log for the campaign shows all 10 real-evidence transitions in order (`GENERATED`...`APPROVED_FOR_DEMO`), same shape as `test_campaign_integration.py::test_full_happy_path`, but produced entirely by the driver loop, not by hand-sequenced calls.
- [x] 5.5 Write RED integration test: gate-FAIL path — real walk-forward fold results fail the configured criterion; assert driver returns `REJECTED_BY_GATE`, candidate is `CANDIDATE_REJECTED`, campaign is `CAMPAIGN_REJECTED`, and no retry/re-run of the gate occurred (fake call count == 1 attempt's worth of folds for that step).
- [x] 5.6 Write RED integration test: retried-then-succeeding fold — fake `run_backtest_fn` raises `BacktestError` (wrapped to `FoldExecutionError` by the real `run_walk_forward()`) once during walk-forward, succeeds on retry; driver reaches `APPROVED` (proceeding past `WALK_FORWARD_PASSED`).
- [x] 5.7 Write RED integration test: exhausted-retry INCONCLUSIVE — fake `run_backtest_fn` always raises a `RETRYABLE` error during walk-forward; assert outcome `INCONCLUSIVE`, candidate's persisted `state` is UNCHANGED (still `OUT_OF_SAMPLE_PASSED`), never `CANDIDATE_REJECTED`.
- [x] 5.8 Write RED integration test: resume-on-restart idempotency — drive candidate to `OUT_OF_SAMPLE_PASSED` via hand-sequenced sanctioned calls (the driver's own real entry-state mechanism, no hidden stop-early flag), directly prove `ingest_report()` for the SAME OOS report returns `created=False` with the SAME `backtest_id` on re-ingest, then invoke `run_candidate_pipeline()` from that entry state; assert the OOS backtest is not re-run (fake call count == walk-forward + sensitivity calls only) and the driver proceeds onward to `APPROVED`.

## Phase 6: PR2 — Structural Safety Coverage

- [x] 6.1 Add `TestOrchestratorModuleCoveredByStructuralScan` to `backend/tests/test_permissions.py`, mirroring `TestAuditModuleCoveredByStructuralScan`/`TestApiModuleCoveredByStructuralScan`/`TestPortfolioModuleCoveredByStructuralScan`: assert expected `rtb/orchestrator/{__init__,errors,models,driver}.py` files are a subset of `_scan_target_py_files(_REPO_RTB_SRC)`.
- [x] 6.2 In the same test class, assert no `_FORBIDDEN_MT5_PATTERNS` match under `rtb/orchestrator/`.
- [x] 6.3 Add an additional assertion in the same class: no `import subprocess` / `from subprocess` anywhere under `rtb/orchestrator/`.
- [x] 6.4 Add an assertion (or reuse an existing whole-tree check) that `rtb.orchestrator` reaches the tester ONLY through `run_backtest`/`run_research_pipeline`/`run_walk_forward`/`run_sensitivity` — i.e. it never imports `rtb.tester.process` directly for spawning outside those entry points.

## Phase 7: PR2 — Gated Live E2E and Docs

- [x] 7.1 Create `backend/tests/test_orchestrator_live_e2e.py`: one test marked `@pytest.mark.real_terminal`, running `run_candidate_pipeline()` against a real research terminal end-to-end; confirm the marker is already registered in `pyproject.toml` and excluded via `addopts`.
- [x] 7.2 Update `docs/ROADMAP.md`: mark Phase 9a status, note the input-binding gap is closed by `rtb.orchestrator`, and that the live E2E test remains gated/unexecuted in this environment.

## Phase 8: PR2 — Closing Checklist

- [x] 8.1 Run `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` — full suite green (1382 passed, 2 deselected), confirm `@real_terminal`/`mt5live` tests are deselected by default.
- [x] 8.2 Run `ruff check backend/src/rtb/orchestrator backend/tests/test_orchestrator_integration.py backend/tests/test_orchestrator_live_e2e.py backend/tests/test_permissions.py` — clean.
- [x] 8.3 Confirm changed-line count for PR2 and note it in the PR description. (~663 added lines in 2 new test files + ~132 net lines across `test_permissions.py`/`ROADMAP.md` — again above the original PR2 share of the 650-750 whole-change estimate; same noted risk as PR1.)
- [x] 8.4 Re-run the structural-scan test class (6.1-6.4) and confirm golden-hash/scan tests are green; confirm no `Capability`/`MODE_CAPABILITIES`/schema/migration file touched anywhere in the stack.
