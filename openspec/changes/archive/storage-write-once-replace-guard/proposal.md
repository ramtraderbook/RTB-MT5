# Proposal: Write-Once Means Write-Once — Close the `INSERT OR REPLACE` Bypass

## Intent

Four tables in this schema declare themselves write-once and are not.

`schema_migrations`, `backtests`, `strategies` and `transition_log` each
carry a `*_no_update` + `*_no_delete` trigger pair. That pair does not
make a table write-once. `INSERT OR REPLACE` is DELETE+INSERT, and with
`recursive_triggers` OFF — SQLite's **default**, and therefore the
setting of every connection this codebase did not open — REPLACE's
internal conflict-resolution DELETE does not fire `BEFORE DELETE`
triggers at all.

`db.connect()` sets that PRAGMA ON (`db.py:45`), which is exactly why
the gap was invisible from inside this codebase: the guard holds for the
one party it does not need to hold against, and silently does not hold
for the sqlite3 CLI, a DB browser, or any external tool.

## Reproduced before anything was written

On a COPY of the live `backend/var/rtb.db` (schema v20), through a raw
`sqlite3.connect()` (SQLite 3.50.4, `recursive_triggers = 0`):

| statement | result |
|---|---|
| `UPDATE schema_migrations …` | refused |
| `DELETE FROM schema_migrations …` | refused |
| `INSERT OR REPLACE INTO schema_migrations …` | **ACCEPTED** — row 1's `script_sha256` `cc15877d…` → `FORGED`, 20 rows before and after |
| `INSERT OR REPLACE INTO backtests …` | **ACCEPTED** — `total_net_profit` 17.2 → 99999.0 |
| `INSERT OR REPLACE INTO transition_log …` | **ACCEPTED** — `to_state` `GENERATED` → `FORGED` |
| `INSERT OR REPLACE INTO strategies …` | **ACCEPTED** — `magic_number` rewritten |

The ledger case is the worst of the four, because the ledger's entire
reason for existing is to attest that the migration bytes executed were
the ones this codebase defines. One statement forges that attestation,
and `verify_migration_attestation()` then reports `verified` over
tampered rows.

The `backtests` case reopens by name the hole migration 014 was written
to close: its own comment says the pair exists so the approval gate's
out-of-transaction read cannot be retro-laundered before its later
atomic write.

## This is a completion, not a discovery

Migration 012's F4/F5 identified this exact mechanism and closed it for
`candidates` and `campaigns`, with comments stating the reasoning
verbatim (`schema.py:1330-1331`, `:1349-1354`): a
`BEFORE INSERT ... WHEN EXISTS` guard fires while the old row is still
present, before REPLACE's conflict-resolution DELETE, and is therefore
independent of `recursive_triggers`. Four self-declared write-once
tables were left outside that closure. Migration 021 supplies each one's
missing half, using the shape this schema already uses ten times.

## Where the reasoning actually originated

`openspec/specs/storage-migration-attestation/spec.md:119` defines
write-once as "no row can be updated or deleted after insertion", and
offers exactly two scenarios: UPDATE refused, DELETE refused. A REPLACE
is neither of those from the caller's side and rewrites the row anyway.
The spec is therefore corrected here too, not just the schema — a delta
that added triggers while leaving the requirement's own definition
intact would let the same gap be re-derived by the next author.

## Scope

**In.** Four `BEFORE INSERT ... WHEN EXISTS` triggers, one per table,
each covering that table's real PK/rowid **and every UNIQUE constraint**
(a REPLACE overwrites on any uniqueness conflict, so a missed UNIQUE arm
would leave the bypass open):

- `schema_migrations` — PK `version`
- `backtests` — PK `id`, UNIQUE `run_hash`
- `strategies` — PK `id`, UNIQUE `(strategy_id, version)`, UNIQUE `magic_number`
- `transition_log` — PK `id`

**Deliberately out.** `deals` and `baselines` carry no triggers at all
and have never declared themselves write-once. Constraining them is a
new mutability policy, not the repair of a stated guarantee, and it
needs its own decision — recorded as a follow-up rather than folded in
here. (`deals` is the more interesting of the two: its rows sit under a
frozen `backtests` summary and are covered by
`audit_results.deals_sha256`, so the case for write-once is real; it is
simply not this change's case to make.)

**Deliberately untouched.** No byte of `_MIGRATION_001` through
`_MIGRATION_020`. From migration 019 onward the ledger hashes each
migration's own text, so editing even a comment inside an earlier
constant would make every existing database fail its own attestation.
Migration 014's and 019's inline comments both overstate what their
trigger pairs achieve; those sentences are frozen on purpose, and the
correction is made in module prose and in migration 021's own text
instead.

## Risk

Additive DDL only — four `CREATE TRIGGER` statements with names that
appear in no earlier migration, so nothing in `sqlite_master` is
superseded and `_canonical_schema_sha256_after()` accepts the shape
(migration 020's comment explains why that constrains available DDL from
version 19 onward).

The guards cannot refuse a legitimate write. No source file under
`backend/src/rtb` contains `INSERT OR REPLACE`, `REPLACE INTO`,
`INSERT OR IGNORE`, or `ON CONFLICT` in executable SQL — every
occurrence is prose in a comment. All four tables are written by plain
`INSERT INTO` that omits the rowid, so `NEW.id` is NULL in a BEFORE
INSERT trigger and the `id = NEW.id` arm can never match. The non-rowid
arms restate constraints the tables already enforce, so a duplicate
plain INSERT was refused before this change and is refused after it —
what changes is which error text it carries, and `StrategyRepository`'s
race-recovery branch (`repositories.py:263`) classifies by re-reading
rather than by matching the message.

## Verification

- Full backend suite green (3803 passed, up from 3756 — the 47 new tests).
- `ruff check .` clean.
- Applied to a copy of the LIVE production database: v20 → v21, every
  row count preserved, `PRAGMA integrity_check` = `ok`,
  `verify_migration_attestation()` = `verified`, ledger row 21 recorded
  `executed` with the pinned hash.
- All four forgeries re-run against that upgraded live copy from a raw
  external connection: all four now REFUSED, data intact.
- Migration hashes 001-020 cross-checked across **three independent
  sources** — recomputed from code, read from the live database's ledger
  rows (written on earlier days by earlier runs), and the literals pinned
  in the new test file — all agree, proving pure additivity.
