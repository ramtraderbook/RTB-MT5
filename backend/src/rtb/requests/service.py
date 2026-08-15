"""Deterministic admission and progression for interpreted research requests."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping

from rtb.flow.models import StrategyDesign, StrategyRequest
from rtb.flow.validator import validate_strategy_design_for_registration
from rtb.requests.errors import (
    ResearchRequestConflictError,
    ResearchRequestValidationError,
    ResearchTargetRejectedError,
)
from rtb.requests.models import (
    InterpretationResult,
    ResearchExecutionMode,
    ResearchRequestRecord,
    ResearchRequestStage,
)
from rtb.requests.repository import ResearchRequestRepository
from rtb.storage.db import transaction


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _validate_texts(values: tuple[str, ...], *, name: str) -> tuple[str, ...]:
    if any(not isinstance(item, str) or not item.strip() for item in values):
        raise ResearchRequestValidationError(f"{name} must contain only non-empty strings")
    return values


def _validate_campaign_binding(
    repository: ResearchRequestRepository,
    campaign_id: int,
    request: StrategyRequest,
) -> None:
    row = repository.conn.execute(
        "SELECT spec_json FROM campaigns WHERE id=?", (campaign_id,)
    ).fetchone()
    if row is None:
        raise ResearchRequestValidationError(f"campaign row {campaign_id!r} does not exist")
    spec = json.loads(row[0])
    symbol = spec.get("symbol")
    timeframe = spec.get("timeframe", spec.get("period"))
    mismatches: list[str] = []
    if symbol is not None and request.symbol != symbol:
        mismatches.append("symbol")
    if timeframe is not None and request.timeframe != timeframe:
        mismatches.append("timeframe")
    if mismatches:
        raise ResearchRequestValidationError(
            "normalized request disagrees with immutable campaign: " + ", ".join(mismatches)
        )


def _validated_design(
    request: StrategyRequest, design: StrategyDesign | None
) -> StrategyDesign | None:
    if design is None:
        return None
    validate_strategy_design_for_registration(design)
    mismatches: list[str] = []
    if design.market.symbol != request.symbol:
        mismatches.append("symbol")
    if design.market.timeframe != request.timeframe:
        mismatches.append("timeframe")
    if design.risk != request.position_sizing:
        mismatches.append("position_sizing")
    if design.execution != request.execution:
        mismatches.append("execution")
    if mismatches:
        raise ResearchRequestValidationError(
            "strategy design disagrees with normalized request: " + ", ".join(mismatches)
        )
    return design


def _persist_research_request(
    repository: ResearchRequestRepository,
    *,
    campaign_id: int,
    instruction: str,
    mode: ResearchExecutionMode,
    request: StrategyRequest,
    assumptions: tuple[str, ...],
    ambiguities: tuple[str, ...],
    design: StrategyDesign | None,
    provider_metadata: Mapping[str, str] | None,
    idempotency_key: str,
    now_utc: str,
    target_mode: str = "research",
    continue_automatic: bool = True,
) -> ResearchRequestRecord:
    """Persist exact instruction and interpreted artifacts, idempotently."""

    if target_mode != "research":
        raise ResearchTargetRejectedError(
            "natural-language research requests require a research target"
        )
    if not instruction.strip():
        raise ResearchRequestValidationError("instruction must be non-empty")
    if not idempotency_key or len(idempotency_key) > 200:
        raise ResearchRequestValidationError("idempotency_key must contain 1-200 characters")
    assumptions = _validate_texts(assumptions, name="assumptions")
    ambiguities = _validate_texts(ambiguities, name="ambiguities")
    metadata: Mapping[str, str] = provider_metadata or {}
    if any(
        not isinstance(key, str) or not isinstance(value, str)
        for key, value in metadata.items()
    ):
        raise ResearchRequestValidationError("provider metadata must map strings to strings")
    _validate_campaign_binding(repository, campaign_id, request)
    design = _validated_design(request, design)
    normalized_json = request.model_dump_json()
    design_json = design.model_dump_json() if design is not None else None
    intent = _canonical(
        {
            "campaign_id": campaign_id,
            "instruction": instruction,
            "mode": mode.value,
            "request": json.loads(normalized_json),
            "design": json.loads(design_json) if design_json else None,
            "assumptions": assumptions,
            "ambiguities": ambiguities,
            "provider_metadata": dict(metadata),
        }
    )
    intent_sha256 = _digest(intent)
    with transaction(repository.conn):
        existing = repository.find_action(idempotency_key)
        if existing is not None:
            if existing.action == "CREATE" and existing.intent_sha256 == intent_sha256:
                return repository.get(existing.request_id)
            raise ResearchRequestConflictError(
                "idempotency key is already bound to a different intent or subject"
            )
        stage = (
            ResearchRequestStage.CLARIFICATION_REQUIRED
            if ambiguities
            else ResearchRequestStage.REQUEST_VALIDATED
        )
        try:
            record = repository.insert_request(
                campaign_id=campaign_id,
                instruction=instruction,
                instruction_sha256=_digest(instruction),
                normalized_request_json=normalized_json,
                design_json=design_json,
                assumptions_json=_canonical(assumptions),
                ambiguities_json=_canonical(ambiguities),
                provider_metadata_json=_canonical(dict(metadata)),
                mode=mode,
                stage=stage,
                design_id=None,
                idempotency_key=idempotency_key,
                intent_sha256=intent_sha256,
                now_utc=now_utc,
            )
        except sqlite3.IntegrityError:
            raced = repository.find_action(idempotency_key)
            if (
                raced is not None
                and raced.action == "CREATE"
                and raced.intent_sha256 == intent_sha256
            ):
                return repository.get(raced.request_id)
            raise ResearchRequestConflictError(
                "idempotency key is already bound to a different intent or subject"
            ) from None
    if (
        continue_automatic
        and mode is ResearchExecutionMode.AUTOMATIC
        and not ambiguities
        and design is not None
    ):
        return advance_research_request(
            repository,
            request_id=record.request_id,
            idempotency_key=f"automatic:{record.request_id}:ready-for-authoring",
            now_utc=now_utc,
        )
    return record


def create_research_request(
    repository: ResearchRequestRepository,
    *,
    campaign_id: int,
    instruction: str,
    mode: ResearchExecutionMode,
    interpretation: InterpretationResult,
    idempotency_key: str,
    now_utc: str,
    target_mode: str = "research",
) -> ResearchRequestRecord:
    """Compatibility adapter pending removal of the HTTP/provider orchestration surface."""
    return _persist_research_request(
        repository,
        campaign_id=campaign_id,
        instruction=instruction,
        mode=mode,
        request=interpretation.request,
        assumptions=interpretation.assumptions,
        ambiguities=interpretation.ambiguities,
        design=interpretation.design,
        provider_metadata=interpretation.provider_metadata,
        idempotency_key=idempotency_key,
        now_utc=now_utc,
        target_mode=target_mode,
        continue_automatic=True,
    )


def submit_research_request(
    repository: ResearchRequestRepository,
    *,
    campaign_id: int,
    instruction: str,
    mode: ResearchExecutionMode,
    request: StrategyRequest | Mapping[str, object],
    assumptions: tuple[str, ...],
    ambiguities: tuple[str, ...],
    design: StrategyDesign | Mapping[str, object] | None,
    idempotency_key: str,
    now_utc: str,
    provider_metadata: Mapping[str, str] | None = None,
    target_mode: str = "research",
) -> ResearchRequestRecord:
    """Admit terminal-authored typed artifacts without interpreting or continuing them."""
    typed_request = StrategyRequest.model_validate(request)
    typed_design = StrategyDesign.model_validate(design) if design is not None else None
    return _persist_research_request(
        repository,
        campaign_id=campaign_id,
        instruction=instruction,
        mode=mode,
        request=typed_request,
        assumptions=assumptions,
        ambiguities=ambiguities,
        provider_metadata=provider_metadata,
        design=typed_design,
        idempotency_key=idempotency_key,
        now_utc=now_utc,
        target_mode=target_mode,
        continue_automatic=False,
    )


def get_research_request(
    repository: ResearchRequestRepository, *, campaign_id: int, request_id: str
) -> ResearchRequestRecord:
    try:
        return repository.get_for_campaign(campaign_id, request_id)
    except KeyError:
        raise ResearchTargetRejectedError(
            "research request is unavailable for the bound campaign"
        ) from None


def list_research_requests(
    repository: ResearchRequestRepository, *, campaign_id: int
) -> tuple[ResearchRequestRecord, ...]:
    return repository.list_for_campaign(campaign_id)


def advance_research_request(
    repository: ResearchRequestRepository,
    *,
    request_id: str,
    idempotency_key: str,
    now_utc: str,
    campaign_id: int | None = None,
    design: StrategyDesign | Mapping[str, object] | None = None,
) -> ResearchRequestRecord:
    """Commit only the next valid checkpoint and never repeat interpretation."""

    with transaction(repository.conn):
        record = (
            repository.get(request_id)
            if campaign_id is None
            else get_research_request(repository, campaign_id=campaign_id, request_id=request_id)
        )
        stored_design = (
            StrategyDesign.model_validate_json(record.design_json)
            if record.design_json is not None
            else None
        )
        supplied_design = (
            StrategyDesign.model_validate(design) if design is not None else stored_design
        )
        if stored_design is None or supplied_design is None:
            raise ResearchRequestValidationError(
                "a validated strategy design is required before authoring"
            )
        validate_strategy_design_for_registration(supplied_design)
        if supplied_design.model_dump(mode="json") != stored_design.model_dump(mode="json"):
            raise ResearchRequestValidationError(
                "strategy design differs from the immutable submitted design"
            )
        intent_sha256 = _digest(
            _canonical(
                {
                    "action": "ADVANCE",
                    "request_id": request_id,
                    "campaign_id": record.campaign_id,
                    "design": supplied_design.model_dump(mode="json"),
                }
            )
        )
        existing = repository.find_action(idempotency_key)
        if existing is not None:
            if (
                existing.action == "ADVANCE"
                and existing.request_id == request_id
                and existing.intent_sha256 == intent_sha256
            ):
                return record
            raise ResearchRequestConflictError(
                "idempotency key is already bound to a different intent or subject"
            )
        if record.stage is not ResearchRequestStage.REQUEST_VALIDATED:
            raise ResearchRequestConflictError(
                f"research request at {record.stage.value} cannot advance"
            )
        try:
            return repository.advance(
                record,
                stage=ResearchRequestStage.READY_FOR_AUTHORING,
                design_id=None,
                idempotency_key=idempotency_key,
                intent_sha256=intent_sha256,
                artifact_json=record.design_json,
                now_utc=now_utc,
            )
        except sqlite3.IntegrityError:
            raise ResearchRequestConflictError(
                "research request checkpoint changed concurrently"
            ) from None


__all__ = [
    "advance_research_request",
    "create_research_request",
    "get_research_request",
    "list_research_requests",
    "submit_research_request",
]
