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
from rtb.tracking.store import DEFAULT_TRACKING_ROOT, configure_tracking, tracking_uri

__all__ = ["DEFAULT_TRACKING_ROOT", "configure_tracking", "log_candidate_run", "tracking_uri"]
