# Proposal: Restart-Safe Backtest Report Detection

## Intent

`run_backtest()` waits as if it trusted the process exit code, while its
own comment states the opposite. `backend/src/rtb/tester/backtest.py:400`
says *"the exit code alone is never trusted"* — and yet the code checks
the report exactly once, immediately after `process.launch()` returns
(`backtest.py:394`). The completion signal it declares to trust is the
report file; the thing it actually waits for is process exit.

Those two are not the same event. When MT5 has a pending LiveUpdate, the
spawned `terminal64.exe` hands the job to an updater and exits **0 in
~150 ms without running the tester at all**. Measured on 2026-07-27
against `research_01` (build 5833 → 6061):

| Time | Event |
|---|---|
| 18:51:20.942 | terminal initialized from the job's `tester.ini` |
| 18:51:21.000 | `LiveUpdate start … /update /config:…tester.ini` |
| **18:51:21.091** | **`Terminal exit with code 0`** — the PID we waited on |
| **18:51:21.220** | caller's `finally` deletes the staged `.ex5` |
| 18:51:25.175 | build 6061 starts, launched with the same `tester.ini` |
| 18:51:28.416 | `Tester … .ex5 not found` |
| 18:51:30.340 | `shutdown with -1000012355 (tester EX5 not found)` |

The restarted terminal *did* pick the job back up and *did* go looking
for the EA. It failed only because `run_backtest()` had already returned
an error 7 seconds earlier, and the caller's staging cleanup had removed
the `.ex5` out from under it. Nothing about the staging logic is wrong:
`rtb.flow.adapters` correctly holds the staged file for exactly as long
as `run_backtest()` runs. The window is too short because the wait is
tied to the wrong signal.

This reproduces on every MT5 auto-update, and it surfaces as
`BacktestError: … completed but produced no report`, which reads as a
genuine failure and points the reader at staging code that is correct.

## The premise correction this proposal must state up front

The defect report pairs this bug with a second observation — that
`rtb.tester.errors` has no backtest-side transient subtype mirroring
`CompileLaunchError` — and implies the subtype is part of the fix.

**It is not.** In the LiveUpdate case `process.launch()` returns
*successfully*: exit code 0, no `ProcessLaunchError`. The failure lands
at the no-report check (`backtest.py:394-403`), not at the launch-fault
wrapper (`backtest.py:389-391`). A `BacktestLaunchError` raised at the
launch site would never fire for this bug.

The subtype is still worth having, for a different and real reason: five
of the eight `BacktestError` sites in this module are environment faults
(`.ini` write `OSError` at :329, `.set` write `OSError` at :367, launch
faults at :389, report copy `OSError` at :409, PNG copy `OSError` at
:424) and today they are indistinguishable from a genuine tester
failure. But that is a **separate** improvement with its own blast
radius, and folding it in would let a reader believe it fixed the
restart bug. This proposal therefore scopes it out — see Out of Scope.

## Scope

### In Scope

**A bounded wait on the signal the module declares it trusts.** Replace
the one-shot `produced_report.exists()` at `backtest.py:394` with a
bounded poll, reusing the idiom `rtb.tester.process` already
establishes for exactly this shape (`_wait_for_own_pid_to_free`,
`process.py:1013-1051`): `time.monotonic()` deadline, `time.sleep()`
between samples, both looked up as live module attributes each
iteration so tests can monkeypatch them.

**Read-stability before copy.** A report that has appeared is not
necessarily finished being written. The poll must observe a stable size
across two consecutive samples before `shutil.copyfile` at :407, or
`parse_report` can be handed a truncated `.htm`.

**An injectable bound.** The wait must be a parameter with a module
default, not a hardcoded constant, so the existing fake-launcher tests
do not each sleep the full bound. Two tests pin the current semantics
and must keep passing without becoming slow:
`test_tester_backtest.py:537` and `:646`.

**Preserved failure semantics on expiry.** When the bound expires with
no report, the raised error stays the plain `BacktestError`, from the
same raise site, still matching the `no report` substring the existing
tests pin. Its message text gains the elapsed bound — the one fact a
reader of that failure needs and previously could not get. The spec
scenario *"exit 0 but missing report is a failure"*
(`openspec/specs/backtest-single-run/spec.md:87-91`) remains true; it
simply becomes true later. This change makes the failure *slower*, never
*softer*.

### Out of Scope

**`BacktestLaunchError` and the environment/genuine split.** Deferred
for the reason argued above: it does not fix this bug, and shipping it
here would misattribute the fix. It also has a wider blast radius —
`orchestrator/models.py:369` already lists `BacktestError` as
`RETRYABLE`, so the orchestrator retries today regardless; the real
consumers of a narrower type would be `rtb.flow.generation` (which wraps
neither `smoke_fn` at :822 nor `diagnostic_backtest_fn` at :833 in any
`try`) and the per-point runners. That is its own change.

**Retrying the run.** Not attempted, and deliberately so: the spawned
PID is unregistered from `_SPAWNED_PIDS` before `launch()` returns
(`process.py:596-605`), so a terminal the updater restarts is by
construction *untracked* and would be classified FOREIGN. A naive
re-launch would hit `ForeignTerminalRunningError`, not a clean retry.
Waiting is the only correct response here; relaunch is not.

**Detecting the restart by enumerating processes.** Considered and
rejected — see design.

## Impact

- `backend/src/rtb/tester/backtest.py` — the poll, its constants, its parameter.
- `backend/tests/test_tester_backtest.py` — the two pinned no-report tests gain an explicit short bound; new tests for late-arrival success, expiry failure, and size-stability.
- `openspec/specs/backtest-single-run/spec.md` — the "Successful Run Verifies a Report Was Produced" requirement gains timing language and a late-arrival scenario.

No migration. No schema change. No change to the safety invariant — this
module gains no new capability, no process control, and no trade
surface.
