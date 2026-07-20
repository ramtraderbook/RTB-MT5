# Tasks: Phase 5 (slice 2) — Walk-Forward Robustness Gate

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | PR1 ~550-650 (pure engine+tests), PR2 ~250-350 (runner+tests), PR3 ~250-300 (storage+tests), PR4 ~450-550 (gate+wiring+tests) |
| 400-line budget risk | High |
| Chained PRs recommended | Yes |
| Suggested split | PR1 → PR2 → PR3 → PR4 (any PR may need further stacking if it exceeds 400) |
| Delivery strategy | auto-chain |
| Chain strategy | stacked-to-main |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | `rtb.walkforward` pure package: config, fold generator, models, errors | PR 1 | `pytest backend/tests/test_walkforward_config.py backend/tests/test_walkforward_folds.py backend/tests/test_walkforward_models.py -q` | N/A — pure functions over dates, no MT5/DB | Revert `backend/src/rtb/walkforward/{config,folds,models,errors}.py` — nothing else depends on it yet |
| 2 | Per-fold runner (`run_walk_forward()`) looping existing `run_backtest()` | PR 2 | `pytest backend/tests/test_walkforward_runner.py -q` | N/A — fake `run_backtest`/`parse_report` injection | Revert `walkforward/runner.py` + its `__init__.py` export |
| 3 | Additive storage: migration 005 + `WalkForwardResultRepository` | PR 3 | `pytest backend/tests/test_storage_schema_migration_005.py -q` | N/A — SQLite only, no MT5 | Revert migration 005 block + repository class; `user_version` returns to 4 |
| 4 | Gate (`walk_forward_gate.py`) + public API wiring + structural recheck | PR 4 | `pytest backend/tests/test_walk_forward_gate.py -q` | N/A — SQLite/fakes only | Revert `walk_forward_gate.py` + `__init__.py` exports; `WALK_FORWARD_PASSED` edge returns to un-evaluated occupiable state |

If any unit exceeds budget, split further as feature-branch-chain with the same base-boundary convention used for PR1/PR2 in the Monte-Carlo change.

## Phase 1: Foundation Types (PR1)
- [x] 1.1 Create `backend/src/rtb/walkforward/errors.py`: `WalkForwardError`, `FoldWindowError`, `FoldExecutionError`, `InsufficientFoldTradesError`
- [x] 1.2 Create `backend/src/rtb/walkforward/config.py`: frozen/slots `WalkForwardConfig` (`n_folds=5`, `min_fold_days=30`, `min_trades_per_fold=10`, `min_profitable_fold_fraction=0.6`, `max_fold_profit_share=0.65`, `MAX_N_FOLDS=20` ceiling, no seed field)
- [x] 1.3 Create `backend/src/rtb/walkforward/models.py` skeleton: frozen/slots `FoldWindow`, `FoldResult`, `WalkForwardResult` per design contract, `to_dict()` fixed-key-order + `to_json()` compact stubs

## Phase 2: RED Tests — Config, Fold Generator, Models (PR1)

DEVIATION: test files are flat under `backend/tests/` (`test_walkforward_config.py`, `test_walkforward_folds.py`, `test_walkforward_models.py`), not under a `backend/tests/walkforward/` subdirectory — matches this repo's existing flat test-file convention (`test_montecarlo_gate.py`, `test_robustness_engine.py`, `test_storage_campaigns.py`), not tasks.md's originally assumed nested layout. All are still auto-discovered under `testpaths = ["backend/tests"]`.

- [x] 2.1 RED `test_walkforward_config.py`: one rejection test per `__post_init__` branch (`n_folds` outside `[2, MAX_N_FOLDS]`, `min_fold_days<1`, `min_trades_per_fold<1`, fractions outside their bounds) → config validation error
- [x] 2.2 RED `test_walkforward_folds.py`: property test — folds disjoint and contiguous, no gaps
- [x] 2.3 RED: confinement property — `fold[0].from_date >= train_start_date`, `fold[-1].to_date < oos_date`, never crosses `oos_start_utc` (spec: In-Sample Fold Confinement)
- [x] 2.4 RED: front-remainder drop — `D=(oos-train).days`, `L=D//n_folds`, remainder `r` dropped at oldest front, exact date arithmetic pinned
- [x] 2.5 RED: `L < min_fold_days` → `FoldWindowError`, zero folds produced/dispatched (spec: fold crossing `oos_start_utc` rejected)
- [x] 2.6 RED: determinism — same `(train_start_utc, oos_start_utc, config)` called twice → identical fold windows (byte-identical replay)
- [x] 2.7 RED `test_walkforward_models.py`: `WalkForwardResult.to_dict()` fixed key order + `to_json()` compact separators, byte-identical across two equal constructions

## Phase 3: GREEN — Engine Pure Package (PR1)
- [x] 3.1 Implement `generate_fold_windows()` in `folds.py` per pinned arithmetic — satisfies 2.2-2.6
- [x] 3.2 Implement `WalkForwardConfig.__post_init__` fail-closed validation in `config.py` — satisfies 2.1
- [x] 3.3 Implement `WalkForwardResult`/`FoldResult`/`FoldWindow` `to_dict()`/`to_json()` + aggregation builder (`total_net_profit`, `profitable_fold_fraction`, `max_fold_profit_share` w/ 0.0 sentinel, `worst_fold_net_profit`) in `models.py` — satisfies 2.7
- [x] 3.4 Create `backend/src/rtb/walkforward/__init__.py`: export config/folds/models/errors symbols (runner export added in PR2)

## Phase 4: Verify (PR1)
- [x] 4.1 Run `pytest backend/tests/test_walkforward_config.py backend/tests/test_walkforward_folds.py backend/tests/test_walkforward_models.py -q` — all Phase 2 RED tests green (48 passed)
- [x] 4.2 Refactor for clarity only — no behavior/byte-output change; re-run 4.1 (ruff clean, no further refactor needed)

## Phase 5: Foundation — Per-Fold Runner (PR2)
- [x] 5.1 Create `backend/src/rtb/walkforward/runner.py` skeleton: `run_walk_forward(approved, ex5, windows, config, run_backtest_fn=run_backtest, parse_report_fn=parse_report)` with injectable fns for tests
- [x] 5.2 Add fake tester doubles (`_FakeTester`/`_FailingRunBacktest`) directly inside `backend/tests/test_walkforward_runner.py` (mirrors Phase 2 fake-tester pattern) — DEVIATION: no `backend/tests/walkforward/conftest.py`; flat test-file convention (see Phase 2 deviation note), fixtures kept local to the one file that needs them

## Phase 6: RED Tests — Runner Abort Semantics (PR2)
- [x] 6.1 RED `test_walkforward_runner.py`: N folds → N `run_backtest()` calls in fold order, one `FoldResult` per fold (spec: per-fold backtest is a single deterministic run)
- [x] 6.2 RED: fold trades `< min_trades_per_fold` → `InsufficientFoldTradesError`, no partial `WalkForwardResult`, zero mutation
- [x] 6.3 RED: mid-loop `run_backtest()` failure → `FoldExecutionError`, no partial fold set silently aggregated, retry-safe (no state left behind); also covers a `parse_report()` failure (`ReportParseError`) the same way
- [x] 6.4 RED: byte-identical replay — same fake fixtures run twice → equal `WalkForwardResult.to_json()`

## Phase 7: GREEN — Runner Implementation (PR2)
- [x] 7.1 Implement `run_walk_forward()` loop: `run_backtest()` → `parse_report()` → `FoldResult`, enforce `min_trades_per_fold` per fold, wrap failures as `FoldExecutionError`/`InsufficientFoldTradesError` without partial mutation — satisfies 6.1-6.4
- [x] 7.2 Export `run_walk_forward` from `walkforward/__init__.py`

## Phase 8: Verify (PR2)
- [x] 8.1 Run `pytest backend/tests/test_walkforward_runner.py -q` (and full `test_walkforward_*` set) — all green (72 passed combined with PR1)
- [x] 8.2 Confirm runner imports only existing `rtb.tester.backtest.run_backtest`/`rtb.tester.report.parse_report` — no new MT5 symbols (structural guard `test_tester_structural_guard.py` still green)

## Phase 9: Foundation — Storage (PR3)
- [x] 9.1 Modify `backend/src/rtb/storage/schema.py`: additive migration 005 — `walk_forward_results` STRICT table (`UNIQUE(candidate_id) REFERENCES candidates(id)`, `fold_windows_json`, `fold_metrics_json`, `profitable_fold_fraction`, `max_fold_profit_share`, `passed CHECK(0,1)`, `recorded_at_utc`), `user_version` 4→5, no edits to migrations 001-004 (SQL text byte-identical, golden-hash verified)
- [x] 9.2 Modify `backend/src/rtb/storage/campaigns.py`: add `WalkForwardResultRepository` (insert/get, nesting-aware), no changes to existing repos

## Phase 10: RED Tests — Storage (PR3)

DEVIATION: test file is `backend/tests/test_storage_schema_migration_005.py` (flat, mirrors `test_storage_schema_migration_004.py`'s own name/structure) rather than `test_migrations.py`/`test_campaigns_repo.py` — matches this repo's actual per-migration test-file convention.

- [x] 10.1 RED `test_storage_schema_migration_005.py`: `user_version` bumps 4→5, `walk_forward_results` exists, migrations 001-004 byte-identical/golden-hash-pinned, all prior tables/rows unchanged (spec: migration is additive)
- [x] 10.2 RED: second insert for same `candidate_id` → rejected by `UNIQUE(candidate_id)` (spec: second insert rejected)
- [x] 10.3 RED: `WalkForwardResultRepository.insert()` then `.get()` round-trips all columns

## Phase 11: Verify — Storage (PR3)
- [x] 11.1 Run `pytest backend/tests/test_storage_campaigns.py backend/tests/test_storage_schema_migration_003.py backend/tests/test_storage_schema_migration_004.py backend/tests/test_storage_schema_migration_005.py backend/tests/test_montecarlo_gate.py -q` — all green (111 passed), golden migration hashes unchanged for 001-004. NOTE: `test_storage_schema_migration_004.py` had 4 pre-existing assertions hard-pinned to "migration 004 is the latest" (`== 4`, un-pinned `apply_migrations(conn)`); widened to `>=`/explicit `target_version=4` (same forward-compatible pattern `test_storage_schema_migration_003.py` already used) — migration 004's own SQL text/behavior is untouched, only that test file's version assertions were widened to tolerate a newer migration existing on top.

## Phase 12: RED Tests — Gate Criterion + Structure (PR4)
- [x] 12.1 RED `test_walk_forward_gate.py`: `default_walk_forward_criterion()` truth table — `profitable_fold_fraction>=0.6` AND `total_net_profit>0` AND `max_fold_profit_share<=0.65`, INDEPENDENT hand-derived oracle cases incl. dominance edge case (MC lesson: never golden-only)
- [x] 12.2 RED: `walk_forward_criterion(min_profitable_fraction, max_profit_share)` factory applies only its own configured thresholds (spec: criterion deterministic and campaign-configurable)
- [x] 12.3 RED: `candidate.campaign_id != campaign.id` → ownership error, no row written (spec: ownership mismatch rejected before any write)
- [x] 12.4 RED: `conn` already `in_transaction` → raises immediately before any statement (spec: called inside open transaction fails loudly)
- [x] 12.5 RED: candidate in `OUT_OF_SAMPLE_PASSED`, passing fold results, no override → `WALK_FORWARD_PASSED` + `walk_forward_results` row (spec: gate passes under default criterion)
- [x] 12.6 RED: failing fold results → `CANDIDATE_REJECTED` + `CAMPAIGN_REJECTED`, `walk_forward_results.passed=0` recorded (spec: gate fails and rejects campaign)
- [x] 12.7 RED: mid-write failure after candidate UPDATE + `transition_log` append → full rollback, candidate stays `OUT_OF_SAMPLE_PASSED`, retry succeeds with exactly one evidence row (spec: mid-write failure rolls back completely); also covers a mid-write failure inside the `walk_forward_results` insert on the PASS path
- [x] 12.8 RED: OOS-lock/state-binding preserved — no new states/edges, gate never writes/re-writes `oos_results` (spec: OOS-lock and state-binding semantics preserved)

## Phase 13: GREEN — Gate Implementation (PR4)
- [x] 13.1 Create `backend/src/rtb/campaign/walk_forward_gate.py`: `default_walk_forward_criterion()` + `walk_forward_criterion()` factory (pure, outside any transaction) — satisfies 12.1-12.2
- [x] 13.2 Implement `evaluate_walk_forward_gate(conn, *, campaign, candidate, result, usage, now_utc, criterion=default_walk_forward_criterion, reason="")`: ownership guard → `in_transaction` fail-loud guard → standalone `enforce_campaign_limits()` before atomic block — satisfies 12.3-12.4
- [x] 13.3 Implement ONE `with transaction(conn):` block — fresh `ACTIVE`+`OUT_OF_SAMPLE_PASSED` guards, `CANDIDATE_TRANSITIONS` edge lookup, candidate UPDATE (OOS trigger fires), `transition_log` append, `walk_forward_results` insert, fail path `CANDIDATE_REJECTED`+`CAMPAIGN_REJECTED`+audit row — satisfies 12.5-12.8

## Phase 14: Public API Wiring + Structural Recheck (PR4)
- [x] 14.1 Export `evaluate_walk_forward_gate`, `default_walk_forward_criterion`, `walk_forward_criterion`, `WalkForwardCriterion` from `backend/src/rtb/campaign/__init__.py`
- [x] 14.2 Finalize `backend/src/rtb/walkforward/__init__.py` public surface (config, folds, models, errors, runner all exported) — done in PR2 (task 7.2), reconfirmed unchanged
- [x] 14.3 Re-run structural source-scan tests — no forbidden trade/order-mutation symbols under `rtb/walkforward` or the new gate module: `test_permissions.py::TestNoTradeCapabilityExists`/`TestScanVacuousPassGuard` (scans all of `backend/src/rtb` recursively, includes the new modules) and `test_tester_structural_guard.py` both green (spec: structural source-scan stays green)

## Phase 15: Verify + Cleanup (PR4)
- [x] 15.1 Run `pytest backend/tests/test_walk_forward_gate.py backend/tests/test_walkforward_config.py backend/tests/test_walkforward_folds.py backend/tests/test_walkforward_models.py backend/tests/test_walkforward_runner.py backend/tests/test_storage_schema_migration_005.py -q` — all green (18 + 72 + 11 = 101 passed)
- [x] 15.2 Run full backend suite (`pytest --ignore=backend/tests/test_mcp_server.py -q`) — confirm no Phase 1-4/MC-slice regressions; real-terminal E2E stays behind `@mt5live`/`@real_terminal` (not exercised) — see final run below
