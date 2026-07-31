# Tasks: storage-baselines-column-scoped-guard

## 1. Measure the legitimate surface before designing the rule

- [x] 1.1 Confirm across production AND tests: exactly ONE `UPDATE
  baselines` statement, ZERO `DELETE FROM baselines`.
- [x] 1.2 Confirm promotion is always a fresh `INSERT`, never an
  `UPDATE ... SET approved = 1` — so the only transition is 1 → 0.
- [x] 1.3 Confirm both writers (`create()`, `approve()`) OMIT `id`, so
  `NEW.id` is NULL and the rowid guard arm cannot fire on a sanctioned
  write.
- [x] 1.4 Confirm the second conflict target is a PARTIAL unique index
  (`(strategy_id) WHERE approved = 1`), not a plain one.

## 2. Migration 024

- [x] 2.1 `baselines_no_delete`.
- [x] 2.2 `baselines_update_only_demotes` — permits ONLY `approved` 1→0
  with `id`, `strategy_id`, `backtest_id`, `analytics_json` and
  `created_at_utc` all unchanged.
- [x] 2.3 Note in the text that every column is NOT NULL, so each
  equality in the `WHEN` clause is free of the three-valued-logic trap
  that could otherwise leave the clause neither true nor false.
- [x] 2.4 `baselines_no_reinsert_existing` covering BOTH conflict
  targets, with the active-slot arm testing both sides' `approved`.
- [x] 2.5 Purely additive; no byte of any prior migration text touched.
- [x] 2.6 Record in the migration text why 021-023 excluded this table
  and what changed — the measurement, not the risk assessment.

## 3. Tests

- [x] 3.1 Goldens 1-23 carried forward VERBATIM as copies.
- [x] 3.2 Tail tripwire handed over from 023; 023's own tail assertions
  relaxed to a prefix check with the hand-off stated in place.
- [x] 3.3 Eight-forgery differential, each at v23 (must succeed) and v24
  (must be refused), including `demote_but_also_repoint` — which a rule
  checking only `approved` would have let through.
- [x] 3.4 Sanctioned-path tests through the REAL repository:
  demote-then-promote, `create()` both approved and unapproved, a second
  lineage with its own active row, an inactive append under an
  already-active lineage.
- [x] 3.5 A duplicate active row still raises `sqlite3.IntegrityError`,
  so the error CLASS callers catch is unchanged — only which statement
  reports it first.
- [x] 3.6 Ledger, attestation and downgrade assertions at version 24.

## 4. The 021 decision pin, now fully discharged

- [x] 4.1 Both deferred tables are decided, so the pin no longer guards
  an open question. It now asserts BOTH are constrained, so reverting
  either surfaces where the reasoning is written down.
- [x] 4.2 `schema.py`'s module docstring updated — it is the only
  editable surface once a migration is attested, and it still said
  `baselines` was unconstrained.

## 5. Verification

- [x] 5.1 4066 backend tests pass, `ruff check .` clean.
- [x] 5.2 Independent check on a copy of the live database: a baseline
  seeded against a real backtest, then repointing / deletion /
  analytics-rewriting all refused, the sanctioned demote accepted,
  stored deals unchanged, attestation verified at 24.

## 6. Follow-ups

None. Both tables migration 021 deferred are now decided.
