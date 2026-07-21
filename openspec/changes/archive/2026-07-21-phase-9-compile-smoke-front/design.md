# Design: Phase 9 — Compile + Smoke-Test Pipeline Front

## Technical Approach

Mirror the 9a/9b driver pattern exactly: two new state-dispatched steps (`_step_generated`, `_step_compiled`) in `orchestrator/driver.py`, dispatched through the existing loop + `_run_with_retry()` (driver.py:207), writing state ONLY through campaign-layer sanctioned writers. Verified signatures this design binds to: `compile_ea(approved, mq5_path, *, runner=None, research_prefix=..., jobs_root=..., cwd=None, timeout=120) -> Path` (compile.py:145); `run_backtest(approved, ex5_path, *, symbol, period, from_date: date, to_date: date, inputs=None, ..., cwd=None, timeout=300, portable=True) -> Path` (backtest.py:157); `transition(conn, *, campaign, candidate, target_state, now_utc, usage, reason="")` (machine.py:99) — `COMPILED`, `SMOKE_TEST_PASSED`, `CANDIDATE_REJECTED` are not gate-locked targets; the edges pre-exist (states.py:100-101). No schema, migration, or `Capability` change.

## Architecture Decisions

| Decision | Choice | Rejected alternative | Rationale |
|---|---|---|---|
| Launch-failure subclass | `class CompileLaunchError(CompileError)` in `tester/errors.py`, directly after `CompileError` | Sibling of `CompileError` | Stays inside `compile_ea()`'s documented "raises CompileError" contract — purely additive; callers catching `CompileError` are unaffected |
| `compile.py` folding (lines 224-232) | The existing `except ProcessLaunchError` re-raise becomes `raise CompileLaunchError(...) from exc` (same message) | New except arm | Minimal diff. Post-Judgment-Day correction: ONLY a log-reported error (the candidate's own malformed source) keeps raising base `CompileError`; every environment fault — no log, unreadable log, clean-log-but-missing `.ex5`, undeletable stale leftover — raises the transient `CompileLaunchError` (a malformed strategy always yields a log WITH error lines, so those cannot be candidate defects and must not terminally reject). A non-`.mq5` source raises `ValueError` before any cleanup. Guarded choke-point + success path untouched |
| Compile-failure classification | `RETRYABLE += (CompileLaunchError,)` (models.py:205). Base `CompileError` is caught INSIDE `_step_generated` (re-raising `CompileLaunchError` first), which persists `CANDIDATE_REJECTED` and returns | New REJECTED classification in `_run_with_retry` | Mirrors the existing failure model: a step's own FAIL persists the reject; the loop's fresh re-read returns `REJECTED_BY_GATE`. `_run_with_retry` stays 3-way |
| State writers | Two thin boundary writers in `campaign/pipeline.py` mirroring `record_backtest_result()` (pipeline.py:63) | Driver calls `machine.transition()` directly | Preserves the standing invariant: the driver never writes state itself; every write goes through a campaign-layer writer |
| Smoke evidence | NOT ingested (`ingest_report()` never called for smoke) | Ingest like `_step_smoke_test_passed` | Smoke is a throwaway mechanical sanity run over a partial window — ingesting would pollute `backtests`/`deals` evidence tables with non-evidence; the full-IS backtest at `SMOKE_TEST_PASSED` is the evidence. Trade count is preserved in the `transition_log` reason |
| Compile seam | `TesterDeps.compile_ea_fn: CompileFn = compile_ea` (`CompileFn = Callable[..., Path]`) | Direct import in driver | Same fake-injection seam as `run_backtest_fn`/`parse_report_fn` |

## Interfaces / Contracts

`orchestrator/models.py` (all frozen, slotted):
- `CandidateArtifacts` += `mq5_path: Path | None = None` (appended after `backtest_kwargs`; existing constructions unaffected).
- `SmokeConfig(window_days: int, min_smoke_trades: int = 1)`; `__post_init__` raises `OrchestratorError` unless both `>= 1` (mirrors `RetryPolicy`, models.py:141).
- `PipelineConfigs` += `smoke: SmokeConfig` REQUIRED, placed after `optimization`, before defaulted `oos_criterion` — mechanical update to every existing test constructing `PipelineConfigs`.

`campaign/pipeline.py`:
- `record_compile_result(conn, *, campaign, candidate, usage, now_utc, ex5_path: Path | None = None, failure: str | None = None, reason="") -> Candidate` — exactly one of `ex5_path`/`failure` (else `TypeError`); `ex5_path` (must be `Path`, `TypeError` otherwise) → `transition(target=COMPILED, reason=reason or f"compile:ok:{ex5_path.name}")`; `failure` → `transition(target=CANDIDATE_REJECTED, reason=reason or "compile:rejected:" + failure[:500])`.
- `record_smoke_result(conn, *, campaign, candidate, usage, report: BacktestReport, min_smoke_trades: int, now_utc, reason="") -> Candidate` — `isinstance(report, BacktestReport)` checked like `record_backtest_result` (`TypeError`); `passed = report.metrics.total_trades >= min_smoke_trades` (writer-decided from the real report — cannot be driven by a flag); target `SMOKE_TEST_PASSED` else `CANDIDATE_REJECTED`; reason default `f"smoke:{{passed|rejected}}:trades={n}:min={m}"`.

`orchestrator/driver.py`:
- `_ENTRY_STATES` += `{GENERATED, COMPILED}` (docstrings + `UnsupportedEntryStateError` text updated; also errors.py:18 docstring).
- `_step_generated(conn, *, approved, campaign, candidate, artifacts, usage, now_fn, deps)`: `artifacts.mq5_path is None` → `InputBindingError` (propagates — same contract as driver.py:470); `artifacts.mq5_path.with_suffix(".ex5") != artifacts.ex5_path` → `InputBindingError`; `cwd = artifacts.jobs_cwd / "compile"` (if set); `deps.compile_ea_fn(approved, artifacts.mq5_path, cwd=cwd)`; `except CompileLaunchError: raise` (→ RETRYABLE); `except CompileError as exc: record_compile_result(..., failure=repr(exc)); return`; success → `record_compile_result(..., ex5_path=produced)`.
- `_step_compiled(conn, *, approved, campaign, candidate, params, artifacts, configs, usage, now_fn, deps)`: `from_date = _parse_date(campaign.train_start_utc)`; `to_date = min(from_date + timedelta(days=configs.smoke.window_days), _parse_date(campaign.train_end_utc))` — pure date arithmetic, no `now_fn`, clamped so the window is ALWAYS a prefix of the in-sample train window, never OOS; `deps.run_backtest_fn(approved, artifacts.ex5_path, symbol=..., period=..., from_date=..., to_date=..., inputs=params, cwd=artifacts.jobs_cwd / "smoke", **artifacts.backtest_kwargs)`; `report = deps.parse_report_fn(report_path)`; `record_smoke_result(...)`. Execution hiccups (`BacktestError`/`ReportParseError`) are already RETRYABLE → bounded retry → `INCONCLUSIVE`, no new classification.
- Two new dispatch arms before `SMOKE_TEST_PASSED` (params via existing `_resolve_effective_params` — original `params_json` at these states). No front-step error escapes uncaught: `CompileLaunchError`/`BacktestError`/`ReportParseError` → INCONCLUSIVE machinery; `CompileError`/dud-smoke → persisted reject observed by the loop; `InputBindingError` propagates deliberately (caller bug, mirrors Monte Carlo binding).

## Data Flow

    GENERATED ──_step_generated──> compile_ea_fn ──ok──> record_compile_result ──> COMPILED
        │                              │ CompileError──> record_compile_result ──> CANDIDATE_REJECTED
        │                              └ CompileLaunchError ──> retry ──> INCONCLUSIVE
    COMPILED ──_step_compiled──> run_backtest_fn(train_start .. train_start+window_days, clamped)
                                   └─> parse_report_fn ──> record_smoke_result ──> SMOKE_TEST_PASSED | CANDIDATE_REJECTED

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/tester/errors.py` | Modify | Add `CompileLaunchError(CompileError)` |
| `backend/src/rtb/tester/compile.py` | Modify | Lines 224-232: raise `CompileLaunchError` in the `ProcessLaunchError` fold |
| `backend/src/rtb/orchestrator/models.py` | Modify | `mq5_path`, `SmokeConfig`, `PipelineConfigs.smoke`, `TesterDeps.compile_ea_fn`, `RETRYABLE += CompileLaunchError` |
| `backend/src/rtb/orchestrator/driver.py` | Modify | `_ENTRY_STATES`, `_step_generated`, `_step_compiled`, two dispatch arms |
| `backend/src/rtb/orchestrator/errors.py` | Modify | `UnsupportedEntryStateError` docstring |
| `backend/src/rtb/campaign/pipeline.py` | Modify | `record_compile_result`, `record_smoke_result` |
| `backend/tests/test_orchestrator_driver_front.py` | Create | Front-step unit + integration tests over fakes |
| existing tests constructing `PipelineConfigs` | Modify | Mechanical: add `smoke=SmokeConfig(window_days=...)` |

## Testing Strategy

| Layer | What | Approach |
|---|---|---|
| Unit | `CompileLaunchError` raised on launch/timeout/no-log/unreadable-log/missing-`.ex5`/undeletable-leftover; base `CompileError` ONLY on a log-reported error; `ValueError` on a non-`.mq5` source (never deleted) | Fake `ProcessRunner` against `compile_ea` |
| Unit | Both writers: exactly-one-of, `TypeError` on non-`Path`/non-`BacktestReport`, targets + reason strings in `transition_log` | In-memory DB |
| Unit | `SmokeConfig.__post_init__` fail-closed; `mq5_path=None` → `InputBindingError`; suffix mismatch → `InputBindingError` | Direct |
| Integration | compile ok→COMPILED; `CompileError`→REJECTED_BY_GATE; launch hiccup→INCONCLUSIVE (state unchanged, attempts counted); smoke pass→SMOKE_TEST_PASSED; dud (< min)→REJECTED; smoke hiccup→INCONCLUSIVE; smoke-window assertion (fake records `from_date`/`to_date`: prefix of train, clamped, never OOS); full GENERATED→APPROVED_FOR_DEMO chain over fakes | Fake `compile_ea_fn`/`run_backtest_fn`/`parse_report_fn` |
| Live | GENERATED→COMPILED→SMOKE_TEST_PASSED against a real terminal | `@pytest.mark.mt5live`-gated |
| Structural | Source-scan stays green (no new spawn imports anywhere) | Existing gate, unchanged |

## Threat Matrix

Process integration is touched only by CALLING the existing guarded entry points; no spawn code changes. Rows: Documentation-like paths — N/A (no file classification); Git repository selection / Commit state / Push state / PR commands — N/A (no VCS automation). Spawn boundary covered by the existing structural scan + guard chain (unchanged) and the smoke-window in-sample test above.

## Safety Restatement

Compile spawns MetaEditor ONLY via `compile_ea()` → derived, thrice-revalidated research-only `ApprovedTarget` → `process.launch()` choke point — this change adds callers, never a spawn surface. The driver still never mints an `ApprovedTarget`, never imports `subprocess`. Smoke backtest is in-sample only (clamped prefix of train). No schema/migration/`Capability` change; `COMPILED`/`SMOKE_TEST_PASSED` remain plain table edges.

## Migration / Rollout

No migration. Single PR; revert restores today's `SMOKE_TEST_PASSED` entry floor; persisted candidates remain valid.

## Open Questions

None.
