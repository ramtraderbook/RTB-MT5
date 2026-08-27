"""Durable completed-work reporting for a supervised operator job."""

from __future__ import annotations

import os
import sqlite3

from rtb.storage.operator_jobs import (
    OperatorJobProgress,
    OperatorJobProgressRepository,
    OperatorJobRepository,
)

JOB_ID_ENV = "RTB_OPERATOR_JOB_ID"
JOB_OWNER_ENV = "RTB_OPERATOR_JOB_OWNER"


class OperatorJobProgressRecorder:
    def __init__(self, conn: sqlite3.Connection, job_id: str) -> None:
        self._repository = OperatorJobProgressRepository(conn)
        self.job_id = job_id
        self._activity_id: str | None = None
        self._phase: str | None = None
        self._unit: str | None = None

    @classmethod
    def from_environment(
        cls, conn: sqlite3.Connection
    ) -> OperatorJobProgressRecorder | None:
        job_id = os.environ.get(JOB_ID_ENV)
        owner = os.environ.get(JOB_OWNER_ENV)
        if job_id is None and owner is None:
            return None
        if not job_id or not owner:
            raise RuntimeError("operator job progress binding is incomplete")
        job = OperatorJobRepository(conn).get(job_id)
        if job.state != "running" or job.owner_name != owner:
            raise RuntimeError("operator job progress binding is not authenticated")
        return cls(conn, job_id)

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


__all__ = ["JOB_ID_ENV", "JOB_OWNER_ENV", "OperatorJobProgressRecorder"]
