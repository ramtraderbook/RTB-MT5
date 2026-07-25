"""Shared lexical workspace-path guards."""

from pathlib import Path


def reject_symlinked_design_root(
    workspace_root: str | Path, design_id: str, *, error_type: type[Exception]
) -> Path:
    """Reject only the lexical per-design entry; a linked parent is allowed."""
    design_root = Path(workspace_root) / design_id
    if design_root.is_symlink():
        raise error_type(f"refusing symlinked per-design root {design_root}")
    return design_root
