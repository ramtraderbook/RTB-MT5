# Proposal: Close the Rowid Arm on the Pre-Existing Write-Once Guards

## Intent

Migration 021 gave a `BEFORE INSERT` guard to the four self-declared
write-once tables that had **none**. It could not fix the guards earlier
migrations had already installed — and those test only their **domain
key**. `oos_results_one_per_campaign` checks
`campaign_id = NEW.campaign_id`; its siblings likewise. None tests the
rowid.

`INSERT OR REPLACE` overwrites on ANY uniqueness conflict. A statement
supplying an **existing rowid** under a **fresh domain key** therefore
sails past the domain-key guard — no row exists for that key — collides
on the PRIMARY KEY instead, and REPLACE's conflict-resolution DELETE
removes the occupying row. With `recursive_triggers` OFF (SQLite's
default, hence every connection this codebase did not open) that DELETE
fires no `BEFORE DELETE` trigger either.

## Reproduced — and this is the worst finding of the audit round

Two campaigns, each driven normally through the real state machine. The
first reached `OUT_OF_SAMPLE_PASSED`, so its single write-once
out-of-sample look was spent and `oos_results` held its row. One
statement, supplying the victim's rowid with the attacker's
`campaign_id`/`candidate_id`:

```
BEFORE: [(id=1, campaign=1, candidate=1, passed=1)]
REPLACE ACCEPTED
AFTER : [(id=1, campaign=2, candidate=2, passed=1)]
victim row survived? False
```

The victim campaign's OOS row is **gone** — its lock silently released
and its one look restorable — and the attacker campaign gained a passing
OOS row. That single row is what the whole campaign contract rests on.

After migration 022 the identical statement is refused and the victim
row is intact.

## Scope: eight tables, derived not guessed

`approved_packages`, `campaign_robustness_configs`,
`campaign_tick_datasets`, `monte_carlo_results`, `oos_results`,
`optimization_results`, `sensitivity_results`, `walk_forward_results`.

**A first pass got this list wrong**, and the mistake is worth recording
because it is the same class of error the whole session has been about.
Grepping for `id = NEW.id` flagged `schema_migrations` as unguarded. It
is not: its rowid alias is `version`, not `id`, and migration 021's
guard covers it under that name. Asking "does the guard mention `id`?"
is the wrong question; "does it cover this table's REAL
`INTEGER PRIMARY KEY` column?" is the right one, and it also revealed
`campaign_robustness_configs`, which a narrower reading had missed.

A structural test now derives that column per table and asserts the arm
is present, so the list cannot silently drift as tables are added.

## What the guards do NOT do

They add only the missing rowid arm. They deliberately do not restate
each table's domain-key rule, which its existing trigger already
enforces with its own message — duplicating it would mean two places to
keep in step. A test pins that a genuine duplicate `(campaign_id,
symbol)` is still refused by the guard that owns that invariant, with
that guard's own wording.

## Why this breaks no sanctioned path

Every production insert into these eight tables is a plain
`INSERT INTO` that OMITS the `id` column — verified: zero call sites
under `backend/src/rtb` supply it — so `NEW.id` is NULL in a
`BEFORE INSERT` trigger and `id = NEW.id` is never true. No source file
contains `INSERT OR REPLACE`, `REPLACE INTO`, `INSERT OR IGNORE` or
`ON CONFLICT` in executable SQL.

## Verification

- 3948 backend tests pass (from 3908), `ruff check .` clean.
- The differential: the same forging statement shown to SUCCEED at v21
  (replacing in place, row count unchanged — which is what made it
  silent) and be REFUSED at v22, on raw connections with
  `recursive_triggers` OFF.
- The `oos_results` scenario reproduced end to end through the real
  campaign state machine, before and after.
- Applied to a copy of the LIVE production database: v21 → v22, every
  row count preserved, `integrity_check` ok, attestation `verified`.
- Migration hashes 001-021 carried forward verbatim, proving pure
  additivity.
