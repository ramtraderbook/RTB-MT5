# Proposal: Close P0-P2 Audit Backlog

## Intent

Close verified operational, enforcement, fidelity, and startup gaps before further research runs. Preserve the structural no-trade invariant and fail closed on ambiguous evidence.

## Proposal question round

Automatic-mode assumptions:
1. Database rollback restores the exact pre-migration backup.
2. Generation and complexity use deterministic codebase-owned derivations.
3. Unknown tester timezone is preserved, never inferred.
4. One unobserved declared `expected_exit` blocks minting.

## Scope

### In Scope
- Back up the schema-26 research database, migrate offline to 29, attest/integrity-check it, and test an operator-safe migrate/verify/restore command.
- Bound default Vitest workers; derive generation and complexity authoritatively.
- Preserve deal clock provenance; reject ambiguous pairing without `position_id`; block mint on unobserved exit claims; preflight research terminals; run every gated real-terminal E2E.

### Out of Scope
- Trade/order capabilities, production credentials, strategy behavior changes, historical timezone guessing, or unrelated P3 backlog.

## Capabilities

### New Capabilities
None.

### Modified Capabilities
- `storage-migration-attestation`: safe migration, verification, backup, and restore.
- `campaign-usage-computation`: authoritative generation and complexity derivation.
- `report-ingestion`: retain timestamp value and provenance without false UTC labeling.
- `deal-analytics`: ambiguity without position identity degrades/fails closed, never FIFO-guesses.
- `rtb-flow-verification`: every declared exit claim requires observed evidence before mint.
- `mcp-stdio-entrypoint`: research startup detects an unusable installed terminal before serving.

## Approach

Add focused CLI, usage, ingestion, pairing, verification, launcher, and Vitest changes with regression tests. Migrate only after a byte-preserving backup; verify `user_version=29`, ledger attestation, SQLite integrity, and rowid audit. Do not weaken E2E opt-ins or launch guards.

## Affected Areas

| Area | Impact | Description |
|---|---|---|
| `backend/src/rtb/{storage,campaign,analytics,flow,mcp}` | Modified | Safety, provenance, enforcement, and startup behavior |
| `frontend/vite.config.ts` | Modified | Stable default worker bound |
| `research.db` + backup | Migrated | Offline 26→29 with rollback artifact |

## Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Data or evidence fidelity loss | Medium | Offline backup, fail-closed checks, independent attestation |
| Startup preflight launches persistent MT5 process | Medium | Reuse guarded lifecycle and guaranteed cleanup |

## Rollback Plan

Stop consumers, retain the failed database, atomically restore the verified backup, and revert code/config commits. Never down-migrate in place.

## Success Criteria

- [ ] Actual database is verified at schema 29 and restorable from its backup.
- [ ] Default frontend/backend gates pass; limits cannot be lowered by callers.
- [ ] Ambiguous provenance, pairing, exit evidence, and terminal startup fail closed.
- [ ] All gated real-terminal E2E pass; no-trade structural scan remains green.
