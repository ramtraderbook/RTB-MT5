# EURUSD H1 RSI(2) unattended pilot acceptance handoff

**Status: STOPPED before durable drive admission.** Runtime preparation was authorized and executed through fresh capture, campaign creation, MCP authoring, verification, and minting. Candidate `20260915-eurusd-h1-rsi2-meanrev-001` remains `GENERATED`; readiness rejected the immutable sensitivity configuration before any drive POST, operator job, candidate-stage measurement, or OOS consumption. Further runtime is unauthorized pending a new-campaign decision. Baseline: `354c67c65796a35cd79f8e7801b647ef56feee3c`.

## Acceptance matrix

| Area | Pass requires | Stop / non-claim |
|---|---|---|
| Technical execution | One durable drive, at most one pilot-policy same-candidate replacement, frozen inputs, owner/job lifecycle evidence. | No cancel/stop API; no strategy-quality claim. |
| Evidence validity | Fresh coverage/profile/tick/cost evidence, EURUSD exposure assurance, all-past geometry, matching frozen identities. | Missing, stale, conflicting, cross-asset, or unbound evidence is incomplete/invalid. |
| Research outcome | Persisted candidate state and valid bound OOS evidence where reached. | Job liveness/heartbeat is not a research result. |
| Economic interpretation | Valid evidence plus costs, search context, sample/dependence/selection limits, justified comparison. | Never proves profitability, realism, confidence, or deployment readiness. |

## Actual execution boundary

- Doctor captured a fresh selectable EURUSD Model4 profile and atomically created campaign row 1. All required real-tick windows were complete; `funnel-v1`, professional OOS promotion, and the profile identity are persisted.
- MCP registration, compile, static checks, smoke, semantic verification, and minting succeeded. Smoke observed 143 trades. Semantic verification observed 6,192 records; eligible-entry, blocked-entry, and RSI-exit examples verified, while timed exit was honestly `NOT_OBSERVED`.
- Readiness then evaluated sensitivity around every possible optimization winner. At optimization edge point `InpRsiEntry=5`, `InpRsiExit=50`, offset `-1` requires `0` and `40`, below the write-once sensitivity minima `5` and `50`; the engine does not clamp. The campaign pin cannot be amended.
- No drive POST was sent. Persisted counts are: operator jobs 0, professional attempts 0, optimization results 0, OOS results 0. The API shut down cleanly, port 8010 is free, and no `terminal64.exe` remained.
- Full evidence: `backend/var/pilots/20260915-eurusd-h1-rsi2-meanrev-001/evidence/13-admission-blocker.json`.

## Strategy and profile acceptance

The fixed logical identity is `eurusd-h1-rsi2-mean-reversion` version 1. Campaign, design, and candidate were minted as `20260915-eurusd-h1-rsi2-meanrev-001`.

EURUSD H1 is long-only, maximum one own position, evaluated only on first tick of new H1 bars using completed shift 1. `SMA200[1]=(1/200)*ΣClose[1..200]`. `TR_t=max(H_t-L_t, |H_t-C_{t-1}|, |L_t-C_{t-1}|)`; ATR14 is iATR's MT5 Wilder-style smoothed TR. RSI2 uses up/down close changes and MT5 Wilder-style smoothing, `100-100/(1+avg_gain/avg_loss)`; iRSI decides zero-loss, initialization, and rounding edges.

Exit precedes entry: close an own position on RSI2 above exit threshold or opening after holding bar 24 (entry is bar 1); verify trade results and ownership recount. Enter only while flat at bar start with close above SMA200 and RSI2 below entry threshold, using market buy, requested `Ask - 2*ATR14[1]` stop, and no TP. No re-entry where a position existed at bar start; stop is never modified/widened. Server stops may close intra-bar; slippage/gaps can exceed risk. Telemetry cannot fully prove ordering, attribution, holding ceiling, or never-widened behavior.

Exact optimization is 3×3=9: entries 5/10/15 and exits 50/60/70, base 10/60, bounds `entry < exit`; SMA 200, RSI 2, ATR 14, multiplier 2.0, holding 24 fixed. Sensitivity is exactly 5: base plus entry ±5 and exit ±10 (`n_steps=1`, bounds 5..15 / 50..70). This preserves existing caps: optimization `<=25`, sensitivity `<=9`, WFO 5 folds, Monte Carlo 1000, shortlist width 2, retries 2, identity allocation 3.

The frozen pipeline profile is `config/pipeline-20260915-eurusd-h1-rsi2-meanrev-001.json` at SHA-256 `cdaddd029ac2a7362f9845c088c0b8126c7d98dd1e62eeab6c65d7f79617fb94`. The captured Model4 execution profile SHA-256 is `4030a1b6af3ca4c98447e28e91181e8118e965264cf4857a6a9670fc2df2d7b2`. True-WFO compatibility geometry is anchored, one window, 20 training days, 10 validation days, and 10 step days; `funnel-v1` does not dispatch that legacy route.

## Required evidence inventory

| Evidence | Required content |
|---|---|
| Coordinator authorization | Resolves planning-only proposal and separately authorizes later creation/runtime actions. |
| Creation record | Fixed `desatendido` decisions, OOS spend, profile/config, promotion, robustness, limits, rerun disposition, STOP divergence. Creation omits fidelity, resolves and atomically persists canonical `funnel-v1`; the first authorized drive verifies that existing pin before tester dispatch. |
| Identity / resources | Commit, registry/profile SHA, direct-under-config path, DB/workspace/reports/diagnostics roots, terminal/build/server, exclusive ownership. |
| Fresh data / costs | EURUSD broker/server/build coverage, real-tick and dataset/tick identity, commission/spread/slippage/deposit/currency. HEAD coverage is reference-only. |
| Historical guard | Read-only attempt memory/fingerprint evidence plus separately unresolved complete OOS exposure assurance. Attempt memory alone cannot prove it. |
| Strategy evidence | Real structured examples (schema v2) and telemetry, with one example matching at least two distinct bars. |
| Sizing | Initial equity E, currency, broker min/max lot; `fixed_cash_risk=0.0025*E`, not dynamic-percent. |
| Time / job evidence | Campaign creation/deadline, initial admission/horizon/escalation, job elapsed, persisted progress, budgets, diagnostics, blocker. |
| Result evidence | Candidate state and bound OOS identity where reached; reports supplement only. |

Planned half-open windows are development `[2020-03-01,2025-03-01)`, validation `[2024-03-01,2025-03-01)`, OOS `[2025-03-01,2026-03-01)`; tester inclusive endings are 2025-02-28, 2025-02-28, and 2026-02-28. Every scored start requires 201 completed H1 warm-up bars; warm-up trades do not count. Coverage/exposure/warm-up evidence can invalidate dates.

## Pause, stop, recovery, and clock semantics

- Campaign age: persisted campaign creation plus 86,400-second hard limit.
- Pilot horizon: 86,400 seconds from durable initial-job admission. Escalation is 43,200 seconds from the same origin. Neither extends age or authorizes cancellation.
- Job elapsed: durable job creation/start and telemetry only; it resets neither other clock.
- Watchdog: intended policy was 60-second sampling and 1,800-second `MT5_EXECUTION` / `INDEPENDENT_TICK_EVIDENCE` stalls. No durable job was admitted, so no watchdog row was armed or persisted. Heartbeat alone is not progress.
- Other stale/no-progress, drift, deadline, resource, or ambiguity conditions stop admission, preserve evidence, await native deadline/reconciliation, and escalate. Do not launch another job, cancel, or PID-signal.
- No API cancellation exists. Owner/job lifecycle is the only orderly termination where native authority applies. One replacement is pilot policy; no OOS replay, gate relaxation, or post-OOS strategy/data/window change.

Expected duration is unknown; no exact retry-expanded dispatch total is asserted. Pre-candidate Model1 is 3; candidate unique Model1 is 21; combined unique Model1 is 24; Monte Carlo is 1000 persisted-deal simulations and zero MT5 dispatch; Model4 is `<=3` under the ordered revalidation/OOS rule.

## `not_reached` semantics

| Upstream condition | Downstream status |
|---|---|
| Planning-only manifest / no coordinator approval | Capture, creation, authoring, admission, OOS, recovery, reports: `not_reached`. |
| Unresolved decision or missing future authorization | Creation and all downstream: `not_reached`. |
| Preflight, coverage, exposure, or sizing stop | Candidate/job/OOS/recovery: `not_reached`. |
| Divergence incident | Further dispatch/recovery/OOS/economics: `not_reached`; record STOP. |
| Pre-OOS rejection | OOS and later stages: `not_reached`; report actual rejection stage. |
| Invalid OOS evidence after existence | Research/economics: `inconclusive`, not `not_reached`. |

## Final report template

```markdown
# EURUSD H1 RSI(2) pilot — final handoff

## Status
- Coordinator / manifest: <planning-only | authorized reference>
- Technical execution: <passed | failed | stopped | not_reached>
- Evidence validity: <valid | invalid | incomplete | not_reached>
- Research outcome: <oos_passed | oos_failed | rejected_before_oos | inconclusive | not_reached>
- Economic interpretation: <bounded_observation | not_established>

## Frozen identity and decisions
| Field | Value | Evidence reference |
|---|---|---|
| Commit / registry / profile / data / cost digests | <value> | <ref> |
| Campaign / design / candidate / job | <values> | <ref> |
| Strategy/version and public IDs | <values> | <ref> |
| Creation decisions and first-drive fidelity pin | <values or STOP> | <ref> |

## Clocks and evidence
| Campaign deadline | Admission horizon / escalation | Job elapsed | Progress / watchdog | Action |
|---|---|---|---|---|
| <utc> | <utc / utc> | <duration> | <facts or not applicable> | <native action or STOP> |

## Result and limits
- Fresh coverage, exposure assurance, sizing, examples, and OOS binding: <status + refs>
- Candidate state, dispatch counts, and remaining budget: <facts>
- Divergence and downstream `not_reached` items: <facts>
- Economic interpretation: <costs and limits, or not_established>
```

## Minimum next authorization

The only valid recovery is a new campaign with a corrected predeclared sensitivity domain that remains buildable around every possible 3×3 optimization winner. That also requires a new design/candidate identity and three additional pre-candidate Model1 runs. Authorize or decline that exact recovery explicitly; the existing campaign, hashes, profile binding, generated candidate, and evidence must not be altered or repinned. All further runtime grants are false until that decision.
