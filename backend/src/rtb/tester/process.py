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
- This launcher never enumerates or discovers other running
  `terminal64.exe`/`metaeditor64.exe` processes, and never kills a
  process it did not itself spawn — a foreign, pre-existing terminal
  is simply left alone, full stop. Should a future caller ever need
  exclusivity against a foreign terminal, the correct behavior is to
  REFUSE (raise, telling the operator) rather than kill it; this
  module intentionally contains no code path that kills anything it
  did not spawn, so no such refusal branch is even reachable —
  spawning a NEW code path that killed a foreign process would be the
  regression this invariant exists to prevent.
"""

from __future__ import annotations

import os
import subprocess
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from rtb.tester.errors import GuardRefusal, ProcessLaunchError
from rtb.tester.guard import DEFAULT_RESEARCH_PREFIX, ApprovedTarget

__all__ = [
    "DEFAULT_JOBS_ROOT",
    "DRAIN_TIMEOUT_SECONDS",
    "METAEDITOR_EXECUTABLE_NAME",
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
    ) -> None:
        self._kill_tree: Callable[[int], None] = (
            kill_tree if kill_tree is not None else _DEFAULT_KILL_TREE
        )
        self._drain_timeout = drain_timeout

    def run(self, command: Sequence[str], *, cwd: Path, timeout: float) -> ProcessResult:
        process = subprocess.Popen(  # noqa: S603 — this is the guarded choke point itself
            list(command),
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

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
    `jobs_root/<uuid4>` if `cwd` is omitted) and surfaces both a
    timeout and — unless `check_exit_code=False` — a non-zero exit
    code as a typed `ProcessLaunchError`; neither is silently
    swallowed (spec `tester-process-control`, requirements "Timeout
    enforced" and "Non-zero exit surfaced, not swallowed"). A timeout
    is always raised regardless of `check_exit_code`, since it is an
    unambiguous failure for every tool this launcher spawns.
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

    job_dir = Path(cwd) if cwd is not None else Path(jobs_root) / str(uuid.uuid4())
    job_dir.mkdir(parents=True, exist_ok=True)

    active_runner: ProcessRunner = runner if runner is not None else SubprocessRunner()
    command = [real_executable, *args]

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
