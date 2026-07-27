# Proposal: RTB-Flow MCP Boundary Hardening

## Intent

Ensure verified RTB-Flow MCP authoring and verification failures always return the established client-safe error envelope. Today typed storage failures and malformed nested direct-dispatch values can escape handlers, while verification documentation contradicts its `CompileLaunchError` behavior.

## Scope

### In Scope
- Normalize `StorageError` (including `TransactionLockError`) in authoring handlers.
- Normalize only `TypeError` and `AttributeError` caused by malformed nested/scalar direct-dispatch values in authoring and verification adapters.
- Add focused contract tests for those envelopes and propagation tests for unlisted programmer/tester failures.
- Correct the verification adapter documentation to describe structured `CompileLaunchError` handling.

### Out of Scope
- Recursive JSON-schema validation in `dispatch()`; retain its Mapping-only and unknown-tool contract.
- Changing verdict-as-data behavior, SQLite error allowlisting, capabilities, terminal modes, product code outside MCP adapters, or migrations 001–015.
- Threat-model changes for filesystem TOCTOU, artifact symlinks, terminal/context binding, or forbidden-name regex expansion.

## Capabilities

### New Capabilities
- `mcp-boundary-contract`: Client-safe normalization of confirmed RTB-Flow MCP adapter failures while preserving intentional error propagation and closed dispatch.

### Modified Capabilities
None.

## Approach

Extend existing adapter-level mappings narrowly: authoring adds the typed storage family; both adapters add only the two observed malformed-input exception types. Keep top-level dispatch unchanged and do not use broad catches. Document the already-structured compile-launch path.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/mcp/authoring.py` | Modified | Map storage and malformed-input boundary failures. |
| `backend/src/rtb/mcp/verification.py` | Modified | Map malformed input; correct compile-launch documentation. |
| `backend/tests/test_mcp_authoring.py` | Modified | Assert storage and malformed-input envelopes and narrow propagation. |
| `backend/tests/test_mcp_verification.py` | Modified | Assert malformed-input envelopes and compile-launch behavior. |
| `backend/tests/test_mcp_server.py` | Modified | Cover handler-owned nesting only if required. |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| Catches hide implementation defects | Low | Limit catches; prove `AssertionError`, `RuntimeError`, and unlisted tester failures propagate. |
| Scope expands into local-attacker hardening | Low | Formally defer threat-model work and retain existing protections. |

## Rollback Plan

Revert the adapter mappings, focused tests, and docstring together. This restores the previous MCP behavior without data, schema, capability, or terminal changes.

## Dependencies

- Exploration artifact `sdd/rtb-flow-mcp-boundary-hardening/explore`; no external dependencies.

## Delivery Forecast

- One reviewable work unit; forecast under the 400 changed-line budget.
- Decision needed before apply: No
- Chained PRs recommended: No
- 400-line budget risk: Low

## Success Criteria

- [ ] Confirmed storage and malformed-input failures return the established envelope without broad exception handling.
- [ ] Intentional error propagation, Mapping-only dispatch, unknown-tool behavior, and verdict-as-data behavior remain unchanged.
- [ ] Verification documentation accurately describes `CompileLaunchError` normalization.
