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

- [x] 3.1 `deals` removed from `test_untriggered_tables_remain_untriggered`
  — it fired exactly as its docstring intended, so the update states what
  decided it rather than deleting the assertion.
- [x] 3.2 `baselines` stays pinned there, with the reason it was NOT
  decided alongside `deals` written down.

## 4. Verification

- [x] 4.1 4012 backend tests pass, `ruff check .` clean.
- [x] 4.2 Independent check on a copy of the live database: 222 deals,
  `SUM(profit) = 137.1` unchanged across the migration, both forgeries
  refused against real rows, attestation verified at 23.

## 5. Follow-ups (NOT this change)

- [ ] 5.1 `baselines` is still unconstrained and still empty. Revisit if
  anything ever hashes or attests over it.
