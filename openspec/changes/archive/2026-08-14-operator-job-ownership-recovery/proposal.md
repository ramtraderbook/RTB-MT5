# Proposal: Operator Job Ownership and Recovery

## Intent

Remove two operator dead ends: fast subprocess exit can leave a permanent active lock, while overlapping v31 drives can block the exclusivity upgrade. Preserve RTB's refusal to signal foreign processes or infer success.

## Scope

### In Scope
- Own each Windows process tree before payload execution and through completion or API shutdown.
- Persist fast-exit outcomes; release exclusivity only when the owned tree is complete.
- Upgrade conflicted v31 databases without implicit evidence mutation and provide fail-closed legacy recovery.
- Test ownership, restart, migration, conflict, and structural safety.

### Out of Scope
- Killing by image name, signalling discovered/foreign PIDs, or auto-closing MT5 terminals.
- Engines, order methods, OOS/config edits, or a sixth composition root.
- Resuming an interrupted operator subprocess after API restart.

## Capabilities

### New Capabilities
- `operator-job-process-ownership`: Pre-execution ownership and tree-lifetime guarantees.

### Modified Capabilities
- `pipeline-drive-jobs`: Fast exits, restart reconciliation, exclusivity, and outcomes.
- `storage-migration-attestation`: Non-destructive v31 upgrade and legacy recovery.

## Approach

Use a Windows kernel handle-backed owner that suspends execution until containment and applies kill-on-owner-close. Derive completion from the owned handle, not discovery. Migration 32 will tolerate inherited duplicates while refusing new conflicts. Recovery is explicit, offline, evidence-preserving, and refuses unless a verified reboot boundary proves even orphaned descendants from the legacy tree cannot survive. Its refusal preflight precedes migration. Reuse `rtb.api` for recovery.

## Affected Areas

| Area | Impact | Description |
|---|---|---|
| `backend/src/rtb/operator_jobs/` | Modified | Owned lifecycle |
| `backend/src/rtb/storage/` | Modified | v32 and recovery |
| `backend/src/rtb/api/__main__.py` | Modified | Recovery entry |
| `backend/tests/` | Modified | Safety proofs |

## Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Foreign termination | High impact | Ownership only; no discovered-PID kill |
| Legacy misclassification | Medium | Explicit proof or refusal |
| Windows race | Medium | Suspend/contain/resume tests |

## Rollback Plan

Revert before deployment. After migration, restore the verified v31 backup; never down-migrate in place.

## Dependencies

- Windows process/job APIs through an injectable adapter.

## Proposal Question Round

Resolved assumptions: safety outranks automatic lock release; legacy live work is never signalled; recovery remains in an existing composition root.

## Success Criteria

- [ ] Immediate exit records the correct outcome and never leaves an orphaned lock.
- [ ] API loss terminates only its owned process tree.
- [ ] Conflicted v31 data upgrades without hidden job mutation and has an actionable safe recovery path.
- [ ] Structural no-trade, five-root, and no-image-kill guards remain green.
