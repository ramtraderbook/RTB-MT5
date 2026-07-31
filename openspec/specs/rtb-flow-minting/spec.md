# RTB Flow Minting Specification

## Purpose

Mint verified designs atomically while distinguishing recognized database guard outcomes from unknown integrity defects.

## Requirements

### Requirement: Recognized Mint Integrity Refusals Are Typed

`freeze_and_mint` MUST preserve its live campaign re-read that translates concurrent campaign closure to `CampaignClosedError`. It MUST translate another recognized, expected trigger-backed mint refusal to the appropriate existing typed campaign, storage, or minting error. An `sqlite3.IntegrityError` that cannot be attributed to a supported guard or race condition MUST be re-raised unchanged.

#### Scenario: Concurrent campaign closure is typed

- GIVEN a campaign closes concurrently with a mint attempt
- WHEN the mint transaction detects the closure through its live campaign re-read
- THEN `freeze_and_mint` returns `CampaignClosedError`
- AND no design is minted

#### Scenario: Recognized trigger refusal is typed and rolled back

- GIVEN a supported database trigger refuses a mint under a recognized guard condition
- WHEN `freeze_and_mint` receives the resulting integrity failure
- THEN it returns the appropriate typed error
- AND the mint transaction leaves no candidate or finalized design partial state

#### Scenario: Unknown integrity error propagates

- GIVEN `freeze_and_mint` receives an integrity failure not attributable to a supported guard or race condition
- WHEN it handles the failure
- THEN the original integrity error propagates unchanged
- AND no partial mint state is committed

### Requirement: Mint Failures Preserve Atomicity and the DRAFTED Invariant

The mint operation MUST remain a single atomic transaction. A failed compile binding, path validation, verification check, expected infrastructure failure, or database guard check MUST mint nothing and leave the design DRAFTED, except where an existing campaign-limit rule intentionally changes campaign state.

#### Scenario: Stale evidence creates no partial state

- GIVEN a DRAFTED design fails trusted compile receipt validation
- WHEN minting is attempted
- THEN no candidate or finalized design state is created
- AND the design remains DRAFTED

### Requirement: Minting Does Not Expand Product Capabilities

This repair MUST NOT add trade/order-mutation capabilities, candidate-state changes, capability-grant changes, audit-readonly expansion, migrations, or lifecycle changes beyond the stated failure handling.

#### Scenario: Minting interface remains capability-derived and non-trading

- GIVEN the repaired minting flow is inspected
- WHEN registered capabilities and lifecycle effects are evaluated
- THEN trade mutation remains structurally absent
- AND no new lifecycle or migration behavior is present

### Requirement: A Minted Candidate Carries Its Own Strategy Business Key

`mint_generated_candidate()` MUST persist the new `candidates` row with
`lineage_strategy_id` set to the minted design's own `strategy_id` —
never `NULL`.

`candidates.lineage_strategy_id` is the candidate's OWN business key
("joins strategies.strategy_id once registered"), not an ancestry
pointer. `rtb.campaign.approval_gate.freeze_approved_package()` — the
sole sanctioned path onto `APPROVED_FOR_DEMO` — refuses a `NULL` value,
so a minted candidate without it can never be approved.

The value MUST be written at INSERT. Migration 002's
`candidates_freeze_after_campaign_oos` trigger names
`lineage_strategy_id` among the columns frozen once the campaign's
`oos_results` row exists, so no later write can supply or correct it.

The value MUST be `design.strategy_id` — the same field
`rtb.orchestrator.__main__._design_strategy_id()` reads back out of the
design's own persisted `design_json` to resolve the `strategies` row the
approval gate is later handed. A second, independently-supplied source
for this identity is forbidden: it could desync from the row, which is
the condition design decision D4 exists to prevent.

`mint_generated_candidate()` MUST verify, inside its own transaction and
before committing, that the persisted `lineage_strategy_id` is the value
it wrote, and MUST roll the entire mint back otherwise. This assertion
is scoped to persistence fidelity ONLY — it does not, and cannot, verify
that the design's `strategy_id` names a registered or correct strategy;
no `strategies` row need exist at mint time.

#### Scenario: a minted candidate carries the design's strategy_id

- GIVEN a `DRAFTED` `strategy_designs` row whose design declares `strategy_id` `"rsi-cross-01"`
- WHEN `mint_generated_candidate()` mints it
- THEN the persisted `candidates` row's `lineage_strategy_id` is `"rsi-cross-01"`
- AND it is not `NULL`

#### Scenario: the value tracks the design, not a constant

- GIVEN two designs in the same campaign declaring different `strategy_id` values
- WHEN each is minted
- THEN each candidate's `lineage_strategy_id` equals its OWN design's `strategy_id`

#### Scenario: the column cannot be repaired after the campaign's out-of-sample look

- GIVEN a minted candidate whose campaign already has an `oos_results` row
- WHEN an `UPDATE` attempts to change its `lineage_strategy_id`
- THEN the write is refused by `candidates_freeze_after_campaign_oos`
- AND the persisted value is unchanged

#### Scenario: a flow-minted candidate reaches APPROVED_FOR_DEMO

- GIVEN a candidate minted by `mint_generated_candidate()`
- AND a `strategies` row registered under the same design's `strategy_id`
- AND a passing `oos_results` row bound to a backtest of that strategy, plus passing walk-forward, sensitivity and Monte-Carlo evidence
- WHEN `freeze_approved_package()` is called for it
- THEN it freezes, the candidate reaches `APPROVED_FOR_DEMO`, and an `approved_packages` row exists

#### Scenario: a NULL lineage is still refused

- GIVEN an otherwise evidence-complete candidate at `MONTE_CARLO_PASSED` whose `lineage_strategy_id` is `NULL`
- WHEN `freeze_approved_package()` is called for it
- THEN it raises `IncompleteApprovalEvidenceError`
- AND the candidate stays at `MONTE_CARLO_PASSED` with no `approved_packages` row

### Requirement: The Backtest-Lineage Provenance Guard Applies on the Production Path

Migration 014's `oos_results_backtest_matches_candidate_lineage` trigger
is NULL-safe: it enforces only when BOTH the referenced backtest's
`strategy_id` and the candidate's `lineage_strategy_id` are non-`NULL`.
Once a minted candidate carries its own business key, that guard becomes
live for every candidate the production front mints.

A healthy drive MUST still succeed: the `strategy_id` that
`rtb.storage.ingest.ingest_report()` persists into `backtests` is
`StrategyBinding.strategy_id`, which
`rtb.orchestrator.driver.run_candidate_pipeline()` builds from the
`strategies` row resolved from the design's own `strategy_id` — the same
value now persisted as the candidate's lineage. The two sides of the
guard are therefore equal by construction, and this equality MUST be
asserted directly rather than inferred.

A genuinely mismatched backtest MUST still be refused with
`BacktestLineageMismatchError`, with no mutation and the campaign's
write-once out-of-sample look unspent.

#### Scenario: the healthy drive still records its oos_results row

- GIVEN a flow-minted candidate at `OPTIMIZED`
- AND a backtest ingested under a `StrategyBinding` naming the design's own `strategy_id`
- WHEN `record_oos_result()` is called with that backtest
- THEN the `oos_results` row is recorded and the candidate reaches `OUT_OF_SAMPLE_PASSED`

#### Scenario: the ingested backtest carries the design's strategy_id

- GIVEN a flow-minted candidate and a backtest ingested through `ingest_report()` for its resolved strategy
- WHEN both persisted rows are read
- THEN `backtests.strategy_id`, `candidates.lineage_strategy_id`, and the design's `strategy_id` are all equal

#### Scenario: a mismatched backtest is refused

- GIVEN a flow-minted candidate at `OPTIMIZED`
- AND a backtest ingested under a DIFFERENT registered strategy
- WHEN `record_oos_result()` is called with that backtest
- THEN it raises `BacktestLineageMismatchError`
- AND no `oos_results` row exists, so the campaign's one out-of-sample look is unspent
