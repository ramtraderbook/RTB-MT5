# Design: Restart-Safe Backtest Report Detection

## Context

The failure is a signal mismatch, not a logic error. `run_backtest()`
uses process exit as its completion event and the report file as its
success criterion, and assumes the two coincide. An MT5 LiveUpdate
handoff separates them by ~7 seconds. See `proposal.md` for the measured
timeline.

Everything below is constrained by facts established in the codebase, so
each decision cites what forced it.

## Decision 1 — Wait, do not detect the restart

**Chosen: a bounded poll on the report path.**

**Rejected: enumerate processes to detect that a new terminal appeared.**
It is the more precise signal in principle — it would let a genuine
no-report failure raise instantly instead of after the bound — but three
established facts make it the wrong trade here:

1. **Cost.** The only enumeration primitive is
   `PowerShellProcessLister.list_processes()` (`process.py:638-779`),
   which spawns a PowerShell `Get-CimInstance` per call, bounded at
   `PROCESS_ENUMERATION_TIMEOUT_SECONDS = 15.0` (`process.py:250`).
   Calling that in a poll loop costs more than the wait it saves.
2. **It fails closed into the wrong contract.** Enumeration raises
   `ProcessEnumerationError`, a `ProcessLaunchError` subtype. Today
   `run_backtest` only catches `ProcessLaunchError` around
   `process.launch()` (`backtest.py:388`); a call sited after that
   would escape untyped past this module's `BacktestError` contract.
3. **The image name is unknown.** Nothing in this repo establishes
   whether the MT5 updater runs as `terminal64.exe` or under a
   different image, so the enumeration might not see the handoff at
   all. Building a detector on an unverified assumption is exactly the
   kind of inference this codebase has repeatedly had to retract.

**Rejected: relaunch on no-report.** `_SPAWNED_PIDS` drops our PID
before `launch()` returns (`process.py:596-605`), so anything the
updater restarts is untracked and classifies FOREIGN
(`process.py:1139-1146`). A retry would refuse itself.

## Decision 2 — Reuse the in-house bounded-wait idiom

`rtb.tester.process` already solved this exact shape once, for a
different resource, in `_wait_for_own_pid_to_free`
(`process.py:1013-1051`): a `time.monotonic()` deadline, `time.sleep()`
between samples, a bool return, and the caller turning `False` into a
typed refusal. Its own docstring pins the convention that matters for
testability — *"Calls `time.sleep`/`time.monotonic` via live
module-attribute lookup each iteration (not captured defaults) so tests
can monkeypatch"* (`process.py:1033-1036`).

The report poll follows that idiom exactly, with its own constants
alongside the existing pair (`OWN_TERMINAL_WAIT_POLL_SECONDS = 1.0`,
`OWN_TERMINAL_WAIT_BOUND_SECONDS = 30.0`, `process.py:240-241`).

This is legal under the structural guard: `test_tester_structural_guard.py:49-91`
forbids `subprocess`, the `terminal64.exe`/`metaeditor64.exe` literals,
and the `os.system`/`ctypes`/`multiprocessing` family in every
`rtb/tester/*.py` except `process.py`. `import time` is not forbidden.

## Decision 3 — The bound is a parameter, defaulted, not a constant

`run_backtest()` gains `report_wait_seconds: float = DEFAULT_REPORT_WAIT_SECONDS`.

Forced by the tests: `test_tester_backtest.py:537` and `:646` both drive
`FakeBacktestRunner(write_report=False)` and assert a `BacktestError`. A
hardcoded bound would make each of them sleep it. They will pass a short
bound explicitly, which also documents at the call site that they are
testing the expiry path.

**Default value: 45 seconds.** The one measured handoff took 4.1 s from
`exit 0` to the restarted build starting, and 7.3 s to the tester
reaching the EA. There is no in-tree measurement of report-write latency
after tester completion, so **this is a judgement, not a derivation**.
45 s is chosen to sit well clear of the single observed handoff without
being so long that a genuinely broken run holds a grid point hostage. It
is a parameter precisely because it is a judgement.

That statement lives in two places a maintainer actually reads: here,
and in `DEFAULT_REPORT_WAIT_SECONDS`'s own block comment in
`backend/src/rtb/tester/backtest.py`. It is deliberately NOT delegated
to the proposal — a rationale that only exists one cross-reference away
is a rationale nobody reads.

**Cost of the bound on genuine failures.** `BacktestError` is already in
the orchestrator's `RETRYABLE` set and `_run_with_retry` has no backoff,
so a genuinely broken run now costs up to `max_attempts x bound` per
step — with the default policy, +90 s. Bounded, per-step, and
non-compounding, since a successful backtest takes the fast path and
pays nothing.

## Decision 4 — Stability before copy, on the slow path only

A file that exists is not a file that is finished. On the SLOW path the
poll returns only after two consecutive samples report the same non-zero
`st_size`; otherwise `shutil.copyfile` can hand `parse_report` a
truncated `.htm`.

**It does not remove any pre-existing corruption window, and must not be
described as if it did.** The fast path is a bare `exists()`, exactly as
before — deliberately, because tightening it would newly fail runs that
used to pass, which is not this change's business. And on the fast path
there is nothing to protect against: `process.launch()` has already
waited for the writer to exit. The stability check exists solely because
the slow path is a NEW situation this change creates — a file being
written by a process we never spawned and must never touch.

**Residual, disclosed.** Two samples one `REPORT_WAIT_POLL_SECONDS`
apart is a heuristic, not a proof of completion. A foreign writer that
stalls longer than one interval mid-write (a Windows AV or indexer
stall — something this module's own cleanup comments already treat as a
real operational occurrence) can present the same size twice while still
truncated. Most truncations then fail closed in the parser, which
refuses missing required summary metrics; a truncation landing after the
complete summary block, inside the optional Deals section, could parse
as a success with deal rows missing. No amount of polling closes this
fully — only an OS-level handle-quiescence signal would, which is not
available through the primitives this module is allowed to use. It is
recorded here rather than papered over.

## Decision 5 — Expiry raises exactly what it raises today

On expiry: the same plain `BacktestError`, from the same raise site. The
message text DOES change — it now names the bound that elapsed, which is
the one thing a reader of that failure needs and could not previously
know. What is unchanged is the type, the raise site, and the substring
`no report` that the pre-existing tests match on. Three reasons:

1. The spec scenario *"exit 0 but missing report is a failure"*
   (`backtest-single-run/spec.md:87-91`) must stay true. It does — it
   just resolves later.
2. Classifying every no-report failure as transient would be false. Most
   are genuine.
3. `orchestrator/models.py:373` already has `BacktestError` in
   `RETRYABLE`, so callers that want a retry already get one. Nothing
   downstream needs a new type to keep working.

This change makes the failure slower, never softer. That is the whole
safety argument for it: no failure path becomes a success path, and no
error becomes narrower.

## Test plan

New, in `test_tester_backtest.py`:

- **late arrival succeeds** — a fake that writes the report only on the
  Nth `exists()` sample; monkeypatched `time`; asserts success and that
  the returned path is the copied report.
- **expiry still fails** — a fake that never writes; asserts the same
  `BacktestError` with the same `match="no report"` as today.
- **growing file is not copied early** — a fake whose report grows
  between samples; asserts the copy observed the final size.
- **bound is honoured** — asserts the number of sleeps is bounded by
  `bound / interval`, so the loop cannot spin unbounded.

Regression: the full suite, plus the gated real-terminal E2E set that
this branch's predecessor made runnable.

## What this does not do

No migration, no schema change, no new capability, no process control,
no trade surface. `run_backtest` gains one optional numeric parameter
and waits longer before giving up.
