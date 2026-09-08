"""Native persisted screening pause crosses the autonomous reporting adapter."""

import json
from dataclasses import asdict, replace

import pytest

import rtb.orchestrator.autonomous as autonomous
import tests.test_orchestrator_driver as driver_fixture
from rtb.orchestrator.models import OutcomeKind, PipelineOutcome
from rtb.storage import db
from rtb.storage.campaigns import CandidateRepository
from rtb.storage.screening import ScreeningRepository
from rtb.storage.strategy_designs import StrategyDesignRepository
from tests.test_orchestrator_autonomous import _deps, _runtime_request
from tests.test_orchestrator_driver import (
    FakeTester,
    _make_profitable_report,
    _run,
    _setup_persisted_m1_robustness_for_screening,
)


@pytest.mark.parametrize("kind", ["native_screening", *OutcomeKind])
def test_autonomous_preserves_native_screening_and_all_driver_outcomes(tmp_path, monkeypatch, kind):
    conn = db.connect(tmp_path / "screening.sqlite3")
    captured = []
    create_candidate = driver_fixture._make_candidate

    def mint_design(connection, *, campaign, candidate_id, strategy):
        candidate = create_candidate(
            connection, campaign=campaign, candidate_id=candidate_id, strategy=strategy
        )
        request = _runtime_request(tmp_path, campaign)
        design = request.design.model_copy(update={"strategy_id": strategy.strategy_id})
        request = replace(
            request,
            design=design,
            candidate_id=candidate.candidate_id,
            drive_input=replace(request.drive_input, strategy_id=strategy.strategy_id),
        )
        repository = StrategyDesignRepository(conn)
        repository.draft(
            campaign_id=campaign.id,
            design_id=request.design_id,
            design_json=design.model_dump_json(),
            created_at_utc="2020-01-02T00:00:00Z",
        )
        captured.append(request)
        return candidate

    transition = driver_fixture.machine.transition

    def transition_and_bind(*args, **kwargs):
        candidate = transition(*args, **kwargs)
        if candidate.state == "GENERATED":
            StrategyDesignRepository(conn).finalize_generated(
                design_id=captured[0].design_id,
                candidate_id=candidate.id,
                code_sha256="a" * 64,
                finalized_at_utc="2020-03-01T00:00:01Z",
            )
        return candidate

    monkeypatch.setattr(driver_fixture.machine, "transition", transition_and_bind)
    monkeypatch.setattr(driver_fixture, "_make_candidate", mint_design)
    candidate, campaign, strategy, configs = _setup_persisted_m1_robustness_for_screening(
        conn,
        monkeypatch,
        name="autonomous_pause",
        screening_opt_in=True,
    )
    request = captured[0]
    # Existing persisted-evidence fixture is not a generated executable fixture.
    # Only generation-authority composition is outside this reporting regression.
    monkeypatch.setattr(autonomous, "bind_generated_authority", lambda *_a, **_k: None)
    monkeypatch.setattr(
        autonomous,
        "run_generation_loop",
        lambda *_a, **_k: pytest.fail("paused candidate regenerated"),
    )
    seen = []

    def drive(_conn, drive_input):
        assert drive_input.candidate == candidate
        if kind == "native_screening":
            deps = replace(
                FakeTester([_make_profitable_report()]).deps(),
                revalidation_producer_fn=lambda **_k: pytest.fail("Model4 launched"),
            )
            outcome = _run(
                conn,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                configs=configs,
                deps=deps,
            )
        else:
            outcome = PipelineOutcome(kind=kind, final_state="OPTIMIZED")
        seen.append(outcome)
        return outcome, strategy

    monkeypatch.setattr(autonomous, "drive_candidate", drive)
    evidence_tables = (
        "sensitivity_results",
        "walk_forward_results",
        "monte_carlo_results",
        "screening_decisions",
        "oos_results",
        "transition_log",
    )

    def snapshot():
        return {
            table: conn.execute(f"SELECT * FROM {table}").fetchall() for table in evidence_tables
        }

    before = snapshot()
    outcome = autonomous.run_autonomous_design_pipeline(conn, request, _deps())
    expected = "OPERATOR_DECISION_REQUIRED" if kind == "native_screening" else kind.value
    assert outcome.kind.value == expected
    assert outcome.pipeline is seen[0]
    assert outcome.generation_attempts == 0
    assert outcome.candidate_id == candidate.candidate_id
    assert outcome.final_state == "OPTIMIZED"
    serialized = json.loads(json.dumps(asdict(outcome)))
    assert serialized["kind"] == serialized["pipeline"]["kind"] == expected
    if kind == "native_screening":
        assert outcome.pipeline.stopped_at is not None
        assert outcome.pipeline.failure is None
    assert CandidateRepository(conn).get(candidate.candidate_id) == candidate
    assert ScreeningRepository(conn).get(candidate.id) is None
    assert snapshot() == before
