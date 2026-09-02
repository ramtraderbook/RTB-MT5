"""Research-request MCP tools for terminal-owned strategy authoring."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple, cast

from mcp import types
from pydantic import ValidationError

from rtb.mcp.campaign_binding import BoundCampaign, CampaignBindingError
from rtb.mcp.outcome import OK_CONTRACT_NOTE, with_ok
from rtb.mcp.sqlite_errors import is_expected_sqlite_error
from rtb.mt5client.connection import MT5Connection
from rtb.requests import (
    ResearchExecutionMode,
    ResearchRequestError,
    ResearchRequestRecord,
    ResearchRequestRepository,
    ResearchRequestStage,
    advance_research_request,
    get_research_request,
    list_research_requests,
    submit_research_request,
)
from rtb.storage.errors import StorageError

__all__ = ["ResearchRequestContext", "build_request_tool_definitions"]

_Handler = Callable[[MT5Connection, dict[str, object]], list[types.TextContent]]


class _ToolDefinition(NamedTuple):
    tool: types.Tool
    handler: _Handler


@dataclass(frozen=True, slots=True)
class ResearchRequestContext:
    conn: sqlite3.Connection
    now_fn: Callable[[], str]
    campaign: BoundCampaign


def _text_result(payload: object) -> list[types.TextContent]:
    return [types.TextContent(type="text", text=json.dumps(with_ok(payload), default=str))]


def _error_result(exc: Exception) -> list[types.TextContent]:
    return _text_result({"status": "error", "error": type(exc).__name__, "message": str(exc)})


def _missing_argument_result(exc: KeyError) -> list[types.TextContent]:
    return _text_result(
        {
            "status": "error",
            "error": "MissingArgumentError",
            "message": f"missing required argument: {exc.args[0]!r}",
        }
    )


def _require(arguments: dict[str, object], names: tuple[str, ...]) -> None:
    for name in names:
        if name not in arguments:
            raise KeyError(name)


def _string_tuple(value: object, *, name: str) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{name} must be an array of strings")
    if any(not isinstance(item, str) for item in value):
        raise ValueError(f"{name} must be an array of strings")
    return tuple(value)


def _record_payload(
    repository: ResearchRequestRepository,
    record: ResearchRequestRecord,
    *,
    checkpoints: tuple[ResearchRequestStage, ...] | None = None,
) -> dict[str, object]:
    return {
        "request_id": record.request_id,
        "campaign_id": record.campaign_id,
        "original_instruction": record.original_instruction,
        "instruction_sha256": record.instruction_sha256,
        "request": json.loads(record.normalized_request_json),
        "design": json.loads(record.design_json) if record.design_json is not None else None,
        "assumptions": list(record.assumptions),
        "ambiguities": list(record.ambiguities),
        "provider_metadata": dict(record.provider_metadata),
        "mode": record.mode.value,
        "stage": record.stage.value,
        "design_id": record.design_id,
        "checkpoints": [
            stage.value
            for stage in (
                repository.checkpoints(record.request_id) if checkpoints is None else checkpoints
            )
        ],
        "created_at_utc": record.created_at_utc,
        "updated_at_utc": record.updated_at_utc,
    }


def _next_action(record: ResearchRequestRecord) -> dict[str, object]:
    if record.stage is ResearchRequestStage.CLARIFICATION_REQUIRED:
        return {
            "tool": None,
            "continue_immediately": False,
            "guidance": (
                "Resolve every material ambiguity in the terminal before submitting a new "
                "typed request. A design may be omitted only while material ambiguities remain."
            ),
        }
    if record.stage is ResearchRequestStage.REQUEST_VALIDATED:
        return {
            "tool": "advance_research_request",
            "continue_immediately": record.mode is ResearchExecutionMode.AUTOMATIC,
            "guidance": (
                "AUTOMATIC mode asks the terminal agent to call the next tool immediately; "
                "STAGED mode asks it to stop after this durable checkpoint. The server "
                "never calls it."
            ),
        }
    return {
        "tool": "register_strategy_design",
        "continue_immediately": record.mode is ResearchExecutionMode.AUTOMATIC,
        "arguments": {"request_id": record.request_id, "campaign_id": record.campaign_id},
        "guidance": (
            "Register the exact persisted design and include request_id for immutable "
            "attribution."
        ),
    }


def _success(
    repository: ResearchRequestRepository,
    record: ResearchRequestRecord,
    *,
    idempotency_key: str | None = None,
) -> list[types.TextContent]:
    checkpoints = (
        None
        if idempotency_key is None
        else repository.checkpoints_for_action(idempotency_key)
    )
    return _text_result(
        {
            "request": _record_payload(repository, record, checkpoints=checkpoints),
            "next_action": _next_action(record),
        }
    )


def _guarded(handler: _Handler) -> _Handler:
    def wrapped(connection: MT5Connection, arguments: dict[str, object]) -> list[types.TextContent]:
        try:
            return handler(connection, arguments)
        except KeyError as exc:
            return _missing_argument_result(exc)
        except (CampaignBindingError, ResearchRequestError, StorageError, ValidationError) as exc:
            return _error_result(exc)
        except sqlite3.DatabaseError as exc:
            if is_expected_sqlite_error(exc):
                return _error_result(exc)
            return _text_result(
                {
                    "status": "error",
                    "error": "DatabaseError",
                    "message": "database operation failed",
                }
            )
        except (TypeError, ValueError, AttributeError) as exc:
            return _error_result(exc)

    return wrapped


def _submit_handler(current_session: Callable[[], ResearchRequestContext]) -> _Handler:
    def handler(connection: MT5Connection, arguments: dict[str, object]) -> list[types.TextContent]:
        del connection
        ctx = current_session()
        _require(
            arguments,
            (
                "campaign_id",
                "instruction",
                "request",
                "assumptions",
                "ambiguities",
                "mode",
                "idempotency_key",
            ),
        )
        ctx.campaign.require_row_id(arguments["campaign_id"])
        assumptions = _string_tuple(arguments["assumptions"], name="assumptions")
        ambiguities = _string_tuple(arguments["ambiguities"], name="ambiguities")
        metadata = arguments.get("provider_metadata")
        record = submit_research_request(
            ResearchRequestRepository(ctx.conn),
            campaign_id=ctx.campaign.row_id,
            instruction=arguments["instruction"],
            mode=ResearchExecutionMode(arguments["mode"]),
            request=arguments["request"],
            design=arguments.get("design"),
            assumptions=assumptions,
            ambiguities=ambiguities,
            provider_metadata=metadata,
            idempotency_key=arguments["idempotency_key"],
            now_utc=ctx.now_fn(),
        )
        return _success(
            ResearchRequestRepository(ctx.conn),
            record,
            idempotency_key=cast(str, arguments["idempotency_key"]),
        )

    return _guarded(handler)


def _get_handler(current_session: Callable[[], ResearchRequestContext]) -> _Handler:
    def handler(connection: MT5Connection, arguments: dict[str, object]) -> list[types.TextContent]:
        del connection
        ctx = current_session()
        _require(arguments, ("campaign_id", "request_id"))
        ctx.campaign.require_row_id(arguments["campaign_id"])
        repository = ResearchRequestRepository(ctx.conn)
        return _success(
            repository,
            get_research_request(
                repository, campaign_id=ctx.campaign.row_id, request_id=arguments["request_id"]
            ),
        )

    return _guarded(handler)


def _list_handler(current_session: Callable[[], ResearchRequestContext]) -> _Handler:
    def handler(connection: MT5Connection, arguments: dict[str, object]) -> list[types.TextContent]:
        del connection
        ctx = current_session()
        _require(arguments, ("campaign_id",))
        ctx.campaign.require_row_id(arguments["campaign_id"])
        repository = ResearchRequestRepository(ctx.conn)
        return _text_result(
            {
                "requests": [
                    _record_payload(repository, record)
                    for record in list_research_requests(
                        repository, campaign_id=ctx.campaign.row_id
                    )
                ]
            }
        )

    return _guarded(handler)


def _advance_handler(current_session: Callable[[], ResearchRequestContext]) -> _Handler:
    def handler(connection: MT5Connection, arguments: dict[str, object]) -> list[types.TextContent]:
        del connection
        ctx = current_session()
        _require(arguments, ("campaign_id", "request_id", "design", "idempotency_key"))
        ctx.campaign.require_row_id(arguments["campaign_id"])
        repository = ResearchRequestRepository(ctx.conn)
        record = advance_research_request(
            repository,
            campaign_id=ctx.campaign.row_id,
            request_id=arguments["request_id"],
            design=arguments["design"],
            idempotency_key=arguments["idempotency_key"],
            now_utc=ctx.now_fn(),
        )
        return _success(
            repository,
            record,
            idempotency_key=cast(str, arguments["idempotency_key"]),
        )

    return _guarded(handler)


_OBJECT = {"type": "object"}
_CAMPAIGN = {"type": "integer", "description": "The launcher-bound campaign row id."}
_REQUEST_ID = {"type": "string"}


def build_request_tool_definitions(
    ctx: ResearchRequestContext | Callable[[], ResearchRequestContext],
) -> tuple[_ToolDefinition, ...]:
    """Expand AUTHOR_STRATEGY with request lifecycle tools; no provider is called."""
    current_session = ctx if callable(ctx) else lambda: ctx
    common = (
        "Research-only. The terminal/TUI LLM supplies typed artifacts and follows returned "
        "guidance; RTB-MT5 only validates and persists them. "
    )
    return (
        _ToolDefinition(
            types.Tool(
                name="submit_research_request",
                description=(
                    common
                    + "Persist an exact instruction and typed request. A validated design is "
                    "required when ambiguities is empty; omit it only while at least one "
                    "material ambiguity remains."
                    + OK_CONTRACT_NOTE
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "campaign_id": _CAMPAIGN,
                        "instruction": {"type": "string"},
                        "request": _OBJECT,
                        "design": {
                            "type": "object",
                            "description": (
                                "Validated StrategyDesign; required unless ambiguities contains "
                                "at least one unresolved material ambiguity."
                            ),
                        },
                        "assumptions": {"type": "array", "items": {"type": "string"}},
                        "ambiguities": {"type": "array", "items": {"type": "string"}},
                        "mode": {"type": "string", "enum": ["AUTOMATIC", "STAGED"]},
                        "provider_metadata": _OBJECT,
                        "idempotency_key": {"type": "string"},
                    },
                    "required": [
                        "campaign_id", "instruction", "request", "assumptions",
                        "ambiguities", "mode", "idempotency_key",
                    ],
                    "anyOf": [
                        {"required": ["design"]},
                        {"properties": {"ambiguities": {"minItems": 1}}},
                    ],
                },
            ),
            _submit_handler(current_session),
        ),
        _ToolDefinition(
            types.Tool(
                name="get_research_request",
                description=common + "Read one request in the bound campaign." + OK_CONTRACT_NOTE,
                inputSchema={
                    "type": "object",
                    "properties": {"campaign_id": _CAMPAIGN, "request_id": _REQUEST_ID},
                    "required": ["campaign_id", "request_id"],
                },
            ),
            _get_handler(current_session),
        ),
        _ToolDefinition(
            types.Tool(
                name="list_research_requests",
                description=common + "List requests in the bound campaign." + OK_CONTRACT_NOTE,
                inputSchema={
                    "type": "object",
                    "properties": {"campaign_id": _CAMPAIGN},
                    "required": ["campaign_id"],
                },
            ),
            _list_handler(current_session),
        ),
        _ToolDefinition(
            types.Tool(
                name="advance_research_request",
                description=(
                    common
                    + "Commit the next checkpoint for the exact submitted design."
                    + OK_CONTRACT_NOTE
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "campaign_id": _CAMPAIGN,
                        "request_id": _REQUEST_ID,
                        "design": _OBJECT,
                        "idempotency_key": {"type": "string"},
                    },
                    "required": ["campaign_id", "request_id", "design", "idempotency_key"],
                },
            ),
            _advance_handler(current_session),
        ),
    )
