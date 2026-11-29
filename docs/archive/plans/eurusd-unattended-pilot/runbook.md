# EURUSD H1 RSI(2) unattended pilot runbook

> **Status: BLOCKED / planning only.** `runtime_authorized=false`. Every command is a future shape and **NOT AUTHORIZED**. Do not use runtime, DB, MT5, Doctor, services, campaigns, authoring, backtests, OOS, commits, or other paths.

## Unattended precondition

The fixed logical strategy is `eurusd-h1-rsi2-mean-reversion` version 1. Public IDs remain templates `YYYYMMDD-eurusd-h1-rsi2-meanrev-001` until the actual creation date.

Before creation, coordinator approval must turn all applicable proposed decisions into a fixed record: `desatendido`, `screening_opt_in=false`, OOS spend, profile/config, `oos_promotion_policy=professional`, robustness configuration, limits, prior-attempt rerun disposition, and the one-replacement policy. Divergence is STOP.

The predeclared profile contains `funnel-v1`; creation omits `execution_fidelity`, resolves canonical `funnel-v1`, and atomically persists that pin in the creation transaction. The first authorized drive verifies the already-persisted pin before tester dispatch; it does not create or persist the pin. Explicit null, malformed input, or profile conflict refuses. Any unresolved decision forbids creation. This does not make any command authorized.

## Future sequence

| Step | Future gate | Stop / escalation |
|---|---|---|
| 1. Freeze | Coordinator-approved identities, strategy, profile/config/data/cost digests, creation decisions, and output roots. | Unresolved decision, consent, identity, budget, or digest. |
| 2. Read-only historical guard | Supported `check_prior_attempts` / attempt-memory query after rough fingerprint; record family coverage. | It cannot prove complete OOS exposure; retain that blocker. |
| 3. Isolate | Separately authorized proof of empty DB/workspace and exclusive machine, port, terminal, reports, and diagnostics resources. | Existing data, shared resource, or ownership ambiguity. |
| 4. Capture + create | Future coupled Doctor capture then campaign creation; both explicit authorizations required and it is nontransactional. | Missing grants, stale coverage, or profile/config/data drift. |
| 5. Author and mint | Real bars satisfy structured templates and code-level distinct-bar floor. | Readiness/admission blocker or divergence. |
| 6. Admit one drive | Durable API request with `oos_spend_confirmed:true`; verify the creation-persisted `funnel-v1` pin before tester dispatch. | Absent historical pin, attached/ambiguous terminal, deadline, or budget exhaustion. |
| 7. Observe and close | Read persisted projections and preserve evidence. | Stop admission/escalate; never invent cancellation. |

## Preflight checklist

- [ ] Strategy is EURUSD H1 long-only, one own position, first tick of new H1 bar using shift 1; exit precedes entry.
- [ ] `SMA200[1]` is the arithmetic mean of 200 closes. `TR_t=max(H_t-L_t, |H_t-C_{t-1}|, |L_t-C_{t-1}|)`; ATR14 and RSI2 use MT5 Wilder-style smoothing, with iATR/iRSI authoritative for edge behavior. RSI is `100-100/(1+avg_gain/avg_loss)`.
- [ ] Entry/exit grid is 5/10/15 × 50/60/70, fixed 10/60 base, and `entry < exit`; fixed SMA 200/RSI 2/ATR 14/2×ATR stop/24 bars.
- [ ] Acceptance templates use schema version 2 and planned telemetry keys; observed readings, bar times, and tolerances are not invented. At least one structured example must match two distinct observed bars before mint.
- [ ] Sizing evidence freezes `E`, currency, min/max lots, and `fixed_cash_risk=0.0025*E`; it is not dynamic-percent sizing.
- [ ] Profile is directly under `config/`, SHA-256 is frozen, predeclares `funnel-v1`, and maps exact optimization 9, sensitivity 5, WFO 5, Monte Carlo 1000, model 4, and `professional` promotion. True-WFO geometry remains unresolved.
- [ ] Proposed all-past windows have coverage and 201 completed H1 warm-up bars: development 2020-03-01..2025-02-28, validation 2024-03-01..2025-02-28, OOS 2025-03-01..2026-02-28.
- [ ] Fresh capture—not reference coverage alone—attests EURUSD/server/terminal/build, real ticks, costs, dataset/tick identity, and windows.
- [ ] DB/workspace/reports/diagnostics, terminal, API port, and machine are empty/exclusive. Do not signal PIDs.
- [ ] Historical exposure assurance remains separate from attempt memory. A historical absent fidelity pin stops before tester dispatch; never repin it or call it legacy Model4 work.

## Future command shapes — NOT AUTHORIZED

```powershell
# NOT AUTHORIZED — separate database creation/migration; exits and never serves.
./.venv/Scripts/python.exe -m rtb.api --db <ISOLATED_EMPTY_DATABASE_PATH> --init-db
```

```powershell
# NOT AUTHORIZED — coupled profile capture then campaign creation; nontransactional.
./.venv/Scripts/python.exe -m rtb.doctor `
  --registry config/terminals.yaml `
  --database <ISOLATED_EMPTY_DATABASE_PATH> `
  --pipeline config/<FROZEN_PROFILE>.json `
  --capture <MEASURED_PROFILE_DECLARATION.json> `
  --capture-professional <CAMPAIGN_DECLARATION.json> `
  --terminal-id research_01 --json
```

```powershell
# NOT AUTHORIZED — serve only an existing database.
./.venv/Scripts/python.exe -m rtb.api --db <FROZEN_EXISTING_DATABASE_PATH> --registry config/terminals.yaml --port 8010
```

There is deliberately no bare `python -m rtb.mcp` command: it is invalid without terminal, DB, registry, and resolved research campaign/evidence binding.

The durable future-only drive request is:

```json
{"terminal_id":"research_01","profile":"config/<FROZEN_PROFILE>.json","oos_spend_confirmed":true,"workspace_root":null,"idempotency_key":"<FROZEN_1_TO_200_CHARACTER_KEY>"}
```

Direct orchestrator is not the pilot route; retained only as a future shape:

```powershell
# NOT AUTHORIZED — not durable pilot admission.
./.venv/Scripts/python.exe -m rtb.orchestrator --candidate-id <CANDIDATE_ID> --db <DATABASE_PATH> --registry config/terminals.yaml --terminal-id research_01 --config config/<FROZEN_PROFILE>.json --symbol EURUSD --period H1 --tick-pin-terminal-dir <FROZEN_TERMINAL_DIRECTORY> --oos-spend-confirmed true --max-attempts 3
```

`--max-attempts=3` is identity allocation only. `RetryPolicy.max_attempts=2` means total step attempts. Do not claim an exact retry-expanded dispatch total.

## Observation and clocks

| Observation | Meaning | Permitted response |
|---|---|---|
| Campaign age | Persisted creation + 86,400s hard limit. | No further admission; await lifecycle/reconciliation and escalate. |
| Pilot observation / escalation | Both begin at initial durable-job admission: 86,400s horizon / 43,200s escalation. | Stop admission, preserve evidence, escalate; neither cancels. |
| Job elapsed | Job creation/start; telemetry only. | Record only; it resets no clock. |
| Progress stall | Only `MT5_EXECUTION` / `INDEPENDENT_TICK_EVIDENCE`, proposed 1,800s, with frozen `sample_seconds` (currently null). | Native watchdog/owner lifecycle only where available. |
| Other stale/no-progress, drift, ambiguity, unknown phase/failure | Outside watchdog authority. | Stop admission/escalate; no new job, cancellation, or PID signal. |

Record stage, job/candidate IDs, heartbeat, job elapsed, latest persisted progress sequence/value/time, separate identity/execution/recovery counts, remaining budget, and blocking reason.

## Workload and recovery boundary

Pre-candidate Model1 work is 3 runs. Candidate unique Model1 work is 21 (smoke 1, in-sample 1, optimization 9, sensitivity 5, WFO 5), combined 24; Monte Carlo is 1000 persisted-deal simulations with zero MT5 dispatch; Model4 is at most 3 (two ordered revalidations plus final OOS). The second revalidation follows only a first failure; final OOS follows a passing revalidation and all gates. One initial durable job plus one justified same-candidate replacement is pilot policy, not duplicate OOS/new-candidate authority. Rejection is terminal.

There is no API cancel/stop endpoint. The legacy offline recovery shape is future-only and reboot-bound:

```powershell
# NOT AUTHORIZED — legacy recovery only; never signals processes.
./.venv/Scripts/python.exe -m rtb.api --db <EXISTING_DATABASE_PATH> --recover-operator-jobs
```

For a current failed durable drive, source exposes `POST /operator-jobs/{job_id}/recover`; no CLI equivalent is invented. Verify deployed applicability before any separately authorized use.

Orderly termination is only owner/job lifecycle where native authority applies. Otherwise await bounded deadline/reconciliation, preserve evidence, stop further admission, and escalate. Never kill by PID/image, replay OOS, relax gates, or change strategy/config/data/windows after final-OOS inspection.
