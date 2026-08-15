"""Provider-neutral contracts for natural-language research requests."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from rtb.flow.models import StrategyRequest


class ResearchExecutionMode(StrEnum):
    AUTOMATIC = "AUTOMATIC"
    STAGED = "STAGED"


class ResearchRequestStage(StrEnum):
    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
    REQUEST_VALIDATED = "REQUEST_VALIDATED"
    READY_FOR_AUTHORING = "READY_FOR_AUTHORING"


@dataclass(frozen=True, slots=True)
class ResearchRequestRecord:
    id: int
    request_id: str
    campaign_id: int
    original_instruction: str
    instruction_sha256: str
    normalized_request_json: str
    design_json: str | None
    assumptions: tuple[str, ...]
    ambiguities: tuple[str, ...]
    provider_metadata: Mapping[str, str]
    mode: ResearchExecutionMode
    stage: ResearchRequestStage
    design_id: str | None
    created_at_utc: str
    updated_at_utc: str

    @property
    def normalized_request(self) -> StrategyRequest:
        return StrategyRequest.model_validate_json(self.normalized_request_json)


@dataclass(frozen=True, slots=True)
class ResearchRequestAction:
    job_id: str
    idempotency_key: str
    action: str
    request_id: str
    campaign_id: int
    intent_sha256: str
    outcome_stage: ResearchRequestStage
    created_at_utc: str


__all__ = [
    "ResearchExecutionMode",
    "ResearchRequestAction",
    "ResearchRequestRecord",
    "ResearchRequestStage",
]
