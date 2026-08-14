from __future__ import annotations

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from rtb.api import __main__ as api_main
from rtb.api.app import create_app
from rtb.api.deps import ApiSettings, ResearchPipelineComposition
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
from rtb.orchestrator.models import AutonomousOutcome, AutonomousOutcomeKind
from rtb.requests import InterpretationResult
from tests.test_api_operator_workflow import _setup


def _body(*, key: str, instruction: str = "Build a closed-bar trend strategy") -> dict:
    return {
        "instruction": instruction,
        "execution_mode": "STAGED",
        "idempotency_key": key,
    }


def _interpretation() -> InterpretationResult:
    sizing = PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1)
    execution = ExecutionSettings(
        evaluate_on=EvaluationTiming.CLOSED_BAR,
        max_positions=1,
    )
    request = StrategyRequest(
        symbol="EURUSD",
        timeframe="H1",
        directions=frozenset({Direction.LONG}),
        reference_capital=10_000,
        position_sizing=sizing,
        execution=execution,
        logic="Enter with the trend and exit on reversal.",
    )
    design = StrategyDesign(
        schema_version=1,
        strategy_id="api-natural-request",
        market=MarketSpec(symbol="EURUSD", timeframe="H1"),
        behavior="Closed-bar trend following.",
        signals=SignalSpec(
            entry_description="Enter on trend confirmation.",
            exit_description="Exit on trend reversal.",
        ),
        risk=sizing,
        execution=execution,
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
    return InterpretationResult(
        request=request,
        design=design,
        assumptions=("Closed bars only.",),
        provider_metadata={"provider": "injected-test-adapter"},
    )


def _configured_client(tmp_path) -> tuple[TestClient, object]:
    _seed_client, _database, settings = _setup(tmp_path)

    class Interpreter:
        def interpret(self, _instruction: str) -> InterpretationResult:
            return _interpretation()

    configured = replace(
        settings,
        research_composition=ResearchPipelineComposition(
            interpreter=Interpreter(), request_factory=lambda result: result, deps=object()
        ),
    )
    return TestClient(create_app(configured), base_url="http://127.0.0.1"), settings


def _production_test_composition() -> ResearchPipelineComposition:
    class Interpreter:
        def interpret(self, _instruction: str) -> InterpretationResult:
            return _interpretation()

    return ResearchPipelineComposition(
        interpreter=Interpreter(), request_factory=lambda result: result, deps=object()
    )


def test_staged_api_journey_is_attributed_and_idempotent(tmp_path) -> None:
    client, _settings = _configured_client(tmp_path)
    body = _body(key="request-create-1")

    first = client.post("/campaigns/20260813-flow-one/research-requests", json=body)
    duplicate = client.post("/campaigns/20260813-flow-one/research-requests", json=body)
    request_id = first.json()["request_id"]
    advanced = client.post(
        f"/research-requests/{request_id}/advance",
        json={"idempotency_key": "request-advance-1"},
    )
    retry = client.post(
        f"/research-requests/{request_id}/advance",
        json={"idempotency_key": "request-advance-1"},
    )

    assert first.status_code == duplicate.status_code == 202
    assert duplicate.json()["request_id"] == request_id
    assert duplicate.json()["job_id"] == first.json()["job_id"]
    assert first.json()["campaign_id"] == "20260813-flow-one"
    assert first.json()["stage"] == "REQUEST_VALIDATED"
    assert advanced.status_code == retry.status_code == 202
    assert advanced.json()["stage"] == "READY_FOR_AUTHORING"
    assert retry.json()["job_id"] == advanced.json()["job_id"]
    assert advanced.json()["request_id"] == request_id
    assert advanced.json()["candidate_id"] is None


def test_api_refuses_key_subject_conflict_and_invalid_advance(tmp_path) -> None:
    client, _settings = _configured_client(tmp_path)
    first = client.post(
        "/campaigns/20260813-flow-one/research-requests",
        json=_body(key="same-key"),
    )
    conflict = client.post(
        "/campaigns/20260813-flow-one/research-requests",
        json=_body(key="same-key", instruction="Different instruction"),
    )
    request_id = first.json()["request_id"]
    assert client.post(
        f"/research-requests/{request_id}/advance",
        json={"idempotency_key": "advance-once"},
    ).status_code == 202
    invalid = client.post(
        f"/research-requests/{request_id}/advance",
        json={"idempotency_key": "advance-again"},
    )

    assert conflict.status_code == 409
    assert invalid.status_code == 409
    assert "cannot advance" in invalid.json()["detail"]


def test_authoring_guidance_projects_persisted_request_readiness(tmp_path) -> None:
    client, _settings = _configured_client(tmp_path)
    created = client.post(
        "/campaigns/20260813-flow-one/research-requests",
        json=_body(key="guidance-create"),
    ).json()
    request_id = created["request_id"]
    before = client.get(
        "/campaigns/20260813-flow-one/authoring-guidance",
        params={"request_id": request_id},
    )
    client.post(
        f"/research-requests/{request_id}/advance",
        json={"idempotency_key": "guidance-advance"},
    )
    after = client.get(
        "/campaigns/20260813-flow-one/authoring-guidance",
        params={"request_id": request_id},
    )

    assert before.status_code == after.status_code == 200
    assert before.json()["request_stage"] == "REQUEST_VALIDATED"
    assert after.json()["request_stage"] == "READY_FOR_AUTHORING"
    assert "request " + request_id in after.json()["brief"]
    request_checks = [
        item for item in after.json()["checklist"] if "request" in item["label"].lower()
    ]
    assert request_checks and all(item["complete"] for item in request_checks)
    assert after.json()["creates_candidate"] is False
    assert after.json()["authors_mql5"] is False


def test_injected_backend_interpreter_drives_automatic_and_staged_without_fake_job_ids(
    tmp_path,
) -> None:
    seed_client, _database, settings = _setup(tmp_path)
    body = _body(key="injected-auto")
    interpretation = replace(_interpretation(), assumptions=("backend interpreted",))

    class Interpreter:
        def interpret(self, _instruction: str) -> InterpretationResult:
            return interpretation

    calls: list[object] = []

    def runner(_conn, request, _deps):
        calls.append(request)
        return AutonomousOutcome(
            kind=AutonomousOutcomeKind.INCONCLUSIVE,
            design_id="backend-authoritative-design",
            candidate_id=None,
            generation_attempts=0,
            final_state="DRAFTED",
        )

    injected = replace(
        settings,
        research_composition=ResearchPipelineComposition(
            interpreter=Interpreter(),
            request_factory=lambda result: result,
            deps=object(),
            design_runner=runner,
        ),
    )
    client = TestClient(create_app(injected), base_url="http://127.0.0.1")
    automatic = {**body, "execution_mode": "AUTOMATIC"}
    response = client.post(
        "/campaigns/20260813-flow-one/research-requests", json=automatic
    )
    assert response.status_code == 202
    assert response.json()["design_id"] == "backend-authoritative-design"
    assert response.json()["job_id"] is None
    assert response.json()["candidate_id"] is None
    assert len(calls) == 1

    staged = {**body, "idempotency_key": "injected-staged"}
    created = client.post(
        "/campaigns/20260813-flow-one/research-requests", json=staged
    )
    advanced = client.post(
        f"/research-requests/{created.json()['request_id']}/advance",
        json={"idempotency_key": "injected-staged-advance"},
    )
    assert created.status_code == advanced.status_code == 202
    assert advanced.json()["stage"] == "READY_FOR_AUTHORING"
    assert advanced.json()["job_id"] is None


def test_default_api_refuses_unconfigured_research_without_accepting_client_design(
    tmp_path,
) -> None:
    client, _database, _settings = _setup(tmp_path)
    body = _body(key="unconfigured")
    unavailable = client.post(
        "/campaigns/20260813-flow-one/research-requests", json=body
    )
    client_owned = client.post(
        "/campaigns/20260813-flow-one/research-requests",
        json={**body, "normalized_request": {"symbol": "EURUSD"}},
    )

    assert unavailable.status_code == 503
    assert "never selects a provider or model" in unavailable.json()["detail"]
    assert client_owned.status_code == 422


def test_default_production_entrypoint_fails_before_serving_without_composition(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _client, database, settings = _setup(tmp_path)
    monkeypatch.setattr(
        api_main.uvicorn,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("unconfigured production server was started")
        ),
    )

    with pytest.raises(SystemExit, match="natural-language research is not configured"):
        api_main.main(
            ["--db", str(database), "--registry", str(settings.registry_path)]
        )


def test_production_entrypoint_loads_operator_owned_composition_without_selecting_provider(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _client, database, settings = _setup(tmp_path)
    served: list[ApiSettings] = []
    monkeypatch.setattr(
        api_main, "_refuse_if_port_is_taken", lambda _port: None
    )
    monkeypatch.setattr(
        api_main.uvicorn, "run", lambda app, **_kwargs: served.append(app.state.settings)
    )

    api_main.main(
        [
            "--db",
            str(database),
            "--registry",
            str(settings.registry_path),
            "--research-composition",
            f"{__name__}:_production_test_composition",
        ]
    )

    assert len(served) == 1
    assert isinstance(served[0].research_composition, ResearchPipelineComposition)
