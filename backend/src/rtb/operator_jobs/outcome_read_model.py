"""Shared SELECT-only operator-job outcome list projection."""

from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass
from typing import Literal

from rtb.operator_jobs.outcomes import (
    EvaluationIdentity,
    JoinedOosEvidence,
    interpret_joined_operator_job_outcome,
)


@dataclass(frozen=True, slots=True)
class OutcomeFilters:
    state: str | None = None
    candidate_public_id: str | None = None
    kind: str | None = None
    research_outcome: Literal["oos_passed", "oos_failed", "unknown"] | None = None
    created_from_utc: str | None = None
    created_to_utc: str | None = None


@dataclass(frozen=True, slots=True)
class OutcomeCursor:
    created_at_utc: str
    job_id: str


@dataclass(frozen=True, slots=True)
class OperatorJobOutcomeRow:
    job_id: str
    kind: str
    state: str
    campaign_public_id: str | None
    candidate_public_id: str | None
    created_at_utc: str
    finished_at_utc: str | None
    exit_code: int | None
    progress_phase: str | None
    progress_completed_units: int | None
    progress_total_units: int | None
    progress_unit: str | None
    progress_recorded_at_utc: str | None
    execution_outcome: str
    research_outcome: str
    research_stage: str | None
    research_reason: str
    evaluation_identity: EvaluationIdentity | None
    family_fingerprint: str | None
    diagnostic_category: Literal["none", "present"]


@dataclass(frozen=True, slots=True)
class OperatorJobOutcomeSummary:
    execution_jobs_total: int
    execution_state_counts: dict[str, int]
    execution_outcome_counts: dict[str, int]
    verified_evaluations_total: int
    oos_passed: int
    oos_failed: int
    unknown_jobs: int
    oos_pass_percent: float | None
    oos_failed_percent: float | None
    distinct_candidates: int
    distinct_families: int
    unknown_family_jobs: int
    execution_unit: str = "operator_job"
    evaluation_unit: str = "database_local_oos_evaluation"
    family_unit: str = "advisory_structural_family_fingerprint"
    database_local: bool = True
    family_is_economic_independence: bool = False

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class OperatorJobOutcomePage:
    items: tuple[OperatorJobOutcomeRow, ...]
    has_more: bool
    next_cursor: OutcomeCursor | None
    summary: OperatorJobOutcomeSummary


def _where(filters: OutcomeFilters) -> tuple[str, list[object]]:
    clauses: list[str] = []
    values: list[object] = []
    for column, value in (
        ("j.state", filters.state), ("j.candidate_public_id", filters.candidate_public_id),
        ("j.kind", filters.kind), ("j.created_at_utc >=", filters.created_from_utc),
        ("j.created_at_utc <", filters.created_to_utc),
    ):
        if value is not None:
            operator = "" if column.endswith((">=", "<")) else " ="
            clauses.append(f"{column}{operator} ?")
            values.append(value)
    return (" AND " + " AND ".join(clauses)) if clauses else "", values


def _select(bindings: str, designs: str, filters: OutcomeFilters) -> tuple[str, list[object]]:
    where, values = _where(filters)
    query = f"""
    WITH latest_progress AS (
      SELECT job_id, max(sequence) sequence FROM operator_job_progress GROUP BY job_id
    ), bindings AS ({bindings}), designs AS ({designs})
    SELECT j.id,j.kind,j.state,j.campaign_public_id,j.candidate_public_id,j.created_at_utc,
      j.finished_at_utc,j.exit_code,p.phase,p.completed_units,p.total_units,p.unit,p.recorded_at_utc,
      CASE WHEN nullif(j.stderr,'') IS NULL AND nullif(j.error,'') IS NULL
        THEN 'none' ELSE 'present' END,
      b.n,b.campaign_id,b.candidate_id,b.oos_result_id,o.id,o.campaign_id,o.candidate_id,o.passed,
      campaign.campaign_id,candidate.candidate_id,candidate.campaign_id,designs.fingerprint
    FROM operator_jobs j
    LEFT JOIN latest_progress latest ON latest.job_id=j.id
    LEFT JOIN operator_job_progress p ON p.job_id=latest.job_id AND p.sequence=latest.sequence
    LEFT JOIN bindings b ON b.operator_job_id=j.id
    LEFT JOIN oos_results o ON o.id=b.oos_result_id
    LEFT JOIN campaigns campaign ON campaign.id=b.campaign_id
    LEFT JOIN candidates candidate ON candidate.id=b.candidate_id
    LEFT JOIN designs ON designs.candidate_id=candidate.id
    WHERE 1=1 {where}
    """
    return query, values


def _optional_bindings() -> str:
    return """
    SELECT operator_job_id,count(*) n,max(campaign_id) campaign_id,max(candidate_id) candidate_id,
      max(oos_result_id) oos_result_id FROM operator_job_oos_bindings GROUP BY operator_job_id
    """


def _optional_designs() -> str:
    return """
    SELECT candidate_id,CASE count(*) WHEN 1 THEN max(fingerprint) END fingerprint
    FROM strategy_designs GROUP BY candidate_id
    """


def _empty_bindings() -> str:
    return (
        "SELECT NULL operator_job_id,NULL n,NULL campaign_id,NULL candidate_id,"
        "NULL oos_result_id WHERE 0"
    )


def _empty_designs() -> str:
    return "SELECT NULL candidate_id,NULL fingerprint WHERE 0"


def _load(
    conn: sqlite3.Connection, filters: OutcomeFilters,
) -> tuple[list[tuple[object, ...]], bool]:
    try:
        query, values = _select(_optional_bindings(), _optional_designs(), filters)
        return conn.execute(query, values).fetchall(), False
    except sqlite3.OperationalError as error:
        if str(error) not in {
            "no such table: operator_job_oos_bindings", "no such table: strategy_designs",
        }:
            raise
    query, values = _select(_empty_bindings(), _empty_designs(), filters)
    return conn.execute(query, values).fetchall(), True


def _row(raw: tuple[object, ...], legacy: bool) -> OperatorJobOutcomeRow:
    evidence = JoinedOosEvidence(*raw[15:25])
    count = raw[14]
    count = count if type(count) is int and count > 0 else 2
    outcome = interpret_joined_operator_job_outcome(
        kind=raw[1], state=raw[2], candidate_id=raw[4], campaign_id=raw[3],
        evidence_rows=(evidence,) * count if raw[14] is not None else (),
        schema_reason="oos_binding_unavailable_legacy_schema" if legacy else None,
    )
    fingerprint = raw[25] if outcome.research != "unknown" and isinstance(raw[25], str) else None
    return OperatorJobOutcomeRow(
        job_id=raw[0], kind=raw[1], state=raw[2], campaign_public_id=raw[3],
        candidate_public_id=raw[4], created_at_utc=raw[5], finished_at_utc=raw[6], exit_code=raw[7],
        progress_phase=raw[8], progress_completed_units=raw[9], progress_total_units=raw[10],
        progress_unit=raw[11], progress_recorded_at_utc=raw[12],
        execution_outcome=outcome.execution, research_outcome=outcome.research,
        research_stage=outcome.stage, research_reason=outcome.reason,
        evaluation_identity=outcome.evaluation_identity,
        family_fingerprint=fingerprint,
        diagnostic_category=raw[13],
    )


def read_operator_job_outcomes(
    conn: sqlite3.Connection, *, filters: OutcomeFilters | None = None,
    cursor_created_at_utc: str | None = None, cursor_job_id: str | None = None, limit: int = 50,
) -> OperatorJobOutcomePage:
    """Read one bulk snapshot; Python applies shared interpretation and pagination."""
    if limit < 1:
        raise ValueError("limit must be positive")
    filters = filters or OutcomeFilters()
    raw_rows, legacy = _load(conn, filters)
    rows = [_row(raw, legacy) for raw in raw_rows]
    if filters.research_outcome is not None:
        rows = [row for row in rows if row.research_outcome == filters.research_outcome]
    states = {name: 0 for name in ("queued", "running", "succeeded", "refused", "failed", "lost")}
    executions = {name: 0 for name in ("active", "completed", "failed", "lost", "unknown")}
    for row in rows:
        states[row.state] = states.get(row.state, 0) + 1
        executions[row.execution_outcome] = executions.get(row.execution_outcome, 0) + 1
    evaluations = {
        (row.evaluation_identity.kind, row.evaluation_identity.id): row
        for row in rows
        if row.evaluation_identity is not None
    }
    passed = sum(row.research_outcome == "oos_passed" for row in evaluations.values())
    failed = sum(row.research_outcome == "oos_failed" for row in evaluations.values())
    known_families = {row.family_fingerprint for row in rows if row.family_fingerprint is not None}
    summary = OperatorJobOutcomeSummary(
        execution_jobs_total=len(rows),
        execution_state_counts=states,
        execution_outcome_counts=executions,
        verified_evaluations_total=len(evaluations),
        oos_passed=passed,
        oos_failed=failed,
        unknown_jobs=sum(row.research_outcome == "unknown" for row in rows),
        oos_pass_percent=None if not evaluations else 100 * passed / len(evaluations),
        oos_failed_percent=None if not evaluations else 100 * failed / len(evaluations),
        distinct_candidates=len({
            row.candidate_public_id
            for row in rows
            if row.candidate_public_id is not None
        }),
        distinct_families=len(known_families),
        unknown_family_jobs=sum(row.family_fingerprint is None for row in rows),
    )
    rows.sort(key=lambda row: (row.created_at_utc, row.job_id), reverse=True)
    if cursor_created_at_utc is not None and cursor_job_id is not None:
        cursor = (cursor_created_at_utc, cursor_job_id)
        rows = [row for row in rows if (row.created_at_utc, row.job_id) < cursor]
    page_rows = rows[:limit]
    has_more = len(rows) > limit
    next_cursor = None
    if has_more:
        next_cursor = OutcomeCursor(page_rows[-1].created_at_utc, page_rows[-1].job_id)
    return OperatorJobOutcomePage(tuple(page_rows), has_more, next_cursor, summary)


__all__ = [
    "OperatorJobOutcomePage", "OperatorJobOutcomeRow", "OperatorJobOutcomeSummary", "OutcomeCursor",
    "OutcomeFilters", "read_operator_job_outcomes",
]
