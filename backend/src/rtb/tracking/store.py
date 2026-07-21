"""MLflow tracking-store configuration (Phase 8c, change
`phase-8c-mlflow-tracking`).

Redirects MLflow's tracking URI to a local file store rooted at
`DEFAULT_TRACKING_ROOT` (`backend/var/mlruns`, gitignored) instead of
MLflow's own default `./mlruns` relative to the process's current
working directory (design decision "Store redirect" -- programmatic and
deterministic, no ambient `MLFLOW_TRACKING_URI` env dependence, mirrors
`rtb.tester.process.DEFAULT_JOBS_ROOT`'s own relative-default-made-
absolute precedent).

`configure_tracking()` is never called at import time -- importing this
module (or any of `rtb.tracking`) has zero filesystem side effects; the
tracking directory is only ever created by MLflow itself, lazily, the
first time a caller actually logs something."""

from __future__ import annotations

import os
from pathlib import Path

import mlflow

__all__ = ["DEFAULT_TRACKING_ROOT", "configure_tracking", "tracking_uri"]

DEFAULT_TRACKING_ROOT = Path("backend/var/mlruns")
"""Relative-by-default tracking root -- made absolute by `tracking_uri()`
before ever reaching MLflow, so the effective store location never
depends on which directory a caller happens to run from."""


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
