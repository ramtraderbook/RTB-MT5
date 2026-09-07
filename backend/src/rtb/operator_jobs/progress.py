"""Durable completed-work reporting for a supervised operator job."""

from __future__ import annotations

import os
import sqlite3
from datetime import UTC, datetime

from rtb.storage.operator_jobs import (
    OperatorJobProgress,
    OperatorJobProgressRepository,
    OperatorJobRepository,
)

JOB_ID_ENV = "RTB_OPERATOR_JOB_ID"
JOB_OWNER_ENV = "RTB_OPERATOR_JOB_OWNER"

_PAUSE_PROGRESS_UNIT = "potentially-exposed closed-bar upper-bound"
_SCREENING_PAUSE_PROGRESS_UNIT = "M1 screening decision required before Model4 continuation"


def claim_attribution_from_environment() -> tuple[str | None, str | None]:
    """Return complete supervised-job attribution, or direct-CLI absence."""
    job_id = os.environ.get(JOB_ID_ENV)
    owner_name = os.environ.get(JOB_OWNER_ENV)
    if job_id is None and owner_name is None:
        return None, None
    if not job_id or not owner_name:
        raise RuntimeError("operator job claim attribution is incomplete")
    return job_id, owner_name


class OperatorJobProgressRecorder:
    def __init__(self, conn: sqlite3.Connection, job_id: str, owner_name: str) -> None:
        self._repository = OperatorJobProgressRepository(conn)
        self._jobs = OperatorJobRepository(conn)
        self.job_id = job_id
        self._owner_name = owner_name
        self._activity_id: str | None = None
        self._phase: str | None = None
        self._unit: str | None = None

    @classmethod
    def from_environment(
        cls, conn: sqlite3.Connection
    ) -> OperatorJobProgressRecorder | None:
        job_id, owner = claim_attribution_from_environment()
        if job_id is None:
            return None
        job = OperatorJobRepository(conn).get(job_id)
        if job.state != "running" or job.owner_name != owner:
            raise RuntimeError("operator job progress binding is not authenticated")
        return cls(conn, job_id, owner)

    def remaining_deadline_seconds(self) -> float:
        """Authenticate the current supervised job and return its live budget."""
        job_id, owner = claim_attribution_from_environment()
        if job_id != self.job_id or owner != self._owner_name:
            raise RuntimeError("operator job deadline binding is not authenticated")
        try:
            job = self._jobs.get(self.job_id)
        except KeyError as error:
            raise RuntimeError("operator job deadline binding is not authenticated") from error
        if job.state != "running" or job.owner_name != owner or not job.deadline_at_utc:
            raise RuntimeError("operator job deadline binding is not authenticated")
        try:
            if not isinstance(job.deadline_at_utc, str) or not job.deadline_at_utc.endswith("Z"):
                raise ValueError
            deadline = datetime.fromisoformat(job.deadline_at_utc[:-1] + "+00:00")
        except ValueError as error:
            raise RuntimeError("operator job deadline is malformed") from error
        if deadline.tzinfo != UTC:
            raise RuntimeError("operator job deadline is malformed")
        remaining = (deadline.astimezone(UTC) - datetime.now(UTC)).total_seconds()
        if remaining <= 0:
            raise RuntimeError("operator job deadline has elapsed")
        return remaining

    def begin(
        self,
        *,
        activity_id: str,
        phase: str,
        unit: str,
        total_units: int | None,
    ) -> OperatorJobProgress:
        record = self._repository.append(
            self.job_id,
            activity_id=activity_id,
            phase=phase,
            completed_units=0,
            total_units=total_units,
            unit=unit,
        )
        self._activity_id = activity_id
        self._phase = phase
        self._unit = unit
        return record

    def record_operator_decision_required(self, incident_id: int) -> OperatorJobProgress:
        """Record an authenticated durable pause for a divergence decision."""
        if isinstance(incident_id, bool) or not isinstance(incident_id, int) or incident_id < 1:
            raise ValueError("divergence incident id must be a positive integer")
        return self.begin(
            activity_id=f"divergence-incident:{incident_id}",
            phase="COMPLETE",
            unit=_PAUSE_PROGRESS_UNIT,
            total_units=1,
        )

    def record_screening_decision_required(self) -> OperatorJobProgress:
        """Record an authenticated pause at the opt-in M1 screening checkpoint."""
        return self.begin(
            activity_id="screening-decision",
            phase="COMPLETE",
            unit=_SCREENING_PAUSE_PROGRESS_UNIT,
            total_units=1,
        )

    def advance(
        self, completed_units: int, *, total_units: int | None = None
    ) -> OperatorJobProgress:
        if self._activity_id is None or self._phase is None or self._unit is None:
            raise RuntimeError("operator job progress activity has not started")
        return self._repository.append(
            self.job_id,
            activity_id=self._activity_id,
            phase=self._phase,
            completed_units=completed_units,
            total_units=total_units,
            unit=self._unit,
        )


__all__ = [
    "JOB_ID_ENV", "JOB_OWNER_ENV", "OperatorJobProgressRecorder",
    "claim_attribution_from_environment",
]
