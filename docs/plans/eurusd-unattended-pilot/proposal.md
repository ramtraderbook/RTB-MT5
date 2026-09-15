# Proposed EURUSD unattended pilot

**Status: PROPOSED — planning only.** Coordinator approval is required before any runtime authorization. This document authorizes no database creation, coverage capture, terminal access, service, campaign creation, authoring, dispatch, OOS consumption, reporting, demo installation, or trading.

## Objective and fixed cohort

Validate one bounded EURUSD research candidate's unattended operational path: frozen identity, durable admission, persisted evidence, bounded observation, and truthful final handoff. It is not branch coverage, a profitability claim, or deployment.

| Item | Proposal |
|---|---|
| Cohort | **One** non-replaceable candidate slot, `pilot-slot-001` |
| Public IDs | `null` until creation date and strategy name are frozen; required shape: `YYYYMMDD-eurusd-h1-<idea>-001` |
| Strategy / version | Proposed RSI(2) H1 mean-reversion with trend filter and deterministic exit / `null` final version |
| Replacement | At most one **PILOT POLICY** native failed-drive replacement job; never a new candidate or changed inputs. |
| Non-claim | No coverage claim for screening, recovery, terminal-failure, or market-regime branches. |

## Genuinely unattended (`desatendido`) proposal

The pilot proposes `desatendido`, not an attended pause/resume workflow:

- `screening_opt_in=false`; no screening checkpoint or midpoint `continue`/`reject` decision.
- OOS-spend authorization is a required decision **fixed at campaign creation**. Current admission still requires the explicit `oos_spend_confirmed: true` boolean on the single authorized drive; the manifest does not bypass that code-level input.
- Every applicable creation-time decision is fixed before campaign creation: OOS spend; the predeclared pipeline profile's `funnel-v1` fidelity; profile/config selection; OOS-promotion policy; robustness configuration; limits; recovery cap; and unattended prior-attempt rerun disposition. Omitting `execution_fidelity` at creation resolves and atomically pins canonical `funnel-v1`; explicit `null`, malformed input, or profile conflict is refused.
- The manifest records **proposed** decisions, never granted authority. It remains `PROPOSED`; runtime is forbidden until coordinator approval and the separately authorized creation/runtime steps occur.
- Divergence is not preauthorizable: if an incident occurs, the pilot **stops**. No incident-time human continuation and no new drive are permitted.
- If any required unattended decision is unresolved, campaign creation is forbidden.

## Proposed execution identity

| Field | Proposed value | Status |
|---|---|---|
| Broker symbol | `EURUSD` | Fresh attestation required. |
| Terminal / build | `Research-01` / `6182` | Reference only; exact ID, executable, data directory, and build require fresh capture. |
| Broker / server | `Darwinex-Demo` | Reference only; fresh capture required. |
| Pipeline profile | `null` | No currently verified EURUSD profile was found. Future JSON path must have immediate parent literally `config`; path and digest are unresolved. |
| Models | Model 1 exploration/robustness; Model 4 decisive revalidation/final OOS | Subject to valid frozen profile and evidence. |
| Costs | `null` | Commission, spread, slippage, deposit/currency, and broker settings must be captured and frozen. |
| Dataset | `real-ticks-only`; frozen terminal/build/symbol coverage and tick identity | Required before runtime. |

## Coverage and exposure gates

`docs/DATA-COVERAGE.md` supplies reference evidence only: EURUSD / Darwinex-Demo / Research-01 / build 6182, 2018-01-01 through 2026-09-08, viable start 2020-02-06T00:00:00Z. The future `--capture-professional` command is one coupled command with two effects: professional capture, then campaign creation. It is not transactional and has no rollback claim. Both `professional_capture_authorized` and `campaign_creation_authorized` must be explicitly authorized before invocation; there is no safe capture-only invocation. It must attest the exact terminal/build, missing ranges, costs, and requested windows. It governs on any discrepancy.

Before authoring/runtime, a separately authorized read-only prior-attempt query must record EURUSD structural matches, `measured_count`, previous windows, and EURUSD OOS exposure. Never infer EURUSD untouched OOS from another asset or an empty isolated database. Reserve untouched historical OOS before exploration. All train/validation/walk-forward/OOS windows must be valid under current validators, covered, non-leaking where required, and wholly in the past at execution.

## Pilot policy limits and clocks

These are conservative **PILOT POLICY** caps, not API limits or measured duration estimates.

| Item | Proposal | Clock / mechanism |
|---|---:|---|
| Campaign-age deadline | 24 hours | Starts at persisted campaign creation time; current durable admission derives its deadline from `max_campaign_runtime_seconds=86400`. |
| Pilot observation horizon | 24 hours | Starts at durable initial-job admission. It is independent of campaign age and cannot extend the campaign deadline. |
| Job elapsed | Observed only | Starts at durable job creation/start; telemetry only. |
| 12-hour threshold | Escalate / stop further admission | Starts at durable initial-job admission, like the pilot observation horizon; it remains an escalation threshold, not cancellation authority. |
| Native watchdog policy | `mt5_stall_seconds=1800`; `tick_stall_seconds=1800`; `sample_seconds=null` | Limited to persisted `MT5_EXECUTION` / `INDEPENDENT_TICK_EVIDENCE` progress. `sample_seconds` is unresolved pending future policy freeze, so no watchdog configuration is assumed. |
| Concurrent active drives / initial drive jobs | 1 / 1 | One candidate and one active terminal ownership. |
| Total durable drive jobs | 2 maximum | One initial job plus at most one supported native replacement; no ordinary false/true OOS two-job sequence. |
| Identity allocation attempts | 3 | `--max-attempts`; magic-number allocation only. |
| Driver execution attempts | 2 | Current retry-policy default; distinct from recovery. |
| OOS consumptions | 1 | Single preauthorized OOS look; never replayed. |

Before any authorized drive, verify the campaign's atomically persisted `funnel-v1` execution-fidelity pin. A historical absent pin stops before tester dispatch; it is neither repinned nor interpreted as legacy Model4 work. Current code can represent a contiguous recovery chain. This pilot nevertheless caps recovery at one replacement as **PILOT POLICY**; it is not an API-imposed chain limit.

## Boundaries and exclusions

- Future database/workspace must be isolated and **EMPTY** before campaign creation; a worktree alone is insufficient.
- Database initialization is a separately authorized future action. Serving uses an existing database and must not create one.
- Freeze commit, registry/profile/config/data/cost digests, identities, output roots, machine/port/terminal ownership before dispatch.
- No live orders, demo installation/enabling, deployment, retry-until-PASS, OOS replay, gate relaxation, or strategy/parameter change after final-OOS inspection.
