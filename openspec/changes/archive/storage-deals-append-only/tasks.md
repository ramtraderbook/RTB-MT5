# Tasks: storage-deals-append-only

## 1. Migration 023

- [x] 1.1 `deals_no_update` and `deals_no_delete`.
- [x] 1.2 `deals_no_reinsert_existing`, a `BEFORE INSERT ... WHEN EXISTS`
  covering BOTH conflict targets: the rowid alias `id` AND the UNIQUE
  `(backtest_id, seq)`.
- [x] 1.3 Purely additive — `CREATE TRIGGER` only, names unused by any
  earlier migration, and NO byte of any prior migration text touched
  (the ledger hashes each one).
- [x] 1.4 Rationale in the migration text: why 021/022 excluded `deals`,
  what evidence changed the decision, and why the FK cascade is
  unreachable rather than merely unlikely.

## 2. Tests

- [x] 2.1 Goldens 1-22 carried forward VERBATIM as copies, not imported
  from the 022 test — a rewrite of that file must not be able to retire
  the pins it holds.
- [x] 2.2 Tail tripwire handed over from 022; 022's own tail assertions
  relaxed to a prefix check with the hand-off stated in place.
- [x] 2.3 Forgery differential: four forgeries (UPDATE, DELETE,
  rowid-conflict REPLACE, unique-key-conflict REPLACE) each run at
  version 22 (must succeed) and 23 (must be refused).
- [x] 2.4 The two REPLACE forgeries are built so the OTHER conflict
  target is not the thing rejecting them, or the pair would prove
  nothing about coverage.
- [x] 2.5 `_raw_connect` leaves `recursive_triggers` OFF and asserts it.
- [x] 2.6 Healthy writes still work, including `seq = 0` under a second
  backtest and the real `DealRepository.create_many`.
- [x] 2.7 Cascade unreachability pinned via `backtests_no_delete`.
- [x] 2.8 Ledger and attestation assertions at version 23.

## 3. The 021 scope pin

- [x] 3.1 021's parametrized `test_untriggered_tables_remain_untriggered`
  (over `["deals", "baselines"]`) became `test_baselines_remains_untriggered`
  — it fired exactly as its docstring intended, so the update states what
  decided `deals` rather than deleting the assertion.
- [x] 3.2 `baselines` stays pinned there, with the reason it was NOT
  decided alongside `deals` written down — the SHAPE does not fit
  (`approve()` legitimately UPDATEs `approved`), not that the risk is
  absent.

## 4. Verification

- [x] 4.1 4012 backend tests pass, `ruff check .` clean.
- [x] 4.2 Independent check on a copy of the live database: 222 deals,
  `SUM(profit) = 137.1` unchanged across the migration, both forgeries
  refused against real rows, attestation verified at 23.

## 5. Judgment Day corrections (applied)

- [x] 5.1 **CRITICAL, round 1**: the change's central justification was
  false. `audit_results.deals_sha256` does NOT hash this table — it
  hashes the live MT5 audit window. Corrected to the real mechanism
  (recompute from stored deals). Caught while the migration constant was
  still editable; the 019 ledger would have frozen it permanently.
- [x] 5.2 Round 1: `schema.py`'s module docstring still said `deals`
  carries no triggers, with no 023 section, despite this module's own
  convention that the docstring is the only editable correction surface.
- [x] 5.3 Round 1: `TestCascadeIsUnreachable` did not discriminate —
  bare `pytest.raises(IntegrityError)` plus a row count passes whichever
  guard fires. Now matches the `backtests` message.
- [x] 5.4 Round 2: that counterfactual is now EXECUTED, not asserted
  (`test_dropping_the_parent_guard_is_caught_downstream`). A re-judgment
  argued from PRAGMA semantics that an FK cascade would not fire the
  child's BEFORE DELETE trigger with `recursive_triggers` OFF; measured
  on SQLite 3.50.4, it does — the opposite of `INSERT OR REPLACE`'s
  implicit delete. Prose could not settle it, so a test does.
- [x] 5.5 Round 2: the round-1 fix introduced its OWN overclaim —
  "the recompute path above is the whole exposure". System A recomputes
  from `deals` too (`campaign.montecarlo_gate` and `orchestrator.driver`
  → `extract_pnl_series`). All three call sites are now named.
- [x] 5.6 Round 2: the `baselines` exclusion was justified with "no hash
  depends on it", which is false — `compute_audit_hash()` reads
  `Baseline.backtest_id`. Restated on the real ground: the SHAPE does
  not fit, because `approve()` legitimately UPDATEs `approved`.
- [x] 5.7 Round 2: "`baselines` is empty" was a present-tense deployment
  claim heading into an immutable constant; now explicitly marked as
  such.

## 6. Follow-ups (NOT this change)

- [ ] 6.1 **`baselines` needs a column-scoped guard.** It carries the
  same reference-moving exposure one hop up — the active row decides
  which backtest gets recomputed, and `compute_audit_hash()` reads
  `Baseline.backtest_id` from it, a value that is NOT a persisted
  `audit_results` column and so lives only inside the opaque hash. An
  append-only rule cannot be used: `approve()` legitimately runs
  `UPDATE baselines SET approved = 0`. The guard has to permit that flip
  and freeze the rest. Not urgent today only because the table is empty.
