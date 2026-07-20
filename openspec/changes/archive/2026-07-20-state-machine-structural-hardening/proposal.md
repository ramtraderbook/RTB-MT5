# Proposal: State-Machine Structural Hardening (airtight robustness chain)

## Intent

The OOS lock and the Phase-6 approval freeze made two edges structural; the three robustness edges between them are still discipline-guarded. `machine.transition()` accepts `WALK_FORWARD_PASSED`/`SENSITIVITY_PASSED`/`MONTE_CARLO_PASSED` bare, and raw SQL can forge evidence rows or state flips — confirmed live by passing tests that loop `transition()` past the gates. This change closes the Phase-6-review residual by making the ENTIRE chain forge-resistant end to end, mirroring the OOS lock exactly ("structural, not discipline").

## Scope

### In Scope

- **(A) Sole-path refusals**: `transition()` refuses the three robustness targets (mirroring machine.py:96-108), raising ONE shared `RobustnessGateWriteOnceViolationError(CampaignError)`. Gates drive their own UPDATE directly, so they are unaffected; the `test_campaign_machine.py` matrix gains three refusal blocks and the `test_campaign_integration.py` E2E is rewritten to call the real `evaluate_walk_forward_gate`/`evaluate_sensitivity_gate`/`evaluate_monte_carlo_gate`.
- **Gate reordering (load-bearing enabler)**: inside each gate's single `with transaction(conn):` block, move the evidence INSERT BEFORE the candidate UPDATE (both pass and fail paths), mirroring `record_oos_result()` and the freeze gate. At insert time the candidate holds its PRIOR state (WF→OUT_OF_SAMPLE_PASSED, sensitivity→WALK_FORWARD_PASSED, MC→SENSITIVITY_PASSED). Preserves: atomicity/rollback/retry, aggregate-consistency guards, ownership/evidence/confinement guards, migration-002 trigger firing.
- **(B) Migration 008 — INSERT-origin guards**: BEFORE INSERT triggers on the three evidence tables requiring the correct prior candidate state (mirroring migration-003; tables carry only `candidate_id`, no campaign check).
- **(D) Migration 008 — evidence-required triggers**: BEFORE UPDATE triggers on `candidates` requiring a `passed=1` evidence row when `NEW.state` is one of the three PASSED states (mirroring migration-007's package trigger). Reordering guarantees the row exists → no deadlock. PASSED states only, NOT `CANDIDATE_REJECTED`.
- **(C) RAISE-lint test**: standing scan of `schema.py` source asserting no `RAISE(` contains `||` (SQLite < 3.47 lesson); zero violations today.

Migration 008 is additive triggers only (no new tables), `user_version` 7→8, migrations 001-007 byte-identical (007 golden-pinned). RAISE messages are single string literals.

### Out of Scope

- No new capability behavior beyond the locks; gate pass/fail criteria, manifest, and freeze unchanged; real-terminal code untouched.

## Capabilities

### New Capabilities

- `robustness-chain-structural-lock`: sole-path refusals, migration-008 bidirectional triggers, RAISE lint.

### Modified Capabilities

- `campaign-state-machine`: `transition()` refuses three more targets.
- `walk-forward-robustness` / `parameter-sensitivity-robustness` / `monte-carlo-robustness`: evidence-insert-before-update ordering becomes required.

## Approach

Mirror settled precedents exactly: OOS refusal shape for (A), migration-003 for (B), migration-007 for (D). (B)+(D)+reordering close both forge directions: no evidence without prior state, no PASSED state without evidence — airtight up to the locked APPROVED_FOR_DEMO.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/campaign/machine.py`, `errors.py` | Modified | Three refusals, shared error |
| `backend/src/rtb/campaign/{walk_forward,sensitivity,montecarlo}_gate.py` | Modified | Insert-before-update reorder |
| `backend/src/rtb/storage/schema.py` | Modified (additive) | Migration 008 triggers |
| `backend/tests/` (~10 files) | Modified/New | Matrix, E2E gate-driven rewrite, migration-008 tests, fixture rewrites, RAISE lint |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| Reordering three JUST-AUDITED gates regresses audited guarantees | Med | Review MUST include review-risk AND review-reliability regardless of line count |
| Large fixture-rewrite surface (raw-insert helpers jump states) | High | Step-wise gate-driven/staged fixtures; likely >400 lines → full 4R |
| Trigger deadlock if ordering slips | Low | (D) depends on reordering; migration-008 tests cover both directions |

## Rollback Plan

Revert refusals, reordering, and tests; migration 008 is additive/forward-only (guards drop, data intact). Chain returns to known-gap discipline state.

## Dependencies

- OOS lock (migrations 002/003), gate pattern, migration 007 freeze — all shipped.

## Open Design Decisions (resolve in design)

1. Exact per-gate insert position vs. aggregate guard and transition_log append.
2. Exact WHEN conditions of (B)/(D) triggers.
3. Shared vs. per-state error naming (leaning shared, per AggregateMismatchError precedent).
4. Fixture-rewrite strategy for shared raw-insert helpers (test_approval_gate.py, test_storage_schema_migration_004/005/006/007.py): step-wise gate-driven vs. correctly-staged raw.
