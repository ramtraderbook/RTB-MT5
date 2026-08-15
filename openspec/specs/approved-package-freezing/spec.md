# Approved-Package Freezing Specification

## Purpose

Freezes an approved candidate into an immutable, checksummed, versioned
package row — the reproducible, tamper-evident handoff from System A to
System B. The freeze gate is the sole path onto `APPROVED_FOR_DEMO`:
it fails closed unless all four upstream robustness evidence rows are
present and passing, then writes exactly one write-once `approved_packages`
row per candidate inside the same transaction as the state transition. The
operator export command subsequently materializes the EA, audited kernel
headers, approved parameters, manifest, and README into a copyable directory;
that export reads the frozen row and does not mutate the database.

## Requirements

### Requirement: Freeze Gate Is the Sole Path to APPROVED_FOR_DEMO

Only the freeze gate may drive a candidate to `APPROVED_FOR_DEMO`. `machine.transition()` MUST refuse `APPROVED_FOR_DEMO` as a target unconditionally (see `campaign-state-machine`, requirement "Only Table-Defined Transitions Succeed").

#### Scenario: Freeze gate succeeds and drives the edge
- GIVEN a candidate in `MONTE_CARLO_PASSED` with all four gate-evidence rows present and `passed=1`
- WHEN the freeze gate is invoked
- THEN the candidate moves to `APPROVED_FOR_DEMO` and exactly one `approved_packages` row is inserted

### Requirement: APPROVED_FOR_DEMO Is Structurally Locked to a Package Row

Reaching `APPROVED_FOR_DEMO` MUST be structurally impossible without a corresponding `approved_packages` row — enforced by a migration-007 `BEFORE UPDATE` trigger on `candidates` (mirroring the migration-002 OOS write-once lock), NOT merely by the application-layer `transition()` refusal and gate-sole-path discipline. This is a load-bearing safety invariant: `APPROVED_FOR_DEMO` is the terminal handoff to System B (human demo/real), so it must be locked structurally, exactly as `OUT_OF_SAMPLE_PASSED` is. To satisfy the trigger, the freeze gate MUST insert the `approved_packages` row BEFORE the candidate-state `UPDATE`, within the same transaction (mirroring `record_oos_result`'s insert-then-transition ordering).

#### Scenario: Raw UPDATE to APPROVED_FOR_DEMO without a package is refused
- GIVEN a candidate in `MONTE_CARLO_PASSED` with a passing `oos_results` row but NO `approved_packages` row
- WHEN a raw `UPDATE candidates SET state = 'APPROVED_FOR_DEMO'` is issued directly, bypassing the freeze gate
- THEN the migration-007 trigger raises, the statement fails, and the candidate remains `MONTE_CARLO_PASSED`

#### Scenario: The freeze gate satisfies the lock by inserting the package first
- GIVEN a candidate freezing through the gate with all evidence present
- WHEN the gate runs its single transaction
- THEN the `approved_packages` row is inserted BEFORE the candidate `UPDATE` to `APPROVED_FOR_DEMO`, so the trigger finds the required package row and the transition succeeds

### Requirement: Missing-Evidence Guard Fails Closed

The freeze gate MUST fail closed with a typed error and no mutation unless OOS, true walk-forward, sensitivity, Monte Carlo, causal validation, statistical sufficiency, tester-profile conformance, and dataset-consumption evidence all exist and pass conclusively. Legacy or unavailable evidence MUST NOT be projected as passing.

(Previously: approval required only the four OOS, walk-forward, sensitivity, and Monte Carlo pass rows.)

#### Scenario: Required evidence is missing

- GIVEN any required evidence record or conclusive pass is absent
- WHEN the freeze gate is evaluated
- THEN no package is written and the candidate does not reach `APPROVED_FOR_DEMO`

#### Scenario: Missing OOS evidence rejected

- GIVEN no conclusive passing OOS result exists
- WHEN the freeze gate is evaluated
- THEN it raises a typed error and performs no mutation

#### Scenario: Missing walk-forward evidence rejected

- GIVEN no conclusive true walk-forward result exists
- WHEN the freeze gate is evaluated
- THEN it raises a typed error and performs no mutation

#### Scenario: Missing sensitivity evidence rejected

- GIVEN no passing sensitivity result exists
- WHEN the freeze gate is evaluated
- THEN it raises a typed error and performs no mutation

#### Scenario: Missing Monte Carlo evidence rejected

- GIVEN no passing Monte Carlo result exists
- WHEN the freeze gate is evaluated
- THEN it raises a typed error and performs no mutation

#### Scenario: Complete evidence passes

- GIVEN every required record is conclusive, passing, and bound to the same candidate and profile
- WHEN the freeze gate is evaluated
- THEN normal atomic package creation may proceed

### Requirement: Approved Package Persistence Is Write-Once

`approved_packages` MUST be a STRICT SQLite table with `UNIQUE(candidate_id)`, storing the manifest (identity: `strategy_id`/`version`/`magic_number`/`symbol`/`timeframe` + params + the four gate-evidence snapshots), `code_sha256`, `package_sha256`, and `recorded_at_utc`. UPDATE, DELETE, and a second INSERT per candidate MUST be rejected by triggers, mirroring `oos_results_no_update`/`_no_delete`/`_one_per_campaign`.

#### Scenario: First insert succeeds
- GIVEN a candidate with no existing `approved_packages` row
- WHEN the freeze gate records the package
- THEN exactly one row is inserted with the manifest, `code_sha256`, `package_sha256`, and `recorded_at_utc`

#### Scenario: Direct UPDATE blocked
- GIVEN an existing `approved_packages` row
- WHEN an `UPDATE` is issued directly against it, bypassing the application
- THEN a trigger raises, the statement fails, and the row is unchanged

#### Scenario: Direct DELETE blocked
- GIVEN an existing `approved_packages` row
- WHEN a `DELETE` is issued directly against it
- THEN a trigger raises, the statement fails, and the row remains

#### Scenario: Second insert for the same candidate rejected
- GIVEN a candidate already has an `approved_packages` row
- WHEN a second insert is attempted for that `candidate_id`
- THEN it is rejected by the `UNIQUE(candidate_id)` constraint (or an equivalent trigger)

### Requirement: Deterministic, Canonical Manifest and Checksum

`build_manifest()` MUST be a pure function producing a canonically, byte-stable serialization. `package_sha256` MUST be a checksum over that canonical manifest. The same candidate and the same inputs MUST always produce byte-identical manifest bytes and an identical `package_sha256`.

#### Scenario: Byte-identical manifest and checksum on repeat
- GIVEN the same candidate, identity, params, and the same four evidence snapshots
- WHEN `build_manifest()` runs twice
- THEN both runs produce byte-identical manifest serializations and identical `package_sha256` values

### Requirement: Single-Transaction Gate Atomicity and Guards

The gate MUST validate `candidate.campaign_id == campaign.id` before any write, raising a typed ownership error otherwise. It MUST raise loudly, before touching `conn`, if called while `conn` is already inside an open transaction. It MUST call the standalone `enforce_campaign_limits()` before, and outside, its own atomic block. It MUST then perform the candidate-state UPDATE (a plain `UPDATE` so the migration-002 OOS-lock trigger still fires), the `transition_log` append, and the `approved_packages` insert inside exactly ONE `with transaction(conn):` block; a mid-write failure MUST roll back all of it, leaving the candidate at `MONTE_CARLO_PASSED` with no orphaned rows, and a retried call MUST be safe.

#### Scenario: Ownership mismatch rejected before any write
- GIVEN a candidate whose `campaign_id` does not match the target campaign
- WHEN the freeze gate is evaluated
- THEN a typed ownership error is raised and no row is written

#### Scenario: Called inside an open transaction fails loudly
- GIVEN `conn` already has an open transaction
- WHEN the freeze gate is invoked
- THEN it raises immediately, before any statement executes

#### Scenario: Mid-write failure rolls back completely and retry succeeds
- GIVEN the `approved_packages` insert succeeded but a later statement in the same transaction (e.g. the candidate-state UPDATE or `transition_log` append) fails before commit
- WHEN the transaction rolls back
- THEN the candidate remains `MONTE_CARLO_PASSED`, no `approved_packages` row exists (the earlier insert is rolled back with the rest), and re-invoking the gate with the same inputs succeeds and produces exactly one package row

#### Scenario: Migration-002 OOS-lock trigger still fires on the candidate UPDATE
- GIVEN the freeze gate's plain `UPDATE candidates SET state = 'APPROVED_FOR_DEMO'`
- WHEN that statement executes inside the gate's transaction
- THEN the existing migration-002 OOS-lock trigger evaluates exactly as it does for any other candidate state UPDATE

### Requirement: OOS Write-Once Lock and Evidence Tables Preserved

Reaching `APPROVED_FOR_DEMO` still requires the pre-existing same-campaign `passed=1` `oos_results` row (already trigger-enforced). The freeze gate MUST NOT insert, update, or delete any `oos_results`, `walk_forward_results`, `sensitivity_results`, or `monte_carlo_results` row — it only reads them.

#### Scenario: Freeze gate never mutates evidence tables
- GIVEN a candidate in `MONTE_CARLO_PASSED` with all four evidence rows present and passing
- WHEN the freeze gate is evaluated
- THEN it reads all four evidence rows but issues no INSERT, UPDATE, or DELETE against `oos_results`, `walk_forward_results`, `sensitivity_results`, or `monte_carlo_results`

### Requirement: Code Identity via Read-Only Checksum, Not Archival

The package stores a `code_sha256` of the caller-supplied `.mq5`/`.ex5` EA source. The code bytes are NOT archived (documented limitation; filesystem archival is a separate future change). `hash_ea_source(path)` MUST be a read-only helper that computes this hash without mutating the source file.

#### Scenario: Same file produces the same hash
- GIVEN an EA source file
- WHEN `hash_ea_source(path)` is called twice without modifying the file
- THEN both calls return the identical `code_sha256`

#### Scenario: Modified file produces a different hash
- GIVEN an EA source file, then a modification to its contents
- WHEN `hash_ea_source(path)` is called before and after the modification
- THEN the two hashes differ, making post-freeze code drift detectable

### Requirement: Package Identity Follows Strategy Version

The package is bound to the candidate's identity (`strategy_id`, `version`, `magic_number`, `symbol`, `timeframe`). Any parameter or code change producing a new version yields a new candidate, which yields its own package — there is no update path that merges a change into an existing package.

#### Scenario: A new version produces its own package, not an update
- GIVEN candidate A (strategy_id S, version 1) already has an `approved_packages` row
- WHEN a changed candidate B (strategy_id S, version 2) independently reaches `MONTE_CARLO_PASSED` and freezes
- THEN a second, distinct `approved_packages` row is inserted for candidate B, and candidate A's row is untouched

### Requirement: Freeze Trusts Guarded Evidence Rows

The freeze gate MUST require the presence and `passed=1` status of the four gate-evidence rows, but MUST NOT re-run the OOS, walk-forward, sensitivity, or Monte Carlo engines to re-verify their aggregates. That verification is each evidence row's own guarded, write-once writer's responsibility. This is a documented trust boundary, not a gap.

#### Scenario: Evidence rows are trusted as already-guarded, not recomputed
- GIVEN four evidence rows already validated and written by their own gates
- WHEN the freeze gate evaluates the candidate
- THEN it reads and snapshots those rows into the manifest without recomputing or re-running any underlying robustness engine

### Requirement: No New MT5 Execution Path; Migration Is Additive

The freeze module MUST NOT define, import, or expose any order-mutation symbol (`order_send`, `order_check`, `order_calc_*`, `Buy(`, `Sell(`). Migration 007 MUST be additive and forward-only, consistent with prior migrations.

#### Scenario: Structural source-scan stays green
- GIVEN the freeze module tree
- WHEN the structural source-scan test runs
- THEN it finds no forbidden trade/order-mutation symbols anywhere under the new module(s)

#### Scenario: Migration is additive
- GIVEN the migration 006 schema is present
- WHEN migration 007 runs
- THEN `schema_version` increments, `approved_packages` exists, and all prior tables/rows are unchanged

### Requirement: Complete Reproducible Manifest

The immutable manifest MUST include original instruction/hash, normalized request, design, contract/template versions, provider metadata when supplied, source/binary hashes, parameters by stage, tester profile and effective receipts, dataset identities, every trial and total search cost, robustness configuration, and relevant runtime/dependency versions.

#### Scenario: Manifest replay comparison

- GIVEN a frozen package is inspected later
- WHEN its manifest is validated
- THEN every decision-driving input and evidence identity is available without consulting mutable defaults
