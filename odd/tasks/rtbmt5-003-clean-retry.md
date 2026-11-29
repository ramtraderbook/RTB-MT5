# RTBMT5-003 clean retry

## Scope

Preserve RTBMT5-002 and its failed mission as immutable evidence. Correct and regression-test isolated generation-workspace propagation through the public drive route, then create one linked clean retry with identical strategy logic, parameters, dates, and USD 50 planned risk. Execute Model1 through the human screening checkpoint, then use explicit append-only authority for one incident-bound technical recovery; stop permanently after its second technical failure before Model4 or final OOS dispatch.

## Tasks

- [x] Reproduce the isolated-workspace public-route failure in a regression test and correct general propagation or validation without adding recovery architecture.
- [x] Prepare and independently verify a linked, empty, isolated retry campaign/mission with cumulative-spend disclosure.
- [x] Author, compile, verify, mint, and admit exactly one retry candidate through native routes.
- [x] Execute Model1 and robustness to the persisted screening checkpoint; preserve any technical failure without rewriting history.
- [x] Report measurements, both-attempt lineage, accumulated spend, remaining authority, and persist the consolidated Engram record.
- [x] Verify the native screening-continuation path and identify whether post-screening final-OOS authorization is durably supported.
- [x] Add an append-only, auditable post-screening final-OOS grant without rewriting the original mission authority.
- [x] Regression-test and independently verify the grant, idempotency, identity, budget, and unique-OOS guards.
- [x] Record the operator's continue decision and final-OOS grant through native routes, then admit one continuation drive.
  - [x] Persist the `operator`-attributed continue decision and append-only grant.
  - [x] Preserve refused continuation job `794ab4aee0104f5eb7b28845b419b9d9`; it executed no professional stage or OOS.
  - [x] Correct continuation/recovery authentication and append pre-dispatch recovery successor `2aece023a006411181c57fa6e560bd53`.
  - [x] Assess mission-state recovery after the refused predecessor; preserve successor `2aece023a006411181c57fa6e560bd53` as `INCONCLUSIVE` and stop because `global_transient_retries=0` leaves no retry authority.
- [x] Supervise Model4 revalidation and conditional final OOS to a native terminal outcome: Model4 stopped before backtest; OOS was not dispatched.
- [x] Report Model4/OOS measurements, linked-attempt spend, defects/fixes, reports, and consolidated Engram evidence.

## Incident-bound technical recovery

- [x] Reproduce through the public route that a mission-bound recovery can launch while mission authority remains inactive.
- [x] Add one append-only, actor-attributed technical-recovery authorization bound to the exact incident and successor.
- [x] Coordinate mission reactivation, canonical successor creation, bounded budget extension, and launch atomically or fail closed.
- [x] Enforce authority before tick preparation and revalidate immediately before tester dispatch, including restart, replay, concurrency, identity, expiry, and uncertainty cases.
- [x] Independently verify the corrected candidate path, affected suites, migration gates, lint, and structural checks.
- [x] Execute exactly one authorized native recovery, then supervise Model4 and conditional unique final OOS without further automatic recovery.

## Terminal outcome

- Canonical recovery successor `e1e250f0a90f430f91456a611d51ce4a` committed the second winner-revalidation attempt as `INCONCLUSIVE` with no receipt and failed at the early authority gate before tick preparation or tester dispatch.
- Root cause: early validation read immutable `unattended_missions.state=AUTHORIZED` instead of the append-only projected `ACTIVE` transition. The general validator now uses `MissionRepository.get()`; projected `ACTIVE` and later `NEEDS_DECISION` regression cases pass.
- Native retry exhaustion transitioned the candidate to `CANDIDATE_REJECTED`. No Model4 reservation/result, final-OOS reservation/binding/result, or additional recovery was created.
- Final affected verification: `319 passed, 3 deselected, 1 warning`; Ruff and `git diff --check` passed.
- Durable evidence: `evidence/14-model4-oos-technical-recovery-admission.json` and `evidence/15-model4-oos-technical-recovery-terminal.json`.

## Hard boundaries

- RTBMT5-002 database, mission, job, candidate, and evidence remain unchanged.
- Same Turtle/Donchian behavior, parameters, windows, and USD 50 planned price-risk target.
- Model4 revalidation and conditional final OOS are authorized by the operator's 2026-09-19 continuation instruction; preserve that attribution append-only and never rewrite the original `allow_final_oos=false` authority.
- No real trading, global binding change, foreign-process control, direct evidence mutation, commit, or push.
- Do not modify source while an operator job is running.
