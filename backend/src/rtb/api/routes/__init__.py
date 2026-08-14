"""Route modules for the current local operator API resource groups.

Most GET handlers are projection-only. ``GET /operator-jobs/{job_id}`` is the
documented exception: it may reconcile owned work to ``lost`` or append an
active-job diagnostic before returning the persisted job projection.
"""

from __future__ import annotations
