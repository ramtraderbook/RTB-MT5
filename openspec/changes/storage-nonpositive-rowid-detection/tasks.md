# Tasks: storage-nonpositive-rowid-detection

## 1. Establish the facts before writing anything

- [x] 1.1 Probe what `NEW.<rowid alias>` actually holds in a
  `BEFORE INSERT` trigger when the insert omits it. Answer: **-1** on
  SQLite 3.50.4 — not NULL, not the eventual rowid.
- [x] 1.2 Reproduce the block: plant one row, confirm every subsequent
  legitimate insert is refused.
- [x] 1.3 Measure the affected set across the whole schema. Seven tables
  confirmed vulnerable (`backtests`, `campaign_robustness_configs`,
  `campaign_tick_datasets`, `campaigns`, `deals`, `strategies`,
  `transition_log`). Eleven others could not be demonstrated only
  because the probe could not satisfy their state preconditions — NOT
  evidence they are safe, and recorded as such.
- [x] 1.4 Confirm no production `INSERT` under `backend/src/rtb` names a
  rowid column, so no code path reaches the state on its own.

## 2. `rtb.storage.rowid_audit`

- [x] 2.1 `audit_non_positive_rowids(conn)` — read-only, `SELECT` only,
  no transaction, no mutation.
- [x] 2.2 Explicit entry point; never called from `db.connect()`,
  mirroring `rtb.storage.attestation`'s discipline.
- [x] 2.3 Derive the affected set from the live schema, not a
  hand-written list — the rowid alias is read from each table's own DDL
  because it is not always named `id`.
- [x] 2.4 Recognise the corrected `NEW.<alias> > 0` arm and report those
  tables as `immune`, so the affected set shrinks on its own.
- [x] 2.5 `incomplete` verdict when any guarded table could not be
  evaluated, with each named and its reason given. Never `clean`.

## 3. Tests

- [x] 3.1 Probe the SQLite behaviour rather than assert the prose, with
  a failure message explaining what changed if it ever does.
- [x] 3.2 Reproduce the block end to end.
- [x] 3.3 Fires on a planted rowid: table, trigger, column, values.
- [x] 3.4 Quiet on a healthy database, AND asserts it examined a
  non-trivial number of tables — a check that looked at nothing would
  otherwise report `clean`.
- [x] 3.5 Rowid `0` is reported too (`<= 0`, not `< 0`).
- [x] 3.6 `immune` proven by planting a rowid in `baselines` and showing
  legitimate inserts still succeed — a measured property, not a label.
- [x] 3.7 A trigger over a dropped table yields `incomplete`.
- [x] 3.8 Read-only proven against a genuinely read-only connection.
- [x] 3.9 A coverage floor naming the seven reproduced tables, so a
  regex that silently stopped matching fails here instead of reporting a
  quiet `clean`.

## 4. Verification

- [x] 4.1 4081 backend tests pass, `ruff check .` clean.
- [x] 4.2 Run against the live database: `clean`.

## 5. Follow-up (NOT this change)

- [ ] 5.1 Correct the seven affected guard arms to
  `(NEW.<alias> > 0 AND <alias> = NEW.<alias>)`. Blocked on extending
  `_canonical_schema_sha256_after()` to supersede rows rather than
  append them, since the fix requires DROP + CREATE TRIGGER on objects
  an earlier migration created. Deferred deliberately: that is a change
  to the attestation engine every other storage guarantee rests on, and
  the condition it defends against has no reachable path today. Best
  bundled with the first migration that genuinely needs the superseding
  shape.
