from __future__ import annotations

import json
from dataclasses import replace

import pytest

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
from rtb.orchestrator.autonomous import run_autonomous_request_pipeline
from rtb.orchestrator.models import AutonomousOutcome, AutonomousOutcomeKind
from rtb.requests import (
    InterpretationResult,
    ResearchExecutionMode,
    ResearchRequestConflictError,
    ResearchRequestRepository,
    ResearchRequestStage,
    ResearchTargetRejectedError,
    advance_research_request,
    create_research_request,
)
from rtb.storage import db
from rtb.storage.campaigns import CampaignRepository


def _request() -> StrategyRequest:
    return StrategyRequest(
        symbol="EURUSD",
        timeframe="H1",
        directions=frozenset({Direction.LONG}),
        reference_capital=10_000,
        position_sizing=PositionSizing(
            mode=PositionSizingMode.FIXED_LOT,
            fixed_lot=0.1,
        ),
        execution=ExecutionSettings(
            evaluate_on=EvaluationTiming.CLOSED_BAR,
            max_positions=1,
        ),
        logic="Enter on a closed-bar trend signal and exit deterministically.",
    )


def _campaign(conn) -> object:
    return CampaignRepository(conn).create(
        campaign_id="campaign-natural-request",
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


def _result(*, ambiguities: tuple[str, ...] = ()) -> InterpretationResult:
    return InterpretationResult(
        request=_request(),
        assumptions=("Signals are evaluated on closed bars.",),
        ambiguities=ambiguities,
        provider_metadata={"provider": "injected-adapter", "model": "caller-owned"},
        design=StrategyDesign(
            schema_version=1,
            strategy_id="natural-request-strategy",
            market=MarketSpec(symbol="EURUSD", timeframe="H1"),
            behavior="A deterministic closed-bar trend strategy.",
            signals=SignalSpec(
                entry_description="Enter on the declared closed-bar trend signal.",
                exit_description="Exit when the declared trend signal reverses.",
            ),
            risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1),
            execution=ExecutionSettings(
                evaluate_on=EvaluationTiming.CLOSED_BAR,
                max_positions=1,
            ),
            required_capabilities=(),
            parameters=(),
            assumptions=("Signals use closed bars only.",),
            acceptance_examples=(
                AcceptanceExample(
                    example_id="trend-entry",
                    given="A closed bar confirms the trend.",
                    expect="The declared entry signal is evaluated.",
                ),
            ),
        ),
    )


def test_material_ambiguity_pauses_without_authoring() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)

    record = create_research_request(
        ResearchRequestRepository(conn),
        campaign_id=campaign.id,
        instruction="Trade a trend somehow",
        mode=ResearchExecutionMode.AUTOMATIC,
        interpretation=_result(ambiguities=("exit rule is missing",)),
        idempotency_key="request-ambiguity-1",
        now_utc="2026-08-14T00:00:00Z",
    )

    assert record.stage is ResearchRequestStage.CLARIFICATION_REQUIRED
    assert record.ambiguities == ("exit rule is missing",)
    assert record.design_id is None
    assert conn.execute("SELECT COUNT(*) FROM strategy_designs").fetchone()[0] == 0


def test_provider_metadata_does_not_change_canonical_request_behavior() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    repository = ResearchRequestRepository(conn)
    first = create_research_request(
        repository,
        campaign_id=campaign.id,
        instruction="Closed-bar trend strategy",
        mode=ResearchExecutionMode.STAGED,
        interpretation=_result(),
        idempotency_key="provider-a",
        now_utc="2026-08-14T00:00:00Z",
    )
    second = create_research_request(
        repository,
        campaign_id=campaign.id,
        instruction="Closed-bar trend strategy",
        mode=ResearchExecutionMode.STAGED,
        interpretation=replace(
            _result(), provider_metadata={"provider": "another-injected-adapter"}
        ),
        idempotency_key="provider-b",
        now_utc="2026-08-14T00:00:01Z",
    )

    assert first.normalized_request == second.normalized_request
    assert first.instruction_sha256 == second.instruction_sha256
    assert first.provider_metadata != second.provider_metadata


def test_duplicate_admission_is_idempotent_and_key_subject_conflict_is_refused() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    repository = ResearchRequestRepository(conn)
    kwargs = dict(
        campaign_id=campaign.id,
        instruction="Closed-bar trend strategy",
        mode=ResearchExecutionMode.STAGED,
        interpretation=_result(),
        idempotency_key="stable-key",
        now_utc="2026-08-14T00:00:00Z",
    )
    first = create_research_request(repository, **kwargs)
    duplicate = create_research_request(repository, **kwargs)

    assert duplicate.request_id == first.request_id
    assert conn.execute("SELECT COUNT(*) FROM research_requests").fetchone()[0] == 1
    with pytest.raises(ResearchRequestConflictError, match="different intent"):
        create_research_request(
            repository,
            **{**kwargs, "instruction": "A different strategy"},
        )


def test_staged_resume_commits_only_next_checkpoint_and_never_reinterprets() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    repository = ResearchRequestRepository(conn)
    created = create_research_request(
        repository,
        campaign_id=campaign.id,
        instruction="Closed-bar trend strategy",
        mode=ResearchExecutionMode.STAGED,
        interpretation=_result(),
        idempotency_key="create-staged",
        now_utc="2026-08-14T00:00:00Z",
    )

    advanced = advance_research_request(
        repository,
        request_id=created.request_id,
        idempotency_key="advance-staged",
        now_utc="2026-08-14T00:00:01Z",
    )
    duplicate = advance_research_request(
        repository,
        request_id=created.request_id,
        idempotency_key="advance-staged",
        now_utc="2026-08-14T00:00:02Z",
    )

    assert created.stage is ResearchRequestStage.REQUEST_VALIDATED
    assert advanced.stage is ResearchRequestStage.READY_FOR_AUTHORING
    assert duplicate.stage is ResearchRequestStage.READY_FOR_AUTHORING
    assert repository.checkpoints(created.request_id) == (
        ResearchRequestStage.REQUEST_VALIDATED,
        ResearchRequestStage.READY_FOR_AUTHORING,
    )
    with pytest.raises(ResearchRequestConflictError, match="cannot advance"):
        advance_research_request(
            repository,
            request_id=created.request_id,
            idempotency_key="invalid-next",
            now_utc="2026-08-14T00:00:03Z",
        )


def test_audit_readonly_target_is_refused_before_persistence() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    with pytest.raises(ResearchTargetRejectedError, match="research"):
        create_research_request(
            ResearchRequestRepository(conn),
            campaign_id=campaign.id,
            instruction="Closed-bar trend strategy",
            mode=ResearchExecutionMode.AUTOMATIC,
            interpretation=_result(),
            idempotency_key="audit-target",
            now_utc="2026-08-14T00:00:00Z",
            target_mode="audit_readonly",
        )
    assert conn.execute("SELECT COUNT(*) FROM research_requests").fetchone()[0] == 0


def test_instruction_hash_uses_exact_original_bytes() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    repository = ResearchRequestRepository(conn)
    first = create_research_request(
        repository,
        campaign_id=campaign.id,
        instruction="Trend strategy",
        mode=ResearchExecutionMode.STAGED,
        interpretation=_result(),
        idempotency_key="exact-a",
        now_utc="2026-08-14T00:00:00Z",
    )
    second = create_research_request(
        repository,
        campaign_id=campaign.id,
        instruction="Trend strategy ",
        mode=ResearchExecutionMode.STAGED,
        interpretation=_result(),
        idempotency_key="exact-b",
        now_utc="2026-08-14T00:00:00Z",
    )
    assert first.original_instruction == "Trend strategy"
    assert second.original_instruction == "Trend strategy "
    assert first.instruction_sha256 != second.instruction_sha256
    assert json.loads(first.normalized_request_json)["symbol"] == "EURUSD"


def test_autonomous_request_resume_does_not_repeat_interpretation() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    calls: list[str] = []

    class Interpreter:
        def interpret(self, instruction: str) -> InterpretationResult:
            calls.append(instruction)
            return _result()

    pipeline_calls: list[object] = []

    def run_pipeline(_conn, request, _deps):
        pipeline_calls.append(request)
        return AutonomousOutcome(
            kind=AutonomousOutcomeKind.INCONCLUSIVE,
            design_id="design-natural",
            candidate_id=None,
            generation_attempts=0,
            final_state="DRAFTED",
        )

    kwargs = dict(
        campaign_id=campaign.id,
        instruction="Closed-bar trend strategy",
        mode=ResearchExecutionMode.AUTOMATIC,
        interpreter=Interpreter(),
        autonomous_request_factory=lambda _result: object(),
        deps=object(),
        idempotency_key="autonomous-request",
        now_utc="2026-08-14T00:00:00Z",
        run_design_pipeline_fn=run_pipeline,
    )
    first = run_autonomous_request_pipeline(conn, **kwargs)
    resumed = run_autonomous_request_pipeline(conn, **kwargs)

    assert first.request.stage is ResearchRequestStage.READY_FOR_AUTHORING
    assert resumed.request.request_id == first.request.request_id
    assert calls == ["Closed-bar trend strategy"]
    assert len(pipeline_calls) == 2


def test_autonomous_resume_refuses_changed_subject_and_uses_persisted_mode() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)

    class Interpreter:
        def interpret(self, _instruction: str) -> InterpretationResult:
            return _result()

    kwargs = dict(
        campaign_id=campaign.id,
        instruction="Closed-bar trend strategy",
        mode=ResearchExecutionMode.STAGED,
        interpreter=Interpreter(),
        autonomous_request_factory=lambda _result: object(),
        deps=object(),
        idempotency_key="bound-resume",
        now_utc="2026-08-14T00:00:00Z",
    )
    first = run_autonomous_request_pipeline(conn, **kwargs)
    assert first.pipeline is None
    with pytest.raises(ResearchRequestConflictError, match="different intent or subject"):
        run_autonomous_request_pipeline(
            conn, **{**kwargs, "instruction": "Changed instruction"}
        )
    with pytest.raises(ResearchRequestConflictError, match="different intent or subject"):
        run_autonomous_request_pipeline(
            conn, **{**kwargs, "mode": ResearchExecutionMode.AUTOMATIC}
        )
