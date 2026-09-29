from __future__ import annotations

import inspect

from fastapi.testclient import TestClient

from rtb.api import __main__ as api_main
from rtb.api.app import create_app
from rtb.flow.models import (
    AcceptanceExample,
    Direction,
    EvaluationTiming,
    ExecutionSettings,
    MarketSpec,
    PositionSizing,
    PositionSizingMode,
    SignalSpec,
    StrategyDesign,
    StrategyRequest,
)
from rtb.requests import (
    ResearchExecutionMode,
    ResearchRequestRepository,
    submit_research_request,
)
from rtb.storage.campaigns import CampaignRepository
from rtb.storage.db import connect
from tests.test_api_operator_workflow import _setup


def _typed_request() -> StrategyRequest:
    return StrategyRequest(
        symbol="EURUSD",
        timeframe="H1",
        directions=frozenset({Direction.LONG}),
        reference_capital=10_000,
        position_sizing=PositionSizing(
            mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1
        ),
        execution=ExecutionSettings(
            evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1
        ),
        logic="Enter with the trend and exit on reversal.",
    )


def _typed_design() -> StrategyDesign:
    request = _typed_request()
    return StrategyDesign(
        schema_version=1,
        strategy_id="api-projection-request",
        market=MarketSpec(symbol=request.symbol, timeframe=request.timeframe),
        # T4b: the new-registration direction gate refuses an undeclared design,
        # so this fixture declares the direction it already states. The grounding
        # is `_typed_request()`'s own `directions=frozenset({Direction.LONG})`
        # plus this design's own closed-bar trend entry -- LONG is named from
        # what the fixture already says, never as a universal default.
        declared_directions=(Direction.LONG,),
        behavior="Closed-bar trend following.",
        signals=SignalSpec(
            entry_description="Enter on trend confirmation.",
            exit_description="Exit on trend reversal.",
        ),
        risk=request.position_sizing,
        execution=request.execution,
        required_capabilities=(),
        parameters=(),
        assumptions=("Closed bars only.",),
        acceptance_examples=(
            AcceptanceExample(
                example_id="trend",
                given="Trend confirmation is present.",
                expect="The entry condition is evaluated.",
            ),
        ),
    )


def _projection_client(tmp_path) -> tuple[TestClient, str]:
    _seed_client, database, settings = _setup(tmp_path)
    conn = connect(database)
    try:
        campaign = CampaignRepository(conn).get("20260813-flow-one")
        record = submit_research_request(
            ResearchRequestRepository(conn),
            campaign_id=campaign.id,
            instruction="Build a closed-bar trend strategy",
            mode=ResearchExecutionMode.STAGED,
            request=_typed_request(),
            design=_typed_design(),
            assumptions=("Closed bars only.",),
            ambiguities=(),
            idempotency_key="mcp-submit-api-projection",
            now_utc="2026-08-14T00:00:00Z",
        )
    finally:
        conn.close()
    return (
        TestClient(create_app(settings), base_url="http://127.0.0.1"),
        record.request_id,
    )


def test_request_list_and_detail_are_read_only_persisted_projections(tmp_path) -> None:
    client, request_id = _projection_client(tmp_path)

    listed = client.get("/campaigns/20260813-flow-one/research-requests")
    detail = client.get(f"/research-requests/{request_id}")

    assert listed.status_code == detail.status_code == 200
    assert [item["request_id"] for item in listed.json()] == [request_id]
    assert detail.json() == listed.json()[0]
    assert detail.json()["campaign_id"] == "20260813-flow-one"
    assert detail.json()["stage"] == "REQUEST_VALIDATED"
    assert detail.json()["design_id"] is None
    assert detail.json()["candidate_id"] is None


def test_unknown_campaign_and_request_return_not_found_without_disclosure(tmp_path) -> None:
    client, _request_id = _projection_client(tmp_path)

    assert client.get("/campaigns/missing/research-requests").status_code == 404
    assert client.get("/research-requests/missing").status_code == 404


def test_http_request_mutations_are_not_registered(tmp_path) -> None:
    client, request_id = _projection_client(tmp_path)

    create = client.post(
        "/campaigns/20260813-flow-one/research-requests",
        json={
            "instruction": "Do not interpret this",
            "execution_mode": "AUTOMATIC",
            "idempotency_key": "http-mutation",
        },
    )
    advance = client.post(
        f"/research-requests/{request_id}/advance",
        json={"idempotency_key": "http-advance"},
    )

    assert create.status_code == 405
    assert advance.status_code == 404


def test_api_settings_and_entrypoint_have_no_provider_composition_surface(
    tmp_path, monkeypatch
) -> None:
    _client, database, settings = _setup(tmp_path)
    served = []
    monkeypatch.setattr(api_main, "_refuse_if_port_is_taken", lambda _port: None)
    monkeypatch.setattr(api_main.uvicorn, "run", lambda app, **_kwargs: served.append(app))

    api_main.main(["--db", str(database), "--registry", str(settings.registry_path)])

    assert len(served) == 1
    assert not hasattr(served[0].state.settings, "research_composition")
    assert "research-composition" not in inspect.getsource(api_main)


def test_api_route_module_has_no_interpreter_or_llm_orchestration_import() -> None:
    from rtb.api.routes import requests

    source = inspect.getsource(requests)
    assert "Interpreter" not in source
    assert "run_autonomous_request_pipeline" not in source
    assert "ResearchPipelineComposition" not in source


def test_authoring_guidance_assigns_continuation_to_external_mcp_agent(tmp_path) -> None:
    client, request_id = _projection_client(tmp_path)

    response = client.get(
        "/campaigns/20260813-flow-one/authoring-guidance",
        params={"request_id": request_id},
    )

    assert response.status_code == 200
    guidance = response.json()
    assert "external terminal/TUI agent" in guidance["brief"]
    assert "advance_research_request" in guidance["brief"]
    assert guidance["server_continues_automatically"] is False
    assert guidance["authoring_surface"] == "research MCP"

    prerequisites = client.get(
        "/campaigns/20260813-flow-one/authoring-guidance"
    ).json()
    assert "external terminal/TUI agent" in prerequisites["brief"]
    assert "submit_research_request" in prerequisites["brief"]
    assert prerequisites["creates_candidate"] is False
