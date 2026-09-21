# Research and maintenance authority boundary

## Outcome

Make research the default agent entry path while requiring a separately launched, user-authorized, OS-restricted session for program maintenance. Preserve the existing RTB research pipeline and make unsupported host isolation fail closed rather than falling back to an unrestricted Administrator session.

## Tasks

- [x] Add a fail-closed Windows session boundary that verifies actual filesystem permissions, separates research from scoped maintenance, and launches child processes without increasing authority.
- [x] Add isolated regression coverage for allowed research writes, protected program paths, traversal/link escapes, inherited child-process restrictions, scoped maintenance, expiry, and the simulated public research workflow.
- [x] Update `CLAUDE.md` and `docs/GUIA_DE_USO.md` with the default research entry path, writable/protected surfaces, scoped maintenance procedure, and the one external OS-account/ACL deployment requirement.

## Constraints

- Do not launch MT5 or a real campaign.
- Do not alter existing campaign evidence, budgets, Model1/Model4 routing, OOS policy, or no-live-trading guarantees.
- Do not modify machine-wide policy, create accounts, or change ACLs outside isolated temporary test resources.
- Preserve unrelated dirty working-tree changes.
- Do not provide an unrestricted fallback when boundary verification fails.

## Verification

- Focused unit and integration tests under the pinned Python 3.14 environment: 83 passed, 1 skipped.
- Ruff check for changed Python files: passed.
- Independent verification: passed.
- UNVERIFIED deployment step: provision distinct non-administrator Windows identities, HKLM policy, and NTFS ACLs; the path-time reparse/rename TOCTOU remains documented.
