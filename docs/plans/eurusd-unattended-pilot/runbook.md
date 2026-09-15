# EURUSD unattended pilot runbook

> **Status: PROPOSED / NOT AUTHORIZED.** Commands are verified current shapes for future execution only. This runbook grants no runtime authority.

## Unattended precondition

This is a `desatendido` proposal. Before the coupled `--capture-professional` command, coordinator approval must convert every applicable **proposed** decision into a fixed record: `screening_opt_in=false`, OOS spend, the predeclared profile's `funnel-v1` fidelity, profile/config selection, OOS-promotion policy, limits, prior-attempt rerun disposition, and the one-replacement pilot policy. Omitting `execution_fidelity` at creation atomically pins canonical `funnel-v1`; explicit `null`, malformed input, or profile conflict is refused. Any unresolved decision or either missing explicit authorization (`professional_capture_authorized`, `campaign_creation_authorized`) forbids the coupled command. It has two effects—profile capture, then campaign creation—is not transactional, and has no rollback claim.

No ordinary false/true OOS two-job sequence is planned. The one admitted drive carries `oos_spend_confirmed: true` only after the OOS authorization was fixed at creation and separate runtime authorization exists. The boolean remains required by current code; a manifest does not bypass it. A divergence incident causes STOP, not a midpoint decision.

## Future sequence

| Step | Future gate | Stop / escalation |
|---|---|---|
| 1. Freeze | Coordinator-approved decisions and immutable identities/digests/output roots. | Any unresolved decision, consent, identity, budget, or digest. |
| 2. Isolate | Separately authorized proof of empty database/workspace and exclusive machine, port, and terminal. | Existing data, shared resources, or ownership ambiguity. |
| 3. Capture + create campaign | One coupled `--capture-professional` command captures the profile, then creates the campaign; both explicit authorizations are required before invocation. It is not transactional. | Stale/invalid coverage, profile/config/data drift, or either missing authorization. |
| 4. Historical guard | Separately authorized read-only EURUSD prior-attempt/OOS exposure query before authoring. | Exposed OOS or an undeclared prior-family disposition. |
| 5. Author and mint | All frozen facts match current validators. | Any readiness/admission blocker or divergence incident. |
| 6. Admit one drive | Durable API admission with explicit `oos_spend_confirmed: true`; verify the atomically persisted `funnel-v1` campaign pin before launch. | Terminal attached/ambiguous, an historical absent pin (stops before tester dispatch and is never repinned), campaign-age deadline, or budget exhaustion. |
| 7. Observe and close | Read persisted projections and preserve evidence. | Threshold breach: stop admission/escalate; do not invent cancellation. |

## Preflight checklist

- [ ] IDs match `YYYYMMDD-eurusd-h1-<idea>-001`; templates are not runtime identities.
- [ ] `screening_opt_in=false`; every unattended decision is fixed before creation; divergence policy is STOP.
- [ ] Profile is directly under `config/`, its SHA-256 is frozen, and validators/pins match.
- [ ] Fresh capture—not the coverage reference alone—attests EURUSD, server, terminal/build, Models 1/4, `real-ticks-only`, costs, and all requested all-past windows.
- [ ] Read-only EURUSD history proves the OOS reservation/exposure decision; no cross-asset inference.
- [ ] Database/workspace/reports/diagnostics roots, selected terminal, API port, and machine are exclusive. Do not signal PIDs.
- [ ] `--capture-professional` requires both `professional_capture_authorized` and `campaign_creation_authorized` before invocation. It is one coupled command with two effects, not a transaction; capture-only invocation is not safe.
- [ ] The predeclared profile declares `funnel-v1`; creation atomically persists its campaign pin and it is verified before launch. A historical absent pin stops before tester dispatch; do not repin it or call it legacy Model4 work.
- [ ] Campaign age starts at persisted campaign creation and controls the native 24-hour deadline. The independent pilot-observation clock and its 12-hour escalation threshold start at durable initial-job admission. Job elapsed starts at durable job creation/start and never extends either clock.

## Future command shapes — NOT AUTHORIZED

```powershell
# NOT AUTHORIZED — separate database creation/migration; exits and never serves.
./.venv/Scripts/python.exe -m rtb.api --db <ISOLATED_EMPTY_DATABASE_PATH> --init-db
```

```powershell
# NOT AUTHORIZED — this coupled command captures a profile, then creates a campaign; it requires both explicit authorizations and is not transactional.
./.venv/Scripts/python.exe -m rtb.doctor `
  --registry config/terminals.yaml `
  --database <ISOLATED_EMPTY_DATABASE_PATH> `
  --pipeline config/<FROZEN_PROFILE>.json `
  --capture <MEASURED_PROFILE_DECLARATION.json> `
  --capture-professional <CAMPAIGN_DECLARATION.json> `
  --terminal-id research_01 --json
```

```powershell
# NOT AUTHORIZED — serving requires an existing database and does not initialize it.
./.venv/Scripts/python.exe -m rtb.api `
  --db <FROZEN_EXISTING_DATABASE_PATH> `
  --registry config/terminals.yaml --port 8010
```

The verified durable-drive request is `POST /candidates/{candidate_id}/drive` with `terminal_id`, `profile`, `oos_spend_confirmed`, optional `workspace_root`, and optional `idempotency_key` only.

```json
{
  "terminal_id": "research_01",
  "profile": "config/<FROZEN_PROFILE>.json",
  "oos_spend_confirmed": true,
  "workspace_root": null,
  "idempotency_key": "<FROZEN_1_TO_200_CHARACTER_KEY>"
}
```

Direct execution is not this pilot's durable admission route. If separately authorized, its current future-only shape is:

```powershell
# NOT AUTHORIZED — not the durable pilot route.
./.venv/Scripts/python.exe -m rtb.orchestrator --candidate-id <CANDIDATE_ID> `
  --db <DATABASE_PATH> --registry config/terminals.yaml --terminal-id research_01 `
  --config config/<FROZEN_PROFILE>.json --symbol EURUSD --period H1 `
  --tick-pin-terminal-dir <FROZEN_TERMINAL_DIRECTORY> `
  --oos-spend-confirmed true --max-attempts 3
```

`--max-attempts=3` is magic-number allocation only. The current execution-retry default is 2. The one-replacement limit is **PILOT POLICY**, not an API limit.

## Read-only observation and mechanisms

`GET /operator-jobs` is a pure persisted snapshot. Current source documents `GET /operator-jobs/{job_id}` as persisted/non-reconciling; historical contrary claims require deployed-revision verification. A live PID and a heartbeat alone are not real progress.

| Observation | Meaning | Permitted response |
|---|---|---|
| Campaign age | Starts at persisted campaign creation; native deadline is creation plus campaign runtime limit. | Do not admit another job after its deadline; await native lifecycle/reconciliation and escalate. |
| Pilot observation / 12-hour threshold | Both start at durable initial-job admission; 24 hours is the observation horizon and 12 hours is escalation only. | Stop further admission, preserve evidence, escalate. Neither authorizes cancellation. |
| Job elapsed | Starts at durable job creation/start; telemetry only. | Record only; it does not reset either other clock. |
| Stale persisted progress in `MT5_EXECUTION` or `INDEPENDENT_TICK_EVIDENCE` | Native watchdog may classify stall only with separately persisted `mt5_stall_seconds=1800` or `tick_stall_seconds=1800` and a frozen `sample_seconds` (currently unresolved). Heartbeat is not its predicate. | Use native watchdog/owned-job lifecycle only where available. |
| Any other stale heartbeat/no-progress, unknown phase, drift, unavailable resource, ambiguity, or unrecognized failure | Observed stop condition outside the watchdog predicate. | Stop admission/escalate; do not launch another job, cancel, or PID-signal. |

Record: `stage`, `job_id`, `candidate_id`, `heartbeat_at_utc`, job elapsed, latest persisted progress sequence/value/time, separate identity/execution/recovery counts, remaining pilot policy budget, and exact blocking reason.

## Recovery and orderly termination

There is no API cancel/stop endpoint. Do not invent active-job cancellation.

The only documented offline CLI recovery is legacy-only and reboot-bound:

```powershell
# NOT AUTHORIZED — legacy v31/v32 recovery only; never signals processes.
./.venv/Scripts/python.exe -m rtb.api --db <EXISTING_DATABASE_PATH> --recover-operator-jobs
```

For a current failed durable drive, source exposes `POST /operator-jobs/{job_id}/recover`; no verified CLI equivalent exists, so none is invented. Current code can represent a contiguous recovery chain, but this pilot permits at most one replacement job as **PILOT POLICY**. Verify deployed applicability before any separately authorized use.

Orderly termination is only the owner/job lifecycle where native authority supports it. Otherwise wait for the bounded native deadline/reconciliation, preserve evidence, stop further admission, and escalate. Never kill by PID/image name, signal discovered processes, replay OOS, relax gates, or change strategy/config/data/windows after final-OOS inspection.
