# Tasks: storage-rowid-reinsert-guards

## 1. Migration 022

- [x] 1.1 Add `_MIGRATION_022_ROWID_REINSERT_GUARDS`: eight
  `*_no_reinsert_rowid` `BEFORE INSERT` triggers, one per table whose
  existing guard tests only a domain key.
- [x] 1.2 Add ONLY the missing rowid arm. Do not restate each table's
  domain-key rule — its existing trigger already enforces that with its
  own message, and duplicating it would mean two places to keep in step.
- [x] 1.3 Verify no byte of migrations 001-021 changed (the ledger
  hashes each migration's text).

## 2. Scope, derived rather than guessed

- [x] 2.1 A first pass grepped for `id = NEW.id` and wrongly flagged
  `schema_migrations`, whose rowid alias is `version` and which
  migration 021 already covers under that name. Re-derived by reading
  each table's REAL `INTEGER PRIMARY KEY` column, which also surfaced
  `campaign_robustness_configs` that the narrower reading had missed.
- [x] 2.2 Confirm no production insert supplies an explicit `id` for any
  of the eight, so `NEW.id` is NULL and the guard cannot fire on a
  sanctioned write.

## 3. Tests

- [x] 3.1 The differential: the same forging statement SUCCEEDS at v21
  (replacing in place, row count unchanged — which is what made it
  silent) and is REFUSED at v22, on raw connections with
  `recursive_triggers` OFF.
- [x] 3.2 The domain-key guard still fires, with its own message, for a
  genuine duplicate pair — the new arm must not take over the existing
  rule.
- [x] 3.3 A legitimate append still works.
- [x] 3.4 STRUCTURAL: enumerate every table with a `BEFORE INSERT`
  guard, derive its primary-key column from the DDL, and assert the arm
  is present. This is the test that keeps the set from drifting, and it
  is written the way the scope should have been derived in the first
  place.
- [x] 3.5 Hand the exact-tail version tripwire forward from
  `test_storage_schema_migration_021.py`.
- [x] 3.6 Full suite (3948 passed, from 3908) + `ruff check .`.

## 4. Verification beyond the suite

- [x] 4.1 Reproduced the `oos_results` scenario end to end through the
  real campaign state machine: two campaigns driven normally, the
  victim's write-once OOS row destroyed and replaced by the attacker's.
  Re-run after the fix: refused, victim intact.
- [x] 4.2 Applied to a copy of the LIVE production database: v21 → v22,
  every row count preserved, `integrity_check` ok, attestation
  `verified`.

## 5. Judgment Day corrections (applied)

Round 1: no CRITICAL. One judge returned zero findings after deriving
the eight-table set independently and additionally proving a NINTH
candidate safe -- `strategy_designs`' partial UNIQUE on `candidate_id`
is unexploitable, because the table's CHECK forces `candidate_id` NULL
on every INSERT. The other judge found the following.

- [x] 5.1 The MODULE DOCSTRING still said, in the present tense, that
  the rowid residual "is deliberately NOT addressed here ... recorded as
  a follow-up" -- which migration 022, in the same file, closes. Added a
  022 paragraph and reframed the 021 text as history.

  The judge's sharpest point: the mirrored wording INSIDE
  `_MIGRATION_021`'s own text is ledger-frozen and correctly cannot be
  updated, which makes the docstring the ONE place the correction can
  live. Missing it there would have left the file's only mutable
  narrative contradicting its own schema.

- [x] 5.2 The structural test silently `continue`d when its
  primary-key regex found no match, so a future table declaring its
  rowid alias through a table-level `PRIMARY KEY (x)` clause would have
  been exempted with no signal -- reintroducing precisely the vacuous
  pass the test exists to prevent. Now asserts instead of skipping, with
  a message saying to extend the derivation.

- [x] 5.3 The v22 refusal matched only the substring `already exists`.
  `campaign_tick_datasets` carries a second BEFORE INSERT trigger whose
  message reads "dataset already recorded", so pinning the new guard's
  full wording keeps the differential unambiguous.

- [x] 5.4 Re-verified after the corrections: 3948 passed, ruff clean,
  and migration 022's golden hash UNCHANGED -- the corrections touched
  only module prose and tests, never migration text.
