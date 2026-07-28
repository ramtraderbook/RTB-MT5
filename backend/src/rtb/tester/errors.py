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
    "CompileError",
    "CompileLaunchError",
    "ConfigError",
    "ForeignTerminalRunningError",
    "GuardRefusal",
    "ProcessEnumerationError",
    "ProcessLaunchError",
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
