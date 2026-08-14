"""Resumable, provider-neutral natural-language research request API."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictStr

from rtb.api.deps import get_conn, get_settings
from rtb.flow.models import StrategyDesign, StrategyRequest
from rtb.orchestrator.autonomous import run_autonomous_request_pipeline
from rtb.requests import (
    InterpretationResult,
    ResearchExecutionMode,
    ResearchRequestConflictError,
    ResearchRequestRepository,
    ResearchRequestValidationError,
    advance_research_request,
    create_research_request,
)
from rtb.storage.campaigns import CampaignRepository

router = APIRouter()


class ResearchRequestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instruction: StrictStr = Field(min_length=1)
    execution_mode: ResearchExecutionMode
    normalized_request: StrategyRequest
    design: StrategyDesign | None = None
    assumptions: tuple[StrictStr, ...] = ()
    ambiguities: tuple[StrictStr, ...] = ()
    provider_metadata: dict[StrictStr, StrictStr] = Field(default_factory=dict)
    idempotency_key: StrictStr = Field(min_length=1, max_length=200)


class ResearchRequestAdvance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idempotency_key: StrictStr = Field(min_length=1, max_length=200)


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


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


@router.post("/campaigns/{campaign_id}/research-requests", status_code=202)
def create_request(
    campaign_id: str,
    body: ResearchRequestCreate,
    conn: sqlite3.Connection = Depends(get_conn),
    settings: object = Depends(get_settings),
) -> dict[str, Any]:
    try:
        campaign = CampaignRepository(conn).get(campaign_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail="campaign not found") from error
    repository = ResearchRequestRepository(conn)
    try:
        interpreter = getattr(settings, "research_request_interpreter", None)
        factory = getattr(settings, "autonomous_request_factory", None)
        deps = getattr(settings, "autonomous_deps", None)
        if interpreter is not None:
            if factory is None or deps is None:
                raise HTTPException(
                    status_code=503,
                    detail="autonomous research dependencies are not configured",
                )
            outcome = run_autonomous_request_pipeline(
                conn,
                campaign_id=campaign.id,
                instruction=body.instruction,
                mode=body.execution_mode,
                interpreter=interpreter,
                autonomous_request_factory=factory,
                deps=deps,
                idempotency_key=body.idempotency_key,
                now_utc=_now(),
                run_design_pipeline_fn=getattr(settings, "autonomous_design_runner", None),
            )
            record = outcome.request
            if outcome.pipeline is not None:
                record = repository.bind_design_attribution(
                    record.request_id, outcome.pipeline.design_id
                )
        else:
            record = create_research_request(
                repository,
                campaign_id=campaign.id,
                instruction=body.instruction,
                mode=body.execution_mode,
                interpretation=InterpretationResult(
                    request=body.normalized_request,
                    design=body.design,
                    assumptions=body.assumptions,
                    ambiguities=body.ambiguities,
                    provider_metadata=body.provider_metadata,
                ),
                idempotency_key=body.idempotency_key,
                now_utc=_now(),
            )
    except ResearchRequestConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ResearchRequestValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return _projection(repository, record.request_id)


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


@router.post("/research-requests/{request_id}/advance", status_code=202)
def advance_request(
    request_id: str,
    body: ResearchRequestAdvance,
    conn: sqlite3.Connection = Depends(get_conn),
) -> dict[str, Any]:
    repository = ResearchRequestRepository(conn)
    try:
        record = advance_research_request(
            repository,
            request_id=request_id,
            idempotency_key=body.idempotency_key,
            now_utc=_now(),
        )
    except KeyError as error:
        raise HTTPException(status_code=404, detail="research request not found") from error
    except ResearchRequestConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ResearchRequestValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return _projection(repository, record.request_id)


__all__ = ["router"]
