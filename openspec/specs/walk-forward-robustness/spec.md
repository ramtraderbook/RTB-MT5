# Walk-Forward Robustness Specification

## Purpose

Deterministic walk-forward robustness gate over a candidate's in-sample range. Generates fold windows strictly confined to `train_start_utc..oos_start_utc`, runs each fold as one independent deterministic Phase 2 `run_backtest()` call, aggregates per-fold metrics into a configurable stability criterion, and persists the outcome. Distinguishes candidates that generalize across in-sample folds from single-window overfits before a candidate may advance past `OUT_OF_SAMPLE_PASSED`. Never re-evaluates or touches the locked OOS window — that remains `oos-write-once-lock`/`monte-carlo-robustness` territory; the one-look invariant covers the whole anti-overfitting architecture, not just OOS storage.

## Requirements

### Requirement: Deterministic Orchestration Over Independently Deterministic Per-Fold Backtests

Fold-window generation, per-fold dispatch order, and result aggregation MUST be pure functions of the campaign's in-sample range and fold configuration — no clock or random reads. Each fold MUST be evaluated by exactly one call to the existing Phase 2 `run_backtest()` (same generated `.ini`/`.set` -> same tester output); the orchestrator MUST NOT depend on, invoke, or require the native MT5 optimizer.

#### Scenario: Byte-identical orchestration replay
- GIVEN the same in-sample range, fold config, and candidate parameters
- WHEN the walk-forward orchestration runs twice
- THEN both runs generate identical fold windows, dispatch folds in the same order, and produce byte-identical aggregated results

#### Scenario: Per-fold backtest is a single deterministic run
- GIVEN a generated fold window and the candidate's `.set` file
- WHEN that fold is evaluated
- THEN exactly one `run_backtest()` call executes for that fold, and no native MT5 optimizer sweep is invoked anywhere in the path

### Requirement: In-Sample Fold Confinement Is Load-Bearing

Every fold window MUST lie strictly within `train_start_utc..oos_start_utc`. A fold window that would intersect or cross `oos_start_utc` MUST be rejected (fail-closed), never clamped or silently truncated into the locked OOS range.

#### Scenario: All generated folds lie within the in-sample range
- GIVEN a campaign's `train_start_utc`, `oos_start_utc`, and a fold configuration
- WHEN fold windows are generated
- THEN every fold's start and end timestamps satisfy `train_start_utc <= fold_start` and `fold_end <= oos_start_utc`

#### Scenario: A fold crossing oos_start_utc is rejected
- GIVEN a fold configuration that would produce a window extending past `oos_start_utc`
- WHEN fold generation runs
- THEN it fails closed with a typed error and no fold windows are produced or dispatched

### Requirement: Configurable, Deterministic Aggregate Pass Criterion

The pass criterion MUST be a pure function `(fold_results) -> passed` with no clock or random reads, campaign-configurable, with a documented default.

#### Scenario: Default criterion evaluated
- GIVEN a candidate's fold results and no campaign-specific criterion override
- WHEN the criterion is evaluated
- THEN the documented default stability rule is applied and a boolean `passed` is returned

#### Scenario: Criterion is deterministic and campaign-configurable
- GIVEN two campaigns with different configured criteria evaluating equivalent fold results
- WHEN each is evaluated
- THEN each applies only its own campaign's criterion, and repeated evaluation of identical fold results yields the same outcome every time

### Requirement: Single-Transaction Gate Atomicity and Guards

The gate MUST validate `candidate.campaign_id == campaign.id` before any write, raising a typed ownership error otherwise. It MUST raise loudly, before touching `conn`, if called while `conn` is already inside an open transaction. It MUST call the standalone `enforce_campaign_limits()` before, and outside, its own atomic block. It MUST then perform, inside exactly ONE `with transaction(conn):` block and in this order, the `walk_forward_results` insert FIRST, then the candidate-state UPDATE (a plain `UPDATE` so the migration-002 OOS-lock trigger and the migration-008 evidence-required trigger both still fire), then `transition_log` append(s); a mid-write failure MUST roll back all of it, leaving the candidate at its prior state with no orphaned rows, and a retried call MUST be safe.

#### Scenario: Ownership mismatch rejected before any write
- GIVEN a candidate whose `campaign_id` does not match the target campaign
- WHEN the walk-forward gate is evaluated
- THEN a typed ownership error is raised and no row is written

#### Scenario: Called inside an open transaction fails loudly
- GIVEN `conn` already has an open transaction
- WHEN the walk-forward gate is invoked
- THEN it raises immediately, before any statement executes

#### Scenario: Mid-write failure rolls back completely and retry succeeds
- GIVEN the `walk_forward_results` insert succeeded but the candidate-state UPDATE or `transition_log` append fails before commit
- WHEN the transaction rolls back
- THEN the candidate remains `OUT_OF_SAMPLE_PASSED`, no `walk_forward_results` row exists (the earlier insert is rolled back with the rest), and re-invoking the gate with the same inputs succeeds and produces exactly one evidence row

#### Scenario: A passed evaluation reaches WALK_FORWARD_PASSED with exactly one evidence row
- GIVEN a candidate in `OUT_OF_SAMPLE_PASSED` whose fold results pass the configured criterion
- WHEN the gate completes its transaction
- THEN exactly one `walk_forward_results` row exists (inserted before the UPDATE) and the candidate is `WALK_FORWARD_PASSED`

#### Scenario: A failed evaluation reaches CANDIDATE_REJECTED with its evidence row
- GIVEN a candidate in `OUT_OF_SAMPLE_PASSED` whose fold results fail the configured criterion
- WHEN the gate completes its transaction
- THEN exactly one `walk_forward_results` row exists with `passed=0` (inserted before the UPDATE), the candidate is `CANDIDATE_REJECTED`, and the campaign is `CAMPAIGN_REJECTED`

#### Scenario: Migration-002 OOS-lock trigger still fires on the candidate UPDATE
- GIVEN the gate's plain `UPDATE candidates SET state = 'WALK_FORWARD_PASSED'` (or `CANDIDATE_REJECTED`)
- WHEN that statement executes inside the gate's transaction, after the evidence insert
- THEN the existing migration-002 OOS-lock trigger evaluates exactly as it does for any other candidate state UPDATE

### Requirement: Fail-Closed on Degenerate Fold Input or Per-Fold Failure

Degenerate inputs — fewer than the configured minimum fold count, a fold with insufficient trades, or a per-fold backtest execution failure — MUST fail closed by raising a typed error. Such a failure is INCONCLUSIVE (an infrastructure or insufficient-data condition), NOT a criterion FAIL: it MUST NOT transition the candidate, MUST NOT write a `walk_forward_results` row, and MUST leave the candidate at `OUT_OF_SAMPLE_PASSED` so a later retry (once the cause is resolved) is safe. This deliberately distinguishes an infrastructure/degenerate failure from a genuine criterion failure — only a conclusive criterion evaluation may drive `CANDIDATE_REJECTED`, since a post-OOS rejection irreversibly ends the campaign and must never be triggered by a transient tester error. No partial or silent-pass result is ever produced.

#### Scenario: Too few folds raises without mutation
- GIVEN a fold configuration producing fewer folds than the configured minimum
- WHEN orchestration runs
- THEN it fails closed with a typed error, no `walk_forward_results` row is written, and the candidate remains `OUT_OF_SAMPLE_PASSED`

#### Scenario: A fold with insufficient trades raises without mutation
- GIVEN a fold whose backtest produces fewer trades than the configured minimum
- WHEN aggregation is attempted
- THEN it fails closed with a typed error rather than computing a criterion over insufficient data, no evidence row is written, and the candidate remains `OUT_OF_SAMPLE_PASSED`

#### Scenario: A per-fold backtest failure raises without mutation and is retry-safe
- GIVEN one fold's `run_backtest()` call raises or errors
- WHEN orchestration is running the fold sequence
- THEN the whole walk-forward evaluation fails closed with a typed error, no partial fold set is silently aggregated into a pass, the candidate is NOT transitioned (stays `OUT_OF_SAMPLE_PASSED`), no `walk_forward_results` row is written, and re-invoking the gate after the cause is resolved is safe

### Requirement: walk_forward_results Persistence Contract

`walk_forward_results` MUST be a STRICT SQLite table with `UNIQUE(candidate_id)` referencing `candidates(id)`, storing the fold windows, per-fold metrics (JSON), the aggregate stability metric, `passed`, and `recorded_at_utc`. Migration 005 MUST be additive and forward-only.

#### Scenario: First evaluation insert succeeds
- GIVEN a candidate with no existing `walk_forward_results` row
- WHEN the gate records its evaluation
- THEN exactly one row is inserted with fold windows, per-fold metrics, aggregate metric, `passed`, and `recorded_at_utc`

#### Scenario: Second insert for the same candidate rejected
- GIVEN a candidate already has a `walk_forward_results` row
- WHEN a second insert is attempted for that `candidate_id`
- THEN it is rejected by the `UNIQUE(candidate_id)` constraint

#### Scenario: Migration is additive
- GIVEN the Phase 4/5-slice-1 schema is present
- WHEN migration 005 runs
- THEN `schema_version` increments, `walk_forward_results` exists, and all prior tables/rows are unchanged

### Requirement: No New MT5 Execution Path; Research-Terminal Isolation Unaffected

The orchestrator MUST NOT define, import, or expose any order-mutation symbol (`order_send`, `order_check`, `order_calc_*`, `Buy(`, `Sell(`), and MUST launch fold backtests only through the existing `research`-terminal guard/launch choke point (unchanged from Phase 2/4).

#### Scenario: Structural source-scan stays green
- GIVEN the walk-forward module tree
- WHEN the structural source-scan test runs
- THEN it finds no forbidden trade/order-mutation symbols anywhere under the new module(s)

#### Scenario: Fold backtests run only on research terminals
- GIVEN a fold's `run_backtest()` dispatch
- WHEN it launches the MT5 tester
- THEN it goes through the existing `guard.approve()`/`process.launch()` choke point and only ever targets a `research`-mode terminal

### Requirement: Walk-Forward Gate Verifies Aggregates Against a Recompute

The walk-forward gate MUST obtain ground truth by recomputing via the existing pure builder `build_walk_forward_result(result.fold_windows, result.fold_results)` — no formula reimplementation — and MUST reject with a typed `CampaignError` if the recomputed result does not equal (frozen-dataclass `==`, exact, no tolerance) the caller-supplied `WalkForwardResult`. The gate MUST NOT gate on the supplied result's self-reported aggregate fields (`profitable_fold_fraction`, `total_net_profit`, `max_fold_profit_share`) alone. This check follows the shared aggregate-consistency contract (see "Gate Pass Criteria Gate on Recomputed Ground Truth, Not Self-Reported Aggregates" below): pure, pre-transaction, no mutation on failure.

#### Scenario: Honest result matches the recompute and proceeds
- GIVEN a `WalkForwardResult` produced by `build_walk_forward_result(fold_windows, fold_results)` from genuine fold data
- WHEN the walk-forward gate evaluates the candidate
- THEN the recomputed result equals the supplied result exactly, and the gate proceeds to normal pass/fail evaluation with no false-reject

#### Scenario: Hand-set total_net_profit is rejected before any mutation
- GIVEN a `WalkForwardResult` with genuine `fold_windows`/`fold_results` but a hand-set `total_net_profit` that the builder does not produce from those folds
- WHEN the walk-forward gate evaluates the candidate
- THEN it raises a typed `CampaignError`, the candidate is NOT transitioned, and no `walk_forward_results` row is written

#### Scenario: Aggregate-consistency check runs before the transaction
- GIVEN a candidate that would otherwise pass ownership and confinement guards
- WHEN the aggregate-consistency guard runs
- THEN it executes and completes (pass or raise) entirely outside and before the gate's `with transaction(conn):` block, mutating nothing on rejection

### Requirement: Gate Pass Criteria Gate on Recomputed Ground Truth, Not Self-Reported Aggregates

Across all three robustness gates (Monte-Carlo, walk-forward, parameter-sensitivity), the aggregate-consistency check MUST be a PURE guard — no clock, no random reads, no side effects — that runs BEFORE the gate's atomic transaction, alongside the existing evidence-binding/confinement guards (`_validate_fold_confinement`, `_validate_sensitivity_evidence`). On mismatch it MUST mutate no state (no candidate-status update, no `transition_log` append, no evidence-table insert) and MUST raise a campaign-typed error, never auto-correcting or silently proceeding. Equality between the supplied result and the recomputed/re-run ground truth MUST be exact (no tolerance), because the recompute is a deterministic, byte-identical operation per each domain's own determinism contract.

#### Scenario: A mismatch of any kind never partially mutates state
- GIVEN any of the three gates detects an aggregate mismatch between the supplied result and its recomputed ground truth
- WHEN the guard raises
- THEN no candidate-status change, no `transition_log` row, and no evidence-table row exist afterward, for that invocation

#### Scenario: Exact equality is used, never a tolerance
- GIVEN a recomputed ground-truth result and a supplied result that differ by any nonzero amount in any field
- WHEN the guard compares them
- THEN the comparison uses exact equality and treats the difference as a mismatch, never accepting it within an epsilon

### Requirement: WALK_FORWARD_PASSED Is Structurally Locked to Passing Evidence

Reaching `WALK_FORWARD_PASSED` MUST be structurally impossible without a corresponding `passed=1` `walk_forward_results` row — enforced by a migration-008 `BEFORE UPDATE` trigger on `candidates` (mirroring the migration-002 OOS lock and the migration-007 approved-package lock), NOT merely by `transition()`'s refusal and the gate's own insert-before-update ordering. Conversely, inserting a `walk_forward_results` row MUST be structurally impossible unless the candidate is in `OUT_OF_SAMPLE_PASSED` at insert time — enforced by a migration-008 `BEFORE INSERT` trigger on `walk_forward_results` (mirroring migration-003's `oos_results` INSERT-origin guard). Together the two triggers close both forge directions.

#### Scenario: Raw UPDATE to WALK_FORWARD_PASSED without evidence is refused
- GIVEN a candidate in `OUT_OF_SAMPLE_PASSED` with no `walk_forward_results` row
- WHEN a raw `UPDATE candidates SET state = 'WALK_FORWARD_PASSED'` is issued directly, bypassing the gate
- THEN the migration-008 trigger raises, the statement fails, and the candidate remains `OUT_OF_SAMPLE_PASSED`

#### Scenario: Raw INSERT of evidence for a candidate not in the prior state is refused
- GIVEN a candidate NOT in `OUT_OF_SAMPLE_PASSED`
- WHEN a raw `INSERT INTO walk_forward_results` references that candidate
- THEN the migration-008 INSERT trigger raises, the statement fails, and no row is written

#### Scenario: The legitimate gate path satisfies both triggers
- GIVEN a candidate in `OUT_OF_SAMPLE_PASSED` evaluated through the walk-forward gate
- WHEN the gate's transaction runs (evidence insert, then candidate UPDATE)
- THEN the INSERT trigger finds the candidate in the correct prior state, the UPDATE trigger finds the required passed evidence row, and the candidate reaches `WALK_FORWARD_PASSED`

### Requirement: WalkForwardConfig Validates Type Before Range

`WalkForwardConfig.__post_init__` MUST reject a field of the wrong TYPE before applying any range comparison, raising `WalkForwardError` at construction time.

`n_folds` MUST be a real `int`. `min_fold_days` and `min_trades_per_fold` MUST be whole numbers — a real `int`, or a `float` with no fractional part. `min_profitable_fold_fraction` and `max_fold_profit_share` MUST be non-`bool` numeric values. `bool` MUST be refused everywhere, because it is an `int` subclass whose `True == 1` satisfies every numeric comparison unnoticed.

The asymmetry is required, not incidental. `n_folds` reaches `range()`, so a `float` there was never workable. The other two are only ever COMPARED, so a `float` behaved identically to the equivalent `int` and may already be pinned verbatim in a write-once `campaign_robustness_configs` row; refusing it would leave no constructible config able to reproduce that pinned JSON, and the pin is deliberately non-amendable, so the campaign could never be driven again. Admitting a whole `float` weakens nothing: neither NaN nor an infinity is a whole number.

A range check alone is NOT sufficient, and the reason is specific: every comparison against NaN is `False`, so a `not (a <= x <= b)` form rejects a NaN while a bare `x < k` form accepts one. Requiring an `int` closes the whole class, because an `int` can never be NaN.

#### Scenario: a non-finite integer field is refused at construction

- GIVEN a `WalkForwardConfig` whose `min_fold_days` or `min_trades_per_fold` is NaN or infinite
- WHEN it is constructed
- THEN `WalkForwardError` is raised naming that field

#### Scenario: a float where an int is required is refused

- GIVEN a `WalkForwardConfig` whose `n_folds` is `5.0`
- WHEN it is constructed
- THEN `WalkForwardError` is raised, rather than an untyped `TypeError` surfacing later from `range()`

#### Scenario: a whole float is still accepted where it always worked

- GIVEN a `WalkForwardConfig` whose `min_fold_days` or `min_trades_per_fold` is `30.0`
- WHEN it is constructed
- THEN it is accepted, so a campaign whose write-once robustness config was pinned with that value can still be resumed

#### Scenario: a fractional float is refused

- GIVEN a `WalkForwardConfig` whose `min_fold_days` is `2.5`
- WHEN it is constructed
- THEN `WalkForwardError` is raised

#### Scenario: a bool is refused for every field

- GIVEN a `WalkForwardConfig` whose integer or fraction field is `True`
- WHEN it is constructed
- THEN `WalkForwardError` is raised

#### Scenario: healthy boundary values are still accepted

- GIVEN `n_folds` at 2 or at its maximum, `min_fold_days=1`, `min_trades_per_fold=1`, `max_fold_profit_share=1.0`, or the integer `min_profitable_fold_fraction=1` meaning "every fold must be profitable"
- WHEN the config is constructed
- THEN it is accepted

### Requirement: An Invalid Config Cannot Reach Fold Generation

An invalid `WalkForwardConfig` MUST NOT be constructible, so no invalid config can reach `generate_fold_windows()` or `run_walk_forward()`.

#### Scenario: a NaN minimum fold length cannot produce inverted windows

- GIVEN a `min_fold_days` of NaN
- WHEN a config is constructed with it
- THEN construction fails
- AND `generate_fold_windows()` is therefore never reached with it, so it cannot emit windows whose `from_date` is after their `to_date`

#### Scenario: a NaN per-fold trade floor cannot vacate the evidence requirement

- GIVEN a `min_trades_per_fold` of NaN
- WHEN a config is constructed with it
- THEN construction fails, so the per-fold evidence floor can never silently accept every fold

### Requirement: Recommended Walk-Forward Policies

`GET /walk-forward-policy` MUST recommend `classic-wf-policy-v1` using only timeframe and in-sample geometry, never candidate results. The targets are 6 folds for M1/M5/M15, 5 for M30/H1, and 3 for H2 and above, reduced to fit at least two 230-day folds; shorter geometry is refused. The recommendation uses 10 trades per fold, 0.66 profitable fraction and maximum share 0.65/0.60/0.50/0.45/0.40 for 2/3/4/5/6 folds. Explicit valid configurations remain accepted.

#### Scenario: History constrains a recommendation
- GIVEN a timeframe target exceeding available 230-day folds
- WHEN the policy is resolved
- THEN it recommends the number that fits, or refuses fewer than two

### Requirement: Opt-in Funnel True Walk-Forward

A new campaign MAY pin `true_walk_forward.funnel_stage=true` only for M15, M30 or H1 and geometry contained in in-sample. False is the default and MUST be omitted from canonical JSON, preserving historical pins. The recommendation for sufficient history is ANCHORED, 545 training days, four 182-day validation windows stepped by 182 days, 10 trades per forward window, 0.75 profitable fraction and 0.50 maximum profit share.

The opted-in stage MUST execute on the frozen shortlist in Model4 after winner revalidation and before final OOS. FAIL rejects with `true_walk_forward:rejected:...`; INCONCLUSIVE is a terminal technical stop without OOS spending. Approval MUST bind authenticated true walk-forward evidence. An unattended mission MUST have `true_walk_forward_model4_dispatches` covering `n_windows * (shortlist size + 1)`; unavailable budget pauses with `true-walk-forward-budget-unavailable` before OOS. Migrations 102–103 preserve the durable budget authority.

#### Scenario: Opted-in stage fails
- GIVEN a funnel candidate with a frozen shortlist and true walk-forward enabled
- WHEN authenticated true walk-forward fails
- THEN the candidate is rejected without spending OOS

### Requirement: True Rolling or Anchored Walk-Forward Optimization

The production driver MUST persist and freeze a campaign-pinned rolling or anchored plan before trials. Every fold MUST use the exact frozen professional shortlist as its complete training search space, execute all training selection attempts and its next validation entirely in Model 4, charge every training dispatch/retry/failure as search cost, and report validation executions separately. Selection MUST use training only and freeze before validation. Every attempt MUST bind staged-plan/shortlist roots, plan/fold, authority, profiles, parameters, scoped tick identity, period, and window. Approval MUST stitch only authenticated forward validation. Resume MUST reuse committed points, refuse ambiguous claims without authenticated recovery, and MUST NOT repeat validation.

(Previously: true WFO could regenerate the broad grid and did not bind a staged shortlist or fidelity-specific cost categories.)

#### Scenario: Anchored forward chain
- GIVEN an anchored configuration with sufficient windows
- WHEN walk-forward optimization runs
- THEN each training window evaluates the frozen shortlist in Model 4, selection freezes, and only its next validation contributes to forward metrics

#### Scenario: Future-informed selection
- GIVEN a fold attempts to select parameters using validation or later evidence
- WHEN the plan is validated
- THEN execution fails closed before that fold runs

#### Scenario: Crash after selection freeze
- GIVEN training trials and frozen selection committed before a crash
- WHEN that fold resumes
- THEN the same selection is reused and only unfinished forward validation may run

#### Scenario: Trial history is incomplete
- GIVEN any dispatched fold trial lacks a durable outcome or search-cost charge
- WHEN professional walk-forward evidence is evaluated
- THEN it is `INCONCLUSIVE` and cannot satisfy approval

#### Scenario: Fold expands beyond the shortlist
- GIVEN a fold proposes a parameter set absent from the frozen shortlist
- WHEN its training plan is verified
- THEN execution is refused before dispatch

#### Scenario: Fold evidence is echoed or foreign
- GIVEN a trial or validation relies on request/profile/snapshot echo or mismatched binding
- WHEN the fold is verified
- THEN it is `INCONCLUSIVE` and no OOS look is spent

#### Scenario: Crash leaves a claimed validation
- GIVEN validation is claimed but uncommitted after a crash
- WHEN the pipeline resumes
- THEN redispatch is refused until explicit ownership-safe recovery

### Requirement: Legacy Stability Evidence Is Explicit

Existing disjoint in-sample fold evidence MUST be labelled `temporal_stability` and MUST NOT satisfy true walk-forward approval or be merged into stitched forward metrics.

(Previously: legacy evidence was excluded from approval without explicitly prohibiting metric merging.)

#### Scenario: Legacy passing row
- GIVEN a candidate has only legacy disjoint-fold evidence
- WHEN professional approval is evaluated
- THEN true walk-forward is unavailable and approval is blocked
