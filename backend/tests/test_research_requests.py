from __future__ import annotations

import json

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
from rtb.requests import (
    ResearchExecutionMode,
    ResearchRequestConflictError,
    ResearchRequestRepository,
    ResearchRequestStage,
    ResearchRequestValidationError,
    ResearchTargetRejectedError,
    advance_research_request,
    submit_research_request,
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


def _submission(*, ambiguities: tuple[str, ...] = ()) -> dict[str, object]:
    return {
        "request": _request(),
        "assumptions": ("Signals are evaluated on closed bars.",),
        "ambiguities": ambiguities,
        "provider_metadata": {"provider": "terminal", "model": "caller-owned"},
        "design": StrategyDesign(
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
    }


def test_material_ambiguity_pauses_without_authoring() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)

    record = submit_research_request(
        ResearchRequestRepository(conn),
        campaign_id=campaign.id,
        instruction="Trade a trend somehow",
        mode=ResearchExecutionMode.AUTOMATIC,
        **{
            **_submission(ambiguities=("exit rule is missing",)),
            "design": None,
        },
        idempotency_key="request-ambiguity-1",
        now_utc="2026-08-14T00:00:00Z",
    )

    assert record.stage is ResearchRequestStage.CLARIFICATION_REQUIRED
    assert record.ambiguities == ("exit rule is missing",)
    assert record.design_id is None
    assert conn.execute("SELECT COUNT(*) FROM strategy_designs").fetchone()[0] == 0


def test_unambiguous_submission_without_design_is_refused_before_persistence() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)

    with pytest.raises(ResearchRequestValidationError, match="design is required"):
        submit_research_request(
            ResearchRequestRepository(conn),
            campaign_id=campaign.id,
            instruction="Closed-bar trend strategy",
            mode=ResearchExecutionMode.AUTOMATIC,
            **{**_submission(), "design": None},
            idempotency_key="missing-design",
            now_utc="2026-08-14T00:00:00Z",
        )

    assert conn.execute("SELECT COUNT(*) FROM research_requests").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM research_request_actions").fetchone()[0] == 0


def test_provider_metadata_does_not_change_canonical_request_behavior() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    repository = ResearchRequestRepository(conn)
    first = submit_research_request(
        repository,
        campaign_id=campaign.id,
        instruction="Closed-bar trend strategy",
        mode=ResearchExecutionMode.STAGED,
        **_submission(),
        idempotency_key="provider-a",
        now_utc="2026-08-14T00:00:00Z",
    )
    second = submit_research_request(
        repository,
        campaign_id=campaign.id,
        instruction="Closed-bar trend strategy",
        mode=ResearchExecutionMode.STAGED,
        **{
            **_submission(),
            "provider_metadata": {"provider": "another-terminal"},
        },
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
        **_submission(),
        idempotency_key="stable-key",
        now_utc="2026-08-14T00:00:00Z",
    )
    first = submit_research_request(repository, **kwargs)
    duplicate = submit_research_request(repository, **kwargs)

    assert duplicate.request_id == first.request_id
    assert conn.execute("SELECT COUNT(*) FROM research_requests").fetchone()[0] == 1
    with pytest.raises(ResearchRequestConflictError, match="different intent"):
        submit_research_request(
            repository,
            **{**kwargs, "instruction": "A different strategy"},
        )


def test_staged_resume_commits_only_next_checkpoint_and_never_reinterprets() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    repository = ResearchRequestRepository(conn)
    created = submit_research_request(
        repository,
        campaign_id=campaign.id,
        instruction="Closed-bar trend strategy",
        mode=ResearchExecutionMode.STAGED,
        **_submission(),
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
        submit_research_request(
            ResearchRequestRepository(conn),
            campaign_id=campaign.id,
            instruction="Closed-bar trend strategy",
            mode=ResearchExecutionMode.AUTOMATIC,
            **_submission(),
            idempotency_key="audit-target",
            now_utc="2026-08-14T00:00:00Z",
            target_mode="audit_readonly",
        )
    assert conn.execute("SELECT COUNT(*) FROM research_requests").fetchone()[0] == 0


def test_instruction_hash_uses_exact_original_bytes() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    repository = ResearchRequestRepository(conn)
    first = submit_research_request(
        repository,
        campaign_id=campaign.id,
        instruction="Trend strategy",
        mode=ResearchExecutionMode.STAGED,
        **_submission(),
        idempotency_key="exact-a",
        now_utc="2026-08-14T00:00:00Z",
    )
    second = submit_research_request(
        repository,
        campaign_id=campaign.id,
        instruction="Trend strategy ",
        mode=ResearchExecutionMode.STAGED,
        **_submission(),
        idempotency_key="exact-b",
        now_utc="2026-08-14T00:00:00Z",
    )
    assert first.original_instruction == "Trend strategy"
    assert second.original_instruction == "Trend strategy "
    assert first.instruction_sha256 != second.instruction_sha256
    assert json.loads(first.normalized_request_json)["symbol"] == "EURUSD"
