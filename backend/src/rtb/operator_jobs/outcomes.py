"""Read-only outcome projection limited to directly persisted operator-job facts."""

from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass
from enum import StrEnum


class ExecutionOutcome(StrEnum):
    ACTIVE = "active"
    COMPLETED = "completed"
    FAILED = "failed"
    LOST = "lost"
    UNKNOWN = "unknown"


class ResearchOutcome(StrEnum):
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class OperatorJobOutcome:
    """A bounded interpretation; raw job state and output remain authoritative."""

    execution: ExecutionOutcome
    research: ResearchOutcome
    stage: str | None
    reason: str

    def to_dict(self) -> dict[str, str | None]:
        return asdict(self)


def _execution(state: object) -> ExecutionOutcome:
    return {
        "queued": ExecutionOutcome.ACTIVE,
        "running": ExecutionOutcome.ACTIVE,
        "succeeded": ExecutionOutcome.COMPLETED,
        "refused": ExecutionOutcome.COMPLETED,
        "failed": ExecutionOutcome.FAILED,
        "lost": ExecutionOutcome.LOST,
    }.get(state, ExecutionOutcome.UNKNOWN)


def interpret_operator_job_outcome(
    conn: sqlite3.Connection, *, job_id: str, kind: object, state: object, exit_code: object,
    stdout: object, candidate_id: object, campaign_id: object,
) -> OperatorJobOutcome:
    """Project only persisted job facts; launcher claims have no authority here."""
    del conn, job_id, exit_code, stdout, candidate_id, campaign_id
    execution = _execution(state)
    if kind != "drive":
        return OperatorJobOutcome(execution, ResearchOutcome.UNKNOWN, None, "not_a_drive_job")
    return OperatorJobOutcome(
        execution, ResearchOutcome.UNKNOWN, None, "research_evidence_unavailable"
    )


__all__ = [
    "ExecutionOutcome", "OperatorJobOutcome", "ResearchOutcome", "interpret_operator_job_outcome",
]
