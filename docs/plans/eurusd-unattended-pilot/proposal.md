# Proposed EURUSD H1 RSI(2) unattended pilot

**Status: BLOCKED / planning only.** `runtime_authorized=false`. This package is planned against published commit `354c67c65796a35cd79f8e7801b647ef56feee3c`; it authorizes no database, MT5, Doctor/capture, service, campaign, authoring, backtest, OOS, install, commit, or push.

## Objective and fixed cohort

Validate one bounded EURUSD research candidate's unattended operational path: frozen identity, durable admission, persisted evidence, bounded observation, and a truthful handoff. It is not a profitability, significance, deployment, branch-coverage, or permission-to-search-again claim.

| Item | Proposal |
|---|---|
| Logical strategy | `eurusd-h1-rsi2-mean-reversion`, version `1` |
| Public IDs | Unresolved until actual creation date; template `YYYYMMDD-eurusd-h1-rsi2-meanrev-001` |
| Cohort | One candidate slot, concurrency 1 |
| Replacement | At most one native same-candidate failed-drive replacement; never a new candidate or changed inputs |
| OOS | One final consumption; no replay |
| Mode | `desatendido`, `screening_opt_in=false`, divergence `STOP` |

## Exact strategy identity

EURUSD H1; long-only; at most one own position. Evaluate only on the first tick of a new H1 bar from completed shift `1`.

| Indicator | Formula / authority |
|---|---|
| SMA(200) | `SMA200[1] = (1/200) * Σ Close[1..200]`; `iMA(..., 200, ..., MODE_SMA, PRICE_CLOSE)` is executable authority. |
| ATR(14) | `TR_t = max(H_t-L_t, |H_t-C_{t-1}|, |L_t-C_{t-1}|)`; ATR14 is MT5's Wilder-style smoothed TR via `iATR(...,14)`. |
| RSI(2) | From positive/negative close changes with MT5 Wilder-style smoothed average gain/loss: `RSI = 100 - 100/(1 + avg_gain/avg_loss)`; `iRSI(...,2,PRICE_CLOSE)` governs zero-loss, initialization, and rounding edges. |

Exit evaluation precedes entry. If an own position remains, close on the first tick when `RSI2[1] > exit_threshold` or 24 holding H1 bars have completed since entry. The entry bar is holding bar 1, so close at the opening immediately after bar 24. Check trade return values and recount ownership.

Enter only if flat at bar start, with `Close[1] > SMA200[1]` and `RSI2[1] < entry_threshold`: submit a market buy, requested stop `Ask - 2*ATR14[1]`, and no TP. Do not re-enter on a bar where an own position existed at bar start. The submitted stop is never modified or widened. A server stop may close intra-bar; gaps/slippage can exceed intended risk. Existing telemetry cannot fully prove next-bar ordering, rule attribution, the holding ceiling, or never-widened behavior.

## Parameters, examples, and sizing

Base RSI entry/exit is `10/60`; optimization is entry `5,10,15` × exit `50,60,70`, exactly 9 configurations. SMA 200, RSI 2, ATR 14, stop multiplier 2.0, and holding 24 stay fixed; bounds enforce `entry < exit`.

Acceptance examples use `schema_version=2` and planned telemetry keys. They are templates, not observed evidence: actual `bar_time`, readings, and tolerances are filled only after an authorized evidence run.

| Template | Planned conditions | Expected |
|---|---|---|
| Eligible entry | `close > sma200`, `rsi2 < entry_threshold`; scales: `close`,`sma200`=`price`, `rsi2`=`percent_0_100` | `long`, `expected_exit=false` |
| Blocked entry | `close <= sma200` or `rsi2 >= entry_threshold`; same scales | `none`, `expected_exit=false` |
| RSI exit | own position and `rsi2 > exit_threshold`; RSI scale `percent_0_100` | `none`, `expected_exit=true` |
| Timed exit | own position and `holding_bars_completed >= 24` | `none`, `expected_exit=true` |

Before registration/mint, every template must resolve to real bars or be explicitly non-verification prose. The code-level floor is that at least one structured example matches at least two distinct observed bars; no numeric reading or bar is claimed now.

Requested 0.25% initial-equity sizing is unsupported as dynamic percent. The smallest supported adjustment captures/freeze initial equity `E` and account currency, then uses `PositionSizing(mode=fixed_cash_risk, risk_per_trade=0.0025*E)` with broker-derived min/max lot. This is fixed cash risk, not dynamic percent; kernel normalization/broker metadata apply, and gaps/slippage may exceed intended risk. Block until all inputs are evidenced.

## Unattended creation decisions and execution identity

Before creation, fix OOS spend, profile/config, `oos_promotion_policy=professional`, robustness configuration, limits, one-replacement policy, and prior-attempt rerun disposition. The predeclared profile contains `funnel-v1`; creation omits `execution_fidelity`, resolves canonical `funnel-v1`, and atomically persists that pin in the creation transaction. The first authorized drive verifies the already-persisted pin before tester dispatch; it does not create or persist the pin. Explicit `null`, malformed input, or a conflicting profile is refused. A historical absent pin stops before tester dispatch and is never repinned. Any unresolved decision forbids creation; divergence stops the pilot.

| Execution identity | Proposed value / status |
|---|---|
| Broker symbol | EURUSD; fresh attestation required |
| Terminal/build/server | Research-01 / 6182 / Darwinex-Demo; reference only |
| Profile | `null`; future path must be directly under `config/` and SHA-256 frozen |
| Dataset | `real-ticks-only`; frozen terminal/build/symbol coverage and tick identity required |
| Costs | Commission, spread, slippage, deposit/currency, and broker settings are unresolved and must freeze |

`docs/DATA-COVERAGE.md` is reference-only: EURUSD / Darwinex-Demo / Research-01 / build 6182, coverage 2018-01-01 through 2026-09-08 and viable start 2020-02-06T00:00:00Z. Fresh broker/terminal/build coverage, dataset identity, prior exposure, and warm-up evidence govern. Attempt memory is read-only coverage/family memory and cannot prove complete OOS exposure.

## Windows and profile mapping

| Half-open operator window | Stored/tester inclusive dates | Status |
|---|---|---|
| Development `[2020-03-01, 2025-03-01)` | `2020-03-01..2025-02-28` | Proposed |
| Validation `[2024-03-01, 2025-03-01)` | `2024-03-01..2025-02-28` | Proposed mapping, requiring freeze |
| Final OOS `[2025-03-01, 2026-03-01)` | `2025-03-01..2026-02-28` | Proposed, one consumption |

At least 201 completed H1 bars precede every scored evaluation start; warm-up trades do not count. Dates can be invalidated by coverage, exposure, or warm-up evidence.

No profile file may be created. A future `PipelineConfig` must contain the RSI-only axes, optimization 9 (`<=25`), sensitivity exactly 5 (`<=9`), classic WFO `n_folds=5`, Monte Carlo 1000, professional model 4, and the predeclared `funnel-v1` profile. Sensitivity is additive: base `10/60` plus entry ±5 and exit ±10, `n_steps=1`, bounded `5..15` / `50..70`: exactly 5 runs. True-WFO remains required for profile/coverage compatibility, but funnel-v1 does not dispatch legacy Model4 true-WFO; geometry is unresolved.

## Workload, clocks, and exclusions

- Pre-candidate: 1 smoke + 1 semantic + 1 authoritative semantic mint rerun = 3 Model1 tester runs. Compilation/static checks are not tester runs; extras need separate authorization.
- Candidate unique Model1: orchestrator smoke 1 + full in-sample 1 + optimization 9 + sensitivity 5 + classic WFO 5 = **21**. Combined planned unique Model1 = **24**.
- Monte Carlo is exactly 1000 persisted-deal simulations, zero MT5 dispatch. Model4 is up to two ordered revalidations plus final OOS = `<=3`; second only after first fails, OOS only after a revalidation and all gates pass.
- `RetryPolicy.max_attempts=2` means total attempts per step. Durable committed evidence is reused. No exact retry-expanded total is asserted; runtime authorization must enumerate actual per-stage dispatch ceilings.

| Clock / limit | Semantics |
|---|---|
| Campaign hard limit | 86,400s from persisted creation |
| Observation horizon | 86,400s from initial durable-job admission |
| Escalation | 43,200s from initial admission; not cancellation authority |
| Inactivity | Proposed 1,800s only for `MT5_EXECUTION` / `INDEPENDENT_TICK_EVIDENCE`; `sample_seconds=null` |

Expected duration is unknown; 24 hours is not an estimate. Future database/workspace must be isolated and empty; freeze commit, registry/profile/config/data/cost digests, output roots, and machine/port/terminal ownership. Exclude live orders, demo installation/enabling, deployment, gate relaxation, retry-until-PASS, OOS replay, and strategy/parameter/data/window changes after final-OOS inspection.

## Minimum next authorization

Only (1) supported read-only `check_prior_attempts` / attempt-memory query against existing `research.db` after a rough fingerprint, and (2) read-only OS/resource/artifact inventory. The latter may inspect processes, ports, capacity/ownership, and artifacts but may not write or start/stop MT5/services. Doctor/capture starts MT5 and writes state; no verified versioned standalone coverage-regeneration command exists, so any fresh capture needs later separate explicit authorization. All runtime grants remain false.
