# storage-migration-attestation (delta)

## MODIFIED Requirements

### Requirement: Every Self-Declared Write-Once Table Resists Identity Re-Insertion

Every table this schema declares write-once or append-only MUST carry a `BEFORE INSERT` guard refusing an insert whose identity already exists, in addition to any `BEFORE UPDATE` / `BEFORE DELETE` triggers. The guard MUST cover the table's primary key **and every UNIQUE constraint**, because `INSERT OR REPLACE` overwrites on any uniqueness conflict.

The primary-key arm MUST test the table's REAL `INTEGER PRIMARY KEY` column, which is not always named `id` — `schema_migrations`' rowid alias is `version`. A guard that covers only a DOMAIN key does NOT satisfy this requirement.

An automated structural check MUST derive each table's primary-key column from the schema and assert the arm is present, so the set of guarded tables cannot drift as tables are added.

**`deals` is now within this requirement's scope.** It is append-only: no `UPDATE`, no `DELETE`, and no re-insertion of an existing identity, where identity means the rowid alias `id` **or** the `UNIQUE (backtest_id, seq)` pair.

(Previously this requirement stated it did NOT govern `deals` or `baselines`, "which carry no triggers and have never declared themselves write-once". That was accurate at the time and was pinned as a deliberate decision. It no longer holds for `deals`, on evidence the earlier statement did not have: stored deals are RECOMPUTED into decision evidence rather than read as a stored result.)

#### Scenario: an updated deal is refused

- GIVEN a committed `deals` row
- AND a raw connection with `recursive_triggers` at SQLite's default (OFF)
- WHEN an `UPDATE` alters any of its columns
- THEN it is refused with an explicit `RAISE(...)` message and the row is unchanged

#### Scenario: a deleted deal is refused

- GIVEN a committed `deals` row
- WHEN a `DELETE` targeting it is attempted
- THEN it is refused and the row remains

#### Scenario: both conflict targets are covered

- GIVEN a committed `deals` row
- WHEN an `INSERT OR REPLACE` conflicts on its rowid `id` under a DIFFERENT `(backtest_id, seq)`
- OR conflicts on its `(backtest_id, seq)` with the `id` column omitted
- THEN each is refused, and the committed row is unchanged in both cases

#### Scenario: legitimate appends are unaffected

- GIVEN a committed `deals` row
- WHEN a further deal is appended the way production appends it — the single `INSERT INTO deals` in `DealRepository.create_many()`, omitting the `id` column
- THEN the insert succeeds
- AND a row reusing `seq` under a DIFFERENT `backtest_id` also succeeds, because the UNIQUE constraint is the PAIR

#### Scenario: the foreign-key cascade never reaches the guard

- GIVEN `deals.backtest_id` REFERENCES `backtests (id) ON DELETE CASCADE`
- AND `foreign_keys` is ON
- WHEN a `DELETE FROM backtests` targeting the parent row is attempted
- THEN it is refused by the parent's own write-once guard before any cascade begins
- AND that ordering is asserted by matching the PARENT's refusal message, since both guards raise the same exception type and leave the rows intact

### Requirement: Deliberate Exclusions Are Recorded With Their Actual Reason

A table left outside the write-once/append-only scope MUST have its exclusion recorded together with the reason it is excluded, and that reason MUST be the true one. An exclusion justified by an absent risk, when the risk is in fact present, is worse than no record: it tells a future reader the table was assessed and found safe.

`baselines` is excluded. The reason is NOT that it is safe — the active `baselines` row decides WHICH backtest gets recomputed, and `compute_audit_hash()` reads `Baseline.backtest_id` from it, a value that is not a persisted `audit_results` column and so exists only inside the opaque hash. Repointing a baseline therefore moves the same reference this requirement protects the deals of.

`baselines` is excluded because the SHAPE of the guard does not fit: `BaselineRepository.approve()` legitimately issues `UPDATE baselines SET approved = 0` to retire the previous baseline, so an append-only rule would refuse a sanctioned write. Constraining it requires a column-scoped guard that permits the `approved` flip and freezes the rest — a separate design.

#### Scenario: the exclusion is recorded where the decision is enforced

- GIVEN `baselines` carries no write-once triggers
- WHEN a reader asks why
- THEN the schema and its tests state the shape mismatch and the sanctioned `approved` UPDATE, not an absence of risk

#### Scenario: the exclusion is pinned, not merely written down

- GIVEN a test asserting `baselines` carries no triggers
- WHEN a future change constrains it
- THEN that test fails, forcing the recorded reason to be revisited rather than silently outdated
