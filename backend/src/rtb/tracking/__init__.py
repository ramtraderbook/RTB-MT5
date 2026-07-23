"""`rtb.tracking` -- a non-invasive MLflow observer library logging
already-computed campaign evidence (`Strategy`/`Campaign`/`Candidate`
plus the four robustness-gate evidence records) for cross-run
comparison (Phase 8c, change `phase-8c-mlflow-tracking`).

Pure translation only: no engine/gate/robustness module is ever
imported, mutated, or otherwise touched by logging (see `translate.py`
and `logger.py` module docstrings). No live orchestrator wires this in
yet -- it ships as a library plus `backend/tests/test_tracking_demo.py`'s
demonstration driver, not pipeline auto-instrumentation."""

from __future__ import annotations

from rtb.tracking.logger import log_candidate_run
from rtb.tracking.store import configure_tracking, default_tracking_root, tracking_uri

# `phase-8-consolidated-audit R2`: `default_tracking_root` is a function,
# not the former `DEFAULT_TRACKING_ROOT` constant -- re-exporting a
# constant here would have resolved (and, on a rootless layout, failed)
# the repo-marker walk during THIS package's own import.
__all__ = ["configure_tracking", "default_tracking_root", "log_candidate_run", "tracking_uri"]
