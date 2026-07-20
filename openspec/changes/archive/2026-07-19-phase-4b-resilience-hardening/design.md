# Design: Phase 4b — Resilience Hardening (Critical Cluster)

## Technical Approach

Additive hardening around shipped Phase 2–4 behavior. One shared transaction primitive in `rtb.storage.db`; every multi-statement write path composes inside it. Process control gains Windows tree-kill + bounded drain. Parsing/validation fixes are local and fail-closed. **Every existing safety invariant — no-trade boundary, OOS write-once + structural state binding, guard fail-closed order — stays behaviorally byte-for-byte identical**; only atomicity/robustness is added around it.

## Architecture Decisions

### Decision: Explicit transaction control via `isolation_level=None`

**Choice**: `sqlite3.connect(path, isolation_level=None)` — true autocommit; the module never issues implicit `BEGIN`. A single context manager owns all transaction boundaries:

```python
@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    if conn.in_transaction:          # nested: join caller's txn; owner commits/rolls back
        yield conn
        return
    conn.execute("BEGIN IMMEDIATE")  # write-lock up front; no mid-txn BUSY upgrade
    try:
        yield conn
    except BaseException:
        conn.rollback()
        raise
    conn.commit()
```

Contract: outermost caller owns COMMIT/ROLLBACK; nested `transaction()` calls join via `conn.in_transaction` (no SAVEPOINTs — nothing catches an inner error and continues; rejected as unneeded complexity). Under `isolation_level=None`, `conn.commit()/rollback()` still act on the explicitly opened transaction (documented CPython behavior).
**Alternatives**: legacy default isolation (implicit BEGIN) — rejected: explicit `BEGIN` inside an implicit transaction raises "cannot start a transaction within a transaction"; 3.12+ `autocommit=True` keyword — rejected: makes `commit()/rollback()` no-ops, forcing raw SQL COMMIT.
**Consequence (the flagged risk)**: autocommit BREAKS the shipped "leave uncommitted, final `append()` commits" pattern in `service.py`/`machine.py`/`limits.py` the moment it lands — so the helper and ALL writer refactors ship in one slice, never partially.

### Decision: Repo methods self-wrap and participate

Every repo write method removes its trailing `self._conn.commit()` and wraps its body in `with transaction(self._conn):`. Standalone call → own BEGIN/COMMIT (unchanged public API); called inside a caller's transaction → joins, no double-commit. Refactor example:

```python
def approve(self, *, strategy_id, backtest_id, analytics_json, created_at_utc):
    with transaction(self._conn):          # demote+promote now truly atomic
        self._conn.execute("UPDATE baselines SET approved = 0 WHERE ...", ...)
        cursor = self._conn.execute("INSERT INTO baselines ... VALUES (?, ?, ?, 1, ?)", ...)
    return self.get(cursor.lastrowid)
```

### Decision: Atomic write sequences

| Operation | Wrapping |
|---|---|
| `ingest.ingest_report` | One `transaction(conn)` around backtest `create` + `create_many` deals; the run_hash IntegrityError race re-read moves OUTSIDE the with-block (rollback first, then re-read → `created=False`). No more committed backtest with 0 deals. |
| `service.record_oos_result` | Guards 1–4 unchanged, still before any mutation, OUTSIDE the transaction. Then one `transaction(conn)` around steps 1–4 (oos insert → candidate UPDATE → log(s) → campaign reject on fail). INSERT-before-UPDATE order preserved exactly: `candidates_oos_passed_requires_passed_result` (BEFORE UPDATE) sees the uncommitted same-transaction passed=1 row, as today. Only new observable: mid-sequence failure rolls back the oos insert instead of leaving it pending. |
| `limits.enforce_campaign_limits` | `transaction(conn)` around rejection UPDATE + audit append; `CampaignLimitExceededError` raised AFTER the with-block commits (rejection must persist). Fail-loud guard: raise `RuntimeError` if `conn.in_transaction` at entry — joining a caller's txn would let the later raise roll back the rejection. |
| `machine.transition` | Guards (incl. limits, which self-commits) first; then `transaction(conn)` around state UPDATE + log append. |
| `StrategyRepository.register` | check-then-insert inside `transaction()` (BEGIN IMMEDIATE serializes writers); `except sqlite3.IntegrityError` on INSERT → re-read → raise typed `DuplicateStrategyVersionError`/`DuplicateMagicNumberError`. |

### Decision: Atomic migrations via in-script transaction control

`executescript()` implicitly COMMITs any pending transaction first — external wrapping is impossible. Per CPython docs, transaction control must live in the script. `apply_migrations()` per migration:
`conn.executescript(f"BEGIN IMMEDIATE;\n{sql}\nPRAGMA user_version = {version};\nCOMMIT;")` — DDL and `user_version` (a header write) are both transactional in SQLite; mid-script failure raises, `conn.rollback()` restores prior version + schema; DB reopens cleanly. `db.connect()` wraps `apply_migrations` in try/except → `conn.close()` + re-raise. Add `PRAGMA busy_timeout = 5000` in `connect()`.

### Decision: Tree-kill via `taskkill /T /F` + bounded drain

`SubprocessRunner.run` switches `subprocess.run` → `Popen` + `communicate(timeout=)`. On `TimeoutExpired`: `_refuse_if_not_own_spawn(pid, spawned_pid=pid)` gates the call (defense-in-depth; trivially true today by construction — see isolation invariant below), then injectable `kill_tree(pid)` (default: `subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], ...)` — process.py is already the sole subprocess importer), then bounded drain `communicate(timeout=DRAIN_TIMEOUT_SECONDS=10.0)`. On a SECOND `TimeoutExpired`, the drain gives up WITHOUT touching `process.stdout`/`.stderr` at all (no further read, no `.close()`) and returns immediately with whatever was already safely captured — empirically, calling `.close()` on those pipes here blocks until the background reader thread's in-flight OS read unblocks (a Windows `Popen`/threading pitfall), which would defeat the entire bounded-drain guarantee. `timed_out=True` either way. Never blocks forever even if a grandchild holds the pipe.
**Alternative**: Job Object — rejected: needs ctypes/pywin32 + unknown MT5 breakaway flags; taskkill is stdlib-only and testable. `launch()` semantics (timeout → `ProcessLaunchError`) unchanged.

**TERMINAL-ISOLATION INVARIANT (CRITICAL, added post-incident — Engram `rtb-mt5/terminal-isolation-process-kill`)**: a real-terminal validation run killed the user's OTHER, unrelated, live-strategy MT5 terminal because process handling used an image-name-based kill, which terminates every process matching that executable name on the machine, not just the one this system spawned. `kill_tree(pid)` is therefore PID-scoped ONLY — it always targets the exact PID `Popen` returned for a process THIS system spawned, via `taskkill /T /F /PID <pid>` (never an image-name switch, never process enumeration). `_refuse_if_not_own_spawn()` is a structural guard clause at the single `kill_tree` call site that raises `ProcessLaunchError` rather than proceeding if the intended target PID ever diverges from the PID this module's own spawn returned. A standing structural source scan (`backend/tests/test_process_kill_isolation_guard.py`) asserts NO module anywhere under `backend/src/rtb` contains an image-name-based or enumerate-and-kill process-termination pattern — the ONLY permitted termination in the entire codebase is this PID-scoped call. This launcher also never touches a process it did not itself spawn (no foreign-terminal enumeration or exclusivity-kill code path exists); if a future caller ever needed exclusivity against a foreign terminal, the correct behavior is to refuse/raise, never kill it — proven by `TestForeignProcessNeverTargeted` (a foreign process spawned outside the runner survives untouched through a concurrent timeout/kill of our own spawned process).

### Decision: Fail-closed parsing/validation (completed audit fixes)

- `config_gen.BacktestConfig.__post_init__`: strict runtime checks — `deposit` real `int|float` (not bool), finite, > 0; `leverage` `int` (not bool), > 0; `model` `int` in `{0,1,2,3,4}` — `ValueError` before any ini line renders (closes non-string injection via f-string rendering).
- `report._parse_float`: `_US_THOUSANDS_GROUPED_PATTERN` requires a mandatory decimal part: `^-?\d{1,3}(,\d{3})+\.\d+$`. `1,234.56` still de-commas; ambiguous `1,234`/`10,000` (no dot) falls through to `float()` → `ReportParseError` (fail-closed restored).

### Decision: JD residuals — migration 003

New migration `(3, ...)`: `CREATE TRIGGER oos_results_insert_requires_owned_optimized_candidate BEFORE INSERT ON oos_results WHEN NOT EXISTS (SELECT 1 FROM candidates WHERE id = NEW.candidate_id AND campaign_id = NEW.campaign_id AND state = 'OPTIMIZED') BEGIN RAISE(ABORT, ...) END;` — legit path inserts while the candidate is still OPTIMIZED (state UPDATE comes after), so ordering already satisfies it. Plus typed ownership guard in `record_oos_result`: `candidate.campaign_id != campaign.id` → new `CandidateOwnershipError` (`rtb.campaign.errors`), appended as guard 5 (last) so existing guard-order error precedence is untouched.

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/storage/db.py` | Modify | `isolation_level=None`, `busy_timeout`, `transaction()`, close-on-migration-failure |
| `backend/src/rtb/storage/schema.py` | Modify | Per-migration BEGIN/stamp/COMMIT wrapping; migration 003 trigger |
| `backend/src/rtb/storage/repositories.py` | Modify | Remove per-method commits; self-wrap; `register()` race handling |
| `backend/src/rtb/storage/ingest.py` | Modify | One transaction; race re-read outside it |
| `backend/src/rtb/storage/campaigns.py` | Modify | `create`/`append`/`_record` self-wrap in `transaction()` |
| `backend/src/rtb/campaign/{service,machine,limits}.py` | Modify | Explicit transactions per table above |
| `backend/src/rtb/campaign/errors.py` | Modify | Add `CandidateOwnershipError` |
| `backend/src/rtb/tester/process.py` | Modify | Popen + injectable tree-kill + bounded drain |
| `backend/src/rtb/tester/{config_gen,report}.py` | Modify | Numeric/enum validation; fail-closed separator |

## Testing Strategy

| Layer | What | Approach |
|---|---|---|
| Unit (failure injection) | Each atomic op: monkeypatch a mid-sequence step (e.g. `TransitionLogRepository.append`, second INSERT) to raise → assert zero partial/orphaned rows, `conn.in_transaction is False`, connection reusable | Deterministic, in-memory DB |
| Unit | Migration atomicity: append a failing statement to a fake migration → `user_version` unchanged, no partial tables, reopen succeeds | Temp file DB |
| Unit | Tree-kill: dummy Python child spawns a grandchild holding stdout + sleeping → both PIDs dead, `run()` returns within timeout+drain+margin | No real MT5; real-terminal validation deferred |
| Regression | Full existing suite (510 Phase 4 tests incl. write-once/state-binding) passes UNCHANGED | Proves invariant preservation |

## Threat Matrix

Process-integration boundary applies (subprocess kill path). Documentation-like paths, Git repository selection, commit/push state, PR commands: **N/A** — no VCS/PR automation or file-classification change. Applicable case: child spawns grandchildren inheriting pipes; kill of parent alone leaves orphans holding locks and a blocking drain. Safe behavior: whole tree dead, drain bounded, `timed_out=True` surfaced. Failure behavior: `taskkill` itself failing → still bounded drain, error surfaced, never hang. RED tests: dummy child-spawner (above), taskkill-failure fake.

## Migration / Rollout

Single slice: transaction helper + ALL writer refactors land together (autocommit switch invalidates the old implicit-commit pattern). Migration 003 is additive DDL only. Rollback = revert commits; no data migration.

## Open Questions

None blocking. Real-terminal validation of tree-kill deferred by proposal scope.
