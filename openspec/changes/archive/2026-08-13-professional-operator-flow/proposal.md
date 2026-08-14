# Proposal: Professional Operator Flow

## Intent

Give the local operator one honest path from campaign creation to a copyable approved bundle, without changing engines, gates, or the structural no-trade guarantee.

## Proposal question round

Resolved by the approved plan: pins and OOS remain explicit; open MCP sessions never claim to rebind; MT5 processes are explained, never killed; recipes produce briefs only.

## Scope

### In Scope
- P0: post-creation guidance, dependency preflight, and server-composed commands.
- P1-P3: campaign schema, immutable-pin preview, read-only readiness, and next-session rebinding.
- P4-P5: persistent `rtb.orchestrator` jobs and controlled `rtb.approved` export.
- P6: authoring checklist, idea briefs, and bounded recipes.

### Out of Scope
- Trading/order methods, engine/gate changes, editable pins, OOS bypasses, process killing, browser MQL5 authoring, bulk generation, or terminal installation.

## Capabilities

### New Capabilities
- `campaign-creation-guidance`: Backend-derived schema, safe serialization, immutable preview, and lifecycle guidance.
- `operator-readiness`: Commands, binding truth, next step, and read-only terminal blockers.
- `pipeline-drive-jobs`: Durable, exclusive, recoverable subprocess jobs with explicit OOS confirmation.
- `approved-bundle-export`: Idempotent, confined export of an approved package without installation.
- `authoring-guidance`: MCP-aware checklist, briefs, and bounded recipe-to-brief assistance.

### Modified Capabilities
- `web-api`: Sanction binding, drive, and export actions while preserving loopback and no-`rtb.tester` boundaries.
- `frontend-api-client`: Add typed workflow contracts.
- `frontend-shell`: Replace raw campaign configuration with guided workflow and truthful states.

## Approach

Deliver P0-P6 as reviewable slices. Reuse composition roots and binding logic. Extract process inventory into a read-only shared leaf so API code never imports `rtb.tester`. Persist job identity, normalized arguments, process fingerprint, output, and terminal exclusion; reconcile after restart. Backend validation remains authoritative; absent optional values are omitted, not sent as `null`.

## Affected Areas

| Area | Impact | Description |
|---|---|---|
| `backend/src/rtb/api/`, `storage/` | Modified | Contracts and durable jobs |
| binding/process leaves | Modified/New | Shared read-only state |
| `frontend/src/` | Modified | Operator workflow |
| `scripts/dev.py`, docs, tests | Modified | Preflight, operator contract, verification |

## Risks

| Risk | Mitigation |
|---|---|
| Irreversible OOS/pin action | Server validation, preview, explicit confirmation |
| False job/process state | Fingerprints, reconciliation, PID-scoped ownership only |
| API boundary erosion | Closed arguments, confined paths, structural tests |

## Rollback Plan

Revert slices independently; additive job storage remains inert. Existing CLIs, bindings, evidence, and frozen packages remain valid.

## Dependencies

- Current RTB-MT5 components only.

## Success Criteria

- [ ] Campaign-to-export needs no raw robustness JSON or memorized CLI arguments.
- [ ] No UI claim contradicts MCP caching, OOS/write-once state, or process ownership.
- [ ] Existing engines, gates, no-trade scan, and default regression suites remain unchanged and green.
