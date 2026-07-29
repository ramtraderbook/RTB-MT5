# Archive Report: tickdata-owned-walk-classification

**Date**: 2026-07-27  
**Status**: ARCHIVED AND CLOSED  
**Executive Summary**: Closed two disclosed residuals (F1: non-regular files not refused; F2: DT_UNKNOWN directory misclassification) in `rtb.tester.tickdata` by replacing stdlib helpers with owned `os.scandir()` stack walk using positive allowlist classification, eliminating fingerprintweaknesses disclosed in campaign-tick-data-pinning.

## Scope Delivered

### Specifications Modified

**MODIFIED: `openspec/specs/campaign-tick-data-pinning/spec.md`** — Requirement updated
- Requirement: Snapshotting Fails Closed, Never Silently Under-Covers
  - Added explicit lstat classification rule to positive allowlist (directory or regular file only; everything else refused)
  - Added requirement that classification happen via module's own lstat, not delegated to helpers that swallow errors into False returns
  - Added requirement that refusals apply anywhere under bases/, not only under symbol-matching parents
  - Added requirement that directory listing failures be drained inside error handler (iterator mid-advance failures caught)
  - Added scenarios: non-regular file refused, unclassifiable entry refused, DT_UNKNOWN directory handled correctly, reparse point refused, ordinary tree unaffected, mid-listing failure refused

### Implementation Verified

| Component | Location | Verification |
|-----------|----------|--------------|
| Walk replacement | `backend/src/rtb/tester/tickdata.py` | os.walk(..., onerror=...) replaced with explicit LIFO stack using os.scandir(); entry list materialized INSIDE try block; classification from entry.stat(follow_symlinks=False) |
| Classification rule | `backend/src/rtb/tester/tickdata.py` | _REPARSE_TAG_NAME_SURROGATE_MASK = 0x20000000 defined; rule: lstat→OSError(REFUSE), name-surrogate-reparse(REFUSE), S_ISLNK(REFUSE), S_ISDIR(descend), S_ISREG(candidate), else(REFUSE) |
| Link refusal helper | `backend/src/rtb/tester/tickdata.py` | _refuse_if_name_surrogate_or_symlink() factored to share link-check logic between root and loop (FIX 2: prevents drift between root/loop classification) |
| Root check | `backend/src/rtb/tester/tickdata.py` | bases_dir now classified via module's own os.lstat() and _refuse_if_name_surrogate_or_symlink(), not Path.is_dir()/is_symlink()/is_junction() |
| Error types | `backend/src/rtb/tester/errors.py` | TickDataUnavailableError docstring updated to state positive allowlist rule |
| Docstring honesty pass | `backend/src/rtb/tester/tickdata.py` | snapshot_tick_dataset() RESIDUAL note rewritten: DT_UNKNOWN sliver CLOSED; lstat-then-open TOCTOU residual documented with both halves (VANISH/UNREADABLE absorbed, SWAP not detected); hardlink residual restated as provenance caveat not under-coverage channel |
| Design update | `openspec/changes/campaign-tick-data-pinning/design.md` | § 2.4 "Second disclosed residual" paragraph replaced with pointer to this change (tickdata-owned-walk-classification) rather than deleting history |

### Artifacts Archive Contents

- proposal.md — Closes two follow-ups from campaign-tick-data-pinning; names single root cause (stdlib helpers swallowing errors); explains why positive allowlist beats enumeration
- design.md — 4 sections covering classification rule (with § 1.1 explaining why name-surrogate-bit replaces is_junction(), why "non-zero" was wrong Judgment Day round 1 fix, why positive allowlist not blocklist, why refusal applies everywhere), traversal using explicit stack (with termination via ENAMETOOLONG not new gap), honesty pass (closing DT_UNKNOWN disclosures, restating hardlink caveat), and TOCTOU residual after change
- tasks.md — 5 delivery sections: owned walk (8 tasks including deletion of os.walk and _raise_on_walk_error), honesty pass (5 tasks updating docstrings and § 2.4 cross-reference), tests (6 tests covering FIFO, OSError, DT_UNKNOWN, reparse tag, mid-listing failure, behaviour preservation; note on coordinator-directed re-pointing of pre-existing test), delivery gate (4 benchmarks: full pytest GREEN, ruff clean, 32 passed on tickdata tests, control-proved regression vectors 3.1/3.2), Judgment Day round 1 (5 confirmed fixes + coordinator-directed test correction, all applied)
- specs/ directory with one capability: campaign-tick-data-pinning (1 modified requirement with 6 scenarios replacing the original simpler version)

## Critical Literals Verified

**Reparse tag mask**: `_REPARSE_TAG_NAME_SURROGATE_MASK = 0x20000000` confirmed (Microsoft's IsReparseTagNameSurrogate bit).

**Classification rule order** (verified in tickdata.py):
1. `entry.stat(follow_symlinks=False)` — lstat; OSError → REFUSE
2. `getattr(st, "st_reparse_tag", 0) & _REPARSE_TAG_NAME_SURROGATE_MASK` → REFUSE
3. `stat.S_ISLNK(st.st_mode)` → REFUSE
4. `stat.S_ISDIR(st.st_mode)` → descend (push to stack)
5. `stat.S_ISREG(st.st_mode)` → candidate (hash if parent-name matches)
6. else → REFUSE

**Test count**: 36 passed zero skips on test_tester_tickdata.py (post-Judgment Day fixes).

## Judgment Day Round 1 Fixes Applied

| Fix | Judges | Issue | Resolution |
|-----|--------|-------|------------|
| FIX 1 | both | Refusing ANY non-zero reparse tag refused Windows storage filters (DEDUP, WOF, cloud placeholders) | Changed to name-surrogate-bit check; design.md § 1.1 corrected; tests added for accept (0x80000013) and refuse (0xA0000003) cases |
| FIX 2 | both | Root used stdlib helpers (drift from loop's owned lstat rule) | Factored _refuse_if_name_surrogate_or_symlink() called by both root and loop; errors.py docstring updated; tests for bases_dir reparse tag and lstat OSError |
| FIX 3 | one | TOCTOU "Residual" para understated (only said VANISH, not SWAP) | Text expanded to state both halves: VANISH/UNREADABLE absorbed, SWAP not detected |
| FIX 4 | one | Termination "No cycle guard needed" incomplete (didn't cover POSIX bind mount) | Corrected to state real termination: lengthening path eventually fails os.scandir() with ENAMETOOLONG |
| FIX 5 | one | _FakeDirEntry had dead code (follow_symlinks args ignored) | Deleted unused methods; docstring rewritten to expose only .path and .stat(follow_symlinks=...) |
| Coordinator fix | coord | Pre-existing test test_nonzero_reparse_tag_refuses_even_when_neither_symlink_nor_junction coupled to old premise | Confirmed test was from THIS change's previous round (not pre-existing); repurposed as test_unknown_tag_carrying_the_name_surrogate_bit_still_refuses; docstring records both the error and the correction |

## Delivery Model

**Review Authority**: Judgment Day (blind dual review) — appropriate for fidelity/completeness surface + already-found defects. Applying model excluded from panel.

**Delivery Strategy**: Single unit — F1 and F2 are one root cause. Splitting would leave directory misclassification gap open.

**Post-Apply Fixes**: One bounded correction round (§ 5.1-5.6, full delivery gate re-run, 3517 passed / 7 deselected, ruff clean, 36 tests passed).

## Behaviour Preservation

Existing determinism, layout, symbol-matching, and fail-closed tests MUST pass UNMODIFIED per task 3.6. On a tree of ordinary directories and ordinary regular files, matched file set, canonical JSON, and digest are IDENTICAL to pre-change behavior (correctness argument: existing tests prove it).

## Residuals Documented (Honesty Pass § 3)

1. **DT_UNKNOWN sliver** — NOW CLOSED (was: filesystem returns entries without type info; real subdirectory could be misclassified as file; now: module's own lstat classifies positively)
2. **Hardlink detection** — REMAINS UNDETECTABLE but restated: cannot hide bytes from fingerprint (bytes at found path hashed regardless); provenance caveat not under-coverage channel
3. **TOCTOU lstat-then-open race** — PARTIALLY ABSORBED: VANISH/UNREADABLE caught by _hash_streamed() OSError handler; SWAP not detected (both path.stat() and path.open() follow the symlink; acceptable without holding handle open across walk or O_NOFOLLOW on Windows)

## Cross-Change Dependency Notes

This change MODIFIES a capability (campaign-tick-data-pinning) created by the immediately-preceding change (campaign-tick-data-pinning, same date 2026-07-27 16:44 vs 18:11). Must be archived in order: change 1 first, then change 2.

Both changes landed on 2026-07-27. Change 1 closes "tick data pinned per campaign" (last non-E2E deferred item). Change 2 closes two disclosed gaps in the implementation that change 1 documented as open.

Design.md § 3 cross-reference: updates openspec/changes/campaign-tick-data-pinning/design.md § 2.4 "Second disclosed residual" paragraph (now false, points here instead of deleting history).

---

**Archived by**: SDD Archive Executor (hybrid mode)  
**Execution date**: 2026-07-28 (changes landed 2026-07-27)  
**Artifact store mode**: hybrid (filesystem + Engram persistence)  
**Spec merged into**: openspec/specs/campaign-tick-data-pinning/spec.md (one requirement modified via delta)  
**No schema changes** — tickdata.py module changes only, no migration 021 or higher
