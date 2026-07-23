"""MLflow tracking-store configuration (Phase 8c, change
`phase-8c-mlflow-tracking`).

Redirects MLflow's tracking URI to a local file store rooted at
`default_tracking_root()` (`<repo>/backend/var/mlruns`, gitignored)
instead of MLflow's own default `./mlruns` relative to the process's
current working directory (design decision "Store redirect" --
programmatic and deterministic, no ambient `MLFLOW_TRACKING_URI` env
dependence, mirrors `rtb.tester.process.DEFAULT_JOBS_ROOT`'s own
relative-default-made-absolute precedent).

`configure_tracking()` is never called at import time -- importing this
module (or any of `rtb.tracking`) has zero filesystem side effects; the
tracking directory is only ever created by MLflow itself, lazily, the
first time a caller actually logs something.

FIX-E2: `<repo>` is resolved by walking up from `__file__` until an
ancestor carries every `_REPO_MARKERS` entry, NOT by a hardcoded parent
count -- and the walk fails closed (`RuntimeError`) when no such
ancestor exists, instead of silently anchoring the store somewhere
outside the documented gitignored location. See `_resolve_repo_root()`.
Read-only probing: the marker walk calls `Path.exists()` and nothing
else, so the zero-side-effect import guarantee above still holds.

`phase-8-consolidated-audit R2`: that walk is LAZY -- it runs inside
`default_tracking_root()`, only when a caller actually relies on the
default, never at module level. FIX-E2 originally computed it while the
module was being imported, so on any layout with no repo root above the
module `import rtb.tracking` itself raised, which made the error's own
advertised remedy ("pass an explicit `root`/`tracking_root`")
impossible to follow -- no entry point could be imported to pass it to
-- and broke the caller class that was already correct (one that always
supplies its own root and never touches the default). Every entry point
below therefore takes `root=None` and resolves the default at CALL
time, not at definition time."""

from __future__ import annotations

import os
from pathlib import Path

import mlflow

__all__ = ["configure_tracking", "default_tracking_root", "tracking_uri"]

_REPO_MARKERS = ("pyproject.toml", "backend/src/rtb")
"""FIX-E2: the pair of paths that, together, identify THIS repository's
root unambiguously. `pyproject.toml` alone is not enough (any unrelated
Python project up the tree carries one); requiring the
`backend/src/rtb` package tree next to it makes a false positive
effectively impossible."""


def _resolve_repo_root(start: str | Path) -> Path:
    """FIX-E2: the nearest ancestor of `start` (inclusive) carrying every
    `_REPO_MARKERS` entry -- the repository root. Pure: `Path.exists()`
    probes only, nothing is created.

    Replaces the previous `Path(__file__).resolve().parents[4]`
    arithmetic, which was correct ONLY for the editable/source-tree
    layout this project pins (`pip install -e`). Under a NON-editable
    install, `parents[4]` of
    `<venv>/Lib/site-packages/rtb/tracking/store.py` is `<venv>` itself,
    so the tracking store would have been silently anchored at
    `<venv>/backend/var/mlruns` -- outside the documented, gitignored
    repo location, with no error at all. A marker walk has no hardcoded
    depth: it resolves correctly for the editable layout, ALSO resolves
    correctly for a non-editable install into a repo-internal venv
    (`<repo>/.venv/...`, whose ancestors still reach `<repo>`), and
    FAILS CLOSED -- loudly, for the caller that asked
    (`phase-8-consolidated-audit R2`: this walk is reached only from
    `default_tracking_root()`, never at import) -- on any layout where
    no repo root exists to anchor to, instead of quietly picking a wrong
    one.

    Raises `RuntimeError` when no ancestor carries the markers."""
    origin = Path(start)
    for candidate in (origin, *origin.parents):
        if all((candidate / marker).exists() for marker in _REPO_MARKERS):
            return candidate
    raise RuntimeError(
        f"rtb.tracking cannot anchor its default tracking store: no ancestor of "
        f"{str(origin)!r} carries every repository marker {_REPO_MARKERS!r}. This "
        f"module's default store location is repo-relative by design "
        f"(<repo>/backend/var/mlruns, gitignored); refusing to guess a root rather "
        f"than silently writing outside it. Install this project from its source "
        f"tree (`pip install -e .`), or pass an explicit `root`/`tracking_root` to "
        f"every rtb.tracking entry point."
    )


def default_tracking_root() -> Path:
    """The repo-anchored (not cwd-relative) default tracking root,
    `<repo>/backend/var/mlruns` -- already absolute because `<repo>` is
    derived from `__file__`, so the effective store location is the SAME
    regardless of which directory a caller happens to run from (unlike a
    plain `Path("backend/var/mlruns").absolute()`, which resolves against
    the caller's cwd and would silently write outside the gitignored
    `backend/var/` tree if invoked from elsewhere).

    `phase-8-consolidated-audit R2`: a FUNCTION, not the module-level
    `DEFAULT_TRACKING_ROOT` constant it replaces. The marker walk it
    performs fails closed, and doing that work at import time made the
    whole `rtb.tracking` package unimportable on a layout with no repo
    root above it -- including for callers that never use the default.
    Resolving here means only a caller that genuinely relies on the
    default can be refused, and the refusal is actionable: passing an
    explicit root is still possible because the package imports fine.

    Raises `RuntimeError` when no repo root can be anchored to."""
    return _resolve_repo_root(Path(__file__).resolve()) / "backend" / "var" / "mlruns"


def tracking_uri(root: str | Path | None = None) -> str:
    """The absolute `file://` URI for `root`, or for
    `default_tracking_root()` when `root` is omitted.

    Creates nothing and requires nothing to exist: `Path.absolute()` only
    resolves against the current working directory. When an explicit
    `root` is given the call is pure. When `root` is omitted it is NOT --
    `default_tracking_root()` probes the filesystem for the repo marker
    and raises `RuntimeError` on a layout it cannot anchor to. That
    asymmetry is deliberate (see `default_tracking_root()`); the
    docstring records it because the pre-`R2` version of this function
    was pure on every path.

    `phase-8-consolidated-audit R2`: `None` (resolved here) rather than
    `DEFAULT_TRACKING_ROOT` (resolved once, when this `def` executed) --
    a default that can fail closed must be computed per call, so the
    failure belongs to the caller who needed it and not to whoever
    imported the module first."""
    resolved = default_tracking_root() if root is None else root
    return Path(resolved).absolute().as_uri()


def configure_tracking(root: str | Path | None = None) -> None:
    """Point MLflow's tracking URI at `root` (absolute `file://` URI),
    defaulting to `default_tracking_root()` when omitted.
    Idempotent -- safe to call more than once with the same `root`.
    Never called automatically at import time.

    MLflow's own filesystem-backed `FileStore` is opt-in-only as of
    mlflow>=3 ("maintenance mode" -- it refuses to open unless
    `MLFLOW_ALLOW_FILE_STORE=true` is set): `configure_tracking()` is
    the single, self-contained entry point for the local file store this
    design requires (design decision "Store redirect" -- local file
    store, never sqlite), so it opts in here rather than requiring every
    caller/CI job to set that flag itself. `setdefault` never clobbers a
    value a caller already set explicitly."""
    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    mlflow.set_tracking_uri(tracking_uri(root))
