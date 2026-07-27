# Design: RTB-Flow MCP Boundary Hardening

## Technical Approach

Extend the existing handler-local error mapping without changing `RtbMcpServer.dispatch`, tool schemas, flow/domain code, or SQLite classification. Authoring’s cross-cutting wrapper will map `StorageError`; authoring and verification handlers will add only `TypeError` and `AttributeError` to their existing caller-value failure tuples. All mapped failures reuse `_error_result`, preserving the one-item `TextContent` JSON envelope. The verification module docstring will be corrected to match its existing `CompileLaunchError` mapping.

## Architecture Decisions

| Decision | Alternatives considered | Choice and rationale |
|---|---|---|
| Keep normalization in MCP adapters | Recursive schema validation in `dispatch`; domain-layer translation | Adapter mapping repairs the client boundary while preserving Mapping-only dispatch and domain behavior. |
| Map explicit exception families | `except Exception`; umbrella `TesterError` | Catch `StorageError` only in authoring and `TypeError`/`AttributeError` only around delegated handler calls. This leaves assertions, runtime defects, and unlisted tester failures loud. |
| Preserve concrete error identity | New generic input/storage error type | Reuse `_error_result` so clients receive the established `status`, concrete class name, and message contract. |
| One work unit | Split production, tests, and docs | Keep adapter changes, focused tests, and docstring correction together; forecast remains below 400 changed lines. |

## Data Flow

```text
Mapping arguments -> closed dispatch -> selected adapter handler -> flow/storage/tester call
                                           | success/verdict -> existing TextContent data
                                           | listed failure  -> _error_result -> TextContent envelope
                                           ` unlisted fault  -> unchanged propagation
```

Unknown tool lookup and top-level non-Mapping rejection remain entirely owned by `server.py` and execute before adapter logic.

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/mcp/authoring.py` | Modify | Import and map `StorageError`; map malformed-value `TypeError`/`AttributeError` in all four handlers. |
| `backend/src/rtb/mcp/verification.py` | Modify | Map malformed-value `TypeError`/`AttributeError` in all five handlers; correct the `CompileLaunchError` docstring. |
| `backend/tests/test_mcp_authoring.py` | Modify | Add envelope and propagation regressions for typed storage and malformed values. |
| `backend/tests/test_mcp_verification.py` | Modify | Add malformed-value, narrow-propagation, and compile-launch contract regressions. |

`backend/src/rtb/mcp/server.py`, `backend/tests/test_mcp_server.py`, flow/domain modules, and migrations 001–015 are retention-only and are not edited.

## Interfaces / Contracts

No public signature or schema changes. Newly normalized failures use the existing payload:

```json
{"status":"error","error":"<ConcreteExceptionName>","message":"<str(exc)>"}
```

- Every authoring tool maps `StorageError`, including `TransactionLockError`.
- Every authoring/verification tool maps delegated `TypeError` and `AttributeError`.
- Existing `CompileLaunchError` mapping remains structured.
- `AssertionError`, `RuntimeError`, and unlisted tester failures propagate unchanged.
- Verification pass/fail verdicts remain ordinary result data.

## Testing Strategy

| Layer | What to Test | Approach |
|---|---|---|
| Adapter contract | `TransactionLockError`, another `StorageError`, `TypeError`, and `AttributeError` | Dispatch through a research `RtbMcpServer`; monkeypatch the selected delegated function and assert the exact decoded envelope and no partial result. Parameterize representative authoring and verification handlers where useful. |
| Negative contract | Programmer and unlisted tester faults | Raise sentinel `AssertionError`, `RuntimeError`, and an unlisted `TesterError` subtype; assert the same exception propagates. |
| Retention | Compile launch, verdict-as-data, Mapping-only and unknown-tool behavior | Add/retain focused `CompileLaunchError` assertion in verification tests; run existing verification and server regressions unchanged. |
| Integration | Complete focused boundary suite | Run `python -m pytest backend/tests/test_mcp_authoring.py backend/tests/test_mcp_verification.py backend/tests/test_mcp_server.py -q`; no MT5/MetaEditor runtime is required. |

## Threat Matrix

N/A — this change does not alter routing, shell commands, subprocess launch, VCS/PR automation, executable classification, or process integration. It only changes adapter exception-to-result normalization; the filesystem/context threat model is explicitly unchanged.

## Migration / Rollout

No migration, feature flag, capability, terminal-mode, or data rollout is required. Roll back the two adapter edits and their tests together. Review forecast: one work unit, low 400-line budget risk, no chained PR recommended.

## Open Questions

None.

## Approved Audit Residuals

These narrow additions preserve the completed MCP-boundary contract and do not change dispatch, runtime capabilities, migrations, or trading code.

| Residual | Decision | Verification |
|---|---|---|
| Dangling `Experts/` link | Test `os.path.islink()` without an `exists()` precondition before any authoring write. | Symlink regression skips only when Windows cannot create the symlink; otherwise it proves no target directory or file is created. |
| Capability spellings | Broaden only `_FORBIDDEN_NAME_PATTERN` in the permissions test tripwire. | Parameterized spellings include `position`, `delete_position`, `place_position`, `hedge`, and `close_all`. |
| Post-commit reload | Replace all three post-commit reload `KeyError`s (`draft`, `finalize_generated`, and `finalize_failed`) with existing `StrategyDesignStateError`. | Repository tests force each lost reload; populated authoring and mint dispatches prove the structured storage envelope rather than `MissingArgumentError`. |
| Compile-launch ownership | State the layer boundary explicitly in Slice 4b-ii documentation and flow module documentation. | Existing pure-flow propagation and MCP-envelope regressions prove the distinct behaviors. |

## Residual Rollback Boundary

Revert the authoring symlink guard and its focused test, the permissions-tripwire pattern/test cases, the three repository reload errors and their repository/MCP tests, and the documentation-only clarification together. This leaves prior MCP mappings, migrations 001?015, capabilities, dispatch, and trading code unchanged.
