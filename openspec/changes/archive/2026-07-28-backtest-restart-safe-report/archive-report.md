# Archive Report: Restart-Safe Backtest Report Detection

**Archived:** 2026-07-28 · **Delivered:** `ff60a424`, `db6f7d1b`, merged as `bf3088e5`

## What shipped

`run_backtest()` no longer treats process exit as proof the tester ran.
It waits, bounded, for the report file — the signal the module already
declared it trusted. A report present when the process exits is returned
immediately at no cost; only its absence starts the wait, and there two
consecutive samples must agree on the same non-zero size before the
report is copied, because the writer in that window is a process this
code never spawned.

The bug was real and reproducible: with an MT5 LiveUpdate pending, the
spawned research terminal hands the job to an updater and exits `0` in
~150 ms without running the tester. Measured on `research_01`
(build 5833 → 6061): exit 0 at 18:51:21.091, restarted build up at
18:51:25.175, tester reaching the EA at 18:51:28.416. The old one-shot
check failed 7 seconds before the restarted terminal even looked, and
the caller's staging cleanup then deleted the `.ex5` out from under it.

## Verification

Independent verification (Engram obs #3431) returned READY, 0 CRITICAL.
It re-ran every mutant control rather than trusting the recorded ones:

| Control | Result |
|---|---|
| weaken `size == last_size` → `last_size is not None` | growth test fails — CONFIRMED |
| delete `size > 0` | empty-report test fails — CONFIRMED |
| revert call site to one-shot `.exists()` | 4 failed / 5 passed — CONFIRMED, stronger than recorded |
| remove `math.isfinite` | the `inf` case HANGS — CONFIRMED |

Runtime: ruff clean, 42 passed in the module, 3553 passed overall.

## Spec corrections made AT archive, not carried forward

Archive freezes text permanently, so three defects the verification
raised were fixed before the merge rather than after:

1. **PNG overclaim (pre-existing, would have been re-affirmed).** The
   requirement said the flow MUST *verify* sibling PNG chart artifacts.
   It never has — it copies whatever siblings exist, and a run producing
   none still succeeds. Because this change MODIFIED that requirement
   and re-emitted the paragraph verbatim, archiving would have given a
   false requirement a fresh receipt behind it. Now: verify the report,
   COPY the PNGs.
2. **A normative sentence contradicted by its own scenario.** "It MUST
   NOT convert any failure into a success" is falsified by the scenario
   *a report written after the process exited is still picked up* — a
   run that used to fail now succeeds, which is the entire point of the
   change. The code's docstring already carried the correct qualifier;
   the spec did not. Now scoped to failures that would not otherwise
   have become successes.
3. **Bound value semantics were tested but unspecified.** Zero restoring
   the single-look check, and non-finite bounds being refused rather
   than honoured, are pinned by tests and relied on by two pre-existing
   tests, but the standing spec said nothing. Two scenarios added.

## Residuals carried forward, disclosed not closed

- The two-sample stability check cannot prove write completion. A writer
  stalling longer than the sampling interval can present the same size
  twice while truncated. No available primitive closes this.
- A survived restart-handoff is invisible; the module has no logging.
- Sibling PNG artifacts are not stability-checked, only the report.

## Follow-ups this change deliberately did not take

- `BacktestLaunchError`, the transient/genuine split mirroring
  `CompileLaunchError`, plus `rtb.flow.generation` retry classification.
  It does NOT fire for this bug — `process.launch()` returns
  successfully in the LiveUpdate case — so shipping it here would have
  misattributed the fix.
- Retrying the run. The spawned PID is unregistered before `launch()`
  returns, so an updater-restarted terminal classifies FOREIGN and a
  relaunch would refuse itself.
- A pre-existing contradiction the verification surfaced nearby:
  `backtest-single-run` still requires the `.ini` `Report=` key to be an
  absolute path, while the code writes a bare name and this requirement
  says the opposite. No test pins it. Its own follow-up.
