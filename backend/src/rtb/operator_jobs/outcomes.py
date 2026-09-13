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
    OOS_PASSED = "oos_passed"
    OOS_FAILED = "oos_failed"
    UNKNOWN = "unknown"


_OOS_QUERY_SCHEMA_ERRORS = frozenset(
    {
        "no such table: oos_results",
        "no such table: campaigns",
        "no such table: candidates",
        "no such column: b.operator_job_id",
        "no such column: b.campaign_id",
        "no such column: b.candidate_id",
        "no such column: b.oos_result_id",
        "no such column: o.id",
        "no such column: o.campaign_id",
        "no such column: o.candidate_id",
        "no such column: o.passed",
        "no such column: p.id",
        "no such column: p.campaign_id",
        "no such column: c.id",
        "no such column: c.candidate_id",
        "no such column: c.campaign_id",
    }
)


@dataclass(frozen=True, slots=True)
class EvaluationIdentity:
    """Database-local identity of one immutable OOS decision row."""

    kind: str
    id: int


@dataclass(frozen=True, slots=True)
class OperatorJobOutcome:
    """A bounded interpretation; raw job state and output remain authoritative."""

    execution: ExecutionOutcome
    research: ResearchOutcome
    stage: str | None
    reason: str
    evaluation_identity: EvaluationIdentity | None = None

    def to_dict(self) -> dict[str, object]:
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
    """Classify only an exact immutable OOS binding; never infer a strategy verdict."""
    del exit_code, stdout
    execution = _execution(state)
    if kind != "drive":
        return OperatorJobOutcome(execution, ResearchOutcome.UNKNOWN, None, "not_a_drive_job")
    if not isinstance(campaign_id, str) or not isinstance(candidate_id, str):
        return OperatorJobOutcome(execution, ResearchOutcome.UNKNOWN, None, "missing_job_subject")
    try:
        rows = conn.execute(
            "SELECT b.campaign_id,b.candidate_id,b.oos_result_id,o.id,o.campaign_id,"
            "o.candidate_id,o.passed,p.campaign_id,c.candidate_id,c.campaign_id "
            "FROM operator_job_oos_bindings b "
            "LEFT JOIN oos_results o ON o.id=b.oos_result_id "
            "LEFT JOIN campaigns p ON p.id=b.campaign_id "
            "LEFT JOIN candidates c ON c.id=b.candidate_id "
            "WHERE b.operator_job_id=?",
            (job_id,),
        ).fetchall()
    except sqlite3.OperationalError as error:
        message = str(error)
        if message == "no such table: operator_job_oos_bindings":
            reason = "oos_binding_unavailable_legacy_schema"
        elif message in _OOS_QUERY_SCHEMA_ERRORS:
            reason = "oos_binding_schema_unavailable"
        else:
            raise
        return OperatorJobOutcome(execution, ResearchOutcome.UNKNOWN, None, reason)
    if not rows:
        return OperatorJobOutcome(
            execution, ResearchOutcome.UNKNOWN, None, "no_supervised_oos_binding"
        )
    if len(rows) != 1:
        return OperatorJobOutcome(
            execution, ResearchOutcome.UNKNOWN, None, "conflicting_oos_bindings"
        )
    (
        binding_campaign, binding_candidate, binding_oos, oos_id, oos_campaign, oos_candidate,
        passed, public_campaign, public_candidate, candidate_campaign,
    ) = rows[0]
    if oos_id is None:
        return OperatorJobOutcome(execution, ResearchOutcome.UNKNOWN, None, "oos_result_missing")
    if (
        binding_campaign != oos_campaign or binding_candidate != oos_candidate
        or binding_oos != oos_id or public_campaign != campaign_id
        or public_candidate != candidate_id or candidate_campaign != binding_campaign
    ):
        return OperatorJobOutcome(
            execution, ResearchOutcome.UNKNOWN, None, "oos_binding_subject_mismatch"
        )
    if type(oos_id) is not int or oos_id <= 0 or type(passed) is not int or passed not in (0, 1):
        return OperatorJobOutcome(execution, ResearchOutcome.UNKNOWN, None, "oos_result_invalid")
    research = ResearchOutcome.OOS_PASSED if passed else ResearchOutcome.OOS_FAILED
    return OperatorJobOutcome(
        execution, research, "out_of_sample", "bound_oos_result",
        EvaluationIdentity(kind="oos_result", id=oos_id),
    )


__all__ = [
    "EvaluationIdentity", "ExecutionOutcome", "OperatorJobOutcome", "ResearchOutcome",
    "interpret_operator_job_outcome",
]
