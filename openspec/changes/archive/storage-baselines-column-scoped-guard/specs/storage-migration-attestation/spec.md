# storage-migration-attestation (delta)

## MODIFIED Requirements

### Requirement: Deliberate Exclusions Are Recorded With Their Actual Reason

A table left outside the write-once/append-only scope MUST have its exclusion recorded together with the reason it is excluded, and that reason MUST be the true one. An exclusion justified by an absent risk, when the risk is in fact present, is worse than no record: it tells a future reader the table was assessed and found safe.

An exclusion whose stated reason is a SHAPE mismatch — the risk is real, but the available rule would refuse a sanctioned write — MUST be revisited by measuring the legitimate mutation surface, not by assuming it is unbounded. Where that surface turns out to be a small, enumerable set of transitions, a rule permitting exactly those and nothing else is expressible, and the exclusion no longer holds.

`baselines` was excluded on exactly that ground and has now been constrained accordingly (see the requirement below). No table currently carries a standing exclusion from this scope.

#### Scenario: an exclusion states a real reason, never an absent risk

- GIVEN any table left outside this scope
- WHEN a reader asks why
- THEN the recorded reason is the true one, and a shape mismatch is recorded as a shape mismatch rather than as safety

#### Scenario: a shape-mismatch exclusion is revisited by measurement

- GIVEN a table excluded because a blanket rule would refuse a sanctioned write
- WHEN its legitimate mutation surface is measured across production and tests
- AND that surface is a small enumerable set of transitions
- THEN a rule permitting exactly those transitions is written, and the exclusion is discharged

## ADDED Requirements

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
