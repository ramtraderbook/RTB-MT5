# storage-migration-attestation (delta)

## MODIFIED Requirements

### Requirement: Every Self-Declared Write-Once Table Resists Identity Re-Insertion

Every table this schema declares write-once or append-only MUST carry a `BEFORE INSERT` guard refusing an insert whose identity already exists, in addition to any `BEFORE UPDATE` / `BEFORE DELETE` triggers. The guard MUST cover the table's primary key **and every UNIQUE constraint**, because `INSERT OR REPLACE` overwrites on any uniqueness conflict.

The primary-key arm MUST test the table's REAL `INTEGER PRIMARY KEY` column, which is not always named `id` — `schema_migrations`' rowid alias is `version`. A guard that covers only a DOMAIN key (for example `(campaign_id, symbol)`) does NOT satisfy this requirement: an `INSERT OR REPLACE` supplying an existing rowid under a fresh domain key passes such a guard, collides on the primary key instead, and silently destroys the occupying row.

An automated structural check MUST derive each table's primary-key column from the schema and assert the arm is present, so the set of guarded tables cannot drift as tables are added.

(Previously this requirement named the four tables that had no `BEFORE INSERT` guard at all, and was satisfied by adding one to each. It did not reach the guards earlier migrations had already installed with a domain-key arm only — eight of them — through which the rowid bypass remained open. Reproduced on `oos_results`: one statement replaced a campaign's write-once out-of-sample row with another campaign's, releasing the victim's OOS lock and granting the attacker a passing row.)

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

#### Scenario: legitimate appends are unaffected

- GIVEN any of these tables
- WHEN a row is inserted the way production inserts it — a plain `INSERT INTO` omitting the rowid
- THEN the insert succeeds
