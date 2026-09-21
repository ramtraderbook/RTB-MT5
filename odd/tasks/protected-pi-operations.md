# Protected Pi Operations

## Outcome

Complete the operations available from ordinary protected Pi without weakening the research boundary:

- prepare a professional profile and campaign declarations through a controlled public route that reuses existing backend authority and does not create or launch a campaign;
- run only explicitly allowlisted verification commands during scoped maintenance, without enabling arbitrary shell execution;
- prove both routes from ordinary Pi while preserving research mode as the default.

## Constraints

- Do not read, modify, recover, or bind `config/active-research.json`.
- Do not create or launch campaigns, MT5, MetaEditor, tester jobs, or OOS work.
- Do not enable arbitrary commands, shell parsing, or user-supplied executables.
- Do not commit, push, install dependencies, restart services, or modify files outside the authorized surfaces.
- Reuse existing backend profile-preparation authority; do not duplicate campaign or profile business logic in the Pi extension.
- Preserve explicit, task-scoped maintenance approval and automatic return to research mode.

## TDD

Strict regression-first TDD under the repository convention.

Runner:

```text
./.venv/Scripts/python.exe -m pytest -q backend/tests/test_research_session_boundary.py
```

Additional checks:

```text
./.venv/Scripts/python.exe -m ruff check backend/tests/test_research_session_boundary.py
node --check scripts/research_boundary.mjs
```

## Tasks

- [ ] **T1 — Reproduce missing protected operations.** Add focused failing tests proving ordinary Pi lacks the controlled profile-preparation route and maintenance lacks bounded verification execution.
- [ ] **T2 — Implement controlled routes.** Reuse the existing backend profile-only authority and add exact allowlisted, shell-free verification execution gated by scoped maintenance.
- [ ] **T3 — Prove normal-Pi boundaries.** Verify research remains default, arbitrary commands remain blocked, approval scope is enforced, profile preparation creates no campaign, and neither route touches the active binding or launches MT5.
- [ ] **T4 — Document and consolidate evidence.** Update the operator guide and save the final implementation and verification report in Engram.

## Current status — deferred and pending verification

The project is now in an explicit stabilization and program-maintenance stage. The local Pi edit safeguard is paused with the native project exclusion `-extensions/rtb-boundary.ts` in `.pi/settings.json`, so normal Pi can make requested corrections and run existing project checks without repeated guard approvals. The pause does not authorize unrelated refactors, indiscriminate changes, weaker economic criteria, campaigns, live operations, historical-data mutation, foreign-process control, publication, or OS/global configuration changes. Model1 remains exploratory and Model4 remains decisive for revalidation and final OOS.

This protected-operation draft is preserved but deferred. The parent Pi session previously received scoped authority; two isolated writers made zero edits, and the operator authorized a one-time inline bootstrap. Tests, extension wiring, and operator guidance were drafted, but no RED, GREEN, syntax, lint, reload, or runtime evidence was observed. Every task remains unchecked; Engram **#8617/#8618** are checkpoints, not approval or completion evidence.

Reactivation requires a future explicit user decision and must never happen automatically or depend on promising zero errors. Remove only `-extensions/rtb-boundary.ts` from `.pi/settings.json`, preserve every other setting/extension entry, and run `/reload`. Optional `-e` launchers are outside the normal stabilization path.
