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
from rtb.api.errors import not_found_from_key_error
from rtb.api.models import (
    CampaignResponse,
    CandidateDetailResponse,
    CandidateResponse,
    MonteCarloResultResponse,
    OOSResultResponse,
    OptimizationResultResponse,
    SensitivityResultResponse,
    WalkForwardResultResponse,
)
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateRepository,
    MonteCarloResultRepository,
    OOSResultRepository,
    OptimizationResultRepository,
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
    try:
        campaign = CampaignRepository(conn).get(campaign_id)
    except KeyError as exc:
        raise not_found_from_key_error(exc) from exc
    return CampaignResponse.from_campaign(campaign)


@router.get("/campaigns/{campaign_id}/candidates", response_model=list[CandidateResponse])
def list_campaign_candidates(
    campaign_id: str, conn: sqlite3.Connection = Depends(get_conn)
) -> list[CandidateResponse]:
    try:
        campaign = CampaignRepository(conn).get(campaign_id)
    except KeyError as exc:
        raise not_found_from_key_error(exc) from exc
    candidates = CandidateRepository(conn).list_candidates_for_campaign(campaign.id)
    return [CandidateResponse.from_candidate(candidate) for candidate in candidates]


@router.get("/candidates/{candidate_id}", response_model=CandidateDetailResponse)
def get_candidate(
    candidate_id: str, conn: sqlite3.Connection = Depends(get_conn)
) -> CandidateDetailResponse:
    try:
        candidate = CandidateRepository(conn).get(candidate_id)
    except KeyError as exc:
        raise not_found_from_key_error(exc) from exc

    # OOS evidence is one-row-PER-CAMPAIGN (write-once "one look" lock,
    # `oos_results.campaign_id` UNIQUE), not per-candidate -- unlike
    # walk-forward/sensitivity/Monte-Carlo below, which are each keyed
    # directly by `candidate.id`. So this looks the row up by
    # `candidate.campaign_id` first, then guards with
    # `oos.candidate_id == candidate.id`: a sibling candidate from the
    # SAME campaign that never itself reached the OOS gate must still
    # see `oos_result=None`, not another candidate's evidence.
    oos = OOSResultRepository(conn).get(candidate.campaign_id)
    oos_response = (
        OOSResultResponse.from_oos_result(oos)
        if oos is not None and oos.candidate_id == candidate.id
        else None
    )
    walk_forward = WalkForwardResultRepository(conn).get(candidate.id)
    sensitivity = SensitivityResultRepository(conn).get(candidate.id)
    monte_carlo = MonteCarloResultRepository(conn).get(candidate.id)

    # `phase-8-round2` R2-F1: optimization evidence is MULTI-PASS
    # (`optimization_results` is keyed `UNIQUE(candidate_id,
    # pass_number)`, not by `candidate_id` alone), so unlike the four
    # blocks above there is no single "the" row to fetch. This surfaces
    # `latest_passed()` -- the highest-`pass_number` row with `passed=1`,
    # which is EXACTLY the row `rtb.orchestrator.driver.
    # _resolve_effective_params()` reads to decide the params the rest of
    # the pipeline actually ran on. Showing anything else (an arbitrary
    # pass, or a failed one) would make the detail page disagree with the
    # evidence the campaign was really gated on. A candidate with only
    # FAILED passes therefore reads `null` here while
    # `optimization_passes` stays non-zero -- that pair is the honest
    # description of "it optimized, nothing passed", and the count field
    # keeps its existing meaning untouched.
    #
    # `list_for_candidate()` remains available for a future per-pass
    # history view; no new repository accessor was needed for this one.
    optimization = OptimizationResultRepository(conn).latest_passed(candidate.id)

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
        optimization_result=(
            OptimizationResultResponse.from_record(optimization)
            if optimization is not None
            else None
        ),
    )
