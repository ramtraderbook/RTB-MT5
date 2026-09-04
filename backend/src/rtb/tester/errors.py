"""Strategy Tester error types.

`TesterError` is the base for every typed error raised by `rtb.tester`.
`GuardRefusal` is the fail-closed refusal raised by `guard.approve()`
(and by `guard.ApprovedTarget.__init__` itself, defense in depth) — it
is the ONLY way a launch is denied. There is no boolean/falsy return
path a caller could ignore instead: a caller either receives a valid
`ApprovedTarget` or an exception propagates (spec
`tester-launch-guard`, requirement "Only research-mode terminals may be
launched").

`CompileError`, `BacktestError`, and `ReportParseError` are declared
here now (task 1.1) so later PRs (compilation, backtest, report
parsing) can import a stable error hierarchy without touching this
module again; they are not raised anywhere yet in this PR1 slice.

`ProcessLaunchError` is added in PR2 (`rtb.tester.process`) — raised by
the generic guarded launcher itself on a timeout or (when the caller
has not opted out via `check_exit_code=False`) a non-zero exit code.

`ForeignTerminalRunningError` is added in PR4 (Phase 4c
`phase-4c-real-terminal-compat`, `rtb.tester.process`'s
already-running-terminal preflight) — raised when a process matching
the launch target's own executable is already running and was NOT
spawned/tracked by this system itself. Traces to incident Engram
`rtb-mt5/terminal-isolation-process-kill`.

`ProcessEnumerationError` (phase-4c review backlog, CONFIRMED-SEVERE
fix) is raised by `rtb.tester.process.PowerShellProcessLister` when the
READ-ONLY process-enumeration query itself cannot be trusted — it timed
out, `powershell.exe` was not found, or the query exited non-zero. The
already-running-terminal preflight this enumeration feeds MUST fail
closed on any of these: an enumeration failure must never be silently
treated as "no conflicting process found" (that would let a genuinely
foreign, already-running terminal go undetected).

`TickDataError`, `TickDataUnavailableError`, and `TickDataTooLargeError`
(SDD change `campaign-tick-data-pinning`) are raised by
`rtb.tester.tickdata.snapshot_tick_dataset()` — the per-campaign
tick-dataset snapshot primitive. `TickDataError` itself is raised
directly only for a malformed caller argument (a `symbol` that is not a
non-empty `str`) — a caller/programming error, not a data-availability
refusal. `TickDataUnavailableError` covers every case where the declared
terminal directory or its `bases/` price-cache tree cannot be read as
declared, including the zero-match refusal (an empty snapshot would
compare equal to any other empty snapshot and report a successful
verification while attesting nothing) and a matched cache file that is a
symlink. `TickDataTooLargeError` covers the per-file and per-snapshot
size caps — always a refusal, never a truncation.
"""

from __future__ import annotations

__all__ = [
    "BacktestError",
    "BacktestLaunchError",
    "BacktestJournalSealError",
    "CompileError",
    "CompileLaunchError",
    "ConfigError",
    "ForeignTerminalRunningError",
    "GuardRefusal",
    "ProcessEnumerationError",
    "ProcessExitCodeError",
    "OwnedJournalSealError",
    "ProcessLaunchError",
    "ProcessRanError",
    "ProcessTimeoutError",
    "ReportParseError",
    "TesterError",
    "TickDataError",
    "TickDataTooLargeError",
    "TickDataUnavailableError",
]


class TesterError(Exception):
    """Base class for every typed error raised by `rtb.tester`."""


class ConfigError(TesterError):
    """Raised by `rtb.tester.config_gen` when a caller-supplied config
    field (a `BacktestConfig` string field, or a `write_ea_set_file()`
    key/value) contains a newline (`\\r`/`\\n`) or other control
    character. Fail-closed defense against CRLF/INI injection: such a
    field, if ever written verbatim into an `.ini`/`.set` line, could
    inject additional lines/sections (e.g. a forged `[Common]` block
    carrying `Login`/`Password`/`Server`) that bypass the per-line
    `_assert_tester_only_keys()` allowlist check, which can only ever
    validate the lines this module intentionally builds — not lines
    smuggled inside a single field's value."""


class GuardRefusal(TesterError):
    """Raised whenever the launch guard refuses to authorize a launch.

    Fail closed: raised for every refusal path — unknown/unresolvable
    terminal id, a registry lookup error, a non-`research` mode
    (including `audit_readonly`, demo or real), or a research-mode
    terminal whose resolved path lies outside the configured research
    path prefix. There is no override path and no partial/default
    "approved" object returned instead of raising (spec
    `tester-launch-guard`).
    """


class CompileError(TesterError):
    """Raised when EA compilation fails or its output cannot be
    verified (wired in a later PR — EA compilation)."""


class CompileLaunchError(CompileError):
    """Raised for an ENVIRONMENT/infrastructure fault at compile time —
    never a genuine candidate defect (change
    `phase-9-compile-smoke-front`): `compile_ea()`'s own MetaEditor
    launch did not complete cleanly (any `ProcessLaunchError` caught at
    the launch call site — a launch timeout, a foreign-terminal refusal
    (`ForeignTerminalRunningError`), or a process-enumeration failure
    (`ProcessEnumerationError`); i.e. the launch could not complete
    cleanly), MetaEditor produced no log at all, the produced log could
    not be read (corrupt/undecodable, or deleted mid-race), or a clean
    "0 errors" log with the expected `.ex5` artifact missing (vanished
    post-clean-compile). A subclass of `CompileError`, so every existing
    caller that already catches `CompileError` is unaffected; a caller
    that needs to distinguish a transient, retryable environment fault
    (worth retrying) from a genuine, log-reported compile failure (a
    terminal candidate defect) can catch this narrower type first.

    Never raised for a genuine log-reported compile error — that always
    keeps raising the base `CompileError`."""


class ProcessLaunchError(TesterError):
    """Raised by `rtb.tester.process.launch()` when the underlying
    `ProcessRunner` reports a timeout, or (unless the caller passes
    `check_exit_code=False`) a non-zero exit code. Never swallowed —
    every timeout and every non-zero exit is surfaced through this
    exception, carrying the exit code and captured stdout/stderr (spec
    `tester-process-control`, requirements "Timeout enforced" and
    "Non-zero exit surfaced, not swallowed")."""


class ProcessRanError(ProcessLaunchError):
    """Base for the `ProcessLaunchError` conditions where the spawn
    SUCCEEDED and the process actually RAN.

    Everything that stays on the plain `ProcessLaunchError` base means
    the process never started — a spawn failure, a foreign terminal
    already holding the target (`ForeignTerminalRunningError`), an
    unverifiable process list (`ProcessEnumerationError`). Those are
    infrastructure, unambiguously.

    ## What "it ran" licenses, and for WHICH caller

    Ran-anyway does not by itself mean the fault is the candidate's. It
    means the process the caller spawned executed, so whether the FAULT
    can be the thing-under-test's depends on what that process was doing
    — which differs per caller, and this type deliberately does not
    decide for them:

    - `rtb.tester.backtest.run_backtest()` spawns a process that EXECUTES
      CANDIDATE LOGIC. A ran-anyway fault there may be the candidate's,
      so this caller narrows only never-started conditions onto
      `BacktestLaunchError` and must NOT sweep ran-anyway ones in with
      them. This split exists for that caller.
    - `rtb.tester.compile.compile_ea()` spawns MetaEditor, which COMPILES
      candidate source without running it. Candidate logic never executes,
      so a ran-anyway fault there really is environmental — which is why
      it legitimately maps its whole `ProcessLaunchError` catch, this type
      included, onto `CompileLaunchError` ("never a genuine candidate
      defect"). That is correct, not an inconsistency to be fixed.

    So the rule is scoped, not universal: a caller whose spawned process
    executes the thing under test may not attribute a ran-anyway fault to
    infrastructure. A caller whose process does something else may. An
    earlier draft of this docstring stated it universally and thereby
    described `compile_ea()` as a bug.

    See the ran-process leaves for what each ran-anyway condition can be
    the candidate's fault FOR: a non-zero exit, a timeout, or a post-run
    owned-journal seal miss.

    A subclass of `ProcessLaunchError`, so every existing caller that
    catches the base type — including `compile_ea()` — is unaffected.

    ## Why a candidate-caused failure is still RETRYABLE

    Review raised the obvious next step: name this type in
    `orchestrator/models.py`'s `NONRETRYABLE_INCONCLUSIVE` so a
    deterministically broken EA stops burning a bounded retry. Two
    reasons that is wrong, and the FIRST one is mechanical:

    This type never reaches the driver, so naming it there changes
    nothing. `run_backtest()` catches it and re-raises the base
    `BacktestError`; the driver classifies on the type it actually
    catches. A name in that tuple which no raised exception can match is
    a silent no-op that reads like a fix. (`models.py` records the same
    trap at the tuple itself.)

    The second reason is why it should not be done via a lever that DOES
    work either: `ProcessRanError` is the AMBIGUOUS bucket. It says the
    fault MAY be the candidate's, never that it IS — a slow or contended
    host produces the same timeout an EA with a runaway loop does.

    So the choice is between two wrong answers, and the costs are not
    symmetric. Classifying it NONRETRYABLE turns one environment hiccup
    into a permanent verdict against a candidate that was never given a
    second attempt. Leaving it RETRYABLE spends one extra backtest on a
    candidate that was going to fail anyway. A wasted backtest is
    minutes; a legitimate candidate discarded on a transient fault is
    unrecoverable and invisible. Retry is the cheap-to-be-wrong
    direction, so it stays.

    Reclassifying would require evidence that separates the two causes,
    which is exactly what this codebase does not have here — the same
    wall this type's own leaves document."""


class OwnedJournalSealError(ProcessRanError):
    """The tester ran and closed, but its owned journal did not expose the
    required sealed evidence within the configured journal wait."""


class ProcessExitCodeError(ProcessRanError):
    """The process ran and exited NON-ZERO (only reachable when the
    caller left `check_exit_code=True`; `compile_ea()` passes `False` and
    can never see this).

    Why it cannot be called an environment fault: the research terminal's
    exit code in tester mode IS a meaningful success/failure signal —
    that is exactly why `run_backtest()` leaves the check enabled — and a
    candidate EA that crashes the tester produces one."""


class ProcessTimeoutError(ProcessRanError):
    """The process ran and did not finish within the caller's `timeout`.

    Why it cannot be called an environment fault either, which took a
    third review round to get right: `run_backtest()`'s `timeout` bounds
    the ENTIRE tester run, not just the spawn. A candidate EA with a
    non-terminating loop exhausts that bound, so a timeout can be the
    candidate hanging just as easily as the host being slow. An earlier
    draft of this taxonomy listed "a timeout" among the never-started
    conditions and asserted the resulting type was "never a candidate
    defect" — false on both counts, and false by this codebase's own
    standard, which had already refused a wall-clock discriminator
    elsewhere precisely for resting on unestablished inference.

    Kept distinct from `ProcessExitCodeError` rather than merged into
    `ProcessRanError` because the two are diagnostically different for an
    operator (one has an exit code and captured output, the other has
    neither) even though both route the same way."""


class ForeignTerminalRunningError(ProcessLaunchError):
    """Raised by `rtb.tester.process.launch()`'s already-running-terminal
    preflight when a process matching the launch's target executable is
    already running and was NOT spawned/tracked by this system itself.

    This is ALWAYS a REFUSAL — the foreign process is never killed,
    signaled, or waited on (CRITICAL isolation invariant, incident
    Engram `rtb-mt5/terminal-isolation-process-kill`: a prior real-
    terminal validation killed the user's OTHER, unrelated MT5 terminal
    by using an image-name kill). The operator must clear the conflict
    externally (close the foreign instance themselves) and may retry
    the same launch afterward — this is a typed, retryable error, not a
    permanent failure."""


class ProcessEnumerationError(ProcessLaunchError):
    """Raised by `rtb.tester.process.PowerShellProcessLister` when the
    READ-ONLY `Get-CimInstance` process-enumeration query cannot be
    trusted: it timed out (the preflight must NEVER hang),
    `powershell.exe` itself was not found, the query process exited
    non-zero, or the requested `image_name` failed the plain-filename
    validation guarding against PowerShell command injection.

    A `ProcessLaunchError` subtype so a caller that already handles the
    general launch-failure family catches this too. FAIL CLOSED: this
    is raised instead of returning an empty process list on any
    enumeration failure — an unverifiable already-running-terminal
    preflight must never be silently treated as "nothing is running"
    (phase-4c review backlog, CONFIRMED-SEVERE fix)."""


class BacktestError(TesterError):
    """Raised when a backtest run fails or its report cannot be
    verified (wired in a later PR — backtest single run)."""


class BacktestJournalSealError(BacktestError):
    """A backtest whose tester process ran but journal sealing failed."""


class BacktestLaunchError(BacktestError):
    """Raised when `run_backtest()`'s `process.launch()` failed in a way
    that means the process NEVER STARTED — a spawn failure, a
    foreign-terminal refusal (`ForeignTerminalRunningError`), or a
    process-enumeration failure (`ProcessEnumerationError`). Nothing of
    the candidate has executed in any of those, so they are
    unambiguously environment/infrastructure faults, never a candidate
    defect. That is also exactly what the name says: a LAUNCH error is a
    failure to launch.

    A subclass of `BacktestError`, so every existing caller that already
    catches `BacktestError` is unaffected; a caller that needs to
    distinguish a transient environment fault (worth retrying) from a
    failure the candidate may have caused can catch this narrower type
    first.

    ## What it does NOT cover, and why the boundary is exactly here

    Every condition where the process actually RAN is excluded and maps
    to the base `BacktestError` via `ProcessRanError` — a non-zero tester
    exit, and a timeout. Both are attributable to the candidate (see
    those classes' own docstrings), and this boundary took three review
    rounds to find: earlier drafts narrowed each of them in turn while
    asserting the type was "never a candidate defect", which was an
    unestablished guarantee — and one this codebase had already refused
    to make elsewhere on the same evidentiary grounds.

    ## It is the compile side's counterpart, NOT its mirror

    `CompileLaunchError` is the precedent and the naming parent. Do not
    reason from "counterpart" to "same coverage":

    - **`CompileLaunchError` legitimately narrows conditions this type
      cannot.** It covers its own launch timeout, because that bounds a
      COMPILE rather than the execution of candidate logic, and it never
      faces the exit-code question at all (`compile_ea()` launches with
      `check_exit_code=False`).
    - **It also narrows pre-launch and post-exit conditions this type
      does not** — `compile.py` raises it from several sites beyond its
      launch mapping (job-dir creation failure, stale-artifact clearing
      failure, a missing/unreadable/inconclusive log, a vanished `.ex5`
      after a clean compile). The backtest analogues all stay on the base
      `BacktestError`; in particular the analogue of "no log produced" is
      "no report produced", NOT narrowed here for the reason the next
      section gives.

    Consult `compile.py`'s own raise sites rather than trusting a count
    quoted here; an earlier draft of this docstring quoted one and it was
    wrong.

    ## What this deliberately does NOT cover, and why

    It is NOT raised for the "process exited cleanly but no report
    appeared" case, even though that is the case the MT5-LiveUpdate
    incident actually produced (`docs/ROADMAP.md`, "Backtest report
    detection is not restart-safe"). That omission is the whole point of
    this docstring, because the omission looks like a gap and is not:

    once the process has exited zero and the bounded report poll
    (`backtest.DEFAULT_REPORT_WAIT_SECONDS`, change
    `backtest-restart-safe-report`) has expired, "the environment
    restarted and is still catching up" and "the EA genuinely produced no
    report" are INDISTINGUISHABLE from the evidence available. The two
    candidate discriminators were both examined and both refused:

    - **Enumerating processes** to see whether a new terminal appeared —
      refused in that change's own design.md on THREE co-equal grounds,
      not one: the per-call cost of the only enumeration primitive, the
      fact that enumeration failure raises a type that would escape this
      module's own error contract, and that nothing in this repo
      establishes which process IMAGE the MT5 updater runs under (so the
      detector might not see the handoff at all). Read that design.md
      before revisiting the refusal; all three still hold.
    - **A wall-clock threshold** on how fast the process exited — the
      same class of unverified inference wearing a number instead of an
      image name. No measurement in this repo establishes a duration
      below which a tester run provably did not happen.

    So the no-report case keeps raising the base `BacktestError`, and
    that is an HONEST classification rather than a missing one. Do not
    "complete" this subtype by classifying it on either signal above
    without first establishing the fact each one assumes."""


class ReportParseError(TesterError):
    """Raised when a tester report cannot be parsed (wired in a later
    PR — backtest report parsing). Never returns a partial or
    default-filled result instead of raising."""


class TickDataError(TesterError):
    """Base class for every typed error raised by
    `rtb.tester.tickdata`. Raised directly only when a caller supplies a
    malformed argument — today, a `symbol` that is not a non-empty
    `str` — which is a caller/programming error, never a
    data-availability refusal (see `TickDataUnavailableError`) or a size
    refusal (see `TickDataTooLargeError`)."""


class TickDataUnavailableError(TickDataError):
    """Raised by `rtb.tester.tickdata.snapshot_tick_dataset()` when the
    declared terminal directory or its `bases/` price-cache tree cannot
    be read as declared: the directory does not exist, `bases/` is
    missing or not a directory, `bases/` ITSELF fails the same
    name-surrogate-or-symlink classification described below (checked
    before the walk starts — `terminal_dir` is deliberately NOT checked
    this way, since the caller declared that path explicitly), ANY
    directory cannot be LISTED while walking `bases/` (a deny-ACL, an
    in-flight lock, or any other `OSError` — the listing is drained
    inside the error handler, so a failure raised either when the
    directory is opened or while its iterator advances is caught rather
    than silently omitted), a matched file cannot be `stat()`'d or read,
    or — the load-bearing case — zero files match the declared symbol.

    Since SDD change `tickdata-owned-walk-classification`, this module
    OWNS the walk (`os.scandir()`, not `os.walk()`) and classifies every
    entry encountered anywhere under `bases/` from ONE explicit
    `entry.stat(follow_symlinks=False)` it performs itself, as a POSITIVE
    ALLOWLIST: only an ordinary directory or an ordinary regular file is
    accepted, and this error is raised for every other outcome — a failed
    lstat, a Windows reparse tag that is a NAME SURROGATE (Microsoft's
    own `IsReparseTagNameSurrogate` predicate, bit `0x20000000` of
    `st_reparse_tag` — mount-point junctions and symlinks alike, as one
    family), a POSIX symbolic link, or any non-regular entry kind (a
    FIFO, a socket, a device node, or any kind nobody anticipated) —
    whether or not the entry's parent directory names the declared
    symbol. Every non-surrogate reparse tag this module has examined
    (Windows Server Data Deduplication, WOF/system compression, a cloud
    placeholder) is a storage filter, not a redirect, and is admitted
    rather than refused (Judgment Day round 1 fix: refusing on ANY
    non-zero tag was a false-refusal regression against files the
    pre-change code hashed fine). This is not a universal claim about
    every non-surrogate tag Windows defines: `IO_REPARSE_TAG_APPEXECLINK`
    (0x8000001B) does not carry the name-surrogate bit yet stands in for
    another executable path, and is a documented edge whose
    classification is CONTESTED (Judgment Day round 2's two judges did
    not converge on it). It fails CLOSED at the read regardless of which
    reading is right -- CPython's `open()` cannot open a file whose
    reparse tag no filter handles, and `_hash_streamed()`'s `OSError`
    handler turns that into a typed refusal. No such entry is expected under
    an MT5 `bases/` tree. A symlinked/junctioned directory cannot be descended into
    without following it, so it is impossible to know whether it hides
    cache files for the declared symbol; a symlinked file could point
    outside the terminal's own price-cache tree entirely; and a
    non-regular file is refused rather than handed to the streamed
    hasher, where a read could otherwise block indefinitely instead of
    producing a typed refusal.

    `bases_dir` ITSELF (the walk root, never an entry the walk below it
    yields) is classified by the SAME shared rule
    (`tickdata._refuse_if_name_surrogate_or_symlink()`, FIX 2 of the same
    Judgment Day round) from its own `os.lstat()` — never
    `Path.is_dir()`/`Path.is_symlink()`/`Path.is_junction()`, stdlib
    helpers that swallow a failed lstat into `False` and detect only two
    reparse tags, which previously let the root classify a link
    differently than the identical condition one directory deeper.

    The zero-match case is refused rather than returning an empty
    snapshot because an empty snapshot would compare equal to any other
    empty snapshot and would therefore report a successful verification
    while attesting nothing. A HARDLINK is NOT detected by any of these
    checks — indistinguishable from an ordinary file at this layer — and
    that residual is disclosed as a provenance caveat (the bytes at the
    path where the hardlink was found are still hashed, so it cannot hide
    data from the fingerprint) rather than left implied closed."""


class TickDataTooLargeError(TickDataError):
    """Raised by `rtb.tester.tickdata.snapshot_tick_dataset()` when a
    matched cache file exceeds the per-file size cap, or the matched
    files together exceed the per-snapshot size cap — always a refusal,
    never a truncation: a truncated hash would silently attest less
    than the file actually contains."""
