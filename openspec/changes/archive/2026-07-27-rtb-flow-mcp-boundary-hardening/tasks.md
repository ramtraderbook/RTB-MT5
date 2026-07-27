# Tasks: RTB-Flow MCP Boundary Hardening

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | 180–260 authored lines |
| 400-line budget risk | Low |
| Chained PRs recommended | No |
| Suggested split | One work unit: adapter mappings + contract tests + docstring |
| Delivery strategy | auto-forecast (configured auto-chain forecast) |
| Chain strategy | pending; no chain required below budget |

Decision needed before apply: No
Chained PRs recommended: No
Chain strategy: pending
400-line budget risk: Low

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | Normalize only confirmed adapter failures and prove retained semantics | Single PR | `python -m pytest backend/tests/test_mcp_authoring.py backend/tests/test_mcp_verification.py backend/tests/test_mcp_server.py -q` | N/A: unit tests monkeypatch handlers; no MT5/MetaEditor runtime is needed | Revert `authoring.py`, `verification.py`, and their focused tests/docstring together; no migrations or server changes |

## Phase 1: RED — Contract Tests

- [x] 1.1 In `backend/tests/test_mcp_authoring.py`, add dispatch-through-server tests for `TransactionLockError` and another `StorageError`, asserting one decoded `status:error` envelope with concrete type/message and no partial result.
- [x] 1.2 In `backend/tests/test_mcp_authoring.py`, add representative nested/scalar `TypeError` and `AttributeError` envelope tests plus `AssertionError`/`RuntimeError` propagation tests for delegated authoring calls.
- [x] 1.3 In `backend/tests/test_mcp_verification.py`, add malformed nested/scalar `TypeError`/`AttributeError` envelope tests, `AssertionError`/`RuntimeError` propagation, and an unlisted `TesterError` propagation test.
- [x] 1.4 Add/retain verification assertions for structured `CompileLaunchError`, verdict-as-data, and run existing server regressions for Mapping-only invalid arguments and unknown-tool closure; do not edit `server.py` or migrations.

## Phase 2: GREEN — Narrow Adapter Mapping

- [x] 2.1 In `backend/src/rtb/mcp/authoring.py`, import `StorageError` and map it in the cross-cutting wrapper; add only `TypeError`/`AttributeError` handling around all four delegated handlers via `_error_result`.
- [x] 2.2 In `backend/src/rtb/mcp/verification.py`, add only `TypeError`/`AttributeError` handling around all five delegated handlers, preserving existing `CompileLaunchError` mapping and all unlisted propagation.

## Phase 3: REFACTOR — Documentation and Verification

- [x] 3.1 Correct the `verification.py` adapter documentation to state that `CompileLaunchError` becomes the structured MCP error envelope.
- [x] 3.2 Run the focused suite, inspect the diff for only the four allowed files, and confirm no migrations, dispatch logic, schemas, capabilities, or domain code changed.

## Verification Remediation

- [x] R1 Restore the ten deterministic diagnostic-log fixtures specified by the archived RTB-Flow Slice 3 task contract and exempt only `backend/tests/fixtures/diagnostics/*.log` from the general runtime-log ignore rule; run the fixture-driven diagnostics and semantics suites.
- [x] R2 Extend the existing `CompileLaunchError` adapter-dispatch regression to assert the verification module documentation’s structured-envelope statement and the matching runtime envelope in one test.

## Audit Residual Hardening

- [x] H1 Amend this change's specification and design with the four approved low-severity audit residuals, preserving the completed MCP-boundary contract.
- [x] H2 Reject a dangling `Experts/` symlink before any project-file write; add a focused sandbox regression and preserve all existing traversal, containment, and no-terminal-write behavior.
- [x] H3 Broaden the forbidden capability-name tripwire to cover bare or alternate trading spellings (`position`, `delete_position`, `place_position`, `hedge`, and `close_all`) without changing runtime capabilities or dispatch.
- [x] H4 Replace the theoretically reachable post-commit bare `KeyError` in strategy-design reload paths with an existing typed storage error, and prove the MCP boundary returns the structured storage envelope rather than `MissingArgumentError`.
- [x] H5 Clarify the Slice 4b-ii contract by layer: pure verification flow re-raises `CompileLaunchError`, while the MCP adapter converts it to the standard structured error envelope.
- [x] H6 Run focused sandbox, permissions, storage, and MCP regressions; record exact work-unit evidence and confirm migrations 001–015 and trading code remain untouched.

## Independent Verification Remediation

- [x] R3 Cover the remaining `draft()` post-commit reload path: replace `_get_by_row_id()`'s bare `KeyError` with `StrategyDesignStateError`, prove repository behavior and the authoring MCP storage envelope, then rerun focused gates.
