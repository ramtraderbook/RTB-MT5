"""Read-only outcome projection limited to directly persisted operator-job facts."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from enum import StrEnum

from rtb.operator_jobs.native_outcome import classify_native_inconclusive


class ExecutionOutcome(StrEnum):
    ACTIVE = "active"
    COMPLETED = "completed"
    FAILED = "failed"
    LOST = "lost"
    UNKNOWN = "unknown"


class ResearchOutcome(StrEnum):
    OOS_PASSED = "oos_passed"
    OOS_FAILED = "oos_failed"
    OOS_POSITIVE_INCONCLUSIVE = "oos_positive_inconclusive"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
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
class JoinedOosEvidence:
    """One named row from the exact supervised OOS evidence join."""

    binding_campaign_id: object
    binding_candidate_id: object
    binding_oos_result_id: object
    oos_result_id: object
    oos_campaign_id: object
    oos_candidate_id: object
    passed: object
    public_campaign_id: object
    public_candidate_id: object
    candidate_campaign_id: object
    metrics_json: object = None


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


def interpret_joined_operator_job_outcome(
    *, kind: object, state: object, candidate_id: object, campaign_id: object,
    evidence_rows: Sequence[JoinedOosEvidence], schema_reason: str | None = None,
    exit_code: object = None, stdout: object = None,
) -> OperatorJobOutcome:
    """Classify named, already-joined evidence without issuing SQL."""
    execution = _execution(state)
    if kind != "drive":
        return OperatorJobOutcome(execution, ResearchOutcome.UNKNOWN, None, "not_a_drive_job")
    if not isinstance(campaign_id, str) or not isinstance(candidate_id, str):
        return OperatorJobOutcome(execution, ResearchOutcome.UNKNOWN, None, "missing_job_subject")
    native = classify_native_inconclusive(
        state=state, exit_code=exit_code, stdout=stdout,
        candidate_id=candidate_id, campaign_id=campaign_id,
    )
    if native is not None:
        return OperatorJobOutcome(
            execution, ResearchOutcome.INSUFFICIENT_EVIDENCE, "native_pipeline", native.detail
        )
    if schema_reason is not None:
        return OperatorJobOutcome(execution, ResearchOutcome.UNKNOWN, None, schema_reason)
    if not evidence_rows:
        return OperatorJobOutcome(
            execution, ResearchOutcome.UNKNOWN, None, "no_supervised_oos_binding"
        )
    if len(evidence_rows) != 1:
        return OperatorJobOutcome(
            execution, ResearchOutcome.UNKNOWN, None, "conflicting_oos_bindings"
        )
    evidence = evidence_rows[0]
    if evidence.oos_result_id is None:
        return OperatorJobOutcome(execution, ResearchOutcome.UNKNOWN, None, "oos_result_missing")
    if (
        evidence.binding_campaign_id != evidence.oos_campaign_id
        or evidence.binding_candidate_id != evidence.oos_candidate_id
        or evidence.binding_oos_result_id != evidence.oos_result_id
        or evidence.public_campaign_id != campaign_id
        or evidence.public_candidate_id != candidate_id
        or evidence.candidate_campaign_id != evidence.binding_campaign_id
    ):
        return OperatorJobOutcome(
            execution, ResearchOutcome.UNKNOWN, None, "oos_binding_subject_mismatch"
        )
    if (
        type(evidence.oos_result_id) is not int
        or evidence.oos_result_id <= 0
        or type(evidence.passed) is not int
        or evidence.passed not in (0, 1)
    ):
        return OperatorJobOutcome(execution, ResearchOutcome.UNKNOWN, None, "oos_result_invalid")
    research = ResearchOutcome.OOS_PASSED if evidence.passed else ResearchOutcome.OOS_FAILED
    if not evidence.passed and isinstance(evidence.metrics_json, str):
        try:
            metrics = json.loads(evidence.metrics_json)
        except (ValueError, TypeError):
            metrics = None
        promotion = metrics.get("oos_promotion") if isinstance(metrics, dict) else None
        if isinstance(promotion, dict) and promotion.get("verdict") == "POSITIVE_INCONCLUSIVE":
            research = ResearchOutcome.OOS_POSITIVE_INCONCLUSIVE
    return OperatorJobOutcome(
        execution, research, "out_of_sample", "bound_oos_result",
        EvaluationIdentity(kind="oos_result", id=evidence.oos_result_id),
    )


def interpret_operator_job_outcome(
    conn: sqlite3.Connection, *, job_id: str, kind: object, state: object, exit_code: object,
    stdout: object, candidate_id: object, campaign_id: object,
) -> OperatorJobOutcome:
    """Classify only an exact immutable OOS binding; never infer a strategy verdict."""
    if kind != "drive" or not isinstance(campaign_id, str) or not isinstance(candidate_id, str):
        return interpret_joined_operator_job_outcome(
            kind=kind, state=state, candidate_id=candidate_id, campaign_id=campaign_id,
            evidence_rows=(), exit_code=exit_code, stdout=stdout,
        )
    try:
        rows = conn.execute(
            "SELECT b.campaign_id,b.candidate_id,b.oos_result_id,o.id,o.campaign_id,"
            "o.candidate_id,o.passed,p.campaign_id,c.candidate_id,c.campaign_id,o.metrics_json "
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
        return interpret_joined_operator_job_outcome(
            kind=kind, state=state, candidate_id=candidate_id, campaign_id=campaign_id,
            evidence_rows=(), schema_reason=reason, exit_code=exit_code, stdout=stdout,
        )
    evidence_rows = tuple(
        JoinedOosEvidence(
            binding_campaign_id=row[0], binding_candidate_id=row[1], binding_oos_result_id=row[2],
            oos_result_id=row[3], oos_campaign_id=row[4], oos_candidate_id=row[5], passed=row[6],
            public_campaign_id=row[7], public_candidate_id=row[8], candidate_campaign_id=row[9],
            metrics_json=row[10],
        )
        for row in rows
    )
    return interpret_joined_operator_job_outcome(
        kind=kind, state=state, candidate_id=candidate_id, campaign_id=campaign_id,
        evidence_rows=evidence_rows, exit_code=exit_code, stdout=stdout,
    )


__all__ = [
    "EvaluationIdentity", "ExecutionOutcome", "JoinedOosEvidence", "OperatorJobOutcome",
    "ResearchOutcome", "interpret_joined_operator_job_outcome", "interpret_operator_job_outcome",
]
