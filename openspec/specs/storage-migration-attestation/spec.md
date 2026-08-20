# Storage Migration Attestation Specification

## Purpose

Provides a per-database, tamper-EVIDENT record of which migration bytes actually executed and whether the live schema still matches that record — closing the gap where `PRAGMA user_version` alone cannot distinguish a correctly-migrated database from a hand-edited or partially-applied one. Tamper-evident, not tamper-proof: a writer with full database access can rewrite the ledger too. The trust root remains the codebase plus the existing test-side golden hashes (`test_storage_schema_migration_006.py`).

## Requirements

### Requirement: Ledger Records Each Applied Migration Atomically

Migration 019 MUST create a `schema_migrations` table with columns `version` (PK), `script_sha256`, `schema_sha256`, `applied_at_utc`, and `source`. Every migration from 019 onward MUST insert exactly one ledger row inside the SAME `BEGIN IMMEDIATE…COMMIT` script that applies that migration's DDL and bumps `PRAGMA user_version` — never a separate transaction.

#### Scenario: ledger row commits atomically with its migration

- GIVEN a database applying migration N (N >= 19)
- WHEN the migration's script executes successfully
- THEN a single `COMMIT` persists the DDL, the `user_version` bump, AND the ledger row for N together

#### Scenario: failed migration leaves no ledger row

- GIVEN a database applying migration N (N >= 19)
- WHEN the script fails partway through
- THEN the transaction rolls back and no row for N exists in `schema_migrations` — spec `storage-transactions`, requirement "Migrations Apply Atomically"

### Requirement: Two Hashes Attest Two Distinct Threats

`script_sha256` MUST be the SHA-256 of the exact SQL script text applied for that migration (proves executed bytes match this codebase's `MIGRATIONS` revision). `schema_sha256` MUST be a canonical SHA-256 over the ordered `sqlite_master` rows immediately after that migration completes (proves the live schema matches the recorded result).

Both hashes MUST be computed in-process at migration time, never read from a runtime golden constant. They are NOT derived the same way, and the difference is deliberate. `script_sha256` hashes this codebase's constant `MIGRATIONS` script text directly, with no replay involved.

`schema_sha256` has THREE cases, not two, and each exists for a distinct reason:

- **Backfilled rows** — from an in-memory replay of `MIGRATIONS`. That is rows 1..18 on a clean adoption, or rows 1..17 when the adoption override of requirement "Verify-Then-Adopt For a Pre-Ledger Database" is taken.
- **The `source='blessed'` version-18 row** created by that override — the LIVE schema hash, NOT the replay's. This is the entire point of blessing: the drift is RECORDED, never replaced by what a clean replay would have produced. A blessed row carrying a replay hash would be a false claim of equivalence.
- **Rows >= 19** — computed over the LIVE schema merged with the objects that migration itself creates, so a deviation already acknowledged at adoption time is carried forward into the recorded expectation rather than silently discarded by a clean replay.

#### Scenario: script hash detects a revision mismatch

- GIVEN a database whose ledger row for version N records `script_sha256` = H
- WHEN `MIGRATIONS[N]`'s script text in this codebase hashes to a different value
- THEN verification (below) reports a mismatch for version N

#### Scenario: schema hash detects a post-hoc edit

- GIVEN a database whose ledger row for version N records `schema_sha256` = H
- WHEN the live schema is hand-edited after migration N so its canonical hash no longer equals H
- THEN verification reports a mismatch for version N

### Requirement: Verify-Then-Adopt For a Pre-Ledger Database

When migration 019 runs against a database at `user_version` 18 with no `schema_migrations` table, it MUST replay migrations 1..18 in an in-memory database and compare the canonical schema hash of that replay against the live database's canonical schema hash before mutating anything.

A mismatch MUST fail closed by DEFAULT. The only escape MUST be an explicit caller opt-in, `apply_migrations(conn, adopt_mismatched_schema=True)`, which adopts the database anyway and records the deviation permanently instead of hiding it: rows 1..17 are backfilled from the replay lineage, and the row for version 18 carries the LIVE schema hash with `source='blessed'` rather than `'backfilled'`. Silent adoption of a mismatched schema MUST NOT be reachable by any other path.

#### Scenario: matching schema backfills honestly

- GIVEN a v18 database with no ledger and a schema hash matching the in-memory replay of 1..18
- WHEN migration 019 runs
- THEN rows for versions 1..18 are backfilled with `source='backfilled'`, proving schema equivalence only — NOT that those exact scripts executed historically — and migration 019 proceeds to create its own row

#### Scenario: mismatched schema fails closed with no mutation

- GIVEN a v18 database whose live schema hash does NOT match the in-memory replay of 1..18
- WHEN migration 019 runs WITHOUT the explicit adoption opt-in
- THEN a typed schema-attestation-mismatch error is raised, no ledger row is written, no DDL is executed, and `user_version` and the existing schema are left exactly as they were

#### Scenario: explicit opt-in adopts the deviation visibly rather than silently

- GIVEN the same v18 database whose live schema hash does NOT match the in-memory replay of 1..18
- WHEN migration 019 runs via `apply_migrations(conn, adopt_mismatched_schema=True)`
- THEN adoption proceeds, rows 1..17 are backfilled from the replay lineage, and the version-18 row records the LIVE schema hash with `source='blessed'` — the drift is preserved in the ledger as an acknowledged deviation, never recorded as an equivalence

### Requirement: Migration 019's Own Row Is Self-Reported

The ledger row for version 019 MUST use `source='executed'`. The DDL carries two distinct CHECK constraints here and the distinction matters. `CHECK (source IN ('executed','backfilled','blessed'))` fixes the enum domain at exactly three values, admitting no fourth (there is no `'self'`). `CHECK ((source = 'executed') = (version >= 19))` is a BICONDITIONAL, and it is what keeps the `'executed'` claim honest rather than false: no row below version 19 may EVER carry `'executed'`, however it got there (backfill, a future bulk load, or raw SQL), and every row from 19 onward MUST carry it. Version 19 is therefore the structural FLOOR of the executed range, drawn on the very transaction that creates the table making the claim. Together the two constraints document, structurally rather than merely by comment, that the transaction which creates the ledger cannot independently attest its own genesis.

#### Scenario: self-reported source is distinguishable from backfilled rows

- GIVEN migration 019 completes on any database
- WHEN its own ledger row is inspected
- THEN `source` is `'executed'`, distinct from the `'backfilled'` value used for rows 1..18, and the CHECK constraint refuses `source='executed'` for any row with `version < 19`

### Requirement: Explicit Verification Entry Point

The system MUST provide `verify_migration_attestation(conn)`, callable only at migration completion or by explicit operator/audit request — never on plain connect, never from `apply_migrations()`. It MUST distinguish at least three outcomes, returned as a frozen `AttestationReport.verdict`: `'verified'` (the ledger carries NO `source='blessed'` row, every ledger row's `script_sha256` matches this codebase's current `MIGRATIONS` constants, and the live schema's canonical hash equals a fresh in-memory replay of them); `'verified-blessed-genesis'` (the ledger DOES carry a `source='blessed'` row, every `script_sha256` check passes, and the live schema's canonical hash equals EITHER the expectation recorded on the ledger's version-19 row at adoption time — the deviation the blessed row acknowledges — OR a fresh clean replay. A blessed database MUST NEVER be reported as plain `'verified'`, even when its live schema happens to match the clean replay: the blessed state has to stay visible in the verdict regardless of which of the two hashes matched); or `'ledger-absent-pre-019'` (the `schema_migrations` table does not exist and `PRAGMA user_version` is below 19 — a legitimate pre-ledger database never yet adopted). Any other disagreement (missing/extra ledger rows, a `script_sha256` no longer matching this codebase's constants, a live schema matching NEITHER a fresh replay NOR the recorded expectation, or a `user_version >= 19` database with no ledger table at all) MUST raise a typed `MigrationLedgerMismatchError` instead of returning a report.

A blessed genesis MUST excuse only the SPECIFIC deviation recorded when it was adopted, never an arbitrary later one. Deciding the verdict from the mere PRESENCE of a `source='blessed'` row is explicitly forbidden: it would make every blessed database permanently blind to post-adoption tampering, which is the defect Judgment Day round 1 confirmed as CRITICAL on this change's first implementation.

#### Scenario: clean attestation reports match

- GIVEN a database where every ledger row's `script_sha256` matches the current codebase's constants and the live schema's canonical hash equals a fresh in-memory replay
- WHEN `verify_migration_attestation(conn)` runs
- THEN it returns an `AttestationReport` with `verdict='verified'` and no error

#### Scenario: blessed genesis is reported distinctly, never conflated with a clean match

- GIVEN a database adopted via `apply_migrations(conn, adopt_mismatched_schema=True)`, whose ledger carries a `source='blessed'` row, and whose live schema still equals the expectation recorded at adoption
- WHEN `verify_migration_attestation(conn)` runs
- THEN it returns an `AttestationReport` with `verdict='verified-blessed-genesis'`, distinguishable from `'verified'`

#### Scenario: a blessed database is NOT excused for later tampering

- GIVEN the same blessed database, subsequently altered — for example `DROP TRIGGER strategy_designs_fingerprint_immutable` — so its live schema no longer equals the recorded expectation
- WHEN `verify_migration_attestation(conn)` runs
- THEN it raises `MigrationLedgerMismatchError`, exactly as the same alteration on a non-blessed database would; the blessed row excuses the acknowledged genesis deviation only

#### Scenario: mismatch is reported, not silently accepted

- GIVEN a database with a ledger row whose recorded `script_sha256` no longer matches the current codebase, or a live schema hash matching neither a fresh replay nor the expectation recorded in the ledger
- WHEN `verify_migration_attestation(conn)` runs
- THEN it raises `MigrationLedgerMismatchError` identifying the disagreement — POST-COMMIT detection: the migration(s) that produced the mismatch already committed

#### Scenario: absent ledger on a pre-019 database is reported as unattested, not as an error

- GIVEN a pre-019 database (`user_version < 19`) opened without ever running migration 019
- WHEN `verify_migration_attestation(conn)` runs
- THEN it returns an `AttestationReport` with `verdict='ledger-absent-pre-019'`, distinct from both `'verified'` and a raised mismatch

### Requirement: Ledger Rows Are Write-Once

`schema_migrations` rows MUST be protected such that no committed row can be updated, deleted, **or overwritten by re-inserting its own identity**, and this protection MUST hold irrespective of the connection's `recursive_triggers` setting.

A `BEFORE UPDATE` + `BEFORE DELETE` trigger pair alone does NOT satisfy this requirement. `INSERT OR REPLACE` is DELETE+INSERT, and with `recursive_triggers` OFF — SQLite's default, and therefore the setting of every connection this codebase did not open — REPLACE's internal conflict-resolution DELETE does not fire `BEFORE DELETE` triggers. A `BEFORE INSERT ... WHEN EXISTS` guard is therefore REQUIRED as well: it fires while the prior row is still present, before REPLACE's DELETE, and so does not depend on the PRAGMA.

#### Scenario: update attempt is refused

- GIVEN a `schema_migrations` row already committed
- WHEN an `UPDATE` targeting that row is attempted
- THEN it is refused with an explicit `RAISE(...)` message and the row is unchanged

#### Scenario: delete attempt is refused

- GIVEN a `schema_migrations` row already committed
- WHEN a `DELETE` targeting that row is attempted
- THEN it is refused and the row remains

#### Scenario: re-inserting a committed version is refused on a default connection

- GIVEN a `schema_migrations` row already committed for version N
- AND a raw connection whose `recursive_triggers` is at SQLite's default (OFF)
- WHEN an `INSERT OR REPLACE` supplying version N is attempted
- THEN it is refused with an explicit `RAISE(...)` message naming the write-once violation
- AND that row's `script_sha256` and `schema_sha256` are unchanged

#### Scenario: verification still reports verified after the guard is added

- GIVEN a database migrated to the version that adds the guard
- WHEN `verify_migration_attestation()` is called
- THEN it returns `verified`, and the guard's own migration appears in the ledger as `executed` with its true script hash

### Requirement: Every Self-Declared Write-Once Table Resists Identity Re-Insertion

Every table this schema declares write-once or append-only MUST carry a `BEFORE INSERT` guard refusing an insert whose identity already exists, in addition to any `BEFORE UPDATE` / `BEFORE DELETE` triggers. The guard MUST cover the table's primary key **and every UNIQUE constraint**, because `INSERT OR REPLACE` overwrites on any uniqueness conflict — a guard covering only the primary key leaves the bypass open through the other constraints.

The primary-key arm MUST test the table's REAL `INTEGER PRIMARY KEY` column, which is not always named `id` — `schema_migrations`' rowid alias is `version`. A guard that covers only a DOMAIN key (for example `(campaign_id, symbol)`) does NOT satisfy this requirement: an `INSERT OR REPLACE` supplying an existing rowid under a fresh domain key passes such a guard, collides on the primary key instead, and silently destroys the occupying row.

An automated structural check MUST derive each table's primary-key column from the schema and assert the arm is present, so the set of guarded tables cannot drift as tables are added.

**`deals` is within this requirement's scope.** It is append-only: no `UPDATE`, no `DELETE`, and no re-insertion of an existing identity, where identity means the rowid alias `id` **or** the `UNIQUE (backtest_id, seq)` pair.

#### Scenario: a forged evidence row is refused

- GIVEN a committed `backtests` row
- AND a raw connection with `recursive_triggers` at its default (OFF)
- WHEN an `INSERT OR REPLACE` re-supplies that row's `id` or its `run_hash` with a different `total_net_profit`
- THEN it is refused and the stored metrics are unchanged

#### Scenario: a UNIQUE constraint other than the primary key is also covered

- GIVEN a committed `strategies` row
- WHEN an `INSERT OR REPLACE` conflicts on `(strategy_id, version)` or on `magic_number` rather than on `id`
- THEN it is refused

#### Scenario: the append-only audit trail cannot be rewritten

- GIVEN a committed `transition_log` row recording a state transition
- WHEN an `INSERT OR REPLACE` re-supplies that row's `id` with a different `to_state`
- THEN it is refused and the recorded transition is unchanged

#### Scenario: a rowid collision under a fresh domain key is refused

- GIVEN a committed row in a table whose existing guard tests only a domain key
- AND a raw connection with `recursive_triggers` at its default (OFF)
- WHEN an `INSERT OR REPLACE` supplies that row's rowid with a DIFFERENT domain key
- THEN it is refused and the committed row is unchanged

#### Scenario: the domain-key guard still owns its own invariant

- GIVEN a committed row
- WHEN a plain `INSERT` duplicates its domain key
- THEN it is refused by the pre-existing domain-key guard, with that guard's own message

#### Scenario: the guarded set cannot drift

- GIVEN the schema at its latest version
- WHEN every table carrying a `BEFORE INSERT` guard is enumerated
- THEN each one's guard tests that table's own `INTEGER PRIMARY KEY` column, whatever it is named

#### Scenario: an updated deal is refused

- GIVEN a committed `deals` row
- AND a raw connection with `recursive_triggers` at SQLite's default (OFF)
- WHEN an `UPDATE` alters any of its columns
- THEN it is refused with an explicit `RAISE(...)` message and the row is unchanged

#### Scenario: a deleted deal is refused

- GIVEN a committed `deals` row
- WHEN a `DELETE` targeting it is attempted
- THEN it is refused and the row remains

#### Scenario: both of the deals conflict targets are covered

- GIVEN a committed `deals` row
- WHEN an `INSERT OR REPLACE` conflicts on its rowid `id` under a DIFFERENT `(backtest_id, seq)`
- OR conflicts on its `(backtest_id, seq)` with the `id` column omitted
- THEN each is refused, and the committed row is unchanged in both cases

#### Scenario: the foreign-key cascade never reaches the deals guard

- GIVEN `deals.backtest_id` REFERENCES `backtests (id) ON DELETE CASCADE`
- AND `foreign_keys` is ON
- WHEN a `DELETE FROM backtests` targeting the parent row is attempted
- THEN it is refused by the parent's own write-once guard before any cascade begins
- AND that ordering is asserted by matching the PARENT's refusal message, since both guards raise the same exception type and leave the rows intact

#### Scenario: legitimate appends are unaffected

- GIVEN any table within this requirement's scope
- WHEN a row is inserted the way production inserts it — a plain `INSERT INTO` that omits the rowid, carrying a fresh identity
- THEN the insert succeeds
- AND for `deals`, a row reusing `seq` under a DIFFERENT `backtest_id` also succeeds, because the UNIQUE constraint is the PAIR

#### Scenario: a duplicate plain insert still raises the same class of error

- GIVEN a committed row
- WHEN a plain `INSERT INTO` duplicates a UNIQUE constraint
- THEN an integrity error is raised, as it was before the guard existed
- AND callers that classify such a race by re-reading, rather than by matching the message text, behave identically

### Requirement: Deliberate Exclusions Are Recorded With Their Actual Reason

A table left outside the write-once/append-only scope MUST have its exclusion recorded together with the reason it is excluded, and that reason MUST be the true one. An exclusion justified by an absent risk, when the risk is in fact present, is worse than no record: it tells a future reader the table was assessed and found safe.

An exclusion whose stated reason is a SHAPE mismatch — the risk is real, but the available rule would refuse a sanctioned write — MUST be revisited by measuring the legitimate mutation surface, not by assuming it is unbounded. Where that surface turns out to be a small, enumerable set of transitions, a rule permitting exactly those and nothing else is expressible, and the exclusion no longer holds.

`baselines` was excluded on exactly that ground and has now been constrained accordingly (see "`baselines` Accepts Only the Demote Transition" below). No table currently carries a standing exclusion from this scope.

#### Scenario: an exclusion states a real reason, never an absent risk

- GIVEN any table left outside this scope
- WHEN a reader asks why
- THEN the recorded reason is the true one, and a shape mismatch is recorded as a shape mismatch rather than as safety

#### Scenario: a shape-mismatch exclusion is revisited by measurement

- GIVEN a table excluded because a blanket rule would refuse a sanctioned write
- WHEN its legitimate mutation surface is measured across production and tests
- AND that surface is a small enumerable set of transitions
- THEN a rule permitting exactly those transitions is written, and the exclusion is discharged

### Requirement: `baselines` Accepts Only the Demote Transition

`baselines` MUST refuse every `DELETE`, MUST refuse re-insertion of an existing identity, and MUST accept exactly ONE `UPDATE` shape: `approved` moving from 1 to 0 with `id`, `strategy_id`, `backtest_id`, `analytics_json` and `created_at_utc` all unchanged.

This is required because the active `baselines` row decides WHICH backtest an audit recomputes from, and `compute_audit_hash()` takes `active_baseline_identity` from `Baseline.backtest_id` — a value that is not a persisted `audit_results` column, so a repointed baseline leaves no readable trace in the audit record it changed.

The rule MUST permit `BaselineRepository.approve()`'s demote-then-promote sequence unaltered: the demote is the sanctioned `UPDATE`, and the promote is a fresh `INSERT`, never an `UPDATE ... SET approved = 1`.

Identity re-insertion MUST cover BOTH conflict targets: the rowid alias `id`, and the PARTIAL unique index on `(strategy_id) WHERE approved = 1`. The partial arm MUST test BOTH the existing row's and the incoming row's `approved`, because an INACTIVE append under an already-active lineage is legitimate and a guard keyed on `strategy_id` alone would refuse it.

`analytics_json` MUST be frozen even though no verdict reads it — the comparison recomputes from `deals` rather than trusting it. A mutable column that resembles the stored evidence invites the belief that tampering is detectable against it, which is the failure mode this capability's own history already demonstrates.

#### Scenario: repointing the active baseline is refused

- GIVEN an active `baselines` row naming one backtest
- AND a raw connection with `recursive_triggers` at SQLite's default (OFF)
- WHEN an `UPDATE` changes its `backtest_id`
- THEN it is refused and the row is unchanged

#### Scenario: a demote that also changes another column is refused

- GIVEN an active `baselines` row
- WHEN one `UPDATE` sets `approved = 0` AND changes `backtest_id`
- THEN it is refused, because the rule requires every other column to be unchanged

#### Scenario: deletion is refused

- GIVEN any `baselines` row
- WHEN a `DELETE` targeting it is attempted
- THEN it is refused and the row remains

#### Scenario: both conflict targets are covered

- GIVEN an active `baselines` row
- WHEN an `INSERT OR REPLACE` conflicts on its rowid under a different lineage
- OR conflicts on the active slot for its lineage with `id` omitted
- THEN each is refused, and the stored row is unchanged in both cases

#### Scenario: the sanctioned approval sequence still works

- GIVEN a lineage with an active baseline
- WHEN `BaselineRepository.approve()` approves a different backtest for that lineage
- THEN the incumbent is demoted, the new row is inserted as active, and the lineage has exactly one active baseline

#### Scenario: an inactive append under an active lineage still works

- GIVEN a lineage that already holds an active baseline
- WHEN an UNAPPROVED baseline row is inserted for that same lineage
- THEN it succeeds

#### Scenario: a second lineage keeps its own active row

- GIVEN one lineage with an active baseline
- WHEN another lineage inserts its own active baseline
- THEN it succeeds, because the active-slot arm is keyed per lineage

#### Scenario: the error class callers catch is unchanged

- GIVEN a lineage with an active baseline
- WHEN a second active row is inserted for it through the repository
- THEN `sqlite3.IntegrityError` is raised, as it was when only the partial unique index enforced this

### Requirement: Existing Write-Once Triggers Remain Unweakened

Migration 019 MUST NOT modify, relax, or remove any trigger created by migrations 001-018 (including `strategy_designs_design_json_immutable`, `strategy_designs_terminal_immutable`, and `strategy_designs_fingerprint_immutable`).

#### Scenario: golden hashes for 001-018 are unaffected

- GIVEN the golden-hash tests pinning migrations 001-006 and the structural checks covering 007-018
- WHEN migration 019 is added
- THEN every prior migration's script text and hash are unchanged

### Requirement: Superseding Migrations Remain Attestable
Replacements MUST attest copied definitions and results. Guards MUST cover derived primary and unique identities.
#### Scenario: Supersession
- GIVEN attested schema rows
- WHEN superseded
- THEN lineage verifies
#### Scenario: Missing arm
- GIVEN incomplete guard identity
- WHEN verified
- THEN verification fails

### Requirement: Operator Migration Is Backed Up, Verified, and Restorable

The workflow MUST verify a backup before offline mutation. Success MUST require version 29, attestation, integrity, and rowid audit. Failure MUST retain the database and atomically restore the backup, never down-migrate.

#### Scenario: Verified migration completes

- GIVEN a backed-up schema-26 database
- WHEN migration succeeds
- THEN version 29 and all checks pass

#### Scenario: Failure restores exact bytes

- GIVEN migration or verification fails
- WHEN rollback runs
- THEN exact prior bytes are restored and the failed database retained

### Requirement: Conflict-Tolerant Exclusivity Upgrade

Migration 032 MUST preserve legacy jobs despite v31 overlaps. Afterwards, the database MUST atomically refuse new terminal, campaign, or candidate active conflicts. Inherited overlaps MUST block admission until reconciled.

#### Scenario: Conflicted v31 database upgrades
- GIVEN verified v31 has active overlaps
- WHEN migration 032 runs
- THEN rows and evidence remain unchanged and version 32 commits

#### Scenario: New overlap is attempted
- GIVEN v32 has an active scope
- WHEN another row enters active state for it
- THEN that transaction is refused without alteration

### Requirement: Offline Legacy Recovery Is Evidence-Preserving

Existing root `rtb.api` MUST provide offline recovery. It MAY mark legacy active work `lost` only after exclusive-offline proof and a verified reboot boundary later than the recorded legacy process identities. Its preflight MUST be read-only and precede migration. The prepared migration MUST be bound to a `(user_version, canonical schema hash)` snapshot and rechecked inside `BEGIN EXCLUSIVE` before any DDL or job transition. It MUST preserve and append to evidence, record the reason, never infer success or signal processes, and refuse mutation on incomplete proof or snapshot drift. Database coordination and command binding MUST use the existing SQLite file identity so aliases cannot create parallel authority. Recovery MUST revalidate filesystem link count after acquiring the mutex and inventory, immediately before SQLite connect, and inside `BEGIN EXCLUSIVE` immediately before DDL or job transition. Any observed multiple-link state MUST refuse or roll back without RTB mutation. Because a hard link can appear between filesystem checks and SQLite derives WAL/SHM names from the opened path, the system MUST NOT claim absolute prevention of alias sidecars.

#### Scenario: Dead legacy ownership is proven
- GIVEN exclusive recovery proves a legacy identity and tree absent
- WHEN recovery runs
- THEN lifecycle becomes `lost`; reason and evidence persist

#### Scenario: Proof is incomplete
- GIVEN a job is queued, live, foreign, ambiguous, or not offline
- WHEN recovery runs
- THEN it names blockers and leaves the database unchanged

#### Scenario: Schema drifts after migration preparation
- GIVEN preparation attests one version and canonical schema hash
- WHEN the exclusive transaction observes different schema identity
- THEN recovery rolls back and applies neither migration DDL nor job transitions

#### Scenario: Database has a hard-link alias
- GIVEN the SQLite file has more than one filesystem link
- WHEN recovery starts through any alias
- THEN the next controlled-boundary check refuses or rolls back before RTB DDL or job transition
- AND documentation does not claim a filesystem race can never create an alias-specific sidecar

### Requirement: Non-positive Rowid Audit Is Explicit, Derived, and Fail-Closed

The system MUST provide an explicit `audit_non_positive_rowids(conn)` integrity
audit. It MUST use read-only queries, MUST NOT open a transaction or mutate the
database, and MUST NOT run from `db.connect()`. The audit MUST derive guarded
tables, trigger names, and each table's actual `INTEGER PRIMARY KEY` alias from
the live schema rather than a hand-maintained list. A guard qualified with
`NEW.<alias> > 0` MUST be reported as `immune`; an unqualified guarded arm MUST
be checked for rowids `<= 0`. The verdict MUST be `clean` only when every
unqualified guard was evaluated and no such row exists, `blocked` when a
non-positive rowid is found, and `incomplete` whenever any guarded table cannot
be evaluated. An incomplete audit MUST name each table and reason and MUST NOT
be reported as clean.

#### Scenario: A planted rowid is diagnosed on a legacy schema

- GIVEN a pre-repair schema whose guarded table contains rowid `-1` or `0`
- WHEN `audit_non_positive_rowids()` runs
- THEN it returns `blocked` with the table, trigger, rowid column, and values
- AND a subsequent production-style insert is refused by that guard

#### Scenario: A healthy legacy database is clean

- GIVEN a schema with unqualified guards and no non-positive rowids
- WHEN the explicit audit runs
- THEN it returns `clean` and lists the guarded tables it examined

#### Scenario: Corrected guards are measured as immune

- GIVEN a guarded table whose rowid arm contains `NEW.<alias> > 0`
- WHEN the audit runs
- THEN that table appears in `immune`, is not checked for planted rowids, and
  legitimate inserts remain possible even if a non-positive rowid is planted

#### Scenario: An unreadable guarded table fails closed

- GIVEN a trigger whose guarded table or DDL cannot be read
- WHEN the audit runs
- THEN it returns `incomplete` and names the table and reason
- AND it does not return `clean`

#### Scenario: The audit works on a read-only connection

- GIVEN a genuinely read-only SQLite connection to a healthy database
- WHEN the explicit audit runs
- THEN it completes without a write or transaction and returns the derived
  verdict without changing database contents
