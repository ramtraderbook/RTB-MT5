# Tasks: Restart-Safe Backtest Report Detection

## 1. The wait

- [x] 1.1 Add `import time` to `rtb.tester.backtest` (legal under the
      structural guard, which forbids `subprocess`/exe-literals/`ctypes`
      but not `time`).
- [x] 1.2 Add `DEFAULT_REPORT_WAIT_SECONDS = 45.0` and
      `REPORT_WAIT_POLL_SECONDS = 1.0`, both exported, both carrying the
      measured-timeline rationale and an explicit statement that the
      bound is a judgement rather than a derivation.
- [x] 1.3 Add `_size_or_none()` — stat size or `None`, collapsing
      "absent" and "cannot look" deliberately, with a note on why that
      is not the swallowed-`OSError` hazard here.
- [x] 1.4 Add `_await_report()` mirroring
      `process._wait_for_own_pid_to_free()`: `time.monotonic()` deadline,
      `time.sleep()` between samples, both via live module-attribute
      lookup so tests can monkeypatch.
- [x] 1.5 Fast path: a report present on the first look is returned with
      no sampling and no sleep, because `process.launch()` already waited
      for the writer to exit.
- [x] 1.6 Slow path: require two consecutive samples agreeing on the
      same non-zero size before returning.
- [x] 1.7 Add the `report_wait_seconds` parameter, defaulted, and call
      `_await_report()` at the former one-shot check.
- [x] 1.8 Update the failure message to name the bound.

## 2. Documentation of behaviour

- [x] 2.1 Update `run_backtest()`'s docstring — what the parameter is,
      why it exists, that it only delays failures, and that `0` restores
      the one-shot check.
- [x] 2.2 Update the module docstring's flow item 6, which described the
      verification as a single look.

## 3. Tests

- [x] 3.1 Pass `report_wait_seconds=0` in the two pre-existing tests
      that pin the no-report failure, so they stay fast and say at the
      call site that they test expiry.
- [x] 3.2 Add `_FakeClock` mirroring `test_tester_process.py`'s, faking
      BOTH `sleep` and `monotonic`.
- [x] 3.3 Late arrival succeeds.
- [x] 3.4 Expiry at a non-zero bound still fails, bounded, without
      spinning.
- [x] 3.5 A growing report is not copied early.
- [x] 3.6 A report present at exit costs no sleep at all.
- [x] 3.7 CONTROL RUN: revert the call site to the one-shot `.exists()`
      and confirm 3.3/3.4/3.5 fail and 3.6 passes — proving the tests
      discriminate rather than merely being green. **Done: 3 failed, 1
      passed on the old code; 4 passed on the new.**

## 4. Spec

- [x] 4.1 Delta spec for `backtest-single-run`: timing language on the
      existing requirement plus four new scenarios.

## 5. Review corrections (round 1 findings)

- [x] 5.1 `test_a_report_still_being_written_is_not_copied_early` did
      NOT discriminate: the file was already complete when a second
      non-`None` sample was taken, so an implementation returning on
      "seen twice" regardless of size EQUALITY passed it. Growth now
      spans samples 2/3/4 and settles at 5. **Mutant control: that
      exact weakening now fails this test.**
- [x] 5.2 The non-zero clause was pinned by nothing. Added
      `test_an_empty_report_never_satisfies_the_wait`. **Mutant control:
      deleting `size > 0` now fails it.**
- [x] 5.3 `inf` made the loop unbounded (`elapsed < inf` is always
      true). Added `math.isfinite` plus `not bound > 0` so NaN takes the
      refusal branch explicitly, with a parametrized test over
      `inf`/`nan`/`-1`/`0`.
- [x] 5.4 `_await_report`'s docstring said "usable report" while the
      fast path accepts a zero-byte file. The asymmetry is deliberate
      (never stricter than the check it replaces) and is now STATED,
      along with the sub-poll-interval bound edge.
- [x] 5.5 `design.md` Decision 4 claimed the stability check "removes a
      real corruption window that exists in the code today", which
      contradicted the fast-path rationale. Corrected, and the residual
      truncation race is now disclosed rather than implied away.
- [x] 5.6 `design.md` claimed "the proposal says so" about the 45 s
      judgement; the proposal never mentioned it. Rationale is now
      stated where maintainers read it, not delegated.
- [x] 5.7 `design.md` and `proposal.md` both claimed the failure message
      was unchanged. It is not — it names the bound. Corrected in both.

## 6. Verification

- [x] 6.1 Module tests, full regression suite, ruff.
- [x] 6.2 Fresh review via the gentle-ai lifecycle on the corrected
      tree, evidence attached.
- [x] 6.3 Gate `pre-commit`, then commit.

## 7. Round-2 prose corrections (follow-up commit)

Round 2 approved with no blockers, but two WARNINGs were both this
repo's signature defect — prose that misdescribes what the code
protects — so they were fixed rather than left. They land in their own
commit because they were identified AFTER the receipt was approved, and
a receipt is bound to tree content.

- [x] 7.1 The delta spec asserted a partially-written report is "never
      handed to the parser". The two-sample check cannot deliver that
      absolute, and `design.md` Decision 4 disclaimed it in the same
      candidate. Left alone it would have merged into the STANDING spec
      on archive. It now states what the check actually buys and names
      the residual.
- [x] 7.2 The inline comment above the non-finite guard credited the
      `not (x > 0)` phrasing with catching NaN, but `isfinite`
      short-circuits first. Corrected to name the load-bearing clause.
      Note the `nan` parametrize case does not discriminate the guard —
      a guardless loop condition against NaN is also false — so only
      `inf` proves the guard is needed.

## Known residuals (disclosed, not fixed)

- The two-sample stability heuristic cannot prove write completion; a
  foreign writer stalling longer than one poll interval could present a
  stable truncated size. Mostly fail-closed in the parser. See
  design.md Decision 4.
- A survived restart-handoff is invisible: nothing records that the
  report came from an updater-restarted terminal on a different build.
  This module has no logging today, so adding it is a separate change.
- Sibling PNG artifacts are not stability-checked, only the report.

## Out of scope (deliberate, see proposal)

- `BacktestLaunchError` and the environment/genuine split. It does not
  fire for this bug — `process.launch()` returns SUCCESSFULLY in the
  LiveUpdate case — and shipping it here would misattribute the fix.
- Retrying the run: the spawned PID is unregistered before `launch()`
  returns, so an updater-restarted terminal classifies FOREIGN and a
  relaunch would refuse itself.
