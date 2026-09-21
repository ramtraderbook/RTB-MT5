# Publish General Strategy Improvements

## Objective

Separate, verify, and commit the reusable program improvements discovered through the XAUUSD validation without committing operational evidence, backups, generated results, or unrelated work. Push remains blocked until explicit user authorization.

## Scope

- Native zero-axis fixed-plan funnel support and honest search accounting.
- Persisted `StrategyDesign` tester-input binding for authoring verification.
- Generic audited post-fill bracket behavior, static enforcement, diagnostics, and tests.
- Isolated GET-only results viewer and explicit outcome interpretation.
- Relevant tests and documentation only.

## Exclusions

- `backend/var/**`, databases, reports, generation workspaces, evidence, logs, and runtime sidecars.
- Campaign/profile/pipeline/strategy operational declarations under `config/` unless a file is proven to be a reusable checked-in example rather than run-specific input.
- EURUSD pilot plans, backups, `NUL`, `frontend/test-results/`, active bindings, and unrelated frontend shell work.
- Commit attribution, push, PR, or release without separate authorization.

## Tasks

- [x] Map exact HEAD diffs and assign owned hunks to cohesive work units.
- [x] Prove fixed and parameterized strategies share the same general paths.
- [x] Run focused and aggregate verification on the exact staged candidate.
- [x] Commit each work unit with code, tests, and relevant documentation together.
- [x] Report commit hashes and leave push pending explicit authorization.

## Publication record

- `2c44593f` — `fix(flow): bind registered inputs in authoring runs`
- `7b2a0a5e` — `feat(optimization): support native fixed-plan funnels`
- `fd98e7a6` — `feat(kernel): finalize brackets from confirmed fills`
- `22bf216e` — `test(kernel): add gated post-fill bracket probe`
- `671acbd9` — `feat(api): add isolated read-only results viewer`
- `215e5c25` — `feat(cli): launch isolated results viewer`
- `a7fb3994` — `feat(frontend): interpret archived campaign outcomes`
- `5a44bede` — `test(flow): update authoring callback fixtures`

The committed range contains only reusable program code, tests, and operator
documentation. Operational evidence, strategy-specific fixtures/configuration,
backups, generated results, ODD records, and unrelated work remain uncommitted.
No push was performed.

## Verification outcome

Focused staged gates passed for every commit. A clean `git archive HEAD` run
verified 7,903 backend tests before three process-inventory tests encountered
transient malformed PowerShell JSON; all three passed immediately when rerun
against the same archived bytes. Two storage-resilience tests remain a known
baseline failure and were reproduced unchanged on base commit `7ce95554`.
Full frontend verification passed: 45 files / 618 tests, lint exit 0 with four
pre-existing warnings, and production build. Repository-wide Ruff passed.

## Verification contract

- Backend: pinned Python 3.14 venv; `pytest` focused scopes and applicable aggregate scope; `ruff check`; `git diff --check`.
- Frontend viewer: focused Vitest tests, lint, and production build where applicable.
- Before every commit: inspect the exact staged diff and run checks against those bytes.
- After all commits: verify clean separation while preserving every excluded working-tree change.
