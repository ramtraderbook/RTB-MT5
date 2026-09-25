# Consolidate deferred work

## Objective and authorization

Publish one project-wide deferred-work status register and persist its locator in Engram, as explicitly requested on 2026-09-25. Preserve source evidence and distinguish accepted work from deferred work, unresolved decisions, and historical closures.

## Problem and scope

Deferrals are spread across the author-intent D1-D5 register, design non-goals, the roadmap, results plans, and project memories. Historical deferrals must not reactivate completed or rejected work.

Authorized edits: this task document, `docs/DEFERRED_WORK.md`, and narrowly scoped authority/link updates in `docs/ROADMAP.md`, `docs/NON-GOALS.md`, `docs/plans/model1-is-results.md`, `odd/tasks/author-intent-confirmation.md`, and `odd/tasks/reusable-strategy-library.md`.

This work does not implement the separately approved percent-range, SPP-statistics, optimization-profile, or per-strategy Reports improvements. Joint-parameter robustness expansion remains a user decision. Monte Carlo enhancements remain deferred. Demo/live additions must complement the existing audit, not duplicate it or authorize automated trade decisions.

## Constraints and delivery

- Preserve all unrelated working-tree, index, runtime, database, and operational-agent state.
- Keep existing historical evidence; transfer current status authority rather than deleting source rationale.
- Use English for new technical documents and preserve the existing language of amended documents.
- No source/config changes, backtests, MT5, databases, remote operations, push, PR, or merge.
- Route: delegated direct; exploration covers more than four source documents and writing changes multiple non-trivial documents.
- Delivery strategy: ask-on-risk; forecast 250-350 authored changed lines, one coherent documentation work unit, no PR requested.
- Working branch: existing `feat/auto-register-final-results`; do not switch a shared worktree. Capture the actual pre-commit boundary before committing only owned paths.
- RDD: enabled by global preference; use native assessment of the exact documentation work unit, never accumulated unrelated branch history. Do not enable/disable the mode.
- TDD: disabled in `openspec/config.yaml:53`; configured runner is `./.venv/Scripts/python.exe -m pytest -q`. Runtime tests are not applicable to this passive documentation-only work; structural checks are the required evidence.

## Work unit

- [x] T1 — Publish the canonical status register, transfer conflicting live-register authority, reconcile approved versus deferred scope, validate links/statuses, persist the full task mirror and canonical locator, and create a scoped Conventional Commit.
  - Route: delegated; preparation and multi-document writing triggers. Parent closure is a mechanical one-file evidence update after resolving the native scope declaration.
  - Acceptance: stable D1-D5 IDs and rationale survive; current accepted profile/SPP work is not deferred; joint expansion is pending; historical closures and uncertain items are explicitly separated.
  - Checks: structural readback, internal/relative link validation, source/status reconciliation, scoped whitespace/diff review, exact commit membership, native review applicability.

## Evidence and progress

- Read-only exploration completed through Orca task `task_8675c6793b53`; report `msg_212749347671` identifies source locations and contradictions.
- No project-wide deferred register was found in that bounded inventory; `docs/DEFERRED_WORK.md` is the selected canonical locator.
- Engram MCP mutation is ambiguous across active sessions. The documented independent `engram save ... --project rtb-mt5` route succeeded for approved-scope observation #9168 without supplying or inventing a session ID.
- Initial full task mirror #9170 was retrieved and matched this file before editing; topic `odd/consolidate-deferred-work/tasks`.
- Drafted the canonical register and narrowly scoped source/authority reconciliation across the seven authorized paths; no runtime behavior changed.
- Skill resolution: `paths-injected`; loaded the supplied cognitive-doc-design and work-unit-commits skills.
- Source inspection and task config agree on `strict_tdd: false`; functional/runtime tests are **N/A** for passive documentation.
- Structural readback and status/source reconciliation passed: 48 unique status IDs, full D1-D5 rationale, approved A1 distinct from pending P1/P2, and historical/uncertain records separated. Introduced relative links and the D1-D5 heading anchor were checked; the untracked activation record remains an explicitly local source, not a broken committed link.
- Scoped `git diff --check` passed. Existing Git LF-to-CRLF notices are disclosed, not suppressed; no source-mutating formatter was run.
- Canonical locator/role saved and fully retrieved as #9171 under `architecture/deferred-work-source`; task mirror #9170 and author-intent mirror #8997 read back in full. Native PowerShell quoting initially dropped two quotation marks in #8997; corrected the CLI argument and confirmed exact LF-normalized full-content equality before delivery.
- Content commit: `3cda271ac5dee32937ac635bdad4fc2f3bb703ae` (`docs: consolidate deferred-work status`), exactly seven authorized paths, 273 additions and 15 deletions. All 22 introduced links/anchors and commit membership passed.
- Initial native assessment was unassessable because unrelated untracked files lacked a declaration. Parent obtained the native inventory and explicitly excluded them; none were modified or included.
- Native content result: low risk, `non_executable_only`, no reviewer lenses, lineage `review-3f7bb817ec774c33`. The provider closed the review approved; its exact acknowledgement returned `acknowledged`, followed by terminal `target_already_acknowledged`. No additional gate receipt or runtime PASS is claimed.
- Content delivery completed; final bookkeeping commit and its separate assessment are recorded in Engram delivery topic `odd/consolidate-deferred-work/delivery` to avoid a self-referential commit ID in this file.
- Initial branch boundary: `f5471571cfab7213c232a9b2c264ed813988dabd`; index empty, unrelated untracked files preserved. Recheck the actual boundary and owned-file hashes immediately before delivery.

## Next step and rollback

The canonical register is available at `docs/DEFERRED_WORK.md` and its locator is persisted in #9171. Await the user's decision on expanded joint-parameter robustness before treating P1 as approved or deferred; the other approved enhancements remain unimplemented by this documentation work. Reverting only the owned documentation changes restores previous navigation/status ownership without changing runtime behavior or evidence.
