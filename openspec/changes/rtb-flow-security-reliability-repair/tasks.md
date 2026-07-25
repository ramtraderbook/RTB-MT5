# Tasks — RTB Flow Security and Reliability Repair

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | 280–360 (about 100–130 production, 180–230 focused tests) |
| 400-line budget risk | Medium |
| Chained PRs recommended | No |
| Suggested split | Single PR |
| Delivery strategy | single-pr |
| Chain strategy | pending |

Decision needed before apply: No
Chained PRs recommended: No
Chain strategy: pending
400-line budget risk: Medium

The design scope is expected to fit the enforced 400 modified-line budget, but only with focused helpers and regression tests. Do not expand into refactors, migrations, schema validation, live MT5/MetaEditor execution, or unrelated findings. If implementation evidence pushes the estimate over 400 lines, stop and request narrow prioritization (receipt + symlink fail-closed behavior first, then only the highest-value boundary/mint tests); do not hide scope expansion or split into additional PRs.

## Constraints and verification commands

- Work on the current branch only; no implementation commit, push, merge, or PR chaining.
- Use unit fakes only. Do not run `mt5live`/`real_terminal` tests or add live E2E coverage.
- Focused red/green runs: `pytest backend/tests/test_flow_verification.py backend/tests/test_flow_authoring.py backend/tests/test_flow_generation.py backend/tests/test_flow_minting.py backend/tests/test_mcp_authoring.py backend/tests/test_mcp_verification.py backend/tests/test_mcp_server.py -q`.
- Full regression: `pytest` (or `./.venv/Scripts/python.exe -m pytest -q`); preserve the configured live-test exclusions.
- Safety/regression checks: `pytest backend/tests/test_permissions.py::TestNoTradeCapabilityExists backend/tests/test_mcp_server.py -q` plus the existing migration golden/user-version tests; run `ruff check backend/src/rtb backend/tests` if available.
- Review `git diff --stat` and `git diff --numstat`; additions plus deletions must remain <=400 before apply is reported complete.

## Ordered implementation tasks (RED → GREEN → TRIANGULATE → REFACTOR)

### RED — establish failing security and contract tests

- [x] Add focused receipt tests in `backend/tests/test_flow_verification.py` for deterministic receipt contents/location, atomic replacement, missing/malformed/extra-field/wrong-identity/wrong-version receipts, source and EX5 replacement, forged `Experts/*.ex5.srcsha256`, failed recompile invalidation, legacy-only drafted workspaces, and reuse of the verified EX5 digest; assert stale failures, zero mint state, and DRAFTED state. <!-- sdd-owner: implementation -->
- [x] Add symlink-root tests in `backend/tests/test_flow_authoring.py`, `backend/tests/test_flow_generation.py`, and `backend/tests/test_flow_verification.py` covering register/re-entry, list/read/write, scaffold, compile, static, smoke, semantic, and freeze; assert no file or DB mutation and that a parent workspace symlink remains allowed. <!-- sdd-owner: implementation -->
- [x] Add MCP contract tests in `backend/tests/test_mcp_authoring.py`, `backend/tests/test_mcp_verification.py`, and `backend/tests/test_mcp_server.py` for each enumerated tester/SQLite operational family, product verdict preservation, loud assertion/runtime/malformed-SQL/unknown tester and integrity failures, `None`, custom `Mapping`, list/scalar/string arguments, missing keys, handler non-invocation, and lookup-before-argument validation. <!-- sdd-owner: implementation -->
- [x] Add mint race/atomicity tests in `backend/tests/test_flow_minting.py` and the relevant storage test module for campaign closure, exact OOS and duplicate-identity trigger messages, unrelated `IntegrityError` identity propagation, rollback of candidate/log/finalized rows, and unchanged no-trade/capability behavior. <!-- sdd-owner: implementation -->

### GREEN — implement the minimum behavior

- [x] Add the lexical guard in `backend/src/rtb/flow/workspace_paths.py`, preserving slug and resolved-containment checks; call it before resolution/existence/mutation from `backend/src/rtb/flow/authoring.py`, `backend/src/rtb/flow/generation.py`, and `backend/src/rtb/flow/verification.py`, using each caller’s established error type. <!-- sdd-owner: implementation -->
- [x] Replace sidecar authority in `backend/src/rtb/flow/verification.py` with strict schema-version-1 receipt helpers under `<design-root>/.rtb-verification/compile-receipt.json`; invalidate before compile/scaffold mutation, hash source and expected regular `Experts/<strategy_id>.ex5`, and publish via same-directory exclusive temp, flush/fsync, replace, and cleanup. <!-- sdd-owner: implementation -->
- [x] Update `backend/src/rtb/flow/verification.py` freeze validation to require matching identity and both current digests before static/semantic/DB work, raise the existing stale-artifact family with recompile guidance, and reuse the verified EX5 digest as `code_sha256`; remove all legacy-sidecar reads/writes. <!-- sdd-owner: implementation -->
- [x] Narrow registration integrity handling in `backend/src/rtb/flow/authoring.py` and candidate creation in `backend/src/rtb/storage/campaigns.py` to explicitly recognized duplicate/OOS conditions; update `backend/src/rtb/flow/minting.py` for exact duplicate-identity mapping while retaining campaign re-read, transaction rollback, and unchanged unknown-integrity propagation. <!-- sdd-owner: implementation -->
- [x] Add explicit allowlisted SQLite operational/constraint classification and tester-family mappings in `backend/src/rtb/mcp/authoring.py` and `backend/src/rtb/mcp/verification.py`; preserve existing structured envelope, product verdict data, and loud propagation for unlisted exceptions without adding broad catches. <!-- sdd-owner: implementation -->
- [x] Update `backend/src/rtb/mcp/server.py` dispatch annotation and ordering to look up tools first, treat `None` as `{}`, accept `collections.abc.Mapping`, return structured `InvalidArgumentsError` for other containers without invoking handlers, and preserve `MissingArgumentError` and `ToolNotFoundError`. <!-- sdd-owner: implementation -->

### TRIANGULATE — prove boundaries and retained invariants

- [x] Run the focused suites and inspect failures against the four specs; add only minimal fixture/helper adjustments in the named test modules, proving receipt forgery resistance, symlink no-mutation, exact MCP envelopes, mint rollback, and unknown-defect visibility. <!-- sdd-owner: implementation -->
- [x] Run no-trade/capability-registration and migration/user-version tests, confirming no capability/tool/trade symbol, lifecycle state, migration 001–015, or `PRAGMA user_version == 15` changes. <!-- sdd-owner: implementation -->
- [x] Run the full `pytest` suite and available Ruff check, then inspect `git diff --numstat` to enforce the <=400 modified-line budget and remove any nonessential changes before completion. <!-- sdd-owner: implementation -->

### REFACTOR — bounded cleanup only

- [x] Consolidate only duplicated receipt, symlink, or SQLite-classification logic into small local helpers while preserving the tested exception allowlists and public behavior; avoid unrelated refactoring and rerun focused plus full verification commands. <!-- sdd-owner: implementation -->

### Post-remediation critical follow-up

- [x] Publish compile receipts through a stable, no-follow directory descriptor where supported, with deterministic replacement-after-`lstat` regression coverage. <!-- sdd-owner: implementation -->
- [x] Move `write_project_file` lifecycle validation inside the shared SQLite transaction and prove the status read occurs after lock acquisition. <!-- sdd-owner: implementation -->
- [x] Map every `sqlite3.DatabaseError` at authoring and verification MCP boundaries to a safe structured envelope, preserving detail only for explicit allowlisted operational/constraint cases. <!-- sdd-owner: implementation -->

## Explicit non-goals

- No database schema/migration or `user_version` changes.
- No trade/order mutation, capability expansion, terminal registry change, candidate lifecycle redesign, or audit-readonly expansion.
- No live MT5/MetaEditor E2E execution, duplicate JSON Schema engine, broad exception swallowing, or repair of unconfirmed/refuted findings.
- No defense against unrestricted external filesystem writers to verification-owned metadata.

## Parent-owned completion gate

- [ ] Start or reuse bounded review of the single-PR diff and confirm scope, tests, safety invariants, and the <=400 modified-line budget before apply/lifecycle completion. <!-- sdd-owner: parent -->
- [ ] Confirm no commit, push, merge, or PR chain was performed and report any need for narrow prioritization if the budget is exceeded. <!-- sdd-owner: parent -->
