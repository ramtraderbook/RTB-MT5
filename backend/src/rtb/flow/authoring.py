"""Pure workspace-authoring domain for `rtb.flow` (change
`rtb-flow-generation-front`, Slice 4b-i-a, design-slice4b-i.md §§ "The
four authoring tools" / "The context-injection seam").

`AuthoringWorkspace` bundles the three things register/list/read/write
need -- a `sqlite3.Connection`, a `workspace_root`, and a `kernel_root`
-- with NO `mcp` import, NO wall clock, and NO randomness: every
function below takes `created_at_utc`/other timestamps as an explicit
caller-supplied argument (the wall clock is introduced only at the
`rtb.mcp.authoring` composition root, design-slice4b-i.md § "The
context-injection seam").

`register_strategy_design()` composes THREE already-hardened building
blocks in a strict, atomicity-preserving order -- validate (pure) ->
`scaffold_project()` (idempotent filesystem write) ->
`StrategyDesignRepository.draft()` (the write-once DB commit point) --
see this module's own function docstring for why that order is the one
that can never leave an orphaned authoritative row.

`list_project_files()`/`read_project_file()`/`write_project_file()` all
resolve a design's own workspace directory
(`workspace_root/<design_id>/`) via the SAME two-layer discipline
`rtb.flow.generation.scaffold_project()` and `rtb.flow.adapters.
_safe_rmtree()` already established: a cheap shape check first (a safe-
slug `design_id`, and for `write` a shape-rejected `relpath`), then a
`os.path.realpath()` + `Path.is_relative_to()` containment check that
also defeats a symlink component resolving outside the trusted root.
`write_project_file()` additionally confines every write to the
design's own `Experts/` subtree and asserts (belt-and-braces) that no
write can ever land under `Include/` -- the audited, sha256-pinned
kernel copy `scaffold_project()` wrote is structurally unreachable by a
`write_project_file()` call (design-slice4b-i.md § "Threat Matrix").

`content` passed to `write_project_file()` is a caller-supplied runtime
argument -- entry/exit logic text a human/LLM authoring session drafts
for the candidate's own `Experts/*.mq5`. Nothing in this module ever
issues an MT5 trade-mutation call itself; the whole-tree structural
source scan (`backend/tests/test_permissions.py::TestNoTradeCapabilityExists`)
covers this file like every other file under `backend/src/rtb`."""

from __future__ import annotations

import os
import re
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

from rtb.flow.errors import (
    DesignRegistrationError,
    ProjectFileNotFoundError,
    WorkspacePathError,
)
from rtb.flow.fingerprint import strategy_fingerprint
from rtb.flow.generation import scaffold_project
from rtb.flow.models import StrategyDesign
from rtb.flow.validator import validate_strategy_design_for_registration
from rtb.flow.workspace_paths import _is_symlink_or_junction, reject_symlinked_design_root
from rtb.storage.db import transaction
from rtb.storage.strategy_designs import PriorAttemptRecord, StrategyDesignRepository

__all__ = [
    "AuthoringWorkspace",
    "check_prior_attempts",
    "list_project_files",
    "read_project_file",
    "register_strategy_design",
    "write_project_file",
]

# A safe path segment -- IDENTICAL shape to `rtb.flow.generation.
# _CANDIDATE_ID_PATTERN` / `StrategyDesign.strategy_id`'s own slug
# discipline (lowercase alnum/`_`/`-`, 3-64 chars, starting with an
# alnum). Duplicated here rather than imported, mirroring `generation.
# py`'s own established convention of a small, stable, per-module local
# pattern rather than a shared constant module.
_DESIGN_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{2,63}$")


@dataclass(frozen=True, slots=True)
class AuthoringWorkspace:
    """The pure-layer authoring context: a DB connection + the two
    filesystem roots every authoring function needs. No `mcp` import, no
    clock, no randomness (design-slice4b-i.md § "The context-injection
    seam")."""

    conn: sqlite3.Connection
    workspace_root: Path
    kernel_root: Path


# The ONLY file extension `write_project_file()` may author -- see its
# own step 8b for why a generated project is exactly one file.
_WRITABLE_SUFFIX = ".mq5"


def _validate_relpath_shape(relpath: str) -> None:
    """Cheap shape layer (design-slice4b-i.md § write-sandbox step 4):
    reject an absolute POSIX path, a drive-qualified or absolute Windows
    path, any `relpath` whose path segments contain a literal `..`, or
    any `relpath` containing a `:` character -- BEFORE any path is
    resolved or touches the filesystem. The `:` rejection closes an
    NTFS Alternate-Data-Stream vector (e.g. `file.mq5:hidden:$DATA`): on
    Windows, such a `relpath` would otherwise shape-pass and write a
    hidden ADS that `list_project_files`/`read_project_file` cannot
    enumerate."""
    if ":" in relpath:
        raise WorkspacePathError(
            f"relpath {relpath!r} must not contain ':' (NTFS alternate-data-stream risk)"
        )
    posix_path = PurePosixPath(relpath)
    windows_path = PureWindowsPath(relpath)
    if posix_path.is_absolute() or windows_path.is_absolute() or windows_path.drive:
        raise WorkspacePathError(f"relpath {relpath!r} must not be absolute or drive-qualified")
    if ".." in posix_path.parts or ".." in windows_path.parts:
        raise WorkspacePathError(f"relpath {relpath!r} must not contain '..' path segments")


def _check_design_id_slug_and_containment(
    workspace: AuthoringWorkspace, design_id: str
) -> tuple[Path, Path]:
    """Shared slug + realpath-containment check for `design_root` under
    `workspace_root` -- used by every one of the four authoring
    functions. Returns `(design_root, resolved_design_root)`; raises
    `WorkspacePathError` on an unsafe `design_id` or a `design_root` that
    would resolve outside `workspace_root`. Does NOT check whether
    `design_root` exists -- callers decide the missing-workspace error
    type (`ProjectFileNotFoundError` for read/list,
    `WorkspacePathError` for write; design-slice4b-i.md §§ "list/read" /
    "write")."""
    if not _DESIGN_ID_PATTERN.fullmatch(design_id):
        raise WorkspacePathError(
            f"design_id {design_id!r} is not a safe path segment -- must match "
            f"{_DESIGN_ID_PATTERN.pattern!r}"
        )
    workspace_root = Path(workspace.workspace_root)
    design_root = reject_symlinked_design_root(
        workspace_root, design_id, error_type=WorkspacePathError
    )
    resolved_workspace_root = Path(os.path.realpath(str(workspace_root)))
    resolved_design_root = Path(os.path.realpath(str(design_root)))
    if not resolved_design_root.is_relative_to(resolved_workspace_root):
        raise WorkspacePathError(
            f"design workspace {resolved_design_root} would resolve outside workspace_root "
            f"{resolved_workspace_root}; refusing"
        )
    return design_root, resolved_design_root


def _resolve_design_root_for_read(
    workspace: AuthoringWorkspace, design_id: str
) -> tuple[Path, Path]:
    design_root, resolved_design_root = _check_design_id_slug_and_containment(workspace, design_id)
    if not resolved_design_root.is_dir():
        raise ProjectFileNotFoundError(
            f"no scaffolded workspace directory found for design_id {design_id!r} under "
            f"{resolved_design_root} -- register_strategy_design must run first"
        )
    return design_root, resolved_design_root


def _resolve_design_root_for_write(
    workspace: AuthoringWorkspace, design_id: str
) -> tuple[Path, Path]:
    design_root, resolved_design_root = _check_design_id_slug_and_containment(workspace, design_id)
    if not resolved_design_root.is_dir():
        raise WorkspacePathError(
            f"no scaffolded workspace directory found for design_id {design_id!r} under "
            f"{resolved_design_root} -- register_strategy_design must run first"
        )
    return design_root, resolved_design_root


def _check_no_symlink_ancestor(target: Path, *, base: Path) -> None:
    """Write-sandbox step 6 (design-slice4b-i.md): refuse to write
    through any EXISTING directory component between `base` (the write
    base, `Experts/`) and `target`'s own parent -- INCLUDING `base`
    itself -- defense in depth over step 5's realpath-containment
    check, which already catches a symlink that currently resolves
    OUTSIDE `base`. This closes the complementary case: a symlink that
    (as of this check) resolves INSIDE `base` is still refused, since
    its target could be swapped out from under a later write (TOCTOU).

    R2-D (WARNING, design-round2.md § R2-D), two fixes in this one
    helper:

    1. `_is_symlink_or_junction()` (`rtb.flow.workspace_paths`) replaces
       a bare `os.path.islink()` at both call sites below -- a Windows
       junction is blind to `islink()` and needs no elevated privilege
       to create on this project's actual deployment platform.
    2. The ancestor-loop's link test used to run ONLY when `current.
       exists()` -- but `Path.exists()` FOLLOWS a symlink/junction, so a
       DANGLING one (its target does not currently exist) made `exists()`
       return `False` and short-circuited the link test entirely,
       silently passing through the EXACT TOCTOU case this loop exists
       to catch (a link that could be swapped to point somewhere
       dangerous later, after this check runs). The link test now runs
       UNCONDITIONALLY, first -- `_is_symlink_or_junction()` handles a
       nonexistent/dangling path safely (it returns `False` for a path
       that is neither, existent or not).

    Residual TOCTOU, explicitly OUT of this tool's threat model: a
    concurrent local-filesystem actor could still swap a path component
    between THIS inspection and the later write. This tool takes plain
    path strings, not open file descriptors, so a full O_NOFOLLOW
    atomic-write rewrite is deliberately not attempted here -- a local
    process able to race a filesystem component swap already has local
    write access to this machine and is not the threat this sandbox
    defends against (design-slice4b-i.md § "Threat Matrix")."""
    if _is_symlink_or_junction(base):
        raise WorkspacePathError(f"refusing to write under symlinked write base {base}")
    relative_parts = target.relative_to(base).parts[:-1]
    current = base
    for part in relative_parts:
        current = current / part
        if _is_symlink_or_junction(current):
            raise WorkspacePathError(f"refusing to write through symlink ancestor {current}")


def _prior_attempt_payload(record: PriorAttemptRecord) -> dict[str, object]:
    """Shared pure formatter for one `PriorAttemptRecord` -> the JSON-
    shaped advisory dict `register_strategy_design()`/
    `check_prior_attempts()` both return (design-slice5.md § 6.1)."""
    return {
        "design_id": record.design_id,
        "generation_outcome": record.generation_outcome,
        "failure_stage": record.failure_stage,
        "candidate_id": record.candidate_id,
        "candidate_state": record.candidate_state,
        "recorded_at": record.recorded_at,
    }


def register_strategy_design(
    workspace: AuthoringWorkspace,
    *,
    design: StrategyDesign | Mapping[str, object],
    design_id: str,
    campaign_id: int,
    created_at_utc: str,
) -> dict[str, object]:
    """Register a new design's authoring workspace: validate -> get-
    precheck -> scaffold (filesystem, idempotent) -> draft (DB, the
    write-once commit point) -- strictly in that order (design-
    slice4b-i.md § "Ordering + cleanup").

    Change `rtb-flow-generation-front`, Slice 5 (design-slice5.md § 6.1):
    right after `validate_strategy_design_for_registration()` (where
    `strategy_design` is known shape-and-policy-valid), this also
    computes the design's
    advisory STRUCTURAL fingerprint (`rtb.flow.fingerprint.
    strategy_fingerprint()`) and, BEFORE this design's own row is
    drafted, looks up any PRIOR `strategy_designs` rows sharing that
    fingerprint (`StrategyDesignRepository.prior_attempts_for()`) --
    querying before drafting means the just-registered design can never
    appear in its own `prior_attempts` (self-exclusion by ordering, not
    a post-filter). This is PURELY ADVISORY: a match never blocks, never
    raises, and never changes registration's own outcome -- it is
    surfaced as data in the returned `prior_attempts` list, which is
    `[]` when there is no prior match.

    1. Parse+shape-validate `design` into a `StrategyDesign` (pydantic;
       a shape error raises `pydantic.ValidationError` UNCHANGED -- the
       MCP adapter maps it to a structured failure, this function never
       catches it).
    2. `validate_strategy_design_for_registration()` -- Slice-1 semantic
       policy PLUS the admission-only rules (R2-B, CRITICAL, design-
       round2.md § R2-B: B1's tolerance ceiling, B3's risk envelope,
       B5's contradictory expectations) that must gate FIRST
       registration but never re-fire against an already-registered
       design read back from storage. Pure, no side effect yet. Raises
       a `DesignValidationError` subclass fail-closed.
    3. Verify `design_id` is a safe slug -- else `WorkspacePathError`.
    4. Get-precheck (fail-closed, MUST run before scaffold):
       `StrategyDesignRepository(conn).get(design_id)` -- if a row
       ALREADY exists, raise `DesignRegistrationError` immediately,
       before `scaffold_project()` ever runs. `scaffold_project()`
       clears any stale `Experts/<design_id>.mq5` on every call, so
       calling it unconditionally on a retry would destroy authored
       content `write_project_file()` wrote since the first
       registration. Authored content can only exist once a DRAFTED row
       exists (`write_project_file()` requires DRAFTED -- step 9 of its
       own docstring), so a pre-existing row here implies authored
       content may exist, and refusing BEFORE scaffold preserves it;
       conversely, scaffold only ever runs below when no row exists yet,
       so no authored content could exist to destroy.
    5. `scaffold_project()` -- idempotent, byte-deterministic. Raises
       `KernelIntegrityError`/`ProjectLayoutError` fail-closed; nothing
       is drafted if this step fails.
    6. `StrategyDesignRepository(conn).prior_attempts_for(fingerprint)` --
       read-only, BEFORE the draft insert below (Slice 5, self-exclusion
       by ordering).
    7. `StrategyDesignRepository(conn).draft(..., fingerprint=
       fingerprint)` -- the DRAFTED row, the durable identity claim. A
       duplicate `design_id` or an inactive campaign raises
       `sqlite3.IntegrityError` (the migration-015 insert-origin
       triggers), wrapped here as `DesignRegistrationError`. (The
       get-precheck in step 4 already catches the ordinary
       duplicate-retry case before scaffold runs; this remaining catch
       is for a genuine TOCTOU/race between the precheck and the draft
       insert.)

    Returns `{"design_id", "workspace_dir", "status": "DRAFTED",
    "prior_attempts": [...]}` -- `prior_attempts` is `[]` when no prior
    same-fingerprint design exists; registration proceeds regardless of
    its contents (advisory, never blocks).

    Rationale for this exact order (design-slice4b-i.md § "Ordering +
    cleanup"): the DB DRAFTED row is the authoritative, write-once
    identity; the workspace is regenerable forensic scratch. If scaffold
    succeeds but draft fails, no authoritative row exists -- a retry
    with the same `design_id` re-scaffolds byte-identically and
    re-drafts. Draft-succeeds-scaffold-fails is impossible in this
    order, since scaffold always runs first (relative to draft) -- and
    the step-4 get-precheck ensures scaffold itself never runs again
    once a row already exists, so a retry can never clobber authored
    workspace content."""
    strategy_design = StrategyDesign.model_validate(design)
    validate_strategy_design_for_registration(strategy_design)
    fingerprint = strategy_fingerprint(strategy_design)

    if not _DESIGN_ID_PATTERN.fullmatch(design_id):
        raise WorkspacePathError(
            f"design_id {design_id!r} is not a safe path segment -- must match "
            f"{_DESIGN_ID_PATTERN.pattern!r}"
        )

    reject_symlinked_design_root(workspace.workspace_root, design_id, error_type=WorkspacePathError)
    if StrategyDesignRepository(workspace.conn).get(design_id) is not None:
        raise DesignRegistrationError(
            f"design_id {design_id!r} is already registered -- refusing to re-scaffold "
            "(which would destroy any authored workspace content) before drafting"
        )

    project_dir = scaffold_project(
        strategy_design,
        candidate_id=design_id,
        workspace_root=workspace.workspace_root,
        kernel_root=workspace.kernel_root,
    )

    prior_attempts = StrategyDesignRepository(workspace.conn).prior_attempts_for(fingerprint)

    try:
        StrategyDesignRepository(workspace.conn).draft(
            campaign_id=campaign_id,
            design_id=design_id,
            design_json=strategy_design.model_dump_json(),
            created_at_utc=created_at_utc,
            fingerprint=fingerprint,
        )
    except sqlite3.IntegrityError as exc:
        known = (
            "strategy_designs are append-only: a row with this identity already exists",
            "strategy_designs insert requires the referenced campaign to be ACTIVE",
        )
        if str(exc) in known:
            raise DesignRegistrationError(
                f"could not draft design_id {design_id!r}: {exc}"
            ) from exc
        raise

    return {
        "design_id": design_id,
        "workspace_dir": str(project_dir),
        "status": "DRAFTED",
        "prior_attempts": [_prior_attempt_payload(record) for record in prior_attempts],
    }


def check_prior_attempts(
    workspace: AuthoringWorkspace, *, design: StrategyDesign | Mapping[str, object]
) -> dict[str, object]:
    """PURELY ADVISORY, read-only anti-repetition check (change
    `rtb-flow-generation-front`, Slice 5, design-slice5.md § 6.2): parse
    `design` into a `StrategyDesign` (SHAPE only -- `pydantic.
    model_validate`, deliberately NOT `validate_strategy_design()`'s
    semantic policy layer, so an operator can check a rough/early design
    BEFORE investing in making it policy-clean, which is exactly when
    anti-repetition is most valuable), compute its structural
    fingerprint, and look up any PRIOR `strategy_designs` rows sharing
    it.

    Never registers, never drafts, never writes to the filesystem or the
    database -- a pure read. Never raises on a match; a match is only
    ever data in the returned `prior_attempts` list. Clock-free: unlike
    `register_strategy_design()`, this writes nothing, so it takes no
    `created_at_utc`.

    Returns `{"fingerprint": "<64-char hex>", "prior_attempts": [...]}`."""
    strategy_design = StrategyDesign.model_validate(design)
    fingerprint = strategy_fingerprint(strategy_design)
    prior_attempts = StrategyDesignRepository(workspace.conn).prior_attempts_for(fingerprint)
    return {
        "fingerprint": fingerprint,
        "prior_attempts": [_prior_attempt_payload(record) for record in prior_attempts],
    }


def list_project_files(workspace: AuthoringWorkspace, *, design_id: str) -> dict[str, object]:
    """Walk the design's whole (confined) workspace and return every
    file's path relative to `design_root`, sorted for determinism.
    Whole-workspace, not narrowed to `Experts/` -- forensic inspection
    of kernel copies, `params.json`, manifests, and generated sources
    alike (design-slice4b-i.md § "Read/list scope", Open Question
    resolved: keep whole-workspace reads)."""
    design_root, _ = _resolve_design_root_for_read(workspace, design_id)
    files = sorted(
        path.relative_to(design_root).as_posix()
        for path in design_root.rglob("*")
        if path.is_file()
    )
    return {"files": files}


def read_project_file(
    workspace: AuthoringWorkspace, *, design_id: str, relpath: str
) -> dict[str, object]:
    """Read one file's UTF-8 text from the design's own (confined)
    workspace. Same shape-check + realpath-containment discipline as
    `write_project_file()`'s steps 4-5, but resolved under the WHOLE
    `design_root` rather than only `Experts/`."""
    design_root, resolved_design_root = _resolve_design_root_for_read(workspace, design_id)

    _validate_relpath_shape(relpath)

    target = design_root / relpath
    resolved_target = Path(os.path.realpath(str(target)))
    if not resolved_target.is_relative_to(resolved_design_root):
        raise WorkspacePathError(
            f"relpath {relpath!r} resolves to {resolved_target}, outside the design's own "
            f"workspace {resolved_design_root}; refusing"
        )
    if not target.is_file():
        raise ProjectFileNotFoundError(
            f"no file found at relpath {relpath!r} under design_id {design_id!r}'s workspace"
        )

    return {"relpath": relpath, "content": target.read_text(encoding="utf-8")}


def write_project_file(
    workspace: AuthoringWorkspace, *, design_id: str, relpath: str, content: str
) -> dict[str, object]:
    """Write `content` (runtime data -- caller-supplied entry/exit logic
    text, NEVER a source literal this module itself defines) to
    `design_root/Experts/<relpath>`, confined by the full write-sandbox
    algorithm (design-slice4b-i.md § "write_project_file -- the first
    write-capable MCP tool"), in this exact runtime order:

    1. `design_id` safe-slug check.
    2. `design_root` resolved + realpath-contained under
       `workspace_root`; must already exist (register must have
       scaffolded it) -- else `WorkspacePathError`.
    3. `write_base = design_root / "Experts"`, realpath'd.
    4. Reject an absolute/drive-qualified/`..`/`:`-containing `relpath`
       (cheap shape layer, `_validate_relpath_shape`).
    5. Resolve `target`; require it realpath-resolves under
       `write_base` -- this single check also catches any symlink
       component resolving outside.
    6. Reject if `target` itself, `write_base` itself, or any EXISTING
       ancestor between `write_base` and `target`, is a symlink.
    7. Kernel-integrity guard (belt-and-braces): assert `target` is not
       under `design_root/Include` -- structurally unreachable already
       given step 5, but made explicit.
    8. Reject a `relpath` that resolves to `write_base` itself (an
       empty or `.` `relpath`) or to any EXISTING directory -- else
       `target.write_text/write_bytes(...)` would raise an unhandled
       `IsADirectoryError` (an `OSError`, not a `FlowError`) instead of
       a typed, boundary-safe error.
    9. Lifecycle coupling (fail-closed), checked BEFORE the actual
       write: the design's `strategy_designs` row must exist and be
       `DRAFTED` -- else `DesignRegistrationError`. A finalized
       (`GENERATED`/`GENERATION_FAILED`) or never-registered design can
       never have its workspace mutated.
    10. `mkdir(parents=True, exist_ok=True)` + `write_bytes(...)`, no
        clock.

    Returns `{"relpath", "bytes_written"}`."""
    design_root, _ = _resolve_design_root_for_write(workspace, design_id)

    write_base = design_root / "Experts"
    resolved_write_base = Path(os.path.realpath(str(write_base)))

    _validate_relpath_shape(relpath)

    target = write_base / relpath
    resolved_target = Path(os.path.realpath(str(target)))
    if not resolved_target.is_relative_to(resolved_write_base):
        raise WorkspacePathError(
            f"relpath {relpath!r} resolves to {resolved_target}, outside the design's own "
            f"write base {resolved_write_base}; refusing"
        )

    if _is_symlink_or_junction(target):
        raise WorkspacePathError(f"refusing to write through symlink target {target}")
    _check_no_symlink_ancestor(target, base=write_base)

    # Kernel-integrity guard (belt-and-braces, step 7): structurally
    # unreachable already since write_base is Experts/ (a sibling of
    # Include/, never an ancestor of it) and step 5 already contained
    # resolved_target under resolved_write_base -- this assertion makes
    # that intent unmissable rather than merely implicit.
    resolved_include_dir = Path(os.path.realpath(str(design_root / "Include")))
    if resolved_target.is_relative_to(resolved_include_dir):
        raise WorkspacePathError(
            f"refusing to write {resolved_target} -- resolves under the audited kernel "
            f"directory {resolved_include_dir}"
        )

    # Step 8: a `relpath` of "" or "." resolves `target` to `write_base`
    # itself (an EXISTING directory); any other `relpath` that resolves
    # to an existing directory is equally not a writable file target.
    # `read_project_file()` already guards the read-side equivalent with
    # `target.is_file()` -- this is the write-side counterpart. Without
    # this guard, `target.write_bytes(...)` below would raise an
    # unhandled `IsADirectoryError` (an `OSError`, NOT a `FlowError`),
    # letting a raw exception cross the MCP tool boundary.
    if resolved_target == resolved_write_base or target.is_dir():
        raise WorkspacePathError(
            f"relpath {relpath!r} resolves to a directory ({resolved_target}); "
            "write_project_file requires a file target"
        )

    # Step 8b: extension allowlist. The static validator
    # (`rtb.flow.staticcheck.run_static_checks`) analyses exactly ONE
    # `.mq5` text, so any OTHER source file written here would reach the
    # compiler having passed through no check at all -- a `.mqh` helper
    # holding a trade-mutation call, or a file shadowing an audited
    # kernel header by name, were both reachable while this tool
    # accepted any extension. This also stops the compiled `.ex5`
    # (a sibling of the `.mq5` inside this very write base) from being
    # overwritten with bytes no compiler produced.
    if PurePosixPath(relpath).suffix != _WRITABLE_SUFFIX:
        raise WorkspacePathError(
            f"relpath {relpath!r} must name a {_WRITABLE_SUFFIX} file: generated projects are "
            "one single statically-analysed translation unit, so no other file may be authored"
        )

    content_bytes = content.encode("utf-8")
    with transaction(workspace.conn):
        # Re-read while owning the shared write lock: a concurrent finalizer
        # cannot change DRAFTED status between this validation and the write.
        record = StrategyDesignRepository(workspace.conn).get(design_id)
        if record is None or record.status != "DRAFTED":
            raise DesignRegistrationError(
                f"design_id {design_id!r} has no DRAFTED strategy_designs row -- writes are only "
                "allowed while a design is DRAFTED"
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content_bytes)

    return {"relpath": relpath, "bytes_written": len(content_bytes)}
