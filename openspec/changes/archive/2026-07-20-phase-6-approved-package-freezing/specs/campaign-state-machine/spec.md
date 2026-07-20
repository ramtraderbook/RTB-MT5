# Delta for Campaign State Machine

## MODIFIED Requirements

### Requirement: Only Table-Defined Transitions Succeed

A single transition table is the sole source of truth for legality for every edge except the two write-once-locked edges below. Any transition (candidate or campaign) absent from the table, or attempted from a terminal state, MUST be rejected with an explicit error and MUST NOT mutate state. Two targets are refused by `machine.transition()` unconditionally, before any table lookup: `OUT_OF_SAMPLE_PASSED` (writable only via `record_oos_result()`) and `APPROVED_FOR_DEMO` (writable only via the approved-package freeze gate, `approved-package-freezing`). A `target_state` of either MUST raise a typed error and MUST NOT mutate state, regardless of what the transition table would otherwise permit.
(Previously: only `OUT_OF_SAMPLE_PASSED` was refused unconditionally; `APPROVED_FOR_DEMO` was table-permitted and reachable via a bare `transition()` call with zero freeze evidence.)

#### Scenario: Legal transition succeeds
- GIVEN a candidate in `COMPILED`
- WHEN its smoke test executes and passes
- THEN it moves to `SMOKE_TEST_PASSED`

#### Scenario: Illegal skip transition rejected
- GIVEN a candidate in `GENERATED`
- WHEN a direct transition to `BACKTESTED` is requested (skipping COMPILED/SMOKE_TEST_PASSED)
- THEN the request is rejected with an explicit error and the candidate remains `GENERATED`

#### Scenario: Transition from a terminal state rejected
- GIVEN a candidate in `APPROVED_FOR_DEMO`
- WHEN any further transition is requested
- THEN it is rejected and the state is unchanged

#### Scenario: APPROVED_FOR_DEMO refused via bare transition()
- GIVEN a candidate in `MONTE_CARLO_PASSED`
- WHEN `machine.transition()` is called directly with `target_state=APPROVED_FOR_DEMO`, bypassing the freeze gate
- THEN it raises a typed error before any table lookup, no state or `transition_log` row is written, and the candidate remains `MONTE_CARLO_PASSED`

### Requirement: Monte Carlo, Walk-Forward, and Sensitivity Gates Apply Configurable Pass Criteria

`WALK_FORWARD_PASSED` continues to require a computed fold-results object (produced by `walk-forward-robustness`) and a configurable per-campaign pass criterion, `(fold_results) -> passed`, with a documented default; a criterion failure routes through the existing post-OOS rejection rule (candidate `CANDIDATE_REJECTED` + campaign `CAMPAIGN_REJECTED`). `SENSITIVITY_PASSED` now also requires a computed grid-results object (produced by `parameter-sensitivity-robustness`: per-point backtest metrics over a deterministic OAT perturbation grid built from a config-declared perturbation spec around the candidate's optimum) and its own configurable per-campaign pass criterion, `(grid_results) -> passed`, with a documented default targeting the isolated-peak (overfit) failure mode; a criterion failure routes through the same existing post-OOS rejection rule. `MONTE_CARLO_PASSED` continues to require a `MonteCarloResult` (produced by `monte-carlo-robustness`) and its own configurable per-campaign pass criterion; DEFAULT: real observed max-drawdown ≤ the `MonteCarloResult` p90 drawdown envelope (optionally also a risk-of-ruin ceiling). All three robustness engines only compute their respective result objects; each capability's own gate adapter applies the criterion and drives its edge directly — `OUT_OF_SAMPLE_PASSED -> {WALK_FORWARD_PASSED, CANDIDATE_REJECTED}` for walk-forward, `WALK_FORWARD_PASSED -> {SENSITIVITY_PASSED, CANDIDATE_REJECTED}` for sensitivity, `SENSITIVITY_PASSED -> {MONTE_CARLO_PASSED, CANDIDATE_REJECTED}` for Monte Carlo — without introducing any new state or transition edge. The terminal `MONTE_CARLO_PASSED -> APPROVED_FOR_DEMO` edge — the last occupiable-only edge in the state machine — now also has a required gate: the approved-package freeze gate (`approved-package-freezing`), which is evidence-completeness-gated (all four upstream evidence rows present and `passed=1`) rather than statistically-criterion-gated, and is the sole path onto `APPROVED_FOR_DEMO`; a missing-evidence failure raises a typed error and leaves the candidate at `MONTE_CARLO_PASSED` — unlike the three statistical gates above, it does NOT reject the campaign.
(Previously: Monte Carlo and walk-forward had evaluators; `SENSITIVITY_PASSED` remained occupiable-only with no evaluation logic.)
(Previously: the `MONTE_CARLO_PASSED -> APPROVED_FOR_DEMO` edge was a bare, unevaluated state flip — reachable via `transition()` with zero freeze evidence.)

#### Scenario: Walk-forward gate passes under the default criterion
- GIVEN a candidate in `OUT_OF_SAMPLE_PASSED` with computed fold results and no campaign-specific criterion override
- WHEN the `WALK_FORWARD_PASSED` transition is evaluated
- THEN the gate applies the documented default stability criterion, and the candidate moves to `WALK_FORWARD_PASSED` only if the fold results pass it

#### Scenario: Walk-forward gate fails and rejects the campaign
- GIVEN a candidate in `OUT_OF_SAMPLE_PASSED` whose fold results fail the configured stability criterion
- WHEN the `WALK_FORWARD_PASSED` transition is evaluated
- THEN the candidate moves to `CANDIDATE_REJECTED` and the campaign moves to `CAMPAIGN_REJECTED`, consistent with the existing post-OOS rejection rule

#### Scenario: Walk-forward criterion is deterministic and campaign-configurable
- GIVEN two campaigns with different configured pass criteria evaluating equivalent fold results
- WHEN each gate evaluates its own candidate
- THEN each applies only its own campaign's configured criterion, and repeated evaluation of the same fold results yields the same pass/fail outcome

#### Scenario: Sensitivity gate passes under the default criterion
- GIVEN a candidate in `WALK_FORWARD_PASSED` with computed grid results and no campaign-specific criterion override
- WHEN the `SENSITIVITY_PASSED` transition is evaluated
- THEN the gate applies the documented default isolated-peak-targeting stability criterion, and the candidate moves to `SENSITIVITY_PASSED` only if the grid results pass it

#### Scenario: Sensitivity gate fails and rejects the campaign
- GIVEN a candidate in `WALK_FORWARD_PASSED` whose grid results fail the configured stability criterion (isolated-peak overfit detected)
- WHEN the `SENSITIVITY_PASSED` transition is evaluated
- THEN the candidate moves to `CANDIDATE_REJECTED` and the campaign moves to `CAMPAIGN_REJECTED`, consistent with the existing post-OOS rejection rule

#### Scenario: Sensitivity criterion is deterministic and campaign-configurable
- GIVEN two campaigns with different configured pass criteria evaluating equivalent grid results
- WHEN each gate evaluates its own candidate
- THEN each applies only its own campaign's configured criterion, and repeated evaluation of the same grid results yields the same pass/fail outcome

#### Scenario: Monte Carlo gate passes under the default criterion (unchanged)
- GIVEN a candidate in `SENSITIVITY_PASSED` with a computed `MonteCarloResult` and no campaign-specific criterion override
- WHEN the `MONTE_CARLO_PASSED` transition is evaluated
- THEN the gate compares the candidate's real observed max-drawdown to the `MonteCarloResult` p90 drawdown, and the candidate moves to `MONTE_CARLO_PASSED` only if real max-DD is less than or equal to p90 DD

#### Scenario: Monte Carlo gate fails and rejects the campaign (unchanged)
- GIVEN a candidate in `SENSITIVITY_PASSED` whose real max-drawdown exceeds the `MonteCarloResult` p90 drawdown envelope, or whose risk of ruin exceeds a configured ceiling
- WHEN the `MONTE_CARLO_PASSED` transition is evaluated
- THEN the candidate moves to `CANDIDATE_REJECTED` and the campaign moves to `CAMPAIGN_REJECTED`, consistent with the existing post-OOS rejection rule

#### Scenario: APPROVED_FOR_DEMO gate requires evidence completeness, not a statistical criterion
- GIVEN a candidate in `MONTE_CARLO_PASSED` with all four gate-evidence rows present and `passed=1`
- WHEN the freeze gate evaluates the `APPROVED_FOR_DEMO` transition
- THEN it advances the candidate to `APPROVED_FOR_DEMO` and writes the approved package, without applying any numeric drawdown/stability criterion

#### Scenario: Missing freeze evidence fails closed without rejecting the campaign
- GIVEN a candidate in `MONTE_CARLO_PASSED` missing one of the four required evidence rows
- WHEN the freeze gate evaluates the `APPROVED_FOR_DEMO` transition
- THEN it raises a typed error, the candidate remains `MONTE_CARLO_PASSED`, the campaign is NOT rejected, and no `approved_packages` row is written

#### Scenario: OOS-lock and state-binding semantics preserved (updated)
- GIVEN OOS write-once lock/state-binding invariants, WHEN the walk-forward, sensitivity, Monte Carlo, or approved-package freeze gate is evaluated for a candidate, THEN no new states/edges are introduced, none of the four gates writes/re-writes an oos_results row, OOS-lock/state-binding enforcement is unaffected
