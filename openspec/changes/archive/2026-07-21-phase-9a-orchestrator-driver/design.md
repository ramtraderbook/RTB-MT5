# Design: Phase 9a — Single-Candidate Orchestrator Driver

## Technical Approach

New `rtb.orchestrator` package: a synchronous, state-dispatched driver loop.
`run_candidate_pipeline()` re-reads the candidate's persisted `state` fresh each
iteration, executes exactly the step that state demands through the existing
sanctioned writer for that edge, and loops until a terminal state or an
INCONCLUSIVE stop. Every gate input is produced by a real runner or read back
from real ingested rows — the driver fabricates nothing. All signatures below
were verified against source.

## Architecture Decisions

| Decision | Choice | Rejected | Rationale |
|---|---|---|---|
| Driver shape | State-dispatch loop keyed on fresh `CandidateRepository.get()` re-read | Linear script of 8 calls | Resume-on-restart falls out for free: persisted `state` IS the progress marker; write-once steps are skipped because their state is already past |
| Entry contract | Accept `state ∈ {SMOKE_TEST_PASSED … MONTE_CARLO_PASSED}`; refuse others with typed `UnsupportedEntryStateError`, no mutation | Driving IDEA→SMOKE_TEST_PASSED stamps too | Those edges carry no evidence to input-bind; generation/compilation truthing is 9b |
| Spawn path | Caller-minted `ApprovedTarget` (from `guard.approve()`) passed in; driver only forwards it to `run_backtest`/`run_walk_forward`/`run_sensitivity` | Driver calls `guard.approve()` itself | `ApprovedTarget` is only mintable via the guard and `process.launch()` re-verifies at spawn; forwarding inherits every guarantee and keeps registry handling out of the driver |
| OOS pass decision | Injectable pure `oos_criterion(BacktestMetrics) -> bool`, default `total_net_profit > 0` | Hardcoded criterion | `record_oos_result(passed=...)` is caller-decided; mirrors the gates' criterion-injection pattern |
| Retry classification | Retry only nondeterministic execution errors; degenerate-data errors are immediate INCONCLUSIVE; guard/invariant errors propagate | Retry everything / swallow everything into INCONCLUSIVE | Retrying deterministic degenerate data (`Insufficient*TradesError`) cannot change the outcome; swallowing `CampaignError`/`TypeError` would mask invariant violations |
| MC drawdown source | `BacktestRepository.get(oos.backtest_id).max_drawdown` | Caller-supplied float | `real_max_drawdown` must trace to the persisted OOS run, not an argument |
| Clock | Injectable `now_fn: Callable[[], str]` (required arg) | Driver reads wall clock | Campaign convention: `now_utc` is always caller-supplied; fakes give byte-identical audit rows |

## Interfaces (`backend/src/rtb/orchestrator/`)

```python
# models.py
class OutcomeKind(StrEnum): APPROVED; REJECTED_BY_GATE; INCONCLUSIVE

@dataclass(frozen=True, slots=True)
class PipelineOutcome:
    kind: OutcomeKind
    final_state: str                 # fresh persisted candidate state
    oos_backtest_id: int | None      # non-null on any path past OOS
    stopped_at: str | None           # step name (REJECTED_BY_GATE / INCONCLUSIVE)
    failure: str | None              # repr(exc) on INCONCLUSIVE
    attempts: int                    # attempts used by the stopping step (1 otherwise)

@dataclass(frozen=True, slots=True)
class RetryPolicy:
    max_attempts: int = 2

RETRYABLE = (FoldExecutionError, GridPointExecutionError, BacktestError, ReportParseError)
NONRETRYABLE_INCONCLUSIVE = (InsufficientFoldTradesError, InsufficientPointTradesError,
    FoldWindowError, GridSpecError, EmptyInputError, DegradedInputError,
    InsufficientTradesError, RobustnessError)
# Everything else (CampaignError guard refusals, TypeError, ValueError,
# sqlite3.IntegrityError, unexpected) PROPAGATES unchanged.

@dataclass(frozen=True, slots=True)
class CandidateArtifacts:  # externally-supplied compiled candidate
    ex5_path: Path; symbol: str; period: str; code_sha256: str
    jobs_cwd: Path | None = None
    backtest_kwargs: Mapping[str, object] = ...  # deposit/timeout/runner/etc.

@dataclass(frozen=True, slots=True)
class PipelineConfigs:
    walk_forward: WalkForwardConfig
    sensitivity: SensitivityConfig
    monte_carlo: MonteCarloConfig            # seed None -> derive_seed()
    oos_criterion: Callable[[BacktestMetrics], bool] = default_oos_criterion

@dataclass(frozen=True, slots=True)
class TesterDeps:  # the existing fake-tester DI seam, forwarded everywhere
    run_backtest_fn: RunBacktestFn = run_backtest
    parse_report_fn: ParseReportFn = parse_report

# driver.py
def run_candidate_pipeline(conn, *, approved: ApprovedTarget, campaign: Campaign,
    candidate: Candidate, strategy: Strategy, artifacts: CandidateArtifacts,
    configs: PipelineConfigs, usage: CampaignUsage, now_fn: Callable[[], str],
    retry_policy: RetryPolicy = RetryPolicy(), deps: TesterDeps = TesterDeps(),
) -> PipelineOutcome
```

`errors.py`: `OrchestratorError`, `UnsupportedEntryStateError`, `InputBindingError`.

## Step Sequence & Data Flow (dispatch on fresh persisted state)

`_d(ts) = date.fromisoformat(ts[:10])`; binding = `StrategyBinding(strategy.strategy_id, strategy.version, strategy.magic_number, artifacts.symbol, artifacts.period)`; `params = json.loads(candidate.params_json)`.

| State | Step (exact verified calls) | Threads forward |
|---|---|---|
| SMOKE_TEST_PASSED | `deps.run_backtest_fn(approved, ex5_path, symbol=, period=, from_date=_d(train_start_utc), to_date=_d(train_end_utc), inputs=params, cwd=jobs_cwd/"insample", **backtest_kwargs)` → `deps.parse_report_fn(path)` → `ingest_report(conn, report, binding, ingested_at_utc=now_fn())` → `record_backtest_result(conn, campaign=, candidate=, usage=, report=report, now_utc=now_fn())` | real `BacktestReport` (isinstance-checked) → BACKTESTED |
| BACKTESTED | `machine.transition(conn, campaign=, candidate=, target_state=OPTIMIZED, now_utc=now_fn(), usage=, reason="optimize:stamp (no optimizer engine; 9b)")` | OPTIMIZED (honest bare stamp) |
| OPTIMIZED | OOS backtest over `[_d(oos_start_utc), _d(oos_end_utc)]` (same call shape, `cwd=jobs_cwd/"oos"`) → parse → `ingest = ingest_report(...)` → `passed = configs.oos_criterion(report.metrics)` → `record_oos_result(conn, campaign=, candidate=, usage=, passed=passed, backtest_id=ingest.backtest_id, metrics_json=<canonical metrics JSON>, now_utc=now_fn())` | **`ingest.backtest_id` → `oos_results.backtest_id` (non-null)** |
| OUT_OF_SAMPLE_PASSED | `windows = generate_fold_windows(train_start_utc, oos_start_utc, configs.walk_forward)` → `run_walk_forward(approved, ex5_path, windows, configs.walk_forward, symbol=, period=, inputs=params, run_backtest_fn=deps.run_backtest_fn, parse_report_fn=deps.parse_report_fn, cwd=jobs_cwd/"wf", **backtest_kwargs)` → `evaluate_walk_forward_gate(conn, campaign=, candidate=, result=, usage=, now_utc=now_fn(), criterion=walk_forward_criterion_from_config(configs.walk_forward))` | real `WalkForwardResult` (never fabricated) |
| WALK_FORWARD_PASSED | `grid = generate_perturbation_grid(params, configs.sensitivity)` → `run_sensitivity(approved, ex5_path, grid, configs.sensitivity, symbol=, period=, from_date=_d(train_start_utc), to_date=_d(train_end_utc), run_backtest_fn=, parse_report_fn=, cwd=jobs_cwd/"sens", **backtest_kwargs)` → `evaluate_sensitivity_gate(conn, campaign=, candidate=, result=, evaluation_from_utc=_d(train_start_utc).isoformat(), evaluation_to_utc=_d(train_end_utc).isoformat(), max_neighbor_profit_degradation=configs.sensitivity.max_neighbor_profit_degradation, usage=, now_utc=now_fn(), criterion=sensitivity_criterion_from_config(configs.sensitivity))` | grid built around candidate's own `params_json` → gate binding passes; same trusted degradation threshold as the runner's aggregation |
| SENSITIVITY_PASSED | `oos = OOSResultRepository(conn).get(campaign.id)`; require `oos and oos.candidate_id == candidate.id and oos.backtest_id is not None` else `InputBindingError` (fail closed, never fabricate) → `deals = DealRepository(conn).list_for_backtest(oos.backtest_id)` → `cfg = replace(configs.monte_carlo, seed=derive_seed(campaign.campaign_id, candidate.candidate_id))` if seed is None → `series = extract_pnl_series(deals, cfg)` → `result = run_monte_carlo(series, cfg)` → `real_dd = BacktestRepository(conn).get(oos.backtest_id).max_drawdown` → `evaluate_monte_carlo_gate(conn, campaign=, candidate=, result=result, real_max_drawdown=real_dd, series=series, config=cfg, usage=, now_utc=now_fn(), backtest_id=oos.backtest_id)` | **MC series from REAL ingested OOS deals; `monte_carlo_results.backtest_id` non-null** |
| MONTE_CARLO_PASSED | `freeze_approved_package(conn, campaign=, candidate=, strategy=strategy, code_sha256=artifacts.code_sha256, usage=, now_utc=now_fn())` | APPROVED_FOR_DEMO |

Loop epilogue per iteration: re-read candidate fresh; `CANDIDATE_REJECTED` →
`PipelineOutcome(REJECTED_BY_GATE, stopped_at=step)` (gate's own persisted
rejection stands — driver has no override path; campaign is now
`CAMPAIGN_REJECTED` and both states are terminal); `APPROVED_FOR_DEMO` →
`APPROVED`.

## Failure/Retry State Machine

1. Gate FAIL (criterion False) is not an exception — the gate atomically
   persists rejection; driver observes the new state → REJECTED_BY_GATE.
2. `RETRYABLE` raised: retry the SAME whole step (attempt counter per step,
   `retry_policy.max_attempts`). Safe because runners/`run_backtest` perform
   zero DB writes and the gate was never reached; `ingest_report()` is
   idempotent by `run_hash` (a crash between ingest and `record_oos_result`
   resumes at OPTIMIZED, re-runs the deterministic OOS backtest, re-ingests to
   `created=False` with the SAME `backtest_id`). Exhausted →
   `PipelineOutcome(INCONCLUSIVE, failure=repr(exc), attempts=n)`; candidate
   left at its prior persisted state, never `CANDIDATE_REJECTED`.
3. `NONRETRYABLE_INCONCLUSIVE` raised: immediate INCONCLUSIVE (attempts=1) —
   deterministic degenerate data; a retry is provably identical.
4. Anything else propagates unchanged (guard refusals are the machinery's own
   fail-closed no-mutation/atomic-rollback guarantees; masking them as
   INCONCLUSIVE would hide invariant violations).

No-mutation on INCONCLUSIVE holds structurally: every raise site is either
pre-gate (runners write nothing) or inside a gate's single atomic transaction.

## Determinism

Identical `(conn snapshot, approved, artifacts, configs, usage, now_fn, fakes)`
→ identical outcome and identical persisted evidence: seeds via `derive_seed()`
(sha256), all criteria pure, `now_fn` injected, ingest idempotent, method order
locked in `MonteCarloConfig`.

## Safety

- Reaches the tester ONLY via `run_backtest`/`run_walk_forward`/`run_sensitivity`
  with a guard-minted `ApprovedTarget`; `process.launch()` re-verifies the
  research prefix at spawn time. Never imports `subprocess`, never constructs a
  trade surface, never touches a foreign/`audit_readonly` terminal.
- `TestOrchestratorModuleCoveredByStructuralScan` added to
  `backend/tests/test_permissions.py`, mirroring
  `TestAuditModuleCoveredByStructuralScan`/`TestApiModuleCoveredByStructuralScan`/
  `TestPortfolioModuleCoveredByStructuralScan`: (a) expected orchestrator files
  ⊆ `_scan_target_py_files(_REPO_RTB_SRC)`; (b) no `_FORBIDDEN_MT5_PATTERNS`
  match under `rtb/orchestrator/`; (c) additional assertion: no
  `import subprocess` / `from subprocess` anywhere under `rtb/orchestrator/`.

## File Changes

| File | Action | PR |
|---|---|---|
| `backend/src/rtb/orchestrator/{__init__,errors,models,driver}.py` | Create | 1 |
| `backend/tests/test_orchestrator_driver.py` (unit, fakes) | Create | 1 |
| `backend/tests/test_orchestrator_integration.py` (E2E over fakes) | Create | 2 |
| `backend/tests/test_orchestrator_live_e2e.py` (`@pytest.mark.real_terminal`) | Create | 2 |
| `backend/tests/test_permissions.py` (scan-coverage class) | Modify | 2 |
| `docs/ROADMAP.md` (9a status) | Modify | 2 |

## Testing Strategy

| Layer | What | How |
|---|---|---|
| Unit (PR1) | Entry-state refusal; per-state dispatch; retry classification (retried-then-succeeding fold via a fake that fails once; exhausted-retry → INCONCLUSIVE with state unchanged); non-retryable immediate INCONCLUSIVE; gate-FAIL → REJECTED_BY_GATE and no driver override; determinism (two runs, identical outcome + audit rows) | Fake `run_backtest_fn`/`parse_report_fn` writing fixture reports (the `test_campaign_integration.py` fake-runner contract), in-memory DB |
| Integration (PR2) | Full SMOKE_TEST_PASSED→APPROVED_FOR_DEMO over `run_candidate_pipeline()` replacing the fabricated `_walk_forward_result`/`_sensitivity_result`/`_monte_carlo_series_and_config` helpers with real runner output; assert `oos_results.backtest_id` and `monte_carlo_results.backtest_id` non-null and equal; assert MC series traces to `DealRepository.list_for_backtest()`; resume-on-restart (new conn mid-chain, driver continues, no write-once step re-done) | Same fakes; assertions on persisted rows and 10-row transition log |
| Structural | Scan coverage + no-subprocess-import (above) | `test_permissions.py` |
| Live E2E (PR2) | One real-terminal run, skipped by default | `@pytest.mark.real_terminal` (already registered in `pyproject.toml`, excluded via `addopts`) |

## Threat Matrix

N/A — no new routing, shell, subprocess, VCS/PR automation, or
executable-file-classification boundary. Process integration is reached solely
through the pre-existing guarded choke points (`guard.approve()` →
`process.launch()`), unchanged; the structural-scan test above is the guard for
this composition.

## Migration / Rollout

No migration. `oos_results.backtest_id` / `monte_carlo_results.backtest_id` are
already nullable FKs threaded through `record_oos_result()` /
`evaluate_monte_carlo_gate(backtest_id=...)`. Rollback = delete the package +
tests.

## Open Questions

None.
