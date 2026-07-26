"""Shared lexical workspace-path guards."""

import os
from pathlib import Path

__all__ = [
    "_check_no_symlink_ancestor",
    "reject_reserved_windows_device_name",
    "reject_symlinked_design_root",
]


def _is_symlink_or_junction(path: str | Path) -> bool:
    """R2-D (WARNING, design-round2.md § R2-D): a Windows junction
    redirects a directory exactly like a symlink, but neither `Path.
    is_symlink()` nor `os.path.islink()` can see one -- both are BLIND
    to it (verified on this machine, Windows Server 2022 / CPython
    3.14: `is_symlink(junction) -> False`, `os.path.islink(junction) ->
    False`, while `os.path.isjunction(junction) -> True` and a read
    THROUGH the junction succeeds). A junction also requires NO elevated
    privilege to create on Windows -- this project's actual deployment
    platform -- unlike a symlink, which does.

    D2 (cross-agent Judgment Day round 1, tasks.md 3.3) closed the
    symlink door on every intermediate directory component between a
    trusted root and a leaf path; R2-D closes the junction-shaped hole
    that fix left open, via the SAME shared helper so every containment
    guard in this package (`rtb.flow.authoring`'s write-sandbox,
    `rtb.flow.verification`'s artifact-containment checks, and this
    module's own `reject_symlinked_design_root()`) closes it identically
    rather than three call sites each needing the fix separately.
    `getattr` guards a Python/platform combination where `os.path.
    isjunction` (added 3.12) does not exist; `posixpath.isjunction`
    already returns `False` unconditionally on non-Windows, so this is a
    no-op there, never a false positive."""
    text = str(path)
    if os.path.islink(text):
        return True
    isjunction = getattr(os.path, "isjunction", None)
    return bool(isjunction is not None and isjunction(text))


def reject_symlinked_design_root(
    workspace_root: str | Path, design_id: str, *, error_type: type[Exception]
) -> Path:
    """Reject only the lexical per-design entry; a linked parent is
    allowed. R2-D: also refuses a JUNCTION at this exact position, not
    only a symlink."""
    design_root = Path(workspace_root) / design_id
    if _is_symlink_or_junction(design_root):
        raise error_type(f"refusing symlinked per-design root {design_root}")
    return design_root


def _check_no_symlink_ancestor(target: Path, *, base: Path, error_type: type[Exception]) -> None:
    """D4 (design.md § "C3 reuses the existing shared helper, it does
    not grow a fourth copy", cross-agent Judgment Day round 1): the
    ONE shared ancestor-symlink/junction walk every containment guard
    in this package uses -- moved here from `rtb.flow.authoring` (its
    original home) so `rtb.flow.generation`/`rtb.flow.verification`
    call the SAME implementation instead of `authoring.py` growing a
    private copy every sibling module would otherwise need to
    duplicate.

    Refuses to write/read/scaffold through any EXISTING directory
    component between `base` and `target`'s own parent -- INCLUDING
    `base` itself -- defense in depth over a leaf-only realpath-
    containment check, which already catches a symlink that currently
    resolves OUTSIDE `base`. This closes the complementary case: a
    symlink that (as of this check) resolves INSIDE `base` is still
    refused, since its target could be swapped out from under a later
    read/write (TOCTOU).

    R2-D (WARNING, design-round2.md § R2-D), two fixes in this one
    helper:

    1. `_is_symlink_or_junction()` (this module) replaces a bare
       `os.path.islink()` at both call sites below -- a Windows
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
    between THIS inspection and the later write/read. This tool takes
    plain path strings, not open file descriptors, so a full O_NOFOLLOW
    atomic-write rewrite is deliberately not attempted here -- a local
    process able to race a filesystem component swap already has local
    write access to this machine and is not the threat this sandbox
    defends against (design-slice4b-i.md § "Threat Matrix").

    `error_type` is caller-supplied (mirrors `reject_symlinked_design_
    root()`'s own convention) rather than hardcoded, since this one
    shared implementation now serves callers with DIFFERENT typed-error
    taxonomies -- `rtb.flow.authoring`/`rtb.flow.verification` raise
    `WorkspacePathError`, `rtb.flow.generation` raises
    `ProjectLayoutError` (D4)."""
    if _is_symlink_or_junction(base):
        raise error_type(f"refusing to traverse symlinked base {base}")
    relative_parts = target.relative_to(base).parts[:-1]
    current = base
    for part in relative_parts:
        current = current / part
        if _is_symlink_or_junction(current):
            raise error_type(f"refusing to traverse symlink ancestor {current}")


# D6 (design.md § "the reserved-name guard lives with the other path
# guards"): Windows reserved device names satisfy both `rtb.flow.
# generation._CANDIDATE_ID_PATTERN` and `rtb.flow.authoring.
# _DESIGN_ID_PATTERN` (the identical lowercase-slug regex), and `mkdir()`
# crashes on one of these with a raw, untyped `NotADirectoryError`
# instead of the caller's own documented typed error. Case-insensitive
# in principle, but every candidate/design id this codebase accepts is
# already lowercase-only by pattern, so a lowercase set is sufficient.
_RESERVED_WINDOWS_DEVICE_NAMES = frozenset(
    {"con", "aux", "nul", "prn"}
    | {f"com{digit}" for digit in "123456789"}
    | {f"lpt{digit}" for digit in "123456789"}
)


def reject_reserved_windows_device_name(candidate_id: str, *, error_type: type[Exception]) -> None:
    """Refuse a Windows reserved device name BEFORE it ever reaches
    `mkdir()`/`Path.mkdir()`, which raises a raw, untyped
    `NotADirectoryError` for one of these instead of the caller's own
    documented, typed error (`ProjectLayoutError`/`WorkspacePathError`)."""
    if candidate_id.lower() in _RESERVED_WINDOWS_DEVICE_NAMES:
        raise error_type(
            f"{candidate_id!r} is a Windows reserved device name and cannot be used as a "
            "directory name segment; refusing before mkdir() ever raises an untyped "
            "NotADirectoryError"
        )
