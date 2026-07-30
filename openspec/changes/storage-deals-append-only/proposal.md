# Proposal: Make `deals` Append-Only

## Intent

These rows are never read as a stored *result*. They are **recomputed**
into decision evidence, on both systems, every time — three call sites,
all through `DealRepository.list_for_backtest()`:

- **System B** — `compare_run_to_active_baseline()` runs
  `compute_deal_analytics()` over the active baseline's deals on each
  audit, deliberately not trusting a persisted snapshot so comparisons
  always reflect current analytics logic.
- **System A** — `campaign.montecarlo_gate` and the Monte Carlo binding
  in `orchestrator.driver` both feed the OOS run's deals through
  `extract_pnl_series()` into the robustness verdict.

Nothing stopped those rows from changing: `UPDATE deals SET profit = 0`
and `DELETE FROM deals` were both accepted, including through a
connection this codebase opened.

So one altered deal silently moves a reference **future** verdicts are
measured against, on either system, and the deviation it produces is
indistinguishable from a real one.

Migration 023 adds three triggers: `deals_no_update`, `deals_no_delete`
and `deals_no_reinsert_existing`.

### The justification this change first shipped with was wrong

The initial draft — of the proposal, the migration text, and two test
docstrings — claimed `deals` rows are hashed into
`audit_results.deals_sha256`. They are not. That column hashes the LIVE
MT5 audit window (`mt5client.history.get_deals()` →
`adapt_live_deals()` → `_exclude_cash_flow_deals()` →
`compute_deals_sha256()`) and never reads this table.

A Judgment Day judge caught it; the claim was verified false directly
against `audit/runner.py` before anything was rewritten. It is recorded
here rather than quietly replaced for two reasons. First, the mistaken
belief is actively harmful: a reader who holds it expects tampering with
`deals` to be detectable against a stored hash, and it is not. Second,
this is the repository's documented signature defect — prose
overclaiming a protection the code does not provide — and it very nearly
got frozen into an attested migration constant, where it could never
have been corrected in place.

It was caught because 023 had not yet been applied to any database, so
the constant was still editable. The correction also lives in
`schema.py`'s module docstring, which is the only editable surface once
a migration is attested.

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
`baselines` stays untriggered and stays pinned in that same test — but
**not because it is safe**, which is what an earlier draft of this
proposal claimed. It carries the same exposure one hop up: the active
`baselines` row decides *which* backtest gets recomputed, and
`compute_audit_hash()` takes `active_baseline_identity =
str(Baseline.backtest_id)` from it — a value that is not a persisted
`audit_results` column, so it lives only inside the opaque hash.

What excludes it is the **shape**, not the risk.
`BaselineRepository.approve()` legitimately issues `UPDATE baselines SET
approved = 0` to retire the previous baseline, so an append-only rule of
the kind added here would refuse a sanctioned write. Constraining
`baselines` needs a column-scoped guard that permits the `approved` flip
and freezes the rest. That is a different design and its own change —
see the follow-up.

## Why this breaks nothing

`deals` has exactly ONE writer anywhere under `backend/src/rtb`: the
single `INSERT INTO deals` inside `DealRepository.create_many()`, which
is that class's only insert method. There is no `UPDATE deals` and no
`DELETE FROM deals` in the source at all, not even on a re-ingest path —
`ingest_report()` short-circuits on `run_hash` before reaching any deal
write. Every insert omits the `id` column, so `NEW.id` is NULL in a
BEFORE INSERT trigger and the rowid arm of the reinsert guard cannot
fire on a sanctioned write.

**The FK cascade does not fight the DELETE guard, and the pin that says
so had to be made to discriminate.**
`deals.backtest_id` REFERENCES `backtests (id) ON DELETE CASCADE`, so
deleting a backtest would cascade here. It cannot: `backtests` has
carried `backtests_no_delete` since migration 014, so the parent DELETE
never completes in the first place.

The test asserting this originally used a bare `pytest.raises(
sqlite3.IntegrityError)` plus a row count — which would have passed
whether `backtests_no_delete` refused the parent or the cascade reached
`deals` and `deals_no_delete` caught it. Same exception type, rows
intact either way: a vector sitting exactly where the correct and the
incorrect implementation are indistinguishable. It now matches on the
`backtests` message, so relaxing that trigger surfaces here rather than
silently changing which guard is doing the work.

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
