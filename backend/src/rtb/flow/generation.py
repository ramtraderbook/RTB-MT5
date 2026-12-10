"""Open MQL5 generation scaffolding + bounded repair loop (change
`rtb-flow-generation-front`, Slice 2, design § "Technical Approach" /
"Loop State Machine").

`scaffold_project()` turns a validated `StrategyDesign` + caller-minted
`candidate_id` into a byte-deterministic, self-contained MQL5 project
under a gitignored workspace (design § "Workspace Layout") -- no wall
clock anywhere, so the identical `(design, candidate_id, kernel_root)`
always produces byte-identical `params.json`/`strategy_design.json`/
initial `manifest.json` content.

`run_generation_loop()` drives that scaffolded project through
structural -> compile -> static -> smoke -> semantic, per attempt,
through the injectable `rtb.flow.deps.GenerationDeps` seam -- every
external effect (codegen, MetaEditor compile, smoke backtest,
diagnostic-mode backtest) is a `Callable` field; default pytest injects
fakes; the real adapters (`rtb.flow.adapters`) are exercised only by
the one gated `@real_terminal` test. Loop exhaustion (any stage's
repair budget spent) is a RESULT (`GenerationResult(kind=
GENERATION_FAILED, ...)`), never an exception -- the scaffolded
workspace is kept for forensics on failure, but the returned
`GenerationResult` is the ONLY success signal a caller may trust
(design § "Loop State Machine").

The fifth stage, `GenerationStage.SEMANTIC` (change
`rtb-flow-generation-front`, Slice 3, design-slice3.md § "Loop wiring"),
runs LOG-REPLAY semantic verification over diagnostic-mode `Signal_Log`
evidence after SMOKE succeeds: `deps.diagnostic_backtest_fn(ex5_path)`
runs a SEPARATE backtest, `rtb.flow.diagnostics.parse_diagnostic_log()`/
`extract_signal_evals()` turn its raw text into typed
`SignalEvalRecord`s (a `DiagnosticParseError` here is caught INSIDE the
loop and consumes `limits.max_semantic_repairs`, exactly like a
`StaticFinding` -- see `rtb.flow.errors`'s own docstring for why), and
`rtb.flow.semantics.evaluate_semantics()` produces the verdict.
`REFUTED`/`INCONCLUSIVE`/`NOT_APPLICABLE` feed repair feedback (audit
finding F8, Judgment Day round 2: `NOT_APPLICABLE` used to proceed
straight to `GENERATED` here, disagreeing with `rtb.flow.verification.
freeze_and_mint`'s own refusal to mint `NOT_APPLICABLE` -- a design
could "succeed" generation and then be permanently unmintable, since
`acceptance_examples` is write-once after registration; the two gates
now agree, and exhaustion carries an actionable message naming what to
change); a `VERIFIED` outcome that does NOT clear `rtb.flow.semantics.
reaches_the_evidence_floor()` (fix round 1, Judgment Day FIX 2 --
`freeze_and_mint`'s evidence floor, change `rtb-flow-earned-ceiling-and-
evidence-floor`) feeds repair feedback the SAME way, since regenerating
`.mq5` source can change how many bars the signal fires on; only a
`VERIFIED` outcome that ALSO clears the floor proceeds to `GENERATED`,
writing `traceability.json` via `rtb.flow.traceability.build_traceability_entries()`/
`write_traceability()` using the SAME `static_report` already computed
earlier in that attempt's STATIC stage (no `run_static_checks()`
re-run). `project_dir/diagnostic_log.txt` is written on every attempt
that reaches parseable SEMANTIC evidence (success or repair) -- same
"workspace kept for forensics" discipline `manifest.json` already
establishes.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import BinaryIO

from rtb.dependency_timeframes import has_relative_declarations, mql_code_views
from rtb.flow.deps import GenerationDeps, GenerationLimits
from rtb.flow.diagnostics import extract_signal_evals, parse_diagnostic_log
from rtb.flow.errors import (
    DiagnosticParseError,
    GenerationConfigError,
    KernelIntegrityError,
    ProjectLayoutError,
    WorkspaceOwnershipError,
)
from rtb.flow.models import StrategyDesign
from rtb.flow.semantics import (
    MINIMUM_VERIFIED_MATCHING_BARS,
    SemanticOutcome,
    evaluate_semantics,
    reaches_the_evidence_floor,
    unobserved_declared_exit_ids,
    verified_example_match_counts,
)
from rtb.flow.staticcheck import StaticSeverity, run_static_checks
from rtb.flow.traceability import build_traceability_entries, write_traceability
from rtb.flow.validator import RESERVED_INPUT_NAMES
from rtb.flow.workspace_paths import (
    _check_no_symlink_ancestor,
    reject_reserved_windows_device_name,
    reject_symlinked_design_root,
)
from rtb.mql_lifecycle import has_complete_lifecycle
from rtb.tester.errors import CompileError, CompileLaunchError

__all__ = [
    "DEFAULT_KERNEL_ROOT",
    "DEFAULT_WORKSPACE_ROOT",
    "GenerationOutcomeKind",
    "GenerationResult",
    "GenerationStage",
    "StageFeedback",
    "run_generation_loop",
    "scaffold_project",
    "validate_source_kernel_root",
]

# The five audited kernel files every generated project #includes and
# hash-pins (design § "Workspace Layout"). Deliberately duplicated here
# rather than imported from `rtb.flow.staticcheck` (which keeps its own
# copy private) -- this codebase's own established convention
# (`backend/tests/test_flow_kernel_layout.py`'s `_EXPECTED_KERNEL_FILES`)
# is a small, stable, per-module local tuple, not a shared constant
# module.
_KERNEL_FILENAMES: tuple[str, ...] = (
    "StrategyContext.mqh",
    "PositionOwnership.mqh",
    "RiskSizing.mqh",
    "TradeManagement.mqh",
    "SignalLogger.mqh",
)

_KERNEL_VERSION_PATTERN = re.compile(r'#define\s+RTB_KERNEL_VERSION\s+"([^"]+)"')

# A safe path segment: lowercase alnum/`_`/`-`, matching `StrategyDesign.
# strategy_id`'s own slug discipline (`rtb.flow.models._STRATEGY_ID_
# PATTERN`) -- rejects `..`/`/`/`\` outright, so a malicious/malformed
# `candidate_id` can never walk the scaffolded project directory outside
# `workspace_root` (threat matrix § "Generated-file classification").
_CANDIDATE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{2,63}$")


def _try_workspace_lock(handle: BinaryIO) -> bool:
    handle.seek(0)
    if os.name == "nt":
        import msvcrt

        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    import fcntl

    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def _unlock_workspace(handle: BinaryIO) -> None:
    handle.seek(0)
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        return

    import fcntl

    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextmanager
def _claim_workspace(
    workspace_root: str | Path, workspace_segment: str, candidate_id: str
) -> Iterator[None]:
    """Own one workspace across its complete destructive generation run."""

    if not _CANDIDATE_ID_PATTERN.fullmatch(candidate_id):
        raise ProjectLayoutError(
            f"candidate_id {candidate_id!r} is not a safe path segment -- must match "
            f"{_CANDIDATE_ID_PATTERN.pattern!r}; refusing to claim."
        )
    reject_reserved_windows_device_name(candidate_id, error_type=ProjectLayoutError)
    if not _CANDIDATE_ID_PATTERN.fullmatch(workspace_segment):
        raise ProjectLayoutError(
            f"workspace_id {workspace_segment!r} is not a safe path segment -- must match "
            f"{_CANDIDATE_ID_PATTERN.pattern!r}; refusing to claim."
        )
    reject_reserved_windows_device_name(workspace_segment, error_type=ProjectLayoutError)
    root = Path(workspace_root)
    _check_no_symlink_ancestor(
        root / ".ownership-root-check", base=root, error_type=ProjectLayoutError
    )
    root.mkdir(parents=True, exist_ok=True)
    _check_no_symlink_ancestor(
        root / ".ownership-root-check", base=root, error_type=ProjectLayoutError
    )
    lock_root = root / ".rtb-generation-locks"
    claim = lock_root / f"{workspace_segment}.claim"
    _check_no_symlink_ancestor(claim, base=root, error_type=ProjectLayoutError)
    lock_root.mkdir(mode=0o700, exist_ok=True)
    _check_no_symlink_ancestor(claim, base=root, error_type=ProjectLayoutError)
    handle = claim.open("a+b")
    locked = False
    try:
        if claim.stat().st_size == 0:
            handle.write(b"\0")
            handle.flush()
        locked = _try_workspace_lock(handle)
        if not locked:
            raise WorkspaceOwnershipError(
                f"generation workspace {workspace_segment!r} is owned by another process"
            )
        payload = json.dumps(
            {
                "candidate_id": candidate_id,
                "pid": os.getpid(),
                "workspace_id": workspace_segment,
            },
            sort_keys=True,
        ).encode("utf-8")
        handle.seek(0)
        handle.truncate()
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
        yield
    finally:
        if locked:
            try:
                _unlock_workspace(handle)
            except OSError:
                pass
        handle.close()


# Production default workspace/kernel roots, computed relative to this
# module's own file location (never a caller-supplied cwd): `backend/`
# is `parents[3]` from `backend/src/rtb/flow/generation.py`. These are
# NOT wired as actual function defaults (`scaffold_project`/
# `run_generation_loop` keep `workspace_root`/`kernel_root` required
# keyword-only parameters, design § "Interfaces") -- they exist so a
# production caller/test can reference the intended, `.gitignore`-line-
# 51-covered location (`backend/var/`) without hand-computing it.
_BACKEND_DIR = Path(__file__).resolve().parents[3]
DEFAULT_WORKSPACE_ROOT = _BACKEND_DIR / "var" / "generation"
DEFAULT_KERNEL_ROOT = _BACKEND_DIR / "mql5" / "kernel"


class GenerationStage(StrEnum):
    """The five stages `run_generation_loop()` drives, in order (design
    § "Loop State Machine"; `SEMANTIC` added by Slice 3, design-
    slice3.md § "Loop wiring" -- `dict.fromkeys(GenerationStage, 0)` for
    `repairs` needs no other code change)."""

    STRUCTURAL = "structural"
    COMPILE = "compile"
    STATIC = "static"
    SMOKE = "smoke"
    SEMANTIC = "semantic"


@dataclass(frozen=True, slots=True)
class StageFeedback:
    """One stage's repair feedback -- threaded back into
    `deps.generate_mq5_fn(design, feedback)` on the NEXT attempt."""

    stage: GenerationStage
    attempt: int
    messages: tuple[str, ...]


class GenerationOutcomeKind(StrEnum):
    """The two terminal outcomes `run_generation_loop()` returns."""

    GENERATED = "GENERATED"
    GENERATION_FAILED = "GENERATION_FAILED"


@dataclass(frozen=True, slots=True)
class GenerationResult:
    """The result of one `run_generation_loop()` call -- the ONLY
    success signal a caller may trust; a scaffolded workspace kept on
    disk after a `GENERATION_FAILED` outcome is never itself consumable
    evidence of success (design § "Loop State Machine")."""

    kind: GenerationOutcomeKind
    project_dir: Path
    attempts: int
    repairs: Mapping[GenerationStage, int]
    ex5_path: Path | None
    failed_stage: GenerationStage | None
    feedback_history: tuple[StageFeedback, ...]


def _kernel_hashes(kernel_root: Path) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for filename in _KERNEL_FILENAMES:
        path = kernel_root / filename
        if not path.is_file():
            raise KernelIntegrityError(
                f"kernel source file {path} is missing under kernel_root {kernel_root}"
            )
        hashes[filename] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def _read_kernel_version(kernel_root: Path) -> str:
    context_path = kernel_root / "StrategyContext.mqh"
    text = context_path.read_text(encoding="utf-8")
    match = _KERNEL_VERSION_PATTERN.search(text)
    if match is None:
        if "RTB_KERNEL_VERSION" in text:
            raise KernelIntegrityError(
                f"{context_path} declares invalid RTB_KERNEL_VERSION"
            )
        raise KernelIntegrityError(
            f"{context_path} is missing RTB_KERNEL_VERSION -- cannot version this kernel copy."
        )
    return match.group(1)


def validate_source_kernel_root(kernel_root: str | Path = DEFAULT_KERNEL_ROOT) -> None:
    """Ensure a source kernel is complete, readable, and versioned without materializing it."""
    root = Path(kernel_root)
    try:
        if not root.is_dir():
            raise KernelIntegrityError(f"kernel directory {root} is not a readable directory")
        _kernel_hashes(root)
        _read_kernel_version(root)
    except (OSError, UnicodeDecodeError) as exc:
        raise KernelIntegrityError(f"cannot read kernel source under {root}: {exc}") from exc
    except KernelIntegrityError as exc:
        raise KernelIntegrityError(f"kernel directory {root} is invalid: {exc}") from exc


def _verify_kernel_integrity(
    project_dir: Path, kernel_root: Path, expected_hashes: Mapping[str, str]
) -> None:
    """Read-only re-verification (no write) -- called on EVERY loop
    iteration (design § "Loop State Machine": "re-verify kernel
    hashes"), catching drift introduced mid-loop even without a fresh
    `scaffold_project()` call."""
    include_dir = project_dir / "Include" / "RTB"
    for filename, expected_hash in expected_hashes.items():
        copied_path = include_dir / filename
        if not copied_path.is_file():
            raise KernelIntegrityError(
                f"copied kernel file {copied_path} is missing from the scaffolded project"
            )
        actual_hash = hashlib.sha256(copied_path.read_bytes()).hexdigest()
        if actual_hash != expected_hash:
            raise KernelIntegrityError(
                f"copied kernel file {copied_path} sha256 {actual_hash!r} no longer matches "
                f"its kernel_root ({kernel_root}) source of truth ({expected_hash!r}). "
                "Either this workspace was scaffolded against an older kernel and the kernel "
                "has since been revised (the ordinary case after a kernel version bump -- "
                "register a fresh design_id to scaffold against the current kernel; this "
                "workspace cannot be refreshed in place), or the copy was tampered with. "
                "Both are refused identically: a candidate is only ever verified against the "
                "kernel it will actually run."
            )


def _copy_or_verify_kernel(
    include_dir: Path, kernel_root: Path, kernel_hashes: Mapping[str, str]
) -> None:
    """Idempotent kernel materialization for `scaffold_project()`: a
    kernel file not yet present in `include_dir` is copied fresh; one
    already present is HASH-VERIFIED against `kernel_hashes`, never
    silently overwritten -- the copy no longer matching its source means
    either the kernel was revised since this workspace was scaffolded
    (the ordinary case) or the copy was altered, and both MUST raise
    `KernelIntegrityError` rather than quietly re-copying over the
    evidence. Re-copying would destroy the only record of which kernel
    the existing artifacts were actually built against."""
    for filename, expected_hash in kernel_hashes.items():
        destination = include_dir / filename
        if destination.is_file():
            actual_hash = hashlib.sha256(destination.read_bytes()).hexdigest()
            if actual_hash != expected_hash:
                raise KernelIntegrityError(
                    f"copied kernel file {destination} sha256 {actual_hash!r} no longer "
                    f"matches its kernel_root ({kernel_root}) source of truth "
                    f"({expected_hash!r}). Either this workspace was scaffolded against an "
                    "older kernel and the kernel has since been revised (the ordinary case "
                    "after a kernel version bump -- register a fresh design_id to scaffold "
                    "against the current kernel; this workspace cannot be refreshed in "
                    "place), or the copy was altered. Both are refused identically: a "
                    "candidate is only ever verified against the kernel it will actually run."
                )
            continue
        destination.write_bytes((kernel_root / filename).read_bytes())


def _write_manifest(
    project_dir: Path,
    *,
    candidate_id: str,
    design: StrategyDesign,
    kernel_version: str,
    kernel_hashes: Mapping[str, str],
    status: str,
    attempts: int,
    ex5_sha256: str | None,
    failed_stage: GenerationStage | None = None,
    repairs: Mapping[GenerationStage, int] | None = None,
    feedback_history: tuple[StageFeedback, ...] = (),
    error_type: str | None = None,
    error_message: str | None = None,
) -> None:
    """Writes `project_dir/manifest.json`. On a `status="failed"` write,
    also carries STAGE EVIDENCE (design § "Loop State Machine" promise):
    `failed_stage`, the per-stage `repairs` count, and every stage's
    terminal feedback message -- so a forensic look at a failed
    workspace never has to re-derive what actually went wrong from the
    scaffolded `.mq5` alone. On a `status="aborted"` write (D2, C2 --
    cross-agent Judgment Day round 1), carries `error_type`/
    `error_message` naming the exception that escaped the attempt --
    `"aborted"` is a THIRD status, deliberately distinct from `"failed"`:
    a failed workspace means the candidate was judged and rejected; an
    aborted one means the run never reached a verdict at all.

    D5 (design.md § "byte-exact writes everywhere"): writes RAW UTF-8
    bytes via `write_bytes()`, never `write_text()` -- `write_text()`
    inherits Python's universal-newline TRANSLATION on write (`\\n` ->
    `os.linesep`, `\\r\\n` on this project's actual Windows-hosted
    toolchain), which `json.dumps()`'s own output never contains, so the
    written bytes would silently depend on the writing platform. Matches
    `rtb.flow.authoring.write_project_file`'s own `write_bytes()`
    discipline, the sanctioned writer this module is made consistent
    with.

    #9 (round 3, cross-agent Judgment Day, parent-verification
    follow-up): the evidence block (`failed_stage`/`repairs`/`feedback`)
    is emitted whenever a caller supplies EVIDENCE to record --
    `failed_stage is not None` (the `"failed"` case) OR `repairs is not
    None` (the `"aborted"` case: `_abort()` now always passes the
    `repairs` dict/`feedback_history` it has at the moment it
    quarantines) -- never gated on `failed_stage` ALONE, which the
    original round-2 fix left as the sole condition. That made every
    `"aborted"` manifest carry ZERO evidence regardless of how many
    attempts/repairs had already happened before the escaping exception
    -- strictly LESS forensically useful than the `"failed"` manifest
    `"aborted"` exists to be distinguished from, destroying D2's own
    justification for a separate status in the first place."""
    manifest: dict[str, object] = {
        "candidate_id": candidate_id,
        "strategy_id": design.strategy_id,
        "kernel_version": kernel_version,
        "kernel_hashes": dict(sorted(kernel_hashes.items())),
        "status": status,
        "attempts": attempts,
        "ex5_sha256": ex5_sha256,
    }
    if failed_stage is not None or repairs is not None:
        manifest["failed_stage"] = failed_stage.value if failed_stage is not None else None
        manifest["repairs"] = (
            {stage.value: count for stage, count in repairs.items()} if repairs else {}
        )
        manifest["feedback"] = [
            {"stage": entry.stage.value, "attempt": entry.attempt, "messages": list(entry.messages)}
            for entry in feedback_history
        ]
    if status == "aborted":
        manifest["error_type"] = error_type
        manifest["error_message"] = error_message
    (project_dir / "manifest.json").write_bytes(
        json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8")
    )


def _owned_project_paths(workspace_root: str | Path, workspace_segment: str) -> Path:
    """Resolve one owned project directory, refusing every escape (D4/C3).

    `reject_symlinked_design_root()` only ever inspects the LEAF
    `project_dir`, so the intermediate-component check (`workspace_root`) and
    the resolved-containment check live here. Extracted so every caller -- the
    scaffold, and the pre-scaffold resume validation that follows -- runs the
    SAME guard, never a second, weaker copy of it.
    """
    workspace_root_path = Path(workspace_root)
    project_dir = reject_symlinked_design_root(
        workspace_root_path, workspace_segment, error_type=ProjectLayoutError
    )
    _check_no_symlink_ancestor(project_dir, base=workspace_root_path, error_type=ProjectLayoutError)
    resolved_workspace_root = workspace_root_path.resolve()
    resolved_project_dir = project_dir.resolve()
    if not resolved_project_dir.is_relative_to(resolved_workspace_root):
        raise ProjectLayoutError(
            f"scaffolded project directory {resolved_project_dir} would resolve outside "
            f"workspace_root {resolved_workspace_root}; refusing to write."
        )
    return project_dir


def _require_safe_layout_paths(project_dir: Path, design: StrategyDesign) -> None:
    """Prove every write/delete target this loop touches is link-free (C3).

    `base=project_dir` walking to a REPRESENTATIVE file under each target is
    what makes the ancestor walk cover the reported attack surface:
    `Experts` (where `Experts/<strategy_id>.{mq5,ex5}` are written and
    unlinked every attempt), `Include` one level ABOVE `Include/RTB` and
    `RTB` itself, and `.rtb-verification` (the receipt-unlink target).
    Fail-closed, before anything is written, copied or deleted.
    """
    _check_no_symlink_ancestor(
        project_dir / "Experts" / f"{design.strategy_id}.mq5",
        base=project_dir,
        error_type=ProjectLayoutError,
    )
    _check_no_symlink_ancestor(
        project_dir / "Include" / "RTB" / _KERNEL_FILENAMES[0],
        base=project_dir,
        error_type=ProjectLayoutError,
    )
    _check_no_symlink_ancestor(
        project_dir / ".rtb-verification" / "compile-receipt.json",
        base=project_dir,
        error_type=ProjectLayoutError,
    )


def _generation_input_sha256(
    design: StrategyDesign,
    candidate_id: str,
    design_id: str,
    kernel_hashes: Mapping[str, str],
    kernel_version: str,
) -> str:
    """The canonical fingerprint of ONE generation input.

    Extracted so the value PERSISTED at allocation and the value RE-DERIVED
    when a persisted attempt is checked for reuse come from one rule, not two.
    """
    return hashlib.sha256(
        json.dumps(
            {
                "candidate_id": candidate_id,
                "design": json.loads(design.model_dump_json()),
                "design_id": design_id,
                "kernel_hashes": dict(sorted(kernel_hashes.items())),
                "kernel_version": kernel_version,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


def _scaffold_project_owned(
    design: StrategyDesign,
    candidate_id: str,
    *,
    workspace_root: str | Path,
    kernel_root: str | Path,
    workspace_id: str | None = None,
) -> Path:
    """Scaffold (or re-scaffold, idempotently) `workspace_root/
    workspace_id/` (defaulting to `candidate_id`) with the kernel copied +
    hash-pinned, `params.json`/
    `strategy_design.json`/an initial `manifest.json` (`status=
    "scaffolded"`) written, and an empty `Experts/` directory ready for
    `run_generation_loop()` to write `Experts/<design.strategy_id>.mq5`
    into on each attempt. No wall clock, no randomness -- byte-identical
    for the same `(design, candidate_id, kernel_root)` (design §
    "Workspace Layout").

    Raises `ProjectLayoutError` if either identity is not a safe path
    segment or is a Windows reserved device name (D6), or if the resulting
    project directory would resolve outside `workspace_root` (threat
    matrix § "Generated-file classification" -- defense in depth on top
    of the workspace-identity shape check), including through a symlinked/
    junctioned `workspace_root` itself (D4/C3, cross-agent Judgment Day
    round 1: `reject_symlinked_design_root()` alone only ever checked the
    LEAF `workspace_root/workspace_id` -- `workspace_root` being a
    junction was invisible to it, giving a junction'd `workspace_root` an
    arbitrary-write-and-delete primitive with no error signal).

    C3 (cross-agent Judgment Day round 1, parent-verification follow-up):
    the `workspace_root`-level check above only ever catches a link ON
    `workspace_root`/`project_dir` -- it has ZERO intermediate path
    components to walk between `base=workspace_root_path` and
    `target=project_dir` (`workspace_id` is one path segment), so it can
    never see a junction planted BELOW `project_dir`, on the directories
    this function and `run_generation_loop()` actually write into and
    delete from: `<project_dir>/Experts` (where `Experts/<strategy_id>.
    {mq5,ex5}` are written/unlinked every attempt) and `<project_dir>/
    Include` (the audited kernel copy target -- one level ABOVE
    `Include/RTB`, matching the reported attack: a junction at `Include`
    lets `Include/RTB/*.mqh` resolve through it even though `RTB` itself
    is never a link). Also guards `<project_dir>/.rtb-verification`, the
    same class of target this function unlinks a stale receipt from.
    Each is checked via the SAME `_check_no_symlink_ancestor()` used
    everywhere else in this package, by walking to a representative file
    actually written under it -- this function's own guard raises
    fail-closed BEFORE any `mkdir()`/unlink/kernel-copy runs, so nothing
    is ever written or deleted through a junction discovered here.
    Raises `KernelIntegrityError` if a kernel file is missing from
    `kernel_root`, or if the just-copied file's hash somehow fails to
    verify."""
    if not _CANDIDATE_ID_PATTERN.fullmatch(candidate_id):
        raise ProjectLayoutError(
            f"candidate_id {candidate_id!r} is not a safe path segment -- must match "
            f"{_CANDIDATE_ID_PATTERN.pattern!r}; refusing to scaffold."
        )
    # D6 (design.md § "the reserved-name guard lives with the other path
    # guards"): a Windows reserved device name (`con`, `nul`, ...)
    # satisfies `_CANDIDATE_ID_PATTERN` above but crashes `mkdir()` with
    # a raw, untyped `NotADirectoryError` instead of this documented
    # `ProjectLayoutError`.
    reject_reserved_windows_device_name(candidate_id, error_type=ProjectLayoutError)

    workspace_segment = candidate_id if workspace_id is None else workspace_id
    if not _CANDIDATE_ID_PATTERN.fullmatch(workspace_segment):
        raise ProjectLayoutError(
            f"workspace_id {workspace_segment!r} is not a safe path segment -- must match "
            f"{_CANDIDATE_ID_PATTERN.pattern!r}; refusing to scaffold."
        )
    reject_reserved_windows_device_name(workspace_segment, error_type=ProjectLayoutError)

    project_dir = _owned_project_paths(workspace_root, workspace_segment)

    experts_dir = project_dir / "Experts"
    include_dir = project_dir / "Include" / "RTB"
    _require_safe_layout_paths(project_dir, design)

    kernel_root_path = Path(kernel_root)
    kernel_hashes = _kernel_hashes(kernel_root_path)
    kernel_version = _read_kernel_version(kernel_root_path)

    (project_dir / ".rtb-verification" / "compile-receipt.json").unlink(missing_ok=True)
    experts_dir.mkdir(parents=True, exist_ok=True)
    include_dir.mkdir(parents=True, exist_ok=True)

    # Clear every stale `.mq5`/`.ex5` under `Experts/` left over from a
    # PREVIOUS generation attempt sequence for this exact `workspace_id`
    # (task 9 remediation, widened by W3 -- design.md ledger): a fresh
    # scaffold/re-scaffold must never let an old, possibly
    # successfully-compiled binary linger as if it belonged to the run
    # that is about to start. W3: purging only `design.strategy_id`'s OWN
    # `.mq5`/`.ex5` pair (the original task-9 scope) left an orphaned
    # `.mq5`/`.ex5` behind for a DIFFERENT strategy_id that a previous
    # scaffold under this SAME `workspace_id` might have produced --
    # every entry under `Experts/` is now purged, not only the one
    # matching the CURRENT design.
    for stale_glob in ("*.mq5", "*.ex5"):
        for stale_path in experts_dir.glob(stale_glob):
            if stale_path.is_file():
                stale_path.unlink()

    # M2c (design.md ledger): `traceability.json`/`diagnostic_log.txt`
    # are both SEMANTIC-stage evidence written only on a `GENERATED`
    # success (or a repaired SEMANTIC attempt) -- left in place across a
    # re-scaffold, either file could survive alongside a workspace that
    # subsequently re-scaffolds for a DIFFERENT design/attempt sequence
    # and never reaches SEMANTIC again, still asserting the OLD `VERIFIED`
    # evidence as if it belonged to the current one.
    (project_dir / "traceability.json").unlink(missing_ok=True)
    (project_dir / "diagnostic_log.txt").unlink(missing_ok=True)

    _copy_or_verify_kernel(include_dir, kernel_root_path, kernel_hashes)

    # D5 (design.md § "byte-exact writes everywhere"): `write_bytes()`,
    # never `write_text()` -- see `_write_manifest`'s own docstring for
    # why `write_text()`'s universal-newline translation makes the
    # written bytes platform-dependent even though `json.dumps()`'s
    # output never contains a bare `\r`.
    params = {parameter.name: parameter.default for parameter in design.parameters}
    (project_dir / "params.json").write_bytes(
        json.dumps(params, indent=2, sort_keys=True).encode("utf-8")
    )
    (project_dir / "strategy_design.json").write_bytes(
        design.model_dump_json(indent=2).encode("utf-8")
    )

    _write_manifest(
        project_dir,
        candidate_id=candidate_id,
        design=design,
        kernel_version=kernel_version,
        kernel_hashes=kernel_hashes,
        status="scaffolded",
        attempts=0,
        ex5_sha256=None,
    )

    return project_dir


def scaffold_project(
    design: StrategyDesign,
    candidate_id: str,
    *,
    workspace_root: str | Path,
    kernel_root: str | Path,
    workspace_id: str | None = None,
) -> Path:
    """Scaffold one workspace while holding exclusive cross-process ownership."""

    workspace_segment = candidate_id if workspace_id is None else workspace_id
    with _claim_workspace(workspace_root, workspace_segment, candidate_id):
        return _scaffold_project_owned(
            design,
            candidate_id,
            workspace_root=workspace_root,
            kernel_root=kernel_root,
            workspace_id=workspace_id,
        )


def _structural_check(source: object, design: StrategyDesign) -> tuple[str, ...]:
    """The cheap STRUCTURAL gate (design § "Loop State Machine"): a
    non-`str`/empty `source` is refused outright; otherwise checks every
    kernel `#include` and every reserved `Inp*` input declaration is
    present. Deliberately lighter than `run_static_checks()` (the
    STATIC stage) -- this only ever runs BEFORE a single line is
    written to disk or handed to MetaEditor."""
    if not isinstance(source, str) or not source.strip():
        return ("generated source is not a non-empty string",)

    messages: list[str] = []
    code_view, _, _ = mql_code_views(source)
    if not has_complete_lifecycle(source, code_view=code_view):
        messages.append("generated source requires one complete lifecycle")
    for filename in _KERNEL_FILENAMES:
        if filename not in source:
            messages.append(f"missing kernel #include for {filename!r}")

    for reserved_name in sorted(RESERVED_INPUT_NAMES):
        if not re.search(rf"\binput\b[^;\n]*\b{re.escape(reserved_name)}\b", source):
            messages.append(f"missing reserved input declaration {reserved_name!r}")

    return tuple(messages)


def _certified_success_resume(
    design: StrategyDesign,
    candidate_id: str,
    deps: GenerationDeps,
    *,
    workspace_root: str | Path,
    workspace_segment: str,
    kernel_root_path: Path,
    kernel_hashes: Mapping[str, str],
    kernel_version: str,
) -> GenerationResult | None:
    """Reuse one candidate's certified generation instead of scaffolding over it.

    JD-001 (`odd/tasks/initial-authoring-corrections.md`, round 1).
    `_scaffold_project_owned()` PURGES the workspace -- the compile receipt,
    every `Experts/*.mq5`/`*.ex5`, `traceability.json` and
    `diagnostic_log.txt` -- and the resume branch that used to run after it
    then read the purged `.ex5` back as success authority. This runs BEFORE
    the scaffold and BEFORE the loop's `_abort()` wrapper, and is READ-ONLY
    until every check passes.

    BOTH crash windows are resolved here, for the SAME candidate only:
    `SUCCEEDED` (certification completed) and `SEEDED` with a committed code
    authority (the crash landed between that commit and the success status).
    Either way the workspace's source, binary and kernel are validated against
    the persisted seed/authority and the attempt is then finished and
    selected -- never recompiled, never re-pinned.

    `None` means "continue on the ordinary path", so fresh routing is
    untouched: a different candidate's attempt, an absent attempt, and a
    `SEEDED` attempt with NO code authority (an unfinished seed, whose source
    may legitimately be absent because the crash preceded the write) all keep
    their existing behaviour. An `ALLOCATED` attempt (uncertain authoring
    ownership), and a persisted generation input that no longer matches this
    design/candidate/kernel -- for an unfinished seed too -- are REFUSED here,
    before any workspace mutation.

    Every failure REFUSES rather than repairing: the persisted seed must
    still be intact, the authored `.mq5` must still be the bytes that seed
    records, the `.ex5` digest must still be its committed code authority, and
    the kernel copies must still be the audited kernel. Nothing is deleted --
    in particular a refusal must NOT reach `_abort()`, whose
    unlink-and-quarantine cleanup belongs to an ACTIVE fresh attempt.

    The compile receipt is deliberately NOT re-checked here: `freeze_and_mint`
    already enforces it, and `rtb.flow` imports FROM this module, so a
    second copy could not even share the real rule.
    """
    repository = deps.authority_repository
    assert repository is not None
    assert deps.authority_design_id is not None
    assert deps.authority_now_fn is not None
    prior = repository.latest(deps.authority_design_id)
    if prior is None or prior.candidate_key != candidate_id:
        return None
    if prior.state == "ALLOCATED":
        # Uncertain authoring ownership: refused HERE, so the workspace of an
        # attempt nobody has accounted for is neither purged nor rewritten on
        # this path.
        raise GenerationConfigError(
            "allocated generation attempt has uncertain authoring ownership; "
            "explicitly abort it before retry"
        )
    if prior.state not in {"SEEDED", "SUCCEEDED"}:
        return None
    persisted_input = prior.generation_input_sha256
    current_input = _generation_input_sha256(
        design, candidate_id, deps.authority_design_id, kernel_hashes, kernel_version
    )
    if persisted_input != current_input:
        raise GenerationConfigError(
            f"persisted generation input {persisted_input!r} for candidate "
            f"{candidate_id!r} no longer matches this design and kernel "
            f"({current_input!r}); refusing to reuse an attempt generated from a "
            "different input"
        )
    code_sha256 = repository.code_sha256(prior.attempt_id)
    if code_sha256 is None:
        # An UNFINISHED seed -- the crash landed before the code authority was
        # committed. It is not certified evidence and has nothing to reuse, so
        # the ordinary path continues and replays this stored seed as the
        # source instead of regenerating it. The source on disk may
        # legitimately be ABSENT (the crash can precede its write), so nothing
        # here demands it: the stored seed is the authority for those bytes.
        return None

    project_dir = _owned_project_paths(workspace_root, workspace_segment)
    _require_safe_layout_paths(project_dir, design)
    mq5_path = project_dir / "Experts" / f"{design.strategy_id}.mq5"
    ex5_path = mq5_path.with_suffix(".ex5")

    seed = repository.seed(prior.attempt_id)
    if not mq5_path.is_file() or mq5_path.read_bytes() != seed.source_text.encode("utf-8"):
        raise GenerationConfigError(
            f"certified source {mq5_path} is missing or is no longer the bytes its "
            f"persisted seed records; refusing to reuse attempt {prior.attempt_id}"
        )
    code_view, _, _ = mql_code_views(seed.source_text)
    if not has_complete_lifecycle(seed.source_text, code_view=code_view):
        raise GenerationConfigError("certified source requires one complete lifecycle")
    if not ex5_path.is_file():
        raise GenerationConfigError(
            f"certified binary {ex5_path} is missing; refusing to reuse attempt "
            f"{prior.attempt_id} -- recompiling is not a substitute, MQL5 builds are "
            "not byte-reproducible"
        )
    if hashlib.sha256(ex5_path.read_bytes()).hexdigest() != code_sha256:
        raise GenerationConfigError(
            f"certified binary {ex5_path} no longer matches the code authority of "
            f"attempt {prior.attempt_id}; refusing to reuse it"
        )
    _verify_kernel_integrity(project_dir, kernel_root_path, kernel_hashes)

    repository.finish_success(
        attempt_id=prior.attempt_id, ex5_path=ex5_path, recorded_at_utc=deps.authority_now_fn()
    )
    repository.select_success(
        candidate_key=candidate_id,
        attempt_id=prior.attempt_id,
        recorded_at_utc=deps.authority_now_fn(),
    )
    _write_manifest(
        project_dir,
        candidate_id=candidate_id,
        design=design,
        kernel_version=kernel_version,
        kernel_hashes=kernel_hashes,
        status="generated",
        attempts=prior.ordinal,
        ex5_sha256=code_sha256,
    )
    return GenerationResult(
        kind=GenerationOutcomeKind.GENERATED,
        project_dir=project_dir,
        attempts=prior.ordinal,
        repairs={},
        ex5_path=ex5_path,
        failed_stage=None,
        feedback_history=(),
    )


def _run_generation_loop_owned(
    design: StrategyDesign,
    candidate_id: str,
    deps: GenerationDeps,
    limits: GenerationLimits,
    *,
    workspace_root: str | Path,
    kernel_root: str | Path,
    workspace_id: str | None = None,
) -> GenerationResult:
    """Drive one candidate's generated `.mq5` through structural ->
    compile -> static -> smoke, per attempt, up to `limits.
    max_code_attempts` total codegen invocations, with per-stage repair
    caps (design § "Loop State Machine"). `CompileLaunchError` (an
    ENVIRONMENT/infrastructure fault, `rtb.tester.compile.compile_ea`'s
    own taxonomy) is RE-RAISED UNCHANGED -- it consumes no repair
    budget and never becomes `GENERATION_FAILED`, exactly like
    `rtb.orchestrator.driver`'s own `CompileLaunchError` handling.

    C2 (design.md ledger, cross-agent Judgment Day round 1): the whole
    per-attempt loop body below is wrapped so that ANY exception that
    escapes an attempt -- `CompileLaunchError` included -- first
    quarantines the scaffolded workspace (`manifest.status="aborted"`,
    the `.ex5` unlinked) before propagating unchanged; see `_abort()`'s
    own docstring."""
    workspace_segment = candidate_id if workspace_id is None else workspace_id
    kernel_root_path = Path(kernel_root)
    # W5 (design.md ledger): seeded here so every closure below has a
    # bound value before the loop's first iteration; RE-READ at the top
    # of every iteration inside the loop (below) -- a `kernel_root`
    # revised MID-LOOP (a kernel version bump landing between two
    # attempts of the SAME run) was previously undetected even though
    # the design's own "Loop State Machine" section already promises
    # every iteration re-verifies against the kernel.
    kernel_hashes = _kernel_hashes(kernel_root_path)
    kernel_version = _read_kernel_version(kernel_root_path)
    if deps.authority_repository is not None:
        # JD-001: resolved BEFORE `_scaffold_project_owned()` (which
        # PURGES the workspace) and before the `_abort()` wrapper below,
        # so this candidate's own certified success is reused instead of
        # being deleted and then read back as missing evidence.
        if deps.authority_design_id is None or deps.authority_now_fn is None:
            raise GenerationConfigError("generation authority context is incomplete")
        resumed = _certified_success_resume(
            design,
            candidate_id,
            deps,
            workspace_root=workspace_root,
            workspace_segment=workspace_segment,
            kernel_root_path=kernel_root_path,
            kernel_hashes=kernel_hashes,
            kernel_version=kernel_version,
        )
        if resumed is not None:
            return resumed
    project_dir = _scaffold_project_owned(
        design,
        candidate_id,
        workspace_root=workspace_root,
        kernel_root=kernel_root,
        workspace_id=workspace_id,
    )
    # W5 (design.md ledger): seeded here so every closure below has a
    # bound value before the loop's first iteration; RE-READ at the top
    # of every iteration inside the loop (below) -- a `kernel_root`
    # revised MID-LOOP (a kernel version bump landing between two
    # attempts of the SAME run) was previously undetected even though
    # the design's own "Loop State Machine" section already promises
    # every iteration re-verifies against the kernel.
    kernel_hashes = _kernel_hashes(kernel_root_path)
    kernel_version = _read_kernel_version(kernel_root_path)
    mq5_path = project_dir / "Experts" / f"{design.strategy_id}.mq5"

    feedback: tuple[StageFeedback, ...] = ()
    attempt = 0
    repairs: dict[GenerationStage, int] = dict.fromkeys(GenerationStage, 0)
    feedback_history: list[StageFeedback] = []
    authority_attempt_id: str | None = None

    def _finish_authority(state: str) -> None:
        nonlocal authority_attempt_id
        repo, clock = deps.authority_repository, deps.authority_now_fn
        if repo is not None and authority_attempt_id is not None:
            current = repo.get(authority_attempt_id)
            if current is not None and current.state in {"ALLOCATED", "SEEDED"}:
                repo.finish_non_success(
                    attempt_id=authority_attempt_id,
                    state=state,
                    recorded_at_utc=clock() if clock is not None else "",
                )
        authority_attempt_id = None

    def _unlink_ex5_if_safe(ex5_path: Path) -> None:
        """C3 (cross-agent Judgment Day round 1, parent-verification
        follow-up) -- the arbitrary-DELETE half of the defect: a junction
        planted at `<project_dir>/Experts` AFTER `scaffold_project()`
        already ran (so scaffold's own C3 guard above never saw it) would
        otherwise let this "clean up any ghost `.ex5`" step delete a file
        OUTSIDE `workspace_root` while `_fail()`/`_abort()` still complete
        normally, with no error signal at all.

        Deliberately DIFFERENT failure mode from the WRITE-side guards
        (`scaffold_project`'s own checks, and the `mq5_path` write guard
        below -- both RAISE fail-closed, since there is no safe way to
        "skip" a write this loop's own progress depends on): a delete
        that cannot be proven safe is simply SKIPPED, never raised, so a
        candidate that has genuinely exhausted its repair budget (or hit
        a real infrastructure fault) can still reach its normal terminal
        state (`GENERATION_FAILED` / the re-raised exception) instead of
        the tampering ALSO taking down the whole loop. The only invariant
        this enforces is "nothing outside `workspace_root` is ever
        deleted" -- not "the loop must abort if it cannot clean up its
        own ghost `.ex5`".

        #3/#4 (round 3, cross-agent Judgment Day, parent-verification
        follow-up): this used to catch ONLY `ProjectLayoutError` (the
        ancestor-symlink guard's own typed error) -- any OTHER `OSError`
        from `is_file()`/`unlink()` themselves (a read-only or locked
        `.ex5`: a routine Windows occurrence -- antivirus mid-scan, a
        lingering MetaEditor file handle, an inherited read-only
        attribute) still propagated raw. That made this branch STRICTLY
        WORSE than `main`: the ordinary budget-exhaustion path (`_fail()`)
        would raise from a locked `.ex5`, escape into the C2 `except`
        wrapper below, re-enter `_abort()`, retry the SAME doomed unlink,
        and fail again -- where `main` (with no such unlink-safety guard
        at all) simply let a locked-file `OSError` from `Path.unlink()`
        propagate ONCE and stop, never looping back through `_abort()`.
        The whole OSError class is now swallowed here -- this is a
        BEST-EFFORT cleanup helper; it must never be the reason `_fail()`/
        `_abort()` themselves fail to complete."""
        try:
            if not ex5_path.is_file():
                return
            _check_no_symlink_ancestor(ex5_path, base=project_dir, error_type=ProjectLayoutError)
            ex5_path.unlink()
        except OSError, ProjectLayoutError:
            return

    def _fail(
        failed_stage: GenerationStage, *, messages: tuple[str, ...] | None = None
    ) -> GenerationResult:
        # A failed workspace must never keep a working binary around
        # (task 9 remediation): an earlier attempt IN THIS SAME loop run
        # may have compiled successfully before a later stage (STATIC/
        # SMOKE) rejected it, or before a later attempt regressed back to
        # a STRUCTURAL/COMPILE failure -- unlink any `.ex5` still sitting
        # next to `mq5_path` before this failure is persisted. C3: only
        # if that unlink can be proven safe -- see `_unlink_ex5_if_safe`'s
        # own docstring.
        _finish_authority("FAILED")
        _unlink_ex5_if_safe(mq5_path.with_suffix(".ex5"))
        if messages is not None:
            # M2a (design.md ledger, cross-agent Judgment Day round 1):
            # every TERMINAL (repair-budget-exhausted) call used to
            # return straight from its own repair-cap check WITHOUT
            # recording feedback -- the very message that explains why
            # the loop gave up on THIS attempt never reached
            # `feedback_history`/the failed manifest's own "feedback"
            # list, which then looked like it had stopped one attempt
            # too early. Recorded here, before the manifest is written,
            # so the terminal message is always the trail's last entry.
            feedback_history.append(
                StageFeedback(stage=failed_stage, attempt=attempt, messages=messages)
            )
        _write_manifest(
            project_dir,
            candidate_id=candidate_id,
            design=design,
            kernel_version=kernel_version,
            kernel_hashes=kernel_hashes,
            status="failed",
            attempts=attempt,
            ex5_sha256=None,
            failed_stage=failed_stage,
            repairs=repairs,
            feedback_history=tuple(feedback_history),
        )
        return GenerationResult(
            kind=GenerationOutcomeKind.GENERATION_FAILED,
            project_dir=project_dir,
            attempts=attempt,
            repairs=dict(repairs),
            ex5_path=None,
            failed_stage=failed_stage,
            feedback_history=tuple(feedback_history),
        )

    def _repair(stage: GenerationStage, messages: tuple[str, ...]) -> None:
        _finish_authority("FAILED")
        stage_feedback = StageFeedback(stage=stage, attempt=attempt, messages=messages)
        feedback_history.append(stage_feedback)
        nonlocal feedback
        # W4 (design.md ledger): `feedback` used to carry only the LAST
        # stage's own `StageFeedback`, contradicting `GenerateMq5Fn`'s
        # own documented `tuple[StageFeedback, ...]` contract -- a
        # generator repairing its third mistake in a row only ever saw
        # the MOST RECENT one, with no way to notice it was
        # re-introducing a defect an earlier attempt's feedback already
        # named. `feedback_history` is naturally bounded by `limits.
        # max_code_attempts` (the loop's own attempt cap), so threading
        # the WHOLE history here never grows unbounded.
        feedback = tuple(feedback_history)
        repairs[stage] += 1

    def _abort(exc: BaseException) -> None:
        # C2 (design.md ledger, cross-agent Judgment Day round 1):
        # `_fail()` is the only path that used to unlink a ghost `.ex5`
        # and write a terminal manifest -- reachable ONLY on repair-
        # budget exhaustion. Every OTHER exit bypassed it entirely: the
        # documented `CompileLaunchError` re-raise, a
        # `KernelIntegrityError` from re-verification, an infrastructure
        # exception from `smoke_fn`/`diagnostic_backtest_fn`, or an
        # adapter-raised `shutil.Error`/`GenerationConfigError`/
        # `FileExistsError` all left a CONSUMABLE `.ex5` sitting next to
        # a manifest still reading "scaffolded" -- indistinguishable
        # from a candidate that was never even attempted. This
        # quarantines the workspace before such an exception is allowed
        # to propagate: unlink any `.ex5` still sitting next to
        # `mq5_path`, and write `manifest.status="aborted"` recording
        # the escaping exception's own type and message. `"aborted"` is
        # a THIRD status, deliberately distinct from `"failed"` (a
        # candidate that was judged and rejected): an aborted run never
        # reached a verdict at all. The taxonomy itself is UNCHANGED --
        # an infrastructure fault still propagates and still consumes no
        # repair budget; what changes is that no exception may leave a
        # consumable workspace behind on its way out. C3: only if that
        # unlink can be proven safe -- see `_unlink_ex5_if_safe`'s own
        # docstring.
        #
        # #2 (round 3, cross-agent Judgment Day, parent-verification
        # follow-up): this quarantine is BEST-EFFORT and must NEVER alter
        # what propagates to the caller. `_write_manifest()` can itself
        # fail (disk full, permission, a locked manifest file) -- that
        # failure used to REPLACE `exc` as what the caller actually sees,
        # with the ORIGINAL exception surviving only as `__context__`.
        # `rtb.orchestrator.driver` dispatches on `CompileLaunchError` BY
        # TYPE, so a genuine infrastructure fault (`CompileLaunchError`)
        # masked behind an unrelated `PermissionError` from THIS cleanup
        # step would be misclassified entirely. The whole body below is
        # therefore wrapped so that ANY failure of the quarantine itself
        # is swallowed -- `exc` (already being unwound by the caller's own
        # `raise` right after this returns) is always what actually
        # propagates, quarantined or not.
        #
        # #9 (round 3): `repairs`/`feedback_history` are now threaded
        # through to `_write_manifest()` -- see that function's own
        # docstring for why the evidence block must not be gated on
        # `failed_stage` alone.
        try:
            _finish_authority("ABORTED")
            _unlink_ex5_if_safe(mq5_path.with_suffix(".ex5"))
            _write_manifest(
                project_dir,
                candidate_id=candidate_id,
                design=design,
                kernel_version=kernel_version,
                kernel_hashes=kernel_hashes,
                status="aborted",
                attempts=attempt,
                ex5_sha256=None,
                repairs=repairs,
                feedback_history=tuple(feedback_history),
                error_type=type(exc).__name__,
                error_message=str(exc),
            )
        except BaseException:
            return

    try:
        if deps.authority_repository is not None:
            if deps.authority_design_id is None or deps.authority_now_fn is None:
                raise GenerationConfigError("generation authority context is incomplete")
            prior = deps.authority_repository.latest(deps.authority_design_id)
            if prior is not None and prior.candidate_key == candidate_id:
                if prior.state == "SEEDED":
                    seed = deps.authority_repository.seed(prior.attempt_id)
                    source = seed.source_text
                    authority_attempt_id = prior.attempt_id
                    attempt = prior.ordinal
                    mq5_path.write_bytes(source.encode("utf-8"))
                    if deps.authority_repository.code_sha256(prior.attempt_id) is not None:
                        # JD-001: a seed that ALREADY holds a committed code
                        # authority is the crash window
                        # `_certified_success_resume()` resolves BEFORE the
                        # scaffold; reaching here would rebuild over certified
                        # bytes and re-read a purged `.ex5` as success.
                        raise GenerationConfigError(
                            "seeded generation attempt with committed code authority reached "
                            "the fresh-attempt loop; refusing to regenerate under existing "
                            "authority"
                        )
                elif prior.state == "SUCCEEDED":
                    # JD-001: this candidate's terminal success is resolved by
                    # `_certified_success_resume()` BEFORE the scaffold, so
                    # reaching here would be a fresh attempt under existing
                    # authority.
                    raise GenerationConfigError(
                        "terminal successful generation attempt reached the fresh-attempt "
                        "loop; refusing to regenerate under existing authority"
                    )

        while attempt < limits.max_code_attempts:
            # W5 (design.md ledger): re-read every iteration -- see the
            # seeding comment above this function's local variables for
            # the full rationale.
            kernel_hashes = _kernel_hashes(kernel_root_path)
            kernel_version = _read_kernel_version(kernel_root_path)

            if authority_attempt_id is None:
                source = deps.generate_mq5_fn(design, feedback)
                attempt += 1

            structural_messages = _structural_check(source, design)
            if structural_messages:
                _repair(GenerationStage.STRUCTURAL, structural_messages)
                continue

            authored_source = source
            # Source-only rejection must precede every compiler invocation.
            # This checks the exact authored bytes; instrumentation below is
            # authority bookkeeping, not an opportunity to compile source the
            # static policy has already rejected.
            static_report = run_static_checks(
                authored_source,
                design,
                require_dependency_declarations=deps.authority_repository is not None,
            )
            if not static_report.passed:
                fail_messages = tuple(
                    f"{finding.code.value} (line {finding.line}): {finding.message}"
                    for finding in static_report.findings
                    if finding.severity is StaticSeverity.FAIL
                )
                if repairs[GenerationStage.STATIC] >= limits.max_static_repairs:
                    return _fail(GenerationStage.STATIC, messages=fail_messages)
                _repair(GenerationStage.STATIC, fail_messages)
                continue

            if deps.authority_repository is not None and authority_attempt_id is None:
                if deps.authority_design_id is None or deps.authority_now_fn is None:
                    raise GenerationConfigError("generation authority context is incomplete")
                from rtb.tester.attestation import (
                    instrument_mql_lifecycle,
                    parse_mql_dependency_plan,
                )

                relative_plan = None
                if has_relative_declarations(authored_source):
                    relative_plan = parse_mql_dependency_plan(
                        authored_source, run_timeframe=design.market.timeframe
                    )
                generation_input = _generation_input_sha256(
                    design, candidate_id, deps.authority_design_id, kernel_hashes, kernel_version
                )
                authority = deps.authority_repository.allocate(
                    design_id=deps.authority_design_id,
                    candidate_key=candidate_id,
                    generation_input_sha256=generation_input,
                    recorded_at_utc=deps.authority_now_fn(),
                )
                authority_attempt_id = authority.attempt_id
                probes, manifest = relative_plan or parse_mql_dependency_plan(
                    authored_source, run_timeframe=design.market.timeframe
                )
                source = instrument_mql_lifecycle(
                    authored_source,
                    generation_input_sha256=generation_input,
                    inputs=observer_input_kinds(design, authored_source),
                    dependencies=probes,
                    **({"run_timeframe": design.market.timeframe} if relative_plan else {}),
                )
                deps.authority_repository.append_seed(
                    attempt_id=authority.attempt_id,
                    source_text=source,
                    plan_json=json.dumps(
                        {
                            "authored_source": authored_source,
                            "authored_source_sha256": hashlib.sha256(
                                authored_source.encode()
                            ).hexdigest(),
                            "dependencies": manifest,
                            "generation_input_sha256": generation_input,
                        },
                        sort_keys=True,
                        separators=(",", ":"),
                    ),
                    recorded_at_utc=deps.authority_now_fn(),
                )

            # C3 (cross-agent Judgment Day round 1, parent-verification
            # follow-up): checked BEFORE `mkdir()`/the write below -- a
            # junction planted at `<project_dir>/Experts` AFTER
            # `scaffold_project()` already ran (so scaffold's own C3
            # guard never saw it) would otherwise let `mkdir(exist_ok=
            # True)` silently accept the junction as "already exists" and
            # let the write below land through it. Fail-closed (RAISE,
            # unlike the delete-side `_unlink_ex5_if_safe` above): there
            # is no safe way to "skip" a write this loop's own progress
            # depends on.
            _check_no_symlink_ancestor(mq5_path, base=project_dir, error_type=ProjectLayoutError)
            mq5_path.parent.mkdir(parents=True, exist_ok=True)
            # D5/M3 (design.md ledger): `write_bytes()`, never
            # `write_text()` -- see `_write_manifest`'s own docstring for
            # the full rationale (universal-newline translation makes the
            # WRITTEN bytes differ from what `run_static_checks()` just
            # analysed and what MetaEditor actually compiles below, and
            # doubles `\r` in a source that already carries CRLF line
            # endings).
            mq5_path.write_bytes(source.encode("utf-8"))
            _verify_kernel_integrity(project_dir, kernel_root_path, kernel_hashes)

            try:
                ex5_path = deps.compile_fn(mq5_path)
            except CompileLaunchError:
                # Environment/infrastructure fault, never a candidate defect
                # (compile.py's own taxonomy) -- re-raised unchanged, no
                # budget consumed, never GENERATION_FAILED. Quarantined by
                # the `except Exception` wrapper below (C2) before it
                # escapes this function.
                raise
            except CompileError as exc:
                if repairs[GenerationStage.COMPILE] >= limits.max_compile_repairs:
                    return _fail(GenerationStage.COMPILE, messages=(str(exc),))
                _repair(GenerationStage.COMPILE, (str(exc),))
                continue

            smoke_report = deps.smoke_fn(ex5_path)
            if not smoke_report.passed:
                if repairs[GenerationStage.SMOKE] >= limits.max_smoke_repairs:
                    return _fail(GenerationStage.SMOKE, messages=smoke_report.messages)
                _repair(GenerationStage.SMOKE, smoke_report.messages)
                continue

            # SEMANTIC (Slice 3, design-slice3.md § "Loop wiring"): a
            # SEPARATE backtest run from `smoke_fn`'s own -- see design-
            # slice3.md's "Architecture Decisions" for why `SmokeReport`'s
            # existing contract stays untouched.
            raw_log = deps.diagnostic_backtest_fn(ex5_path)
            try:
                diagnostic_records = parse_diagnostic_log(
                    raw_log, expected_kernel_version=kernel_version
                )
                signal_evals = extract_signal_evals(diagnostic_records)
            except DiagnosticParseError as exc:
                # A parse failure is about content the CANDIDATE'S OWN
                # generated code emitted via Signal_Log -- a candidate
                # defect, never an infrastructure fault (see `rtb.flow.
                # errors.DiagnosticParseError`'s own docstring). Caught
                # INSIDE the loop, never propagated.
                if repairs[GenerationStage.SEMANTIC] >= limits.max_semantic_repairs:
                    return _fail(GenerationStage.SEMANTIC, messages=(str(exc),))
                _repair(GenerationStage.SEMANTIC, (str(exc),))
                continue

            evaluation = evaluate_semantics(design, signal_evals)
            # Forensics discipline (design-slice3.md § "Loop wiring"):
            # written on EVERY attempt that reaches parseable SEMANTIC
            # evidence (success or repair) -- a failed candidate's last
            # diagnostic log is never silently discarded. D5/M3:
            # `write_bytes()`, see above.
            (project_dir / "diagnostic_log.txt").write_bytes(raw_log.encode("utf-8"))

            # Audit finding F8 (Judgment Day round 2): `freeze_and_mint`
            # (`rtb.flow.verification`, audit finding G2.3) refuses to mint a
            # `SemanticOutcome.NOT_APPLICABLE` design -- zero structured
            # acceptance examples means zero behavioral evidence was ever
            # observed to support the design's claims. This gate used to
            # disagree: it let `NOT_APPLICABLE` proceed straight to
            # `GENERATED`, so a design could "succeed" generation and only
            # discover it was PERMANENTLY unmintable once `freeze_and_mint`
            # ran -- `acceptance_examples` is write-once after
            # `register_strategy_design` (migration 016), and
            # `write_project_file` only ever rewrites `.mq5` source, so there
            # was no repair path at all; the only recovery was abandoning the
            # `design_id`. `NOT_APPLICABLE` now feeds repair feedback exactly
            # like `REFUTED`/`INCONCLUSIVE`, so the two gates agree, and the
            # loop fails with an ACTIONABLE message (what to change) instead
            # of reporting false success. Regenerating `.mq5` source can
            # never turn `NOT_APPLICABLE` into anything else -- the outcome
            # is entirely a function of `design.acceptance_examples`, which
            # is invariant across attempts -- so this always exhausts
            # `limits.max_semantic_repairs` deterministically; it is still
            # routed through the SAME per-stage repair/exhaustion machinery
            # as every other SEMANTIC verdict rather than special-cased, so
            # the feedback trail (`feedback_history`, the failed manifest)
            # stays uniform. `verify_semantic`, the advisory tool, is
            # UNCHANGED and keeps reporting `NOT_APPLICABLE` honestly on its
            # own.
            unobserved_exits = unobserved_declared_exit_ids(evaluation)
            if unobserved_exits:
                semantic_messages = (
                    "declared expected_exit claim(s) were not observed: "
                    + ", ".join(unobserved_exits),
                )
                if repairs[GenerationStage.SEMANTIC] >= limits.max_semantic_repairs:
                    return _fail(GenerationStage.SEMANTIC, messages=semantic_messages)
                _repair(GenerationStage.SEMANTIC, semantic_messages)
                continue

            if evaluation.outcome in (
                SemanticOutcome.REFUTED,
                SemanticOutcome.INCONCLUSIVE,
                SemanticOutcome.NOT_APPLICABLE,
            ):
                if evaluation.outcome is SemanticOutcome.NOT_APPLICABLE:
                    semantic_messages = (
                        "minting requires at least one machine-checkable acceptance example "
                        "(AcceptanceExample.conditions + expected_long_signal/"
                        "expected_short_signal) that is actually OBSERVED to verify the design's "
                        "behavior; every declared acceptance_example on this design is prose-only, "
                        "so nothing was ever behaviorally checked against the diagnostic-mode "
                        "backtest's evidence -- register a NEW design_id with at least one "
                        "structured acceptance example (F8: this loop gate now agrees with "
                        "freeze_and_mint's mint gate, which also refuses NOT_APPLICABLE)",
                    )
                else:
                    semantic_messages = evaluation.structural_violations + tuple(
                        f"{example_id}: {verdict.value}"
                        for example_id, verdict in evaluation.example_verdicts.items()
                    )
                if repairs[GenerationStage.SEMANTIC] >= limits.max_semantic_repairs:
                    return _fail(GenerationStage.SEMANTIC, messages=semantic_messages)
                _repair(GenerationStage.SEMANTIC, semantic_messages)
                continue

            # Fix round 1, Judgment Day FIX 2: F2 (`rtb.flow.verification.
            # freeze_and_mint`'s evidence floor, `reaches_the_evidence_floor`
            # above) added a mint-gate rejection with NO counterpart HERE,
            # reintroducing the exact gate-disagreement class audit finding
            # F8 (comment above) already closed for `NOT_APPLICABLE`: this
            # loop reported success (`GENERATED`, outcome `VERIFIED`) for a
            # design whose only `VERIFIED` example rests on a SINGLE
            # matching bar, which `freeze_and_mint` then refused to mint --
            # `acceptance_examples` is write-once after registration and
            # `write_project_file` only ever rewrites `.mq5` source, so
            # there was no recovery path except abandoning the `design_id`.
            #
            # This is DIFFERENT from `NOT_APPLICABLE` above: `NOT_APPLICABLE`
            # is invariant across attempts (a pure function of `design.
            # acceptance_examples`, which is write-once), so F8 routes it to
            # deterministic exhaustion. A singleton match count is
            # REPAIRABLE -- regenerating `.mq5` source can change how many
            # bars the signal fires on -- so it is routed through the
            # ORDINARY repair/feedback path, exactly like `REFUTED`/
            # `INCONCLUSIVE` above, never special-cased outside the existing
            # per-stage repair/exhaustion machinery.
            #
            # Reuses `reaches_the_evidence_floor`/`verified_example_match_
            # counts`/`MINIMUM_VERIFIED_MATCHING_BARS` from `rtb.flow.
            # semantics` -- the SAME predicate `freeze_and_mint` calls --
            # rather than a second, independently-maintained copy of the
            # rule (the drift class this codebase already guards against).
            # `rtb.flow.verification` imports FROM this module
            # (`GenerationResult`, `GenerationOutcomeKind`), so importing the
            # predicate back from `verification.py` here would be circular;
            # `semantics.py` is the shared module both already import, which
            # is why the predicate now lives there instead of in
            # `verification.py` alone.
            if evaluation.outcome is SemanticOutcome.VERIFIED and not reaches_the_evidence_floor(
                evaluation
            ):
                semantic_messages = (
                    "the only VERIFIED acceptance example(s) on this attempt rest on fewer "
                    f"than {MINIMUM_VERIFIED_MATCHING_BARS} distinct matching bars -- "
                    "freeze_and_mint's evidence floor (change `rtb-flow-earned-ceiling-and-"
                    'evidence-floor`, design.md § "Decision 2 (F2)") refuses to mint on a '
                    "single matching bar, since it cannot distinguish the declared rule firing "
                    "from a coincidence on that one bar; per-example distinct-matched-bar "
                    f"counts: {verified_example_match_counts(evaluation)} (required: "
                    f"{MINIMUM_VERIFIED_MATCHING_BARS} or more) -- this loop gate now agrees "
                    "with freeze_and_mint's mint gate (fix round 1, Judgment Day FIX 2)",
                )
                if repairs[GenerationStage.SEMANTIC] >= limits.max_semantic_repairs:
                    return _fail(GenerationStage.SEMANTIC, messages=semantic_messages)
                _repair(GenerationStage.SEMANTIC, semantic_messages)
                continue

            # evaluation.outcome is VERIFIED and clears the evidence floor
            # -- proceed to SUCCESS.
            # `static_report` (already computed above, this same attempt) is
            # threaded forward -- no `run_static_checks()` re-run.
            # M2b (design.md ledger): re-verify the kernel-hash pins ONE
            # MORE TIME, right before writing the GENERATED manifest --
            # the only prior check this attempt ran was BEFORE
            # `deps.compile_fn()` above; a compile step (or anything else
            # touching this same workspace) that mutated
            # `Include/RTB/*.mqh` between then and now would otherwise let
            # a `GENERATED` manifest freeze a kernel hash matching no file
            # actually left in the workspace.
            _verify_kernel_integrity(project_dir, kernel_root_path, kernel_hashes)

            entries = build_traceability_entries(
                design, static_report=static_report, semantic_evaluation=evaluation
            )
            write_traceability(project_dir, entries)

            ex5_sha256 = hashlib.sha256(Path(ex5_path).read_bytes()).hexdigest()
            if deps.authority_repository is not None:
                assert authority_attempt_id is not None and deps.authority_now_fn is not None
                seed = deps.authority_repository.seed(authority_attempt_id)
                deps.authority_repository.append_code_authority(
                    attempt_id=authority_attempt_id,
                    seed_sha256=seed.seed_sha256,
                    ex5_sha256=ex5_sha256,
                    recorded_at_utc=deps.authority_now_fn(),
                )
                deps.authority_repository.finish_success(
                    attempt_id=authority_attempt_id,
                    ex5_path=ex5_path,
                    recorded_at_utc=deps.authority_now_fn(),
                )
                deps.authority_repository.select_success(
                    candidate_key=candidate_id,
                    attempt_id=authority_attempt_id,
                    recorded_at_utc=deps.authority_now_fn(),
                )
                authority_attempt_id = None
            _write_manifest(
                project_dir,
                candidate_id=candidate_id,
                design=design,
                kernel_version=kernel_version,
                kernel_hashes=kernel_hashes,
                status="generated",
                attempts=attempt,
                ex5_sha256=ex5_sha256,
            )
            return GenerationResult(
                kind=GenerationOutcomeKind.GENERATED,
                project_dir=project_dir,
                attempts=attempt,
                repairs=dict(repairs),
                ex5_path=Path(ex5_path),
                failed_stage=None,
                feedback_history=tuple(feedback_history),
            )

        # `max_code_attempts` itself exhausted (task 8 remediation): the
        # ACTUAL last-failed stage is whatever `feedback_history[-1].stage`
        # says, NOT necessarily STRUCTURAL -- a candidate can keep failing
        # at COMPILE/STATIC/SMOKE without ever tripping THAT stage's own
        # per-stage repair cap if the global attempt budget runs out first.
        # Reaching this line guarantees at least one `_repair()` call
        # happened (an immediate first-attempt success returns GENERATED
        # above instead), so `feedback_history` is never empty here. No
        # `messages=` here -- the terminal repair that actually ran
        # already recorded its own feedback via `_repair()` above.
        return _fail(feedback_history[-1].stage)
    except BaseException as exc:
        # C2 (design.md ledger): quarantine before ANY non-success exit
        # propagates. See `_abort()`'s own docstring for the full
        # rationale and the exact exception shapes this closes.
        #
        # #1 (round 3, cross-agent Judgment Day, parent-verification
        # follow-up): `except Exception` -- not `BaseException` -- let a
        # `KeyboardInterrupt` (Ctrl+C during a real multi-minute
        # backtest, the most likely way a real run genuinely ends early)
        # bypass `_abort()` entirely, leaving the exact ghost `.ex5` +
        # `manifest.status="scaffolded"` shape C2 exists to close.
        # `BaseException` here is safe specifically because `_abort()`
        # itself (fix #2, above) can never raise in place of `exc` --
        # this handler always re-raises the SAME exception it caught,
        # `KeyboardInterrupt`/`SystemExit` included, unchanged.
        _abort(exc)
        raise


def run_generation_loop(
    design: StrategyDesign,
    candidate_id: str,
    deps: GenerationDeps,
    limits: GenerationLimits,
    *,
    workspace_root: str | Path,
    kernel_root: str | Path,
    workspace_id: str | None = None,
) -> GenerationResult:
    """Drive generation while exclusively owning its complete workspace."""

    workspace_segment = candidate_id if workspace_id is None else workspace_id
    with _claim_workspace(workspace_root, workspace_segment, candidate_id):
        return _run_generation_loop_owned(
            design,
            candidate_id,
            deps,
            limits,
            workspace_root=workspace_root,
            kernel_root=kernel_root,
            workspace_id=workspace_id,
        )


def observer_input_kinds(design: StrategyDesign, source: str) -> dict[str, str]:
    """The MQL input kinds the instrumented observer reports at runtime.

    The design's own parameters plus, when `source` passes the static checks,
    every kernel-reserved input: the static contract then guarantees each is
    declared unconditionally with its contract type (a duplicate is left to the
    MQL compiler, which refuses it). A linked
    library-reuse dispatch configures those kernel inputs (including the
    target-owned magic), so the observer must report them for that dispatch to
    be attested; an authored dispatch simply observes their compiled defaults.
    A source that fails the static checks gets no kernel entries, so
    instrumentation never introduces a reference the source may not soundly
    declare: the blocking static check still returns its structured rejection,
    and any dispatch authority naming an unobserved input is refused.
    """
    return _observer_input_kinds(design, static_passed=run_static_checks(source, design).passed)


def _observer_input_kinds(design: StrategyDesign, *, static_passed: bool) -> dict[str, str]:
    """Build observer kinds after the caller has applied its own static lane."""
    from rtb.tester.attestation import KERNEL_INPUT_TYPES

    kinds = {
        parameter.name: {"integer": "int", "float": "double"}.get(
            parameter.type.value, parameter.type.value
        )
        for parameter in design.parameters
    }
    if not static_passed:
        return kinds
    return {**kinds, **KERNEL_INPUT_TYPES}
