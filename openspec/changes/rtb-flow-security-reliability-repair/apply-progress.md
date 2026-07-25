# Apply Progress — RTB Flow security and reliability repair

## Status

```json
{"change":"rtb-flow-security-reliability-repair","applyState":"implementation-complete","workspace":"C:/Users/Administrator/Desktop/RTB-MT5","allowedEditRoots":["C:/Users/Administrator/Desktop/RTB-MT5"],"actionContext":{"mode":"implementation","warning":"User authorized a 700-line single-PR exception. No commit, push, merge, review, or lifecycle gate was run."}}
```

## Completed tasks

All implementation-owned task rows in `tasks.md` are visibly marked `[x]`. Parent-owned lifecycle rows remain byte-for-byte unchanged and deferred.

Implementation covers trusted schema-v1 receipts outside `Experts/`, pre-compile/scaffold invalidation, source+EX5 binding at freeze, lexical per-design symlink refusal, narrow recognized integrity mappings, explicit SQLite/tester MCP mappings, Mapping-only direct dispatch, receipt-directory replacement resistance, locked authoring lifecycle validation, and safe fallback mapping for every SQLite `DatabaseError`.

Focused regressions added:

- parameterized malformed/noncanonical receipt rejection plus existing forged-sidecar/binary binding regression;
- in-tree per-design symlink refusal from authoring, generation, and verification entry points;
- direct `None`/custom `Mapping` dispatch and explicit SQLite BUSY-vs-malformed-SQL classification;
- unknown candidate `IntegrityError` identity propagation and zero candidate-row rollback.
- receipt-directory replacement after `lstat`, lifecycle validation after `BEGIN IMMEDIATE`, and generic `DatabaseError` sanitization at both MCP adapters.

The current implementation is tested against the formerly insecure behavior without reverting this branch: the receipt test targets the old sidecar-only authority, the lexical-root tests target old realpath-only acceptance, the dispatch test targets the old `arguments or {}` behavior, and the unknown-integrity test targets the old catch-all OOS translation.

## TDD Cycle Evidence

| Slice | Layer | RED evidence | GREEN / triangulation |
|---|---|---|---|
| Receipt / legacy forgery | Unit fake | Old sidecar authority could not reject forged binary binding; malformed receipt cases are parameterized | Focused suite passes; malformed, missing fields, wrong version, and extra fields all reject stale |
| Symlink roots | Unit filesystem fake | Old resolver accepted an in-tree lexical symlink after `realpath` | Authoring list, generation scaffold, and verification resolver all reject it before mutation |
| MCP | Unit fake | Old dispatch treated every falsey/non-mapping container as `{}` | `None` and `UserDict` are accepted; list is rejected; BUSY is allowlisted while `SQLITE_ERROR` remains loud |
| Mint integrity | Unit fake | Old repository catch-all converted unrelated integrity errors to OOS | Original error object propagates and candidate table remains empty |

## Verification

- Focused: `./.venv/Scripts/python.exe -m pytest backend/tests/test_flow_verification.py backend/tests/test_flow_authoring.py backend/tests/test_flow_generation.py backend/tests/test_flow_minting.py backend/tests/test_mcp_authoring.py backend/tests/test_mcp_verification.py backend/tests/test_mcp_server.py -q` → **180 passed, 1 deselected**.
- No-trade/migration: `./.venv/Scripts/python.exe -m pytest backend/tests/test_permissions.py::TestNoTradeCapabilityExists backend/tests/test_mcp_server.py backend/tests/test_storage_schema.py backend/tests/test_storage_schema_migration_003.py backend/tests/test_storage_schema_migration_004.py backend/tests/test_storage_schema_migration_005.py backend/tests/test_storage_schema_migration_006.py backend/tests/test_storage_schema_migration_007.py backend/tests/test_storage_schema_migration_008.py backend/tests/test_storage_schema_migration_009.py backend/tests/test_storage_schema_migration_010.py backend/tests/test_storage_schema_migration_011.py backend/tests/test_storage_schema_migration_012.py backend/tests/test_storage_schema_migration_013.py backend/tests/test_storage_schema_migration_014.py backend/tests/test_storage_schema_migration_015.py -q` → **291 passed, 1 deselected**.
- Full: `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` → **2620 passed, 7 deselected** (per `CLAUDE.md`; MCP coverage is in the focused run).
- Ruff: `./.venv/Scripts/python.exe -m ruff check backend/src/rtb backend/tests` → **passed**.
- `git diff --check` → **passed**.

## Workload / PR boundary

The user explicitly authorized review/delivery of the consolidated repair above the original 400-line threshold. Local tooling-only changes in `.atl/*` and `.gitignore` were reverted; `.commandcode/` and `.gentle-ai/` were removed from the candidate.

No migrations, capabilities, MQL5 sources, trade interfaces, commits, pushes, merges, PRs, or parent lifecycle operations were performed.

## Remaining work

No implementation-owned tasks remain. Deferred parent lifecycle actions are the two unchecked parent-owned rows in `tasks.md`.
