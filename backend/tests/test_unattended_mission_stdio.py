"""Real-process MCP stdio acceptance coverage for unattended missions.

Proof boundary: this exercises a fresh Python process, stdio, MCP framing, the
production ``RtbMcpServer``/``_serve`` transport, mission adapters, and SQLite
storage. Its external MT5 connection, compiler, and tester boundaries are fake;
it proves no broker data, profitability, generated MQL5 behavior, MT5, Model4,
or out-of-sample behavior.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from rtb.flow.models import Direction, StrategyRequest
from rtb.storage import db
from tests.helpers.unattended_mission_stdio_server import HELPER_MARKER
from tests.test_api_operator_workflow import _campaign_body, _seed_ready_execution_profile
from tests.test_production_path_integration import _design

_REQUEST = "Trade a confirmed EURUSD H1 moving-average crossover with fixed cash risk."
_TIMEOUT_SECONDS = 15.0


def _bundle(database: Path) -> dict[str, object]:
    profile_id = _seed_ready_execution_profile(database, symbol="EURUSD")
    campaign = _campaign_body(
        "20260101-eurusd-h1-stdio-mission-001", execution_profile_id=profile_id
    )
    design = _design(strategy_id="stdio-mission-design").model_copy(
        update={"market": _design(strategy_id="stdio-mission-market").market.model_copy(
            update={"symbol": "EURUSD", "timeframe": "H1"}
        )}
    )
    request = StrategyRequest(
        symbol="EURUSD", timeframe="H1", directions=frozenset({Direction.LONG}),
        reference_capital=10_000.0, position_sizing=design.risk, execution=design.execution,
        logic="Enter a confirmed moving-average crossover.",
    )
    return {
        "campaign": campaign,
        "strategy_request": request.model_dump(mode="json"),
        "strategy_design": design.model_dump(mode="json"),
        "instruction": _REQUEST,
        "assumptions": [],
        "ambiguities": [],
        "idempotency_key": "stdio-mission-request-001",
        "mode": "AUTOMATIC",
    }


def _payload(result) -> dict[str, object]:
    assert len(result.content) == 1
    assert result.content[0].type == "text", result.content
    assert result.content[0].text, result.content
    try:
        payload = json.loads(result.content[0].text)
    except json.JSONDecodeError as exc:
        raise AssertionError(result.content[0].text) from exc
    assert isinstance(payload, dict)
    return payload


def _read_stderr(stderr) -> str:
    """Read captured child stderr after the SDK transport has closed it cleanly."""
    stderr.seek(0)
    return stderr.read()


def _counts(database: Path) -> tuple[int, int, int]:
    conn = sqlite3.connect(database)
    try:
        return tuple(
            conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in ("campaigns", "unattended_missions", "unattended_mission_effects")
        )
    finally:
        conn.close()


async def _run_client(database: Path, generation_root: Path, *, resume_id: str | None = None):
    helper = Path(__file__).parent / "helpers" / "unattended_mission_stdio_server.py"
    stderr = tempfile.TemporaryFile(mode="w+", encoding="utf-8")
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(helper), "--db", str(database), "--generation-root", str(generation_root)],
        cwd=Path.cwd(),
    )
    async with stdio_client(params, errlog=stderr) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            async with asyncio.timeout(_TIMEOUT_SECONDS):
                await session.initialize()
                tools = await session.list_tools()
                names = {tool.name for tool in tools.tools}
                assert {
                    "preview_unattended_mission", "authorize_unattended_mission",
                    "get_unattended_mission_progress", "pull_unattended_mission_action",
                    "submit_unattended_mission_result",
                } <= names
                if resume_id is not None:
                    progress = _payload(await session.call_tool(
                        "get_unattended_mission_progress", {"mission_id": resume_id}
                    ))
                    return progress, _read_stderr(stderr)

                malformed = _payload(await session.call_tool(
                    "preview_unattended_mission", {"bundle": {
                        "campaign": {}, "strategy_request": {}, "strategy_design": {},
                        "instruction": "malformed", "idempotency_key": "malformed",
                    }}
                ))
                assert malformed["ok"] is False
                assert malformed["status"] == "error"

                bundle = _bundle(database)
                preview = _payload(await session.call_tool(
                    "preview_unattended_mission", {"bundle": bundle}
                ))
                assert preview["ok"] is True
                assert preview["state"] == "PREVIEWED"
                assert preview["measured_outcome"] is None
                assert _counts(database) == (0, 0, 0)

                authorization = {
                    "mission_digest": preview["digest"],
                    "expires_at_utc": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
                    "allow_final_oos": False,
                }
                admitted = _payload(await session.call_tool(
                    "authorize_unattended_mission",
                    {"bundle": bundle, "authorization": authorization},
                ))
                assert admitted["ok"] is True
                mission = admitted["mission"]
                assert mission["state"] == "AUTHORIZED"
                mission_id = mission["mission_id"]

                progress = _payload(await session.call_tool(
                    "get_unattended_mission_progress", {"mission_id": mission_id}
                ))
                assert progress["ok"] is True
                assert progress["state"] == "AUTHORIZED"

                pulled = _payload(await session.call_tool(
                    "pull_unattended_mission_action", {"mission_id": mission_id}
                ))
                pending = pulled["pending"]
                assert pending["action"] == "AUTHOR_VERIFIED"
                assert pending["readiness"] == "ready_to_author"

                forged = dict(pending)
                forged.update({
                    "effect_id": "forged-effect",
                    "result_sha256": "a" * 64,
                    "result_kind": "accepted",
                    "evidence_sha256": "b" * 64,
                    "evidence_kind": "authoring",
                })
                stale = _payload(await session.call_tool(
                    "submit_unattended_mission_result", forged
                ))
                assert stale["ok"] is False
                assert stale["status"] == "error"

                accepted = dict(pending)
                accepted.update({
                    "result_sha256": "a" * 64,
                    "result_kind": "accepted",
                    "evidence_sha256": "b" * 64,
                    "evidence_kind": "authoring",
                })
                advanced = _payload(await session.call_tool(
                    "submit_unattended_mission_result", accepted
                ))
                assert advanced["ok"] is True
                assert advanced["state"] == "ACTIVE"
                assert advanced["readiness"] == "authoring_verified"
                return (mission_id, advanced), _read_stderr(stderr)


def test_unattended_mission_mcp_stdio_process_restarts_without_duplicate_effect(
    tmp_path: Path,
) -> None:
    database = tmp_path / "mission.sqlite3"
    generation_root = tmp_path / "generation"
    db.connect(database).close()

    first, first_stderr = asyncio.run(_run_client(database, generation_root))
    mission_id, advanced = first
    assert HELPER_MARKER == "unattended-mission-stdio"
    assert advanced["state"] == "ACTIVE"
    assert first_stderr == ""
    before_restart = _counts(database)

    resumed, second_stderr = asyncio.run(
        _run_client(database, generation_root, resume_id=mission_id)
    )
    assert resumed["ok"] is True
    assert resumed["state"] == "ACTIVE"
    assert resumed["readiness"] == "authoring_verified"
    assert second_stderr == ""
    assert _counts(database) == before_restart == (1, 1, 1)
