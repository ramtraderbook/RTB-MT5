"""MCP adapter for the explicit audited professional-claim release operation."""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import asdict, dataclass

from mcp import types

from rtb.mcp.outcome import with_ok
from rtb.operator_jobs.professional_claim_recovery import (
    release_execution_claim_for_proven_dead_operator_job,
)


@dataclass(frozen=True, slots=True)
class ProfessionalClaimRecoveryContext:
    conn: sqlite3.Connection
    owner_exists: Callable[[str], bool]
    now_fn: Callable[[], str]


def build_professional_claim_recovery_tool(context: ProfessionalClaimRecoveryContext):
    tool = types.Tool(
        name="release_professional_attempt_claim",
        description=(
            "Release one proven-dead professional execution claim with immutable "
            "audit evidence."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "attempt_id": {"type": "string"},
                "operator_job_id": {"type": "string"},
                "actor": {"type": "string"},
                "idempotency_key": {"type": "string"},
            },
            "required": ["attempt_id", "operator_job_id", "actor", "idempotency_key"],
        },
    )

    def handler(_connection: object, arguments: dict[str, object]) -> list[types.TextContent]:
        try:
            values = {
                name: arguments.get(name)
                for name in ("attempt_id", "operator_job_id", "actor", "idempotency_key")
            }
            if not all(isinstance(value, str) and value for value in values.values()):
                raise ValueError(
                    "attempt_id, operator_job_id, actor, and idempotency_key are required"
                )
            result = release_execution_claim_for_proven_dead_operator_job(
                context.conn,
                owner_exists=context.owner_exists,
                now_fn=context.now_fn,
                **values,  # type: ignore[arg-type]
            )
            payload = {"status": "released", "ok": True, **asdict(result)}
        except (ValueError, sqlite3.Error) as exc:
            payload = {
                "status": "error",
                "error": type(exc).__name__,
                "message": str(exc),
            }
        return [types.TextContent(type="text", text=json.dumps(with_ok(payload)))]

    return tool, handler
