"""Persisted, mutation-free operator-job projections for MCP."""

from __future__ import annotations

import sqlite3


def operator_job_progress_projection(conn: sqlite3.Connection, job_id: str) -> dict[str, object]:
    """Return one durable job and its latest progress using a single SELECT only."""
    row = conn.execute(
        "SELECT j.id,j.kind,j.state,j.campaign_public_id,j.candidate_public_id,"
        "j.created_at_utc,j.finished_at_utc,j.exit_code,p.phase,p.completed_units,"
        "p.total_units,p.unit,p.recorded_at_utc "
        "FROM operator_jobs j LEFT JOIN operator_job_progress p ON p.job_id=j.id "
        "AND p.sequence=(SELECT MAX(latest.sequence) FROM operator_job_progress latest "
        "WHERE latest.job_id=j.id) WHERE j.id=?",
        (job_id,),
    ).fetchone()
    if row is None:
        raise KeyError(job_id)
    fields = (
        "job_id", "kind", "state", "campaign_public_id", "candidate_public_id",
        "created_at_utc", "finished_at_utc", "exit_code", "phase", "completed_units",
        "total_units", "unit", "recorded_at_utc",
    )
    return dict(zip(fields, row, strict=True))


__all__ = ["operator_job_progress_projection"]
