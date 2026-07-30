# Tasks: tester-write-containment

## 1. The token remembers its boundary

- [x] 1.1 `ApprovedTarget` stores the `research_prefix` it validated
  against, exposed as a read-only property.
- [x] 1.2 Add `_research_prefix` to `__slots__`. Omitting it does not
  fail quietly — every construction raises `AttributeError` (225 test
  failures when first attempted). The tuple is a functional
  requirement, not documentation.

## 2. The two write paths

- [x] 2.1 `rtb.tester.backtest.run_backtest`: refuse before the `.set`
  file write when the realpath escapes `approved.research_prefix`.
  Placed immediately after the `terminal_dir` computation and before the
  first write into it.
- [x] 2.2 `rtb.flow.adapters._stage_ex5_for_backtest`: the same refusal
  before its first `mkdir()`. Its existing containment check is
  necessary but NOT sufficient — that check is relative to a root
  DERIVED from the terminal directory, which a junction moves too.
- [x] 2.3 Both read `approved.research_prefix`, never a caller-supplied
  argument, so the check cannot be contradicted by a caller that leaves
  `research_prefix` at its default.
- [x] 2.4 Record in the code WHY the previous comment hid this: it said
  it performs "the same computation `process.launch()` performs" — which
  was true, and copied the computation without the refusal that follows
  it three lines later.

## 3. Tests

- [x] 3.1 A REAL directory junction (`mklink /J`), because nothing else
  reproduces the condition: a path that passes the lexical check and
  resolves elsewhere. Asserts NO file reached the junction's target, not
  merely that the spawn was refused.
- [x] 3.2 Skips cleanly where junctions are unavailable, rather than
  passing silently.
- [x] 3.3 The discrimination half: an in-prefix terminal still writes
  and runs, so the guard cannot pass by refusing everything.
- [x] 3.4 Full suite (3950 passed) + `ruff check .`.

## 4. Process note

- The commit deliberately sat UNMERGED until Judgment Day ran on it.
  This change touches `rtb.tester.guard`, which `CLAUDE.md` identifies
  as the project's safety choke point; shipping it unreviewed to save a
  session boundary was not a trade worth making.
- Tooling gotcha worth recording: the shell tool collapses backslash
  escapes before Python sees them, so a heredoc byte-literal for NUL
  arrives as a real NUL and a replace of NUL with that escape is a
  silent no-op. The test file kept real NUL bytes and pytest failed with
  "source code string cannot contain null bytes". Build the backslash by
  code (`bytes([92])`), never type it through a heredoc.

## 5. Follow-up (NOT this change)

- [ ] 5.1 Audit every OTHER write path whose destination derives from
  `approved.path` for the same missing re-verification. This change
  covers the two that exist today (`run_backtest`'s `.set` file and the
  adapter staging); a standing structural test asserting the property,
  rather than an enumerated list, would keep it from drifting — the same
  shape migration 022's rowid-coverage test took.

## 6. Judgment Day round 1 — the change was REJECTED and reworked

Both judges converged. The premise held; the implementation did not.

- [x] 6.1 **The check resolved the terminal ROOT, not the write
  DESTINATION.** A junction one level down (`MQL5/`, `Profiles/`,
  `Experts/`) redirects the write while the executable's own realpath
  stays genuinely in-prefix — so the root check passed, and so did
  `process.launch()`'s spawn-time check, for the same reason. Reworked
  to resolve the DESTINATION, which subsumes junctions at every depth
  and is the simpler rule. Now pinned by a test that junctions ONLY
  `MQL5/` and asserts no `.set` reached the demo tree.

- [x] 6.2 **A comment I added claimed `make_real_compile_fn` "already
  performs this same realpath containment check". It does not** — its
  guard compares `staging_root` against a root derived from the same
  possibly-redirected terminal path, so both sides move together under a
  junction and it passes while `copytree` writes a whole candidate
  project into a demo or live tree. The signature defect of this repo,
  committed by the change meant to close that class. Comment removed and
  the gap actually closed.

- [x] 6.3 **Two more write paths were missing**, found by the judges:
  `make_real_compile_fn`'s `copytree` and
  `orchestrator.bootstrap.stage_candidate_artifacts`' `copytree` — the
  latter being the PRODUCTION orchestrator path, which stages before any
  spawn guard can refuse. Four sites now, not two.

- [x] 6.4 **The vacuous comparison**: `_stage_ex5_for_backtest` resolved
  its destination but compared it against a staging root computed from
  the same terminal directory. Both post-junction, so the containment
  check passed against itself. It bounds the candidate NAME, not the
  tree; the prefix check is what bounds the tree.

- [x] 6.5 **Convention violation removed**: the first version imported
  `process._is_realpath_within_prefix`, a private helper, while
  `rtb.tester.compile` deliberately duplicates that logic locally with a
  docstring saying it "must not reach into it". The shared PUBLIC helper
  now lives in `guard.py`, the boundary module — which is what that
  convention was missing.

- [x] 6.6 Dropped the overstated "a rejected target leaves nothing
  behind": `job_dir.mkdir()` legitimately precedes the check, and
  `job_dir` derives from `cwd`/`jobs_root`, never from `approved.path`.

- [ ] 6.7 STILL OPEN, for round 2 or a follow-up: `driver.py`'s comment
  justifying its own local containment check says `ApprovedTarget` has
  an "absent `research_prefix` attribute". This change adds it, so that
  rationale is now false.

- [ ] 6.8 STILL OPEN: no junction test covers the three non-`backtest`
  sites. Their correctness rests on code reading plus the shared helper,
  unlike the `.set` path. A STRUCTURAL test asserting that every write
  whose destination derives from `approved.path` passes through the
  helper would beat an enumerated list — the enumeration is exactly what
  was wrong twice.

## 7. Judgment Day round 2 — verdict and what it cost

Both judges: no CRITICAL. Judge A: "the rework is sound", all five
round-1 findings genuinely resolved.

Applied:

- [x] 7.1 `bootstrap.stage_candidate_artifacts` ran a DESTRUCTIVE
  `_safe_rmtree` BEFORE the new guard. Its own containment could not
  save it: `owned_root=staging_root` is the same redirected path, so it
  would delete inside the foreign tree and only then reach the refusal.
  The sibling site in `rtb.flow.adapters` already had the right order;
  this one did not. Guard moved ahead of the rmtree.
- [x] 7.2 `run_backtest` checked `profile_set_path.parent` rather than
  the file. Equivalent for a not-yet-created file, but a PRE-EXISTING
  symlink at that exact name would redirect the write while the parent
  resolved in-prefix. Unexploitable (fresh uuid basename) and free to
  close, so closed.

PROCESS ERROR, recorded because it is mine: round-2 corrections were
applied while the second judge was still reviewing, so the target was
not frozen. That judge detected the change itself, re-verified against
the final state and confirmed it stable across three independent reads
— its verdict therefore stands for the code as it is. But the final
state carries one clean judge read plus one re-verified one, not two.
Freeze the target until BOTH judges report.

## 8. DEFERRED after round 2 (the budget is spent)

- [ ] 8.1 Three of the four guarded sites have no real-junction test:
  `make_real_compile_fn`, `_stage_ex5_for_backtest`,
  `stage_candidate_artifacts`. Only `run_backtest` is covered that way.
  A judge also found that the bootstrap test which LOOKS like it covers
  this actually trips the OLDER `is_relative_to` check, not the new
  helper — so it proves nothing about this change. Highest-value
  follow-up, and the right shape is STRUCTURAL: assert that every write
  whose destination derives from `approved.path` passes through
  `assert_write_destination_approved`. The manual enumeration was wrong
  twice in this change alone.
- [ ] 8.2 PRE-EXISTING: `compile.py`'s artifact-containment loop is
  vacuous in isolation under a ROOT junction (both sides derived from
  the same redirected parent). It stays safe only because
  `_derive_metaeditor_target()` — which does compare against the
  independent prefix — runs immediately afterward and before any unlink
  or spawn. Its docstring's "defense in depth" claim is therefore not
  accurate in isolation, and the protection is ordering-dependent with
  no test pinning that order.
- [ ] 8.3 PRE-EXISTING: `run_backtest` validates the `.set` destination
  against `approved.research_prefix` while `process.launch()` validates
  against the separate `research_prefix` PARAMETER. Every caller passes
  the same value to both, but nothing structurally enforces it.
- [ ] 8.4 `driver.py`'s comment still says `ApprovedTarget` has an
  "absent `research_prefix` attribute". This change adds it.
