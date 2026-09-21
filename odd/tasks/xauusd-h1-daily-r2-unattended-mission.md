# XAUUSD H1 Daily-R2 Unattended Mission

## Objective

Execute exactly one fresh isolated XAUUSD H1 daily-R2 research campaign through the published unattended-mission workflow, preserving all native economic, robustness, fidelity, ownership, and OOS gates.

## Authority and constraints

- Published code authority: commit `5af6f68f75b647e3590a2b053e912cbe070ce4f9` or a verified compatible published successor.
- One fresh campaign, one design/candidate, one drive admission, concurrency one.
- Strategy semantics, risk, fixed baseline, diagnostic neighbors, windows, and budgets are exactly those authorized by the operator.
- At most two authoring generations, 30 total Model1 tester dispatches, one Model4 baseline revalidation, one final Model4 OOS, and one bounded transient retry within those totals.
- Eight-hour operational ceiling from the first tester dispatch.
- No production-code changes, commits, pushes, real/demo orders, gate weakening, replacement campaign, uncertain-effect replay, or interference with foreign resources.
- Preserve unrelated working-tree changes and historical operational evidence.

## Tasks

- [x] **T1 — Verify authority and predecessor evidence.** Verified published HEAD `5af6f68f75b647e3590a2b053e912cbe070ce4f9`, Engram #8452/#8483/#8431, prior successor evidence, unrelated dirty-tree scope, current services, and the exact native mission schemas. The native authority cannot encode the requested aggregate Model1 ceiling, single Model4 revalidation ceiling, one-drive ceiling, or eight-hour wall-clock ceiling; proceeding requires an explicit decision on external fail-closed supervision because production changes are forbidden.
- [ ] **T2 — Establish isolated data/profile readiness — BLOCKED before effect.** The only supported professional capture composition root atomically persists both a profile and a campaign. Mission preview requires the profile to exist first, while mission authorization must atomically create the one allowed campaign. No supported path satisfies both requirements in an empty isolated database.
- [ ] **T3 — Freeze and authorize the mission — NOT STARTED.** Preview/authorization were intentionally not called because their professional-profile precondition cannot be established without violating the one-campaign authority.
- [ ] **T4 — Execute bounded authoring — NOT STARTED.** No design, workspace, compile, smoke, semantic, mint, or tester dispatch occurred.
- [ ] **T5 — Execute the conditional pipeline — NOT STARTED.** The standard driver fixes one retry per retryable step rather than one retry globally, exposes no aggregate pre-dispatch Model1 counter, and can reach OOS inside the admitted job before a separately pulled `FINAL_OOS` mission intent is guaranteed persisted.
- [ ] **T6 — Reconcile and classify terminal evidence — NOT STARTED.** The MCP pull surface never offers `REJECT` or `INSUFFICIENT_EVIDENCE`; negative pipeline outcomes can only leave the mission at `NEEDS_DECISION`, not the requested terminal classification, through the published pull/submit loop.
- [ ] **T7 — Expose truthful read-only results — NOT APPLICABLE.** No isolated result exists. The pre-existing habitual frontend remains reachable at `http://localhost:5183/`; no process was started or adopted by this session.
- [x] **T8 — Consolidate and close.** Preserved all unrelated state, created no campaign/profile/mission/job/tester effect, touched no OOS, started no process, and recorded the technical preflight stop.

## Preflight stop outcome

The operational attempt stopped before its first external or database effect. Minimal safe alternatives require a production change, which this pilot forbids:

1. Add a supported professional-profile-only capture composition root so an empty isolated database can hold the selectable profile before mission authorization creates the sole campaign.
2. Add a mission-bound execution budget authority checked inside each tester dispatch, with one global retry token and aggregate Model1/Model4 counts.
3. Persist `FINAL_OOS` intent before the single admitted job can cross that boundary, rather than racing a post-admission pull or requiring a second drive.
4. Expose bound `REJECT` and `INSUFFICIENT_EVIDENCE` actions through the MCP pull/submit workflow.

Relaxing to a seed campaign, post-hoc counting, per-step retries, an OOS-intent race, or a `NEEDS_DECISION` substitute would contradict the explicit authorization and is not accepted.

## Acceptance criteria

- The published unattended-mission workflow is used end to end: preview → authorize → pull/execute/submit → progress/reconciliation.
- Exactly one new campaign and at most one candidate exist; no fallback campaign or asset is created.
- Every completed stage is supported by persisted evidence; unexecuted stages remain explicitly unexecuted.
- Model1, Model4 revalidation, and final OOS counts are separated between authoring and pipeline.
- The final result is classified only as approved, economically rejected, insufficient evidence, technical failure, or budget stop.
- Exact dates, profile/data identity, costs, risk, initial authority, budget use, human interventions, OOS exposure, preserved holdout, viewer URL, and remaining owned resources are recorded.
