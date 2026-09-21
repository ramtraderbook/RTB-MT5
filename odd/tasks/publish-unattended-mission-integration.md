# Publish Unattended Mission Integration

## Objective

Publish the verified unattended-mission production integration as reviewable commits while preserving all operational state and excluding generated evidence, databases, backups, logs, local settings, pilot inputs, and deferred work.

## Authorized outcome

- Create a publication branch from current `main`.
- Commit reusable code, tests, migrations, runner, and directly relevant operator documentation by cohesive work unit.
- Push the publication branch to `origin`.
- Do not create a pull request without a separately confirmed approved issue.

## Exclusions

- `backend/var/**`, databases, WAL files, backups, reports, evidence, logs, and generated results.
- `frontend/test-results/**`, `NUL`, `.pi/settings.json`, active bindings, and machine-local state.
- Strategy-specific operational declarations and historical pilot plans unless required by the reusable implementation.
- ODD task records and deferred/unrelated work.

## Tasks

- [x] Map the exact reusable candidate and assign files/hunks to cohesive commits.
- [x] Create the publication branch and stage only explicit paths for each work unit.
- [x] Verify each staged work unit and commit with its tests and documentation.
- [x] Verify the complete committed branch and confirm excluded artifacts remain untracked or unstaged.
- [x] Push the branch and report commit hashes, remote synchronization, and retained exclusions.
