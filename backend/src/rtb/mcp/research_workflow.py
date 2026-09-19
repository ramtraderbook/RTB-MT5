"""Research-only MCP adapters for campaign creation and live binding."""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from mcp import types
from pydantic import ValidationError

from rtb.api.models import (
    CampaignCreateRequest,
    CampaignProfileCompatibilityRequest,
    CampaignResponse,
    StoredExecutionProfileResponse,
)
from rtb.campaign_creation import (
    CampaignCreationError,
    CampaignCreationRequest,
    CampaignProfileSelectionRequest,
    create_profile_bound_campaign,
    selectable_execution_profiles,
)
from rtb.mcp.outcome import OK_CONTRACT_NOTE, with_ok
from rtb.mcp.session import (
    LiveResearchSession,
    LiveResearchSessionRef,
    ResearchSessionInfrastructure,
    build_live_research_session,
)
from rtb.mission import MissionCoordinator
from rtb.operator_jobs.admission import (
    CandidateDriveRequest,
    OperatorJobAdmissionError,
    admit_candidate_drive,
)
from rtb.operator_jobs.projections import operator_job_progress_projection
from rtb.operator_jobs.supervisor import launch_job
from rtb.orchestrator.screening import screening_review_document
from rtb.registry.loader import TerminalRegistry
from rtb.reports_root import DEFAULT_REPORT_BASE_URL
from rtb.research_binding import write_binding
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateRepository,
    ExecutionProfileSelectionError,
)


@dataclass(frozen=True, slots=True)
class ResearchWorkflowContext:
    conn: sqlite3.Connection
    now_fn: Callable[[], str | datetime]
    live_session: LiveResearchSessionRef[LiveResearchSession | None] | None = None
    session_infrastructure: ResearchSessionInfrastructure | None = None
    binding_path: Path | None = None
    registry: TerminalRegistry | None = None
    db_path: Path | None = None
    registry_path: Path | None = None
    pipeline_profile_root: Path | None = None
    launch_fn: Callable[[Path, str, tuple[str, ...]], None] = launch_job


class ResearchWorkflowContextMissingError(RuntimeError):
    """Research workflow capabilities were granted without their shared authority."""


class ResearchWorkflowToolDefinition(NamedTuple):
    tool: types.Tool
    handler: Callable[[object, dict[str, object]], list[types.TextContent]]


def _text(payload: object) -> list[types.TextContent]:
    return [types.TextContent(type="text", text=json.dumps(with_ok(payload), default=str))]


def _error(exc: Exception) -> list[types.TextContent]:
    return _text({"status": "error", "error": type(exc).__name__, "message": str(exc)})


def _require_context(context: ResearchWorkflowContext | None) -> ResearchWorkflowContext:
    if context is None:
        raise ResearchWorkflowContextMissingError(
            "research workflow context is required; refusing to expose campaign authority "
            "without it"
        )
    return context


def _list_profiles_handler(context: ResearchWorkflowContext | None):
    def handler(_connection: object, arguments: dict[str, object]) -> list[types.TextContent]:
        try:
            request = CampaignProfileCompatibilityRequest.model_validate(arguments)
            profiles = selectable_execution_profiles(
                _require_context(context).conn,
                CampaignProfileSelectionRequest(
                    symbol=request.symbol,
                    timeframe=request.timeframe,
                    limits=request.limits,
                    train_start_utc=request.train_start_utc,
                    train_end_utc=request.train_end_utc,
                    validation_start_utc=request.validation_start_utc,
                    validation_end_utc=request.validation_end_utc,
                    oos_start_utc=request.oos_start_utc,
                    oos_end_utc=request.oos_end_utc,
                    robustness_config=request.robustness_config,
                ),
            )
            return _text(
                [
                    StoredExecutionProfileResponse.from_projection(item).model_dump()
                    for item in profiles
                ]
            )
        except (CampaignCreationError, ValidationError, ValueError) as exc:
            return _error(exc)

    return handler


def _create_campaign_handler(context: ResearchWorkflowContext | None):
    def handler(_connection: object, arguments: dict[str, object]) -> list[types.TextContent]:
        if "screening_opt_in" not in arguments:
            return _error(ValueError("screening_opt_in must be explicitly present"))
        if not isinstance(arguments["screening_opt_in"], bool):
            return _error(ValueError("screening_opt_in must be a boolean"))
        try:
            request = CampaignCreateRequest.model_validate(arguments)
            ctx = _require_context(context)
            campaign = create_profile_bound_campaign(
                    ctx.conn,
                    CampaignCreationRequest(
                        campaign_id=request.campaign_id,
                        spec=request.spec,
                        limits=request.limits,
                        train_start_utc=request.train_start_utc,
                        train_end_utc=request.train_end_utc,
                        validation_start_utc=request.validation_start_utc,
                        validation_end_utc=request.validation_end_utc,
                        oos_start_utc=request.oos_start_utc,
                        oos_end_utc=request.oos_end_utc,
                        robustness_config=request.robustness_config,
                        execution_profile_id=request.execution_profile_id,
                        screening_opt_in=request.screening_opt_in,
                        real_tick_admission_policy=request.real_tick_admission_policy,
                        execution_fidelity=request.execution_fidelity,
                        oos_promotion_policy=request.oos_promotion_policy,
                        symbol=request.symbol,
                        timeframe=request.timeframe,
                    ),
                    now_fn=ctx.now_fn,
                )
            return _text(
                CampaignResponse.from_campaign(
                    campaign,
                    activated=False,
                    real_tick_admission_policy=request.real_tick_admission_policy,
                ).model_dump()
            )
        except (
            CampaignCreationError,
            ExecutionProfileSelectionError,
            ValidationError,
            ValueError,
        ) as exc:
            return _error(exc)

    return handler


def _progress_handler(context: ResearchWorkflowContext | None):
    def handler(_connection: object, arguments: dict[str, object]) -> list[types.TextContent]:
        try:
            job_id = arguments.get("job_id")
            if not isinstance(job_id, str) or not job_id:
                raise ValueError("job_id must be a non-empty operator job id")
            payload = operator_job_progress_projection(_require_context(context).conn, job_id)
            payload["report_index_url"] = (
                    DEFAULT_REPORT_BASE_URL.rstrip("/") + "/reports/index.html"
                )
            return _text(payload)
        except (KeyError, ValueError) as exc:
            return _error(exc)
    return handler


def _review_handler(context: ResearchWorkflowContext | None):
    def handler(_connection: object, arguments: dict[str, object]) -> list[types.TextContent]:
        try:
            candidate_id = arguments.get("candidate_id")
            if not isinstance(candidate_id, str) or not candidate_id:
                raise ValueError("candidate_id must be a non-empty public candidate id")
            ctx = _require_context(context)
            candidate = CandidateRepository(ctx.conn).get(candidate_id)
            campaign = CampaignRepository(ctx.conn).get_by_row_id(candidate.campaign_id)
            document = screening_review_document(
                ctx.conn, candidate, campaign, DEFAULT_REPORT_BASE_URL
            )
            payload = {
                **document,
                "report_index_url": (
                    DEFAULT_REPORT_BASE_URL.rstrip("/") + "/reports/index.html"
                ),
            }
            return _text(payload)
        except (KeyError, ValueError) as exc:
            return _error(exc)

    return handler


def _decision_handler(context: ResearchWorkflowContext | None):
    def handler(_connection: object, arguments: dict[str, object]) -> list[types.TextContent]:
        try:
            candidate_id = arguments.get("candidate_id")
            decision = arguments.get("decision")
            actor = arguments.get("actor")
            if not isinstance(candidate_id, str) or not candidate_id:
                raise ValueError("candidate_id must be a non-empty public candidate id")
            if decision not in {"continue", "reject"}:
                raise ValueError("decision must be continue or reject")
            if not isinstance(actor, str) or not actor.strip():
                raise ValueError("actor must name a non-empty HUMAN operator")
            ctx = _require_context(context)
            candidate = CandidateRepository(ctx.conn).get(candidate_id)
            campaign = CampaignRepository(ctx.conn).get_by_row_id(candidate.campaign_id)
            now = ctx.now_fn()
            recorded_at_utc = now.isoformat() if isinstance(now, datetime) else now
            if recorded_at_utc.endswith("+00:00"):
                recorded_at_utc = recorded_at_utc[:-6] + "Z"
            recorded = MissionCoordinator(ctx.conn).record_screening_decision(
                candidate_id=candidate.id, campaign_id=campaign.id, decision=decision,
                actor=actor, recorded_at_utc=recorded_at_utc,
            )
            return _text({
                "candidate_id": candidate.candidate_id,
                "decision": recorded.decision,
                "actor": recorded.actor,
                "recorded_at_utc": recorded.recorded_at_utc,
                "disposition": "resumable" if recorded.decision == "continue" else "rejected",
            })
        except (KeyError, ValueError) as exc:
            return _error(exc)

    return handler


def _grant_post_screening_final_oos_handler(context: ResearchWorkflowContext | None):
    def handler(_connection: object, arguments: dict[str, object]) -> list[types.TextContent]:
        try:
            mission_id = arguments.get("mission_id")
            candidate_id = arguments.get("candidate_id")
            actor = arguments.get("actor")
            grant_id = arguments.get("idempotency_key")
            if not isinstance(mission_id, str) or not mission_id:
                raise ValueError("mission_id must be a non-empty mission id")
            if not isinstance(candidate_id, str) or not candidate_id:
                raise ValueError("candidate_id must be a non-empty public candidate id")
            if not isinstance(actor, str) or not actor.strip():
                raise ValueError("actor must name a non-empty HUMAN operator")
            if not isinstance(grant_id, str) or not grant_id:
                raise ValueError("idempotency_key must be a non-empty grant identity")
            ctx = _require_context(context)
            candidate = CandidateRepository(ctx.conn).get(candidate_id)
            campaign = CampaignRepository(ctx.conn).get_by_row_id(candidate.campaign_id)
            now = ctx.now_fn()
            if not isinstance(now, datetime):
                now = datetime.fromisoformat(now.replace("Z", "+00:00"))
            coordinator = MissionCoordinator(ctx.conn, now_fn=lambda: now)
            outcome = coordinator.grant_post_screening_final_oos(
                mission_id, campaign_id=campaign.id, candidate_id=candidate.id,
                grant_id=grant_id, actor=actor,
            )
            return _text({
                "mission_id": mission_id, "candidate_id": candidate.candidate_id,
                "actor": actor, "idempotency_key": grant_id, "outcome": outcome,
            })
        except (KeyError, ValueError) as exc:
            return _error(exc)

    return handler


def _drive_handler(context: ResearchWorkflowContext | None):
    def handler(_connection: object, arguments: dict[str, object]) -> list[types.TextContent]:
        try:
            candidate_id = arguments.get("candidate_id")
            terminal_id, profile, confirmed = (arguments.get("terminal_id"), arguments.get("profile"), arguments.get("oos_spend_confirmed"))  # noqa: E501
            if not isinstance(candidate_id, str) or not candidate_id:
                raise ValueError("candidate_id must be a non-empty public candidate id")
            if not isinstance(terminal_id, str) or not isinstance(profile, str) or not isinstance(confirmed, bool):  # noqa: E501
                raise ValueError("terminal_id, profile, and explicit oos_spend_confirmed are required")  # noqa: E501
            ctx = _require_context(context)
            if any(item is None for item in (ctx.registry, ctx.db_path, ctx.registry_path, ctx.pipeline_profile_root)):  # noqa: E501
                raise ResearchWorkflowContextMissingError("drive_candidate requires durable admission infrastructure")  # noqa: E501
            workspace_root = arguments.get("workspace_root")
            if workspace_root is not None and not isinstance(workspace_root, str):
                raise ValueError("workspace_root must be a string")
            if workspace_root is None and ctx.session_infrastructure is not None:
                workspace_root = str(ctx.session_infrastructure.workspace_root)
            key = arguments.get("idempotency_key")
            mission_id = arguments.get("mission_id")
            if mission_id is not None and not isinstance(mission_id, str):
                raise ValueError("mission_id must be a string")
            job = admit_candidate_drive(ctx.conn, candidate_id, CandidateDriveRequest(
                terminal_id=terminal_id, profile=profile, oos_spend_confirmed=confirmed,
                idempotency_key=key if isinstance(key, str) else None,
                workspace_root=workspace_root, mission_id=mission_id,
            ), registry=ctx.registry, db_path=ctx.db_path, registry_path=ctx.registry_path, pipeline_profile_root=ctx.pipeline_profile_root, launch=ctx.launch_fn)  # noqa: E501
            return _text({"job_id": job.id, "state": job.state, "candidate_id": job.candidate_public_id})  # noqa: E501
        except (OperatorJobAdmissionError, KeyError, ValueError) as exc:
            return _error(exc)
    return handler

def _bind_campaign_handler(context: ResearchWorkflowContext | None):
    """Build, validate, persist, and only then publish one complete live bundle."""

    def handler(_connection: object, arguments: dict[str, object]) -> list[types.TextContent]:
        try:
            campaign_id = arguments["campaign_id"]
            if not isinstance(campaign_id, str) or not campaign_id:
                raise ValueError("campaign_id must be a non-empty public campaign id")
            ctx = _require_context(context)
            if (
                ctx.live_session is None
                or ctx.session_infrastructure is None
                or ctx.binding_path is None
            ):
                raise ResearchWorkflowContextMissingError(
                    "bind_campaign requires the live research session infrastructure"
                )
            current = ctx.live_session.current()
            campaign = CampaignRepository(ctx.conn).get(campaign_id)
            if current is None:
                min_trades = arguments.get("min_trades")
                staging_root = arguments.get("staging_root")
                if not isinstance(min_trades, int) or min_trades < 1:
                    raise ValueError("an unbound session requires min_trades as a positive integer")
                if not isinstance(staging_root, str) or not staging_root:
                    raise ValueError("an unbound session requires a non-empty staging_root")
            else:
                min_trades = current.values.min_trades
                staging_root = current.values.staging_root
            candidate = build_live_research_session(
                ctx.session_infrastructure,
                campaign,
                min_trades=min_trades,
                staging_root=staging_root,
            )
            response = _text(
                {
                    "campaign_id": candidate.binding.public_id,
                    "symbol": candidate.values.symbol,
                    "period": candidate.values.period,
                    "from_date": candidate.values.from_date,
                    "to_date": candidate.values.to_date,
                }
            )
            # write_binding is an atomic validated replace.  No fallible work follows
            # this call before the single in-memory reference assignment.
            write_binding(ctx.binding_path, candidate.values.as_file_values())
            ctx.live_session.publish(candidate)
            return response
        except (
            KeyError,
            OSError,
            ValueError,
            CampaignCreationError,
            ExecutionProfileSelectionError,
        ) as exc:
            return _error(exc)

    return handler


def build_research_workflow_tool_definitions(
    context: ResearchWorkflowContext | None,
) -> tuple[ResearchWorkflowToolDefinition, ...]:
    profile = {
        "symbol": {"type": "string"}, "timeframe": {"type": "string"},
        "limits": {"type": "object"}, "train_start_utc": {"type": "string"},
        "train_end_utc": {"type": "string"}, "validation_start_utc": {"type": "string"},
        "validation_end_utc": {"type": "string"}, "oos_start_utc": {"type": "string"},
        "oos_end_utc": {"type": "string"}, "robustness_config": {"type": "object"},
    }
    creation = {
        **profile, "campaign_id": {"type": "string"}, "spec": {"type": "object"},
        "execution_profile_id": {"type": "integer"}, "screening_opt_in": {"type": "boolean"},
        "execution_fidelity": {"type": "object"},
        "real_tick_admission_policy": {"enum": ["legacy-unspecified", "real-ticks-only"]},
    }
    return (
        ResearchWorkflowToolDefinition(
            types.Tool(
                name="list_selectable_execution_profiles",
                description=(
                    "List only READY/selectable execution profiles for the exact requested windows."
                    + OK_CONTRACT_NOTE
                ),
                inputSchema={"type": "object", "properties": profile, "required": list(profile)},
            ),
            _list_profiles_handler(context),
        ),
        ResearchWorkflowToolDefinition(
            types.Tool(
                name="get_operator_job_progress",
                description="Return persisted operator-job progress with no reconciliation, filesystem, process, or mutation activity." + OK_CONTRACT_NOTE,  # noqa: E501
                inputSchema={"type": "object", "properties": {"job_id": {"type": "string"}}, "required": ["job_id"]},  # noqa: E501
            ),
            _progress_handler(context),
        ),
        ResearchWorkflowToolDefinition(
            types.Tool(
                name="get_screening_review",
                description="Return only the persisted screening review and truthful available report links; it never measures, reconciles, mutates, or dispatches." + OK_CONTRACT_NOTE,  # noqa: E501
                inputSchema={"type": "object", "properties": {"candidate_id": {"type": "string"}}, "required": ["candidate_id"]},  # noqa: E501
            ),
            _review_handler(context),
        ),
        ResearchWorkflowToolDefinition(
            types.Tool(
                name="record_screening_decision",
                description="Record one immutable screening decision. actor names the HUMAN operator and must never be invented, inferred, or substituted; decision must be continue or reject and recording dispatches no work." + OK_CONTRACT_NOTE,  # noqa: E501
                inputSchema={"type": "object", "properties": {"candidate_id": {"type": "string"}, "decision": {"enum": ["continue", "reject"]}, "actor": {"type": "string"}}, "required": ["candidate_id", "decision", "actor"]},  # noqa: E501
            ),
            _decision_handler(context),
        ),
        ResearchWorkflowToolDefinition(
            types.Tool(
                name="grant_post_screening_final_oos",
                description="Append one actor-attributed final-OOS authorization for the exact mission candidate after persisted screening continue. The immutable original mission authority is never changed; exact idempotency_key replays only the same grant." + OK_CONTRACT_NOTE,  # noqa: E501
                inputSchema={"type": "object", "properties": {"mission_id": {"type": "string"}, "candidate_id": {"type": "string"}, "actor": {"type": "string"}, "idempotency_key": {"type": "string"}}, "required": ["mission_id", "candidate_id", "actor", "idempotency_key"]},  # noqa: E501
            ),
            _grant_post_screening_final_oos_handler(context),
        ),
        ResearchWorkflowToolDefinition(
            types.Tool(
                name="create_campaign",
                description=(
                    "Create a profile-bound campaign. screening_opt_in is write-once; "
                    "correction requires a new campaign. Robustness axes are forever pinned "
                    "at creation; OOS windows are past-only. Every new campaign atomically "
                    "pins canonical funnel-v1 when execution_fidelity is omitted; explicit null, "
                    "malformed data, or a conflicting policy is refused."
                    + OK_CONTRACT_NOTE
                ),
                inputSchema={
                    "type": "object",
                    "properties": creation,
                    "required": [
                        "campaign_id", "spec", "limits", "train_start_utc", "train_end_utc",
                        "validation_start_utc", "validation_end_utc", "oos_start_utc",
                        "oos_end_utc", "robustness_config", "execution_profile_id",
                        "screening_opt_in",
                    ],
                },
            ),
            _create_campaign_handler(context),
        ),
        ResearchWorkflowToolDefinition(
            types.Tool(
                name="drive_candidate",
                description="Submit one durable candidate drive. oos_spend_confirmed=false runs eligible pre-OOS work and pauses before the holdout. Resume with true only after the HUMAN operator explicitly authorizes the single OOS look. Consent must never be inferred, including from screening continuation." + OK_CONTRACT_NOTE,  # noqa: E501
                inputSchema={"type": "object", "properties": {"candidate_id": {"type": "string"}, "terminal_id": {"type": "string"}, "profile": {"type": "string"}, "oos_spend_confirmed": {"type": "boolean"}, "workspace_root": {"type": "string"}, "idempotency_key": {"type": "string"}, "mission_id": {"type": "string"}}, "required": ["candidate_id", "terminal_id", "profile", "oos_spend_confirmed"]},  # noqa: E501
            ),
            _drive_handler(context),
        ),
        ResearchWorkflowToolDefinition(
            types.Tool(
                name="bind_campaign",
                description=(
                    "Atomically bind an existing campaign to this open research session. It "
                    "validates every campaign-coupled context, atomically persists the binding, "
                    "then publishes the complete session bundle."
                    + OK_CONTRACT_NOTE
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "campaign_id": {"type": "string"},
                        "min_trades": {
                            "type": "integer", "minimum": 1,
                            "description": (
                                "Required for an initially unbound session; ignored after binding."
                            ),
                        },
                        "staging_root": {
                            "type": "string",
                            "description": (
                                "Required for an initially unbound session; ignored after binding."
                            ),
                        },
                    },
                    "required": ["campaign_id"],
                },
            ),
            _bind_campaign_handler(context),
        ),
    )


__all__ = [
    "ResearchWorkflowContext",
    "ResearchWorkflowContextMissingError",
    "build_research_workflow_tool_definitions",
]
