"""Deterministic admission and progression for interpreted research requests."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping

from rtb.flow.errors import FlowError
from rtb.flow.models import StrategyDesign, StrategyRequest
from rtb.flow.validator import validate_strategy_design_for_registration
from rtb.requests.errors import (
    ResearchRequestConflictError,
    ResearchRequestValidationError,
    ResearchTargetRejectedError,
)
from rtb.requests.models import (
    ResearchExecutionMode,
    ResearchRequestAction,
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


def _advance_intent_sha256(*, request_id: str, campaign_id: int, design: object) -> str:
    """Digest one `ADVANCE` intent payload.

    `design` is the design OBJECT the digest is taken over: today's
    `StrategyDesign.model_dump(mode="json")` for a NEW attempt, or the raw
    persisted object of an already committed row when authenticating a commit
    written before a `StrategyDesign` field existed. It is never prose, and it
    is never a caller-supplied rewrite of a stored row.
    """
    return _digest(
        _canonical(
            {
                "action": "ADVANCE",
                "request_id": request_id,
                "campaign_id": campaign_id,
                "design": design,
            }
        )
    )


def _is_exact_committed_advance(
    committed: ResearchRequestAction | None,
    *,
    record: ResearchRequestRecord,
    stored_design: StrategyDesign,
    supplied_design: StrategyDesign,
    supplied_intent_sha256: str,
) -> bool:
    """Whether this call IS the exact replay of an already committed `ADVANCE`.

    TWO digests authenticate, and both bind the same identity: the action
    `ADVANCE`, THIS request, THIS campaign, and the key that names the commit.

    The FIRST is the digest this boundary computes today, over the caller's
    design re-serialised through the current `StrategyDesign`. That is the
    ordinary idempotent retry, unchanged.

    The SECOND authenticates a commit written before a `StrategyDesign` field
    existed. Real rows carry the proof: `declared_directions` is ABSENT from
    their `design_json`, while re-serialising that same row through today's
    model ADDS the key as `null` -- so the first digest can never match what the
    pre-field boundary wrote, and the retry was refused by the admission gate
    instead of replaying. The persisted RAW object reproduces that historical
    digest exactly.

    The second form is admitted ONLY while the supplied model is IDENTICAL to
    the model re-parsed from the immutable stored row, so the raw object is
    always the stored, write-once one: no caller can authenticate a raw digest
    with a design of their own. Nothing is re-persisted, migrated or rewritten,
    and no NEW attempt can reach either branch -- both require an `ADVANCE`
    already committed under this exact key.
    """
    if (
        committed is None
        or committed.action != "ADVANCE"
        or committed.request_id != record.request_id
        or committed.campaign_id != record.campaign_id
    ):
        return False
    if supplied_design.model_dump(mode="json") != stored_design.model_dump(mode="json"):
        return False
    if committed.intent_sha256 == supplied_intent_sha256:
        return True
    if record.design_json is None:
        return False
    return committed.intent_sha256 == _advance_intent_sha256(
        request_id=record.request_id,
        campaign_id=record.campaign_id,
        design=json.loads(record.design_json),
    )


def _create_intent(
    *,
    campaign_id: int,
    instruction: str,
    mode: str,
    request: object,
    design: object | None,
    assumptions: tuple[str, ...],
    ambiguities: tuple[str, ...],
    provider_metadata: Mapping[str, str],
) -> str:
    """Build the ONE canonical `CREATE` intent payload this boundary digests.

    Every caller states the same eight fields; only the SOURCE of `request` and
    `design` differs, and that difference is the whole point:

    - `submit` persists `model_dump_json()` and digests `json.loads(...)` of it
      -- the ordinary idempotent retry, byte-identical to before.
    - `_is_exact_committed_create` authenticates a commit written before a
      `StrategyDesign` field existed. It digests the RAW `json.loads(...)` of
      the stored columns for that case, because re-serialising such a row
      through today's model ADDS the missing field as an explicit `null` the
      original text never held, and the retry was then refused by the admission
      gate instead of replaying.

    The field list lives here and ONLY here: a payload stated twice is how the
    two digests of one action drift apart.
    """
    return _canonical(
        {
            "campaign_id": campaign_id,
            "instruction": instruction,
            "mode": mode,
            "request": request,
            "design": design,
            "assumptions": list(assumptions),
            "ambiguities": list(ambiguities),
            "provider_metadata": dict(provider_metadata),
        }
    )


def _is_exact_committed_create(
    committed: ResearchRequestAction | None,
    *,
    record: ResearchRequestRecord,
    campaign_id: int,
    instruction: str,
    mode: ResearchExecutionMode,
    request: StrategyRequest,
    design: StrategyDesign | None,
    assumptions: tuple[str, ...],
    ambiguities: tuple[str, ...],
    provider_metadata: Mapping[str, str],
) -> bool:
    """Whether this call IS the exact replay of an already committed `CREATE`.

    TWO digests authenticate, exactly as the `ADVANCE` pair does: the digest
    this boundary computes today over the caller's own models (the ordinary
    idempotent retry, unchanged), or the digest of the persisted RAW columns
    (a commit written before a `StrategyDesign` field existed -- real rows carry
    the proof, because `declared_directions` is ABSENT from their `design_json`
    while re-serialising that same row through today's model ADDS the key as
    `null`).

    The raw form is admitted ONLY while the caller's submission is already
    equal to the stored one, field by field: instruction, mode, request model,
    design model, assumptions, ambiguities and provider metadata. That guard is
    the whole safety of the second branch -- the raw digest is reconstructed
    from the STORED row, so without it any caller could present the key alone
    and read back a commit that names different content. No caller-supplied
    prose or model can authenticate it, nothing is re-persisted, migrated or
    rewritten, and no NEW submission can reach either branch: both require a
    `CREATE` already committed under this exact key, for THIS request row and
    THIS campaign.

    Every digest is taken AFTER those guards, so a submission this call is going
    to refuse anyway reaches the admission gate in the same order it always
    did.
    """
    if (
        committed is None
        or committed.action != "CREATE"
        or committed.request_id != record.request_id
        or committed.campaign_id != record.campaign_id
        or record.campaign_id != campaign_id
    ):
        return False
    if instruction != record.original_instruction:
        return False
    if mode != record.mode:
        return False
    if _canonical(list(assumptions)) != _canonical(list(record.assumptions)):
        return False
    if _canonical(list(ambiguities)) != _canonical(list(record.ambiguities)):
        return False
    if _canonical(dict(provider_metadata)) != _canonical(dict(record.provider_metadata)):
        return False
    if json.loads(request.model_dump_json()) != json.loads(record.normalized_request_json):
        return False
    stored_design = (
        StrategyDesign.model_validate_json(record.design_json)
        if record.design_json is not None
        else None
    )
    if (design is None) != (stored_design is None):
        return False
    if design is not None and stored_design is not None:
        if design.model_dump(mode="json") != stored_design.model_dump(mode="json"):
            return False
    supplied_intent_sha256 = _digest(
        _create_intent(
            campaign_id=campaign_id,
            instruction=instruction,
            mode=mode.value,
            request=json.loads(request.model_dump_json()),
            design=json.loads(design.model_dump_json()) if design is not None else None,
            assumptions=assumptions,
            ambiguities=ambiguities,
            provider_metadata=provider_metadata,
        )
    )
    if committed.intent_sha256 == supplied_intent_sha256:
        return True
    return committed.intent_sha256 == _digest(
        _create_intent(
            campaign_id=record.campaign_id,
            instruction=record.original_instruction,
            mode=record.mode.value,
            request=json.loads(record.normalized_request_json),
            design=json.loads(record.design_json) if record.design_json else None,
            assumptions=record.assumptions,
            ambiguities=record.ambiguities,
            provider_metadata=record.provider_metadata,
        )
    )


def _validated_for_registration(design: StrategyDesign) -> None:
    """Run the first-registration admission gate and type its refusal here.

    `rtb.flow`'s refusals are `FlowError`s, deliberately NOT `ValueError`s
    (see `rtb.flow.errors`), so a caller that only knows this boundary's own
    error vocabulary would otherwise have to catch an unrelated hierarchy --
    or, worse, let it escape untranslated. Both gates below (`submit` and
    `advance`) map it to the SAME `ResearchRequestValidationError` the MCP and
    mission surfaces already consume, preserving the original refusal text
    verbatim so an operator reads one sentence, not two.

    Raised BEFORE any write at either gate, so a refusal leaves no partial
    row and the corrected retry can reuse its idempotency key.

    TWO admissions are deliberately NOT gated: the exact replay of an already
    committed `CREATE`, and of an already committed `ADVANCE`. Neither branch
    writes a design, a checkpoint or an action -- both re-read a persisted
    outcome -- so re-admitting their immutable stored design would refuse a
    legitimate idempotent retry on records admitted before this gate existed.
    Every NEW submit and every NEW (or mismatched) advance still reaches this
    gate unchanged.
    """
    try:
        validate_strategy_design_for_registration(design)
    except FlowError as exc:
        raise ResearchRequestValidationError(str(exc)) from exc


def _validated_design(
    request: StrategyRequest, design: StrategyDesign | None
) -> StrategyDesign | None:
    if design is None:
        return None
    _validated_for_registration(design)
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
) -> ResearchRequestRecord:
    """Persist exact instruction and interpreted artifacts, idempotently.

    The one exception to admission at THIS boundary's gate is the exact replay
    of an already committed `CREATE` under this key, and it is checked BEFORE
    the gate for the reason `_is_exact_committed_create` documents: a replay
    writes nothing at all, so refusing it would refuse a legitimate idempotent
    retry of a commit this boundary itself already made. Every new, changed or
    foreign submission still passes the SAME checks in the SAME order --
    target, texts, campaign binding, admission gate, then the key conflict.
    """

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
    with transaction(repository.conn):
        existing = repository.find_action(idempotency_key)
        if existing is not None:
            if _is_exact_committed_create(
                existing,
                record=repository.get(existing.request_id),
                campaign_id=campaign_id,
                instruction=instruction,
                mode=mode,
                request=request,
                design=design,
                assumptions=assumptions,
                ambiguities=ambiguities,
                provider_metadata=dict(metadata),
            ):
                return repository.record_for_action(idempotency_key)
        design = _validated_design(request, design)
        if not ambiguities and design is None:
            raise ResearchRequestValidationError(
                "a validated strategy design is required when ambiguities is empty"
            )
        normalized_json = request.model_dump_json()
        design_json = design.model_dump_json() if design is not None else None
        intent_sha256 = _digest(
            _create_intent(
                campaign_id=campaign_id,
                instruction=instruction,
                mode=mode.value,
                request=json.loads(normalized_json),
                design=json.loads(design_json) if design_json else None,
                assumptions=assumptions,
                ambiguities=ambiguities,
                provider_metadata=dict(metadata),
            )
        )
        if existing is not None:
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
                return repository.record_for_action(idempotency_key)
            raise ResearchRequestConflictError(
                "idempotency key is already bound to a different intent or subject"
            ) from None
    return record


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
        intent_sha256 = _advance_intent_sha256(
            request_id=record.request_id,
            campaign_id=record.campaign_id,
            design=supplied_design.model_dump(mode="json"),
        )
        # EXACT committed replay, checked BEFORE the admission gate. The commit's
        # own key, action, request, campaign and design all have to identify this
        # call exactly, so this can only return an outcome the same call already
        # committed; a mismatched key, request or intent falls through to every
        # check below unchanged.
        # The read is hoisted, not added: `transaction()` holds `BEGIN
        # IMMEDIATE`, so the snapshot is the same one the conflict check below
        # used to take.
        committed = repository.find_action(idempotency_key)
        if _is_exact_committed_advance(
            committed,
            record=record,
            stored_design=stored_design,
            supplied_design=supplied_design,
            supplied_intent_sha256=intent_sha256,
        ):
            return repository.record_for_action(idempotency_key)
        _validated_for_registration(supplied_design)
        if supplied_design.model_dump(mode="json") != stored_design.model_dump(mode="json"):
            raise ResearchRequestValidationError(
                "strategy design differs from the immutable submitted design"
            )
        if committed is not None:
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
    "get_research_request",
    "list_research_requests",
    "submit_research_request",
]
