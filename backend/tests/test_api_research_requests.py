from __future__ import annotations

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
from tests.test_api_operator_workflow import _setup


def _body(*, key: str, instruction: str = "Build a closed-bar trend strategy") -> dict:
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
    return {
        "instruction": instruction,
        "execution_mode": "STAGED",
        "normalized_request": request.model_dump(mode="json"),
        "design": design.model_dump(mode="json"),
        "assumptions": ["Closed bars only."],
        "ambiguities": [],
        "provider_metadata": {"provider": "injected-test-adapter"},
        "idempotency_key": key,
    }


def test_staged_api_journey_is_attributed_and_idempotent(tmp_path) -> None:
    client, _database, _settings = _setup(tmp_path)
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
    client, _database, _settings = _setup(tmp_path)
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
    client, _database, _settings = _setup(tmp_path)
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
