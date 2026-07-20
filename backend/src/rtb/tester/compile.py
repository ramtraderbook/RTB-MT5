"""EA compilation via MetaEditor — `.mq5` -> `.ex5` (PR3, Phase 2).

`compile_ea()` is the ONLY public entry point this module adds. It
never spawns a process directly: like every other module under
`rtb.tester` (other than `rtb.tester.process` itself, the single
guarded choke point), this module imports no `subprocess`/
`os.system`/`os.startfile`/... — see the standing structural
no-unguarded-spawn gate in
`backend/tests/test_tester_structural_guard.py`. Every actual spawn
goes through `rtb.tester.process.launch()`, completely unmodified by
this PR.

## Deriving the MetaEditor executable path

MetaEditor is a sibling of the approved research terminal's own
executable, in the SAME directory (design's Module Layout). The
literal executable filename lives ONLY in `rtb.tester.process`
(`process.METAEDITOR_EXECUTABLE_NAME`) per the structural gate's
confinement rule — it is never spelled out in this module.
`compile_ea()` derives the MetaEditor path EXCLUSIVELY from
`approved.path`'s own directory. There is no parameter through which a
caller can supply a different executable name or path. The derived
path then passes THREE independent, fail-closed checks before
anything is spawned:

1. A local `os.path.realpath`-based re-check against `research_prefix`
   (`_derive_metaeditor_target()` below), mirroring the exact pattern
   `process.launch()` itself uses at spawn time (its own FORWARD
   CONSTRAINT, Engram `rtb-mt5/phase2-guard-hardening`). This check is
   duplicated locally rather than importing `process.py`'s private
   helper, so `process.py` stays completely untouched by this PR.
2. `guard.py`'s own `ApprovedTarget.__init__` re-validation (mode +
   lexically-canonicalized path prefix), unmodified, when this module
   mints a NEW `ApprovedTarget` for the derived path.
3. `process.launch()`'s own independent spawn-time realpath re-check
   (unmodified), run again when this module calls it with the newly
   minted token — the exact same defense-in-depth chain every other
   launch target in this codebase goes through.

If the derived path resolves outside `research_prefix` at any of
these layers, a `GuardRefusal` is raised and `runner.run` is NEVER
invoked.

## Success detection

Design decision "Success detection": MetaEditor's exit code is a
compiled-file COUNT, not a success/failure flag — this module always
calls `process.launch(..., check_exit_code=False)` and never trusts
the exit code alone (spec `ea-compilation`). Success is determined
ONLY by:

1. Parsing the compile log (`process.read_utf16le_log` — MetaEditor
   always writes it UTF-16LE, never UTF-8, design's "Encodings"
   decision) for the literal phrase `"0 errors"`.
2. Independently confirming the expected `.ex5` artifact actually
   exists on disk.

Either check failing raises `CompileError` — a log reporting errors
(any line containing "error", excluding the "0 errors" summary line
itself) surfaces those lines in the exception message; a clean log
with a missing `.ex5` is reported as an output-verification failure,
never silently treated as success.
"""

from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

from rtb.registry.models import TerminalConfig
from rtb.tester import process
from rtb.tester.errors import CompileError, GuardRefusal, ProcessLaunchError
from rtb.tester.guard import DEFAULT_RESEARCH_PREFIX, ApprovedTarget

__all__ = ["compile_ea"]

_COMPILE_LOG_FILENAME = "compile.log"

_ZERO_ERRORS_PATTERN = re.compile(r"\b0 errors\b", re.IGNORECASE)
_ERROR_LINE_PATTERN = re.compile(r"\berror\b", re.IGNORECASE)


def _is_realpath_within_research_prefix(real_path: str, research_prefix: str) -> bool:
    """Local duplicate of `process.py`'s own realpath-prefix check.

    Deliberately NOT imported from `process.py` — that helper is
    private to that module, and this module must not reach into it.
    Duplicating the small, already-tested comparison here keeps
    `process.py` completely untouched by this PR."""
    normalized_path = real_path.replace("\\", "/").casefold()
    normalized_prefix = os.path.normpath(research_prefix).replace("\\", "/").casefold()
    return normalized_path.startswith(normalized_prefix)


def _derive_metaeditor_target(approved: ApprovedTarget, *, research_prefix: str) -> ApprovedTarget:
    """Mint a fresh `ApprovedTarget` for MetaEditor, derived ONLY from
    `approved.path`'s own directory — never from caller input.

    See the module docstring's "Deriving the MetaEditor executable
    path" section for the full three-layer fail-closed chain this
    result feeds into."""
    metaeditor_path = str(Path(approved.path).parent / process.METAEDITOR_EXECUTABLE_NAME)

    real_metaeditor_path = os.path.realpath(metaeditor_path)
    if not _is_realpath_within_research_prefix(real_metaeditor_path, research_prefix):
        raise GuardRefusal(
            f"derived MetaEditor path {metaeditor_path!r} (realpath "
            f"{real_metaeditor_path!r}) for terminal {approved.terminal_id!r} "
            f"is outside the configured research path prefix "
            f"{research_prefix!r}; refusing to compile — a derived "
            "executable path must independently pass the same "
            "spawn-time research-prefix re-check as any other launch "
            "target, never trusted just because it was derived from an "
            "already-approved directory."
        )

    synthetic_terminal = TerminalConfig(
        id=f"{approved.terminal_id}:metaeditor",
        path=metaeditor_path,
        # Always Mode.RESEARCH: `approved` could only ever have been
        # minted for a research-mode terminal in the first place
        # (`guard.approve()`/`ApprovedTarget.__init__` refuse any other
        # mode) — never re-derived from unchecked input.
        mode=approved.mode,
        installed=True,
    )
    # `ApprovedTarget.__init__` re-runs guard.py's own lexical
    # canonicalize + prefix validation, unmodified, as a second,
    # independent layer on top of the realpath check above.
    return ApprovedTarget(synthetic_terminal, research_prefix=research_prefix)


def _extract_error_lines(log_content: str) -> list[str]:
    """Best-effort extraction of MetaEditor error lines from the
    compile log, excluding the "0 errors" summary line itself."""
    return [
        line
        for line in log_content.splitlines()
        if _ERROR_LINE_PATTERN.search(line) and not _ZERO_ERRORS_PATTERN.search(line)
    ]


def compile_ea(
    approved: ApprovedTarget,
    mq5_path: str | Path,
    *,
    runner: process.ProcessRunner | None = None,
    research_prefix: str = DEFAULT_RESEARCH_PREFIX,
    jobs_root: str | Path = process.DEFAULT_JOBS_ROOT,
    cwd: str | Path | None = None,
    timeout: float = 120,
) -> Path:
    """Compile `mq5_path` via MetaEditor, routed through the guard +
    the single process-control choke point (`process.launch()`).

    `approved` MUST be a `guard.ApprovedTarget` for the RESEARCH
    terminal whose directory MetaEditor is derived from — obtain one
    via `guard.approve(registry, terminal_id)` first (spec
    `ea-compilation`, requirement "Compile passes through the guard").
    A caller with only an `audit_readonly` (or any other non-research)
    terminal id can never construct a valid `approved` in the first
    place, so it never reaches this function at all, and MetaEditor is
    never launched.

    Returns the path to the produced `.ex5` on success. Raises
    `CompileError` when: the launch itself times out
    (`process.launch()`'s own `ProcessLaunchError` is caught here and
    re-raised as `CompileError` with context, never leaked
    undocumented); the compile log reports errors; or the log is clean
    but the expected `.ex5` was not produced — never a silent/partial
    success (spec `ea-compilation`, requirements "Successful compile
    verifies .ex5 produced" and "Compile errors surfaced from logs").
    Raises `GuardRefusal` if the derived MetaEditor path fails its
    research-prefix re-check before anything is spawned (`runner.run`
    is never invoked in that case).
    """
    if not isinstance(approved, ApprovedTarget):
        raise TypeError(
            "compile_ea() requires a guard.ApprovedTarget, got "
            f"{type(approved).__name__!r}; obtain one via guard.approve() "
            "first."
        )

    metaeditor_approved = _derive_metaeditor_target(approved, research_prefix=research_prefix)

    # `job_dir` is always made ABSOLUTE (`Path.absolute()` — a pure,
    # filesystem-untouching normalization, deliberately NOT
    # `Path.resolve()`/`os.path.realpath`) before use, mirroring
    # `run_backtest()` (`backtest.py`) and `process.launch()` itself
    # exactly. Without this, `job_dir` (and the `/log:<log_path>`
    # argument built from it) stays relative to whatever the caller's
    # process cwd happens to be, while `process.launch()` still
    # absolutizes the subprocess `cwd` it hands the runner — a REAL
    # MetaEditor process then resolves the relative `/log:` argument
    # against that ABSOLUTE subprocess cwd, landing somewhere
    # `compile_ea()`'s own post-launch check (below) never looks,
    # producing a false `CompileError('MetaEditor produced no log')`
    # even though MetaEditor compiled successfully (confirmed against
    # a real terminal, Engram `rtb-mt5/real-terminal-revalidation`).
    job_dir = (Path(cwd) if cwd is not None else Path(jobs_root) / str(uuid.uuid4())).absolute()
    job_dir.mkdir(parents=True, exist_ok=True)

    mq5_path = Path(mq5_path)
    ex5_path = mq5_path.with_suffix(".ex5")
    log_path = job_dir / _COMPILE_LOG_FILENAME

    # MetaEditor's exit code is a compiled-file COUNT, not a
    # success/failure flag (design's "Success detection" decision) —
    # `check_exit_code=False` is mandatory here; success is determined
    # exclusively by the log + artifact checks below, never the exit
    # code (spec `ea-compilation`).
    try:
        process.launch(
            metaeditor_approved,
            runner=runner,
            args=[f"/compile:{mq5_path}", f"/log:{log_path}"],
            cwd=job_dir,
            timeout=timeout,
            research_prefix=research_prefix,
            check_exit_code=False,
        )
    except ProcessLaunchError as exc:
        # `process.launch()` raises its own `ProcessLaunchError` on a
        # timeout regardless of `check_exit_code` — undocumented for
        # this function's own contract otherwise. Re-raise as
        # `CompileError` with context so `compile_ea()` never leaks an
        # error type its own docstring doesn't promise.
        raise CompileError(
            f"MetaEditor launch for {mq5_path!r} did not complete: {exc}"
        ) from exc

    if not log_path.exists():
        raise CompileError(
            f"MetaEditor produced no log at {log_path!r} for {mq5_path!r}; "
            "cannot verify the compile outcome without a log."
        )

    log_content = process.read_utf16le_log(log_path)

    if not _ZERO_ERRORS_PATTERN.search(log_content):
        error_lines = _extract_error_lines(log_content)
        raise CompileError(
            f"compile of {mq5_path!r} reported errors:\n"
            + "\n".join(error_lines or [log_content.strip()])
        )

    if not ex5_path.exists():
        raise CompileError(
            f'compile of {mq5_path!r} reported "0 errors" but did not '
            f"produce the expected artifact {ex5_path!r}; exit code alone "
            "is never trusted (design's \"Success detection\" decision) — "
            "verified via log + artifact existence, this compile is "
            "reported as a failure (output verification failed)."
        )

    return ex5_path
