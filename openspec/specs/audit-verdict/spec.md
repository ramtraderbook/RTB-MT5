# audit-verdict Specification

## Purpose

Delivers the threshold policy Phase 3 deliberately deferred: a fail-closed
bounded threshold config, a pure criterion, a pure verdict function over
`BaselineComparison`, write-once persistence, and the `run_audit()` entry
point wiring live deals, adaptation, comparison, and verdict end-to-end for
System B's on-demand audits.

## Requirements

### Requirement: AuditThresholdConfig Is Fail-Closed and Bounded

`AuditThresholdConfig` MUST be a frozen, slotted dataclass whose
`__post_init__` validates every bound and raises on any invalid value
(mirroring `MonteCarloConfig`). It MUST be JSON-serializable. The SAME
threshold policy MUST apply regardless of whether the audited account is
demo or real.

#### Scenario: Invalid bound rejected at construction
- GIVEN an out-of-range threshold value
- WHEN `AuditThresholdConfig` is constructed
- THEN `__post_init__` raises and no config instance is produced

#### Scenario: Same config applies to demo and real
- GIVEN one `AuditThresholdConfig`
- WHEN audits run against a demo account and a real account
- THEN the identical config and criterion apply to both, with no account-kind branch

### Requirement: AuditCriterion Is a Pure Callable With a Default

`AuditCriterion` MUST be a pure `Callable[[BaselineComparison,
AuditThresholdConfig], bool]` with a documented default, mirroring
`MonteCarloCriterion`. It MUST NOT perform I/O or mutate its inputs.

#### Scenario: Default criterion evaluates deterministically
- GIVEN the same `BaselineComparison` and `AuditThresholdConfig`
- WHEN the default criterion runs twice
- THEN both calls return the identical boolean

### Requirement: evaluate_audit() Yields One Overall Verdict Plus Per-Metric Detail

`evaluate_audit()` MUST be pure and return exactly one overall verdict —
`PASS`, `FAIL`, or `BLOCKED` — together with the full `BaselineComparison`
payload for traceability. It MUST NOT emit a per-metric pass/fail flag.

#### Scenario: Passing comparison yields PASS with full detail attached
- GIVEN a `BaselineComparison` and config the criterion accepts
- WHEN `evaluate_audit()` runs
- THEN it returns verdict `PASS` and the same `BaselineComparison` deviations, with no per-metric flag added

#### Scenario: Failing comparison yields FAIL, informational only
- GIVEN a `BaselineComparison` the criterion rejects
- WHEN `evaluate_audit()` runs
- THEN it returns verdict `FAIL` with the deviation detail attached, and performs no mutation of any approved-package or campaign state

### Requirement: Missing or Stale Baseline Yields BLOCKED, Never PASS

`run_audit()` MUST return `BLOCKED` — never `PASS` — whenever no active
baseline exists for the exact approved package's strategy version, or the
baseline comparison cannot be computed for any reason (e.g.
`NoActiveBaselineError`, adapter fail-closed error, missing
`approved_package_id`).

#### Scenario: No active baseline blocks the audit
- GIVEN an approved package whose strategy version has no active baseline
- WHEN `run_audit()` is invoked
- THEN it returns `BLOCKED`, writes an `audit_results` row recording `BLOCKED`, and never returns `PASS`

#### Scenario: Adapter failure blocks the audit
- GIVEN the live-deal adapter raises its fail-closed error
- WHEN `run_audit()` is invoked
- THEN it returns `BLOCKED` and records that outcome, propagating no partial comparison

### Requirement: audit_results Persistence Is Write-Once

Migration 009 MUST add a STRICT `audit_results` table with an
`approved_package_id` FK, terminal/account provenance, the serialized
`BaselineComparison` payload, and the verdict. UPDATE and DELETE MUST be
rejected by triggers, mirroring `approved_packages`/`oos_results`.

#### Scenario: First insert succeeds
- GIVEN a completed `run_audit()` call
- WHEN the result is recorded
- THEN exactly one `audit_results` row is inserted with provenance, comparison payload, and verdict

#### Scenario: Direct UPDATE and DELETE blocked
- GIVEN an existing `audit_results` row
- WHEN an `UPDATE` or `DELETE` is issued directly against it
- THEN a trigger raises, the statement fails, and the row is unchanged

### Requirement: run_audit() Wires the Vertical Fail-Closed End-to-End

`run_audit()` MUST fetch live deals, adapt them, compare against baseline,
evaluate the verdict, and persist the result, failing closed
(returning/recording `BLOCKED`, writing no partial row) on any missing or
invalid input at any stage.

#### Scenario: Full happy path produces a PASS record
- GIVEN a valid live window, a sound adaptation, and a passing comparison
- WHEN `run_audit()` runs
- THEN it returns `PASS` and exactly one `audit_results` row is written reflecting it

### Requirement: No Trade/Order-Mutation Capability Introduced

This capability MUST NOT define, import, or expose any order-mutation
symbol, MUST NOT add a `Capability` enum member, and MUST NOT alter
`MODE_CAPABILITIES`. The structural source-scan test MUST remain green.

#### Scenario: Structural source-scan stays green
- GIVEN the `rtb/audit/` module tree
- WHEN the structural source-scan test runs
- THEN it finds no forbidden trade/order-mutation symbols and no `Capability`/`MODE_CAPABILITIES` changes

### Requirement: Migration 009 Is Strictly Additive

Migration 009 MUST NOT alter migrations 001-008; their golden-hash tests
MUST pass unmodified.

#### Scenario: Golden hashes unchanged after migration 009
- GIVEN the schema at migration 008
- WHEN migration 009 runs
- THEN `schema_version` increments to 9, `audit_results` exists, and migrations 001-008's golden hashes are unchanged

### Requirement: Windowed Audit Drawdown Is Computed From the Window's Own Opening Level

A windowed audit MUST compute `max_drawdown`/`max_drawdown_percent` over a series that begins at the balance level the window opened at, not at the balance after its first in-window trading deal.

The audit runner already derives that level to seed its cash-flow-excluded rebase; it MUST also supply it to the analytics computation. It MUST NOT supply an opening level when computing the backtest baseline's own analytics, which is a full history.

(Previously: the level was used only as a running-sum seed and never entered the series. Because `max_drawdown_percent` is gated with `adverse="above"`, the resulting understatement could only ever read as an improvement — never a breach, never BLOCKED — making the defect fail-open on a gated metric. The runner's own documentation asserted the opposite, claiming the opening level WAS visible.)

#### Scenario: a window opening mid-position reports its real drawdown

- GIVEN an audit window whose first in-window trading deal closes a position opened before the window, at a loss
- WHEN the audit runs
- THEN the comparison payload's `max_drawdown_percent` reflects the decline from the window's opening level

#### Scenario: the baseline is computed without an opening level

- GIVEN an audit comparing a live window against a backtest baseline
- WHEN the baseline's analytics are computed
- THEN no opening level is supplied, so the stored baseline figures are unchanged

### Requirement: The Documented Limitation States Only What Holds

The runner's documentation of what a windowed audit cannot see MUST NOT claim visibility the computation does not have.

(Previously: it said a windowed audit sees no peak from before the window "beyond the single absolute balance level the window opens at", asserting that opening level was visible when it was not.)

#### Scenario: the remaining limitation is stated accurately

- GIVEN the runner's documentation of windowed-audit limitations
- THEN it states that a peak occurring strictly before the window is invisible
- AND that the window's opening level is the floor of what the window can know
