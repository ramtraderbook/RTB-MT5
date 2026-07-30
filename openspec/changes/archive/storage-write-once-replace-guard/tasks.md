# Tasks: storage-write-once-replace-guard

## 1. Migration

- [x] 1.1 Add `_MIGRATION_021_WRITE_ONCE_REINSERT_GUARDS` to
  `backend/src/rtb/storage/schema.py`: four `BEFORE INSERT ... WHEN EXISTS`
  triggers (`schema_migrations_no_reinsert_existing`,
  `backtests_no_reinsert_existing`, `strategies_no_reinsert_existing`,
  `transition_log_no_reinsert_existing`), each covering that table's PK
  **and every UNIQUE constraint**. CREATE-only, names unused by any prior
  migration, so nothing in `sqlite_master` is superseded.
- [x] 1.2 Append `(21, _MIGRATION_021_WRITE_ONCE_REINSERT_GUARDS)` to `MIGRATIONS`.
- [x] 1.3 Verify NO byte of `_MIGRATION_001`..`_MIGRATION_020` changed — the
  ledger hashes each constant's text, so a comment edit inside one would
  break every existing database's attestation.

## 2. Prose correction (outside every migration constant)

- [x] 2.1 Correct the module docstring's migration-014 paragraph: the pair
  mirrors only the UPDATE/DELETE **half** of `oos_results`'s triggers.
  State plainly that 014's own inline "exactly mirroring" overstated it,
  and that 014's text is frozen because the ledger hashes it.
- [x] 2.2 Add the migration-021 paragraph to the module docstring, including
  the deliberate exclusion of `deals`/`baselines`.

## 3. Tests

- [x] 3.1 Hand the exact-tail version pin forward from
  `test_storage_schema_migration_020.py` to the new file, per the same
  hand-off `test_storage_schema_migration_019.py:565-574` performed.
- [x] 3.2 Create `backend/tests/test_storage_schema_migration_021.py`:
  golden hashes for 001-020 carried verbatim, 021's own golden, gapless
  tuple + tail tripwire, table set unchanged, ledger row, attestation,
  downgrade refused, upgrade from v20, RAISE-lint.
- [x] 3.3 Write the bypass tests as a DIFFERENTIAL: the identical forging
  statement must be shown to SUCCEED at v20 and be REFUSED at v21, on raw
  connections with `recursive_triggers` OFF. A refusal-only test would
  pass just as happily if the bug had never existed.
- [x] 3.4 Pin the no-regression half: production-shaped inserts succeed,
  a duplicate plain insert still raises `IntegrityError`, and
  `StrategyRepository.register()` still returns its typed duplicate errors.
- [x] 3.5 State the `deals`/`baselines` exclusion as an intentional test,
  so reversing it requires editing a test that says so.

## 4. Verification

- [x] 4.1 Full backend suite + `ruff check .`.
- [x] 4.2 Apply to a COPY of the live production database; assert row
  counts preserved, `integrity_check` ok, attestation `verified`.
- [x] 4.3 Re-run all four forgeries against that upgraded live copy from a
  raw external connection; all four must be refused.
- [x] 4.4 Cross-check migration hashes 001-020 across three independent
  sources (code, live ledger rows, test pins).

## 5. Round-1 judgment corrections (applied)

- [x] 5.1 Remove EVERY line-number citation from migration 021's constant
  and cite by symbol/trigger name instead. The constant's text is
  sha256-attested in the write-once ledger, so a citation frozen there is
  permanently uncorrectable — and three of them were already stale at
  HEAD, shifted by this change's own inserted lines.
- [x] 5.2 Correct `transition_log`'s attribution: it is created by
  migration 002 alongside `campaigns`, not by migration 001.
- [x] 5.3 Stop the prose implying `oos_results` is fully covered. State
  explicitly that a guard testing only its domain key, without the
  `id = NEW.id` arm, still admits a rowid-conflict REPLACE — and that
  this residual is pre-existing and out of scope.
- [x] 5.4 Add tests pinning that 021's own four triggers cover EVERY
  conflict target INDEPENDENTLY (rowid alone; each UNIQUE alone). A
  forgery tripping several constraints at once would pass even if only
  one arm were implemented.

## 6. Follow-up (NOT this change)

- [ ] 6.1 **Close the rowid arm on the pre-existing guards.** Migration
  021 guarantees only that no table declares itself write-once while
  lacking a BEFORE INSERT guard ENTIRELY. Several guards added by
  migrations 002-020 test only their domain key and omit `id = NEW.id`,
  so a REPLACE reusing an existing rowid under a fresh domain key passes
  the guard, conflicts on the primary key, and destroys the existing
  row. Raised by one of two judges in this change's round-1 review and
  classified `pre-existing`. Candidates to audit: `oos_results`,
  `approved_packages`, `walk_forward_results`, `sensitivity_results`,
  `monte_carlo_results`, `optimization_results`,
  `campaign_tick_datasets`. `oos_results` is the priority — it holds the
  single write-once OOS look the whole campaign contract rests on, and
  its other BEFORE INSERT guards (`..._requires_owned_optimized_
  candidate`, `..._requires_active_campaign`) are satisfiable by any
  second campaign running normally, so the domain-key guard is the only
  thing standing between two live campaigns. Each table needs its own
  reproduction before a fix; do NOT fold them into one blind sweep.
- [ ] 6.2 Decide whether `deals` should be write-once. Its rows sit under a
  frozen `backtests` summary and are covered by
  `audit_results.deals_sha256`, and today `UPDATE deals SET profit=0` and
  `DELETE FROM deals` are both accepted even through `db.connect()`. This
  is a mutability policy decision, not a repair, and needs its own change.
