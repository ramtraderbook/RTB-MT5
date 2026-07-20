# Tasks: Phase 4b — Resilience Hardening (Critical Cluster)

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | ~1,150-1,350 total across 6 units; WU-1 core alone ~650-750 |
| 400-line budget risk | High (driven entirely by non-splittable WU-1) |
| Chained PRs recommended | Yes |
| Suggested split | WU-5 → WU-4 → WU-6 → WU-3 → WU-2 (each ≤400) → WU-1 (size-exception, irreducible) |
| Delivery strategy | auto-chain |
| Chain strategy | stacked-to-main (independent slices); WU-1 ships alone under size-exception |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| WU-5 | busy_timeout PRAGMA | PR 1 | `pytest tests/storage/test_db.py -k busy_timeout` | N/A — pure PRAGMA, no live MT5 needed | revert one-line db.py change |
| WU-4 | JD residuals (trigger + typed ownership) | PR 2 | `pytest tests/storage/test_schema.py tests/campaign/test_service.py -k ownership_or_trigger` | N/A — SQLite-only, no MT5 | revert migration 003 file + guard-5 lines |
| WU-6 | register() race fix | PR 3 | `pytest tests/storage/test_repositories.py -k register_race` | N/A — SQLite-only | revert register() diff |
| WU-3 | Deposit/leverage/model + grouped-comma fixes | PR 4 | `pytest tests/tester/test_config_gen.py tests/tester/test_report.py` | N/A — pure validation/parsing, no live MT5 | revert config_gen.py/report.py diffs |
| WU-2 | Process-tree kill + bounded drain | PR 5 | `pytest tests/tester/test_process.py -k tree_kill_or_drain` | dummy child-spawner script (no real MT5 terminal) | revert process.py Popen/kill_tree diff |
| WU-1 | Transaction primitive + ALL writer refactors (non-splittable) | PR 6 (size-exception) | `pytest tests/storage tests/campaign -k transaction_or_atomic` then full `pytest` (~533 tests) | N/A — SQLite-only, full regression suite is the harness | single-commit revert of PR 6 (all-or-nothing; suite is RED mid-slice by design) |

## Phase 0: busy_timeout (WU-5, independent) — COMPLETE
- [x] 0.1 RED: test transient lock contention retries, doesn't fail instantly. (`backend/tests/test_storage_db_resilience.py::TestBusyTimeoutActuallyMakesAConcurrentWriterWait`, plus the explicit-override RED test `TestBusyTimeoutIsSetOnConnect::test_connect_explicitly_sets_busy_timeout_even_if_the_underlying_default_changes`)
- [x] 0.2 `storage/db.py` connect(): add `PRAGMA busy_timeout = 5000`. Also closes the connection (no leak) if `apply_migrations()` raises (`TestConnectionClosedOnMigrationFailure`).

## Phase 1: JD Residuals — Migration 003 (WU-4, independent) — COMPLETE
- [x] 1.1 RED: oos_results INSERT-side trigger blocks 2-statement fabrication bypass (non-OPTIMIZED/wrong-campaign candidate). (`backend/tests/test_storage_schema_migration_003.py::TestOOSInsertOwnershipTrigger`)
- [x] 1.2 `storage/schema.py`: migration 003 — BEFORE INSERT trigger on `oos_results`, RAISE(ABORT) unless candidate row exists with matching campaign_id and state='OPTIMIZED'. (`oos_results_insert_requires_owned_optimized_candidate`)
- [x] 1.3 `campaign/errors.py`: add typed `CandidateOwnershipError`.
- [x] 1.4 RED: `record_oos_result` raises `CandidateOwnershipError` on `candidate.campaign_id != campaign.id`; no row written. (`backend/tests/test_campaign_service.py::TestGuard5CandidateOwnership`)
- [x] 1.5 `campaign/service.py` `record_oos_result`: add guard 5 (LAST, after existing guards 1-4) — typed ownership check.
- [x] 1.6 RED: guard 1-4 precedence/order unchanged; guard 5 fires only after guards 1-4 pass. Regression: legitimate same-campaign OPTIMIZED path still records end-to-end. (`TestLegitimateOwnedOptimizedCandidateStillWorksRegression`; existing `TestCampaignMustBeActive`/`TestGenerationRefusedAfterOOSLock`/`TestCandidateImmutableAfterOwnOOS`/`TestNonOptimizedCandidateRefused` all still pass unchanged, proving guards 1-4 precedence untouched)

## Phase 2: register() Race Fix (WU-6, independent) — COMPLETE
- [x] 2.1 RED: concurrent-duplicate register() (strategy_id+version or magic_number) raises same typed `Duplicate*Error` as sync duplicate, never raw IntegrityError. (`backend/tests/test_storage_repositories_race.py`)
- [x] 2.2 `storage/repositories.py` `StrategyRepository.register()`: INSERT wrapped in try/except `sqlite3.IntegrityError` → re-read (same discipline as `ingest`'s `run_hash` race handling) → typed `DuplicateStrategyVersionError`/`DuplicateMagicNumberError`. (No separate local `BEGIN IMMEDIATE` added in this slice — that's WU-1's transaction-primitive territory; this fix only changes error translation on the existing implicit-transaction INSERT.)

## Phase 3: Completed Fixes — Validation & Parsing (WU-3, independent) — COMPLETE
- [x] 3.1 RED: `BacktestConfig` deposit rejects CRLF-bearing string. (`backend/tests/test_tester_config_gen_numeric_validation.py::TestDepositStrictNumericValidation`)
- [x] 3.2 RED: leverage rejects non-numeric; model rejects invalid enum value. (`TestLeverageStrictIntValidation`, `TestModelStrictEnumValidation`)
- [x] 3.3 RED: valid deposit/leverage/model values still pass through unchanged. (`TestDefaultsStillConstructCleanly`, `test_valid_float_deposit_passes_through`, `test_valid_leverage_passes_through`, `test_every_valid_model_value_passes_through`)
- [x] 3.4 `tester/config_gen.py` `BacktestConfig.__post_init__`: strict runtime checks — deposit real int|float, finite, >0 (bool excluded); leverage int >0 (bool excluded); model int in {0,1,2,3,4} (bool excluded); `ConfigError` raised before any ini line renders (module's existing typed error, used instead of a bare `ValueError` for consistency with the CRLF-rejection path it defends alongside).
- [x] 3.5 RED: `_parse_float` rejects ambiguous grouped `'1,234'` (no decimal) fail-closed. (`backend/tests/test_tester_report_thousands_separator.py::test_comma_thousands_separator_no_decimal_short_value_fails_closed`, `test_comma_thousands_separator_no_decimal_fails_closed` for `'10,000'`)
- [x] 3.6 RED: `'1,234.56'` → 1234.56 still parses (unambiguous, has a decimal point). (`test_comma_thousands_separator_with_decimal_still_unambiguous`; NOTE: the original task text's `'1234' → 1234` case is a PLAIN ungrouped value — already covered by the pre-existing `test_plain_value_still_parses`, unaffected by this change since it never matches the comma-grouped pattern.)
- [x] 3.7 `tester/report.py`: fixed `_US_THOUSANDS_GROUPED_PATTERN` to require a mandatory decimal part (`^-?\d{1,3}(,\d{3})+\.\d+$`, decimal part no longer optional).
- [x] 3.8 (1-line, in-scope per apply instructions) `tester/report.py` `_parse_float`: confirmed the mandatory-decimal-part regex change alone closes the fail-open gap — no separate code path needed; a no-decimal grouped value now falls through unchanged to the bare `float()` call, which raises on the un-stripped comma and is wrapped in `ReportParseError`.

## Phase 4: Process-Tree Kill + Terminal Isolation (WU-2, independent) — COMPLETE (elevated priority, incident-driven)
- [x] 4.1 RED: dummy child-spawner proves whole process tree terminated on timeout, no orphaned descendants. (`TestProcessTreeKillOnTimeout`, `backend/tests/test_tester_process.py`)
- [x] 4.2 RED: bounded drain never hangs (grandchild/no-op kill_tree; second timeout still returns captured output, `timed_out=True`). (`TestBoundedDrainNeverHangs`)
- [x] 4.3 `tester/process.py`: switch `subprocess.run` → `Popen` + `communicate(timeout)`.
- [x] 4.4 `tester/process.py`: injectable `kill_tree(pid)` (default `taskkill /T /F /PID`, PID-scoped only).
- [x] 4.5 `tester/process.py`: bounded drain (`DRAIN_TIMEOUT_SECONDS=10.0`, injectable via `drain_timeout`) after kill; surface `timed_out`; taskkill-failure still bounded (never touches pipes on second timeout — closing blocks on a live reader thread on Windows).
- [x] 4.6 (CRITICAL incident, Engram `rtb-mt5/terminal-isolation-process-kill`) RED: standing structural source scan asserts no module under `backend/src/rtb` ever kills by image name/enumerate-and-kill. (`backend/tests/test_process_kill_isolation_guard.py`; RED flip demonstrated with a temporary decoy `taskkill /F /IM` snippet, then removed, GREEN clean)
- [x] 4.7 `tester/process.py`: `_refuse_if_not_own_spawn()` guard clause at the `kill_tree` call site — refuses (raises `ProcessLaunchError`) rather than proceeding if the intended kill target ever diverges from the PID this module's own spawn returned. (`TestRefuseForeignPidGuard`)
- [x] 4.8 RED: the launcher never touches a process it did not spawn — a foreign process survives untouched through a concurrent timeout/kill of our own spawned process. (`TestForeignProcessNeverTargeted`)
- [x] 4.9 `specs/tester-process-control/spec.md` + `design.md`: record the PID-only / no-image-name-kill / no-foreign-process isolation invariant explicitly (ADDED requirements + design decision note).

## Phase 5: Transaction Primitive + Writer Refactors (WU-1, NON-SPLITTABLE — ships as ONE PR) — COMPLETE
- [x] 5.1 `storage/db.py`: `sqlite3.connect(path, isolation_level=None)` (true autocommit).
- [x] 5.2 `storage/db.py`: add `transaction(conn)` ctx-mgr — nested join if `conn.in_transaction`; else `BEGIN IMMEDIATE` → yield → `commit()`; any `BaseException` → `rollback()` + re-raise.
- [x] 5.3 `storage/db.py`: close connection on migration-failure path (try/except around `apply_migrations`).
- [x] 5.4 `storage/schema.py`: wrap every migration (incl. 003) as `BEGIN IMMEDIATE; <sql>; PRAGMA user_version=N; COMMIT;` via `executescript`.
- [x] 5.5 RED: mid-migration failure → user_version unchanged, no partial schema objects, reconnect-safe.
- [x] 5.6 RED: `ingest_report` mid-transaction failure → zero orphaned backtests row, zero partial deals rows.
- [x] 5.7 `storage/ingest.py`: one `transaction(conn)` around backtest create + `create_many` deals; move `run_hash` IntegrityError race re-read OUTSIDE the with-block.
- [x] 5.8 RED: idempotency short-circuit ignores an incomplete prior run (bare backtests row, no deals set).
- [x] 5.9 RED: `record_oos_result` mid-sequence failure rolls back completely — no orphaned oos_results row; retry still counts as first.
- [x] 5.10 `campaign/service.py` `record_oos_result`: wrap INSERT→UPDATE→log in one `transaction()`; preserve exact INSERT-before-UPDATE order (guards 1-5 stay outside, before mutation).
- [x] 5.11 RED: `BaselineRepository.approve` promote-failure rolls back the demote too — never zero active baselines.
- [x] 5.12 `storage/repositories.py` `BaselineRepository.approve`: wrap demote UPDATE + promote INSERT in one `transaction()`.
- [x] 5.13 RED: `enforce_campaign_limits` raises fail-loud `RuntimeError` if entered inside an already-open transaction.
- [x] 5.14 RED: audit-row-write-failure rolls back the rejection (no orphaned audit row); retry after rollback is consistent.
- [x] 5.15 `campaign/limits.py` `enforce_campaign_limits`: `transaction()` around rejection UPDATE + audit append; raise `CampaignLimitExceededError` after commit; `RuntimeError` guard at entry.
- [x] 5.16 RED: `machine.transition` failure rolls back to prior legal state (incl. OOS-touch leaves no orphaned oos_results row).
- [x] 5.17 `campaign/machine.py` `transition`: guards first (limits self-commits), then `transaction()` around UPDATE + append.
- [x] 5.18 `storage/repositories.py` + `storage/campaigns.py`: drop every trailing `self._conn.commit()`; wrap remaining write methods in `transaction()`.
- [x] 5.19 Run full pre-existing suite (~533 tests incl. 510 Phase-4) — confirm 100% green, zero regressions from the autocommit pivot.

## Phase 6: Verification — COMPLETE
- [x] 6.1 Confirm all 10 capability specs' scenarios pass end-to-end.
- [x] 6.2 Diff-review: Phase 1 safety code (no-trade boundary, OOS write-once, guard fail-closed order) unchanged beyond the specified guard-5 addition.
