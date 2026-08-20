# Archive Report: storage-nonpositive-rowid-detection

- **Schema:** `gentle-ai.sdd-archive/v1`
- **Change:** `storage-nonpositive-rowid-detection`
- **Archived:** `2026-08-20`
- **Artifact store:** OpenSpec (repository-local)
- **Status:** Archived; SDD cycle complete

## Final State

This change is an audit-only change. The final verification authority reports PASS WITH WARNINGS with zero blockers and zero critical findings: requirements `1/1`, scenarios `5/5`, and all `21/21` task checkboxes checked. Of those, `20` are completed in-scope audit implementation and verification tasks; task `5.1` is a separately completed external migration-028 follow-up. The focused rowid-audit suite passed `10` tests; the full suite passed `6084` tests with `10` deselected; and Ruff passed. Evidence revision: `sha256:1e402f1b39593bccfe1240d4f4b19dbab5cbcb0ef67af532da2ce3ca711eed24`.

The warnings are limited to use of the shared main-worktree `.venv` from this isolated worktree and `1629` known dependency deprecation warnings. No implementation blocker or critical verification finding remained. Receipt-driven development was globally off, so `reviewGate` was structurally absent and ordinary repository policy governed archival; no review artifacts were required or created.

Migration 028 was implemented later under `close-priority-backlog-1-6`. Task `5.1` records that separately completed external follow-up, so it remains in the `21/21` checked total but is not counted as implementation belonging to this audit-only change. It is retained here only as final-state context proving that the repair exists and does not change the original scope or evidence attribution.

## Spec Synchronization

The delta in `openspec/changes/storage-nonpositive-rowid-detection/specs/storage-migration-attestation/spec.md` added one requirement, `Non-positive Rowid Audit Is Explicit, Derived, and Fail-Closed`, to the existing source-of-truth spec at `openspec/specs/storage-migration-attestation/spec.md`. Existing requirements were preserved.

Spec-sync structural readback used native `diff -r`; the output was empty and exited successfully:

```text
--- diff -r (spec sync structural readback) ---
diff_exit=0
```

## Archive Move

The complete change folder was moved mechanically to:

`openspec/changes/archive/2026-08-20-storage-nonpositive-rowid-detection/`

A pre-move recursive snapshot was taken before the move. The source folder was absent after the move. Native `diff -r` against that snapshot produced no differences:

```text
--- diff -r (archive move structural readback) ---
diff_exit=0
```

## Archived Contents

- `proposal.md`
- `specs/storage-migration-attestation/spec.md`
- `design.md`
- `tasks.md` (`21/21` checked)
- `verify-report.md`
- `archive-report.md` (this terminal report, written after the pre-move comparison)

## Verification Evidence

- Focused: `backend/tests/test_storage_rowid_audit.py` — `10 passed in 2.87s`.
- Full: `6084 passed, 10 deselected`; known warnings only.
- Lint: `C:\Users\Administrator\Desktop\RTB-MT5\.venv\Scripts\python.exe -m ruff check backend/src backend/tests` — all checks passed.
- Verification report: `verify-report.md`, verdict `PASS WITH WARNINGS`.

## Closure

Delta specifications are synchronized, the active change directory no longer exists, all archived tasks are checked, and the archived audit trail preserves the final audit-only scope and later migration-028 context distinction.