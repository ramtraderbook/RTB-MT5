"""Persisted, mutation-free operator-job projections for MCP."""

from __future__ import annotations

import sqlite3

from rtb.operator_jobs.outcomes import interpret_operator_job_outcome


def operator_job_progress_projection(conn: sqlite3.Connection, job_id: str) -> dict[str, object]:
    """Return one durable job and its latest progress using SELECT statements only."""
    fields = (
        "job_id", "kind", "state", "campaign_public_id", "candidate_public_id",
        "created_at_utc", "finished_at_utc", "exit_code", "stdout", "phase", "completed_units",
        "total_units", "unit", "recorded_at_utc",
    )
    query = (
        "SELECT j.id,j.kind,j.state,j.campaign_public_id,j.candidate_public_id,"
        "j.created_at_utc,j.finished_at_utc,j.exit_code,j.stdout,p.phase,p.completed_units,"
        "p.total_units,p.unit,p.recorded_at_utc FROM operator_jobs j "
        "LEFT JOIN operator_job_progress p ON p.job_id=j.id AND p.sequence=(SELECT "
        "MAX(latest.sequence) FROM operator_job_progress latest WHERE latest.job_id=j.id) "
        "WHERE j.id=?"
    )
    try:
        row = conn.execute(query, (job_id,)).fetchone()
    except sqlite3.OperationalError as error:
        # Minimal pre-outcome test fixtures lack persisted launcher output. They
        # retain the established projection rather than being reinterpreted.
        if "j.stdout" not in str(error):
            raise
        return _legacy_progress_projection(conn, job_id)
    if row is None:
        raise KeyError(job_id)
    projection = dict(zip(fields, row, strict=True))
    projection["outcome"] = interpret_operator_job_outcome(
        conn, job_id=job_id, kind=projection["kind"], state=projection["state"],
        exit_code=projection["exit_code"], stdout=projection.pop("stdout"),
        candidate_id=projection["candidate_public_id"],
        campaign_id=projection["campaign_public_id"],
    ).to_dict()
    return projection


def _legacy_progress_projection(conn: sqlite3.Connection, job_id: str) -> dict[str, object]:
    """Keep narrow legacy fixtures compatible when launcher output is unavailable."""
    row = conn.execute(
        "SELECT j.id,j.kind,j.state,j.campaign_public_id,j.candidate_public_id,"
        "j.created_at_utc,j.finished_at_utc,j.exit_code,p.phase,p.completed_units,"
        "p.total_units,p.unit,p.recorded_at_utc FROM operator_jobs j "
        "LEFT JOIN operator_job_progress p ON p.job_id=j.id AND p.sequence=(SELECT "
        "MAX(latest.sequence) FROM operator_job_progress latest WHERE latest.job_id=j.id) "
        "WHERE j.id=?", (job_id,),
    ).fetchone()
    if row is None:
        raise KeyError(job_id)
    fields = (
        "job_id", "kind", "state", "campaign_public_id", "candidate_public_id",
        "created_at_utc", "finished_at_utc", "exit_code", "phase", "completed_units",
        "total_units", "unit", "recorded_at_utc",
    )
    projection = dict(zip(fields, row, strict=True))
    projection["outcome"] = interpret_operator_job_outcome(
        conn, job_id=job_id, kind=projection["kind"], state=projection["state"],
        exit_code=projection["exit_code"], stdout=None,
        candidate_id=projection["candidate_public_id"],
        campaign_id=projection["campaign_public_id"],
    ).to_dict()
    return projection


__all__ = ["operator_job_progress_projection"]
