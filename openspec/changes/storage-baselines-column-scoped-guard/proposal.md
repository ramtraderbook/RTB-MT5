# Proposal: A Column-Scoped Guard for `baselines`

## Intent

The active `baselines` row decides **which** backtest an audit
recomputes from. `compare_run_to_active_baseline()` resolves that row,
then runs `compute_deal_analytics()` over that backtest's deals. And
`compute_audit_hash()` takes `active_baseline_identity =
str(Baseline.backtest_id)` from the same row — a value that is **not** a
persisted `audit_results` column, so it exists only inside the opaque
hash and a repointed baseline leaves no readable trace in the audit
record it changed.

Migration 023 froze the deals an audit recomputes. Migration 024 freezes
*which* deals it recomputes.

Three triggers: `baselines_no_delete`, `baselines_update_only_demotes`,
`baselines_no_reinsert_existing`.

## Why this could not be done in 021, 022 or 023 — and what changed

All three of those changes recorded `baselines` as out of scope. 023
stated the reason precisely, and it was the right one: **not** that the
table is safe, but that the SHAPE of an append-only rule does not fit
it. `BaselineRepository.approve()` legitimately issues `UPDATE baselines
SET approved = 0` to retire the incumbent, so a blanket `*_no_update`
trigger would have refused a sanctioned write — an outage, not a guard.

What changed is not the risk assessment. It is the **measurement of the
legitimate surface**. Across the entire repository, production and tests
alike, there is exactly **one** `UPDATE baselines` statement and **zero**
`DELETE FROM baselines`. Promotion is never an UPDATE: `approve()`
demotes the incumbent and then INSERTs the new row as `approved = 1`,
both inside one transaction.

So the whole sanctioned mutation surface of this table is a single
transition — `approved` 1 → 0, every other column unchanged — and a rule
that permits exactly that and nothing else is expressible in one trigger.
That is what "the shape does not fit" was waiting on, and it is why this
is a small change rather than the separate design 023 anticipated.

## Why `analytics_json` is frozen too, though no verdict reads it

The comparison recomputes from `deals` rather than trusting this column,
so freezing it closes no verdict path today. It is frozen because a
mutable column that *looks* like the stored evidence invites exactly the
mistaken belief that cost migration 023 a Judgment Day round — there, a
reader would have concluded that tampering was detectable against a
stored hash when it was not. The sanctioned writer never touches this
column, so freezing it costs nothing and removes the ambiguity.

## Conflict-target coverage

`INSERT OR REPLACE` overwrites on ANY uniqueness conflict, and this
table has two targets: the rowid alias `id`, and the **partial** unique
index `idx_baselines_one_active_per_strategy ON baselines (strategy_id)
WHERE approved = 1`.

The partial index is why the second guard arm tests **both** sides'
`approved`, not just the strategy. A guard keyed on `strategy_id` alone
would refuse a legitimate inactive append — `create()` defaults to
`approved=False`, and a lineage may hold many inactive baselines
alongside its one active row.

## Verification

- 4066 backend tests pass (from 4013), `ruff check .` clean.
- **The differential is the evidence.** Eight forgeries, each run at
  version 23 (must SUCCEED) and 24 (must be refused): repoint the
  backtest, rewrite the analytics, move the lineage, backdate, delete,
  demote-*and*-repoint in one statement, REPLACE on the rowid, REPLACE
  on the active slot. Without the v23 half a refusal could be coming
  from the partial unique index that predates this migration.
- **The sanctioned-path half is the harder one.** A guard this specific
  fails by refusing production, not by admitting forgeries — so
  `approve()` and `create()` are exercised through the real repository,
  including the demote-then-promote sequence, a second lineage holding
  its own active row, and an inactive append under an already-active
  lineage.
- Guards are exercised through `sqlite3.connect` directly, leaving
  `recursive_triggers` at SQLite's DEFAULT (OFF).
- **Independent verification on real data**: 024 applied to a copy of
  the live database, a baseline seeded against a real backtest, then
  attacked. Repointing, deletion and analytics rewriting all refused;
  the sanctioned demote accepted; the 222 stored deals unchanged;
  attestation verified at version 24.

## What this closes

Both tables that migration 021 deliberately deferred — `deals` (023) and
`baselines` (024) — are now decided. 021's decision pin, which said
"deciding otherwise later has to edit a test that says so", fired on
both occasions and now records the two completed decisions instead of an
open question.
