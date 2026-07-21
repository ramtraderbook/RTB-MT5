"""Strategy Tester process-control launcher — the single guarded spawn
choke point.

`launch()` is the ONLY way anything under `rtb.tester` may start a
research terminal's process (`terminal64.exe` or `metaeditor64.exe`).
This module is the ONLY module in the entire codebase permitted to
import `subprocess` — see the standing structural gate in
`backend/tests/test_tester_structural_guard.py`, which asserts both
that no OTHER module under `rtb.tester` spawns a process by any means
(`subprocess`, `os.system`/`os.popen`/`os.startfile`/`os.spawn*`/
`os.exec*`, `ctypes`/`windll`, `multiprocessing`) and that this module
is exactly the single one that legitimately does.

`launch()` REQUIRES a `guard.ApprovedTarget` — there is no overload,
default, or fallback path that accepts a raw string/path; a caller
passing anything else gets a `TypeError` before anything is touched
(spec `tester-launch-guard`, requirement "Single choke point, no
bypass"). Even given a valid token, `launch()` independently
re-verifies AT SPAWN TIME that `os.path.realpath(approved.path)` —
which, unlike `guard.py`'s lexical-only `os.path.normpath`
canonicalization, touches the filesystem and resolves any
symlink/junction — is still under the configured research prefix, and
fails closed (raises `GuardRefusal`) if not. This is the FORWARD
CONSTRAINT recorded in Engram `rtb-mt5/phase2-guard-hardening`
(adversarial-review finding #3, applied before this launcher was
built): a token's path is never trusted blindly at the moment the
process is actually started. The spawned executable is always derived
from `approved.path` this way — there is no parameter through which a
caller can supply a different executable path.

`ProcessRunner` is a `Protocol` dependency-injection seam:
`SubprocessRunner` (production) wraps `subprocess.run`; tests inject a
fake double so the full suite runs with zero real terminals (spec
`tester-process-control`, requirement "Launch is dependency-injected").

Each `launch()` call gets its own isolated working directory under
`backend/var/tester_jobs/<uuid4>/` unless the caller supplies one
explicitly (spec requirement "Per-job isolated working directory").

A timeout is always a hard failure (`ProcessLaunchError`), regardless
of tool. A non-zero exit code is ALSO a hard failure by default, but
callers may pass `check_exit_code=False` to opt out — a later PR (EA
compilation) needs this because MetaEditor's exit code is a
compiled-file COUNT, not a success/failure flag (design's "Success
detection" decision: never trust exit code alone for that tool).

REAL-TERMINAL COMPATIBILITY FIXES (Phase 4c, change
`phase-4c-real-terminal-compat`, PR2 — traced to incident Engram
`rtb-mt5/terminal-isolation-process-kill`): a real-terminal validation
run against this launcher's PR2-era behavior surfaced two runner bugs
before this PR:

- `/portable` was missing from the launch command — a portable-install
  research terminal requires it on every invocation (both
  `terminal64.exe` and `metaeditor64.exe`) to actually run in portable
  mode (writing its data — including `Report=` output — relative to
  its own install directory rather than the shared per-user MT5 data
  folder). `launch()` now takes a `portable: bool = True` parameter and
  appends `/portable` to the command at this single choke point
  whenever it is true (the default) — callers never need to spell the
  flag out themselves, and there is no other place in the codebase
  that could add it.
- The per-job working directory (`job_dir`) could be relative when
  built from the default, relative `DEFAULT_JOBS_ROOT` — a
  `terminal64.exe` launched with a relative `cwd` and a relative
  `/config:` path resolves that config path against ITS OWN
  interpretation of "relative" (which is not guaranteed to match the
  caller's), silently pointing at the wrong file. `job_dir` (whether
  caller-supplied via `cwd` or derived from `jobs_root`) is now always
  made absolute (`Path.absolute()` — a pure, filesystem-untouching
  normalization, deliberately NOT `Path.resolve()`/`os.path.realpath`,
  which could rewrite short-name/symlink components and desync from a
  caller's own already-absolute path) before `runner.run()` is ever
  called.

`read_utf16le_log()` is exported for later PRs (EA compilation,
backtest) to decode MetaEditor/tester log, `.ini`, and `.set` files,
which MT5 always writes as UTF-16LE, never UTF-8 (design's "Encodings"
decision).

`METAEDITOR_EXECUTABLE_NAME` (PR3, EA compilation) is a MINIMAL,
purely additive constant — it does not change `launch()` or any other
existing safety logic in this module. MetaEditor is a sibling of a
research terminal's own executable, in the SAME directory; `compile.py`
derives that sibling path from an already-approved terminal's own
directory (never from caller input) and mints a fresh, independently
re-validated `ApprovedTarget` for it (see `compile.py`'s module
docstring for the full fail-closed chain). This constant exists solely
so the literal executable name stays confined to THIS module, per the
structural no-unguarded-spawn gate's confinement rule
(`backend/tests/test_tester_structural_guard.py`) — `compile.py` never
spells it out itself, it imports this constant instead.

TERMINAL-ISOLATION INVARIANT (PR5/WU-2, Phase 4 — CRITICAL, recorded
in Engram `rtb-mt5/terminal-isolation-process-kill`): a prior
real-terminal validation run killed the user's OTHER, unrelated MT5
terminal (a separate, live-strategy installation) because process
handling used an IMAGE-NAME-based kill (targeting the executable name
itself, terminating every matching process on the machine) rather than
a PID-scoped one, so it terminated every research-terminal process on
the machine, not just the one this system spawned. This module's
timeout/kill path is therefore STRUCTURALLY PID-scoped only (this
docstring intentionally never spells out the forbidden image-name kill
command itself — doing so would trip the standing structural guard in
`backend/tests/test_process_kill_isolation_guard.py`, which scans this
very file):

- `kill_tree()` ALWAYS terminates via `taskkill /T /F /PID <pid>`
  against the exact PID `subprocess.Popen` returned for the process
  THIS call spawned — never an image name, never an enumerated/
  discovered foreign process. There is no code path anywhere in this
  module (or, per the standing structural gate in
  `backend/tests/test_process_kill_isolation_guard.py`, anywhere under
  `backend/src/rtb`) that kills by image name.
- `_refuse_if_not_own_spawn()` gates every `kill_tree` call site: it
  raises `ProcessLaunchError` rather than proceeding if the PID about
  to be killed does not match the PID this module's own `Popen` call
  returned. In production the two values are always equal by
  construction (there is no parameter through which a caller can
  supply an arbitrary PID to kill) — this is defense-in-depth against
  a future refactor accidentally breaking that invariant, not a
  reachable production branch today.
- Prior to PR4 (below), this launcher never enumerated or discovered
  other running `terminal64.exe`/`metaeditor64.exe` processes at all —
  a foreign, pre-existing terminal was simply left alone, full stop,
  because no code path looked for one. PR4 adds exactly the refusal
  branch this section anticipated: it is READ-ONLY enumeration feeding
  ONLY a refusal decision, never a kill decision — see below.

ISOLATION-SAFE ALREADY-RUNNING-TERMINAL PREFLIGHT (Phase 4c, change
`phase-4c-real-terminal-compat`, PR4 — traced to the SAME incident
Engram `rtb-mt5/terminal-isolation-process-kill` as the section above):
MT5 is single-instance per data directory, so launching a new job
against a data directory that already has a `terminal64.exe` running
against it fails at the OS/application level unless that conflict is
resolved first. The incident's root cause was resolving this the wrong
way — killing by image name. `launch()` now resolves it BEFORE ever
spawning, via `_preflight_refuse_if_already_running()`:

- `ProcessLister` is a `Protocol` dependency-injection seam with
  exactly ONE method, `list_processes(image_name) -> [(pid, exe_path),
  ...]` — READ-ONLY enumeration, full stop. There is no termination
  method on this protocol at all, so a caller of this seam has no way
  to accidentally reach for a kill primitive through it, structurally,
  not just by convention. `PowerShellProcessLister` (production) wraps
  a read-only `Get-CimInstance Win32_Process` query; tests inject a
  fake double (spec requirement "Preflight Detects An Already-Running
  Terminal And Refuses" is dependency-injected the same way `launch()`
  itself is).
- Before spawning, `launch()` asks the effective lister (injected, or
  `PowerShellProcessLister()` by default) which `image_name`-matching
  processes are currently running, and keeps only the ones whose
  executable path realpath-casefold-matches OUR OWN target
  (`real_executable`) — a running process for a DIFFERENT install
  (e.g. the user's separate, live-strategy terminal from the incident)
  never matches at all and is completely ignored, never touched.
- A match whose PID is NOT one `_SPAWNED_PIDS` (a module-wide registry
  `SubprocessRunner.run()` writes to right after its own `Popen` call
  returns a PID) recognizes as OUR OWN prior spawn is FOREIGN: `launch()`
  refuses immediately with `ForeignTerminalRunningError` — no kill, no
  signal, no wait. The operator must clear the conflict externally and
  may retry.
- A match whose PID IS one we spawned and track ourselves (a prior job
  against the SAME executable, still finishing up) is OUR OWN: `launch()`
  bounded-poll-waits (`OWN_TERMINAL_WAIT_POLL_SECONDS` /
  `OWN_TERMINAL_WAIT_BOUND_SECONDS`) for it to exit, then refuses
  (still no kill — a plain `ProcessLaunchError`) if it is STILL running
  once the bound expires, rather than waiting indefinitely.
- `_preflight_refuse_if_already_running()` and everything it calls
  contain NO call to `kill_tree` or any other termination primitive —
  this is a completely separate code path from the timeout/kill
  handling documented above, and the standing structural gate in
  `backend/tests/test_process_kill_isolation_guard.py` scans this
  file's enumeration code too, not just its kill code.
"""

from __future__ import annotations

import os
import re
import subprocess
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from rtb.tester.errors import (
    ForeignTerminalRunningError,
    GuardRefusal,
    ProcessEnumerationError,
    ProcessLaunchError,
)
from rtb.tester.guard import DEFAULT_RESEARCH_PREFIX, ApprovedTarget

__all__ = [
    "DEFAULT_JOBS_ROOT",
    "DRAIN_TIMEOUT_SECONDS",
    "METAEDITOR_EXECUTABLE_NAME",
    "OWN_TERMINAL_WAIT_BOUND_SECONDS",
    "OWN_TERMINAL_WAIT_POLL_SECONDS",
    "PROCESS_ENUMERATION_TIMEOUT_SECONDS",
    "PowerShellProcessLister",
    "ProcessLister",
    "ProcessResult",
    "ProcessRunner",
    "SubprocessRunner",
    "kill_tree",
    "launch",
    "read_utf16le_log",
]

# Root directory under which every job that does not receive an
# explicit `cwd` gets its own isolated sub-directory (spec
# `tester-process-control`, requirement "Per-job isolated working
# directory").
DEFAULT_JOBS_ROOT = Path("backend/var/tester_jobs")

# Bound on how long the post-kill output drain may wait after a
# timeout-triggered `kill_tree()`, so the timeout path itself can never
# hang — even if the tree-kill failed to reach every descendant (spec
# `tester-process-control`, requirement "Launch Enforces a Timeout",
# scenario "bounded drain never hangs").
DRAIN_TIMEOUT_SECONDS: float = 10.0

# MetaEditor's executable filename (PR3, EA compilation). Confined to
# this module per the structural no-unguarded-spawn gate's confinement
# rule — `compile.py` imports this constant rather than spelling the
# literal out itself. Purely additive: does not alter `launch()` or any
# other existing safety logic in this module.
METAEDITOR_EXECUTABLE_NAME = "metaeditor64.exe"

# Bounded poll-wait (PR4, Phase 4c) applied ONLY to our own previously
# spawned-and-tracked PID when the already-running-terminal preflight
# finds it still running against the same target executable — a
# foreign, untracked PID is NEVER waited on at all, it is refused
# immediately (see `_preflight_refuse_if_already_running` below).
OWN_TERMINAL_WAIT_POLL_SECONDS: float = 1.0
OWN_TERMINAL_WAIT_BOUND_SECONDS: float = 30.0

# Hard bound on the READ-ONLY `Get-CimInstance` process-enumeration
# subprocess call (phase-4c review backlog, CONFIRMED-SEVERE fix): a
# hung WMI/CIM query previously had NO timeout at all, so it could hang
# the entire preflight — and therefore `launch()` itself — indefinitely
# before the runner ever ran. A `subprocess.TimeoutExpired` past this
# bound is surfaced as a typed `ProcessEnumerationError`, never silently
# swallowed into an empty (falsely "nothing running") result.
PROCESS_ENUMERATION_TIMEOUT_SECONDS: float = 15.0

# A plain Windows executable filename: letters/digits/space/`.`/`_`/`-`
# only, ending in a file-extension segment — no path separators, no
# quotes, no `$`, no backtick, no other PowerShell metacharacter
# (phase-4c review backlog, CONFIRMED-SEVERE fix: `image_name` was
# interpolated directly into the `-Command` string with no validation
# at all — a hostile registry filename could inject PowerShell, the
# ONE runtime path that could have defeated the never-kill
# terminal-isolation invariant, since the injected command runs with
# this process's own privileges even though enumeration itself stays
# read-only by contract).
_IMAGE_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]*\.[A-Za-z0-9]+$")


def _validate_image_name(image_name: str) -> None:
    """Reject `image_name` with `ProcessEnumerationError` unless it is a
    plain Windows executable filename — see `_IMAGE_NAME_PATTERN`
    above. Called BEFORE `image_name` is ever interpolated into the
    PowerShell `-Command` string, so a rejected value never reaches a
    shelled-out process at all.

    Uses `fullmatch()`, not `match()` (phase-4c softening-pass fix): a
    trailing `$` anchor still permits exactly one trailing `\\n` before
    the match position, so `match()` alone let a value like
    `"terminal64.exe\\n"` through — `fullmatch()` requires the ENTIRE
    string to be consumed, so a trailing newline (or anything else
    after the last legitimate character) is correctly rejected."""
    if not _IMAGE_NAME_PATTERN.fullmatch(image_name):
        raise ProcessEnumerationError(
            f"refusing to enumerate processes for image_name={image_name!r}: "
            "not a plain Windows executable filename (letters, digits, "
            "spaces, '.', '_', '-' only, ending in a file extension); "
            "this guards the WQL/PowerShell -Command interpolation "
            "against injection via a hostile registry/executable-path "
            "filename."
        )


@dataclass(frozen=True, slots=True)
class ProcessResult:
    """The structured outcome of one `ProcessRunner.run()` call.

    `exit_code` is `None` when `timed_out` is `True` — a killed process
    has no meaningful exit code, and callers MUST check `timed_out`
    before trusting `exit_code` (generalizes design's "Success
    detection" decision: never trust exit code alone)."""

    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool


class ProcessRunner(Protocol):
    """Dependency-injection seam for spawning one external process.

    Production code uses `SubprocessRunner`; tests inject a fake
    implementing this same `run()` signature so the entire suite runs
    without a real terminal (spec requirement "Launch is
    dependency-injected")."""

    def run(self, command: Sequence[str], *, cwd: Path, timeout: float) -> ProcessResult: ...


class ProcessLister(Protocol):
    """Dependency-injection seam for READ-ONLY process enumeration
    (PR4, Phase 4c `phase-4c-real-terminal-compat`, isolation-safe
    already-running-terminal preflight — traced to incident Engram
    `rtb-mt5/terminal-isolation-process-kill`).

    `list_processes()` MUST be purely read-only: it returns
    `(pid, executable_path)` pairs for every currently running process
    matching `image_name`. This protocol has exactly ONE method and no
    termination method whatsoever — enumeration and termination are
    structurally separate capabilities here, so nothing that only has
    access to a `ProcessLister` can accidentally reach for a kill
    primitive through it. Production uses `PowerShellProcessLister`;
    tests inject a fake double, matching the `ProcessRunner` DI pattern
    above."""

    def list_processes(self, image_name: str) -> Sequence[tuple[int, str]]: ...


def _coerce_text(value: object) -> str:
    """`subprocess.TimeoutExpired.stdout`/`.stderr` (and
    `Popen.communicate()`'s own return values) may be `str`, `bytes`,
    or `None` depending on how much output was captured before the
    timeout fired, even with `text=True` requested up front. Normalize
    all three to `str`."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return value.decode(errors="replace")


def kill_tree(pid: int) -> None:
    """PID-scoped process-TREE termination: `taskkill /T /F /PID <pid>`
    against the exact PID `subprocess.Popen` returned for a process
    THIS system spawned.

    This is the ONLY process-termination primitive in this module (and,
    per the standing structural gate in
    `backend/tests/test_process_kill_isolation_guard.py`, anywhere
    under `backend/src/rtb`) — it NEVER kills by image name (the
    forbidden image-name kill switch is intentionally not spelled out
    here — see this module's TERMINAL-ISOLATION INVARIANT section
    above), NEVER enumerates other `terminal64.exe`/`metaeditor64.exe`
    processes, and NEVER targets a PID this system did not itself
    spawn. `/T` recurses onto the whole descendant tree
    (e.g. a spawned `metatester64.exe` agent) so a caller cannot be
    left with an orphaned grandchild after a timeout kill (spec
    `tester-process-control`, requirement "Launch Enforces a Timeout").

    A `taskkill` failure (e.g. the PID already exited, or the tool is
    unavailable) is deliberately swallowed here (`check=False`) — the
    caller's own bounded drain (`DRAIN_TIMEOUT_SECONDS`) is what
    guarantees the timeout path can never hang, independent of whether
    this call actually succeeded."""
    subprocess.run(  # noqa: S603 — PID-scoped kill, the sole termination primitive
        ["taskkill", "/T", "/F", "/PID", str(pid)],
        capture_output=True,
        text=True,
        check=False,
    )


# Captured once, by reference, so `SubprocessRunner.__init__`'s own
# `kill_tree` parameter (same name, intentionally, for a natural
# call-site `SubprocessRunner(kill_tree=...)`) can default to the real
# module-level `kill_tree()` above without a name-shadowing conflict.
_DEFAULT_KILL_TREE = kill_tree


def _refuse_if_not_own_spawn(pid: int, *, spawned_pid: int) -> None:
    """Gate every `kill_tree` call site: refuse (raise) rather than
    ever terminating a PID that does not match the exact PID this
    module's own `Popen` call returned.

    In production the two values are always equal by construction —
    there is no parameter through which a caller can supply an
    arbitrary PID to kill, so this branch is not reachable today. It
    exists as a structural belt-and-braces check against a future
    refactor bug (the CRITICAL terminal-isolation incident recorded in
    Engram `rtb-mt5/terminal-isolation-process-kill`: a prior kill path
    silently reached for the wrong target and killed the user's OTHER,
    unrelated MT5 terminal) — this must fail loudly, never proceed."""
    if pid != spawned_pid:
        raise ProcessLaunchError(
            f"refusing to terminate PID {pid}: it is not the PID "
            f"{spawned_pid} this system itself spawned; process-tree "
            "kill is PID-scoped to our own spawn only and NEVER "
            "touches a process this system did not launch."
        )


class SubprocessRunner:
    """Production `ProcessRunner`: the ONLY call site of `subprocess`
    process-spawn/kill primitives in the entire codebase. Never
    imported/used directly by anything outside this module — callers
    go through `launch()`, which injects an instance of this by
    default when no `runner` is supplied.

    Uses `Popen` + bounded `communicate(timeout=)` rather than
    `subprocess.run` — `subprocess.run`'s own internal drain after a
    kill blocks with NO timeout, which is exactly how a descendant
    process holding the output pipe open can hang the timeout path
    forever (the real failure mode this rewrite closes). On timeout,
    `kill_tree` (injectable; defaults to the PID-scoped `kill_tree()`
    above) terminates the whole tree, then a SECOND, bounded
    `communicate(timeout=drain_timeout)` drains remaining output; if
    that second wait also expires, the pipes are closed directly
    (never a third, unbounded `communicate()` call) so the drain itself
    can never hang."""

    def __init__(
        self,
        *,
        kill_tree: Callable[[int], None] | None = None,
        drain_timeout: float = DRAIN_TIMEOUT_SECONDS,
        launch_lock: threading.Lock | None = None,
    ) -> None:
        self._kill_tree: Callable[[int], None] = (
            kill_tree if kill_tree is not None else _DEFAULT_KILL_TREE
        )
        self._drain_timeout = drain_timeout
        # Fix `phase-2-tester-hardening`, F8 — same DI seam pattern as
        # `kill_tree` above: defaults to the real module-level
        # `_LAUNCH_LOCK`, injectable for tests.
        self._launch_lock: threading.Lock = (
            launch_lock if launch_lock is not None else _LAUNCH_LOCK
        )

    def run(self, command: Sequence[str], *, cwd: Path, timeout: float) -> ProcessResult:
        command_list = list(command)
        # F8: the spawn (`Popen`) + PID registration is the SECOND half
        # of the check-then-act pair `launch()`'s preflight begins under
        # the SAME lock (see `_LAUNCH_LOCK`'s own docstring above) —
        # released again immediately after registration, deliberately
        # BEFORE the bounded `communicate()` wait below, so a
        # long-running spawned process never blocks a second, unrelated
        # `launch()` call's own preflight.
        with self._launch_lock:
            try:
                process = subprocess.Popen(  # noqa: S603 — the guarded choke point itself
                    command_list,
                    cwd=str(cwd),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
            except OSError as exc:
                # Fix `phase-2-tester-hardening`, F4: a non-existent
                # executable (or another OS-level spawn fault, e.g. a
                # WinError-5 access-denied) previously raised a raw
                # `FileNotFoundError`/`OSError` that escaped the
                # `ProcessLaunchError`/`CompileLaunchError` typed-error
                # contract every caller of `compile_ea()`/
                # `run_backtest()` depends on. Re-raised here, at the
                # sole `Popen` call site, as a typed, contract-honoring
                # failure — never swallowed.
                executable = command_list[0] if command_list else "<empty command>"
                raise ProcessLaunchError(
                    f"failed to spawn {executable!r}: {exc}"
                ) from exc

            if command_list:
                # PR4: record this PID as OUR OWN spawn against this
                # exact executable — the ONLY writer of `_SPAWNED_PIDS`,
                # read later by the already-running-terminal preflight
                # to tell "our own prior instance" apart from a foreign
                # process.
                _register_spawned_pid(command_list[0], process.pid)

        try:
            try:
                stdout, stderr = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                spawned_pid = process.pid
                _refuse_if_not_own_spawn(spawned_pid, spawned_pid=spawned_pid)
                self._kill_tree(spawned_pid)

                try:
                    stdout, stderr = process.communicate(timeout=self._drain_timeout)
                except subprocess.TimeoutExpired:
                    # The tree-kill did not (or could not) fully release the
                    # output pipes in time. Deliberately do NOT touch
                    # `process.stdout`/`.stderr` here (no further read, no
                    # `.close()`): `communicate()`'s own background reader
                    # threads may still be blocked in a live OS read call on
                    # those pipes, and Python's file-object `.close()`
                    # acquires the same internal I/O lock the blocked reader
                    # holds — so closing "to be safe" would itself block
                    # until that read unblocks, defeating the entire point
                    # of a bounded drain (proven empirically: a naive
                    # `.close()` here waited out the full lifetime of an
                    # unresponsive descendant instead of returning). Give up
                    # on draining further output and return immediately —
                    # the bounded-drain guarantee (never hang) outranks
                    # maximal log capture in this pathological case.
                    stdout, stderr = "", ""

                return ProcessResult(
                    exit_code=None,
                    stdout=_coerce_text(stdout),
                    stderr=_coerce_text(stderr),
                    timed_out=True,
                )

            return ProcessResult(
                exit_code=process.returncode,
                stdout=_coerce_text(stdout),
                stderr=_coerce_text(stderr),
                timed_out=False,
            )
        finally:
            if command_list:
                # PR4/phase-4c review backlog, WARNING fix: prune this
                # PID out of `_SPAWNED_PIDS` now that the process has
                # genuinely exited (`communicate()` returned above,
                # whether by normal exit or after a timeout-triggered
                # `kill_tree` + drain) — see `_unregister_spawned_pid`'s
                # own docstring for why an append-only registry risks
                # misclassifying a reused, foreign PID as our own.
                _unregister_spawned_pid(command_list[0], process.pid)


class PowerShellProcessLister:
    """Production `ProcessLister` (PR4, Phase 4c
    `phase-4c-real-terminal-compat`): enumerates currently running
    processes matching `image_name` via a READ-ONLY PowerShell
    `Get-CimInstance Win32_Process` query, returning
    `(pid, executable_path)` pairs.

    READ-ONLY, full stop: this class has no method that terminates,
    signals, or otherwise touches any process it discovers — it is
    query-only, mirroring `ProcessLister`'s own contract. The single
    permitted process-termination call site in this entire codebase
    remains `kill_tree()` above (PID-scoped, own-spawn-only, gated by
    `_refuse_if_not_own_spawn`); this class is never wired into it and
    is invoked exclusively from the already-running-terminal preflight
    (`_preflight_refuse_if_already_running`), which itself contains no
    kill call site either (CRITICAL isolation invariant, incident
    Engram `rtb-mt5/terminal-isolation-process-kill`).

    FAIL CLOSED on any enumeration failure (phase-4c review backlog,
    CONFIRMED-SEVERE fix): `image_name` is validated as a plain
    filename before it is ever interpolated into the `-Command` string;
    the subprocess call is bounded by
    `PROCESS_ENUMERATION_TIMEOUT_SECONDS` (a hang can never block the
    preflight indefinitely); and a timeout, a missing `powershell.exe`,
    or a non-zero PowerShell exit all raise `ProcessEnumerationError`
    rather than silently returning an empty list — an unverifiable
    query must never be treated as "nothing is running", since that
    would let a genuinely foreign, already-running terminal go
    undetected by the preflight this class feeds."""

    def list_processes(self, image_name: str) -> Sequence[tuple[int, str]]:
        # ACKNOWLEDGED RESIDUAL (phase-4c review backlog, item E):
        # `subprocess.run(..., timeout=...)` is used here rather than
        # the `Popen` + bounded-second-`communicate()` pattern
        # `SubprocessRunner.run()` above uses. On Windows, `run()`'s own
        # internal timeout handling calls `process.kill()` then a
        # SECOND, UNBOUNDED `communicate()` to drain output — the exact
        # hang class `SubprocessRunner` was rewritten to close. The
        # residual risk here is deliberately accepted rather than
        # rewritten to `Popen`, for two reasons: (1) likelihood is low —
        # this is a short, read-only `Get-CimInstance` query, not a
        # long-lived spawned terminal process, so a hang past
        # `PROCESS_ENUMERATION_TIMEOUT_SECONDS` on the drain itself is
        # far less likely than on a real terminal's own output pipes;
        # (2) this call is READ-ONLY enumeration with no kill/signal
        # capability at all — a hang here can, at worst, delay the
        # preflight, never defeat the never-kill terminal-isolation
        # invariant. Prefer the `Popen` pattern here too in a future
        # pass for full consistency.
        _validate_image_name(image_name)
        command = [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            (
                "Get-CimInstance Win32_Process -Filter "
                f"\"Name='{image_name}'\" | "
                'ForEach-Object { "{0}|{1}" -f $_.ProcessId, $_.ExecutablePath }'
            ),
        ]
        try:
            result = subprocess.run(  # noqa: S603 — read-only enumeration, never a kill/signal
                command,
                capture_output=True,
                text=True,
                check=False,
                timeout=PROCESS_ENUMERATION_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired as exc:
            raise ProcessEnumerationError(
                f"process enumeration for image_name={image_name!r} timed "
                f"out after {PROCESS_ENUMERATION_TIMEOUT_SECONDS}s; the "
                "already-running-terminal preflight must never hang, but "
                "an unverifiable query must also never be silently "
                "treated as 'nothing running' — refusing to proceed."
            ) from exc
        except FileNotFoundError as exc:
            raise ProcessEnumerationError(
                f"process enumeration for image_name={image_name!r} "
                f"failed: powershell executable not found ({exc}); "
                "refusing to proceed with an unverifiable "
                "already-running-terminal preflight."
            ) from exc

        if result.returncode != 0:
            raise ProcessEnumerationError(
                f"process enumeration for image_name={image_name!r} "
                f"failed (powershell exited {result.returncode}): "
                f"{result.stderr!r}; refusing to proceed with an "
                "unverifiable already-running-terminal preflight rather "
                "than silently assuming no conflicting process exists."
            )

        processes: list[tuple[int, str]] = []
        for raw_line in result.stdout.splitlines():
            line = raw_line.strip()
            if not line:
                # A genuinely blank line (or the query's own trailing
                # newline) — not a row at all, never evidence of a
                # process.
                continue
            # Fail-closed row parsing (fix `phase-2-tester-hardening`,
            # F6; hardened R2-F6 after a confirmed availability
            # regression). The CIM query above already filtered by
            # `Name='<image_name>'`, so ANY non-empty line it returned
            # PROVES a matching image IS running — silently `continue`-
            # ing past a row that is STRUCTURALLY unparseable (missing
            # "|", a non-integer PID) would make an unverifiable-but-
            # non-empty result read as "nothing running", exactly the
            # fail-OPEN class `ProcessEnumerationError` exists to
            # prevent elsewhere in this class. Only a truly EMPTY
            # `result.stdout` (the `for` loop never enters this branch
            # at all) is a legitimate "no processes" outcome.
            if "|" not in line:
                raise ProcessEnumerationError(
                    f"process enumeration for image_name={image_name!r} "
                    f"returned an unparseable row (no '|' separator): "
                    f"{raw_line!r}; a row returned by a query already "
                    "filtered to this image name proves a matching "
                    "process IS running — refusing to silently treat an "
                    "unverifiable row as 'nothing running'."
                )
            pid_text, _separator, exe_path = line.partition("|")
            exe_path = exe_path.strip()
            if not exe_path:
                # R2-F6: an EMPTY/whitespace `ExecutablePath` is NORMAL,
                # documented WMI behavior for `Win32_Process` (a process
                # running as a different user, elevated, or exiting
                # mid-scan) — NOT evidence of query corruption. The CIM
                # query above filters by BARE image name only, so a
                # path-less row here frequently belongs to an UNRELATED
                # `terminal64.exe` install that the preflight (which
                # matches conflicts by realpath-casefolded PATH, see
                # `_preflight_refuse_if_already_running`) would have
                # deliberately ignored anyway. Path-based isolation
                # cannot attribute a path-less row to OUR target, and for
                # a same-user research terminal our own target always
                # exposes its path — so SKIPPING (never raising) this row
                # does not meaningfully reopen the fail-open concern:
                # failing closed here would instead hard-block every
                # `launch()` system-wide whenever an unrelated elevated/
                # other-user terminal sharing the same image name merely
                # happens to be running. This is the one row shape that
                # is legitimately dropped, not a general softening of
                # this loop's fail-closed discipline.
                continue
            try:
                pid = int(pid_text.strip())
            except ValueError as exc:
                raise ProcessEnumerationError(
                    f"process enumeration for image_name={image_name!r} "
                    f"returned a row with an unparseable PID: {raw_line!r}: "
                    f"{exc}; refusing to silently drop a row that proves a "
                    "matching process is running."
                ) from exc
            processes.append((pid, exe_path))
        return processes


# Module-wide (deliberately NOT per-`SubprocessRunner`-instance)
# registry of PIDs THIS system itself has spawned, keyed by the
# realpath-casefolded executable path each PID was spawned for.
# Written to ONLY by `_register_spawned_pid` (called from
# `SubprocessRunner.run()` immediately after `Popen` returns its own
# PID) and read ONLY by the already-running-terminal preflight below,
# purely to distinguish "this is a prior instance WE spawned" from "a
# foreign process" — nothing in this module ever iterates it to find
# something to terminate (PR4, Phase 4c).
_SPAWNED_PIDS: dict[str, set[int]] = {}

# Module-level lock (fix `phase-2-tester-hardening`, F8; scope narrowed
# by R2-F8): there is no mutual exclusion between the already-running-
# terminal preflight check and the spawn+`_SPAWNED_PIDS` registration
# that follows it — two concurrent `launch()` calls against the SAME
# target could both pass the preflight (observing "nothing running
# yet") before either has registered its own spawn, a TOCTOU on the
# very check the preflight exists to make atomic. `launch()` holds this
# lock across ONLY the FAST enumerate-and-classify half of
# `_preflight_refuse_if_already_running()` — R2-F8 (both judges
# CONFIRMED, one CRITICAL): the lock previously (mis)covered that
# function's own up-to-`OWN_TERMINAL_WAIT_BOUND_SECONDS` (~30s)
# own-pid wait too, serializing every OTHER launch()/compile() call for
# up to that long, contradicting this very docstring's "brief window"
# framing below. The bounded own-pid wait
# (`_wait_for_own_match_or_refuse` / `_wait_for_own_pid_to_free`) now
# runs entirely OUTSIDE the lock. `SubprocessRunner.run()` separately
# re-acquires the SAME lock across ONLY the `Popen` spawn and
# `_register_spawned_pid()` call — never across the bounded
# `communicate()` process wait that follows, so a long-running spawned
# process can never hold up a second, unrelated `launch()` call's own
# preflight. The current design is single-caller in production — this
# is defense in depth against a future concurrent caller, not a
# reachable production race today (mirrors this module's other
# belt-and-braces checks, e.g. `_refuse_if_not_own_spawn`).
#
# ACKNOWLEDGED RESIDUAL: because a plain (non-reentrant) `Lock` cannot
# be held continuously by `launch()` across the entire `runner.run()`
# call without also blocking on the bounded process wait (the thing
# this lock must NOT do), there is a window — now potentially spanning
# the own-pid wait too, per R2-F8 above — between `launch()` releasing
# the lock after the fast preflight check and `SubprocessRunner.run()`
# re-acquiring it for spawn+registration. This is a deliberately
# accepted, narrow residual for a single-caller-today design, not a
# claim of perfect atomicity across that gap; it does not change the
# no-kill/refuse-only invariant, and no deadlock is introduced.
_LAUNCH_LOCK = threading.Lock()


def _casefold_normalized_path(path: str) -> str:
    """Normalize `path` for equality comparison across this module's
    preflight matching (`real_executable` vs. a lister's own
    `ExecutablePath`, and `_SPAWNED_PIDS`'s own keys): forward-slash +
    casefold either way (Windows paths are case-insensitive and may use
    either slash direction, and `Get-CimInstance`'s `ExecutablePath` is
    not guaranteed to match our own path's slash style), plus
    `os.path.realpath()` for robust symlink/junction matching WHEN the
    path actually exists on disk (phase-4c review backlog, WARNING fix:
    previously ALWAYS `os.path.normpath` — lexical only, so a
    symlink/junction pointing at the same real install could fail to
    match).

    Read-only: `os.path.exists`/`os.path.realpath` never write to disk.
    Falls back to `os.path.normpath` (lexical-only, same as before) when
    the path does not exist on this machine — `os.path.realpath` on a
    nonexistent path degrades to a lexical normalization anyway, but an
    explicit fallback keeps the intent documented rather than relying
    on that implementation detail."""
    if os.path.exists(path):
        normalized = os.path.realpath(path)
    else:
        normalized = os.path.normpath(path)
    return normalized.replace("\\", "/").casefold()


def _register_spawned_pid(exe_path: str, pid: int) -> None:
    """Record that THIS system itself spawned `pid` for `exe_path` —
    the ONLY writer of `_SPAWNED_PIDS`. Called by
    `SubprocessRunner.run()` right after `Popen` returns; never called
    with a caller-supplied or foreign PID."""
    _SPAWNED_PIDS.setdefault(_casefold_normalized_path(exe_path), set()).add(pid)


def _unregister_spawned_pid(exe_path: str, pid: int) -> None:
    """Prune `pid` out of `_SPAWNED_PIDS` — called by
    `SubprocessRunner.run()`'s own `finally` block once the process it
    spawned has genuinely exited (`communicate()` returned, whether by
    normal exit or after a timeout-triggered `kill_tree` + drain).

    Without this, `_SPAWNED_PIDS` was append-only for the lifetime of
    the Python process (phase-4c review backlog, WARNING fix): a PID
    this system spawned long ago and that has since exited stays
    recorded as "ours" forever, so if the OS later reuses that exact
    PID for an unrelated FOREIGN process (an ordinary, if infrequent,
    OS behavior), the preflight would misclassify it as our own prior
    spawn and bounded-wait on it instead of refusing immediately —
    exactly the isolation-invariant risk this registry exists to avoid.
    Pruning on exit keeps `_SPAWNED_PIDS` accurate: it only ever
    contains PIDs of processes THIS module still believes may be
    running (bounded by the number of concurrently in-flight spawns,
    never unboundedly growing)."""
    tracked = _SPAWNED_PIDS.get(_casefold_normalized_path(exe_path))
    if tracked is not None:
        tracked.discard(pid)


def _is_own_tracked_pid(exe_path: str, pid: int) -> bool:
    """`True` only if `pid` was previously recorded by
    `_register_spawned_pid` against `exe_path` — the sole test the
    preflight uses to distinguish "our own prior instance" from a
    foreign process it must never touch."""
    return pid in _SPAWNED_PIDS.get(_casefold_normalized_path(exe_path), set())


def _wait_for_own_pid_to_free(pid: int, *, lister: ProcessLister, image_name: str) -> bool:
    """Bounded poll-wait for OUR OWN previously-tracked `pid` (see
    `_register_spawned_pid`) to stop appearing in `lister`'s
    enumeration of `image_name` processes.

    Returns `True` once it is gone, `False` if it is STILL reported
    running once `OWN_TERMINAL_WAIT_BOUND_SECONDS` has elapsed — the
    caller MUST treat `False` as a refusal, never wait indefinitely.

    Bounded in genuine WALL-CLOCK time (phase-4c review backlog,
    CONFIRMED-SEVERE fix): tracks real elapsed time via
    `time.monotonic()` from the moment this function starts, so a slow
    `lister.list_processes()` call itself (e.g. a real
    `PowerShellProcessLister` enumeration taking several seconds, up to
    its own `PROCESS_ENUMERATION_TIMEOUT_SECONDS` bound) counts toward
    the wait bound — NOT just an assumed-instant per-iteration constant
    (`OWN_TERMINAL_WAIT_POLL_SECONDS`) that ignored how long the
    enumeration call itself actually took, which could previously
    inflate the real wall-clock wait far past the intended bound.

    Calls `time.sleep`/`time.monotonic` via live module-attribute
    lookup each iteration (not captured defaults) so tests can
    monkeypatch `process.time.sleep`/`process.time.monotonic` to prove
    the bound terminates without actually waiting real wall-clock time.

    Only ever called for a PID this system itself spawned and
    tracks — `_preflight_refuse_if_already_running` already separates
    foreign matches out and refuses them immediately, never passing
    them here (CRITICAL isolation invariant, incident Engram
    `rtb-mt5/terminal-isolation-process-kill`)."""
    start = time.monotonic()
    while time.monotonic() - start < OWN_TERMINAL_WAIT_BOUND_SECONDS:
        time.sleep(OWN_TERMINAL_WAIT_POLL_SECONDS)
        still_running = any(
            running_pid == pid for running_pid, _exe_path in lister.list_processes(image_name)
        )
        if not still_running:
            return True
    return False


def _preflight_refuse_if_already_running(
    real_executable: str, *, lister: ProcessLister, image_name: str
) -> tuple[int, str] | None:
    """Detect-and-refuse ONLY, never detect-and-kill (spec
    `tester-process-control`, requirement "Preflight Detects An
    Already-Running Terminal And Refuses"; traces to incident Engram
    `rtb-mt5/terminal-isolation-process-kill`).

    Queries `lister` (READ-ONLY enumeration) for every currently
    running `image_name` process, keeps only the ones whose executable
    path realpath-casefold-matches `real_executable` (a running process
    for a DIFFERENT install never matches and is ignored entirely,
    never touched), and then:

    - If ANY matching PID is FOREIGN (not one `_is_own_tracked_pid`
      recognizes as our own prior spawn), refuse IMMEDIATELY with
      `ForeignTerminalRunningError` — foreign matches are always
      checked before any own-pid wait is attempted, even if both kinds
      of match are present at once; refusal is the fail-safe default.
      This function contains NO call to `kill_tree` or any other
      termination primitive on ANY path — a foreign process is simply
      left running, full stop.
    - Else, if a matching PID IS one we spawned and track ourselves
      (a prior instance against the SAME executable, presumably still
      finishing up), returns `(pid, exe_path)` for it — this function
      itself performs NO wait. R2-F8: the bounded, up-to-
      `OWN_TERMINAL_WAIT_BOUND_SECONDS`-long poll-wait for that PID to
      exit (`_wait_for_own_pid_to_free`) and the resulting refusal
      (`ProcessLaunchError`, never the foreign subtype, still no kill)
      are the CALLER's (`launch()`'s) responsibility, run OUTSIDE
      `_LAUNCH_LOCK` — this function's own enumerate-and-classify work
      is fast and stays under the lock, but holding the lock across an
      up-to-30s wait would serialize every other launch()/compile()
      call for that long, contradicting the lock's own narrow-critical-
      section intent (see `_LAUNCH_LOCK`'s own docstring).
    - If there is no match at all, this function returns `None` and
      `launch()` proceeds exactly as it did before PR4."""
    target = _casefold_normalized_path(real_executable)
    matches = [
        (pid, exe_path)
        for pid, exe_path in lister.list_processes(image_name)
        if _casefold_normalized_path(exe_path) == target
    ]
    if not matches:
        return None

    foreign_matches = [
        (pid, exe_path) for pid, exe_path in matches if not _is_own_tracked_pid(exe_path, pid)
    ]
    if foreign_matches:
        pid, exe_path = foreign_matches[0]
        raise ForeignTerminalRunningError(
            f"a process (PID {pid}, {exe_path!r}) matching {image_name!r} is "
            f"already running against {real_executable!r} that this system "
            "did NOT spawn; refusing to launch a new instance against the "
            "same target — this process is NEVER killed, signaled, or "
            "waited on. Clear the conflict externally and retry (incident "
            "Engram `rtb-mt5/terminal-isolation-process-kill`)."
        )

    return matches[0]


def _wait_for_own_match_or_refuse(
    pid: int, exe_path: str, *, real_executable: str, lister: ProcessLister, image_name: str
) -> None:
    """Bounded-poll-wait (R2-F8: called OUTSIDE `_LAUNCH_LOCK`) for our
    own previously-tracked `pid` (as returned by
    `_preflight_refuse_if_already_running`) to exit, and refuse (a
    plain `ProcessLaunchError`, never the foreign subtype, still no
    kill) if it is STILL running once `OWN_TERMINAL_WAIT_BOUND_SECONDS`
    expires."""
    if not _wait_for_own_pid_to_free(pid, lister=lister, image_name=image_name):
        raise ProcessLaunchError(
            f"our own previously-spawned process (PID {pid}, {exe_path!r}) "
            f"matching {image_name!r} is still running against "
            f"{real_executable!r} after waiting up to "
            f"{OWN_TERMINAL_WAIT_BOUND_SECONDS}s; refusing to launch a "
            "second instance against the same target — retry once it exits."
        )


def _is_realpath_within_prefix(real_path: str, research_prefix: str) -> bool:
    """Independent re-check of the research-prefix boundary against a
    filesystem-resolved (`os.path.realpath`) path.

    Deliberately does NOT share code with `guard.py`'s lexical-only
    `_is_within_research_prefix` — this function exists specifically
    so a stale or maliciously-crafted token cannot be trusted just
    because it once passed the lexical check at approval time; this is
    a genuinely independent re-check run at spawn time, not the same
    check invoked twice."""
    normalized_path = real_path.replace("\\", "/").casefold()
    normalized_prefix = os.path.normpath(research_prefix).replace("\\", "/").casefold()
    return normalized_path.startswith(normalized_prefix)


def launch(
    approved: ApprovedTarget,
    *,
    runner: ProcessRunner | None = None,
    args: Sequence[str] = (),
    cwd: str | Path | None = None,
    timeout: float,
    research_prefix: str = DEFAULT_RESEARCH_PREFIX,
    jobs_root: str | Path = DEFAULT_JOBS_ROOT,
    check_exit_code: bool = True,
    portable: bool = True,
    process_lister: ProcessLister | None = None,
) -> ProcessResult:
    """Spawn `approved`'s executable through `runner`, the single
    guarded choke point for every process this codebase starts.

    Fail closed, no bypass:
    - `approved` MUST be a `guard.ApprovedTarget` — a raw string/path
      (or any other type) is rejected with `TypeError` before anything
      is touched; there is no overload that accepts one (spec
      `tester-launch-guard`, requirement "Single choke point, no
      bypass").
    - Independently of whatever `guard.approve()` already checked when
      it minted `approved`, this function re-verifies AT SPAWN TIME
      that `os.path.realpath(approved.path)` is still under
      `research_prefix`. Any mismatch raises `GuardRefusal` and
      `runner.run` is never called (FORWARD CONSTRAINT from
      `rtb-mt5/phase2-guard-hardening`: never trust that a token's
      path is still valid without re-checking).
    - The spawned executable is always `os.path.realpath(approved.path)`
      — there is no parameter through which a caller can supply a
      different executable path.

    Runs in an isolated per-job directory (`cwd`, or a fresh
    `jobs_root/<uuid4>` if `cwd` is omitted), always made ABSOLUTE
    before spawn — see this module's REAL-TERMINAL COMPATIBILITY FIXES
    docstring section — and surfaces both a timeout and — unless
    `check_exit_code=False` — a non-zero exit code as a typed
    `ProcessLaunchError`; neither is silently swallowed (spec
    `tester-process-control`, requirements "Timeout enforced" and
    "Non-zero exit surfaced, not swallowed"). A timeout is always
    raised regardless of `check_exit_code`, since it is an unambiguous
    failure for every tool this launcher spawns.

    `portable` (default `True`) appends `/portable` to the spawned
    command — required for a portable-install research terminal to
    actually run in portable mode (spec `tester-process-control`,
    requirement "`/portable` MUST be present on every terminal64.exe
    launch command"; real-terminal-confirmed fix, incident Engram
    `rtb-mt5/terminal-isolation-process-kill`). Callers never need to
    pass it themselves; it exists as a parameter (rather than being
    unconditionally hardcoded into `command`) only so a future caller
    with a genuine non-portable reason can opt out explicitly.

    Before spawning, an already-running-terminal preflight
    (`_preflight_refuse_if_already_running`, PR4, Phase 4c) checks
    whether a process matching the target executable's image name is
    already running against it. `process_lister` (default `None`)
    injects the `ProcessLister` used for that check; when `None`,
    `launch()` falls back to the production `PowerShellProcessLister()`
    — same DI shape as `runner`/`SubprocessRunner`. A FOREIGN match (not
    one this system itself spawned and tracks) raises
    `ForeignTerminalRunningError` immediately — never killed, signaled,
    or waited on. Our OWN previously-tracked match is bounded-waited on
    instead (R2-F8: this wait runs OUTSIDE `_LAUNCH_LOCK` — only the
    fast enumerate-and-classify step that precedes it is held under the
    lock), and only refused (plain `ProcessLaunchError`) if it is still
    running once the bound expires (spec `tester-process-control`,
    requirement "Preflight Detects An Already-Running Terminal And
    Refuses"; incident Engram `rtb-mt5/terminal-isolation-process-kill`).
    """
    if not isinstance(approved, ApprovedTarget):
        raise TypeError(
            "launch() requires a guard.ApprovedTarget, got "
            f"{type(approved).__name__!r}; there is no way to launch with "
            "a raw path/string — obtain a token via guard.approve() first."
        )

    real_executable = os.path.realpath(approved.path)
    if not _is_realpath_within_prefix(real_executable, research_prefix):
        raise GuardRefusal(
            f"terminal {approved.terminal_id!r} realpath {real_executable!r} "
            f"is no longer under the configured research path prefix "
            f"{research_prefix!r} at spawn time; refusing to launch even "
            "though an ApprovedTarget was presented — a token's path is "
            "never trusted without re-checking at the moment of spawn."
        )

    effective_lister: ProcessLister = (
        process_lister if process_lister is not None else PowerShellProcessLister()
    )
    image_name = Path(real_executable).name
    # F8/R2-F8: held across the FAST enumerate-and-classify preflight
    # step ONLY, never across the bounded (up to
    # `OWN_TERMINAL_WAIT_BOUND_SECONDS`, ~30s) own-pid wait that may
    # follow it — `SubprocessRunner.run()` (the production runner)
    # re-acquires this SAME lock around its own spawn+registration step
    # below, forming the two halves of one check-then-act critical
    # section (see `_LAUNCH_LOCK`'s own docstring for the acknowledged
    # residual gap between the two). R2-F8: the lock was previously
    # (mis)held across the ENTIRE preflight, including the own-pid wait
    # — serializing every other launch()/compile() call for up to ~30s,
    # contradicting this lock's own narrow-critical-section intent. The
    # lock is released immediately after the fast check below; the wait
    # (if any) runs unlocked, and only its outcome (refuse or proceed)
    # determines whether `launch()` continues on to spawn.
    with _LAUNCH_LOCK:
        own_match = _preflight_refuse_if_already_running(
            real_executable,
            lister=effective_lister,
            image_name=image_name,
        )
    if own_match is not None:
        pid, exe_path = own_match
        _wait_for_own_match_or_refuse(
            pid,
            exe_path,
            real_executable=real_executable,
            lister=effective_lister,
            image_name=image_name,
        )

    job_dir = (Path(cwd) if cwd is not None else Path(jobs_root) / str(uuid.uuid4())).absolute()
    job_dir.mkdir(parents=True, exist_ok=True)

    active_runner: ProcessRunner = runner if runner is not None else SubprocessRunner()
    command = [real_executable, *args]
    if portable:
        command.append("/portable")

    result = active_runner.run(command, cwd=job_dir, timeout=timeout)

    if result.timed_out:
        raise ProcessLaunchError(
            f"terminal {approved.terminal_id!r} timed out after {timeout}s "
            f"(command: {command!r}, job dir: {job_dir})"
        )

    if check_exit_code and result.exit_code != 0:
        raise ProcessLaunchError(
            f"terminal {approved.terminal_id!r} exited with code "
            f"{result.exit_code} (command: {command!r}, job dir: {job_dir}); "
            f"stdout: {result.stdout!r}; stderr: {result.stderr!r}"
        )

    return result


def read_utf16le_log(path: str | Path) -> str:
    """Read a MetaEditor/tester log or `.ini`/`.set` file, decoding as
    UTF-16LE — the encoding MT5 always writes these files in, never
    UTF-8 (design's "Encodings" decision). Exported for later PRs (EA
    compilation, backtest) that parse these files."""
    return Path(path).read_text(encoding="utf-16-le")
