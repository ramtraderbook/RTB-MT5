"""MLflow tracking-store configuration (Phase 8c, change
`phase-8c-mlflow-tracking`).

Redirects MLflow's tracking URI to a local file store rooted at
`DEFAULT_TRACKING_ROOT` (`<repo>/backend/var/mlruns`, gitignored)
instead of MLflow's own default `./mlruns` relative to the process's
current working directory (design decision "Store redirect" --
programmatic and deterministic, no ambient `MLFLOW_TRACKING_URI` env
dependence, mirrors `rtb.tester.process.DEFAULT_JOBS_ROOT`'s own
relative-default-made-absolute precedent).

`configure_tracking()` is never called at import time -- importing this
module (or any of `rtb.tracking`) has zero filesystem side effects; the
tracking directory is only ever created by MLflow itself, lazily, the
first time a caller actually logs something."""

from __future__ import annotations

import os
from pathlib import Path

import mlflow

__all__ = ["DEFAULT_TRACKING_ROOT", "configure_tracking", "tracking_uri"]

_REPO_ROOT = Path(__file__).resolve().parents[4]
"""`store.py` lives at `<repo>/backend/src/rtb/tracking/store.py` --
four parents up from the file itself is always the repository root,
regardless of the process's current working directory."""

DEFAULT_TRACKING_ROOT = _REPO_ROOT / "backend" / "var" / "mlruns"
"""Repo-anchored (not cwd-relative) tracking root -- already absolute
because it is derived from `__file__`, so the effective store location
is the SAME regardless of which directory a caller happens to run from
(unlike a plain `Path("backend/var/mlruns").absolute()`, which resolves
against the caller's cwd and would silently write outside the
gitignored `backend/var/` tree if invoked from elsewhere)."""


def tracking_uri(root: str | Path = DEFAULT_TRACKING_ROOT) -> str:
    """The absolute `file://` URI for `root`. Pure -- no filesystem
    access, no directory creation; `Path.absolute()` only resolves
    against the current working directory, it does not require `root`
    to exist."""
    return Path(root).absolute().as_uri()


def configure_tracking(root: str | Path = DEFAULT_TRACKING_ROOT) -> None:
    """Point MLflow's tracking URI at `root` (absolute `file://` URI).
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
