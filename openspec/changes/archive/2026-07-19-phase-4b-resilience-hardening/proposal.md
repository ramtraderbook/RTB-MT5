# Proposal: Phase 4b — Resilience Hardening (Critical Cluster)

## Intent

The 4R audit of shipped Phases 2–4 found a CRITICAL resilience cluster: zero rollback in `backend/src`, so a mid-sequence failure (`database is locked`, crash) leaves committed partial state — orphaned backtests with zero deals hidden forever by run_hash idempotency, a destroyed baseline, or a permanently OOS-locked campaign. Plus orphaned MT5 agent processes, two incomplete audit fixes, and non-atomic migrations that can brick the database. Remediate now, before real-terminal/campaign-scale use where these failure modes actually bite. Safety invariants are untouched — this is atomicity/robustness AROUND existing behavior.

## Scope

### In Scope
1. Transaction helper/context manager in `rtb.storage.db` (BEGIN / COMMIT / ROLLBACK-on-exception); refactor to atomic: `ingest_report` (backtests row + all deals, one transaction), `record_oos_result` (oos insert + candidate update + transition_log, exact JD-approved write-once semantics preserved), `BaselineRepository.approve` (demote + promote), plus audit/fix of limits enforcement (CAMPAIGN_REJECTED + audit row) and `machine.transition`.
2. Subprocess process-tree termination on timeout/kill (Job Object or `taskkill /T /F`) with bounded drain — no orphaned `metatester64.exe` holding history-data locks.
3. Complete the two incomplete audit fixes: control-char rejection for `deposit`/`leverage`/`model`; fail-closed thousands-separator parsing (reject ambiguous `1,234` without decimal point).
4. Atomic migrations: each migration + `user_version` bump in one transaction.
5. Cheap same-theme: `busy_timeout` PRAGMA on connect; close connection on migration-failure path; IntegrityError-race handling in `StrategyRepository.register()`.

### Out of Scope (DEFERRED)
- Relative `Report=` / `DEFAULT_JOBS_ROOT` resolution, job-dir cleanup (real-terminal validation).
- `read_utf16le_log` decode error handling; U+2028/U+2029 coverage; analytics/pairing edge-branch test additions; `total_trades` int() truncation; `read_history` naive-tz defaults.
- Any behavior change to safety invariants (no-trade boundary, OOS write-once, structural state binding).

## Capabilities

### New Capabilities
- `storage-transactions`: atomic transaction contract for multi-statement storage operations and migrations (rollback on failure, busy_timeout, no partial state).

### Modified Capabilities
- `report-ingestion`: backtest + deals persisted atomically; no committed row with zero deals.
- `oos-write-once-lock`: OOS recording is all-or-nothing (semantics otherwise unchanged).
- `baseline-comparison`: approve is atomic demote+promote.
- `campaign-state-machine` / `campaign-limits`: transitions and rejection+audit writes atomic.
- `tester-process-control`: timeout/kill terminates full process tree with bounded drain.
- `backtest-single-run`: control-char validation extends to `deposit`/`leverage`/`model`.
- `backtest-report-parsing`: thousands-separator handling fail-closed on ambiguous values.
- `strategy-persistence`: `register()` gets IntegrityError-race handling.

## Approach

Single shared transaction primitive in `rtb.storage.db`; repositories/service compose statements inside it instead of committing mid-sequence. Process control gains tree-kill + bounded drain. Parsing/validation fixes are local and fail-closed. Deterministic, local, additive.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/storage/db.py`, `schema.py` | Modified | Transaction helper, atomic migrations, busy_timeout, close-on-failure |
| `backend/src/rtb/storage/repositories.py` | Modified | Atomic ingest/approve, register race handling |
| `backend/src/rtb/campaign/service.py`, `machine.py`, limits | Modified | Atomic OOS record, transition, rejection+audit |
| `backend/src/rtb/tester/process.py` | Modified | Process-tree kill, bounded drain |
| `backend/src/rtb/tester/` config/parsing | Modified | Control-char + separator fixes |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| Refactor alters JD-approved OOS semantics | Low | Only wrap in transaction; full Phase 4 suite + write-once tests must pass unchanged |
| Nested/implicit transaction conflicts (sqlite3 autocommit quirks) | Med | Explicit BEGIN; single helper; tests for mid-sequence failure |
| Tree-kill unverifiable without real terminal | Med | Unit-test with dummy child processes; real-terminal validation deferred |

## Rollback Plan

Revert the change's commits; schema is unchanged (no migration content added, only migration mechanics), so no data rollback needed.

## Dependencies

- None external. Builds on shipped Phases 2–4 code.

## Success Criteria

- [ ] Injected mid-sequence failure in each refactored operation leaves zero partial/orphaned rows.
- [ ] Existing full suite (incl. 510 Phase 4 tests) passes unchanged.
- [ ] Timeout path kills child process tree within bounded time.
- [ ] `1,234` (no decimal) rejected; `deposit`/`leverage`/`model` with CRLF rejected.
- [ ] Partial migration failure leaves `user_version` and schema consistent; DB reopens.
