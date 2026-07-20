# Proposal: Phase 4 — Campaign State Machine + OOS Write-Once Lock

## Intent

Phases 1-3 can compile, backtest, persist, and analyze — but nothing governs the research loop. Without a campaign lifecycle, candidates can be regenerated indefinitely until one passes by luck (data-mining), and nothing structurally prevents seeing a final out-of-sample result and then tweaking the strategy — which destroys OOS independence. Phase 4 adds the anti-overfitting heart: a deterministic campaign/candidate state machine, hard campaign budgets, and a STRUCTURAL write-once lock on final OOS results. The lock must be impossible to bypass (DB + state machine), not Claude discipline (kickoff guardrail #2831).

## Scope

### In Scope

- Campaign + candidate entities in `rtb.storage` via a new additive migration (campaign: spec, limits, state; candidates: per-candidate state, data-window assignment).
- State machine: IDEA → GENERATED → COMPILED → SMOKE_TEST_PASSED → BACKTESTED → OPTIMIZED → OUT_OF_SAMPLE_PASSED → WALK_FORWARD_PASSED → SENSITIVITY_PASSED → MONTE_CARLO_PASSED → APPROVED_FOR_DEMO; CAMPAIGN_REJECTED as valid terminal. Illegal transitions rejected, fail-closed. Robustness gate states are occupiable states only — their evaluators land in Phase 5.
- Campaign limits enforcement → CAMPAIGN_REJECTED as a first-class outcome: max_candidates, max_generations, max_optimization_passes, max_campaign_runtime, max_parameter_count, max_strategy_complexity_score. "No robust strategy within budget" is a legitimate conclusion.
- OOS write-once lock: train / validation / locked-OOS / walk-forward window definitions; once a candidate's final locked-OOS result is recorded, it is write-once (DB-level: triggers/constraints) and the candidate can never be regenerated or modified (state-machine guard).

### Out of Scope

- Walk-forward / sensitivity / Monte-Carlo evaluation logic (Phase 5).
- Approved-package freezing, manifests, checksums (Phase 6); demo/real audit (Phase 7); UI (Phase 8).
- Backtest/optimize execution — reuses Phase 2 `rtb.tester`; no new MT5-format assumptions.
- Live trading; auto-promotion past APPROVED_FOR_DEMO (human-controlled).

## Capabilities

### New Capabilities

- `campaign-state-machine`: campaign/candidate lifecycle, allowed transitions, fail-closed rejection of illegal transitions, terminal states.
- `campaign-limits`: budget definition per campaign and structural enforcement concluding in CAMPAIGN_REJECTED.
- `oos-write-once-lock`: data-window model and the structural write-once + no-modify-after-OOS invariant.

### Modified Capabilities

- None — the new migration conforms to `strategy-persistence`'s existing additive forward-only migration rules; no existing requirement changes.

## Approach

Pure orchestration/state layer over existing modules. New `rtb.campaign` package: transition table as data (single source of truth), guard functions consulting limits and OOS-lock status before any transition. Storage: new migration (schema_version bump) adding `campaigns`, `candidates`, `data_windows`, `oos_results` tables; write-once enforced by SQLite triggers raising on UPDATE/DELETE of recorded OOS rows, plus repository-level refusal. State machine consults DB truth, not in-memory state, so restarts cannot bypass guards.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/campaign/` | New | State machine, transitions, limit guards |
| `backend/src/rtb/storage/schema.py` | Modified | Additive migration: campaign/candidate/OOS tables + write-once triggers |
| `backend/src/rtb/storage/repositories.py` | Modified | Campaign/candidate repositories, fail-closed OOS writes |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| OOS lock bypassable via raw DB access | Med | DB triggers + state guard + Judgment Day review (per #2862) |
| Phase 5 states mis-modeled now | Med | States declared as data; Phase 5 adds evaluators, not new states |
| Limits too strict/loose | Low | Limits are per-campaign config, not hardcoded |

## Rollback Plan

Revert the `rtb.campaign` package and repository additions; migration is additive so the schema rolls forward-only — mark the schema_version as vacant and ship a no-op successor if needed. No Phase 1-3 behavior is touched.

## Dependencies

- Phase 2 `rtb.tester` (execution), Phase 3 `rtb.storage`/`rtb.analytics` (persistence/analysis) — all shipped.

## Success Criteria

- [ ] Every illegal transition attempt fails closed with an explicit error.
- [ ] A campaign hitting any limit terminates in CAMPAIGN_REJECTED deterministically.
- [ ] After a final locked-OOS result is recorded, no code path (repository, state machine, or SQL UPDATE/DELETE) can alter it or move the candidate back to a modifiable state.
- [ ] Restarting the process cannot reset or bypass any guard (DB is source of truth).
