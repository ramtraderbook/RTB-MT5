# Proposal: Make the Planted-Rowid Block Diagnosable

## Intent

The `*_no_reinsert_*` guards from migrations 011, 012, 021, 022 and 023
each carry an arm of the form `WHERE <rowid alias> = NEW.<rowid alias>`.
When an `INSERT` **omits** the rowid alias — which every production
writer does — `NEW.<alias>` inside a `BEFORE INSERT` trigger is neither
NULL nor the rowid the row will eventually receive. Measured on SQLite
3.50.4, it is **-1**, a placeholder.

So on every sanctioned insert that arm evaluates `<alias> = -1`.
Normally nothing matches. But SQLite permits negative rowids, so **one**
deliberately planted row makes the guard match on every subsequent
legitimate insert and refuse it — permanently, for the whole table.
Reproduced on seven tables including `backtests`, `strategies` and
`deals`: the entire ingestion path.

`rtb.storage.rowid_audit.audit_non_positive_rowids()` reports the
condition. Read-only, explicit entry point, never called from
`db.connect()`.

## Why an audit and not a fix

**No code path in this repository can reach that state.** Verified: no
production `INSERT` anywhere under `backend/src/rtb` names a rowid
column, and SQLite's own assignment is always positive. Reaching it
requires a deliberate write through a raw connection to the database
file — the same adversary the guards exist to resist.

Correcting the guards themselves means DROPping and recreating triggers
an earlier migration created. Migration 019's
`_canonical_schema_sha256_after()` deliberately refuses that DDL shape
(`UnsupportedMigrationShapeError`), and extending it is a change to the
attestation engine every other storage guarantee rests on. That is not
justified by a condition nothing can currently produce — and the engine
work will be needed anyway the first time a genuinely superseding
migration is required, which is a better occasion for it.

What **is** justified is making the condition diagnosable. Without this,
the symptom is "ingestion suddenly refuses every write, and the message
says the row already exists" — which reads as data corruption and sends
an operator looking in the wrong place. With it, the answer is one call.

Migration 024's `baselines_no_reinsert_existing` already writes its arm
as `(NEW.id > 0 AND id = NEW.id)` and is immune.

## Derived, not enumerated

The affected set comes from the live schema — every `BEFORE INSERT`
trigger whose SQL compares its table's real `INTEGER PRIMARY KEY` column
(not always named `id`; `schema_migrations`' is `version`) without the
`NEW.<alias> > 0` qualifier.

A table therefore stops being reported the moment its guard is
corrected, and a new table with the vulnerable shape is picked up with
no edit here. This repository has had hand-maintained guard lists go
wrong three times; the same lesson applies to a hand-maintained list of
what to audit.

## `incomplete` is not `clean`

A single table the audit could not evaluate yields `'incomplete'`, never
`'clean'`. An audit that cannot see everything must not report that
everything is fine — and each such table is named with its reason rather
than silently skipped.

## Verification

- 4081 backend tests pass (from 4071), `ruff check .` clean.
- **The SQLite behaviour is probed, not assumed.** Two independent
  blind reviewers each gave a different wrong answer about `NEW.<alias>`
  (one said NULL, one said the about-to-be-assigned rowid), so a test
  observes it directly and fails loudly with an explanatory message if a
  future SQLite changes it.
- **The condition is reproduced, not described**: a test plants the row
  and asserts a subsequent legitimate insert is refused.
- Both halves asserted: it fires on a planted rowid (naming table,
  trigger, column and values) and stays quiet on a healthy database.
- `immune` is a **measured** property, not a label — a companion test
  plants a rowid in `baselines` and confirms legitimate inserts still
  succeed.
- Read-only proven against a genuinely read-only connection, not by
  reading the source.
- Run against the live database: `clean`.

## Follow-up, unchanged

Correcting the seven affected guards still requires extending
`_canonical_schema_sha256_after()` to supersede rows rather than append
them. Deliberately deferred to whenever a superseding migration is
genuinely needed.
