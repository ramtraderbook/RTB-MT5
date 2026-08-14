"""Deterministic admission and progression for interpreted research requests."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping

from rtb.flow.models import StrategyDesign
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
    result: InterpretationResult,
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
    if symbol is not None and result.request.symbol != symbol:
        mismatches.append("symbol")
    if timeframe is not None and result.request.timeframe != timeframe:
        mismatches.append("timeframe")
    if mismatches:
        raise ResearchRequestValidationError(
            "normalized request disagrees with immutable campaign: " + ", ".join(mismatches)
        )


def _validated_design(result: InterpretationResult) -> StrategyDesign | None:
    design = result.design
    if design is None:
        return None
    validate_strategy_design_for_registration(design)
    mismatches: list[str] = []
    if design.market.symbol != result.request.symbol:
        mismatches.append("symbol")
    if design.market.timeframe != result.request.timeframe:
        mismatches.append("timeframe")
    if design.risk != result.request.position_sizing:
        mismatches.append("position_sizing")
    if design.execution != result.request.execution:
        mismatches.append("execution")
    if mismatches:
        raise ResearchRequestValidationError(
            "strategy design disagrees with normalized request: " + ", ".join(mismatches)
        )
    return design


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
    """Persist exact instruction and interpreted artifacts, idempotently."""

    if target_mode != "research":
        raise ResearchTargetRejectedError(
            "natural-language research requests require a research target"
        )
    if not instruction.strip():
        raise ResearchRequestValidationError("instruction must be non-empty")
    if not idempotency_key or len(idempotency_key) > 200:
        raise ResearchRequestValidationError("idempotency_key must contain 1-200 characters")
    assumptions = _validate_texts(interpretation.assumptions, name="assumptions")
    ambiguities = _validate_texts(interpretation.ambiguities, name="ambiguities")
    metadata: Mapping[str, str] = interpretation.provider_metadata or {}
    if any(
        not isinstance(key, str) or not isinstance(value, str)
        for key, value in metadata.items()
    ):
        raise ResearchRequestValidationError("provider metadata must map strings to strings")
    _validate_campaign_binding(repository, campaign_id, interpretation)
    design = _validated_design(interpretation)
    normalized_json = interpretation.request.model_dump_json()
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
        repository.conn.rollback()
        raced = repository.find_action(idempotency_key)
        if raced is not None and raced.action == "CREATE" and raced.intent_sha256 == intent_sha256:
            return repository.get(raced.request_id)
        raise ResearchRequestConflictError(
            "idempotency key is already bound to a different intent or subject"
        ) from None
    if mode is ResearchExecutionMode.AUTOMATIC and not ambiguities and design is not None:
        return advance_research_request(
            repository,
            request_id=record.request_id,
            idempotency_key=f"automatic:{record.request_id}:ready-for-authoring",
            now_utc=now_utc,
        )
    return record


def advance_research_request(
    repository: ResearchRequestRepository,
    *,
    request_id: str,
    idempotency_key: str,
    now_utc: str,
) -> ResearchRequestRecord:
    """Commit only the next valid checkpoint and never repeat interpretation."""

    existing = repository.find_action(idempotency_key)
    record = repository.get(request_id)
    intent_sha256 = _digest(
        _canonical({"action": "ADVANCE", "request_id": request_id, "from": record.stage.value})
    )
    if existing is not None:
        if existing.action == "ADVANCE" and existing.request_id == request_id:
            # The stored action is authoritative even though the request has since advanced,
            # so unchanged retries do not recompute an intent from newer mutable state.
            return record
        raise ResearchRequestConflictError(
            "idempotency key is already bound to a different intent or subject"
        )
    if record.stage is not ResearchRequestStage.REQUEST_VALIDATED:
        raise ResearchRequestConflictError(
            f"research request at {record.stage.value} cannot advance"
        )
    if record.design_json is None:
        raise ResearchRequestValidationError(
            "a validated strategy design is required before authoring"
        )
    design = StrategyDesign.model_validate_json(record.design_json)
    validate_strategy_design_for_registration(design)
    return repository.advance(
        record,
        stage=ResearchRequestStage.READY_FOR_AUTHORING,
        design_id=None,
        idempotency_key=idempotency_key,
        intent_sha256=intent_sha256,
        artifact_json=record.design_json,
        now_utc=now_utc,
    )


__all__ = ["advance_research_request", "create_research_request"]
