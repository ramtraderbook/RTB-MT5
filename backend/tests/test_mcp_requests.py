from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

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
from rtb.mcp.campaign_binding import BoundCampaign
from rtb.mcp.requests import ResearchRequestContext, build_request_tool_definitions
from rtb.requests import (
    ResearchExecutionMode,
    ResearchRequestConflictError,
    ResearchRequestRepository,
    ResearchRequestStage,
    advance_research_request,
    submit_research_request,
)
from rtb.storage import db
from rtb.storage.campaigns import CampaignRepository


def _campaign(conn, *, public_id: str = "campaign-mcp-request"):
    return CampaignRepository(conn).create(
        campaign_id=public_id,
        spec_json=json.dumps({"symbol": "EURUSD", "timeframe": "H1"}),
        limits={
            "max_candidates": 10,
            "max_generations": 5,
            "max_optimization_passes": 3,
            "max_campaign_runtime_seconds": 3600,
            "max_parameter_count": 20,
            "max_strategy_complexity_score": 100.0,
        },
        train_start_utc="2020-01-01",
        train_end_utc="2021-01-01",
        validation_start_utc="2021-01-01",
        validation_end_utc="2021-06-01",
        oos_start_utc="2021-06-01",
        oos_end_utc="2022-01-01",
        created_at_utc="2026-08-14T00:00:00Z",
    )


def _request() -> StrategyRequest:
    return StrategyRequest(
        symbol="EURUSD",
        timeframe="H1",
        directions=frozenset({Direction.LONG}),
        reference_capital=10_000,
        position_sizing=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1),
        execution=ExecutionSettings(
            evaluate_on=EvaluationTiming.CLOSED_BAR,
            max_positions=1,
        ),
        logic="Enter and exit on deterministic closed-bar signals.",
    )


def _design(*, strategy_id: str = "mcp-request-strategy") -> StrategyDesign:
    return StrategyDesign(
        schema_version=1,
        strategy_id=strategy_id,
        market=MarketSpec(symbol="EURUSD", timeframe="H1"),
        behavior="A deterministic closed-bar strategy.",
        signals=SignalSpec(
            entry_description="Enter on the declared closed-bar signal.",
            exit_description="Exit when the declared signal reverses.",
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1),
        execution=ExecutionSettings(
            evaluate_on=EvaluationTiming.CLOSED_BAR,
            max_positions=1,
        ),
        required_capabilities=(),
        parameters=(),
        assumptions=("Signals use closed bars only.",),
        # T4b: this fixture's `_request()` declares
        # `directions=frozenset({Direction.LONG})` and the design's own behavior
        # and entry example are that declared closed-bar entry, so the direction
        # is named LONG from this fixture's own declaration -- never as a
        # universal default for every design.
        declared_directions=(Direction.LONG,),
        acceptance_examples=(
            AcceptanceExample(
                example_id="entry",
                given="A closed bar confirms the signal.",
                expect="The declared entry signal is evaluated.",
            ),
        ),
    )


def _payload(content) -> dict[str, object]:
    return json.loads(content[0].text)


def _tools(conn, campaign):
    context = ResearchRequestContext(
        conn=conn,
        now_fn=lambda: "2026-08-14T00:00:00Z",
        campaign=BoundCampaign(row_id=campaign.id, public_id=campaign.campaign_id),
    )
    return {
        definition.tool.name: definition.handler
        for definition in build_request_tool_definitions(context)
    }


def _submit(tools, campaign, *, key: str = "submit-1", mode: str = "STAGED"):
    return _payload(
        tools["submit_research_request"](
            None,
            {
                "campaign_id": campaign.id,
                "instruction": "Build a closed-bar strategy",
                "request": _request().model_dump(mode="json"),
                "design": _design().model_dump(mode="json"),
                "assumptions": ["Signals use closed bars only."],
                "ambiguities": [],
                "mode": mode,
                "idempotency_key": key,
            },
        )
    )


def _undeclared_design() -> StrategyDesign:
    """`_design()` with the direction declaration removed (T4b).

    `declared_directions=None` means UNKNOWN and is model-valid, so the MCP
    surface can still receive it. Derived from `_design()`'s own model so the
    missing declaration is the ONLY difference under test.
    """
    return _design().model_copy(update={"declared_directions": None})


def test_undeclared_direction_design_is_a_structured_error_and_the_key_retries() -> None:
    """T4b: `DirectionDeclarationError` is a `FlowError`, not a `ValueError`.

    Unmapped it escapes `_guarded` and the tool never returns a payload at all.
    Mapped it becomes the structured `ResearchRequestValidationError` the MCP
    contract already documents, mutating nothing, and the SAME idempotency key
    admits the corrected submission.
    """
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    tools = _tools(conn, campaign)

    refused = _payload(
        tools["submit_research_request"](
            None,
            {
                "campaign_id": campaign.id,
                "instruction": "Build a closed-bar strategy",
                "request": _request().model_dump(mode="json"),
                "design": _undeclared_design().model_dump(mode="json"),
                "assumptions": ["Signals use closed bars only."],
                "ambiguities": [],
                "mode": "STAGED",
                "idempotency_key": "submit-undeclared",
            },
        )
    )

    assert refused["ok"] is False
    assert refused["error"] == "ResearchRequestValidationError"
    assert "declared_directions" in refused["message"]
    assert conn.execute("SELECT COUNT(*) FROM research_requests").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM research_request_actions").fetchone()[0] == 0

    corrected = _payload(
        tools["submit_research_request"](
            None,
            {
                "campaign_id": campaign.id,
                "instruction": "Build a closed-bar strategy",
                "request": _request().model_dump(mode="json"),
                "design": _design().model_dump(mode="json"),
                "assumptions": ["Signals use closed bars only."],
                "ambiguities": [],
                "mode": "STAGED",
                "idempotency_key": "submit-undeclared",
            },
        )
    )

    assert corrected["ok"] is True
    assert corrected["request"]["stage"] == "REQUEST_VALIDATED"


def test_advance_refuses_an_undeclared_direction_design_without_a_checkpoint() -> None:
    """T4b: the same mapping at the advance tool, with no partial checkpoint."""
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    tools = _tools(conn, campaign)
    request_id = _submit(tools, campaign)["request"]["request_id"]

    refused = _payload(
        tools["advance_research_request"](
            None,
            {
                "campaign_id": campaign.id,
                "request_id": request_id,
                "design": _undeclared_design().model_dump(mode="json"),
                "idempotency_key": "advance-undeclared",
            },
        )
    )

    assert refused["ok"] is False
    assert refused["error"] == "ResearchRequestValidationError"
    assert "declared_directions" in refused["message"]
    repository = ResearchRequestRepository(conn)
    assert repository.checkpoints(request_id) == (ResearchRequestStage.REQUEST_VALIDATED,)
    assert repository.find_action("advance-undeclared") is None

    corrected = _payload(
        tools["advance_research_request"](
            None,
            {
                "campaign_id": campaign.id,
                "request_id": request_id,
                "design": _design().model_dump(mode="json"),
                "idempotency_key": "advance-undeclared",
            },
        )
    )

    assert corrected["ok"] is True
    assert corrected["request"]["stage"] == "READY_FOR_AUTHORING"
    assert repository.checkpoints(request_id) == (
        ResearchRequestStage.REQUEST_VALIDATED,
        ResearchRequestStage.READY_FOR_AUTHORING,
    )


def _historical_committed_advance(monkeypatch) -> tuple[object, object, object]:
    """Commit a `READY_FOR_AUTHORING` request as the PRE-gate boundary did.

    Same simulation as the service-level regression: the immutable stored
    design is the one an older boundary admitted (`declared_directions=None`),
    and only the flow admission seam is patched, only while that historical
    state is created. `monkeypatch.context()` restores it before the tool call
    under test. The database is a private `:memory:` one.
    """
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    repository = ResearchRequestRepository(conn)
    historical = _undeclared_design()
    with monkeypatch.context() as pre_gate:
        pre_gate.setattr(
            "rtb.requests.service.validate_strategy_design_for_registration",
            lambda design: None,
        )
        created = submit_research_request(
            repository,
            campaign_id=campaign.id,
            instruction="Build a closed-bar strategy",
            mode=ResearchExecutionMode.STAGED,
            request=_request(),
            design=historical,
            assumptions=("Signals use closed bars only.",),
            ambiguities=(),
            idempotency_key="historical-submit",
            now_utc="2026-08-14T00:00:00Z",
        )
        advance_research_request(
            repository,
            request_id=created.request_id,
            idempotency_key="historical-advance",
            now_utc="2026-08-14T00:00:01Z",
        )
    return conn, campaign, created


def test_advance_tool_replays_a_commit_whose_design_predates_the_gate(
    monkeypatch,
) -> None:
    """T4b replay regression at the MCP surface, where the retries originate."""
    conn, campaign, created = _historical_committed_advance(monkeypatch)
    tools = _tools(conn, campaign)
    arguments = {
        "campaign_id": campaign.id,
        "request_id": created.request_id,
        "design": _undeclared_design().model_dump(mode="json"),
        "idempotency_key": "historical-advance",
    }

    replayed = _payload(tools["advance_research_request"](None, arguments))

    assert replayed["ok"] is True
    assert replayed["request"]["stage"] == "READY_FOR_AUTHORING"
    assert replayed["request"]["checkpoints"] == [
        "REQUEST_VALIDATED",
        "READY_FOR_AUTHORING",
    ]
    assert conn.execute("SELECT COUNT(*) FROM strategy_designs").fetchone()[0] == 0
    assert conn.execute(
        "SELECT COUNT(*) FROM research_request_actions WHERE action='ADVANCE'"
    ).fetchone()[0] == 1

    # A NEW advance on the same historical record is still the gate's call.
    refused = _payload(
        tools["advance_research_request"](
            None, {**arguments, "idempotency_key": "historical-advance-new"}
        )
    )
    assert refused["ok"] is False
    assert refused["error"] == "ResearchRequestValidationError"
    assert "declared_directions" in refused["message"]
    assert ResearchRequestRepository(conn).find_action("historical-advance-new") is None


def test_submit_get_list_and_advance_are_deterministic_and_agent_driven() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    tools = _tools(conn, campaign)

    submitted = _submit(tools, campaign, mode="AUTOMATIC")
    assert submitted["ok"] is True
    assert submitted["request"]["stage"] == "REQUEST_VALIDATED"
    assert submitted["next_action"]["tool"] == "advance_research_request"
    assert submitted["next_action"]["continue_immediately"] is True

    request_id = submitted["request"]["request_id"]
    got = _payload(
        tools["get_research_request"](
            None, {"campaign_id": campaign.id, "request_id": request_id}
        )
    )
    listed = _payload(
        tools["list_research_requests"](None, {"campaign_id": campaign.id})
    )
    assert got["request"] == submitted["request"]
    assert [item["request_id"] for item in listed["requests"]] == [request_id]

    advanced = _payload(
        tools["advance_research_request"](
            None,
            {
                "campaign_id": campaign.id,
                "request_id": request_id,
                "design": _design().model_dump(mode="json"),
                "idempotency_key": "advance-1",
            },
        )
    )
    assert advanced["request"]["stage"] == "READY_FOR_AUTHORING"
    assert advanced["next_action"]["tool"] == "register_strategy_design"
    replayed = _payload(
        tools["advance_research_request"](
            None,
            {
                "campaign_id": campaign.id,
                "request_id": request_id,
                "design": _design().model_dump(mode="json"),
                "idempotency_key": "advance-1",
            },
        )
    )
    assert replayed["request"] == advanced["request"]

    staged = _submit(tools, campaign, key="submit-staged", mode="STAGED")
    assert staged["request"]["stage"] == "REQUEST_VALIDATED"
    assert staged["next_action"]["continue_immediately"] is False


def test_submit_replay_returns_the_exact_original_response_after_later_mutations() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    tools = _tools(conn, campaign)

    submitted = _submit(tools, campaign, mode="AUTOMATIC")
    request_id = submitted["request"]["request_id"]
    _payload(
        tools["advance_research_request"](
            None,
            {
                "campaign_id": campaign.id,
                "request_id": request_id,
                "design": _design().model_dump(mode="json"),
                "idempotency_key": "advance-after-submit",
            },
        )
    )
    ResearchRequestRepository(conn).bind_design_attribution(request_id, "design-later")

    replayed = _submit(tools, campaign, mode="AUTOMATIC")

    assert replayed == submitted


def test_advance_replay_returns_the_exact_original_response_after_attribution() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    tools = _tools(conn, campaign)
    submitted = _submit(tools, campaign, mode="AUTOMATIC")
    request_id = submitted["request"]["request_id"]
    arguments = {
        "campaign_id": campaign.id,
        "request_id": request_id,
        "design": _design().model_dump(mode="json"),
        "idempotency_key": "advance-exact-replay",
    }
    advanced = _payload(tools["advance_research_request"](None, arguments))
    ResearchRequestRepository(conn).bind_design_attribution(request_id, "design-later")

    replayed = _payload(tools["advance_research_request"](None, arguments))

    assert replayed == advanced


def test_request_tools_refuse_cross_campaign_disclosure_and_key_conflict() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    other = _campaign(conn, public_id="campaign-mcp-other")
    tools = _tools(conn, campaign)
    submitted = _submit(tools, campaign)
    request_id = submitted["request"]["request_id"]

    conflict = _payload(
        tools["submit_research_request"](
            None,
            {
                "campaign_id": campaign.id,
                "instruction": "Different intent",
                "request": _request().model_dump(mode="json"),
                "design": _design().model_dump(mode="json"),
                "assumptions": [],
                "ambiguities": [],
                "mode": "STAGED",
                "idempotency_key": "submit-1",
            },
        )
    )
    mismatch = _payload(
        tools["get_research_request"](
            None, {"campaign_id": other.id, "request_id": request_id}
        )
    )
    assert conflict["ok"] is False
    assert conflict["error"] == "ResearchRequestConflictError"
    assert mismatch["ok"] is False
    assert mismatch["error"] == "CampaignBindingError"


def test_advance_refuses_a_design_that_differs_from_the_immutable_submission() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    tools = _tools(conn, campaign)
    submitted = _submit(tools, campaign)
    request_id = submitted["request"]["request_id"]

    refused = _payload(
        tools["advance_research_request"](
            None,
            {
                "campaign_id": campaign.id,
                "request_id": request_id,
                "design": _design(strategy_id="different-strategy").model_dump(mode="json"),
                "idempotency_key": "advance-mismatch",
            },
        )
    )
    assert refused["ok"] is False
    assert refused["error"] == "ResearchRequestValidationError"
    assert (
        ResearchRequestRepository(conn).get(request_id).stage
        is ResearchRequestStage.REQUEST_VALIDATED
    )


def test_missing_arguments_are_typed_and_mutate_nothing() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    tools = _tools(conn, campaign)
    result = _payload(tools["submit_research_request"](None, {}))
    assert result["ok"] is False
    assert result["error"] == "MissingArgumentError"
    assert conn.execute("SELECT COUNT(*) FROM research_requests").fetchone()[0] == 0


def test_unambiguous_submit_requires_design_and_mutates_nothing() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    tools = _tools(conn, campaign)

    result = _payload(
        tools["submit_research_request"](
            None,
            {
                "campaign_id": campaign.id,
                "instruction": "Build a closed-bar strategy",
                "request": _request().model_dump(mode="json"),
                "assumptions": [],
                "ambiguities": [],
                "mode": "AUTOMATIC",
                "idempotency_key": "missing-design",
            },
        )
    )

    assert result["ok"] is False
    assert result["error"] == "ResearchRequestValidationError"
    assert "design is required" in result["message"]
    assert conn.execute("SELECT COUNT(*) FROM research_requests").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM research_request_actions").fetchone()[0] == 0


def test_submit_schema_requires_design_or_a_material_ambiguity() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    submit = next(
        definition.tool
        for definition in build_request_tool_definitions(
            ResearchRequestContext(
                conn=conn,
                now_fn=lambda: "2026-08-14T00:00:00Z",
                campaign=BoundCampaign(
                    row_id=campaign.id,
                    public_id=campaign.campaign_id,
                ),
            )
        )
        if definition.tool.name == "submit_research_request"
    )

    assert submit.inputSchema["anyOf"] == [
        {"required": ["design"]},
        {"properties": {"ambiguities": {"minItems": 1}}},
    ]
    assert "required when ambiguities is empty" in submit.description


def test_concurrent_advance_commits_at_most_one_checkpoint(tmp_path) -> None:
    rtb_db_path = tmp_path / "requests-race.db"
    setup = db.connect(rtb_db_path)
    campaign = _campaign(setup)
    record = submit_research_request(
        ResearchRequestRepository(setup),
        campaign_id=campaign.id,
        instruction="Build a closed-bar strategy",
        mode=ResearchExecutionMode.STAGED,
        request=_request(),
        design=_design(),
        assumptions=(),
        ambiguities=(),
        idempotency_key="concurrent-submit",
        now_utc="2026-08-14T00:00:00Z",
    )
    setup.close()

    def attempt(key: str) -> str:
        conn = db.connect(rtb_db_path)
        try:
            advance_research_request(
                ResearchRequestRepository(conn),
                campaign_id=campaign.id,
                request_id=record.request_id,
                design=_design(),
                idempotency_key=key,
                now_utc="2026-08-14T00:00:01Z",
            )
            return "committed"
        except ResearchRequestConflictError:
            return "refused"
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(attempt, ("advance-race-a", "advance-race-b")))
    assert sorted(outcomes) == ["committed", "refused"]

    verify = db.connect(rtb_db_path)
    try:
        assert ResearchRequestRepository(verify).checkpoints(record.request_id) == (
            ResearchRequestStage.REQUEST_VALIDATED,
            ResearchRequestStage.READY_FOR_AUTHORING,
        )
        assert (
            verify.execute(
                "SELECT COUNT(*) FROM research_request_actions WHERE action='ADVANCE'"
            ).fetchone()[0]
            == 1
        )
    finally:
        verify.close()
