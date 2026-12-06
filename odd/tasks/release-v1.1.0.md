# Release v1.1.0

Prepare the 1.1.0 release following docs/RELEASE.md, on branch `release/v1.1.0`
(worktree `.worktrees/release-v1.1.0`). Tag and GitHub publication need the user's go-ahead.

## Specs

- S1: Version is "1.1.0" (user accepted minor bump: "ok acepto"); SemVer rationale: new backward-compatible capability (cross-mission prior attempts) since v1.0.0.
- S2: Include the latest frontend changes: "ten en cuenta que acabamos de cambiar algunas cosas del frontend!! http://localhost:5183" (final-results stage rail/panels commits up to aed20780).
- S3: Follow the docs/RELEASE.md "Checklist for the next release": CHANGELOG entry, version bump in pyproject.toml, backend/src/rtb/__init__.py, uv.lock and frontend/package.json (and lock if it records the version), local gates, privacy, optional secret scan, then annotated tag vX.Y.Z on main, push, GitHub release from the changelog entry.

## Tasks

- T1 (S1-S3): CHANGELOG [1.1.0] entry from v1.0.0..main, version bumps, local gates and privacy checks; route: gentle-ai-worker; commit: pending.
- T2 (S3): merge to main, annotated tag v1.1.0, push, GitHub release; route: parent after user go-ahead; commit: n/a.
- T3 (S3): isolate release-gate tests from host terminal inventory and checkout prior sources; route: writer; commit: pending; validation partial.

## Log

- T3 decision: "Arreglar el aislamiento de los tests primero" before release.
  RED: capture service: 4 failed, 5 passed (foreign terminal inventory); library
  mission: 1 failed (unverified checkout prior sources); connected stdio: 1 failed
  (real terminal inventory at drive admission). GREEN: the three files together
  passed 78 tests, with 3 live tests deselected; Ruff passed. Pyright on the
  changed test files reported 113 errors on existing unrelated test code; it is
  not a clean gate for these files. The no-running-terminal host case was not
  physically tested, because controlling real MT5 processes is prohibited.

- T1 partial evidence: release notes and version references updated; T1 remains pending.
  `uv lock --check` passed; migration gate: 8 passed; public privacy: 14 passed;
  backend Ruff passed; Pyright: 0 errors; frontend lint passed with 3 warnings.
  The full backend suite timed out at 1,800 seconds around 35%, with five failures
  displayed before timeout and no final failure details or counts. uv runs used
  `UV_NO_SYNC=1`, `UV_NO_ENV_FILE=1`, and `UV_OFFLINE=1` to avoid dependency changes.
  Frontend test, build and browser gates remain unverified. Four already-pushed
  commits (4e82f6da, eb5067da, 12ee83c1, 46840b40) use a personal author address;
  the parent retains that release-checklist decision. Visual inspection of images
  05, 07, 08, 09 and 10 revealed no apparent account, broker-account or machine data.

- L1: "el tema de Releases funciona automaticamente o como?" / "CONSIDERAS necesario subir a 1.1.0? ..." / "ok acepto,,, ten en cuenta que acabamos de cambiar algunas cosas del frontend!!  http://localhost:5183,"
