# Tasks: Declared Non-Goals Registry

## 1. Verify before declaring

- [x] 1.1 Check each of the five claims against the source, not the prose
      that asserts it (results table in `proposal.md`). All five TRUE.
- [x] 1.2 Confirm none of the five is currently pinned by a test, so
      Decision 2 describes the existing state rather than changing it.

## 2. Canonical register

- [x] 2.1 Write `docs/NON-GOALS.md`: reading rules, one entry per
      non-goal (not built / where the behavior lives / why deliberate /
      what would reopen it / also declared in), and maintenance rules for
      adding, retiring, and correcting entries.
- [x] 2.2 State explicitly that entries are decision records, not
      invariants, and that the safety invariant is the opposite kind of
      statement — so the two are never modelled on each other.

## 3. Spec registry deltas

- [x] 3.1 `web-api`: add "Declared v1 Scope Boundaries" covering
      pagination, the IPv6 allow-list entry, and 5xx terminal
      attribution, including the bind-address/allow-list coupling.
- [x] 3.2 `experiment-tracking`: add "Declared Scope Boundary — Re-Log
      Deduplication", including the `rtb.run_hash` preservation clause
      that keeps the omission cheap to reverse.
- [x] 3.3 `portfolio-selection`: add "Declared Scope Boundary — Not a
      Live Portfolio Pipeline", pinning the honest rationale and
      restating that advisory-only weights are NOT a non-goal.
- [x] 3.4 Confirm `storage-list-queries` already declares the pagination
      boundary at the repository layer; add no delta for it.

## 4. Pointers

- [x] 4.1 `docs/ROADMAP.md`: add a pointer to the register at each of the
      three existing deferral blocks, keeping the dated prose intact.
- [x] 4.2 `CLAUDE.md`: add a short pointer so the register is reachable
      from the file every session reads first.

## 5. Evidence

- [x] 5.1 Full backend suite green (docs/spec-only change — the gate is
      that nothing regressed).
- [x] 5.2 `ruff check` clean.
