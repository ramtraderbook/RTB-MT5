# Apply Progress: RTB-Flow MCP Boundary Hardening

**Change**: rtb-flow-mcp-boundary-hardening
**Mode**: Standard (strict TDD disabled in `openspec/config.yaml` and `sdd/rtb-mt5/testing-capabilities`)
**Status**: 17/17 tasks complete. The corrective verification remediation and all approved audit residual hardening, including R3, are complete.

## Completed Tasks

- [x] 1.1–1.4 Contract tests for storage, malformed nested values, narrow propagation, compile-launch envelope, and retained dispatch semantics.
- [x] 2.1–2.2 Narrow authoring and verification adapter mappings.
- [x] 3.1–3.2 Documentation correction and scoped verification/diff audit.
- [x] R1 Restored and made versionable the ten deterministic diagnostic-log fixtures required by the archived RTB-Flow Slice 3 contract.
- [x] R2 Extended the `CompileLaunchError` dispatch regression to assert both the verification adapter documentation and its matching structured runtime envelope.
- [x] H1 Amended the current specification and design with the four approved low-severity audit residuals without rewriting the completed MCP-boundary contract.
- [x] H2 Rejected a dangling `Experts/` symlink before any project-file write, with a focused Windows-capable sandbox regression.
- [x] H3 Broadened only the forbidden capability-name test tripwire for `position`, `delete_position`, `place_position`, `hedge`, and `close_all`.
- [x] H4 Replaced all three post-commit strategy-design reload `KeyError`s with `StrategyDesignStateError`; covered repository and structured MCP storage-envelope behavior.
- [x] H5 Clarified Slice 4b-ii layer ownership: pure verification re-raises `CompileLaunchError`; the MCP adapter maps it to the standard envelope.
- [x] H6 Ran focused sandbox, permissions, storage, MCP authoring/verification regressions, Ruff, and scope/diff checks.
- [x] R3 Covered the post-commit `draft()` -> `_get_by_row_id()` reload loss with `StrategyDesignStateError` and a populated authoring MCP storage-envelope regression.

## Work Unit Evidence

| Evidence | Exact result |
|---|---|
| Documentation/runtime regression | `& ".venv\Scripts\python.exe" -m pytest backend/tests/test_mcp_verification.py::TestVerificationBoundaryFailureNormalization::test_documented_compile_launch_error_is_structured -q` → **1 passed** in 0.75s. The test reads the verification module documentation and dispatches `CompileLaunchError`, asserting the matching envelope. |
| Focused MCP test command | `& ".venv\Scripts\python.exe" -m pytest backend/tests/test_mcp_authoring.py backend/tests/test_mcp_verification.py backend/tests/test_mcp_server.py -q` → **75 passed, 1 deselected** in 1.22s. |
| Focused fixture test command | `& ".venv\Scripts\python.exe" -m pytest backend/tests/test_flow_diagnostics.py backend/tests/test_flow_semantics.py -q` → **47 passed** in 0.61s. |
| Runtime harness | N/A — handlers were dispatched through `RtbMcpServer` using monkeypatched delegated functions; no MT5/MetaEditor runtime boundary is required by the approved design. |
| Full test command | `& ".venv\Scripts\python.exe" -m pytest -q` → **2671 passed, 8 deselected** in 46.17s. |
| Ruff | `& ".venv\Scripts\python.exe" -m ruff check .` → **All checks passed**; `ruff format --check backend/tests/test_mcp_verification.py` → **1 file already formatted**. |
| No-trade scan | `& ".venv\Scripts\python.exe" -m pytest backend/tests/test_permissions.py -q` → **103 passed** in 2.63s. |
| Migration scan | `& ".venv\Scripts\python.exe" -m pytest -k "migration or golden" -q` → **263 passed, 2416 deselected** in 6.00s; `git diff --name-only -- migrations` → no output. |
| Diff check | `git diff --check` → clean. |
| Fixture tracking check | `git check-ignore backend/tests/fixtures/diagnostics/good.log` exits 1; the fixture directory is visible as untracked/versionable. |
| Rollback boundary | Revert only `backend/src/rtb/mcp/authoring.py`, `backend/src/rtb/mcp/verification.py`, `backend/tests/test_mcp_authoring.py`, `backend/tests/test_mcp_verification.py`, `.gitignore`'s three fixture exceptions, and `backend/tests/fixtures/diagnostics/*.log`; no migration, dispatch, schema, capability, or domain change is coupled. |

### Audit Residual Work Unit Evidence

| Evidence | Exact result |
|---|---|
| Residual RED test (before production guard) | `& ".venv\Scripts\python.exe" -m pytest backend/tests/test_flow_authoring.py::TestWriteSandboxRedMatrix::test_dangling_experts_symlink_raises_before_any_write backend/tests/test_permissions.py::TestForbiddenNamePatternCoversTradeSpellings::test_pattern_matches_forbidden_names backend/tests/test_storage_strategy_designs.py::TestFinalizeGenerated::test_post_commit_reload_loss_raises_typed_state_error backend/tests/test_storage_strategy_designs.py::TestFinalizeFailed::test_post_commit_reload_loss_raises_typed_state_error backend/tests/test_mcp_verification.py::TestDispatchFreezeAndMintMapsCampaignAndStorageErrors::test_post_commit_reload_loss_yields_structured_storage_error_not_missing_argument -q` ? **8 failed, 10 passed** in 1.28s. On this Windows host the dangling `Experts/` symlink test executed (not skipped) and exposed the raw `FileExistsError`; the five new name spellings and both raw post-commit `KeyError`s also failed as expected. |
| Residual GREEN test | `& ".venv\Scripts\python.exe" -m pytest backend/tests/test_flow_authoring.py::TestWriteSandboxRedMatrix::test_dangling_experts_symlink_raises_before_any_write backend/tests/test_permissions.py::TestForbiddenNamePatternCoversTradeSpellings backend/tests/test_storage_strategy_designs.py backend/tests/test_mcp_verification.py::TestDispatchFreezeAndMintMapsCampaignAndStorageErrors backend/tests/test_flow_verification.py::TestVerifyCompile -q` ? **36 passed** in 1.04s. The symlink condition was actually exercised on Windows and proved no dangling target was created. |
| Residual focused suite | `& ".venv\Scripts\python.exe" -m pytest backend/tests/test_flow_authoring.py backend/tests/test_permissions.py backend/tests/test_storage_strategy_designs.py backend/tests/test_mcp_authoring.py backend/tests/test_mcp_verification.py -q` ? **199 passed** in 3.74s. |
| Residual runtime harness | N/A ? the focused tests dispatch MCP handlers through `RtbMcpServer` and exercise filesystem/repository seams with temporary workspaces; no MT5/MetaEditor runtime boundary is needed. |
| Residual Ruff | `& ".venv\Scripts\python.exe" -m ruff check backend/src/rtb/flow/authoring.py backend/src/rtb/flow/verification.py backend/src/rtb/storage/strategy_designs.py backend/tests/test_flow_authoring.py backend/tests/test_permissions.py backend/tests/test_storage_strategy_designs.py backend/tests/test_mcp_verification.py` ? **All checks passed**; `ruff format --check` ? **7 files already formatted**. |
| Residual scope/diff | `git diff --check` ? clean; `git diff --name-only -- migrations` ? no output; `git diff --name-only -- backend/src/rtb/permissions/capabilities.py backend/src/rtb/mcp/server.py` ? no output. |
| Residual rollback boundary | Revert only `backend/src/rtb/flow/authoring.py`, `backend/tests/test_flow_authoring.py`, `backend/tests/test_permissions.py`, `backend/src/rtb/storage/strategy_designs.py`, `backend/tests/test_storage_strategy_designs.py`, `backend/tests/test_mcp_verification.py`, `backend/src/rtb/flow/verification.py`, `openspec/changes/rtb-flow-generation-front/design-slice4b-ii.md`, and this change's spec/design/tasks/progress artifacts. Existing MCP-boundary files and fixture remediation remain independently revertible. |

### R3 Work Unit Evidence

| Evidence | Exact result |
|---|---|
| RED repository test | `& ".venv\Scripts\python.exe" -m pytest backend/tests/test_storage_strategy_designs.py::TestDraft::test_draft_post_commit_reload_loss_raises_typed_state_error -q` -> **1 failed** in 0.08s, exposing bare `KeyError: 2147483647` from `_get_by_row_id()`. |
| GREEN focused test command | `& ".venv\Scripts\python.exe" -m pytest backend/tests/test_storage_strategy_designs.py backend/tests/test_mcp_authoring.py -q` -> **37 passed** in 0.92s. This includes the populated `register_strategy_design` dispatch mapping `StrategyDesignStateError` to its concrete structured storage envelope, not `MissingArgumentError`. |
| Runtime harness | N/A ? repository tests use the in-memory SQLite seam and authoring handlers dispatch through `RtbMcpServer`; no MT5/MetaEditor runtime is required. |
| Ruff | `& ".venv\Scripts\python.exe" -m ruff check backend/src/rtb/storage/strategy_designs.py backend/tests/test_storage_strategy_designs.py backend/tests/test_mcp_authoring.py` -> **All checks passed**; `ruff format --check` -> **3 files already formatted**. |
| Scope/diff | `git diff --check` -> clean; protected migrations, MT5/trading, capabilities, and dispatch path diff query -> no output. |
| Rollback boundary | Revert only the `_get_by_row_id()` typed error, its repository test, the authoring MCP envelope regression, and R3 artifact entries; prior residual work remains independent. |

## Scope Audit

The original MCP work still changes only its four approved production/test files; residual hardening additionally changes only the authoring sandbox, storage repository, permissions test tripwire, focused tests, and documentation. The verification remediation adds `.gitignore` exceptions plus ten test-only canonical fixtures. No migration 001–015, server dispatch, schema, capability, terminal-mode, or domain file changed.

## Deviations

The first full run failed because the ten deterministic fixtures specified by archived Slice 3 task 2.1–2.7 were absent from this worktree. The repository's global `*.log` ignore rule had prevented them from being source-controlled; `git log --all -- backend/tests/fixtures/diagnostics` had no tracked history, while the exact canonical fixture set remained in sibling worktrees. R1 restores that set and narrowly exempts only these test fixtures from the ignore rule. This is verification remediation only; no runtime behavior changed.

The verifier found that the documentation-accuracy scenario had no runtime cover. R2 minimally extends the already-dispatched `CompileLaunchError` regression: it reads the module documentation for the structured-envelope statement, then dispatches the mocked failure and asserts the matching envelope. No production code changed.
