"""Shared SELECT-only operator-job outcome list projection."""

from __future__ import annotations

import json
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
    research_outcome: (
        Literal[
            "oos_passed", "oos_failed", "oos_positive_inconclusive",
            "insufficient_evidence", "unknown"
        ] | None
    ) = None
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
    oos_positive_inconclusive: int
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
        ("j.kind", filters.kind),
        ("replace(j.created_at_utc,'Z','!') >= replace(?,'Z','!')", filters.created_from_utc),
        ("replace(j.created_at_utc,'Z','!') < replace(?,'Z','!')", filters.created_to_utc),
    ):
        if value is not None:
            clauses.append(column if "?" in column else f"{column} = ?")
            values.append(value)
    return (" AND " + " AND ".join(clauses)) if clauses else "", values


def _evidence() -> str:
    return """
    SELECT b.operator_job_id,count(*) n,max(b.campaign_id) binding_campaign_id,
      max(b.candidate_id) binding_candidate_id,max(b.oos_result_id) binding_oos_result_id,
      max(o.id) oos_result_id,max(o.campaign_id) oos_campaign_id,
      max(o.candidate_id) oos_candidate_id,max(o.passed) passed,
      max(campaign.campaign_id) public_campaign_id,
      max(candidate.candidate_id) public_candidate_id,
      max(candidate.campaign_id) candidate_campaign_id,max(o.metrics_json) metrics_json
    FROM operator_job_oos_bindings b
    LEFT JOIN oos_results o ON o.id=b.oos_result_id
    LEFT JOIN campaigns campaign ON campaign.id=b.campaign_id
    LEFT JOIN candidates candidate ON candidate.id=b.candidate_id
    GROUP BY b.operator_job_id
    """


def _empty_evidence() -> str:
    return """
    SELECT NULL operator_job_id,NULL n,NULL binding_campaign_id,NULL binding_candidate_id,
      NULL binding_oos_result_id,NULL oos_result_id,NULL oos_campaign_id,
      NULL oos_candidate_id,NULL passed,NULL public_campaign_id,NULL public_candidate_id,
      NULL candidate_campaign_id,NULL metrics_json WHERE 0
    """


def _designs() -> str:
    return (
        "SELECT d.candidate_id,CASE count(*) WHEN 1 THEN max(d.fingerprint) END fingerprint "
        "FROM strategy_designs d GROUP BY d.candidate_id"
    )


def _empty_designs() -> str:
    return "SELECT NULL candidate_id,NULL fingerprint WHERE 0"


def _select(
    evidence: str, designs: str, filters: OutcomeFilters, *, legacy: bool,
    cursor_created_at_utc: str | None, cursor_job_id: str | None, limit: int,
) -> tuple[str, list[object]]:
    where, values = _where(filters)
    page_where = ""
    page_values: list[object] = []
    if cursor_created_at_utc is not None and cursor_job_id is not None:
        page_where = (
            " AND (created_at < replace(?,'Z','!') OR "
            "(created_at = replace(?,'Z','!') AND job_id < ?))"
        )
        page_values.extend((cursor_created_at_utc, cursor_created_at_utc, cursor_job_id))
    values.extend((filters.research_outcome, filters.research_outcome, *page_values, limit + 1))
    legacy_sql = "1" if legacy else "0"
    query = f"""
    WITH latest_progress AS (
      SELECT job_id,max(sequence) sequence FROM operator_job_progress GROUP BY job_id
    ), evidence AS ({evidence}), designs AS ({designs}), base AS (
      SELECT j.id job_id,j.kind,j.state,j.campaign_public_id,j.candidate_public_id,j.created_at_utc,
        replace(j.created_at_utc,'Z','!') created_at,j.finished_at_utc,j.exit_code,j.stdout,
        p.phase,p.completed_units,p.total_units,p.unit,p.recorded_at_utc,
        CASE WHEN nullif(j.stderr,'') IS NULL AND nullif(j.error,'') IS NULL
          THEN 'none' ELSE 'present' END diagnostic_category,
        e.n,e.binding_campaign_id,e.binding_candidate_id,e.binding_oos_result_id,e.oos_result_id,
        e.oos_campaign_id,e.oos_candidate_id,e.passed,e.public_campaign_id,e.public_candidate_id,
        e.candidate_campaign_id,designs.fingerprint,e.metrics_json
      FROM operator_jobs j
      LEFT JOIN latest_progress latest ON latest.job_id=j.id
      LEFT JOIN operator_job_progress p ON p.job_id=latest.job_id AND p.sequence=latest.sequence
      LEFT JOIN evidence e ON e.operator_job_id=j.id
      LEFT JOIN designs ON designs.candidate_id=e.binding_candidate_id
      WHERE 1=1 {where}
    ), classification AS (
      SELECT *,
        CASE state WHEN 'queued' THEN 'active' WHEN 'running' THEN 'active'
          WHEN 'succeeded' THEN 'completed' WHEN 'refused' THEN 'completed'
          WHEN 'failed' THEN 'failed' WHEN 'lost' THEN 'lost' ELSE 'unknown' END sql_execution,
        CASE
          WHEN kind != 'drive' OR typeof(campaign_public_id) != 'text'
            OR typeof(candidate_public_id) != 'text' THEN 'unknown'
          WHEN state='failed' AND typeof(exit_code)='integer' AND exit_code=4
            AND json_valid(stdout) AND json_type(stdout)='object'
            AND json_extract(stdout,'$.kind')='INCONCLUSIVE'
            AND typeof(json_extract(stdout,'$.exit_code'))='integer'
            AND json_extract(stdout,'$.exit_code')=4
            AND json_extract(stdout,'$.candidate_id')=candidate_public_id
            AND json_extract(stdout,'$.campaign_id')=campaign_public_id
            AND json_type(stdout,'$.failure')='text'
            AND length(trim(json_extract(stdout,'$.failure')))>0
            THEN 'insufficient_evidence'
          WHEN {legacy_sql} THEN 'unknown'
          WHEN n IS NULL OR n != 1 OR oos_result_id IS NULL THEN 'unknown'
          WHEN binding_campaign_id IS NOT oos_campaign_id
            OR binding_candidate_id IS NOT oos_candidate_id
            OR binding_oos_result_id IS NOT oos_result_id
            OR public_campaign_id IS NOT campaign_public_id
            OR public_candidate_id IS NOT candidate_public_id
            OR candidate_campaign_id IS NOT binding_campaign_id THEN 'unknown'
          WHEN typeof(oos_result_id) != 'integer' OR oos_result_id <= 0
            OR typeof(passed) != 'integer' OR passed NOT IN (0,1) THEN 'unknown'
          WHEN passed = 1 THEN 'oos_passed'
          WHEN CASE WHEN json_valid(metrics_json) THEN
            json_extract(metrics_json,'$.oos_promotion.verdict') END = 'POSITIVE_INCONCLUSIVE'
            THEN 'oos_positive_inconclusive'
          ELSE 'oos_failed' END sql_research,
        CASE
          WHEN kind != 'drive' THEN 'not_a_drive_job'
          WHEN typeof(campaign_public_id) != 'text'
            OR typeof(candidate_public_id) != 'text' THEN 'missing_job_subject'
          WHEN state='failed' AND typeof(exit_code)='integer' AND exit_code=4
            AND json_valid(stdout) AND json_type(stdout)='object'
            AND json_extract(stdout,'$.kind')='INCONCLUSIVE'
            AND typeof(json_extract(stdout,'$.exit_code'))='integer'
            AND json_extract(stdout,'$.exit_code')=4
            AND json_extract(stdout,'$.candidate_id')=candidate_public_id
            AND json_extract(stdout,'$.campaign_id')=campaign_public_id
            AND json_type(stdout,'$.failure')='text'
            AND length(trim(json_extract(stdout,'$.failure')))>0
            THEN json_extract(stdout,'$.failure')
          WHEN {legacy_sql} THEN 'oos_binding_unavailable_legacy_schema'
          WHEN n IS NULL THEN 'no_supervised_oos_binding'
          WHEN n != 1 THEN 'conflicting_oos_bindings'
          WHEN oos_result_id IS NULL THEN 'oos_result_missing'
          WHEN binding_campaign_id IS NOT oos_campaign_id
            OR binding_candidate_id IS NOT oos_candidate_id
            OR binding_oos_result_id IS NOT oos_result_id
            OR public_campaign_id IS NOT campaign_public_id
            OR public_candidate_id IS NOT candidate_public_id
            OR candidate_campaign_id IS NOT binding_campaign_id THEN 'oos_binding_subject_mismatch'
          WHEN typeof(oos_result_id) != 'integer' OR oos_result_id <= 0
            OR typeof(passed) != 'integer' OR passed NOT IN (0,1) THEN 'oos_result_invalid'
          ELSE 'bound_oos_result' END sql_reason
      FROM base
    ), filtered AS (
      SELECT *,CASE WHEN sql_research IN ('oos_passed','oos_failed','oos_positive_inconclusive')
        THEN oos_result_id END sql_evaluation_id,
        CASE WHEN sql_research != 'unknown' THEN fingerprint END sql_fingerprint
      FROM classification WHERE ? IS NULL OR sql_research = ?
    ), evaluations AS (
      SELECT sql_evaluation_id,max(sql_research) research FROM filtered
      WHERE sql_evaluation_id IS NOT NULL GROUP BY sql_evaluation_id
    ), summary AS (
      SELECT count(*) total,
        coalesce((SELECT json_group_object(state,n) FROM (
          SELECT state,count(*) n FROM filtered GROUP BY state
        )), '{{}}') state_counts,
        coalesce((SELECT json_group_object(sql_execution,n) FROM (
          SELECT sql_execution,count(*) n FROM filtered GROUP BY sql_execution
        )), '{{}}') execution_counts,
        (SELECT count(*) FROM evaluations) evaluations_total,
        (SELECT count(*) FROM evaluations WHERE research='oos_passed') passed,
        (SELECT count(*) FROM evaluations WHERE research='oos_failed') failed,
        (SELECT count(*) FROM evaluations WHERE research='oos_positive_inconclusive') positive,
        coalesce(sum(sql_research='unknown'),0) unknown_jobs,
        count(DISTINCT candidate_public_id) distinct_candidates,
        count(DISTINCT sql_fingerprint) distinct_families,
        coalesce(sum(sql_fingerprint IS NULL),0) unknown_family_jobs
      FROM filtered
    ), page AS (
      SELECT * FROM filtered WHERE 1=1 {page_where}
      ORDER BY created_at DESC,job_id DESC LIMIT ?
    )
    SELECT 1 summary_row,
      NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,
      total,state_counts,execution_counts,evaluations_total,passed,failed,unknown_jobs,distinct_candidates,distinct_families,unknown_family_jobs,positive
    FROM summary
    UNION ALL
    SELECT 0,
      job_id,kind,state,campaign_public_id,candidate_public_id,created_at_utc,finished_at_utc,exit_code,stdout,
      phase,completed_units,total_units,unit,recorded_at_utc,diagnostic_category,n,binding_campaign_id,
      binding_candidate_id,binding_oos_result_id,oos_result_id,oos_campaign_id,oos_candidate_id,passed,
      public_campaign_id,public_candidate_id,candidate_campaign_id,fingerprint,sql_execution,sql_research,
      sql_reason,sql_evaluation_id,
      NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,metrics_json
    FROM page
    """
    return query, values


def _optional_schema_error(error: sqlite3.OperationalError) -> bool:
    message = str(error)
    if message.removeprefix("no such table: ") in {
        "operator_job_oos_bindings", "oos_results", "campaigns", "candidates", "strategy_designs",
    }:
        return True
    column = message.removeprefix("no such column: ")
    return message.startswith("no such column: ") and (
        column == "fingerprint"
        or column.startswith(("b.", "d.", "o.", "campaign.", "candidate.", "designs."))
    )


def _load(
    conn: sqlite3.Connection, filters: OutcomeFilters, cursor_created_at_utc: str | None,
    cursor_job_id: str | None, limit: int,
) -> tuple[list[tuple[object, ...]], bool]:
    try:
        query, values = _select(
            _evidence(), _designs(), filters, legacy=False,
            cursor_created_at_utc=cursor_created_at_utc, cursor_job_id=cursor_job_id, limit=limit,
        )
        return conn.execute(query, values).fetchall(), False
    except sqlite3.OperationalError as error:
        if not _optional_schema_error(error):
            raise
    query, values = _select(
        _empty_evidence(), _empty_designs(), filters, legacy=True,
        cursor_created_at_utc=cursor_created_at_utc, cursor_job_id=cursor_job_id, limit=limit,
    )
    return conn.execute(query, values).fetchall(), True


def _row(raw: tuple[object, ...], legacy: bool) -> OperatorJobOutcomeRow:
    evidence = JoinedOosEvidence(*raw[17:27], metrics_json=raw[42])
    count = raw[16]
    count = count if type(count) is int and count > 0 else 2
    outcome = interpret_joined_operator_job_outcome(
        kind=raw[2], state=raw[3], candidate_id=raw[5], campaign_id=raw[4],
        evidence_rows=(evidence,) * count if raw[16] is not None else (),
        schema_reason="oos_binding_unavailable_legacy_schema" if legacy else None,
        exit_code=raw[8], stdout=raw[9],
    )
    sql_outcome = (raw[28], raw[29], raw[30], raw[31])
    pure_outcome = (
        str(outcome.execution), str(outcome.research), outcome.reason,
        outcome.evaluation_identity.id if outcome.evaluation_identity is not None else None,
    )
    assert sql_outcome == pure_outcome, (sql_outcome, pure_outcome)
    fingerprint = (
        raw[27]
        if (outcome.research in {"oos_passed", "oos_failed", "oos_positive_inconclusive"}
            and isinstance(raw[27], str))
        else None
    )
    return OperatorJobOutcomeRow(
        job_id=raw[1], kind=raw[2], state=raw[3], campaign_public_id=raw[4],
        candidate_public_id=raw[5], created_at_utc=raw[6], finished_at_utc=raw[7], exit_code=raw[8],
        progress_phase=raw[10], progress_completed_units=raw[11], progress_total_units=raw[12],
        progress_unit=raw[13], progress_recorded_at_utc=raw[14],
        execution_outcome=outcome.execution, research_outcome=outcome.research,
        research_stage=outcome.stage, research_reason=outcome.reason,
        evaluation_identity=outcome.evaluation_identity, family_fingerprint=fingerprint,
        diagnostic_category=raw[15],
    )


def _summary(raw: tuple[object, ...]) -> OperatorJobOutcomeSummary:
    states = {name: 0 for name in ("queued", "running", "succeeded", "refused", "failed", "lost")}
    states.update(json.loads(raw[33]))
    executions = {name: 0 for name in ("active", "completed", "failed", "lost", "unknown")}
    executions.update(json.loads(raw[34]))
    evaluations = raw[35]
    passed, failed = raw[36], raw[37]
    return OperatorJobOutcomeSummary(
        execution_jobs_total=raw[32], execution_state_counts=states,
        execution_outcome_counts=executions, verified_evaluations_total=evaluations,
        oos_passed=passed, oos_failed=failed, oos_positive_inconclusive=raw[42],
        unknown_jobs=raw[38],
        oos_pass_percent=None if not evaluations else 100 * passed / evaluations,
        oos_failed_percent=None if not evaluations else 100 * failed / evaluations,
        distinct_candidates=raw[39], distinct_families=raw[40], unknown_family_jobs=raw[41],
    )


def read_operator_job_outcomes(
    conn: sqlite3.Connection, *, filters: OutcomeFilters | None = None,
    cursor_created_at_utc: str | None = None, cursor_job_id: str | None = None, limit: int = 50,
) -> OperatorJobOutcomePage:
    """Read one bulk snapshot with SQL aggregation and pure row interpretation."""
    if limit < 1:
        raise ValueError("limit must be positive")
    filters = filters or OutcomeFilters()
    raw_rows, legacy = _load(conn, filters, cursor_created_at_utc, cursor_job_id, limit)
    summary = _summary(next(raw for raw in raw_rows if raw[0] == 1))
    rows = [_row(raw, legacy) for raw in raw_rows if raw[0] == 0]
    has_more = len(rows) > limit
    page_rows = rows[:limit]
    next_cursor = None
    if has_more:
        next_cursor = OutcomeCursor(page_rows[-1].created_at_utc, page_rows[-1].job_id)
    return OperatorJobOutcomePage(tuple(page_rows), has_more, next_cursor, summary)


__all__ = [
    "OperatorJobOutcomePage", "OperatorJobOutcomeRow", "OperatorJobOutcomeSummary", "OutcomeCursor",
    "OutcomeFilters", "read_operator_job_outcomes",
]
