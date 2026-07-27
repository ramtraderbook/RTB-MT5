# Tasks: Storage Migration Attestation (R2-C7)

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | PR1a ~400, PR1b ~200, PR2 ~300-350; total ~900-950 |
| 400-line budget risk | High |
| Chained PRs recommended | Yes |
| Suggested split | PR1a → PR1b → PR2 (feature-branch chain) |
| Delivery strategy | auto-chain |
| Chain strategy | feature-branch-chain |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: feature-branch-chain
400-line budget risk: High

Rationale: migration 019 (ledger DDL) and its adoption/backfill logic are append-only-inseparable — shipping 019 without backfill permanently strands already-adopted v18 databases. That forces PR1 to ~550-620 lines against a 400-line budget. Design's own fallback splits adversarial tests (race/bless/atomicity edge cases) into a chained PR1b, keeping PR1a near 400. PR2 (`verify_migration_attestation()` + its tests + spec sync) is independently deliverable once 019 exists.

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | Migration 019 DDL + hashing + adoption/backfill, core tests | PR1a (base: feature/`rtb-storage-migration-attestation`) | `./.venv/Scripts/python.exe -m pytest backend/tests/test_storage_schema_migration_019.py -q -k "not race and not bless"` | N/A — pure `sqlite3` storage-layer change, no MT5 terminal dependency; tests use real on-disk SQLite files via `tmp_path` | Revert schema.py/errors.py additions; no prior deployment has consumed version 19 yet |
| 2 | Adversarial tests: concurrency non-regression, bless override, extra atomicity edges | PR1b (base: PR1a branch) | `./.venv/Scripts/python.exe -m pytest backend/tests/test_storage_schema_migration_019.py -q` | N/A — same as unit 1; concurrency test simulates the loser path via monkeypatch, mirroring `TestConcurrentColdStartMigrationRace` | Revert the added test classes only; production code from PR1a is untouched |
| 3 | `verify_migration_attestation()` + its tests + spec delta review | PR2 (base: PR1b branch) | `./.venv/Scripts/python.exe -m pytest backend/tests/test_storage_attestation.py -q` | N/A — same as unit 1 | Revert `attestation.py`'s verify function and its test file; ledger table from PR1a/1b is unaffected |

Feature-branch-chain: PR1a bases on the tracker branch `feature/rtb-storage-migration-attestation`; PR1b bases on PR1a's branch; PR2 bases on PR1b's branch. Only the tracker branch merges to `main`. Retarget/rebase any child PR that shows a prior slice's diff.

## Phase 1: Errors (PR1a)

- [x] 1.1 Add `SchemaAttestationMismatchError(StorageError)` to `backend/src/rtb/storage/errors.py` — raised by the adoption path when replayed 1..18 schema hash disagrees with the live schema; docstring states no mutation occurs (no ledger row, no DDL, `user_version` untouched) before this is raised.
- [x] 1.2 Add `MigrationLedgerMismatchError(StorageError)` to the same file — raised only by `verify_migration_attestation()` (PR2), never by `apply_migrations()`. Docstring must state plainly this check runs AFTER migrations commit (detection, not prevention).
- [x] 1.3 Update `errors.py`'s `__all__` list with both new names, alphabetically ordered per existing convention.

## Phase 2: Schema DDL + hashing helpers (PR1a)

- [x] 2.1 In `backend/src/rtb/storage/schema.py`, add `_MIGRATION_019_SCHEMA_MIGRATIONS_LEDGER` constant: STRICT `schema_migrations(version INTEGER PRIMARY KEY, script_sha256 TEXT NOT NULL, schema_sha256 TEXT NOT NULL, applied_at_utc TEXT NOT NULL, source TEXT NOT NULL CHECK (source IN ('executed','backfilled','blessed')))` plus CHECKs `(source='executed') = (version>=19)` and `(source<>'blessed' OR version=18)`, mirroring the `no_update`/`no_delete` write-once trigger shape from migrations 007/011/015 (`schema_migrations_no_update`, `schema_migrations_no_delete`, both `RAISE(ABORT, ...)`).
- [x] 2.2 Add a module-level docstring block above the constant (matching the style at lines 92-118, 254-347) explaining: two-hash attestation purpose, verify-then-adopt semantics, and that this constant holds DDL only — no INSERT literals (those are wrapper-injected per-run).
- [x] 2.3 Add `_canonical_schema_sha256(conn)` helper: `SELECT type,name,tbl_name,COALESCE(sql,'') FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name`, join rows with `\x1f`, rows with `\x1e`, `sha256().hexdigest()`. Must exclude `sqlite_stat*` tables and autoindexes explicitly via the `NOT LIKE 'sqlite_%'` filter (autoindex names already start with `sqlite_autoindex_`).
- [x] 2.4 Add `_script_sha256(text)` helper: `sha256(text.encode()).hexdigest()` — byte-identical to `test_storage_schema_migration_006.py::_sha256` so it stays cross-checkable against the existing golden constants.

## Phase 3: `apply_migrations()` wiring + adoption backfill (PR1a)

- [x] 3.1 Add `adopt_mismatched_schema: bool = False` keyword-only parameter to `apply_migrations()`. `db.connect()` must NOT pass this kwarg (design decision 3) — verify no call site in `backend/src/rtb/storage/db.py` is touched.
- [x] 3.2 When applying migration 019 specifically: before building the script, if `current_version(conn) == 18` and no `schema_migrations` table exists, replay migrations 1..18 in-memory (`sqlite3.connect(":memory:")`, apply each `MIGRATIONS` entry), compute `_canonical_schema_sha256()` of the replay, and compare to `_canonical_schema_sha256(conn)` of the live database.
  - Match → build one script that: creates `schema_migrations`, backfills rows 1..18 with `source='backfilled'` using replay-computed `script_sha256`/`schema_sha256` and a single adoption timestamp, inserts migration 019's own row with `source='executed'`, all inside the existing `BEGIN IMMEDIATE...COMMIT` script text.
  - Mismatch AND `adopt_mismatched_schema=False` → raise `SchemaAttestationMismatchError` BEFORE constructing any SQL string — zero mutation.
  - Mismatch AND `adopt_mismatched_schema=True` → backfill 1..17 as `'backfilled'`, row 18 as `'blessed'` with the OBSERVED live hash (not the replay hash) instead of raising.
- [x] 3.3 For every migration version >= 19 applied normally (fresh DB path, no pre-019 v18 database), the ledger INSERT (`source='executed'`) must be appended into that version's own script text — same `BEGIN IMMEDIATE...COMMIT` unit as the DDL and the `PRAGMA user_version` bump, so INSERT and DDL commit/rollback together (spec `storage-transactions`, new scenario).
- [x] 3.4 Extend the loop's existing race-recovery comment (~line 1948-1969) with one line noting: the ledger PK on `version` gives an additional structural double-apply lock on top of the existing `current_version()` re-check, so a race loser cannot produce a duplicate or missing ledger row.
- [x] 3.5 Register `(19, _MIGRATION_019_SCHEMA_MIGRATIONS_LEDGER)` in the `MIGRATIONS` tuple.

## Phase 4: Core tests — happy path, atomicity, mismatch, golden cross-check (PR1a)

- [x] 4.1 Create `backend/tests/test_storage_schema_migration_019.py`. Test fresh-DB path: `apply_migrations(conn)` from version 0 reaches 19; every version 1..19 has exactly one `schema_migrations` row, versions 1..18 `source='backfilled'`... — wait: for a FRESH database (never at v18 pre-ledger), confirm rows 1..18 land as `'backfilled'` too (bootstrap-honesty rule: this process just executed them, but the CHECK still refuses `'executed'` for version < 19) — assert the CHECK constraint would reject an `'executed'` row for version < 19 (attempt a raw `UPDATE`/direct `INSERT` and expect failure).
- [x] 4.2 Test verify-then-adopt on a pre-019 v18 database with a schema matching replay exactly: rows 1..18 `source='backfilled'`, row 19 self-reported source (plan-defect resolution: `source='executed'`, per the DDL CHECK — see design.md/tasks.md notes; NOT `'self'`, which the DDL's CHECK admits no room for); confirm no ledger row claims to attest its own genesis.
- [x] 4.3 Test verify-then-adopt mismatch: hand-craft a v18 database whose live schema diverges from a clean 1..18 replay (e.g. an extra index). Assert `SchemaAttestationMismatchError` is raised, `PRAGMA user_version` is still 18 afterward, `schema_migrations` table does not exist, and no other table was mutated.
- [x] 4.4 Test atomicity: force migration 019's `executescript()` to fail mid-script (monkeypatch or a deliberately broken script variant) and assert `conn.rollback()` leaves both `user_version` and the (absent) `schema_migrations` table exactly as before — no orphaned ledger row, no DDL-without-ledger-row state.
- [x] 4.5 Golden-hash cross-check task: assert `schema._script_sha256(schema._MIGRATION_001_INITIAL_SCHEMA)` through `_MIGRATION_006_SENSITIVITY_RESULTS` equal the existing `_MIGRATION_001_GOLDEN_SHA256`..`_MIGRATION_006_GOLDEN_SHA256` constants imported from `test_storage_schema_migration_006.py` (or duplicated locally with an explicit comment pointing at that file as the source of truth) — this is the ledger's external trust root, not an incidental check.
- [x] 4.6 Full-suite + lint gate for PR1a: run `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` and `ruff check backend/src/rtb/storage backend/tests/test_storage_schema_migration_019.py`; both must pass before opening PR1a.

## Phase 5: Concurrency non-regression (PR1b, chained on PR1a)

- [x] 5.1 **CLOSED — the test found a genuine PR1a defect; the defect is now fixed.** Original finding, reproduced independently by the orchestrator before any code was touched: script CONSTRUCTION for version >= 19 sat OUTSIDE the `try/except` holding the R1 cold-start re-check, and that construction is not a pure string operation — it reads the live schema and can raise `SchemaAttestationMismatchError` on its own. A winner committing 019 between the loser's stale `current_version()` read and the loser's construction left the live schema already containing `schema_migrations`, which a clean 1..18 replay never has, so the loser raised on a SPURIOUS mismatch instead of no-oping. **Fix**: moved the construction inside the same `try` (`schema.py`, `apply_migrations()`), routing the spurious mismatch into the EXISTING race re-check rather than adding a second parallel guard. A genuine mismatch is unaffected — with no concurrent writer the re-check finds `user_version` unadvanced and re-raises, so the zero-mutation refusal contract is preserved (verified). Original finding text follows for the record:
- [x] 5.1 (original finding) In `test_storage_schema_migration_019.py`, added `TestConcurrentMigration019RaceNonRegression` mirroring `TestConcurrentColdStartMigrationRace` (`backend/tests/test_storage_db_resilience.py:326`) exactly as specified: a loser whose `current_version()` first read is stale (monkeypatch) races against a concurrent winner that already committed 019 including its ledger row. The required assertion (no exception, no duplicate/missing ledger row for version 19) currently **FAILS** against unmodified PR1a `schema.py`: `_migration_019_backfill_sql()` performs its own unprotected live `_canonical_schema_sha256(conn)` read/compare OUTSIDE the `try/except` that the R1 re-check lives inside, so when a winner's commit lands between the loser's stale `current_version()` read and the loser's own backfill-hash read, the loser sees a live schema that already includes `schema_migrations` itself (which a 1..18 replay never has) — a spurious mismatch — and raises `SchemaAttestationMismatchError` directly, never reaching the re-check path. See the test class's own docstring for the full reproduction and the recommended production fix shape. Left as a FAILING test per PR1b's adversarial-tests-only, production-code-untouched scope; requires a PR1a follow-up to close.
- [x] 5.2 Assert the existing R1 cold-start no-op logic for migrations 1-18 is unchanged by the ledger's addition — added `TestConcurrentMigration019RaceNonRegression::test_r1_cold_start_shape_for_migrations_1_through_18_unchanged_with_target_19`, the original race shape (out-of-band migration 1 + stale `current_version()`) driven to `target_version=19`; passes, confirming 1-18's own race behavior is unchanged by the ledger.

## Phase 6: Bless path + override kwarg tests (PR1b)

- [x] 6.1 Test `apply_migrations(conn, adopt_mismatched_schema=True)` on a mismatched v18 database: rows 1..17 `'backfilled'`, row 18 `'blessed'` with the OBSERVED live hash (assert it differs from the replay hash that would have been used on the match path), row 19 `'executed'`. Implemented as `TestBlessOverridePath` (2 tests); passes.
- [x] 6.2 Confirm `db.connect()` never passes `adopt_mismatched_schema` — implemented as `TestOverrideKwargNeverAmbient::test_db_connect_source_never_passes_the_override_kwarg` (source-scan via `inspect.getsource`); passes.
- [x] 6.3 Test that an env-var-based override does NOT exist — implemented as `TestOverrideKwargNeverAmbient::test_no_environment_variable_influences_apply_migrations` (5 plausible env-var names, upper and lower case); passes.

## Phase 7: Additional atomicity/edge tests (PR1b)

- [x] 7.1 Test write-once triggers on `schema_migrations`: `UPDATE`/`DELETE` on any row (backfilled, blessed, or executed) raises via the `no_update`/`no_delete` triggers. Implemented as `TestWriteOnceAcrossAllSourceKinds` (6 tests, all three source kinds); passes.
- [x] 7.2 Test migrations 001-018's own write-once triggers (`design_json` immutable, `terminal_immutable`, `fingerprint` immutable) are untouched by 019 — implemented as `TestMigrations007Through018GoldenHashUnaffected`, cross-checking `schema._script_sha256()` for versions 007-018 against the golden hashes already pinned in `test_storage_schema_migration_018.py`; passes, no diff in migrations 1-18's constant text.
- [x] 7.3 Full-suite + lint gate for PR1b: ran `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` → **1 failed (task 5.1's documented defect), 3352 passed, 7 deselected** (baseline 3339 passed + 13 new passing PR1b tests) and `ruff check backend/tests/test_storage_schema_migration_019.py` → **All checks passed**. The one failure is the intentional, documented adversarial finding from task 5.1, not an authoring defect; no other regression.

## Phase 8: `verify_migration_attestation()` (PR2, chained on PR1b)

- [ ] 8.1 Create `backend/src/rtb/storage/attestation.py`. Add `verify_migration_attestation(conn) -> AttestationReport` (frozen dataclass: `verdict: Literal['verified','verified-blessed-genesis']`, source counts per `'executed'/'backfilled'/'blessed'`). Module docstring states this is explicit-call-only — never invoked on plain `db.connect()`.
- [ ] 8.2 Implement the live-vs-replay compare: replay 1..N in-memory using the same helpers as `schema.py`'s adoption path (import `schema` top-level from `attestation.py`; `schema.py` keeps a function-local import of `attestation` if it ever needs it, breaking the import cycle per design decision 6).
- [ ] 8.3 Three outcomes: clean match → `verdict='verified'`; ledger has a `'blessed'` row → `verdict='verified-blessed-genesis'`; live schema hash disagrees with a fresh replay → raise `MigrationLedgerMismatchError` with a docstring/message stating explicitly this is POST-COMMIT detection, not prevention (the migrations that produced the mismatch already committed).
- [ ] 8.4 Handle the ledger-absent case explicitly (pre-019 database that was never adopted): report it as its own distinguishable outcome rather than silently treating it as "ok" — per design's three-outcomes requirement (clean match; backfilled-present; ledger absent).

## Phase 9: `test_storage_attestation.py` (PR2)

- [ ] 9.1 Create `backend/tests/test_storage_attestation.py`. Test clean-match verdict on a freshly migrated database.
- [ ] 9.2 Test `'verified-blessed-genesis'` verdict against a database adopted via `adopt_mismatched_schema=True`.
- [ ] 9.3 Test `MigrationLedgerMismatchError` is raised when a schema is tampered with post-migration (e.g. `ALTER TABLE` after `apply_migrations()` completes) and `verify_migration_attestation()` is called explicitly — assert the error message/docstring communicates post-commit detection.
- [ ] 9.4 Test the ledger-absent outcome is reported distinctly, not conflated with `'verified'`.
- [ ] 9.5 Test `verify_migration_attestation()` is never called implicitly from `db.connect()` (source-scan or call-graph assertion).

## Phase 10: Spec sync + final verification (PR2)

- [ ] 10.1 Review `openspec/changes/rtb-storage-migration-attestation/specs/storage-migration-attestation/spec.md` and `specs/storage-transactions/spec.md` against the shipped implementation; adjust scenario wording only if implementation diverged from the delta spec text (no new requirements).
- [ ] 10.2 Full-suite + lint gate for PR2: `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` and `ruff check backend/src/rtb/storage/attestation.py backend/tests/test_storage_attestation.py`; confirm the whole 001-019 golden-hash chain (Phase 4.5's cross-check) still passes unmodified.
