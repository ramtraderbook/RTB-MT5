# Portable research safeguard

## Outcome

Replace mandatory host-provisioned Windows isolation for ordinary research with a portable Pi tool boundary, repository-local change detection, and explicit session-scoped maintenance approval. Keep the hardened OS model out of the ordinary path and describe limitations honestly.

## Tasks

- [x] Replace the HKLM/SID/ACL launch contract with short project-local research and scoped-maintenance entrypoints, discoverable defaults, and repository-local session serialization.
- [x] Add the Pi extension that permits research artifacts, blocks built-in application writes and shell routes, detects protected-surface drift, and requests trusted UI approval for scoped maintenance.
- [x] Replace boundary tests with portable path, dirty-tree, hook, maintenance-lifetime, alternate-write, and production binding coverage.
- [x] Update `CLAUDE.md` and `docs/GUIA_DE_USO.md` with the short workflow, prevention/detection distinction, defect escalation, and supported prerequisites.
- [x] Run focused verification and record remaining host-integration limitations.

## Operational acceptance and delivery

- [x] Correct the isolated-mode launcher import with subprocess coverage for both entrypoints — 46 focused tests and independent verification passed.
- [x] Resolve the portable Pi executable/entrypoint and complete actual research startup — default and explicit Windows npm shims resolve to Node + Pi CLI without cmd.exe.
- [x] Verify real maintenance confirmation/refusal and safe RTB MCP inspection without MT5, campaign, or database mutation — accepted with real Pi 0.85.1; operator declined the displayed task/scope.
- [x] Stage only the accepted feature, run scoped repository gates, fetch/verify ancestry, commit, push, and verify remote SHA `ea5381503100a432e12373f29dd12676c54fd3c9`.

## Ordinary Pi integration

- [x] Auto-discover the existing safeguard from `.pi/extensions/` with silent research default and no duplicate launcher handlers.
- [x] Add one human-confirmed, task-scoped in-session maintenance transition with automatic research restoration.
- [x] Update the ordinary user workflow documentation and preserve advanced launcher compatibility.
- [x] Pass focused and real normal-start Pi acceptance, then publish only the scoped integration.

## Verification

- `node --check scripts/research_boundary.mjs` — passed after the hook, snapshot, scope, canonical-path, built-in-write, and maintenance-denial corrections.
- `./.venv/Scripts/python.exe -m pytest -q backend/tests/test_research_session_boundary.py backend/tests/test_mcp_active_binding.py` — 53 passed; covers isolated real-entrypoint startup, portable/default/explicit Pi resolution, safe npm-shim unwrapping, argument preservation, `ctx.shutdown()`, print-safe maintenance denial via `setActiveTools([])`, fresh-instance approval, environment/UI authority, union drift (add/change/delete/link), link-safe traversal, exact top-level declaration writes, refused `backend/var` built-in writes, native MCP pass-through, and launcher composition.
- `./.venv/Scripts/python.exe -m ruff check scripts/session_boundary.py scripts/research_session.py scripts/maintenance_session.py backend/src/rtb/research_binding.py backend/tests/test_research_session_boundary.py backend/tests/test_mcp_active_binding.py` — passed.
- `git diff --check -- scripts/session_boundary.py scripts/research_session.py scripts/maintenance_session.py scripts/research_boundary.mjs backend/src/rtb/research_binding.py backend/tests/test_research_session_boundary.py backend/tests/test_mcp_active_binding.py CLAUDE.md docs/GUIA_DE_USO.md odd/tasks/portable-research-safeguard.md` — passed.

## Remaining limitations

- This is tool-enforced, cooperative prevention. Built-in shell routes are blocked, but a trusted custom extension or a process launched outside the launcher retains host authority.
- Snapshot drift detection reports and interrupts; it intentionally does not restore operator files.
- The lock serializes cooperating launcher processes, not arbitrary host processes.

## Constraints

- No Windows account, HKLM, ACL, reboot, MT5, campaign, Model4, OOS, service, port, commit, or push operations.
- Preserve unrelated working-tree changes and all trading/evidence policies.
- Never reset, restore, delete, or commit detected operator work.
- The safeguard targets accidental or unauthorized agent edits, not a hostile administrator or arbitrary trusted extensions.
