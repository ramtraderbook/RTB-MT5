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

A log reporting errors (any line containing "error"/"errors", excluding
the "0 errors" summary line itself) raises the base `CompileError`,
surfacing those lines in the exception message — the one genuine,
log-reported candidate defect. A `Result:` summary line reporting a
POSITIVE error count is ALSO authoritative evidence on its own (Judgment
Day Phase-9 audit round 2, item CF1) — some MetaEditor failure modes
report only that aggregate summary line, with no itemized per-error
detail lines above it; `CompileError` is raised in that case too, even
with zero extracted detail lines. A log lacking BOTH the "0 errors"
summary AND a positive-error-count summary AND any extracted error line
(an empty/truncated/mid-write-crashed log, or one with no `Result:` line
at all) is an ENVIRONMENT/infrastructure fault, never something the
candidate's own source could cause (a genuinely malformed strategy's
own source ALWAYS yields a log WITH error signal), and raises
`CompileLaunchError` (transient, retryable) instead (change
`phase-9-compile-smoke-front`, Judgment Day Phase-9 consolidated audit
item 4). A leading UTF-16 BOM (`U+FEFF`) on the decoded log content is
stripped before every pattern check, so the `^Result:` `MULTILINE`
anchor still matches a genuine summary line that happens to be the
log's very first line (item CF1).

Every other verification failure here — no log produced at all, the log
unreadable, or a clean "0 errors" log with a missing `.ex5` — is
likewise an ENVIRONMENT/infrastructure fault, transient/retryable.
"""

from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

from rtb.registry.models import TerminalConfig
from rtb.tester import process
from rtb.tester.errors import CompileError, CompileLaunchError, GuardRefusal, ProcessLaunchError
from rtb.tester.guard import (
    DEFAULT_RESEARCH_PREFIX,
    ApprovedTarget,
    assert_write_destination_approved,
    resolve_research_prefix,
)

__all__ = ["compile_ea"]

_COMPILE_LOG_FILENAME = "compile.log"

_ZERO_ERRORS_PATTERN = re.compile(r"\b0 errors\b", re.IGNORECASE)
# Judgment Day Phase-9 audit round 2, item CF1 (MEDIUM, reverse
# regression the item-4 fix introduced): `\berror\b` (singular only)
# never matches the plural "errors" MetaEditor's own summary line
# always uses ("Result: N errors, ..."), for ANY N including N=0 -- a
# genuine failure log whose ONLY signal is that summary line, with no
# itemized per-error detail lines above it, previously extracted ZERO
# error lines here, wrongly triggering the item-4 transient-
# `CompileLaunchError` branch instead of a terminal `CompileError`.
# Widened to `\berrors?\b` so both the singular and plural forms are
# matched.
_ERROR_LINE_PATTERN = re.compile(r"\berrors?\b", re.IGNORECASE)

# R2-1 (apply `phase-2-concurrency-hardening`, round 2, CRITICAL fix):
# anchors success detection to the REAL summary line MetaEditor writes
# to the `/log:<file>` this module actually reads via
# `process.read_utf16le_log()` -- confirmed against genuine captured
# artifacts (`backend/var/tester_jobs/<job-id>/compile.log`, UTF-16LE):
#
#     Result: 0 errors, 0 warnings, 409 ms elapsed, cpu='X64 Regular'
#
# The round-1 M1 pass anchored this pattern to
# "<path> - 0 errors, N warnings, ... elapsed" instead -- that shape
# belongs to MetaEditor's separate, ROLLING `logs/metaeditor.log`, NOT
# the per-compile `/log:` file `compile_ea()` reads. Anchored to that
# wrong shape, the pattern never matched a real clean compile, so
# `compile_ea()` raised `CompileError` and terminally rejected every
# single real candidate. `^Result: 0 errors, \d+ warnings?, .*elapsed`
# with `re.MULTILINE` fixes the correctness bug AND still defeats the
# pragma-message injection Judge B raised: a `#pragma message` log line
# is ALWAYS prefixed by MetaEditor with `<file>(<line>,<col>) :
# information: ...` context, so it can never itself START a log line
# with the literal text `Result:` -- the `^` anchor rejects it exactly
# the same way `_ZERO_ERRORS_PATTERN`'s old free substring match let it
# through.
_ZERO_ERRORS_SUMMARY_LINE_PATTERN = re.compile(
    r"^Result: 0 errors, \d+ warnings?, .*elapsed",
    re.MULTILINE,
)

# Judgment Day Phase-9 audit round 2, item CF1(a): the SAME anchored
# summary-line shape as `_ZERO_ERRORS_SUMMARY_LINE_PATTERN` above, but
# for a POSITIVE error count -- `[1-9]\d*` never matches a leading `0`,
# so this and the zero-errors pattern are mutually exclusive. A match
# here is AUTHORITATIVE, explicit evidence of a genuine candidate
# defect straight from MetaEditor's own reported count, independent of
# whether `_extract_error_lines()` below found any itemized per-line
# detail -- some MetaEditor failure modes report only the aggregate
# summary line with no itemized detail above it.
_POSITIVE_ERRORS_SUMMARY_LINE_PATTERN = re.compile(
    r"^Result: [1-9]\d* errors?, \d+ warnings?, .*elapsed",
    re.MULTILINE,
)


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
    `CompileLaunchError` (a `CompileError` subclass, change
    `phase-9-compile-smoke-front`) for any ENVIRONMENT/infrastructure
    fault that leaves the compile outcome unverifiable — never a
    candidate defect: the launch itself did not complete cleanly (any
    `ProcessLaunchError` — a launch timeout, a foreign-terminal refusal,
    or a process-enumeration failure, i.e. the launch could not
    complete cleanly — caught here and re-raised with context, never
    leaked undocumented), MetaEditor produced no log at all, the
    produced log could not be read (corrupt/undecodable, or deleted
    mid-race), a clean "0 errors" log with the expected `.ex5` missing
    (vanished post-clean-compile), or a log lacking BOTH the "0 errors"
    summary AND a positive-error-count summary AND any extracted error
    line (an empty/truncated/mid-write-crashed log, or one with no
    `Result:` line at all, Judgment Day Phase-9 consolidated audit item
    4 / round 2 item CF1). Raises the base `CompileError` when the
    compile log itself reports errors -- at least one extracted error
    line, OR a `Result:` summary reporting a POSITIVE error count on its
    own (round 2 item CF1(a), authoritative even with zero extracted
    detail lines) — the one genuine, log-reported candidate defect; a
    malformed strategy's own source always yields a log WITH error
    signal, so every other verification gap above cannot be caused by
    the candidate itself and is retried instead of rejected (spec
    `ea-compilation`, requirements "Successful compile verifies .ex5
    produced" and "Compile errors surfaced from logs"). Raises
    `GuardRefusal` -- and the RULE, not a list, is what a caller should
    hold on to (item P4: a caller already catching `GuardRefusal` for the
    derived-target reason below MUST NOT be surprised the SAME exception
    type also covers a rejected SOURCE path; an earlier revision of this
    paragraph tried to fix that by promising an exhaustive enumeration,
    which promptly went stale — a count is the wrong shape for something
    that grows). THE RULE: every RESEARCH-BOUNDARY guard this function
    reaches raises `GuardRefusal` unwrapped, and no such refusal is
    remapped into a `CompileError` — including the ones raised by shared
    code rather than by this module (`assert_write_destination_approved()`
    on the `.ex5` cleanup destination, and `process.launch()`'s own
    spawn-time research-prefix re-check, which is NOT a
    `ProcessLaunchError` and so passes straight through the handler
    below). The quantifier is deliberately over BOUNDARY guards, not over
    every guard: `launch()`'s already-running-terminal refusals
    (`ForeignTerminalRunningError`/`ProcessEnumerationError`) ARE
    `ProcessLaunchError`s and ARE remapped to `CompileLaunchError`, as
    the paragraph further up already says. The reasons that live in THIS
    function, in execution order: (0) the
    `research_prefix` argument denotes a different boundary than the one
    `approved` was approved against (change
    `tester-single-research-boundary`, checked FIRST, before the derived
    target is even minted), (1) `mq5_path`/its `.ex5`
    sibling does not resolve under `approved.path`'s own
    research-terminal directory tree (Judgment Day Phase-9 audit round
    2, item RC6, correcting item CF6's earlier "skip the unlink"
    resolution) -- checked before `job_dir.mkdir()`/any
    unlink/`process.launch()`, so an out-of-tree source is refused with
    ZERO filesystem mutation, never silently deleted (the
    destructive-unlink concern) and never silently returned as a
    false-success artifact this run never produced (a pre-existing
    out-of-tree stale `.ex5` satisfying the post-launch existence check
    -- the regression item CF6's "skip, don't refuse" resolution
    introduced), and (2) the derived MetaEditor path fails its
    research-prefix re-check, which happens AFTER (1) because
    `_derive_metaeditor_target()` is called after the confinement loop --
    still before anything is spawned, so `runner.run` is never invoked in
    that case either.
    """
    if not isinstance(approved, ApprovedTarget):
        raise TypeError(
            "compile_ea() requires a guard.ApprovedTarget, got "
            f"{type(approved).__name__!r}; obtain one via guard.approve() "
            "first."
        )

    # ONE boundary per token (change `tester-single-research-boundary`),
    # resolved BEFORE `_derive_metaeditor_target()` below re-checks the
    # DERIVED MetaEditor path against it: that derivation used the
    # caller's PARAMETER and then minted a synthetic `ApprovedTarget`
    # carrying it, so a parameter disagreeing with `approved`'s own
    # prefix propagated into a fresh token instead of being refused.
    research_prefix = resolve_research_prefix(approved, research_prefix)

    # Absolutized (fix `phase-2-tester-hardening`, F3) BEFORE any
    # filesystem mutation below, so `mq5_path`/`ex5_path` (and every
    # check against them) never depend on the Python process's own cwd.
    mq5_path = Path(mq5_path).absolute()
    # A non-`.mq5` source is a caller contract violation. Validate it
    # HERE (not only at the driver's `_step_generated` binding check) so
    # EVERY caller is protected — otherwise a caller passing an existing
    # `.ex5` as the source would have `ex5_path == mq5_path`, and the
    # pre-launch cleanup below would silently DELETE that file before
    # launch (change `phase-9-compile-smoke-front`; re-judge finding).
    if mq5_path.suffix.lower() != ".mq5":
        raise ValueError(
            f"compile_ea() requires a .mq5 source path, got {mq5_path!r}; "
            "a non-.mq5 source is a caller contract violation."
        )
    ex5_path = mq5_path.with_suffix(".ex5")

    # Research-tree confinement -- FAIL CLOSED, BEFORE any filesystem
    # mutation (job_dir.mkdir/unlink/launch) (Judgment Day Phase-9 audit
    # round 2, item RC6, MUST -- confirmed by two independent reviewers
    # as a regression the item-CF6 "skip the unlink" resolution
    # introduced): the driver's OWN `_step_generated()` binding guard
    # (item 6 -> R5 -> P1) confines `mq5_path`/`ex5_path` to `approved`'s
    # research tree BEFORE ever calling this function -- but that guard
    # lives ONLY in the driver. A non-driver caller reaching
    # `compile_ea()` directly with a valid research `ApprovedTarget`
    # (e.g. `rtb.tester.pipeline.run_research_pipeline()`, a public
    # exported entry that applies no confinement of its own) and an
    # OUT-OF-TREE `mq5_path` must be refused OUTRIGHT: the earlier
    # "skip the unlink, but still let compile proceed" resolution let a
    # PRE-EXISTING out-of-tree stale `.ex5` survive AND satisfy the
    # post-launch `ex5_path.exists()` check below, so `compile_ea()`
    # returned it as a fresh artifact even when THIS run wrote nothing --
    # a stale-artifact FALSE SUCCESS, strictly worse than the original
    # destructive-unlink concern. Raising here, before `job_dir.mkdir()`/
    # any unlink/`process.launch()`, closes both: no destructive delete
    # of an out-of-tree file, AND no false-success return of a stale
    # out-of-tree artifact this run never produced. realpath BOTH sides
    # symmetrically (mirrors the driver's own item-P1 fix) -- never a
    # substring-prefix check a `..` segment could walk out of.
    research_root = Path(os.path.realpath(str(Path(approved.path).parent)))
    for artifact_name, artifact_path in (("mq5_path", mq5_path), ("ex5_path", ex5_path)):
        real_artifact_path = Path(os.path.realpath(str(artifact_path)))
        if not real_artifact_path.is_relative_to(research_root):
            raise GuardRefusal(
                f"compile_ea()'s {artifact_name} {artifact_path!r} (realpath "
                f"{real_artifact_path!r}) does not resolve under approved terminal "
                f"{approved.terminal_id!r}'s own directory tree {research_root!r}; "
                "refusing to compile -- an out-of-tree source/artifact path is never "
                "trusted just because `approved` itself is a valid research target."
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
    try:
        job_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        # An undeletable/permission-denied/otherwise-unmakeable job
        # directory is an environment/IO fault, not a candidate defect
        # -- transient, retryable (NICE item (c), round 2), mirroring
        # the identical classification the pre-launch cleanup below
        # already uses for its own `OSError`.
        raise CompileLaunchError(
            f"could not create compile job directory {job_dir!r} for {mq5_path!r}: {exc}"
        ) from exc

    log_path = job_dir / _COMPILE_LOG_FILENAME

    # The driver always passes a FIXED compile `cwd` (job dirs are
    # reused across retries), so `log_path`/`ex5_path` can be leftovers
    # from a prior run in the same directory. Unlink both BEFORE
    # launching so a failed re-run can never read a prior run's stale
    # "0 errors" log or stale artifact as its own success (change
    # `phase-9-compile-smoke-front`) -- both are now GUARANTEED
    # in-tree (the confinement refusal above already rejected an
    # out-of-tree `mq5_path`/`ex5_path` before this point is ever
    # reached). A locked/undeletable leftover (e.g. a prior timed-out
    # MetaEditor whose kill did not release the handle) is an
    # environment/IO fault, not a candidate defect — surface it as the
    # same transient `CompileLaunchError` the post-launch IO guards use,
    # so the driver retries (bounded) instead of crashing uncaught
    # (re-judge finding).
    # Change `audit-queue-hardening`: this module's protection against a
    # redirected tree was ordering-dependent -- its own artifact
    # containment loop compares two paths derived from the SAME possibly
    # redirected parent (so a ROOT junction moves both and it passes
    # vacuously), and safety came only from `_derive_metaeditor_target()`
    # happening to run first. A blind judge flagged exactly that. Calling
    # the shared guard makes the protection explicit and independent of
    # call order, which is what "defense in depth" was claiming.
    # `ex5_path` ONLY. It derives from `mq5_path`, which for a staged
    # compile lives inside the terminal tree -- that is the destination
    # this guard is for.
    #
    # `log_path` is deliberately NOT guarded: it lives in `job_dir`,
    # derived from `cwd`/`jobs_root` and never from `approved.path`. An
    # earlier revision guarded it too, on a comment claiming "both
    # unlink targets sit INSIDE the terminal tree" -- false, and it
    # refused EVERY production compile, since the default jobs root is a
    # repo-relative directory that can never resolve under the research
    # prefix. A blind judge caught it. The suite did not, because every
    # compile test happens to place its job directory under the same
    # tmp_path it passes as the research prefix.
    assert_write_destination_approved(ex5_path, approved)
    try:
        log_path.unlink(missing_ok=True)
        ex5_path.unlink(missing_ok=True)
    except OSError as exc:
        raise CompileLaunchError(
            f"could not clear stale compile artifacts before launch for "
            f"{mq5_path!r}: {exc}"
        ) from exc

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
        # `CompileLaunchError` (a `CompileError` subclass, change
        # `phase-9-compile-smoke-front`) with context so `compile_ea()`
        # never leaks an error type its own docstring doesn't promise,
        # while still letting a caller distinguish this transient
        # launch/timeout hiccup from a genuine log-reported compile
        # failure (raised below as base `CompileError`).
        raise CompileLaunchError(
            f"MetaEditor launch for {mq5_path!r} did not complete: {exc}"
        ) from exc

    if not log_path.exists():
        # No log at all is an ENVIRONMENT/infrastructure fault, never a
        # candidate defect: a genuinely malformed strategy ALWAYS yields
        # a log WITH error lines -- "no log at all" cannot be caused by
        # the candidate's own source, so this is transient/retryable,
        # never a terminal reject (change `phase-9-compile-smoke-front`).
        raise CompileLaunchError(
            f"MetaEditor produced no log at {log_path!r} for {mq5_path!r}; "
            "cannot verify the compile outcome without a log."
        )

    try:
        log_content = process.read_utf16le_log(log_path)
    except (UnicodeDecodeError, OSError) as exc:
        # A corrupt/undecodable or mid-race-deleted log is an
        # environment/IO fault, not a candidate defect -- transient,
        # retryable (change `phase-9-compile-smoke-front`).
        raise CompileLaunchError(
            f"compile log at {log_path!r} for {mq5_path!r} could not be "
            f"read: {exc!r}"
        ) from exc

    # Judgment Day Phase-9 audit round 2, item CF1: strip a leading
    # UTF-16 BOM (U+FEFF) -- `process.read_utf16le_log()` decodes with
    # the fixed-byte-order "utf-16-le" codec (never the BOM-stripping
    # generic "utf-16" codec, per design's own "Encodings" decision), so
    # a REAL MetaEditor log that happens to start with a BOM would
    # otherwise decode to a string whose first character is U+FEFF,
    # making the `^Result:` `re.MULTILINE` anchor (which matches only at
    # the very start of the string or right after a `\n`) never match
    # the first line even when it IS a genuine `Result:` summary line.
    log_content = log_content.removeprefix("\ufeff")

    if not _ZERO_ERRORS_SUMMARY_LINE_PATTERN.search(log_content):
        error_lines = _extract_error_lines(log_content)
        # Judgment Day Phase-9 audit round 2, item CF1(a): an explicit
        # POSITIVE-error-count `Result:` summary line is authoritative
        # evidence of a genuine candidate defect straight from
        # MetaEditor's own reported count -- terminal `CompileError`
        # even when `error_lines` is empty (some MetaEditor failure
        # modes report only the aggregate summary, no itemized detail).
        reports_positive_errors = bool(
            _POSITIVE_ERRORS_SUMMARY_LINE_PATTERN.search(log_content)
        )
        if not error_lines and not reports_positive_errors:
            # Change `phase-9-compile-smoke-front` follow-up (Judgment Day
            # Phase-9 consolidated audit, item 4): a log with NEITHER a
            # "0 errors" summary, NOR a positive-error-count summary, NOR
            # any extracted error line (including no `Result:` line at
            # all) is not trustworthy evidence of a genuine candidate
            # defect -- a malformed strategy's own source ALWAYS yields a
            # log WITH error signal (module docstring's "Success
            # detection" section), so an empty/truncated/mid-write-
            # crashed log here is an ENVIRONMENT fault, exactly like the
            # missing-log and missing-.ex5 cases below, and must be
            # retried, never terminally reject the candidate.
            raise CompileLaunchError(
                f"compile log for {mq5_path!r} reported neither a genuine "
                '"0 errors" summary line nor any extracted error line -- an '
                "incomplete/untrustworthy log cannot verify the compile "
                "outcome, and cannot be caused by the candidate's own source "
                "(which always yields error lines when it genuinely fails to "
                "compile)"
            )
        raise CompileError(
            f"compile of {mq5_path!r} reported errors:\n"
            + "\n".join(error_lines or [log_content.strip()])
        )

    if not ex5_path.exists():
        # Clean "0 errors" log but no artifact = IO/AV/environment fault
        # post-clean-compile, never a candidate defect -- a genuinely
        # malformed strategy never produces a clean log in the first
        # place, so this is transient/retryable (change
        # `phase-9-compile-smoke-front`).
        raise CompileLaunchError(
            f'compile of {mq5_path!r} reported "0 errors" but did not '
            f"produce the expected artifact {ex5_path!r}; exit code alone "
            "is never trusted (design's \"Success detection\" decision) — "
            "verified via log + artifact existence, this compile is "
            "reported as an environment fault (output verification "
            "failed) rather than rejecting the candidate."
        )

    return ex5_path
