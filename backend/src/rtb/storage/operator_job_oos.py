"""Append-only supervised-job attribution for one persisted OOS decision."""

from __future__ import annotations

import sqlite3

from rtb.operator_jobs.progress import claim_attribution_from_environment
from rtb.storage.campaigns import Campaign, Candidate
from rtb.storage.operator_jobs import OperatorJobRepository


def bind_current_operator_job_oos(
    conn: sqlite3.Connection, campaign: Campaign, candidate: Candidate, oos_result_id: int,
    bound_at_utc: str,
) -> bool:
    """Bind the authenticated running drive, or leave direct CLI evidence unbound."""
    job_id, owner_name = claim_attribution_from_environment()
    if job_id is None:
        return False
    try:
        job = OperatorJobRepository(conn).get(job_id)
    except KeyError as error:
        raise RuntimeError("operator job OOS binding is not authenticated") from error
    if (
        job.kind != "drive" or job.state != "running" or job.owner_name != owner_name
        or job.campaign_public_id != campaign.campaign_id
        or job.candidate_public_id != candidate.candidate_id
    ):
        raise RuntimeError("operator job OOS binding is not authenticated")
    existing = conn.execute(
        "SELECT campaign_id,candidate_id,oos_result_id FROM operator_job_oos_bindings "
        "WHERE operator_job_id=?", (job_id,)
    ).fetchone()
    identity = (campaign.id, candidate.id, oos_result_id)
    if existing is not None:
        if tuple(existing) != identity:
            raise RuntimeError("operator job OOS binding conflicts with existing identity")
        return True
    try:
        conn.execute(
            "INSERT INTO operator_job_oos_bindings "
            "(operator_job_id,campaign_id,candidate_id,oos_result_id,bound_at_utc) "
            "VALUES (?,?,?,?,?)",
            (job_id, *identity, bound_at_utc),
        )
    except sqlite3.IntegrityError as error:
        raise RuntimeError("operator job OOS binding subjects are invalid") from error
    return True


__all__ = ["bind_current_operator_job_oos"]
