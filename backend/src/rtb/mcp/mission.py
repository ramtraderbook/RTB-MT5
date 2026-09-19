"""MCP adapters for the additive unattended-mission admission surface."""
from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from datetime import UTC, datetime

from mcp import types
from pydantic import ValidationError

from rtb.api.models import CampaignCreateRequest
from rtb.campaign_creation import CampaignCreationRequest
from rtb.flow.models import StrategyDesign, StrategyRequest
from rtb.mcp.outcome import OK_CONTRACT_NOTE, with_ok
from rtb.mission import (
    MissionAction,
    MissionActionResult,
    MissionAuthorization,
    MissionAutomaticCoordinator,
    MissionBundle,
    MissionCoordinator,
    MissionPendingAction,
    MissionRecord,
    MissionResultKind,
    MissionState,
)
from rtb.requests.models import ResearchExecutionMode


def mission_tool_definitions(conn, now_fn):
    def emit(value):
        return [types.TextContent(type="text", text=json.dumps(with_ok(value), default=str))]

    def fail(exc):
        return emit({"status": "error", "error": type(exc).__name__, "message": str(exc)})

    def coordinator() -> MissionCoordinator:
        return MissionCoordinator(conn, now_fn=lambda: _as_datetime(now_fn()))

    def mission_payload(value):
        payload = _mission_payload(value)
        if not isinstance(value, MissionRecord):
            return payload
        try:
            service = coordinator()
            payload["native_pipeline_evidence_sha256"] = (
                service.native_pipeline_evidence_sha256(value.mission_id)
            )
        except ValueError:
            pass
        return payload

    def preview(_connection, arguments):
        try:
            bundle = _bundle(arguments["bundle"])
            return emit(mission_payload(coordinator().preview_bundle(bundle)))
        except (KeyError, ValidationError, ValueError) as exc:
            return fail(exc)

    def authorize(_connection, arguments):
        try:
            authority = MissionAuthorization.model_validate(arguments["authorization"])
            bundle = _bundle(arguments["bundle"])
            previewed = coordinator().preview_bundle(bundle)
            mission, campaign, request = coordinator().admit_bundle(bundle, previewed, authority)
            return emit({
                "mission": mission_payload(mission),
                "campaign_id": campaign.campaign_id,
                "campaign_row_id": campaign.id,
                "request_id": request.request_id,
            })
        except (KeyError, ValidationError, ValueError) as exc:
            return fail(exc)

    def operate(action):
        def handler(_connection, arguments):
            try:
                mission_id = _mission_id(arguments)
                if action == "progress":
                    value = coordinator().progress(mission_id)
                else:
                    value = coordinator().reconcile(mission_id)
                return emit(mission_payload(value))
            except (KeyError, ValueError) as exc:
                return fail(exc)

        return handler

    def pull_pending(_connection, arguments):
        try:
            mission_id = _mission_id(arguments)
            service = coordinator()
            record = service.progress(mission_id)
            if record.state is MissionState.AUTHORIZED:
                record = service._create(mission_id)
            automatic = MissionAutomaticCoordinator(service, _NoopAdapter())
            action = automatic._next_action(record)
            if record.state is MissionState.ACTIVE and action is None:
                record = service.derive_native_outcome(mission_id)
            if record.state is not MissionState.ACTIVE or action is None:
                return emit({"pending": None, "mission": mission_payload(record)})
            return emit({"pending": _mission_payload(automatic._persist_next(record, action))})
        except (KeyError, ValueError) as exc:
            return fail(exc)

    def submit_result(_connection, arguments):
        try:
            service = coordinator()
            pending = MissionPendingAction(
                _mission_id(arguments), str(arguments["mission_digest"]),
                MissionAction(arguments["action"]), str(arguments["readiness"]),
                str(arguments["effect_id"]), str(arguments["intent_sha256"]),
            )
            result = MissionActionResult(
                pending.mission_id, pending.mission_digest, pending.action, pending.effect_id,
                pending.intent_sha256, str(arguments["result_sha256"]),
                MissionResultKind(arguments["result_kind"]),
                str(arguments.get("evidence_sha256", "")),
                str(arguments.get("evidence_kind", "")),
            )
            if pending.action is MissionAction.PIPELINE_ADMITTED:
                if (
                    result.kind is not MissionResultKind.ACCEPTED
                    or result.evidence_kind != "native_pipeline_evidence"
                ):
                    raise ValueError(
                        "pipeline submission requires persisted native pipeline evidence"
                    )
                service.require_native_pipeline_evidence(pending.mission_id, result.evidence_sha256)
                # The provider result only acknowledges delivery of this request;
                # native facts below determine the mission outcome.
                result = MissionActionResult(
                    result.mission_id, result.mission_digest, result.action, result.effect_id,
                    result.intent_sha256, result.result_sha256, result.kind,
                    result.evidence_sha256, "pipeline_admission",
                )
            MissionAutomaticCoordinator._validate_result(pending, result)
            service.acknowledge_effect(
                pending.mission_id, pending.effect_id, result.result_sha256,
                result_kind=result.kind.value,
            )
            if result.kind is MissionResultKind.ACCEPTED:
                advanced = service.advance(
                    pending.mission_id, pending.action, effect_id=pending.effect_id
                )
                if pending.action is MissionAction.PIPELINE_ADMITTED:
                    advanced = service.derive_native_outcome(pending.mission_id)
                return emit(mission_payload(advanced))
            return emit(
                mission_payload(service.require_decision(pending.mission_id, pending.effect_id))
            )
        except (KeyError, ValueError) as exc:
            return fail(exc)

    bundle_schema = {
        "type": "object",
        "description": (
            "Full MissionBundle: campaign, strategy_request, strategy_design, instruction, "
            "assumptions, ambiguities, idempotency_key, and optional mode."
        ),
        "required": [
            "campaign", "strategy_request", "strategy_design", "instruction", "idempotency_key"
        ],
        "properties": {
            "campaign": {"type": "object"},
            "strategy_request": {"type": "object"},
            "strategy_design": {"type": "object"},
            "instruction": {"type": "string"},
            "assumptions": {"type": "array", "items": {"type": "string"}},
            "ambiguities": {"type": "array", "items": {"type": "string"}},
            "idempotency_key": {"type": "string"},
            "mode": {"enum": ["AUTOMATIC", "STAGED"]},
        },
        "additionalProperties": False,
    }

    def tool(name, description, properties, required, handler):
        return (
            types.Tool(
                name=name,
                description=description + OK_CONTRACT_NOTE,
                inputSchema={
                    "type": "object",
                    "properties": properties,
                    "required": required,
                },
            ),
            handler,
        )

    return (
        tool(
            "get_unattended_mission_progress",
            "Read persisted mission progress; it never dispatches or measures.",
            {"mission_id": {"type": "string"}},
            ["mission_id"],
            operate("progress"),
        ),
        tool(
            "preview_unattended_mission",
            "Perform a zero-write prospective admission preview; PREVIEWED never "
            "claims a measured result.",
            {"bundle": bundle_schema},
            ["bundle"],
            preview,
        ),
        tool(
            "authorize_unattended_mission",
            "Persist immutable initial unattended authority for one exact preview digest.",
            {"bundle": bundle_schema, "authorization": {"type": "object"}},
            ["bundle", "authorization"],
            authorize,
        ),
        tool(
            "pull_unattended_mission_action",
            "Discover and claim the next typed external action. The result must echo every "
            "binding and include result_sha256 plus content-bound evidence fields.",
            {"mission_id": {"type": "string"}},
            ["mission_id"],
            pull_pending,
        ),
        tool(
            "submit_unattended_mission_result",
            "Submit a bound provider-neutral result for a claimed action; it never embeds an LLM.",
            {
                "mission_id": {"type": "string"}, "mission_digest": {"type": "string"},
                "action": {"type": "string"}, "effect_id": {"type": "string"},
                "intent_sha256": {"type": "string"}, "readiness": {"type": "string"},
                "result_sha256": {
                    "type": "string", "description": "SHA-256 of provider result bytes"
                },
                "result_kind": {"enum": [item.value for item in MissionResultKind]},
                "evidence_sha256": {"type": "string", "description": "SHA-256 of action evidence"},
                "evidence_kind": {"type": "string"},
            },
            [
                "mission_id", "mission_digest", "action", "effect_id", "intent_sha256",
                "readiness", "result_sha256", "result_kind",
            ],
            submit_result,
        ),
        tool(
            "reconcile_unattended_mission",
            "Resolve pending mission effect state without dispatching a duplicate effect.",
            {"mission_id": {"type": "string"}},
            ["mission_id"],
            operate("reconcile"),
        ),
    )


class _NoopAdapter:
    def execute(self, pending):  # pragma: no cover - pull never executes an adapter
        raise AssertionError(f"unexpected execution of {pending.effect_id}")


def _bundle(value: object) -> MissionBundle:
    if not isinstance(value, dict):
        raise ValueError("bundle must be an object")
    campaign_body = CampaignCreateRequest.model_validate(value["campaign"])
    campaign = CampaignCreationRequest(
        campaign_id=campaign_body.campaign_id,
        spec=campaign_body.spec,
        limits=campaign_body.limits,
        train_start_utc=campaign_body.train_start_utc,
        train_end_utc=campaign_body.train_end_utc,
        validation_start_utc=campaign_body.validation_start_utc,
        validation_end_utc=campaign_body.validation_end_utc,
        oos_start_utc=campaign_body.oos_start_utc,
        oos_end_utc=campaign_body.oos_end_utc,
        robustness_config=campaign_body.robustness_config,
        execution_profile_id=campaign_body.execution_profile_id,
        screening_opt_in=campaign_body.screening_opt_in,
        real_tick_admission_policy=campaign_body.real_tick_admission_policy,
        oos_promotion_policy=campaign_body.oos_promotion_policy,
        execution_fidelity=campaign_body.execution_fidelity,
        symbol=campaign_body.symbol,
        timeframe=campaign_body.timeframe,
    )
    return MissionBundle(
        campaign=campaign,
        strategy_request=StrategyRequest.model_validate(value["strategy_request"]),
        strategy_design=StrategyDesign.model_validate(value["strategy_design"]),
        instruction=str(value["instruction"]),
        assumptions=tuple(value.get("assumptions", ())),
        ambiguities=tuple(value.get("ambiguities", ())),
        idempotency_key=str(value["idempotency_key"]),
        mode=ResearchExecutionMode(value.get("mode", "AUTOMATIC")),
    )


def _mission_id(arguments):
    mission_id = arguments.get("mission_id")
    if not isinstance(mission_id, str) or not mission_id:
        raise ValueError("mission_id must be a non-empty string")
    return mission_id


def _as_datetime(value):
    if isinstance(value, datetime):
        return value.astimezone(UTC)
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def _mission_payload(value):
    if is_dataclass(value):
        return asdict(value)
    return value
