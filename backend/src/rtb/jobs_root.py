"""Shared authority for the default tester jobs location."""

from pathlib import Path

DEFAULT_JOBS_ROOT = Path("backend/var/tester_jobs")

__all__ = ["DEFAULT_JOBS_ROOT"]
