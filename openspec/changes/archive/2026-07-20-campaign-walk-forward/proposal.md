# Proposal: Phase 5 (slice 2) — Walk-Forward Robustness Gate

## Intent

Phase 4 left `OUT_OF_SAMPLE_PASSED -> {WALK_FORWARD_PASSED, CANDIDATE_REJECTED}` as an occupiable-only edge with NO evaluator — exactly the pre-gate state Monte-Carlo was in before slice 1. A candidate passing one OOS window may only work on that window. Walk-forward measures stability across rolling in-sample folds, catching single-window overfits before promotion toward demo. This is change 1 of the Phase-5 completion trio (walk-forward → sensitivity → optional tester-optimization); Phase 5 is complete when walk-forward + sensitivity land.

**Decided (do not re-open)**: fold windows are CONFINED to the in-sample range `train_start_utc .. oos_start_utc` and NEVER roll into the locked OOS window. The entire anti-overfitting architecture enforces a single sanctioned "look" at OOS data; re-slicing the already-evaluated OOS range for a second judgment violates the one-look invariant even though the storage write-once lock would hold. The exact folding scheme is design-phase work; the confinement is settled.

## Scope

### In Scope

- `backend/src/rtb/campaign/walk_forward_gate.py` mirroring the post-Judgment-Day MC gate: ownership guard, `conn.in_transaction` fail-loud guard, pure criterion outside transactions, standalone `enforce_campaign_limits()`, then ONE atomic `with transaction(conn):` block (fresh re-read, `CANDIDATE_TRANSITIONS` edge lookup, candidate state + `transition_log` + evidence row together).
- Pure fold-window generator over the in-sample range.
- Per-fold runner LOOPING existing `run_backtest()` — no native MT5 optimization. Determinism: deterministic orchestration over N individually-deterministic single backtests (same `.ini`/`.set` → same tester model → same output), a stronger guarantee than depending on the native optimizer.
- Configurable, deterministic, pure aggregate stability criterion `(fold_results) -> passed`.
- Migration 005: `walk_forward_results` STRICT table (`candidate_id UNIQUE REFERENCES candidates(id)`, fold windows, per-fold metrics JSON, aggregate stability metric, `passed`, `recorded_at_utc`), mirroring `monte_carlo_results`. `UNIQUE(candidate_id)` suffices — no new RAISE triggers (migration-004 reasoning). Plus `WalkForwardResultRepository`.
- Wire the `WALK_FORWARD_PASSED`/`CANDIDATE_REJECTED` transition; public API additions.

### Out of Scope

- Native MT5 optimization sweep (later `tester-optimization` change, gated on a real optimization-output fixture — no dependency here).
- Parameter sensitivity (next change, `campaign-sensitivity`).
- Real-terminal E2E (built against fakes; real validation behind `@real_terminal`/`mt5live`).

## Capabilities

### New Capabilities

- `walk-forward-robustness`: fold generation, per-fold backtest orchestration, aggregate stability criterion, result persistence.

### Modified Capabilities

- `campaign-state-machine`: the `WALK_FORWARD_PASSED` transition gains a required evaluator; failure rejects. No new states/edges.

## Approach

Mirror `montecarlo_gate.py` structurally; reuse Phase 2 `run_backtest()` per fold; persist via migration 005 + repository. Safety preserved: OOS write-once lock already trigger-enforced for this edge (`candidates_oos_passed_requires_passed_result`); no trade/order-mutation symbols; research-terminal isolation via unchanged `guard.approve()`/`process.launch()` choke point.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/campaign/walk_forward_gate.py` | New | Gate mirroring MC gate |
| `backend/src/rtb/campaign/` (fold generator/runner module) | New | Pure fold windows + per-fold loop |
| `backend/src/rtb/storage/` | Modified (additive) | Migration 005, repository |
| `backend/src/rtb/campaign/states.py` | Unchanged | Edge already exists |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| Stability criterion mis-modeled | Med | Configurable per campaign; pure function; review |
| Fold windows too short for meaningful stats | Med | Design-phase minimum-fold-size rule; fail-closed |
| Per-fold backtest failure mid-loop | Med | Define partial-failure semantics in design; no partial evidence rows |
| Long wall-clock (N sequential backtests) | Low | Sequential is acceptable; no parallel terminals in scope |

## Rollback Plan

Revert gate + fold modules; migration 005 is additive/forward-only. Edge returns to un-evaluated occupiable state. No Phase 1-4 behavior changes.

## Dependencies

- Phase 2 `run_backtest()` — shipped.
- Phase 4 state machine + OOS lock trigger — shipped.
- Phase 5 slice 1 MC gate pattern (post-JD) — shipped.

## Success Criteria

- [ ] Gate reaches `WALK_FORWARD_PASSED` only via the atomic single-transaction pattern with a same-campaign `passed=1 oos_results` row (trigger holds).
- [ ] All fold windows lie strictly within `train_start_utc .. oos_start_utc`.
- [ ] Same folds + same config → identical fold results and criterion outcome.
- [ ] Failure routes to `CANDIDATE_REJECTED` with `walk_forward_results.passed=0` recorded.
- [ ] No new MT5 symbols; structural source-scan test stays green.

## Open Proposal Questions (auto mode — flagged for design phase)

- Folding scheme: rolling vs. anchored windows, fold count, overlap — design.md decides within the in-sample confinement.
- Stability criterion default (e.g., minimum fraction of profitable folds, dispersion bound) — configurable; default set in design.
- Per-fold failure semantics: abort-and-reject vs. abort-and-hold — design decides, fail-closed bias.
