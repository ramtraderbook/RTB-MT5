"""Read-only HTTP projections for MCP-authored research requests."""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from rtb.api.deps import get_conn
from rtb.requests import ResearchRequestRepository, list_research_requests
from rtb.storage.campaigns import CampaignRepository

router = APIRouter()


def _projection(repository: ResearchRequestRepository, request_id: str) -> dict[str, Any]:
    record = repository.get(request_id)
    action = repository.latest_action(request_id)
    campaign = repository.conn.execute(
        "SELECT campaign_id FROM campaigns WHERE id=?", (record.campaign_id,)
    ).fetchone()
    if campaign is None:
        raise HTTPException(status_code=500, detail="research request campaign is missing")
    candidate = None
    if record.design_id is not None:
        candidate_row = repository.conn.execute(
            "SELECT c.candidate_id FROM strategy_designs d LEFT JOIN candidates c "
            "ON c.id=d.candidate_id WHERE d.design_id=?", (record.design_id,),
        ).fetchone()
        candidate = str(candidate_row[0]) if candidate_row and candidate_row[0] else None
    return {
        "request_id": record.request_id,
        "campaign_id": str(campaign[0]),
        "candidate_id": candidate,
        "design_id": record.design_id,
        "execution_mode": record.mode.value,
        "stage": record.stage.value,
        "outcome": (
            "CLARIFICATION_REQUIRED"
            if record.ambiguities
            else "CHECKPOINT_COMMITTED"
        ),
        "assumptions": list(record.assumptions),
        "ambiguities": list(record.ambiguities),
        "instruction_sha256": record.instruction_sha256,
        "job_id": None,
        "action_id": action.job_id,
        "action": action.action,
    }


@router.get("/campaigns/{campaign_id}/research-requests")
def list_requests(
    campaign_id: str,
    conn: sqlite3.Connection = Depends(get_conn),
) -> list[dict[str, Any]]:
    try:
        campaign = CampaignRepository(conn).get(campaign_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail="campaign not found") from error
    repository = ResearchRequestRepository(conn)
    return [
        _projection(repository, record.request_id)
        for record in list_research_requests(repository, campaign_id=campaign.id)
    ]


@router.get("/research-requests/{request_id}")
def get_request(
    request_id: str,
    conn: sqlite3.Connection = Depends(get_conn),
) -> dict[str, Any]:
    repository = ResearchRequestRepository(conn)
    try:
        return _projection(repository, request_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail="research request not found") from error


__all__ = ["router"]
