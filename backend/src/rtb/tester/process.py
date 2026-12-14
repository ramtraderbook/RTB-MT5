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

Progress-supervised timeouts append only bounded phase, backlog and report
state tokens; unknown covers unavailable observation or an unknown sample.
Tester INI symbol observation retains exact writer-accepted broker names.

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

import base64
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path, PureWindowsPath
from typing import Protocol

from rtb.jobs_root import DEFAULT_JOBS_ROOT
from rtb.process_inventory import (
    ProcessInfo,
    canonical_executable,
    list_terminal_processes,
    process_fingerprint,
    same_executable,
)
from rtb.tester.errors import (
    ForeignTerminalRunningError,
    GuardRefusal,
    OwnedJournalSealError,
    ProcessEnumerationError,
    ProcessExitCodeError,
    ProcessLaunchError,
    ProcessTimeoutError,
)
from rtb.tester.exploratory import M1OhlcDatasetIdentity, M1OhlcIdentityAccumulator
from rtb.tester.guard import DEFAULT_RESEARCH_PREFIX, ApprovedTarget, resolve_research_prefix
from rtb.tester.journal import JournalAppendReader
from rtb.tester.provider_diagnostics import (
    DEFAULT_MARKET_DATA_RETRY_POLICY,
    MarketDataAcquisitionError,
    MarketDataRetryPolicy,
    acquire_market_data_range,
    sanitized_mt5_last_error,
    sanitized_provider_text,
)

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
    "OwnedTerminalLease",
    "owned_terminal_process",
    "require_owned_terminal_lease",
    "require_owned_terminal_ready",
    "read_utf16le_log",
]

# Root directory under which every job that does not receive an
# explicit `cwd` gets its own isolated sub-directory (spec
# `tester-process-control`, requirement "Per-job isolated working
# directory").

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

# Bounds graceful WM_CLOSE and authenticated owned-process-tree cleanup.
# This is separate from startup readiness and caller operation timeouts.
OWNED_TERMINAL_CLEANUP_TIMEOUT_SECONDS: float = 15.0

# The professional evidence authority belongs only to the orchestrating
# process. MT5 and MetaEditor need the rest of the inherited environment,
# but must never receive the key that can authenticate persisted evidence.
_PROFESSIONAL_EVIDENCE_KEY_ENV = "RTB_PROFESSIONAL_EVIDENCE_KEY"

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


class OwnedProcessRunner:
    """ProcessRunner that owns the exact Job tree and seals its artifacts."""

    def __init__(
        self,
        *,
        owner_name: str,
        terminal_data_dir: str | Path,
        lease_sha256: str,
        journal_path: str | Path,
        report_path: str | Path | None = None,
        launcher: object | None = None,
        journal_ready: Callable[[bytes], bool] | None = None,
        journal_diagnostics: Callable[[bytes], tuple[str, ...]] | None = None,
        journal_canary: Callable[[bytes], bool] | None = None,
        startup_wait_seconds: float = 60.0,
        journal_wait_seconds: float = 5.0,
        journal_mode: str = "append",
        journal_reader: JournalAppendReader | None = None,
        runtime_timeout_seconds: float | None = None,
        progress_observer: object | None = None,
        inactivity_timeout_seconds: float | None = None,
        runtime_deadline: float | None = None,
        progress_supervision: bool = False,
    ) -> None:
        from rtb.owned_process import OwnedProcessLauncher

        self.owner_name = owner_name
        self.terminal_data_dir = Path(terminal_data_dir)
        self.lease_sha256 = lease_sha256
        self.journal_path = Path(journal_path)
        self.report_path = Path(report_path) if report_path is not None else None
        self.launcher = launcher or OwnedProcessLauncher()
        self.journal_ready = journal_ready
        self.journal_diagnostics = journal_diagnostics
        self.journal_canary = journal_canary
        self.startup_wait_seconds = startup_wait_seconds
        self.journal_wait_seconds = journal_wait_seconds
        self.journal_reader = journal_reader
        self.runtime_timeout_seconds = runtime_timeout_seconds
        self.progress_observer = progress_observer
        self.progress_supervision = progress_supervision
        self.inactivity_timeout_seconds = inactivity_timeout_seconds
        self.runtime_deadline = runtime_deadline
        self.stop_reason: str | None = None
        self.progress_state = None
        if journal_mode not in {"append", "replace"}:
            raise ProcessLaunchError("owned journal mode must be append or replace")
        self.journal_mode = journal_mode
        self.origin = None
        self.artifact_evidence = None
        self.owned_composite_sha256 = None

    def run(self, command: Sequence[str], *, cwd: Path, timeout: float) -> ProcessResult:
        del cwd
        from rtb.owned_process import owned_artifact_composite_sha256

        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or timeout <= 0
            or timeout > sys.float_info.max
            or not math.isfinite(timeout)
        ):
            raise ProcessLaunchError("owned tester timeout must be finite positive seconds")
        runtime_timeout = self.runtime_timeout_seconds
        if runtime_timeout is not None and (
            isinstance(runtime_timeout, bool)
            or not isinstance(runtime_timeout, (int, float))
            or runtime_timeout <= 0
            or runtime_timeout > sys.float_info.max
            or not math.isfinite(runtime_timeout)
        ):
            raise ProcessLaunchError("owned runtime timeout must be finite positive seconds")
        for value in (self.inactivity_timeout_seconds, self.runtime_deadline):
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, (int, float))
                or value <= 0 or value > sys.float_info.max or not math.isfinite(value)
            ):
                raise ProcessLaunchError("owned progress bounds must be finite positive seconds")
        if (self.inactivity_timeout_seconds is not None and self.progress_observer is None
                and not self.progress_supervision):
            raise ProcessLaunchError("inactivity bound requires a progress observer")
        runtime_deadline = self.runtime_deadline
        if runtime_deadline is not None and time.monotonic() >= runtime_deadline:
            self.stop_reason = "authorized_total_deadline"
            return ProcessResult(None, "", "", True)
        report_path = self.report_path or self._report_path_from_command(command)
        if self.journal_reader is not None:
            self.journal_reader.begin()
            self.journal_path = self.journal_reader.initial_path

        observer = self.progress_observer
        if observer is None and self.progress_supervision:
            observer = self._progress_observer_from_command(command, report_path)
        if observer is not None:
            try:
                observer.begin()
            except Exception:
                observer = None  # Unavailable observation never grants inactivity authority.
        if runtime_deadline is not None and time.monotonic() >= runtime_deadline:
            self.stop_reason = "authorized_total_deadline"
            return ProcessResult(None, "", "", True)
        owned, origin = self.launcher.start_attested(
            self.owner_name,
            tuple(command),
            terminal_data_dir=self.terminal_data_dir,
            lease_sha256=self.lease_sha256,
            journal_path=self.journal_path,
            report_path=report_path,
            journal_mode=self.journal_mode,
            environment=_sanitized_child_environment(),
        )
        try:
            if runtime_deadline is not None and time.monotonic() >= runtime_deadline:
                self.stop_reason = "authorized_total_deadline"
                owned.request_termination()
                try:
                    owned.communicate_tree(tree_timeout=DRAIN_TIMEOUT_SECONDS)
                except TimeoutError:
                    pass
                return ProcessResult(None, "", "", True)
            owned.resume()
            started = time.monotonic()
            if runtime_deadline is None and runtime_timeout is not None:
                runtime_deadline = started + runtime_timeout
            last_key = None
            last_progress = None

            def poll_progress():
                nonlocal last_key, last_progress
                try:
                    sample = observer.sample()
                except Exception:
                    sample = None
                self.progress_state = sample
                if (sample is None or sample.phase != "finalization"
                        or not sample.inactivity_authority):
                    last_key = last_progress = None
                    return
                now = time.monotonic()
                if runtime_deadline is not None and now >= runtime_deadline:
                    return
                key = (sample.phase, sample.token)
                if key != last_key:
                    last_key, last_progress = key, now
                elif (self.inactivity_timeout_seconds is not None and last_progress is not None
                      and now - last_progress >= self.inactivity_timeout_seconds):
                    self.stop_reason = "possible_report_finalization_stall"
                    raise TimeoutError(self.stop_reason)
            if self.journal_canary is not None:
                if (
                    not isinstance(self.startup_wait_seconds, (int, float))
                    or not math.isfinite(self.startup_wait_seconds)
                    or self.startup_wait_seconds <= 0
                ):
                    raise ProcessLaunchError("owned startup wait must be finite positive seconds")
                deadline = time.monotonic() + self.startup_wait_seconds
                while True:
                    appended = self._journal_append(origin)
                    if self.journal_canary(appended):
                        break
                    if runtime_deadline is not None and time.monotonic() >= runtime_deadline:
                        self.stop_reason = (
                            "authorized_total_deadline" if self.runtime_deadline is not None
                            else "runtime_timeout"
                        )
                        owned.request_termination()
                        try:
                            owned.communicate_tree(tree_timeout=DRAIN_TIMEOUT_SECONDS)
                        except TimeoutError:
                            pass
                        return ProcessResult(None, "", "", True)
                    if time.monotonic() >= deadline:
                        owned.request_termination()
                        owned.communicate_tree(tree_timeout=timeout)
                        raise OwnedJournalSealError("owned journal capability canary was absent")
                    time.sleep(0.05)
            try:
                if runtime_deadline is None and observer is None:
                    exit_code, stdout, stderr = owned.communicate_tree(tree_timeout=timeout)
                else:
                    options = {"tree_timeout": DRAIN_TIMEOUT_SECONDS}
                    if runtime_deadline is not None:
                        options["runtime_deadline"] = runtime_deadline
                    if observer is not None:
                        options["on_poll"] = poll_progress
                    exit_code, stdout, stderr = owned.communicate_tree(**options)
            except TimeoutError:
                if self.stop_reason is None:
                    self.stop_reason = (
                        "authorized_total_deadline" if self.runtime_deadline is not None
                        else "runtime_timeout"
                    )
                owned.request_termination()
                if runtime_deadline is None:
                    owned.communicate_tree(tree_timeout=timeout)
                else:
                    try:
                        owned.communicate_tree(tree_timeout=DRAIN_TIMEOUT_SECONDS)
                    except TimeoutError:
                        pass
                return ProcessResult(None, "", "", True)
            # MetaTester publishes its per-run Agent journal only after the
            # completed Job's owner handles are released. Ownership evidence
            # is already finalized by communicate_tree(); close is idempotent
            # and seal_artifacts reads only that finalized state plus files.
            owned.close()
            if self.journal_ready is not None:
                if (
                    not isinstance(self.journal_wait_seconds, (int, float))
                    or not math.isfinite(self.journal_wait_seconds)
                    or self.journal_wait_seconds <= 0
                ):
                    raise ProcessLaunchError(
                        "owned journal wait must be finite positive seconds"
                    )
                deadline = time.monotonic() + self.journal_wait_seconds
                while True:
                    if self.journal_reader is not None:
                        appended = self.journal_reader.read_bytes()
                    else:
                        current = (
                            self.journal_path.read_bytes()
                            if self.journal_path.exists()
                            else b""
                        )
                        appended = (
                            current
                            if self.journal_mode == "replace"
                            else current[origin.journal_before_size :]
                        )
                    if self.journal_ready(appended):
                        break
                    if time.monotonic() >= deadline:
                        raise OwnedJournalSealError(
                            _journal_seal_timeout_message(appended, self.journal_diagnostics)
                        )
                    time.sleep(0.05)
            evidence = owned.seal_artifacts(
                origin,
                journal_path=self.journal_path,
                report_path=report_path,
                logical_journal_append=(
                    self.journal_reader.read_bytes() if self.journal_reader is not None else None
                ),
            )
            self.origin = origin
            self.artifact_evidence = evidence
            self.owned_composite_sha256 = owned_artifact_composite_sha256(origin, evidence)
            return ProcessResult(exit_code, stdout, stderr, False)
        finally:
            owned.close()

    def _journal_append(self, origin: object) -> bytes:
        if self.journal_reader is not None:
            return self.journal_reader.read_bytes()
        current = self.journal_path.read_bytes() if self.journal_path.exists() else b""
        return current if self.journal_mode == "replace" else current[origin.journal_before_size :]

    def _progress_observer_from_command(self, command: Sequence[str], report: Path):
        """Attribute observation only to the generated Tester config, or return unknown."""
        from rtb.tester.config_gen import _reject_control_characters
        from rtb.tester.errors import ConfigError
        from rtb.tester.progress import ProgressObserver

        try:
            configs = [arg[8:] for arg in command if arg.startswith('/config:')]
            if len(configs) != 1:
                return None
            raw = Path(configs[0]).read_bytes()
            text = raw.decode('utf-16-le' if b'\x00' in raw else 'utf-8').lstrip('\ufeff')
            fields = {}
            in_tester = False
            for line in text.split('\n'):
                line = line.removesuffix('\r')
                _reject_control_characters('ini line', line)
                if line.startswith('[') and line.endswith(']'):
                    in_tester = line == '[Tester]'
                elif in_tester and '=' in line:
                    key, _, value = line.partition('=')
                    if key in fields:
                        return None
                    fields[key] = value if key == 'Symbol' else value.strip()
            expert = fields['Expert']
            path = PureWindowsPath(expert)
            if (not expert or path.is_absolute() or path.drive or
                    any(part in {'.', '..'} for part in path.parts) or
                    not expert.lower().endswith('.ex5')):
                return None
            symbol, period = fields['Symbol'], fields['Period']
            if not symbol or not re.fullmatch(
                r'(?:M(?:1|2|3|4|5|6|10|12|15|20|30)|H(?:1|2|3|4|6|8|12)|D1|W1|MN1)',
                period,
            ):
                return None
            start = datetime.strptime(fields['FromDate'], '%Y.%m.%d')
            end = datetime.strptime(fields['ToDate'], '%Y.%m.%d')
            if start > end:
                return None
            return ProgressObserver(
                self.journal_path, report, expert='Experts\\' + str(path), symbol=symbol,
                timeframe=period, start=start.strftime('%Y.%m.%d 00:00'),
                end=end.strftime('%Y.%m.%d 00:00'),
                allow_initial_replacement=self.journal_mode == 'replace',
            )
        except (OSError, UnicodeError, KeyError, ValueError, ConfigError):
            return None

    def _report_path_from_command(self, command: Sequence[str]) -> Path:
        config_arg = next((value for value in command if value.startswith("/config:")), None)
        if config_arg is None:
            raise ValueError("owned tester command lacks a config path")
        config_path = Path(config_arg.removeprefix("/config:"))
        raw = config_path.read_bytes()
        text = raw.decode("utf-16-le") if b"\x00" in raw else raw.decode("utf-8")
        report = next(
            (
                line.partition("=")[2].strip()
                for line in text.splitlines()
                if line.startswith("Report=")
            ),
            "",
        )
        if not report or Path(report).name != report:
            raise ValueError("owned tester config lacks a safe report name")
        return self.terminal_data_dir / f"{report}.htm"


def _journal_seal_timeout_message(
    appended: bytes, diagnostics: Callable[[bytes], tuple[str, ...]] | None,
) -> str:
    """Render only bounded reason tokens; journal content is never surfaced."""
    reasons: tuple[str, ...] = ()
    if diagnostics is not None:
        try:
            candidates = diagnostics(appended)
        except Exception:
            candidates = ()
        reasons = tuple(
            reason for reason in candidates[:16]
            if isinstance(reason, str) and re.fullmatch(r"[a-z0-9_]{1,64}", reason)
        )
    suffix = "" if not reasons else "; " + ", ".join(f"reason={reason}" for reason in reasons)
    return "owned journal did not expose required sealed evidence" + suffix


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


def _sanitized_child_environment() -> dict[str, str]:
    """Copy the environment without the professional evidence authority.

    The comparison is case-insensitive because Windows environment variable
    names are case-insensitive. A fresh mapping preserves every unrelated
    MT5/runtime variable without mutating the parent environment.
    """
    authority_name = _PROFESSIONAL_EVIDENCE_KEY_ENV.casefold()
    return {key: value for key, value in os.environ.items() if key.casefold() != authority_name}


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
        # R2-2 fix (apply `phase-2-concurrency-hardening`, round 2): the
        # instance-private `self._launch_lock` (and its `launch_lock`
        # constructor parameter) this class used to have is REMOVED.
        # Round 1 (C2 fix) used it to scope the standalone
        # (`on_spawned is None`) spawn+register critical section to
        # this instance's own calls — but that per-instance lock never
        # actually serialized `_SPAWNED_PIDS` register/unregister
        # against a DIFFERENT `SubprocessRunner` instance, or against
        # `launch()`'s own per-target lock, in the first place (the
        # false C3 invariant this round's fix closes). The guard is now
        # provided directly by `_register_spawned_pid()` itself, which
        # unconditionally acquires `exe_path`'s per-target `RLock`
        # (`_lock_for_target()`) around its own mutation — the single,
        # correct serialization point for `_SPAWNED_PIDS`, for every
        # call site, with no separate per-instance lock needed.

    def _spawn_and_register(self, command_list: list[str], cwd: str) -> subprocess.Popen:
        """`Popen` + `_register_spawned_pid` — `_register_spawned_pid`
        holds `exe_path`'s per-target `RLock` itself (R2-2 fix, apply
        `phase-2-concurrency-hardening` round 2) around its own
        mutation, so this method needs no lock of its own around
        either step: `Popen` itself requires no synchronization, and
        the registration is now self-serializing regardless of whether
        the caller (`launch()`'s externally-held per-target lock via
        the `on_spawned` callback path, or a bare standalone `run()`
        call) already holds that same lock on this thread — safe by
        construction because the per-target lock is reentrant."""
        try:
            process = subprocess.Popen(  # noqa: S603 — the guarded choke point itself
                command_list,
                cwd=cwd,
                env=_sanitized_child_environment(),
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
            raise ProcessLaunchError(f"failed to spawn {executable!r}: {exc}") from exc

        if command_list:
            # PR4: record this PID as OUR OWN spawn against this
            # exact executable — the ONLY writer of `_SPAWNED_PIDS`,
            # read later by the already-running-terminal preflight
            # to tell "our own prior instance" apart from a foreign
            # process.
            _register_spawned_pid(command_list[0], process.pid)
        return process

    def run(
        self,
        command: Sequence[str],
        *,
        cwd: Path,
        timeout: float,
        on_spawned: Callable[[], None] | None = None,
    ) -> ProcessResult:
        """`on_spawned` (GROUP 1 redesign, apply
        `phase-2-concurrency-hardening`, C2 fix): an optional callback
        invoked EXACTLY ONCE, immediately after spawn+registration
        (whether it succeeded or `_spawn_and_register` raised), and
        BEFORE the bounded `communicate()` wait below.

        `launch()`'s own default (no `runner` injected) code path
        passes its per-target lock's `.release` method here: it
        already holds that lock across its own preflight-classify +
        bounded own-pid wait + this spawn step as ONE unbroken
        critical section (the C2 fix — the previous two-separately-
        locked-halves design left a TOCTOU gap in which two concurrent
        `launch()` calls against the SAME target could both pass
        preflight and both spawn). This callback is how that lock gets
        released at exactly the right moment — right after
        registration, never held across the long `communicate()` wait
        that follows.

        A caller that instead INJECTS a real `SubprocessRunner`
        directly into `launch()` (`runner=SubprocessRunner()`) takes
        the OTHER branch of `launch()`'s own `if runner is not None`
        — no `on_spawned` hook is wired in there, so `on_spawned` is
        `None` here too, and `target_lock` stays held by `launch()`
        across THIS ENTIRE `run()` call. `_register_spawned_pid()`
        (inside `_spawn_and_register()` below) and this same call's own
        `finally`-block `_unregister_spawned_pid()` therefore both
        re-acquire that SAME per-target lock, on the SAME thread, while
        `launch()` still holds it — a latent deadlock under round 1's
        plain `Lock` (R2-2, CONFIRMED), now safe because
        `_lock_for_target()` returns an `RLock` (reentrant same-thread
        re-acquisition, still fully mutually-exclusive cross-thread).

        When `on_spawned` is `None` for the OTHER reason — every DIRECT
        standalone `run()` call in this module's own test suite, which
        never goes through `launch()` at all — `run()` needs no lock of
        its own around `_spawn_and_register()` either (R2-2 fix,
        removing the previous per-instance `self._launch_lock`):
        `_register_spawned_pid()` is now unconditionally
        self-serializing via the same per-target `RLock`."""
        command_list = list(command)
        cwd_str = str(cwd)

        if on_spawned is not None:
            try:
                process = self._spawn_and_register(command_list, cwd_str)
            finally:
                # Released exactly once, whether spawn succeeded or
                # `_spawn_and_register` raised `ProcessLaunchError` —
                # the caller's per-target lock must never leak held on
                # a failed spawn.
                on_spawned()
        else:
            process = self._spawn_and_register(command_list, cwd_str)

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
        except OSError as exc:
            # T2 (apply `phase-2-concurrency-hardening`): only
            # `TimeoutExpired` and `FileNotFoundError` were mapped to
            # `ProcessEnumerationError` -- a generic `OSError` (e.g. a
            # real `PermissionError` spawning `powershell.exe`)
            # previously escaped this module's typed-error contract
            # untyped. Broader than (and, since `FileNotFoundError` IS
            # an `OSError` subclass, redundant with) the branch above,
            # kept separately for its own specific message; fails
            # closed the same way -- an unverifiable enumeration must
            # never be read as "nothing running".
            raise ProcessEnumerationError(
                f"process enumeration for image_name={image_name!r} "
                f"failed with an OS-level error ({exc}); refusing to "
                "proceed with an unverifiable already-running-terminal "
                "preflight."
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
            try:
                pid = int(pid_text.strip())
            except ValueError as exc:
                raise ProcessEnumerationError(
                    f"process enumeration for image_name={image_name!r} "
                    f"returned a row with an unparseable PID: {raw_line!r}: "
                    f"{exc}; refusing to silently drop a row that proves a "
                    "matching process is running."
                ) from exc
            # R2-F6 / C1 fix (apply `phase-2-concurrency-hardening`):
            # an EMPTY/whitespace `ExecutablePath` is NORMAL, documented
            # WMI behavior for `Win32_Process` (a process running as a
            # different user, elevated, or exiting mid-scan) — NOT
            # evidence of query corruption. R2-F6 originally SKIPPED
            # (`continue`d) this row entirely here, reasoning that a
            # path-less row can never be path-matched to our own target
            # anyway. C1 (CONFIRMED HIGH, Judgment Day round 2):
            # skipping it here made the row invisible EVEN WHEN it was
            # actually reporting OUR OWN previously-spawned PID
            # (transiently null-pathed) — the path-only preflight could
            # then never see it, letting a second spawn proceed
            # unchecked. The row is now SURFACED unconditionally, as
            # `(pid, "")` — classification (own-via-tracked-PID vs.
            # untracked-and-ignored) now happens one layer up, in
            # `_preflight_refuse_if_already_running`, which alone knows
            # the SPECIFIC target being launched (this function only
            # ever sees the bare `image_name`, which may legitimately
            # match several different real target paths).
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

# GROUP 1 redesign (apply `phase-2-concurrency-hardening`, C2 fix,
# Judgment Day round 2 CRITICAL finding): the single, module-wide
# `_LAUNCH_LOCK` this used to be (fix `phase-2-tester-hardening`, F8;
# scope narrowed by R2-F8) left a genuine TOCTOU gap — R2-F8 explicitly
# released the lock BEFORE the bounded own-pid wait, and
# `SubprocessRunner.run()` separately RE-ACQUIRED it only around its own
# spawn+registration step. Two concurrent `launch()` calls against the
# SAME target could both pass the preflight (observing "nothing running
# yet") and both reach spawn before either had registered — a genuine,
# CONFIRMED double-spawn, not just an "acknowledged residual" as the
# old docstring here previously (mis)characterized it.
#
# Replaced with a PER-TARGET lock registry: every distinct executable
# path gets its OWN lock (an `RLock` — see the R2-2 addendum just below
# this paragraph), looked up via `_lock_for_target()` below. `launch()`
# now acquires ONE target's lock at the very start and holds it,
# unbroken, across preflight-classify + the bounded own-pid
# wait + the spawn (`Popen`) + `_register_spawned_pid()` — releasing it
# only once that whole check-then-act sequence has completed, and always
# BEFORE the long `communicate()` backtest wait (see `SubprocessRunner
# .run()`'s `on_spawned` parameter, which is how the release is threaded
# through to the exact right moment). This makes the critical section
# genuinely atomic per target: a second concurrent `launch()` call
# against the SAME target cannot even begin its own preflight until the
# first has fully spawned-and-registered (or refused). A concurrent
# `launch()` call against a DIFFERENT target uses a DIFFERENT lock
# object and is never blocked by this one at all — unlike the old single
# global lock, unrelated targets no longer serialize against each other.
# R2-2 (apply `phase-2-concurrency-hardening`, round 2 — latent
# deadlock + false C3 invariant fix): per-target locks are
# `threading.RLock`, not a plain `threading.Lock`. A plain `Lock` is
# non-reentrant, and TWO real code paths legitimately re-acquire the
# SAME target's lock on the SAME thread:
#
# 1. A caller that injects a real `SubprocessRunner` into `launch()`
#    (`runner=SubprocessRunner()`, never a test double) — `launch()`
#    holds `target_lock` across the ENTIRE `runner.run()` call (the
#    `runner is not None` branch has no `on_spawned` hook to release it
#    early), and `run()`'s own `finally` block calls
#    `_unregister_spawned_pid()`, which itself acquires the SAME
#    per-target lock. With a plain `Lock` this is an immediate
#    same-thread deadlock (and a permanently leaked lock for that
#    target, since `target_lock.release()` is never reached either).
# 2. `_register_spawned_pid()` (below) now ALSO acquires the per-target
#    lock around its own mutation, consistently with
#    `_unregister_spawned_pid()` — but the production `launch()` path
#    already holds that same lock when `_register_spawned_pid()` runs
#    (via `SubprocessRunner.run()`'s `on_spawned` callback path), so
#    that call site re-acquires it on the same thread too.
#
# `RLock` permits both same-thread re-acquisitions to proceed
# immediately (a no-op re-entry, only released once the outermost
# `release()`/context-manager exit runs) while still preserving the
# ORIGINAL cross-thread mutual-exclusion guarantee this registry exists
# for: a DIFFERENT thread attempting to acquire the same target's lock
# still blocks exactly as before, unaffected by which lock type is
# used — `RLock` only changes same-thread re-entrant behavior.
#
# R2-5 (apply `phase-2-concurrency-hardening`, round 2, SUGGESTION —
# documentation only, no eviction added): `_TARGET_LOCKS` is
# INTENTIONALLY UNBOUNDED — entries are created on first use
# (`_lock_for_target()`) and NEVER removed for the lifetime of the
# Python process. This is deliberately acceptable, not an oversight:
# the key space is bounded in practice by the small, STATIC set of
# distinct research-terminal (and derived MetaEditor) executable paths
# this codebase ever launches — `config/terminals.yaml`'s `research`
# terminals, a handful at most, never an unbounded/attacker-controlled
# or per-request value — so this registry can never grow meaningfully
# large over a process's lifetime. Do not add eviction/expiry here
# without a genuine dynamic-target use case to justify the added
# complexity.
_TARGET_LOCKS_META_LOCK = threading.Lock()
_TARGET_LOCKS: dict[str, threading.RLock] = {}


def _lock_for_target(real_executable: str) -> threading.RLock:
    """Return the single `threading.RLock` instance for
    `real_executable` (keyed by the same `_casefold_normalized_path()`
    normalization used everywhere else in this module for path
    equality), creating it on first use.

    `_TARGET_LOCKS_META_LOCK` guards ONLY the dict lookup/insert itself
    — a brief, uncontended critical section — never the per-target lock
    it returns, so looking up one target's lock can never be blocked by
    another target's launch()/spawn() in progress.

    `RLock`, not a plain `Lock` (R2-2 fix, apply
    `phase-2-concurrency-hardening` round 2) — see this module's
    `_TARGET_LOCKS` docstring above for the two same-thread
    re-acquisition paths this closes (a caller-injected real
    `SubprocessRunner`'s own `_unregister_spawned_pid` call, and
    `_register_spawned_pid` now also locking, both of which run on a
    thread that may already hold this exact lock via `launch()`).
    Cross-thread mutual exclusion — the atomicity guarantee this
    registry exists for — is completely unaffected: a different thread
    still blocks on `.acquire()` exactly as it did with a plain
    `Lock`."""
    key = _casefold_normalized_path(real_executable)
    with _TARGET_LOCKS_META_LOCK:
        lock = _TARGET_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _TARGET_LOCKS[key] = lock
        return lock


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
    return canonical_executable(path)


def _register_spawned_pid(exe_path: str, pid: int) -> None:
    """Record that THIS system itself spawned `pid` for `exe_path` —
    the ONLY writer of `_SPAWNED_PIDS` other than `_unregister_spawned_pid`
    below. Called ONLY by `SubprocessRunner._spawn_and_register()`
    right after `Popen` returns; never called with a caller-supplied
    or foreign PID.

    R2-2 fix (apply `phase-2-concurrency-hardening`, round 2 — false C3
    invariant, CONFIRMED): C3 (round 1) claimed every call site was
    ALREADY running under `real_executable`'s per-target lock and left
    this function deliberately unlocked — false for the standalone
    `run()` path (`on_spawned is None`), where the mutation ran under
    `SubprocessRunner`'s own PER-INSTANCE lock instead, never the
    per-target one, so a concurrent `launch()` preflight read (or the
    per-target-locked `_unregister_spawned_pid`) was not actually
    serialized against it. This function now ACQUIRES
    `exe_path`'s per-target lock (`_lock_for_target()`) itself, around
    the mutation, exactly like `_unregister_spawned_pid` below —
    unconditionally, on every call site, so the stated invariant is now
    genuinely true: ALL `_SPAWNED_PIDS` mutations/reads for a given
    target are serialized by that target's single `RLock`, full stop.

    Safe against the production `launch()` path re-acquiring this same
    lock on the same thread (`SubprocessRunner.run()`'s `on_spawned`
    callback path, where `launch()` already holds `target_lock` when
    this runs) ONLY because that lock is now an `RLock`
    (`_lock_for_target()`'s own docstring) — a plain `Lock` would
    self-deadlock here."""
    target_lock = _lock_for_target(exe_path)
    with target_lock:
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
    never unboundedly growing).

    C3 fix (apply `phase-2-concurrency-hardening`): ACQUIRES
    `exe_path`'s per-target lock itself, briefly, around the
    mutation — closing the CONFIRMED gap where a prior version of this
    function mutated `_SPAWNED_PIDS` completely unlocked, so a
    concurrent preflight for the same target could observe a
    torn/mid-mutation state of the shared `set`.

    R2-2 fix (round 2, latent A-2 deadlock): by the time this runs, the
    caller's own held lock (if any) has USUALLY already been released
    — the production `on_spawned`-callback path releases `launch()`'s
    per-target lock right after registration, well before the
    `communicate()` wait this function runs after. But a caller that
    injects a real `SubprocessRunner` directly into `launch()`
    (`runner=SubprocessRunner()`, the `runner is not None` branch,
    which has no `on_spawned` hook) holds `target_lock` across `run()`'s
    ENTIRE call — so this function's own `_lock_for_target()` acquire
    HERE happens on a thread that ALREADY holds that exact lock. This
    is now safe (and correct — same-thread re-entry, not a race)
    because `_lock_for_target()` returns an `RLock`, not a plain
    `Lock`; the same-thread re-acquire simply nests rather than
    deadlocking, and cross-thread callers are unaffected."""
    target_lock = _lock_for_target(exe_path)
    with target_lock:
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
    running `image_name` process and classifies each row:

    - A row whose executable path realpath-casefold-matches
      `real_executable` is a match for OUR target.
    - C1 fix (apply `phase-2-concurrency-hardening`, CONFIRMED HIGH):
      a row with an EMPTY/null executable path (`PowerShellProcessLister`
      now surfaces these instead of silently dropping them — see its
      own docstring) can never be path-matched directly. It is still
      treated as a match for OUR target via a PID-FALLBACK: if its PID
      is one `_is_own_tracked_pid` recognizes as OUR OWN previously
      registered spawn for `real_executable` specifically, it IS a
      match (the row is simply reporting a transient null path for a
      process we know we started — e.g. exiting mid-scan). Only when
      the PID is NOT one of our own tracked spawns is the row skipped
      — an untracked, path-less row cannot be attributed to our
      target at all (it is most likely an unrelated install sharing
      the same bare image name), and failing closed on it would
      hard-block `launch()` system-wide whenever any such unrelated
      process happens to be running (R2-F6's original availability
      concern, still honored).
    - A row whose path is non-empty but does NOT match `real_executable`
      is a DIFFERENT install entirely — never matches, never even
      considered, left completely alone.

    Having collected every match:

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
      itself performs NO wait; `launch()` (GROUP 1 redesign, C2 fix)
      calls `_wait_for_own_match_or_refuse()` for it WHILE STILL
      HOLDING `real_executable`'s per-target lock (`_lock_for_target()`)
      — unlike the OLD single-global-lock design, this is now correct:
      it only serializes a concurrent launch() call against the SAME
      target, never an unrelated one (which uses a different lock
      object entirely).
    - If there is no match at all, this function returns `None` and
      `launch()` proceeds exactly as it did before PR4."""
    target = _casefold_normalized_path(real_executable)
    matches: list[tuple[int, str]] = []
    for pid, exe_path in lister.list_processes(image_name):
        if exe_path:
            if _casefold_normalized_path(exe_path) == target:
                matches.append((pid, exe_path))
            # else: a running process for a DIFFERENT install — never
            # matches, ignored entirely, never touched.
            continue
        # C1 fix: an empty/null path row — PID-fallback against THIS
        # specific target's own tracked spawns (see docstring above).
        if _is_own_tracked_pid(real_executable, pid):
            matches.append((pid, exe_path))
        # else: untracked, path-less row — cannot be attributed to our
        # target; skipped (preserves the R2-F6 availability fix).

    if not matches:
        return None

    foreign_matches = [
        (pid, exe_path)
        for pid, exe_path in matches
        # A match with an empty `exe_path` was ALREADY proven own-
        # tracked (against `real_executable`) by the PID-fallback
        # above — look ownership up against `real_executable` in that
        # case, never against the empty string itself.
        if not _is_own_tracked_pid(exe_path or real_executable, pid)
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
    """Bounded-poll-wait for our own previously-tracked `pid` (as
    returned by `_preflight_refuse_if_already_running`) to exit, and
    refuse (a plain `ProcessLaunchError`, never the foreign subtype,
    still no kill) if it is STILL running once
    `OWN_TERMINAL_WAIT_BOUND_SECONDS` expires.

    GROUP 1 redesign (apply `phase-2-concurrency-hardening`, C2 fix):
    `launch()` now calls this WHILE STILL HOLDING `real_executable`'s
    per-target lock (`_lock_for_target()`) — a deliberate reversal of
    the prior R2-F8 design, which ran this wait OUTSIDE the (then
    global, single) lock specifically to avoid serializing every OTHER
    target's launch()/compile() call for up to
    `OWN_TERMINAL_WAIT_BOUND_SECONDS`. With PER-TARGET locking that
    concern no longer applies: holding this target's own lock across
    its own wait only ever blocks a SECOND concurrent launch() call
    against this SAME target (which is exactly the atomicity C2
    requires), and never blocks a launch() call against any OTHER
    target, which holds a completely different lock object."""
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
      that `os.path.realpath(approved.path)` is still under the
      research boundary. Any mismatch raises `GuardRefusal` and
      `runner.run` is never called (FORWARD CONSTRAINT from
      `rtb-mt5/phase2-guard-hardening`: never trust that a token's
      path is still valid without re-checking).
    - The boundary that check uses is the TOKEN's own
      `approved.research_prefix`, never the caller's `research_prefix`
      argument (change `tester-single-research-boundary`). The argument
      is an ASSERTION about which boundary the caller believes it is
      launching under: one denoting a different boundary raises
      `GuardRefusal` before the spawn-time check runs, rather than
      quietly winning over the boundary the upstream write-containment
      checks use. Note the consequence for a caller holding a token
      minted with a NON-default prefix: omitting the argument leaves it
      at `DEFAULT_RESEARCH_PREFIX` and is refused as a disagreement --
      pass `approved.research_prefix`.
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
    instead, and only refused (plain `ProcessLaunchError`) if it is
    still running once the bound expires (spec `tester-process-control`,
    requirement "Preflight Detects An Already-Running Terminal And
    Refuses"; incident Engram `rtb-mt5/terminal-isolation-process-kill`).

    GROUP 1 redesign (apply `phase-2-concurrency-hardening`, C2 fix,
    Judgment Day round 2 CRITICAL finding): the already-running-terminal
    preflight-classify step, the bounded own-pid wait, and the spawn
    (`Popen`) + PID-registration step are now ONE unbroken critical
    section, serialized per TARGET executable (`_lock_for_target()`) —
    acquired once at the very start of this function, released exactly
    once, either by `SubprocessRunner.run()`'s `on_spawned` callback
    (production path — released immediately after registration, still
    well BEFORE the long `communicate()` backtest wait) or by this
    function's own `finally` below (every other path: a refusal before
    spawn, or a caller-injected test `runner`). This closes the prior
    TOCTOU gap in which two concurrent `launch()` calls against the SAME
    target could both pass the preflight and both spawn — see
    `_TARGET_LOCKS`'s own module-level docstring for the full history. A
    concurrent `launch()` call against a DIFFERENT target acquires a
    DIFFERENT lock object and is never blocked by this one.
    """
    if not isinstance(approved, ApprovedTarget):
        raise TypeError(
            "launch() requires a guard.ApprovedTarget, got "
            f"{type(approved).__name__!r}; there is no way to launch with "
            "a raw path/string — obtain a token via guard.approve() first."
        )

    # ONE boundary per token (change `tester-single-research-boundary`):
    # the token's own `research_prefix` is the authority, and a caller
    # argument that denotes a different boundary is refused here rather
    # than silently winning over the boundary the write-containment
    # checks use. See `guard.resolve_research_prefix()` for why a split
    # that every current caller happens to close is still worth making
    # structural.
    research_prefix = resolve_research_prefix(approved, research_prefix)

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

    # C2 fix: acquired ONCE, on this thread, and held as ONE critical
    # section across preflight-classify + bounded own-pid wait + spawn
    # + registration (see this function's own docstring above). Never
    # re-acquired on this thread — `_release_target_lock_once()` below
    # is the ONLY release path, guarded by `lock_released` so it is
    # safe to call more than once (e.g. from both
    # `SubprocessRunner.run()`'s `on_spawned` callback AND this
    # function's own outer `finally`).
    target_lock = _lock_for_target(real_executable)
    lock_released = False

    def _release_target_lock_once() -> None:
        nonlocal lock_released
        if not lock_released:
            lock_released = True
            target_lock.release()

    target_lock.acquire()
    try:
        own_match = _preflight_refuse_if_already_running(
            real_executable,
            lister=effective_lister,
            image_name=image_name,
        )
        if own_match is not None:
            pid, exe_path = own_match
            # C2 fix: called WHILE STILL HOLDING `target_lock` — see
            # `_wait_for_own_match_or_refuse`'s own docstring for why
            # this is correct (and safe) under per-target locking,
            # unlike under the old single global lock.
            _wait_for_own_match_or_refuse(
                pid,
                exe_path,
                real_executable=real_executable,
                lister=effective_lister,
                image_name=image_name,
            )

        job_dir = (Path(cwd) if cwd is not None else Path(jobs_root) / str(uuid.uuid4())).absolute()
        job_dir.mkdir(parents=True, exist_ok=True)

        command = [real_executable, *args]
        if portable:
            command.append("/portable")

        if runner is not None:
            # Caller-injected runner (every FakeRunner-based test in
            # this codebase): `run()` is a single, OPAQUE call with no
            # `on_spawned` hook wired in — `target_lock` is held across
            # the ENTIRE call and released right after, in a `finally`
            # so it is never leaked held even if `run()` raises. This
            # is safe/harmless for every existing caller: a test double
            # never performs a genuinely long-running wait the way the
            # real `communicate()` below does.
            try:
                result = runner.run(command, cwd=job_dir, timeout=timeout)
            finally:
                _release_target_lock_once()
        else:
            active_runner = SubprocessRunner()
            # Production path: `on_spawned` is how `target_lock` gets
            # released at exactly the right moment — right after
            # `Popen` + `_register_spawned_pid()`, still inside
            # `SubprocessRunner.run()`, well BEFORE its own bounded
            # `communicate()` wait begins.
            result = active_runner.run(
                command, cwd=job_dir, timeout=timeout, on_spawned=_release_target_lock_once
            )
    finally:
        # Safety net: releases `target_lock` if it was never released
        # above at all — e.g. the preflight/own-pid-wait raised before
        # ever reaching the spawn step. A no-op (via `lock_released`)
        # on every other path, where the lock was already released by
        # one of the two branches above.
        _release_target_lock_once()

    if result.timed_out:
        # `ProcessTimeoutError`, not the base: the process SPAWNED and
        # RAN, it just never finished inside the caller's bound. Whatever
        # ran may be why -- for `run_backtest()` this bound covers the
        # whole tester run, so a candidate EA that hangs exhausts it. A
        # subclass, so every caller catching the base is unaffected.
        reason = getattr(active_runner if runner is None else runner, "stop_reason", None)
        if reason == "authorized_total_deadline":
            message = "authorized total deadline expired"
        elif reason == "possible_report_finalization_stall":
            seconds = runner.inactivity_timeout_seconds
            message = (f"possible report finalization stall after {seconds:g} "
                       "seconds without observable report progress")
        else:
            message = f"timed out after {timeout}s"
        selected_runner = active_runner if runner is None else runner
        if getattr(selected_runner, 'progress_supervision', False) is True:
            sample = getattr(selected_runner, 'progress_state', None)
            phase = getattr(sample, 'phase', None)
            if type(phase) is not str or phase not in ('unknown', 'calculation', 'finalization'):
                phase = 'unknown'
            backlog = getattr(sample, 'backlog', None)
            report = getattr(sample, 'report_present', None)
            backlog_text = 'true' if backlog is True else 'false' if backlog is False else 'unknown'
            report_text = (
                'present' if report is True else 'missing' if report is False else 'unknown'
            )
            message += f' (phase={phase} backlog={backlog_text} report={report_text})'
        raise ProcessTimeoutError(
            f"terminal {approved.terminal_id!r} {message} "
            f"(command: {command!r}, job dir: {job_dir})"
        )

    if check_exit_code and result.exit_code != 0:
        # `ProcessExitCodeError`, not the base `ProcessLaunchError`: the
        # process SPAWNED and RAN, so unlike every other condition that
        # raises here, the fault is not necessarily the environment's --
        # whatever ran may have returned this code because of its own
        # defect. A subclass, so every caller catching the base type is
        # unaffected; see that class's docstring for the one caller the
        # distinction exists for.
        raise ProcessExitCodeError(
            f"terminal {approved.terminal_id!r} exited with code "
            f"{result.exit_code} (command: {command!r}, job dir: {job_dir}); "
            f"stdout: {result.stdout!r}; stderr: {result.stderr!r}"
        )

    return result


@dataclass(frozen=True, slots=True)
class OwnedTerminalLease:
    """One immutable owned-process identity with a caller-side verifier."""
    process: ProcessInfo
    _verifier: Callable[[], None]

    @property
    def pid(self) -> int:
        return self.process.pid

    def verify(self) -> None:
        self._verifier()


@contextmanager
def owned_terminal_process(
    approved: ApprovedTarget,
    *,
    process_lister: ProcessLister | None = None,
    cleanup_timeout: float = OWNED_TERMINAL_CLEANUP_TIMEOUT_SECONDS,
    readiness_timeout: float,
):
    """Run an approved terminal temporarily in one authenticated owned Job.

    The exact-path incumbent check is identical to ``launch``.  The PID is
    registered immediately after spawn and is the only PID ever passed to
    the process-tree cleanup primitive.  Cleanup failure is surfaced.
    """
    if not isinstance(approved, ApprovedTarget):
        raise TypeError("owned_terminal_process requires an ApprovedTarget")
    real_executable = os.path.realpath(approved.path)
    if not _is_realpath_within_prefix(real_executable, approved.research_prefix):
        raise GuardRefusal("approved terminal escaped its research prefix")
    lister = process_lister if process_lister is not None else PowerShellProcessLister()
    target_lock = _lock_for_target(real_executable)
    with target_lock:
        match = _preflight_refuse_if_already_running(
            real_executable,
            lister=lister,
            image_name=Path(real_executable).name,
        )
        if match is not None:
            raise ProcessLaunchError(
                f"owned preflight requires no incumbent for {real_executable!r}"
            )
        from rtb.owned_process import OwnedProcessLauncher

        owner = f"Global\\rtb-terminal-session-{uuid.uuid4().hex}"
        try:
            owned = OwnedProcessLauncher().start(
                owner,
                (real_executable, "/portable"),
                environment=_sanitized_child_environment(),
            )
        except (OSError, RuntimeError) as exc:
            raise ProcessLaunchError("owned terminal session spawn failed") from exc
        root_pid = owned.metadata.pid
        _register_spawned_pid(real_executable, root_pid)
    try:
        owned.resume()
        leased = require_owned_terminal_ready(
            real_executable, owned, timeout=readiness_timeout
        )
        yield OwnedTerminalLease(
            leased, lambda: require_owned_terminal_lease(real_executable, leased, owned)
        )
    finally:
        try:
            _close_owned_terminal_session(
                real_executable,
                root_pid=root_pid,
                timeout=cleanup_timeout,
                owned=owned,
            )
        finally:
            owned.close()
            _unregister_spawned_pid(real_executable, root_pid)


def _request_main_window_close(pid: int) -> bool:
    """Post WM_CLOSE only to the exact PID already proven session-owned."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    requested = False

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _lparam):
        nonlocal requested
        window_pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(window_pid))
        if int(window_pid.value) == pid:
            requested = bool(user32.PostMessageW(hwnd, 0x0010, 0, 0)) or requested
        return True

    user32.EnumWindows(visit, 0)
    return requested


def request_main_window_close(pid: int) -> bool:
    """Request graceful shutdown for an already ownership-verified PID."""
    return _request_main_window_close(pid)


def require_owned_terminal_ready(
    executable: str,
    owned: object,
    *,
    timeout: float,
    inventory: Callable[[], tuple[ProcessInfo, ...]] | None = None,
    sleep: Callable[[float], None] | None = None,
) -> ProcessInfo:
    """Return one stable, process-ready terminal authenticated by the owned Job."""
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise ProcessLaunchError("owned terminal readiness timeout is invalid")
    poll = getattr(owned, "poll_tree", None)
    authenticates_pid = getattr(owned, "authenticates_pid", None)
    wait_for_input_idle = getattr(owned, "wait_for_input_idle", None)
    root_pid = getattr(getattr(owned, "metadata", None), "pid", None)
    if (not callable(poll) or not callable(authenticates_pid)
            or not callable(wait_for_input_idle) or not root_pid):
        raise ProcessLaunchError("owned terminal readiness authority is unavailable")
    inventory = inventory or list_terminal_processes
    sleep = sleep or time.sleep
    deadline = time.monotonic() + timeout
    stable_fingerprint: str | None = None
    while time.monotonic() < deadline:
        try:
            poll()
        except Exception as error:
            raise ProcessLaunchError(
                "owned terminal readiness Job observation failed"
            ) from error
        try:
            matches = tuple(
                item
                for item in inventory()
                if same_executable(item.executable_path, executable)
            )
        except Exception as error:
            raise ProcessLaunchError("owned terminal readiness inventory failed") from error
        try:
            owned_matches = tuple(item for item in matches if authenticates_pid(item.pid))
        except Exception as error:
            raise ProcessLaunchError("owned terminal readiness authentication failed") from error
        # Executable identity scopes the resource; only this Job grants authority.
        # Multiple terminals inside the same Job still make path-based IPC ambiguous.
        if len(owned_matches) > 1:
            raise ProcessLaunchError("owned terminal readiness observed multiple identities in Job")
        if matches and not owned_matches:
            raise ProcessLaunchError("owned terminal readiness refused an unauthenticated identity")
        if owned_matches:
            current = owned_matches[0]
            if not current.started_at_utc:
                raise ProcessLaunchError(
                    "owned terminal readiness refused an unauthenticated identity"
                )
            fingerprint = process_fingerprint(current)
            if stable_fingerprint is not None and stable_fingerprint != fingerprint:
                raise ProcessLaunchError("owned terminal readiness identity changed")
            if stable_fingerprint == fingerprint:
                try:
                    remaining_ms = min(
                        0xFFFFFFFE,
                        max(0, int((deadline - time.monotonic()) * 1000)),
                    )
                    if not wait_for_input_idle(current.pid, remaining_ms):
                        break
                except Exception as error:
                    raise ProcessLaunchError(
                        "owned terminal process readiness failed"
                    ) from error
                require_owned_terminal_lease(
                    executable, current, owned, inventory=inventory
                )
                return current
            stable_fingerprint = fingerprint
        else:
            stable_fingerprint = None
        sleep(0.1)
    raise ProcessLaunchError("owned terminal readiness timed out")


def require_owned_terminal_lease(
    executable: str, leased: ProcessInfo, owned: object,
    *, inventory: Callable[[], tuple[ProcessInfo, ...]] | None = None,
) -> None:
    """Prove IPC still targets the exact authenticated Job-owned terminal."""
    poll = getattr(owned, "poll_tree", None)
    authenticates_pid = getattr(owned, "authenticates_pid", None)
    if not callable(poll) or not callable(authenticates_pid) or not leased.started_at_utc:
        raise ProcessLaunchError("owned terminal lease is unverifiable")
    inventory = inventory or list_terminal_processes
    try:
        poll()
        matches = tuple(item for item in inventory()
                        if same_executable(item.executable_path, executable))
        owned_matches = tuple(item for item in matches if authenticates_pid(item.pid))
        if not matches:
            check = "inventory_empty"
        elif not owned_matches:
            check = "job_authentication"
        elif len(owned_matches) != 1:
            check = "inventory_ambiguous"
        elif process_fingerprint(owned_matches[0]) != process_fingerprint(leased):
            check = "fingerprint_changed"
        else:
            return
    except Exception as error:
        raise ProcessLaunchError("owned terminal lease verification failed") from error
    # Preserve the failed predicate without exposing paths or command-line secrets.
    raise ProcessLaunchError(
        "owned terminal lease lost authenticated identity: "
        f"check={check}; leased_pid={leased.pid}; matches={len(matches)}; "
        f"owned_matches={len(owned_matches)}; "
        f"observed_pids={','.join(str(item.pid) for item in matches[:8])}"
    )


def _read_owned_market_data(
    terminal_path: str | Path, reader, *, owner_prefix: str, timeout: float
):
    import importlib

    from rtb.owned_process import OwnedProcessLauncher

    executable = str(terminal_path)
    if not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        raise ProcessLaunchError("owned market-data timeout must be finite positive seconds")
    foreign = next(
        (
            item for item in list_terminal_processes()
            if same_executable(item.executable_path, executable)
        ),
        None,
    )
    if foreign is not None:
        raise ProcessLaunchError(
            f"foreign PID {foreign.pid} already uses the owned market-data terminal"
        )
    owner = f"Global\\rtb-{owner_prefix}-{uuid.uuid4().hex}"
    owned = OwnedProcessLauncher().start(
        owner, (executable, "/portable"), environment=_sanitized_child_environment()
    )
    stop = threading.Event()
    errors: list[Exception] = []
    completed = False
    cleanup_attempted = False

    def monitor() -> None:
        while not stop.wait(0.01):
            try:
                owned.poll_tree()
            except Exception as exc:  # pragma: no cover - OS failure seam
                errors.append(exc)
                return

    thread = threading.Thread(target=monitor, daemon=True)
    try:
        owned.resume()
        thread.start()
        leased = require_owned_terminal_ready(executable, owned, timeout=timeout)
        mt5 = importlib.import_module("MetaTrader5")
        def initialize() -> object:
            return mt5.initialize(
                path=executable, portable=True, timeout=int(timeout * 1000)
            )

        if not initialize():
            raise ProcessLaunchError("owned market-data API could not initialize")
        require_owned_terminal_lease(executable, leased, owned)
        def recover_session() -> object:
            require_owned_terminal_lease(executable, leased, owned)
            mt5.shutdown()
            require_owned_terminal_lease(executable, leased, owned)
            initialized = initialize()
            require_owned_terminal_lease(executable, leased, owned)
            return initialized
        try:
            evidence = reader(mt5, recover_session)
        finally:
            mt5.shutdown()
        stop.set()
        thread.join(2.0)
        if thread.is_alive() or errors:
            raise ProcessLaunchError("owned market-data ownership evidence is incomplete")
        cleanup_attempted = True
        _close_owned_terminal_session(
            executable,
            root_pid=owned.metadata.pid,
            timeout=OWNED_TERMINAL_CLEANUP_TIMEOUT_SECONDS,
            owned=owned,
        )
        completed = True
        return evidence
    finally:
        stop.set()
        thread.join(2.0)
        if not completed and not cleanup_attempted:
            try:
                _close_owned_terminal_session(
                    executable,
                    root_pid=owned.metadata.pid,
                    timeout=OWNED_TERMINAL_CLEANUP_TIMEOUT_SECONDS,
                    owned=owned,
                )
            except Exception:
                pass
        owned.close()


def copy_ticks_range_chunked(
    copy_ticks_range, symbol: str, start_utc: datetime, end_utc: datetime,
    selection_flags: int, *, chunk_days: int = 31, symbol_select=None,
    last_error=None,
    timeframe: str | None = None,
    retry_policy: MarketDataRetryPolicy = DEFAULT_MARKET_DATA_RETRY_POLICY,
    sleep=time.sleep, recover_session=None, on_progress=None, owned_segments=None,
):
    """Read and hash an inclusive MT5 tick range without retaining its union."""
    from rtb.tester.attestation import (
        CanonicalNumpyTickAccumulator,
        TickAttestationError,
        TickSegmentDivergence,
    )

    if chunk_days <= 0:
        raise ValueError("chunk_days must be positive")
    from rtb.tester.mql_tick_reader import MqlTickCarryForward

    carry = MqlTickCarryForward()
    accumulator = CanonicalNumpyTickAccumulator(on_progress=on_progress)
    if timeframe is not None:
        accumulator.configure_segments(
            symbol=symbol, timeframe=timeframe, start_utc=start_utc,
            end_utc=end_utc + timedelta(milliseconds=1))
    from rtb.tester.provider_diagnostics import balanced_tick_windows

    if owned_segments is None:
        windows = balanced_tick_windows(start_utc, end_utc, chunk_days=chunk_days)
    else:
        from rtb.tester.tick_divergence import compare_tick_segment_evidence

        compare_tick_segment_evidence(owned_segments, owned_segments)
        segments = accumulator._segments
        if (segments is None or owned_segments.symbol != symbol
                or owned_segments.timeframe != timeframe
                or owned_segments.start_utc != start_utc.isoformat().replace("+00:00", "Z")
                or owned_segments.end_utc != (end_utc + timedelta(milliseconds=1))
                .isoformat().replace("+00:00", "Z")):
            raise TickAttestationError("owned tick segment scope differs")
        windows = ((start, end - timedelta(milliseconds=1)) for start, end in segments.bounds)

    for index, (cursor, chunk_end) in enumerate(windows):
        if symbol_select is None:
            leaves = ((cursor, chunk_end, copy_ticks_range(
                symbol, cursor, chunk_end, selection_flags,
            )),)
        else:
            leaves = acquire_market_data_range(
                symbol_select=symbol_select,
                fetch=lambda start, end: copy_ticks_range(
                    symbol, start, end, selection_flags
                ),
                last_error=last_error,
                symbol=symbol,
                start_utc=cursor,
                end_utc=chunk_end,
                selection_name="flags",
                selection_value=selection_flags,
                boundary_step=timedelta(milliseconds=1),
                end_inclusive=True,
                policy=retry_policy,
                sleep=sleep,
                recover_session=recover_session,
                allow_empty=owned_segments is not None,
            )
        try:
            for leaf_start, leaf_end, rows in leaves:
                if rows is None:
                    return None
                try:
                    accumulator.update(
                        carry.apply(rows),
                        start_msc=int(leaf_start.timestamp() * 1000),
                        end_msc=int(leaf_end.timestamp() * 1000),
                    )
                except TickAttestationError as exc:
                    start = leaf_start.astimezone(UTC).isoformat().replace("+00:00", "Z")
                    end = leaf_end.astimezone(UTC).isoformat().replace("+00:00", "Z")
                    safe_symbol = _sanitized_tick_context_symbol(symbol)
                    raise TickAttestationError(
                        f"{exc} (symbol={safe_symbol!r}, start={start}, end={end}, "
                        f"flags={selection_flags})"
                    ) from exc
        except MarketDataAcquisitionError as exc:
            raise TickAttestationError(str(exc)) from exc
        if owned_segments is not None:
            import dataclasses

            actual = segments.accumulators[index].finish(*segments.bounds[index])
            expected = owned_segments.segments[index]
            left = dataclasses.replace(owned_segments, start_utc=expected.start_utc,
                                       end_utc=expected.end_utc, segments=(expected,))
            right = dataclasses.replace(left, segments=(actual,))
            difference = compare_tick_segment_evidence(left, right)
            if difference.classification != "MATCH":
                fields = difference.segments[0].differing_fields
                classification = "ORDER" if difference.classification == "REORDER" else "CONTENT"
                raise TickSegmentDivergence(index, classification, fields)
    return accumulator.evidence()


def _sanitized_tick_context_symbol(value: object) -> str:
    """Keep a bounded canonical symbol or redact the complete diagnostic value."""
    text = str(value)
    if re.fullmatch(r"[A-Za-z0-9._#&+-]{1,64}", text) and not re.search(r"\d{6,}", text):
        return text
    return "[redacted]"


def _read_owned_tick_stream_in_process(
    terminal_path: str | Path, symbol: str, start_utc: datetime, end_utc: datetime,
    selection_flags: int, *, timeout: float = 120.0, timeframe: str | None = None,
    on_progress=None, owned_segments=None,
):
    """Child-only MT5 reader; never call this from the supervising process."""
    return _read_owned_market_data(
        terminal_path,
        lambda mt5, recover_session: copy_ticks_range_chunked(
            mt5.copy_ticks_range, symbol, start_utc, end_utc, selection_flags,
            symbol_select=mt5.symbol_select, last_error=mt5.last_error,
            recover_session=recover_session, timeframe=timeframe,
            on_progress=on_progress, owned_segments=owned_segments,
        ), owner_prefix="tick-rows", timeout=timeout,
    )


def read_owned_tick_rows(
    terminal_path: str | Path, symbol: str, start_utc: datetime, end_utc: datetime,
    selection_flags: int, *, timeout: float = 120.0, timeframe: str | None = None,
    on_progress=None,
):
    """Compatibility alias for the isolated canonical tick-evidence reader."""
    return read_owned_tick_stream(
        terminal_path, symbol, start_utc, end_utc, selection_flags, timeout=timeout,
        timeframe=timeframe, on_progress=on_progress,
    )


def _tick_probe_failure(phase: str, started: float, timeout: float, request_id: str) -> Exception:
    from rtb.tester.attestation import TickAttestationError
    elapsed_ms = min(9_999_999_999, max(0, int((time.monotonic() - started) * 1000)))
    timeout_ms = min(9_999_999_999, int(timeout * 1000))
    return TickAttestationError(
        f"independent tick probe failed phase={phase} elapsed_ms={elapsed_ms} "
        f"timeout_ms={timeout_ms} request_id={request_id}"
    )


def _canonical_tick_probe_request(
    terminal_path: str | Path, symbol: str, start_utc: datetime, end_utc: datetime,
    selection_flags: int, timeframe: str | None, timeout: float,
) -> tuple[dict[str, object], str]:
    from rtb.tester.attestation import _MT5_PERIOD_CODES, TickAttestationError
    from rtb.tester.independent_tick_probe import TICK_PROBE_SELECTION_FLAGS
    if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout) or timeout <= 0):
        raise ProcessLaunchError("owned market-data timeout must be finite positive seconds")
    if (not isinstance(symbol, str) or not re.fullmatch(r"[A-Za-z0-9._#&+-]{1,64}", symbol)
            or not isinstance(start_utc, datetime) or not isinstance(end_utc, datetime)
            or start_utc.tzinfo is None or end_utc.tzinfo is None or start_utc > end_utc
            or type(selection_flags) is not int
            or selection_flags not in TICK_PROBE_SELECTION_FLAGS
            or (timeframe is not None and timeframe not in _MT5_PERIOD_CODES)):
        raise TickAttestationError("independent tick probe request is malformed")
    def utc_text(value: datetime) -> str:
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    request: dict[str, object] = {
        "schema": "rtb.independent-tick-probe/v1", "terminal_path": str(terminal_path),
        "symbol": symbol, "start_utc": utc_text(start_utc), "end_utc": utc_text(end_utc),
        "selection_flags": selection_flags,
        "timeframe": timeframe,
        "timeout_seconds": float(timeout),
    }
    canonical = json.dumps(
        request, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    )
    if len(canonical.encode()) > 8192:
        raise TickAttestationError("independent tick probe request is oversized")
    return request, hashlib.sha256(canonical.encode()).hexdigest()


def _parse_tick_probe_item(line: str) -> dict[str, object]:
    from rtb.tester.attestation import TickAttestationError

    try:
        item = json.loads(line, parse_constant=lambda _x: (_ for _ in ()).throw(ValueError()))
        canonical = json.dumps(
            item, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
        )
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise TickAttestationError("independent tick probe output is malformed") from exc
    if not isinstance(item, dict) or canonical != line:
        raise TickAttestationError("independent tick probe output is malformed")
    return item


def _parse_tick_probe_error(item: dict[str, object]) -> dict[str, object]:
    from rtb.tester.independent_tick_probe import MAX_ERROR_DIAGNOSTIC_BYTES, MAX_RESULT_BYTES

    phase = item.get("phase")
    reason_code = item.get("reason_code")
    if phase == "reader" and reason_code == "segment_diverged":
        from rtb.tester.attestation import CANONICAL_TICK_FIELDS

        fields = item.get("fields")
        if (set(item) == {"kind", "phase", "reason_code", "index", "classification", "fields"}
                and item.get("kind") == "error" and type(item.get("index")) is int
                and 0 <= item["index"] < 2048 and item.get("classification") in {"ORDER", "CONTENT"}
                and isinstance(fields, list) and all(f in CANONICAL_TICK_FIELDS for f in fields)
                and fields == [f for f in CANONICAL_TICK_FIELDS if f in fields]):
            return item
    if phase == "result" and reason_code == "result_oversized":
        if (
            item.get("kind") == "error"
            and set(item) == {"kind", "phase", "reason_code", "observed_bytes", "limit_bytes"}
            and type(item["observed_bytes"]) is int
            and MAX_RESULT_BYTES < item["observed_bytes"] <= MAX_ERROR_DIAGNOSTIC_BYTES
            and type(item["limit_bytes"]) is int
            and item["limit_bytes"] == MAX_RESULT_BYTES
        ):
            return item
    elif (
        item.get("kind") == "error"
        and (phase, reason_code) in {
            ("request", "request_invalid"), ("reader", "reader_failed"),
            ("result", "result_invalid"),
        }
        and set(item) == {"kind", "phase", "reason_code"}
    ):
        return item
    from rtb.tester.attestation import TickAttestationError
    raise TickAttestationError("independent tick probe output is malformed")


def _parse_tick_probe_progress_line(line: str, *, previous: int | None) -> int:
    from rtb.tester.attestation import TickAttestationError

    try:
        item = json.loads(line, parse_constant=lambda _x: (_ for _ in ()).throw(ValueError()))
        if json.dumps(
            item, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
        ) != line:
            raise ValueError
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise TickAttestationError("independent tick probe progress is malformed") from exc
    if (
        not isinstance(item, dict)
        or set(item) != {"kind", "observed_count"}
        or item.get("kind") != "progress"
        or type(item["observed_count"]) is not int
        or item["observed_count"] < 0
        or (previous is not None and item["observed_count"] <= previous)
    ):
        raise TickAttestationError("independent tick probe progress is malformed")
    return item["observed_count"]


def _parse_tick_probe_output(
    output: str, *, request_id: str, on_progress, emit_progress: bool = True,
) -> object:
    from rtb.tester.attestation import DailyBidExtrema, TickAttestationError, TickStreamEvidence
    from rtb.tester.independent_tick_probe import MAX_OUTPUT_BYTES, MAX_RESULT_BYTES
    from rtb.tester.tick_divergence import TickSegmentError, parse_tick_segment_evidence_json
    if len(output.encode()) > MAX_OUTPUT_BYTES:
        raise TickAttestationError("independent tick probe output is oversized")
    result = None
    progress: list[int] = []
    lines = output.splitlines()
    if not lines or len(lines) > 4096:
        raise TickAttestationError("independent tick probe output is malformed")
    for line in lines:
        if len(line.encode()) > MAX_RESULT_BYTES:
            raise TickAttestationError("independent tick probe output is oversized")
        try:
            item = json.loads(line, parse_constant=lambda _x: (_ for _ in ()).throw(ValueError()))
            if json.dumps(
                item, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
            ) != line:
                raise ValueError
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise TickAttestationError("independent tick probe output is malformed") from exc
        if not isinstance(item, dict):
            raise TickAttestationError("independent tick probe output is malformed")
        if item.get("kind") == "progress" and result is None:
            progress.append(
                _parse_tick_probe_progress_line(
                    line, previous=progress[-1] if progress else None,
                )
            )
        elif item.get("kind") == "result" and result is None:
            result = item
        elif item.get("kind") == "error" and result is None:
            _parse_tick_probe_error(item)
            raise TickAttestationError("independent tick probe worker failed")
        else:
            raise TickAttestationError("independent tick probe output is malformed")
    expected = {
        "kind", "request_sha256", "count", "digest", "segment_evidence_json", "daily_bid_extrema",
    }
    if (
        not isinstance(result, dict)
        or set(result) != expected
        or result["request_sha256"] != request_id
    ):
        raise TickAttestationError("independent tick probe result identity is malformed")
    if (
        type(result["count"]) is not int
        or result["count"] < 0
        or not isinstance(result["digest"], str)
        or not re.fullmatch(r"[0-9a-f]{64}", result["digest"])
    ):
        raise TickAttestationError("independent tick probe result is malformed")
    segment = result["segment_evidence_json"]
    try:
        if segment is not None and (
            not isinstance(segment, str) or parse_tick_segment_evidence_json(segment) is None
        ):
            raise ValueError("segment evidence is malformed")
    except (ValueError, TickSegmentError) as exc:
        raise TickAttestationError("independent tick probe segments are malformed") from exc
    raw_extrema = result["daily_bid_extrema"]
    if not isinstance(raw_extrema, list) or len(raw_extrema) > 2048:
        raise TickAttestationError("independent tick probe extrema are malformed")
    try:
        extrema = tuple(DailyBidExtrema(
            item["day"], float.fromhex(item["bid_min"]), float.fromhex(item["bid_max"]),
            float.fromhex(item["ask_min"]), float.fromhex(item["ask_max"]),
        )
        for item in raw_extrema
        if isinstance(item, dict)
        and set(item) == {"day", "bid_min", "bid_max", "ask_min", "ask_max"}
        )
        if len(extrema) != len(raw_extrema):
            raise ValueError
        TickStreamEvidence(None, result["count"], result["digest"], segment, extrema)
        from rtb.tester.attestation import _validate_daily_bid_extrema
        _validate_daily_bid_extrema(extrema)
    except (TypeError, ValueError, OverflowError) as exc:
        raise TickAttestationError("independent tick probe extrema are malformed") from exc
    if emit_progress and on_progress is not None:
        for checkpoint in progress:
            on_progress(checkpoint)
    return TickStreamEvidence(None, result["count"], result["digest"], segment, extrema)


def _parse_tick_probe_error_output(output: str) -> dict[str, object]:
    """Accept only progress lines followed by one canonical terminal error."""
    from rtb.tester.attestation import TickAttestationError
    from rtb.tester.independent_tick_probe import MAX_OUTPUT_BYTES, MAX_RESULT_BYTES

    if len(output.encode()) > MAX_OUTPUT_BYTES:
        raise TickAttestationError("independent tick probe output is oversized")
    lines = output.splitlines()
    if not lines or len(lines) > 4096:
        raise TickAttestationError("independent tick probe output is malformed")
    previous: int | None = None
    for index, line in enumerate(lines):
        if len(line.encode()) > MAX_RESULT_BYTES:
            raise TickAttestationError("independent tick probe output is oversized")
        item = _parse_tick_probe_item(line)
        if item.get("kind") == "progress" and index < len(lines) - 1:
            previous = _parse_tick_probe_progress_line(line, previous=previous)
            continue
        if item.get("kind") == "error" and index == len(lines) - 1:
            return _parse_tick_probe_error(item)
        raise TickAttestationError("independent tick probe output is malformed")
    raise TickAttestationError("independent tick probe output is malformed")


def _tick_probe_progress_values(output: str) -> tuple[int, ...]:
    """Return the validated progress sequence from complete worker output."""
    values: list[int] = []
    for line in output.splitlines():
        if _parse_tick_probe_item(line).get("kind") == "progress":
            values.append(
                _parse_tick_probe_progress_line(
                    line, previous=values[-1] if values else None,
                )
            )
    return tuple(values)


def read_owned_tick_stream(
    terminal_path: str | Path, symbol: str, start_utc: datetime, end_utc: datetime,
    selection_flags: int, *, timeout: float = 120.0, timeframe: str | None = None,
    on_progress=None, owned_segments=None,
):
    """Supervise an isolated, Job-owned canonical tick-evidence worker."""
    from rtb.owned_process import OwnedProcessLauncher
    from rtb.tester.attestation import TickAttestationError
    request, request_id = _canonical_tick_probe_request(
        terminal_path, symbol, start_utc, end_utc, selection_flags, timeframe, timeout,
    )
    payload = None
    if owned_segments is not None:
        from rtb.tester.tick_divergence import compare_tick_segment_evidence

        compare_tick_segment_evidence(owned_segments, owned_segments)
        payload = owned_segments.canonical_json().encode()
        if len(payload) > 2 * 1024 * 1024:
            raise TickAttestationError("owned tick segment evidence is oversized")
        request.update(owned_sha256=hashlib.sha256(payload).hexdigest(), owned_bytes=len(payload))
        canonical = json.dumps(request, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        request_id = hashlib.sha256(canonical.encode()).hexdigest()
    encoded = base64.urlsafe_b64encode(json.dumps(
        request, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    ).encode()).decode()
    owner = f"Global\\rtb-independent-tick-{uuid.uuid4().hex}"
    started = time.monotonic()
    try:
        owned = OwnedProcessLauncher().start(
            owner, (sys.executable, "-m", "rtb.tester.independent_tick_probe", encoded),
            environment=_sanitized_child_environment(),
            **({"stdin_pipe": True} if payload is not None else {}),
        )
    except Exception as exc:
        raise _tick_probe_failure("spawn", started, float(timeout), request_id) from exc
    timed_out = threading.Event()
    timer = threading.Timer(float(timeout), lambda: (timed_out.set(), owned.request_termination()))
    result, failure = [], []
    finished = threading.Event()
    def communicate() -> None:
        try:
            # The timer owns the deadline; this bounds only the post-termination drain.
            result.append(owned.communicate_tree(tree_timeout=10.0))
        except BaseException as exc:
            failure.append(exc)
        finally:
            finished.set()
    waiter: threading.Thread | None = None
    waiter_drained = False
    try:
        owned.resume()
        timer.start()
        waiter = threading.Thread(target=communicate, name="tick-probe-wait", daemon=True)
        waiter.start()
        sender = None
        send_failure = []
        if payload is not None:
            def send() -> None:
                try:
                    owned.send_stdin(payload)
                except Exception as exc:
                    send_failure.append(exc)
                    owned.request_termination()

            sender = threading.Thread(target=send, name="tick-probe-input", daemon=True)
            sender.start()
        snapshot = getattr(owned, "stdout_snapshot", None)
        from rtb.tester.independent_tick_probe import MAX_OUTPUT_BYTES

        previous, consumed, terminal_line = None, 0, None
        live_progress: list[int] = []
        while not finished.wait(0.1):
            if snapshot is None:
                continue
            current = str(snapshot())
            if len(current.encode()) > MAX_OUTPUT_BYTES:
                raise TickAttestationError("independent tick probe output is oversized")
            complete = current.rfind("\n") + 1
            if complete <= consumed:
                continue
            for line in current[consumed:complete].splitlines():
                item = _parse_tick_probe_item(line)
                if item.get("kind") == "progress" and terminal_line is None:
                    previous = _parse_tick_probe_progress_line(line, previous=previous)
                    live_progress.append(previous)
                    if on_progress is not None:
                        on_progress(previous)
                elif item.get("kind") in {"result", "error"} and terminal_line is None:
                    if item.get("kind") == "error":
                        _parse_tick_probe_error(item)
                    terminal_line = line
                else:
                    raise TickAttestationError("independent tick probe output is malformed")
            consumed = complete
        waiter.join()
        waiter_drained = True
        if sender is not None:
            sender.join(timeout=10.0)
            if sender.is_alive() or send_failure:
                raise _tick_probe_failure("input", started, float(timeout), request_id)
        if failure:
            raise _tick_probe_failure("drain", started, float(timeout), request_id) from failure[0]
        if timed_out.is_set():
            raise _tick_probe_failure("timeout", started, float(timeout), request_id)
        if not getattr(owned, "ownership_verified", False):
            raise _tick_probe_failure("ownership", started, float(timeout), request_id)
        code, output, _stderr = result[0]
        if code != 0:
            try:
                child_error = _parse_tick_probe_error_output(output)
            except TickAttestationError as exc:
                raise _tick_probe_failure("exit", started, float(timeout), request_id) from exc
            if child_error["reason_code"] == "segment_diverged":
                from rtb.tester.attestation import TickSegmentDivergence

                raise TickSegmentDivergence(
                    child_error["index"], child_error["classification"],
                    tuple(child_error["fields"])
                )
            detail = f" child_phase={child_error['phase']} reason_code={child_error['reason_code']}"
            if child_error["reason_code"] == "result_oversized":
                detail += (
                    f" observed_bytes={child_error['observed_bytes']}"
                    f" limit_bytes={child_error['limit_bytes']}"
                )
            raise TickAttestationError(
                f"{_tick_probe_failure('exit', started, float(timeout), request_id)}{detail}"
            )
        try:
            evidence = _parse_tick_probe_output(
                output, request_id=request_id, on_progress=on_progress, emit_progress=False,
            )
            final_progress = _tick_probe_progress_values(output)
            if tuple(live_progress) != final_progress[:len(live_progress)]:
                raise TickAttestationError("independent tick probe progress is malformed")
            if on_progress is not None:
                for checkpoint in final_progress[len(live_progress):]:
                    on_progress(checkpoint)
            return evidence
        except TickAttestationError as exc:
            raise _tick_probe_failure("output", started, float(timeout), request_id) from exc
    except BaseException:
        owned.request_termination()
        if waiter is not None:
            if not finished.wait(12.0):
                error = _tick_probe_failure("drain", started, float(timeout), request_id)
                raise error from TimeoutError(
                    "independent tick probe waiter did not finish after termination",
                )
            waiter.join()
            waiter_drained = True
            if failure:
                error = _tick_probe_failure("drain", started, float(timeout), request_id)
                raise error from failure[0]
        raise
    finally:
        timer.cancel()
        # Never close Job handles while the waiter may hold the operation lock.
        if waiter is None or waiter_drained:
            owned.close()

class ConversionQuoteProbeError(ProcessLaunchError):
    """The isolated exact-close quote worker failed; only a phase and a reason code.

    `phase` is the supervisor phase (`request`, `spawn`, `timeout`, `drain`,
    `ownership`, `output`) or the worker phase (`reader`, `result`);
    `reason_code` is one of `conversion_quote_probe.REASON_CODES`. No provider
    text, path, account number or tick crosses into the message."""

    def __init__(self, phase: str, reason_code: str, *, started: float, timeout: float,
                 request_id: str) -> None:
        elapsed_ms = min(9_999_999_999, max(0, int((time.monotonic() - started) * 1000)))
        timeout_ms = min(9_999_999_999, int(timeout * 1000)) if math.isfinite(timeout) else 0
        super().__init__(
            f"conversion quote probe failed phase={phase} reason_code={reason_code} "
            f"elapsed_ms={elapsed_ms} timeout_ms={timeout_ms} request_id={request_id[:16]}"
        )
        self.phase = phase
        self.reason_code = reason_code


def _read_conversion_quotes_in_process(request: dict[str, object]) -> dict[str, object]:
    """Child-only exact-close quote reader; never call this from the supervisor."""
    from rtb.tester import conversion_quote_probe as probe

    try:
        return _read_owned_market_data(
            str(request["terminal_path"]),
            lambda mt5, _recover_session: probe.read_conversion_quotes(mt5, request),
            owner_prefix="fx-quotes", timeout=float(request["timeout_seconds"]),
        )
    except ProcessLaunchError as exc:
        # Foreign terminal, failed launch/initialize or a lost lease: unavailable.
        raise probe.ProbeRefusal("terminal_unavailable") from exc


def _parse_conversion_quote_output(
    output: str, *, code: int, request: dict[str, object], request_id: str,
    started: float, timeout: float,
) -> dict[str, object]:
    import bisect

    from rtb.tester import conversion_quote_probe as probe

    def failure(phase: str, reason_code: str) -> ConversionQuoteProbeError:
        return ConversionQuoteProbeError(
            phase, reason_code, started=started, timeout=timeout, request_id=request_id,
        )

    if not isinstance(output, str) or len(output.encode("utf-8")) > probe.MAX_OUTPUT_BYTES:
        raise failure("output", "result_invalid")
    lines = output.splitlines()
    try:
        if len(lines) != 1:
            raise ValueError("one line")
        item = json.loads(lines[0], parse_constant=lambda _x: (_ for _ in ()).throw(ValueError()))
        if not isinstance(item, dict) or probe.canonical(item) != lines[0]:
            raise ValueError("canonical")
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise failure("output", "result_invalid") from exc
    if code != 0:
        if (
            set(item) == {"kind", "phase", "reason_code"} and item["kind"] == "error"
            and item["phase"] in {"request", "reader", "result"}
            and item["reason_code"] in probe.REASON_CODES
        ):
            raise failure(str(item["phase"]), str(item["reason_code"]))
        raise failure("output", "result_invalid")
    try:
        keys = {"kind", "request_sha256", "observed", "observed_at_utc", "instruments", "quotes"}
        if (set(item) not in (keys, keys | {"session_gap_closes"})
                or item["kind"] != "result" or item["request_sha256"] != request_id):
            raise ValueError("result identity")
    except (KeyError, TypeError, ValueError) as exc:
        raise failure("output", "result_invalid") from exc
    # A worker reporting another identity or other route metadata than requested
    # is an invariant violation, never missing data.
    if item["observed"] != request["expected"]:
        raise failure("output", "identity_mismatch")
    if item["instruments"] != request["instruments"]:
        raise failure("output", "metadata_mismatch")
    try:
        probe.parse_utc(item["observed_at_utc"])
        closes = [probe.parse_utc(value) for value in request["closes_utc"]]
        low = closes[0] - timedelta(seconds=probe.QUOTE_WINDOW_SECONDS)
        quotes = item["quotes"]
        symbols = [str(entry["symbol"]) for entry in request["instruments"]]
        if not isinstance(quotes, dict) or sorted(quotes) != sorted(symbols):
            raise ValueError("quote symbols")
        gaps = item.get("session_gap_closes", {})
        if not isinstance(gaps, dict) or ("session_gap_closes" in item and not gaps):
            raise ValueError("session-gap shape")
        if not set(gaps) <= set(symbols):
            raise ValueError("session-gap symbols")
        for entries in gaps.values():
            if (not isinstance(entries, list) or not entries
                    or any(entry not in request["closes_utc"] for entry in entries)
                    or entries != sorted(set(entries))):
                raise ValueError("session-gap closes")
        if gaps:
            low = closes[0] - timedelta(seconds=probe.MAX_SESSION_GAP_QUOTE_AGE_SECONDS)
        for symbol, series in quotes.items():
            if not isinstance(series, list) or not series:
                raise ValueError("quote series")
            previous = None
            for quote in series:
                if not isinstance(quote, dict) or set(quote) != {"time_utc", "bid", "ask"}:
                    raise ValueError("quote shape")
                instant = probe.parse_utc(quote["time_utc"])
                bid, ask = quote["bid"], quote["ask"]
                if (any(type(value) is not float or not math.isfinite(value)
                        for value in (bid, ask)) or bid <= 0.0 or ask < bid
                        or not low <= instant <= closes[-1]
                        or (previous is not None and instant <= previous)):
                    raise ValueError("quote value")
                previous = instant
            times = [probe.parse_utc(quote["time_utc"]) for quote in series]
            selected = set()
            listed_closes = set(gaps.get(symbol, ()))
            for close in closes:
                index = bisect.bisect_right(times, close) - 1
                if index < 0:
                    raise ValueError("missing quote")
                time = times[index]
                listed = probe.utc_text(close) in listed_closes
                age = (close - time).total_seconds()
                if ((listed and not 60 < age <= probe.MAX_SESSION_GAP_QUOTE_AGE_SECONDS)
                        or (not listed and age > 60)):
                    raise ValueError("quote age")
                selected.add(time)
            if selected != set(times):
                raise ValueError("unused quote")
    except (KeyError, TypeError, ValueError) as exc:
        raise failure("output", "result_invalid") from exc
    return item


def read_owned_conversion_quotes(
    terminal_path: str | Path,
    *,
    expected: dict[str, object],
    instruments: Sequence[dict[str, object]],
    closes_utc: Sequence[str],
    server_clock: str,
    timeout: float,
) -> dict[str, object]:
    """Supervise one isolated, Job-owned exact-close quote worker (T2 / FX4b).

    `server_clock` is the bound profile's `BrokerClock.reference()`: MT5 tick
    history is read and stamped in that broker-server wall time.

    One owned terminal session reads only the selected quotes of the bound
    route at the given closes. The request travels in a private temporary file
    whose sha256 the worker receives on its command line and checks (a close
    list does not fit a Windows command line); the file and its directory are
    removed when the worker is done. The timer owns
    the deadline. Failures are `ConversionQuoteProbeError` with a phase and a
    reason code only.
    """
    import shutil
    import tempfile

    from rtb.owned_process import OwnedProcessLauncher
    from rtb.tester import conversion_quote_probe as probe

    if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout) or timeout <= 0):
        raise ProcessLaunchError("owned market-data timeout must be finite positive seconds")
    started = time.monotonic()
    request: dict[str, object] = {
        "schema": probe.SCHEMA, "terminal_path": str(terminal_path),
        "timeout_seconds": float(timeout), "expected": dict(expected),
        "instruments": [dict(item) for item in instruments], "closes_utc": list(closes_utc),
        "server_clock": server_clock,
    }
    try:
        probe.validate_request(request)
        payload = probe.canonical(request).encode("utf-8")
        if len(payload) > probe.MAX_REQUEST_BYTES:
            raise ValueError("oversized")
    except (TypeError, ValueError) as exc:
        raise ConversionQuoteProbeError(
            "request", "request_invalid", started=started, timeout=float(timeout),
            request_id="-" * 16,
        ) from exc
    request_id = hashlib.sha256(payload).hexdigest()

    def failure(phase: str, reason_code: str) -> ConversionQuoteProbeError:
        return ConversionQuoteProbeError(
            phase, reason_code, started=started, timeout=float(timeout), request_id=request_id,
        )

    directory = tempfile.mkdtemp(prefix="rtb-fx-quotes-")
    try:
        request_path = Path(directory) / "request.json"
        request_path.write_bytes(payload)
        owner = f"Global\\rtb-fx-quotes-{uuid.uuid4().hex}"
        try:
            owned = OwnedProcessLauncher().start(
                owner,
                (sys.executable, "-m", "rtb.tester.conversion_quote_probe", str(request_path),
                 request_id),
                environment=_sanitized_child_environment(),
            )
        except Exception as exc:
            raise failure("spawn", "reader_failed") from exc
        timed_out = threading.Event()
        timer = threading.Timer(
            float(timeout), lambda: (timed_out.set(), owned.request_termination())
        )
        result: list[tuple[int, str, str]] = []
        errors: list[BaseException] = []
        finished = threading.Event()

        def communicate() -> None:
            try:
                # The timer owns the deadline; this bounds only the post-termination drain.
                result.append(owned.communicate_tree(tree_timeout=10.0))
            except BaseException as exc:
                errors.append(exc)
            finally:
                finished.set()

        waiter: threading.Thread | None = None
        drained = False
        try:
            owned.resume()
            timer.start()
            waiter = threading.Thread(target=communicate, name="fx-quote-wait", daemon=True)
            waiter.start()
            waiter.join()
            drained = True
            if errors:
                raise failure("drain", "reader_failed") from errors[0]
            if timed_out.is_set():
                raise failure("timeout", "reader_failed")
            if not getattr(owned, "ownership_verified", False):
                raise failure("ownership", "reader_failed")
            code, output, _stderr = result[0]
            return _parse_conversion_quote_output(
                output, code=code, request=request, request_id=request_id, started=started,
                timeout=float(timeout),
            )
        except BaseException:
            owned.request_termination()
            if waiter is not None and not drained:
                if not finished.wait(12.0):
                    raise failure("drain", "reader_failed") from TimeoutError(
                        "conversion quote waiter did not finish after termination"
                    )
                waiter.join()
                drained = True
            raise
        finally:
            timer.cancel()
            # Never close Job handles while the waiter may hold the operation lock.
            if waiter is None or drained:
                owned.close()
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def read_owned_m1_bars(
    terminal_path: str | Path, symbol: str, start_utc: object, end_utc: object,
    *, timeout: float = 120.0,
) -> tuple[dict[str, object], ...]:
    """Read canonicalizable M1 bars through the same Job-owned choke point."""
    def read(mt5, recover_session):
        if not isinstance(start_utc, datetime) or not isinstance(end_utc, datetime):
            raise ProcessLaunchError("owned M1 reader requires datetime bounds")
        if start_utc.tzinfo is None or end_utc.tzinfo is None or start_utc >= end_utc:
            raise ProcessLaunchError("owned M1 reader requires ordered UTC bounds")
        leaves = acquire_market_data_range(
            symbol_select=mt5.symbol_select,
            fetch=lambda start, logical_end: mt5.copy_rates_range(
                symbol, mt5.TIMEFRAME_M1, start, logical_end - timedelta(seconds=1)
            ),
            last_error=mt5.last_error, symbol=symbol,
            start_utc=start_utc, end_utc=end_utc,
            selection_name="timeframe", selection_value=mt5.TIMEFRAME_M1,
            boundary_step=timedelta(seconds=1), end_inclusive=False,
            policy=DEFAULT_MARKET_DATA_RETRY_POLICY,
            recover_session=recover_session,
        )
        mapped: list[dict[str, object]] = []
        try:
            for leaf_start, leaf_end, rows in leaves:
                leaf = tuple(_m1_mapping(row) for row in rows)
                if any(not int(leaf_start.timestamp()) <= int(row["time"])
                       < int(leaf_end.timestamp()) for row in leaf):
                    raise ProcessLaunchError(
                        "owned M1 reader returned a bar outside requested window"
                    )
                mapped.extend(leaf)
        except MarketDataAcquisitionError as exc:
            raise ProcessLaunchError(str(exc)) from exc
        return tuple(mapped)

    return _read_owned_market_data(
        terminal_path, read, owner_prefix="m1-bars", timeout=timeout,
    )


_M1_FIELDS = ("time", "open", "high", "low", "close", "tick_volume", "spread",
              "real_volume")


def _m1_mapping(row: object) -> dict[str, object]:
    return {
        name: (row[name].item() if hasattr(row[name], "item") else row[name])
        for name in _M1_FIELDS
    }


def copy_m1_identity_chunked(
    copy_rates_range, last_error, symbol: str, timeframe: int,
    start_utc: datetime, end_utc: datetime, *,
    attempts: int = DEFAULT_MARKET_DATA_RETRY_POLICY.attempts,
    sleep=time.sleep, symbol_select=lambda _symbol, _selected: True,
    recover_session=None,
) -> M1OhlcDatasetIdentity:
    """Acquire 31-day M1 chunks and stream one strict end-exclusive identity."""
    if (not isinstance(symbol, str) or not symbol or symbol != symbol.strip()
            or not isinstance(start_utc, datetime) or not isinstance(end_utc, datetime)
            or start_utc.tzinfo is None or end_utc.tzinfo is None
            or start_utc >= end_utc or type(attempts) is not int
            or not 1 <= attempts <= 20):
        raise ProcessLaunchError("owned M1 reader arguments are invalid")
    start_utc, end_utc = start_utc.astimezone(UTC), end_utc.astimezone(UTC)
    start_text = start_utc.isoformat().replace("+00:00", "Z")
    end_text = end_utc.isoformat().replace("+00:00", "Z")
    accumulator = M1OhlcIdentityAccumulator(
        symbol=symbol, period="M1", window_from_utc=start_text,
        window_to_utc=end_text,
    )
    cursor = start_utc
    while cursor < end_utc:
        chunk_end = min(cursor + timedelta(days=31), end_utc)
        leaves = acquire_market_data_range(
            symbol_select=symbol_select,
            fetch=lambda start, logical_end: copy_rates_range(
                symbol, timeframe, start, logical_end - timedelta(seconds=1)
            ),
            last_error=last_error,
            symbol=symbol,
            start_utc=cursor,
            end_utc=chunk_end,
            selection_name="timeframe",
            selection_value=timeframe,
            boundary_step=timedelta(seconds=1),
            end_inclusive=False,
            policy=MarketDataRetryPolicy(attempts=attempts),
            sleep=sleep,
            recover_session=recover_session,
        )
        chunk_start_text = cursor.isoformat().replace("+00:00", "Z")
        chunk_end_text = chunk_end.isoformat().replace("+00:00", "Z")
        detail = sanitized_mt5_last_error(last_error)
        context = (
            f"symbol={sanitized_provider_text(symbol, limit=64)!r}, "
            f"chunk_start={chunk_start_text}, chunk_end_exclusive={chunk_end_text}, "
            f"window_start={start_text}, window_end_exclusive={end_text}, "
            f"attempts={attempts}, {detail}"
        )
        try:
            for leaf_start, leaf_end, rows in leaves:
                try:
                    mapped = tuple(_m1_mapping(row) for row in rows)
                    if any(not int(leaf_start.timestamp()) <= int(row["time"])
                           < int(leaf_end.timestamp()) for row in mapped):
                        raise ProcessLaunchError(
                            "owned M1 reader returned an out-of-chunk bar"
                        )
                    accumulator.update(mapped)
                except (KeyError, TypeError, ValueError) as exc:
                    reason = sanitized_provider_text(exc, limit=80)
                    raise ProcessLaunchError(
                        f"owned M1 reader rejected bars: {reason} ({context})"
                    ) from exc
                except ProcessLaunchError as exc:
                    raise ProcessLaunchError(f"{exc} ({context})") from exc
        except MarketDataAcquisitionError as exc:
            raise ProcessLaunchError(str(exc)) from exc
        cursor = chunk_end
    return accumulator.evidence()


def read_owned_m1_identity(
    terminal_path: str | Path, symbol: str, start_utc: datetime, end_utc: datetime,
    *, timeout: float = 120.0,
) -> M1OhlcDatasetIdentity:
    """Read a bounded schema-v1 M1 identity through the owned terminal choke point."""
    def read(mt5, recover_session):
        return copy_m1_identity_chunked(
            mt5.copy_rates_range, mt5.last_error, symbol, mt5.TIMEFRAME_M1,
            start_utc, end_utc, symbol_select=mt5.symbol_select,
            recover_session=recover_session,
        )

    return _read_owned_market_data(
        terminal_path, read, owner_prefix="m1-identity", timeout=timeout,
    )


def _close_owned_terminal_session(
    executable: str, *, root_pid: int, timeout: float, owned: object
) -> None:
    """Close only Job-owned identities; foreign same-path processes are not ours."""
    authenticates_pid = getattr(owned, "authenticates_pid", None)
    if (getattr(getattr(owned, "metadata", None), "pid", None) != root_pid
            or not callable(authenticates_pid)):
        raise ProcessLaunchError("owned terminal cleanup authority does not match root identity")
    deadline = time.monotonic() + timeout
    requested: set[int] = set()
    identities: dict[int, tuple[ProcessInfo, str]] = {}

    def exact_matches(stage: str) -> tuple[ProcessInfo, ...]:
        try:
            return tuple(
                item
                for item in list_terminal_processes()
                if same_executable(item.executable_path, executable)
                and authenticates_pid(item.pid)
            )
        except Exception as exc:
            raise ProcessLaunchError(
                f"owned terminal cleanup failed at sanitized {stage} inventory"
            ) from exc

    while time.monotonic() < deadline:
        try:
            owned.poll_tree()
        except Exception as exc:
            raise ProcessLaunchError(
                "owned terminal cleanup failed at authenticated tree observation"
            ) from exc
        matches = exact_matches("graceful")
        if not matches:
            break
        for item in matches:
            if (
                not item.started_at_utc
                or not callable(authenticates_pid)
                or not authenticates_pid(item.pid)
            ):
                raise ProcessLaunchError(
                    "owned terminal cleanup refused a foreign replacement identity"
                )
            fingerprint = process_fingerprint(item)
            prior = identities.setdefault(item.pid, (item, fingerprint))
            if prior != (item, fingerprint):
                raise ProcessLaunchError(
                    "owned terminal cleanup refused a reused process identity"
                )
            if item.pid not in requested:
                # A freshly-created, ownership-proven replacement can be
                # inventory-visible before Windows has created its top-level
                # window. Keep the same fail-closed deadline and lineage checks,
                # but retry until the window becomes available instead of
                # treating that startup race as a permanent refusal.
                try:
                    if _request_main_window_close(item.pid):
                        requested.add(item.pid)
                except Exception as exc:
                    raise ProcessLaunchError(
                        "owned terminal cleanup failed at graceful close request"
                    ) from exc
        time.sleep(0.1)
    owned.request_termination()
    try:
        owned.communicate_tree(tree_timeout=10.0)
    except Exception as exc:
        raise ProcessLaunchError(
            "owned terminal cleanup failed at authenticated tree fallback"
        ) from exc
    if not owned.ownership_verified:
        raise ProcessLaunchError(
            "owned terminal cleanup could not verify authenticated tree completion"
        )
    if exact_matches("final"):
        raise ProcessLaunchError(
            "owned terminal cleanup could not prove exact executable absence within owned Job"
        )


def read_utf16le_log(path: str | Path) -> str:
    """Read a MetaEditor/tester log or `.ini`/`.set` file, decoding as
    UTF-16LE — the encoding MT5 always writes these files in, never
    UTF-8 (design's "Encodings" decision). Exported for later PRs (EA
    compilation, backtest) that parse these files."""
    return Path(path).read_text(encoding="utf-16-le")
