# Archive Report: System A Driver CLI (`system-a-driver-cli`)

**Archived**: 2026-07-28 | **Change Name**: `system-a-driver-cli`
**Archive Location**: `openspec/changes/archive/2026-07-28-system-a-driver-cli/`
**Spec Promoted To**: `openspec/specs/orchestrator-cli-entrypoint/spec.md`

## Execution Summary

Change `system-a-driver-cli` is now COMPLETE, VERIFIED, and ARCHIVED. The capability `orchestrator-cli-entrypoint` — the production CLI entry point for `python -m rtb.orchestrator` that drives a single candidate through the research factory pipeline — has been fully planned, implemented, verified, and committed to main.

## Review & Verification Status

**Review Receipt**: lineage `review-system-a-driver-cli-r3`, state `approved`, gates `pre-commit` and `pre-push` both `allow`.
- Four bounded review lens passes ran (passes 1 and 3 were the final-approved lenses; pass 2 was orphaned mid-flight; pass 4 was confirmation)
- Found and fixed the same defect in three different places: refusal-ordering property asserted in code, design diagram, and module docstring
- All drifts reconciled; receipt is valid and content-bound

**Verification Report**: returned PARTIAL with 2 CRITICALs, both of which were stale SPEC TEXT (not code defects), both closed by commit `83627469`.
- C1: Spec R8 claimed the retryability hint is documented "in the launcher's own module docstring" — it was not, only in `bootstrap.py`. Fixed in code.
- C2: Spec R6 claimed fields "MUST be EXACTLY `PipelineOutcome`'s own fields" — but implementation (correctly) emits a superset. Spec text corrected.
- Both CRITICALs were VERIFIED as closed before archive; the spec text promoted here is the corrected version.

**Test Gates**: 3698 passed / 8 deselected, ruff clean, safety scan passes.

## Artifacts Archived

All SDD phase artifacts are now in `openspec/changes/archive/2026-07-28-system-a-driver-cli/`:

- **proposal.md** — Intent, scope, capabilities, approach, risks, dependencies, success criteria
- **design.md** — Technical approach, architecture decisions (D1–D10), data flow, file changes, interfaces, testing strategy, threat matrix
- **specs/** — Delta specification for the new `orchestrator-cli-entrypoint` capability (NEW capability, no modifications to existing ones)
  - `orchestrator-cli-entrypoint/spec.md` — 9 named requirements, each with GIVEN/WHEN/THEN scenarios
- **tasks.md** — 37 completed implementation tasks across 8 phases, organized as 3 chained PR work units (PR1a, PR1b, PR2)
- **verify-report.md** — Full verification matrix, 2 CRITICAL findings (both spec-text drifts, now closed), 6 WARNINGs, 3 SUGGESTIONs, task completion audit

## Spec Promotion

**New Capability**: `orchestrator-cli-entrypoint`

Promoted to `openspec/specs/orchestrator-cli-entrypoint/spec.md` (created fresh; this is the first and only capability named `orchestrator-cli-entrypoint`). The spec is a complete, standalone technical contract covering:

1. One candidate per invocation; resume is re-invocation
2. Refusal ordering: 8-step preflight sequence that ensures every detectable error precedes any database write
3. Entry-state validation before magic-number allocation (imported from driver, not restated)
4. Magic-number allocation: CLI-owned, unique by construction, with bounded retry on derived collisions
5. Pipeline config sourcing and canonical verification
6. Machine-legible outcome contract: one JSON document on stdout for every outcome (except argparse errors)
7. Exit-code taxonomy: 0=APPROVED, 1=FAILED, 2=argparse, 3=REJECTED_BY_GATE, 4=INCONCLUSIVE, 5=REFUSED
8. Retryability hint (best-effort, present only when INCONCLUSIVE, omitted otherwise)
9. Safety: research-mode-only, no new Capability, no trade symbols

**Spec Verification Against Code**:
- Exit codes: VERIFIED. `_EXIT_CODES` in code matches spec taxonomy exactly. ✓
- `retry_hint` field: VERIFIED. Present only when `kind == "INCONCLUSIVE"`, omitted (not null) otherwise. ✓
- Refusal ordering (8 steps): VERIFIED. Artifacts/usage composition (step 8) BEFORE magic-number allocation (step 9), per code and test assertions. ✓
- `strategy_id` derived: VERIFIED. `strategy_id` is read from `strategy_designs.design_json`, not from `--strategy-id` flag. ✓
- Entry-state constant: VERIFIED. Code reads `driver._ENTRY_STATES` at call time via `from rtb.orchestrator import driver`, never restates the list. ✓

**No Modified Capabilities**: `research-orchestrator-driver` remains governed by its own existing spec.

## Implementation Delivered

| Component | Location | Action | Status |
|---|---|---|---|
| Launcher CLI | `backend/src/rtb/orchestrator/__main__.py` | Create | ✓ Shipped |
| Bootstrap module | `backend/src/rtb/orchestrator/bootstrap.py` | Create | ✓ Shipped |
| Storage: Campaign lookup | `backend/src/rtb/storage/campaigns.py` | Add `get_by_row_id()` | ✓ Shipped |
| Storage: Strategy max magic | `backend/src/rtb/storage/repositories.py` | Add `max_magic_number()` | ✓ Shipped |
| Storage: Design by candidate | `backend/src/rtb/storage/strategy_designs.py` | Add `get_by_candidate()` | ✓ Shipped |
| Launcher tests | `backend/tests/test_orchestrator_launcher.py` | Create | ✓ Shipped (33 tests) |
| Bootstrap tests | `backend/tests/test_orchestrator_bootstrap.py` | Create | ✓ Shipped (36 tests) |
| Storage tests | `backend/tests/test_storage_{campaigns,repositories,strategy_designs}.py` | Extend | ✓ Shipped (7 new tests) |

**Total change scope**: ~1200–1500 authored lines (honest forecast), split across 3 chained PRs (PR1a, PR1b, PR2) to stay within review budgets. Merged to main in order.

## Task Completion

All 37 implementation tasks are checked ✓ in `tasks.md`. Task reconciliation:

- 1.1–1.4: Storage additions (SELECT-only, inert until used) with their unit tests
- 2.1–2.4: Config loader with closed `oos_criterion` registry
- 3.1–3.4: Identity resolution with bounded magic-number allocation
- 4.1–4.5: Artifacts/usage composition + outcome-to-JSON/exit mapping, with D9 edge-case test
- 5.1–5.5: CLI argparse surface with preflights + `guard.approve()` gate
- 6.1–6.4: Candidate/campaign/design resolution, read-only checks
- 7.1–7.5: Entry-state pre-check (import-driven, not restated), config verify-compare, magic-number ordering
- 8.1–8.6: Full pipeline dispatch, outcome emission, safety verification, implementation verification

## Known Open Items (Non-Blocking)

Per task instructions and review, these are documented as intentional and non-blocking:

1. **tasks.md phase sequence is deliberately stale** — Task 7.3 (identity write) appears before 8.1 (composition) in the phase list, reversing the actual call order. Left as-is because tasks.md is a completed work checklist archived with the change, not a living reference. The spec's numbered Refusal Ordering list is authoritative (item 6 entry-state, item 7 config, item 8 artifacts).

2. **Test coverage gaps documented in verification report** — Five CLI flags (`--magic-number`, `--max-attempts`, `--strategy-version`, `--tracking-root`, `--tick-pin-terminal-dir`) have zero launcher-level test coverage; their argparse-to-callee wiring is verified by reading only. `--magic-number` is the most significant gap (spec scenario R4/S3 "operator-supplied collision" is otherwise proven only at the resolve_strategy_identity level).

3. **Launcher proven against fakes only** — Every launcher test monkeypatches `run_candidate_pipeline()`. Real MetaEditor/backtest dispatch, real `put_once()` binding, and resume-from-`OUT_OF_SAMPLE_PASSED` remain gated behind a live MT5 research terminal (program-wide residual, predates this change).

4. **Transient backtest error subtype missing** — `rtb.tester.errors` has no `BacktestLaunchError` transient subtype mirroring `CompileLaunchError`, so the retryability hint is best-effort only (documented in both spec and code).

5. **Design diagram stale** — `design.md`'s Data Flow diagram shows config-file parse before `guard.approve()`; the implementation (correctly) parses after. Spec is authoritative; diagram lag is documented.

## Engram Artifact Record (for Traceability)

All SDD phase artifacts are persisted in Engram and can be recovered via:

| Topic Key | ID | Type | Status |
|---|---|---|---|
| `sdd/system-a-driver-cli/proposal` | 3461 | architecture | active |
| `sdd/system-a-driver-cli/spec` | 3463 | architecture | active |
| `sdd/system-a-driver-cli/design` | 3462 | decision | active (conflict note, now resolved) |
| `sdd/system-a-driver-cli/tasks` | 3465 | architecture | active |
| `sdd/system-a-driver-cli/verify-report` | 3467 | architecture | active |
| `sdd/system-a-driver-cli/review-receipt` | 3468 | architecture | active |
| `sdd/system-a-driver-cli/archive-report` | (this report) | architecture | saved at archive time |

## Cycle Completion

**SDD Cycle Status**: COMPLETE

1. ✓ Proposal: Approved by user/orchestrator
2. ✓ Specification: Delta spec written, verified against code, promoted to main specs registry
3. ✓ Design: Architecture decisions documented, all 10 decisions settled (D1–D10)
4. ✓ Tasks: 37 tasks planned, all executed, all checked in persisted artifact
5. ✓ Implementation: Shipped to main (PR chain PR1a → PR1b → PR2 merged in order)
6. ✓ Verification: PARTIAL (2 spec-text CRITICALs found and fixed in code, spec corrected, gates pass)
7. ✓ Review: Approved receipt on lineage `review-system-a-driver-cli-r3`, pre-commit and pre-push gates both `allow`
8. ✓ Archive: Change folder moved, spec promoted, archive report persisted

**What ships to production**: The capability `orchestrator-cli-entrypoint` is complete and merged to `main`. The operator (Claude Code) can now invoke `python -m rtb.orchestrator --candidate-id <id> --db <path> --registry <path> --terminal-id <id> --config <json> --symbol <sym> --period <tf>` to drive a single candidate through the research factory pipeline. The launcher is structurally safe (no trade capabilities, `audit_readonly` refused before any side effect), machine-legible (one JSON document on stdout), and resilient to common error modes (refusal ordering, entry-state validation, config binding verification).

**Remaining gated E2E work**: Real MetaEditor/backtest dispatch through the live research terminal. This gateway was already open when this change began and remains open for the orchestrator feature as a whole.

## Next Steps

- **None required** — Change is complete, verified, and archived.
- **Optional follow-ups** (not blocking): Add launcher-level test coverage for the five CLI flags (W3) and stderr assertions for the REFUSED outcome (W4), as noted in the verification report.

---

**Archived By**: sdd-archive executor  
**Artifact Store Mode**: hybrid (filesystem + Engram)  
**Date**: 2026-07-28  
**Git Branch**: main (merged from pr1a → pr1b → pr2 chain)
