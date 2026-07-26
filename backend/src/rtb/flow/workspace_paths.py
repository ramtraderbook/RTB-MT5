"""Shared lexical workspace-path guards."""

import os
from pathlib import Path

__all__ = ["reject_symlinked_design_root"]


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
