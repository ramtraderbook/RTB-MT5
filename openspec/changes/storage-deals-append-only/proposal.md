# Proposal: Make `deals` Append-Only

## Intent

`deals` rows are hashed into `audit_results.deals_sha256`. Audit verdicts
already recorded therefore depend on those rows not changing — while
nothing stopped them from changing. `UPDATE deals SET profit = 0` and
`DELETE FROM deals` were both accepted, including through a connection
this codebase opened. A per-deal row silently altered under a frozen
`backtests` summary makes a stored audit hash attest to data that no
longer exists.

Migration 023 adds three triggers: `deals_no_update`, `deals_no_delete`
and `deals_no_reinsert_existing`.

## Why this is a decision, not a bug report

Changes `storage-write-once-replace-guard` (021) and
`storage-rowid-reinsert-guards` (022) both recorded `deals` as
deliberately out of scope, on honest ground: it carried no triggers and
had never DECLARED itself write-once, so constraining it is a new
mutability policy about existing data rather than the repair of a stated
guarantee. 021 went further and pinned that boundary in a test whose
docstring said "deciding otherwise later has to edit a test that says
so."

That test did its job — it failed the moment 023 landed, and the
maintainer decision it was waiting for is what unblocked this change.
`baselines` stays untriggered and stays pinned in that same test,
because the evidence that decided `deals` does not exist for it: no hash
depends on it, and approval provenance is protected elsewhere.
Constraining it would be symmetry rather than a reason.

## Why this breaks nothing

`deals` has exactly ONE writer anywhere under `backend/src/rtb` — the
`INSERT INTO deals` in `DealRepository` (single-row and `create_many`
alike). There is no `UPDATE deals` and no `DELETE FROM deals` in the
source at all, not even on a re-ingest path. Every insert omits the `id`
column, so `NEW.id` is NULL in a BEFORE INSERT trigger and the rowid arm
of the reinsert guard cannot fire on a sanctioned write.

**The FK cascade does not fight the DELETE guard.**
`deals.backtest_id` REFERENCES `backtests (id) ON DELETE CASCADE`, so
deleting a backtest would cascade here. It cannot: `backtests` has
carried `backtests_no_delete` since migration 014, so the parent DELETE
never completes in the first place. That unreachability is now pinned by
a test, so a future relaxation of `backtests_no_delete` surfaces as a
failure here rather than as a silent deletion of hashed evidence.

## Conflict-target coverage

`INSERT OR REPLACE` overwrites on ANY uniqueness conflict, so a guard
covering one key admits the other. `deals` has two: the rowid alias `id`
and the UNIQUE `(backtest_id, seq)`. The single `WHEN EXISTS` covers
both explicitly — and the healthy-write test inserts `seq = 0` under a
SECOND backtest, which a guard keyed on `seq` alone would have refused.

## Verification

- 4012 backend tests pass (from 3972), `ruff check .` clean.
- **The differential is the evidence.** Every forgery runs TWICE: at
  version 22 it must SUCCEED, at 23 it must be refused. Without the v22
  half, a refusal could not be attributed to the new triggers rather
  than to a constraint that was already there — and `deals` has a UNIQUE
  that rejects two of these on its own.
- Guards are exercised through `sqlite3.connect` directly, leaving
  `recursive_triggers` at SQLite's DEFAULT (OFF) — the configuration of
  every connection this codebase did not open, and the one the
  `BEFORE INSERT ... WHEN EXISTS` shape exists to be independent of.
- Healthy writes are proven separately through the real
  `DealRepository.create_many`, not a hand-rolled INSERT. A trigger that
  refused everything would pass every refusal test.
- **Independent verification on real data**: migration 023 applied to a
  copy of the live database (222 deals, `SUM(profit) = 137.1`). Row
  count and profit sum identical before and after; both forgeries
  refused against real rows; attestation verifies at version 23
  (5 executed, 18 backfilled, 0 blessed).

## Deliberately not included

`baselines`, per the reasoning above.
