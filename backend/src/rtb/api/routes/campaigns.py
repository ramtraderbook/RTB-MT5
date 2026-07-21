"""Read-only campaign/candidate endpoints (PR1, spec `web-api`,
requirement "Read Endpoints Are Strictly Read-Only").

Every handler in this module calls only SELECT-backed repository methods
(`get`, `list_*`) -- no `create`/`insert`/`record`/`approve` call
anywhere here. `OOSResultRepository` is imported directly from
`rtb.storage.campaigns` (deliberately absent from that module's
`__all__`, but its read-only `.get()` remains explicitly sanctioned for
internal use -- see that module's own docstring) purely to surface a
candidate's OOS evidence; this module never calls its private
`_record()`."""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends

from rtb.api.deps import get_conn
from rtb.api.models import (
    CampaignResponse,
    CandidateDetailResponse,
    CandidateResponse,
    MonteCarloResultResponse,
    OOSResultResponse,
    SensitivityResultResponse,
    WalkForwardResultResponse,
)
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateRepository,
    MonteCarloResultRepository,
    OOSResultRepository,
    SensitivityResultRepository,
    WalkForwardResultRepository,
)

router = APIRouter()


@router.get("/campaigns", response_model=list[CampaignResponse])
def list_campaigns(conn: sqlite3.Connection = Depends(get_conn)) -> list[CampaignResponse]:
    campaigns = CampaignRepository(conn).list_campaigns()
    return [CampaignResponse.from_campaign(campaign) for campaign in campaigns]


@router.get("/campaigns/{campaign_id}", response_model=CampaignResponse)
def get_campaign(
    campaign_id: str, conn: sqlite3.Connection = Depends(get_conn)
) -> CampaignResponse:
    campaign = CampaignRepository(conn).get(campaign_id)
    return CampaignResponse.from_campaign(campaign)


@router.get("/campaigns/{campaign_id}/candidates", response_model=list[CandidateResponse])
def list_campaign_candidates(
    campaign_id: str, conn: sqlite3.Connection = Depends(get_conn)
) -> list[CandidateResponse]:
    campaign = CampaignRepository(conn).get(campaign_id)
    candidates = CandidateRepository(conn).list_candidates_for_campaign(campaign.id)
    return [CandidateResponse.from_candidate(candidate) for candidate in candidates]


@router.get("/candidates/{candidate_id}", response_model=CandidateDetailResponse)
def get_candidate(
    candidate_id: str, conn: sqlite3.Connection = Depends(get_conn)
) -> CandidateDetailResponse:
    candidate = CandidateRepository(conn).get(candidate_id)

    oos = OOSResultRepository(conn).get(candidate.campaign_id)
    oos_response = (
        OOSResultResponse.from_oos_result(oos)
        if oos is not None and oos.candidate_id == candidate.id
        else None
    )
    walk_forward = WalkForwardResultRepository(conn).get(candidate.id)
    sensitivity = SensitivityResultRepository(conn).get(candidate.id)
    monte_carlo = MonteCarloResultRepository(conn).get(candidate.id)

    base = CandidateResponse.from_candidate(candidate)
    return CandidateDetailResponse(
        **base.model_dump(),
        oos_result=oos_response,
        walk_forward_result=(
            WalkForwardResultResponse.from_record(walk_forward)
            if walk_forward is not None
            else None
        ),
        sensitivity_result=(
            SensitivityResultResponse.from_record(sensitivity) if sensitivity is not None else None
        ),
        monte_carlo_result=(
            MonteCarloResultResponse.from_record(monte_carlo) if monte_carlo is not None else None
        ),
    )
