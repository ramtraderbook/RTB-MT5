"""Mission-bound research-drive admission through the public MCP workflow handler."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from rtb.mcp.research_workflow import (
    ResearchWorkflowContext,
    build_research_workflow_tool_definitions,
)
from rtb.registry.loader import load_registry
from rtb.storage import db
from rtb.storage.campaigns import CandidateRepository
from tests.test_api_operator_workflow import (
    _authorize_existing_campaign_mission,
    _setup,
)


def test_research_mcp_drive_forwards_mission_id_to_durable_admission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _client, database, settings = _setup(tmp_path)
    with db.connect(database) as conn:
        candidate = CandidateRepository(conn).get("cand-one")
        mission_id = _authorize_existing_campaign_mission(conn, candidate.campaign_id)

    observed: list[str] = []

    def launch(database_path: Path, job_id: str, _arguments: tuple[str, ...]) -> None:
        with db.connect(database_path) as conn:
            row = conn.execute(
                "SELECT final_oos_effect_id FROM unattended_mission_drive_bindings "
                "WHERE mission_id=? AND operator_job_id=?",
                (mission_id, job_id),
            ).fetchone()
            assert row is not None
            assert conn.execute(
                "SELECT state FROM unattended_mission_effects WHERE effect_id=?", (row[0],)
            ).fetchone() == ("DISPATCHED",)
            observed.append(job_id)

    conn = db.connect(database)
    try:
        context = ResearchWorkflowContext(
            conn=conn,
            now_fn=lambda: "2026-01-01T00:00:00Z",
            registry=load_registry(Path(settings.registry_path)),
            db_path=Path(settings.db_path),
            registry_path=Path(settings.registry_path),
            pipeline_profile_root=Path(settings.pipeline_profile_root),
            launch_fn=launch,
        )
        definition = next(
            item for item in build_research_workflow_tool_definitions(context)
            if item.tool.name == "drive_candidate"
        )
        response = definition.handler(None, {
            "candidate_id": "cand-one", "terminal_id": "research_01",
            "profile": "config/pipeline.json", "oos_spend_confirmed": True,
            "mission_id": mission_id, "idempotency_key": "mcp-mission-drive",
        })
        payload = json.loads(response[0].text)
        duplicate = definition.handler(None, {
            "candidate_id": "cand-one", "terminal_id": "research_01",
            "profile": "config/pipeline.json", "oos_spend_confirmed": True,
            "mission_id": mission_id, "idempotency_key": "mcp-mission-drive",
        })
        duplicate_payload = json.loads(duplicate[0].text)
    finally:
        conn.close()

    assert payload["ok"] is True
    assert duplicate_payload["ok"] is True
    assert duplicate_payload["job_id"] == payload["job_id"]
    assert observed == [payload["job_id"]]
    with db.connect(database) as verify:
        assert verify.execute("SELECT count(*) FROM operator_jobs").fetchone() == (1,)
        assert verify.execute(
            "SELECT count(*) FROM unattended_mission_effects WHERE mission_id=?", (mission_id,)
        ).fetchone() == (3,)


@pytest.mark.parametrize("mission_id", (None, "wrong-mission"))
def test_research_mcp_bound_campaign_refuses_missing_or_mismatched_mission_before_launch(
    tmp_path: Path, mission_id: str | None,
) -> None:
    _client, database, settings = _setup(tmp_path)
    with db.connect(database) as conn:
        candidate = CandidateRepository(conn).get("cand-one")
        _authorize_existing_campaign_mission(conn, candidate.campaign_id)

        launched: list[str] = []
        context = ResearchWorkflowContext(
            conn=conn,
            now_fn=lambda: "2026-01-01T00:00:00Z",
            registry=load_registry(Path(settings.registry_path)),
            db_path=Path(settings.db_path),
            registry_path=Path(settings.registry_path),
            pipeline_profile_root=Path(settings.pipeline_profile_root),
            launch_fn=lambda _path, job_id, _arguments: launched.append(job_id),
        )
        definition = next(
            item for item in build_research_workflow_tool_definitions(context)
            if item.tool.name == "drive_candidate"
        )
        request = {
            "candidate_id": "cand-one", "terminal_id": "research_01",
            "profile": "config/pipeline.json", "oos_spend_confirmed": True,
        }
        if mission_id is not None:
            request["mission_id"] = mission_id
        payload = json.loads(definition.handler(None, request)[0].text)

        assert payload == {
            "ok": False,
            "status": "error",
            "error": "AdmissionInvalidRequestError",
            "message": "mission-bound drive requires the exact mission_id",
        }
        assert launched == []
        assert conn.execute("SELECT count(*) FROM operator_jobs").fetchone() == (0,)
        assert conn.execute(
            "SELECT count(*) FROM unattended_mission_budget_reservations"
        ).fetchone() == (0,)


@pytest.mark.parametrize("declared", (True, False), ids=("declared-policy", "missing-policy"))
def test_research_mcp_create_campaign_requires_a_declared_risk_policy(
    tmp_path: Path, declared: bool,
) -> None:
    """T2b: the MCP creation tool shares the HTTP rule and writes nothing on refusal."""
    import copy

    from tests.test_api_operator_workflow import _campaign_body

    _client, database, settings = _setup(tmp_path)
    body = copy.deepcopy(_campaign_body("20260813-flow-mcp"))
    if not declared:
        body["robustness_config"]["monte_carlo"].pop("risk_policy")
    conn = db.connect(database)
    try:
        before = conn.execute("SELECT count(*) FROM campaigns").fetchone()[0]
        context = ResearchWorkflowContext(
            conn=conn, now_fn=lambda: "2026-01-01T00:00:00Z",
            registry=load_registry(Path(settings.registry_path)),
            db_path=Path(settings.db_path), registry_path=Path(settings.registry_path),
            pipeline_profile_root=Path(settings.pipeline_profile_root),
            launch_fn=lambda *_args: None,
        )
        definition = next(
            item for item in build_research_workflow_tool_definitions(context)
            if item.tool.name == "create_campaign"
        )
        payload = json.loads(definition.handler(None, body)[0].text)
        after = conn.execute("SELECT count(*) FROM campaigns").fetchone()[0]
    finally:
        conn.close()
    assert payload["ok"] is declared
    if declared:
        assert after == before + 1
    else:
        assert "risk_policy" in json.dumps(payload)
        assert after == before
